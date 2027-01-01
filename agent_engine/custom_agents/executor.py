"""Runtime executor running declarative multi-step custom agents as BaseAgent instances."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from agent_engine.agents.base_specialist import run_blocking
from agent_engine.custom_agents.schema import CustomAgentDefinition, CustomAgentStep
from agent_engine.custom_agents.templates import render_template
from agent_engine.tools.file_tools import list_project_files, read_project_file
from agent_engine.tools.patch_tools import parse_file_blocks
from agent_engine.tools.shared_tools import SharedAgentToolbox, get_shared_toolbox
from agent_engine.tools.test_report import parse_pytest_report
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus
from shared.utilities import redact_secrets


def _stringify(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str)
    except TypeError:
        return str(value)


def _evaluate_condition(step: CustomAgentStep, step_outputs: dict[str, str]) -> bool:
    actual = step_outputs.get(step.source_step or "", "")
    if step.operator == "not_empty":
        return bool(actual.strip())
    if step.operator == "equals":
        return actual.strip() == step.value.strip()
    if step.operator == "contains":
        return step.value.lower() in actual.lower()
    return False


class CustomAgent(BaseAgent):
    """Executes a CustomAgentDefinition step-by-step with timeouts, retries, and redaction."""

    def __init__(
        self,
        definition: CustomAgentDefinition,
        *,
        toolbox: SharedAgentToolbox | None = None,
    ) -> None:
        self.definition = definition
        self.toolbox = toolbox or get_shared_toolbox()
        self._descriptor = AgentDescriptor(
            agent_id=definition.agent_id,
            name=definition.name,
            description=definition.description or f"Custom multi-step agent: {definition.name}",
            owner_module="agent_engine",
            required_tools=[f"{s.type}:{s.tool_name or s.provider or s.id}" for s in definition.steps],
            timeout_seconds=definition.timeout_seconds,
            supports_parallel=definition.supports_parallel,
            depends_on=list(definition.depends_on),
            run_after=list(definition.run_after),
            requires_approval=definition.requires_approval,
        )

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def _run_tool_step(
        self,
        step: CustomAgentStep,
        agent_input: AgentInput,
        ctx: dict[str, Any],
    ) -> tuple[bool, str, str | None]:
        args = render_template(step.arguments, ctx)
        name = step.tool_name or ""
        project_path = agent_input.project_path or ""
        if name in {"read_file", "list_files"} and (not project_path or not Path(project_path).exists()):
            return False, "", f"Tool '{name}' requires an existing project_path."

        if name == "read_file":
            snap = await run_blocking(
                read_project_file, project_path, str(args.get("path") or "")
            )
            if snap.error:
                return False, "", snap.error
            if not snap.exists:
                return False, "", f"File not found: {snap.path}"
            return True, snap.content, None
        if name == "list_files":
            pattern = str(args.get("pattern") or "**/*")
            limit = int(args.get("limit") or 100)
            files = await run_blocking(list_project_files, project_path, pattern, limit=limit)
            return True, json.dumps(files), None
        if name == "parse_pytest_report":
            parsed = parse_pytest_report(str(args.get("text") or ""))
            return True, json.dumps(parsed), None
        if name == "parse_file_blocks":
            blocks = parse_file_blocks(str(args.get("text") or ""))
            return True, json.dumps([{"path": p, "content": c} for p, c in blocks]), None
        if name == "analyze_traceback":
            parsed = await run_blocking(
                self.toolbox.code_engine.analyze_traceback, str(args.get("text") or "")
            )
            return True, json.dumps(parsed), None
        return False, "", f"Unsupported tool '{name}'."

    async def _run_single_step(
        self,
        step: CustomAgentStep,
        agent_input: AgentInput,
        ctx: dict[str, Any],
        step_outputs: dict[str, str],
        raw_outputs: dict[str, str],
    ) -> tuple[bool, str, str | None]:
        if step.type == "llm":
            prompt = str(render_template(step.prompt, ctx))
            system = str(render_template(step.system_prompt, ctx)) if step.system_prompt else None
            res = await self.toolbox.model_router.generate(
                prompt,
                system_prompt=system,
                provider=step.provider or agent_input.parameters.get("provider"),
                model=step.model or agent_input.parameters.get("model"),
                task_type=self.descriptor.agent_id,
                temperature=step.temperature,
                timeout_seconds=step.timeout_seconds,
                allow_fallback=bool(agent_input.parameters.get("allow_fallback", True)),
                project_id=agent_input.project_id,
                task_id=agent_input.task_id,
            )
            if not res.get("available"):
                return False, "", str(res.get("error") or "LLM provider unavailable.")
            return True, str(res.get("text") or ""), None

        if step.type == "tool":
            return await self._run_tool_step(step, agent_input, ctx)

        if step.type == "mcp":
            args = render_template(step.arguments, ctx)
            mcp_res = await self.toolbox.mcp.call_tool(
                step.server or "",
                step.tool_name or "",
                args if isinstance(args, dict) else {},
            )
            if not mcp_res.ok:
                return False, "", mcp_res.error or "MCP tool execution failed."
            text = mcp_res.structured_content if mcp_res.structured_content is not None else mcp_res.content
            return True, _stringify(text), None

        # condition step: evaluate on raw (unredacted) outputs so secret
        # redaction cannot corrupt equality/contains matching.
        matched = _evaluate_condition(step, raw_outputs)
        return True, "true" if matched else "false", None

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        step_map = {s.id: s for s in self.definition.steps}
        step_index = {s.id: i for i, s in enumerate(self.definition.steps)}
        step_outputs: dict[str, str] = {}
        raw_outputs: dict[str, str] = {}
        trace: list[dict[str, Any]] = []
        errors: list[str] = []
        last_step_id: str | None = None

        current_id: str | None = self.definition.steps[0].id
        executed = 0
        failed = False
        # Condition steps fork execution; the untaken branch target is skipped when
        # sequential fall-through reaches it. Skipped steps still honor an explicit
        # ``next_step`` so branches can merge into a shared continuation step.
        skipped: set[str] = set()

        while current_id is not None:
            if executed >= self.definition.max_total_steps:
                msg = (
                    f"Custom agent '{self.definition.agent_id}' exceeded "
                    f"max_total_steps ({self.definition.max_total_steps})."
                )
                errors.append(msg)
                failed = True
                break

            if current_id in skipped:
                skipped.discard(current_id)
                nxt_idx = step_index[current_id] + 1
                current_id = (
                    step_map[current_id].next_step
                    if step_map[current_id].next_step is not None
                    else (self.definition.steps[nxt_idx].id if nxt_idx < len(self.definition.steps) else None)
                )
                continue

            step = step_map[current_id]
            executed += 1
            ctx: dict[str, Any] = {
                "instruction": agent_input.instruction,
                "project_id": agent_input.project_id,
                "steps": step_outputs,
                "vars": agent_input.parameters,
            }

            ok = False
            output_text = ""
            step_error: str | None = None
            attempts_used = 0
            start = time.perf_counter()

            for attempt in range(1, step.max_retries + 2):
                attempts_used = attempt
                try:
                    ok, output_text, step_error = await asyncio.wait_for(
                        self._run_single_step(step, agent_input, ctx, step_outputs, raw_outputs),
                        timeout=step.timeout_seconds,
                    )
                except TimeoutError:
                    ok, output_text = False, ""
                    step_error = f"Step '{step.id}' timed out after {step.timeout_seconds}s."
                except Exception as exc:
                    ok, output_text = False, ""
                    step_error = f"{type(exc).__name__}: {exc}"
                if ok:
                    break

            duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
            safe_output = redact_secrets(output_text) if output_text else ""
            step_outputs[step.id] = safe_output
            raw_outputs[step.id] = output_text
            last_step_id = step.id
            trace.append(
                {
                    "step_id": step.id,
                    "type": step.type,
                    "ok": ok,
                    "attempts": attempts_used,
                    "duration_ms": duration_ms,
                    "output_preview": safe_output[:500],
                    "error": redact_secrets(step_error) if step_error else None,
                }
            )
            if not ok:
                errors.append(step_error or f"Step '{step.id}' failed.")
                failed = True
                break

            if step.type == "condition":
                taken, untaken = (step.on_true, step.on_false) if safe_output == "true" else (step.on_false, step.on_true)
                if untaken is not None:
                    skipped.add(untaken)
                current_id = taken
            elif step.next_step is not None:
                current_id = step.next_step
            else:
                nxt = step_index[step.id] + 1
                current_id = self.definition.steps[nxt].id if nxt < len(self.definition.steps) else None

        final_output = step_outputs.get(last_step_id, "") if last_step_id else ""
        status = AgentStatus.FAILED if failed else AgentStatus.COMPLETED
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=status,
            project_id=agent_input.project_id,
            errors=errors,
            summary=(
                f"Custom agent '{self.definition.agent_id}' executed {len(trace)} step(s) "
                f"with status={status.value}."
            ),
            artifacts={
                "step_results": trace,
                "step_outputs": step_outputs,
                "final_output": final_output,
            },
            metadata={
                "custom_agent": True,
                "steps_executed": len(trace),
                "requires_approval": self.definition.requires_approval,
            },
        )
