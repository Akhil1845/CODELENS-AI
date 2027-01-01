"""Central LangGraph StateGraph orchestrator coordinating all specialist agents."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, Send, interrupt

from agent_engine.checkpoints.approval import (
    ApprovalDecision,
    ApprovalGateResult,
    evaluate_workflow_approval,
)
from agent_engine.evaluation.evaluator import evaluate_agent_output, evaluate_workflow
from agent_engine.memory.agent_memory import AgentMemory
from agent_engine.model_router.router import get_model_router
from agent_engine.observability import (
    EventListener,
    progress_from_events,
    record_event,
    reset_event_listener,
    set_event_listener,
    utc_iso_now,
)
from agent_engine.orchestrator.intent import classify_intent
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry, get_agent_registry
from agent_engine.settings import get_agent_settings
from agent_engine.state.workflow_state import RetryConfig, WorkflowState
from agent_engine.workflows.definitions import (
    DEFAULT_ANALYSIS_WORKFLOW,
    DEPENDENT_SPECIALISTS,
    DISCOVERY_FANOUT_AGENTS,
    PARALLEL_SPECIALISTS,
    resolve_workflow_agents,
)
from shared.contracts.agent_interface import AgentInput, AgentOutput
from shared.enums import AgentStatus, ApprovalStatus
from shared.exceptions import ValidationError
from shared.utilities import validate_project_id

_BUILTIN_STAGE_AGENTS: frozenset[str] = frozenset(
    ("project_analysis", *DISCOVERY_FANOUT_AGENTS, *PARALLEL_SPECIALISTS, *DEPENDENT_SPECIALISTS)
)
_NON_RETRYABLE_STATUSES: frozenset[str] = frozenset(
    {AgentStatus.BLOCKED.value, AgentStatus.CANCELLED.value}
)


class CentralOrchestrator:
    """Single central LangGraph orchestrator for CodeLens AI."""

    def __init__(
        self,
        registry: AgentRegistry | None = None,
        *,
        max_retries: int = 0,
        retry_backoff_seconds: float = 0.0,
        default_timeout_seconds: float | None = None,
        checkpointer: Any = None,
        memory: AgentMemory | None = None,
    ) -> None:
        self.memory = memory
        self.registry = registry or register_default_agents(get_agent_registry())
        self.default_retry_config = RetryConfig(
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
            default_timeout_seconds=default_timeout_seconds,
        )
        self._checkpointer = checkpointer
        self._graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(WorkflowState)
        builder.add_node("plan", self._plan_node)
        builder.add_node("approval_gate", self._approval_gate_node)
        builder.add_node("discovery_stage", self._discovery_stage_node)
        builder.add_node("run_specialist", self._run_specialist_branch_node)
        builder.add_node("join_specialists", self._join_specialists_node)
        builder.add_node("dependent_specialists", self._dependent_specialists_node)
        builder.add_node("aggregate", self._aggregate_node)

        builder.add_edge(START, "plan")
        builder.add_edge("plan", "approval_gate")
        builder.add_conditional_edges(
            "approval_gate",
            self._route_after_approval,
            {
                "blocked": "aggregate",
                "discovery": "discovery_stage",
                "run_specialist": "run_specialist",
                "dependent": "dependent_specialists",
                "aggregate": "aggregate",
            },
        )
        builder.add_conditional_edges(
            "discovery_stage",
            self._route_after_discovery,
            {
                "run_specialist": "run_specialist",
                "dependent": "dependent_specialists",
                "aggregate": "aggregate",
            },
        )
        builder.add_edge("run_specialist", "join_specialists")
        builder.add_conditional_edges(
            "join_specialists",
            self._route_after_parallel,
            {
                "dependent": "dependent_specialists",
                "aggregate": "aggregate",
            },
        )
        builder.add_edge("dependent_specialists", "aggregate")
        builder.add_edge("aggregate", END)
        return builder.compile(checkpointer=self._checkpointer)

    def _discovery_targets(self, plan: list[str]) -> list[str]:
        return [aid for aid in ("project_analysis", *DISCOVERY_FANOUT_AGENTS) if aid in plan]

    def _parallel_targets(self, plan: list[str], executed: set[str]) -> list[str]:
        candidates = [
            aid for aid in PARALLEL_SPECIALISTS if aid in plan and aid not in executed
        ]
        for aid in plan:
            if aid in _BUILTIN_STAGE_AGENTS or aid in executed:
                continue
            if self.registry.get(aid).descriptor.supports_parallel:
                candidates.append(aid)

        targets: list[str] = []
        for aid in candidates:
            descriptor = self.registry.get(aid).descriptor
            deps_in_plan = [dep for dep in descriptor.depends_on if dep in plan]
            if all(dep in executed for dep in deps_in_plan):
                targets.append(aid)
        return targets

    def _has_dependent_targets(self, plan: list[str], executed: set[str]) -> bool:
        return any(aid not in executed for aid in plan)

    def _fan_out(self, state: WorkflowState, targets: list[str]) -> list[Send]:
        """One LangGraph branch per independent specialist; branches run in the same superstep."""
        return [Send("run_specialist", {**state, "current_agent_id": aid}) for aid in targets]

    def _next_stage_after_discovery(self, state: WorkflowState) -> str | list[Send]:
        plan = state.get("execution_plan", [])
        executed = set(state.get("agent_outputs", {}).keys())
        if targets := self._parallel_targets(plan, executed):
            return self._fan_out(state, targets)
        if self._has_dependent_targets(plan, executed):
            return "dependent"
        return "aggregate"

    def _route_after_approval(self, state: WorkflowState) -> str | list[Send]:
        if state.get("approval_required") and state.get("approval_status") in {
            ApprovalStatus.PENDING.value,
            ApprovalStatus.REJECTED.value,
        }:
            return "blocked"
        plan = state.get("execution_plan", [])
        if not plan:
            return "aggregate"
        if self._discovery_targets(plan):
            return "discovery"
        executed = set(state.get("agent_outputs", {}).keys())
        if targets := self._parallel_targets(plan, executed):
            return self._fan_out(state, targets)
        if self._has_dependent_targets(plan, executed):
            return "dependent"
        return "aggregate"

    def _route_after_discovery(self, state: WorkflowState) -> str | list[Send]:
        return self._next_stage_after_discovery(state)

    def _route_after_parallel(self, state: WorkflowState) -> str:
        plan = state.get("execution_plan", [])
        executed = set(state.get("agent_outputs", {}).keys())
        if self._has_dependent_targets(plan, executed):
            return "dependent"
        return "aggregate"

    def _resolve_retry_config(self, state: WorkflowState) -> RetryConfig:
        raw = state.get("retry_config")
        if raw:
            return RetryConfig.model_validate(raw)
        return self.default_retry_config

    async def _plan_node(self, state: WorkflowState) -> dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        parameters = state.get("parameters", {})
        requested = state.get("requested_agents")

        if requested:
            selected = list(requested)
            routing_reason = "explicit_requested_agents"
        elif parameters.get("workflow_name"):
            wf_name = str(parameters["workflow_name"])
            selected = resolve_workflow_agents(wf_name)
            routing_reason = f"named_workflow:{wf_name.strip().lower()}"
        elif parameters.get("auto_route") is True:
            intent = classify_intent(state.get("instruction", ""))
            intent_agents = (
                resolve_workflow_agents(intent.workflow_name) if intent.workflow_name else None
            )
            if intent_agents and all(self.registry.has(aid) for aid in intent_agents):
                selected = intent_agents
                routing_reason = f"intent:{intent.workflow_name}"
            else:
                selected = self.registry.select_agents_for_task(
                    state.get("instruction", ""),
                    fallback_agents=list(DEFAULT_ANALYSIS_WORKFLOW),
                )
                routing_reason = "capability_keyword_routing"
        else:
            selected = list(DEFAULT_ANALYSIS_WORKFLOW)
            routing_reason = "default_analysis_workflow"

        plan = self.registry.resolve_execution_plan(selected)
        record_event(
            logs,
            task_id=state["task_id"],
            project_id=state["project_id"],
            node="plan",
            event="plan_resolved",
            status=AgentStatus.RUNNING.value,
            details={
                "routing_reason": routing_reason,
                "selected_agents": selected,
                "execution_plan": plan,
            },
        )
        return {
            "selected_agents": selected,
            "execution_plan": plan,
            "routing_reason": routing_reason,
            "agent_outputs": dict(state.get("agent_outputs", {})),
            "errors": list(state.get("errors", [])),
            "execution_logs": logs,
            "approval_required": False,
            "approval_status": ApprovalStatus.APPROVED.value,
        }

    async def _approval_gate_node(self, state: WorkflowState) -> dict[str, Any]:
        logs = list(state.get("execution_logs", []))
        errors = list(state.get("errors", []))
        plan = state.get("execution_plan", [])
        approval_agents = [
            aid
            for aid in plan
            if getattr(self.registry.get(aid).descriptor, "requires_approval", False)
        ]
        gate: ApprovalGateResult = evaluate_workflow_approval(
            plan, state.get("parameters"), agents_requiring_approval=approval_agents
        )

        if gate.requires_approval and gate.status == ApprovalStatus.PENDING and self._checkpointer:
            record_event(
                logs,
                task_id=state["task_id"],
                project_id=state["project_id"],
                node="approval_gate",
                event="approval_interrupt",
                status=ApprovalStatus.PENDING.value,
                details=gate.model_dump(mode="json"),
            )
            resume_payload = interrupt(
                {
                    "task_id": state["task_id"],
                    "project_id": state["project_id"],
                    "execution_plan": plan,
                    "approval_gate": gate.model_dump(mode="json"),
                }
            )
            if isinstance(resume_payload, dict) and "approved" in resume_payload:
                decision = ApprovalDecision.model_validate(resume_payload)
            else:
                decision = ApprovalDecision(approved=bool(resume_payload))
            gate = ApprovalGateResult(
                action_type=gate.action_type,
                requires_approval=True,
                status=ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED,
                reason=decision.reason
                or (
                    "Explicit human approval granted."
                    if decision.approved
                    else "Explicit human approval rejected."
                ),
                triggered_by=gate.triggered_by,
                decision=decision,
            )

        event_name = (
            "approval_blocked"
            if gate.requires_approval and gate.status != ApprovalStatus.APPROVED
            else "approval_checked"
        )
        level = logging.WARNING if event_name == "approval_blocked" else logging.INFO
        record_event(
            logs,
            task_id=state["task_id"],
            project_id=state["project_id"],
            node="approval_gate",
            event=event_name,
            status=gate.status.value,
            details=gate.model_dump(mode="json"),
            level=level,
        )

        if gate.requires_approval and gate.status != ApprovalStatus.APPROVED:
            errors.append(gate.reason)

        return {
            "approval_required": gate.requires_approval,
            "approval_status": gate.status.value,
            "approval_gate": gate.model_dump(mode="json"),
            "errors": errors,
            "execution_logs": logs,
        }

    async def _run_single_agent(
        self, agent_id: str, state: WorkflowState
    ) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
        agent = self.registry.get(agent_id)
        retry_cfg = self._resolve_retry_config(state)
        agent_events: list[dict[str, Any]] = []

        params = dict(state.get("parameters", {}))
        if state.get("model_provider") and "provider" not in params:
            params["provider"] = state["model_provider"]
        if state.get("model_name") and "model" not in params:
            params["model"] = state["model_name"]

        effective_timeout = float(
            retry_cfg.default_timeout_seconds
            if retry_cfg.default_timeout_seconds is not None
            else agent.descriptor.timeout_seconds
        )
        clamped_input_timeout = max(1, min(600, int(effective_timeout) or 1))
        agent_input = AgentInput(
            project_id=state["project_id"],
            task_id=state["task_id"],
            instruction=state["instruction"],
            project_path=state.get("project_path"),
            context={
                "intelligence_report": state.get("intelligence_report"),
                "agent_outputs": state.get("agent_outputs", {}),
                "memory": state.get("memory_context", []),
            },
            parameters=params,
            timeout_seconds=clamped_input_timeout,
            correlation_id=state["task_id"],
        )

        record_event(
            agent_events,
            task_id=state["task_id"],
            project_id=state["project_id"],
            node="agent_runner",
            event="agent_started",
            status=AgentStatus.RUNNING.value,
            agent_id=agent_id,
            details={"timeout_seconds": effective_timeout, "max_retries": retry_cfg.max_retries},
        )

        last_output: AgentOutput | None = None
        for attempt in range(1, retry_cfg.max_retries + 2):
            start = time.perf_counter()
            timed_out = False
            try:
                output = await asyncio.wait_for(
                    agent.execute(agent_input),
                    timeout=effective_timeout,
                )
            except TimeoutError:
                timed_out = True
                elapsed = round(time.perf_counter() - start, 4)
                output = AgentOutput(
                    agent_id=agent_id,
                    status=AgentStatus.FAILED,
                    project_id=state["project_id"],
                    task_id=state["task_id"],
                    errors=[
                        f"TimeoutError: Agent '{agent_id}' exceeded timeout of {effective_timeout}s."
                    ],
                    execution_time=elapsed,
                    summary=f"Agent '{agent_id}' timed out after {effective_timeout}s.",
                    metadata={
                        "task_id": state["task_id"],
                        "correlation_id": state["task_id"],
                        "owner_module": agent.descriptor.owner_module,
                        "timed_out": True,
                    },
                )
            except Exception as exc:
                elapsed = round(time.perf_counter() - start, 4)
                output = AgentOutput(
                    agent_id=agent_id,
                    status=AgentStatus.FAILED,
                    project_id=state["project_id"],
                    task_id=state["task_id"],
                    errors=[f"{type(exc).__name__}: {exc}"],
                    execution_time=elapsed,
                    summary=f"Agent '{agent_id}' raised an unhandled exception.",
                    metadata={
                        "task_id": state["task_id"],
                        "correlation_id": state["task_id"],
                        "owner_module": agent.descriptor.owner_module,
                    },
                )

            last_output = output.model_copy(
                update={
                    "agent_id": agent_id,
                    "project_id": state["project_id"],
                    "task_id": state["task_id"],
                    "metadata": {
                        **output.metadata,
                        "task_id": output.metadata.get("task_id") or state["task_id"],
                        "correlation_id": (
                            output.metadata.get("correlation_id") or state["task_id"]
                        ),
                        "owner_module": (
                            output.metadata.get("owner_module") or agent.descriptor.owner_module
                        ),
                        "attempts": attempt,
                        "max_retries": retry_cfg.max_retries,
                        "timeout_seconds": effective_timeout,
                        "timed_out": timed_out or bool(output.metadata.get("timed_out", False)),
                    },
                }
            )

            status_value = last_output.status.value
            if (
                status_value == AgentStatus.COMPLETED.value
                or status_value == AgentStatus.PARTIALLY_COMPLETED.value
            ):
                record_event(
                    agent_events,
                    task_id=state["task_id"],
                    project_id=state["project_id"],
                    node="agent_runner",
                    event="agent_completed",
                    status=status_value,
                    agent_id=agent_id,
                    attempt=attempt,
                    duration_seconds=last_output.execution_time,
                )
                break

            if status_value in _NON_RETRYABLE_STATUSES:
                record_event(
                    agent_events,
                    task_id=state["task_id"],
                    project_id=state["project_id"],
                    node="agent_runner",
                    event="agent_blocked",
                    status=status_value,
                    agent_id=agent_id,
                    attempt=attempt,
                    duration_seconds=last_output.execution_time,
                    details={"errors": last_output.errors},
                    level=logging.WARNING,
                )
                break

            if timed_out:
                record_event(
                    agent_events,
                    task_id=state["task_id"],
                    project_id=state["project_id"],
                    node="agent_runner",
                    event="agent_timed_out",
                    status=status_value,
                    agent_id=agent_id,
                    attempt=attempt,
                    duration_seconds=last_output.execution_time,
                    details={"timeout_seconds": effective_timeout},
                    level=logging.WARNING,
                )

            is_retryable = bool(last_output.metadata.get("retryable", True))
            if attempt <= retry_cfg.max_retries and is_retryable:
                record_event(
                    agent_events,
                    task_id=state["task_id"],
                    project_id=state["project_id"],
                    node="agent_runner",
                    event="agent_retry_scheduled",
                    status=status_value,
                    agent_id=agent_id,
                    attempt=attempt,
                    details={
                        "next_attempt": attempt + 1,
                        "backoff_seconds": retry_cfg.retry_backoff_seconds,
                        "errors": last_output.errors,
                    },
                    level=logging.WARNING,
                )
                if retry_cfg.retry_backoff_seconds > 0:
                    await asyncio.sleep(retry_cfg.retry_backoff_seconds)
                continue

            record_event(
                agent_events,
                task_id=state["task_id"],
                project_id=state["project_id"],
                node="agent_runner",
                event="agent_failed",
                status=status_value,
                agent_id=agent_id,
                attempt=attempt,
                duration_seconds=last_output.execution_time,
                details={"errors": last_output.errors},
                level=logging.ERROR,
            )
            break

        assert last_output is not None
        return agent_id, last_output.model_dump(mode="json"), agent_events

    async def _run_batch(
        self, agent_ids: list[str], state: WorkflowState
    ) -> list[tuple[str, dict[str, Any], list[dict[str, Any]]]]:
        if not agent_ids:
            return []
        return await asyncio.gather(*(self._run_single_agent(aid, state) for aid in agent_ids))

    async def _discovery_stage_node(self, state: WorkflowState) -> dict[str, Any]:
        plan = state.get("execution_plan", [])
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))
        logs = list(state.get("execution_logs", []))
        intel_report = state.get("intelligence_report")
        rag_indexed = bool(state.get("rag_indexed", False))

        if "project_analysis" in plan:
            aid, out, events = await self._run_single_agent("project_analysis", state)
            outputs[aid] = out
            errors.extend(out.get("errors", []))
            logs.extend(events)
            intel_report = out.get("artifacts", {}).get("intelligence_report")

        next_state: WorkflowState = {
            **state,
            "agent_outputs": outputs,
            "intelligence_report": intel_report,
        }
        fanout_targets = [aid for aid in DISCOVERY_FANOUT_AGENTS if aid in plan]
        for aid, out, events in await self._run_batch(fanout_targets, next_state):
            outputs[aid] = out
            errors.extend(out.get("errors", []))
            logs.extend(events)
            if aid == "rag_discovery":
                indexing_summary = out.get("artifacts", {}).get("indexing_summary") or {}
                indexed_files = int(indexing_summary.get("indexed_files", 0) or 0)
                if out.get("status") == AgentStatus.COMPLETED.value or (
                    out.get("status") == AgentStatus.PARTIALLY_COMPLETED.value
                    and indexed_files > 0
                ):
                    rag_indexed = True

        return {
            "agent_outputs": outputs,
            "intelligence_report": intel_report,
            "rag_indexed": rag_indexed,
            "errors": errors,
            "execution_logs": logs,
        }

    async def _run_specialist_branch_node(self, state: WorkflowState) -> dict[str, Any]:
        aid = state["current_agent_id"]
        _, out, events = await self._run_single_agent(aid, state)
        return {"branch_results": [{"agent_id": aid, "output": out, "events": events}]}

    async def _join_specialists_node(self, state: WorkflowState) -> dict[str, Any]:
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))
        logs = list(state.get("execution_logs", []))
        plan = state.get("execution_plan", [])
        branch_order = {aid: i for i, aid in enumerate(plan)}
        for branch in sorted(
            state.get("branch_results", []),
            key=lambda b: branch_order.get(b["agent_id"], len(plan)),
        ):
            aid = branch["agent_id"]
            outputs[aid] = branch["output"]
            errors.extend(branch["output"].get("errors", []))
            logs.extend(branch["events"])

        return {
            "agent_outputs": outputs,
            "errors": errors,
            "execution_logs": logs,
            "branch_results": None,
        }

    async def _dependent_specialists_node(self, state: WorkflowState) -> dict[str, Any]:
        plan = state.get("execution_plan", [])
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))
        logs = list(state.get("execution_logs", []))

        # Execute built-in dependent specialists and any remaining custom agents
        # in topological layers so custom dependency chains work automatically.
        remaining = [aid for aid in plan if aid not in outputs]
        while remaining:
            executed_now = set(outputs.keys())
            ready: list[str] = []
            for aid in remaining:
                descriptor = self.registry.get(aid).descriptor
                deps_in_plan = [
                    dep
                    for dep in (*descriptor.depends_on, *descriptor.run_after)
                    if dep in plan and dep != aid
                ]
                if all(dep in executed_now for dep in deps_in_plan):
                    ready.append(aid)

            if not ready:
                # Defensive guard: should never happen after topological sort.
                ready = list(remaining)

            layer_state: WorkflowState = {**state, "agent_outputs": outputs}
            for aid, out, events in await self._run_batch(ready, layer_state):
                outputs[aid] = out
                errors.extend(out.get("errors", []))
                logs.extend(events)

            ready_set = set(ready)
            remaining = [aid for aid in remaining if aid not in ready_set]

        return {"agent_outputs": outputs, "errors": errors, "execution_logs": logs}

    async def _aggregate_node(self, state: WorkflowState) -> dict[str, Any]:
        outputs = state.get("agent_outputs", {})
        logs = list(state.get("execution_logs", []))
        evaluated_outputs = {
            aid: {**out, "evaluation": evaluate_agent_output(out)} for aid, out in outputs.items()
        }

        approval_blocked = bool(state.get("approval_required")) and state.get(
            "approval_status"
        ) in {ApprovalStatus.PENDING.value, ApprovalStatus.REJECTED.value}

        statuses = {out.get("status") for out in evaluated_outputs.values()}
        if approval_blocked and not evaluated_outputs:
            overall = AgentStatus.BLOCKED
        elif not evaluated_outputs:
            overall = AgentStatus.COMPLETED
        elif statuses == {AgentStatus.COMPLETED.value}:
            overall = AgentStatus.COMPLETED
        elif AgentStatus.FAILED.value in statuses and AgentStatus.COMPLETED.value not in statuses:
            overall = AgentStatus.FAILED
        elif AgentStatus.BLOCKED.value in statuses and AgentStatus.COMPLETED.value not in statuses:
            overall = AgentStatus.BLOCKED
        else:
            overall = AgentStatus.PARTIALLY_COMPLETED

        completed_dt = datetime.now(UTC)
        completed_at = completed_dt.isoformat()
        started_raw = state.get("started_at")
        if started_raw:
            started_dt = datetime.fromisoformat(started_raw)
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=UTC)
            total_elapsed = round(max(0.0, (completed_dt - started_dt).total_seconds()), 4)
        else:
            total_elapsed = round(
                sum(float(out.get("execution_time", 0.0)) for out in evaluated_outputs.values()), 4
            )
        evaluation_summary = evaluate_workflow(
            evaluated_outputs,
            logs,
            total_execution_time=total_elapsed,
        )

        if approval_blocked and not evaluated_outputs:
            summary = (
                f"Workflow blocked pending human approval: "
                f"{state.get('approval_gate', {}).get('reason', 'Approval required.')}"
            )
        else:
            summary_parts = [
                f"{aid}: {out.get('status')} — {out.get('summary', '')}"
                for aid, out in evaluated_outputs.items()
            ]
            summary = f"Executed {len(evaluated_outputs)} agent(s). " + " | ".join(
                summary_parts[:6]
            )

        record_event(
            logs,
            task_id=state["task_id"],
            project_id=state["project_id"],
            node="aggregate",
            event="workflow_completed",
            status=overall.value,
            duration_seconds=total_elapsed,
            details=evaluation_summary,
        )
        pending_actions, fix_verification = self._collect_pending_actions(evaluated_outputs)
        ledger = get_model_router().ledger
        llm_usage = ledger.summary(task_id=state["task_id"])
        llm_usage["records"] = [
            r.model_dump(mode="json") for r in ledger.records(task_id=state["task_id"])
        ]
        if pending_actions:
            summary += f" Pending approval: {len(pending_actions)} proposed change set(s)."
        return {
            "status": overall.value,
            "summary": summary,
            "pending_actions": pending_actions,
            "fix_verification": fix_verification,
            "llm_usage": llm_usage,
            "agent_outputs": evaluated_outputs,
            "evaluation_summary": evaluation_summary,
            "execution_logs": logs,
            "completed_at": completed_at,
            "total_execution_time": total_elapsed,
        }

    @staticmethod
    def _collect_pending_actions(
        outputs: dict[str, dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """List proposals that still need human approval; never mark them applied/verified."""
        pending: list[dict[str, Any]] = []
        for aid, out in outputs.items():
            meta = out.get("metadata") or {}
            changes = (out.get("artifacts") or {}).get("proposed_changes") or []
            if meta.get("requires_approval") and changes:
                pending.append(
                    {
                        "agent_id": aid,
                        "action": meta.get("approval_action", "apply_code_patch"),
                        "files": [c.get("file_path") for c in changes if isinstance(c, dict)],
                        "requires_approval": True,
                        "applied": False,
                    }
                )
        if not pending:
            return [], {}
        verification = {
            "status": "not_verified",
            "reason": (
                "Proposed changes were not applied, so no test run reflects them. Any test "
                "results in this workflow describe the unmodified workspace."
            ),
            "tests_ran_on_unmodified_workspace": "testing" in outputs,
        }
        return pending, verification

    def _build_config(self, thread_id: str | None) -> dict[str, Any] | None:
        if not self._checkpointer:
            return None
        return {"configurable": {"thread_id": thread_id or uuid.uuid4().hex}}

    @staticmethod
    def _finalize_result(result: dict[str, Any], thread_id: str | None) -> dict[str, Any]:
        """Make paused (interrupted) runs explicit and JSON-serializable for callers."""
        final = dict(result)
        final["progress"] = progress_from_events(
            list(final.get("execution_logs", [])), list(final.get("execution_plan", []))
        )
        if thread_id:
            final["thread_id"] = thread_id
        interrupts = final.pop("__interrupt__", None)
        if interrupts:
            payloads = [getattr(item, "value", item) for item in interrupts]
            gate = (
                next((p.get("approval_gate") for p in payloads if isinstance(p, dict)), None) or {}
            )
            final.update(
                {
                    "status": AgentStatus.BLOCKED.value,
                    "approval_required": True,
                    "approval_status": ApprovalStatus.PENDING.value,
                    "approval_gate": gate,
                    "awaiting_approval": True,
                    "interrupts": payloads,
                    "summary": (
                        "Workflow paused awaiting human approval; resume with "
                        f"thread_id='{thread_id}'. No agents have run yet."
                    ),
                }
            )
        return final

    async def execute(
        self,
        *,
        project_id: str,
        project_path: str | None,
        instruction: str,
        requested_agents: list[str] | None = None,
        workflow_name: str | None = None,
        parameters: dict[str, Any] | None = None,
        max_retries: int | None = None,
        retry_backoff_seconds: float | None = None,
        default_timeout_seconds: float | None = None,
        provider: str | None = None,
        model: str | None = None,
        thread_id: str | None = None,
        on_event: EventListener | None = None,
    ) -> dict[str, Any]:
        """Run the workflow. ``on_event`` receives every structured event as it is recorded."""
        token = set_event_listener(on_event) if on_event is not None else None
        try:
            return await self._execute(
                project_id=project_id,
                project_path=project_path,
                instruction=instruction,
                requested_agents=requested_agents,
                workflow_name=workflow_name,
                parameters=parameters,
                max_retries=max_retries,
                retry_backoff_seconds=retry_backoff_seconds,
                default_timeout_seconds=default_timeout_seconds,
                provider=provider,
                model=model,
                thread_id=thread_id,
            )
        finally:
            if token is not None:
                reset_event_listener(token)

    async def _execute(
        self,
        *,
        project_id: str,
        project_path: str | None,
        instruction: str,
        requested_agents: list[str] | None,
        workflow_name: str | None,
        parameters: dict[str, Any] | None,
        max_retries: int | None,
        retry_backoff_seconds: float | None,
        default_timeout_seconds: float | None,
        provider: str | None,
        model: str | None,
        thread_id: str | None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        params = dict(parameters or {})
        if workflow_name is not None and "workflow_name" not in params:
            params["workflow_name"] = workflow_name
        try:
            if max_retries is None and params.get("max_retries") is not None:
                max_retries = int(params["max_retries"])
            if retry_backoff_seconds is None and params.get("retry_backoff_seconds") is not None:
                retry_backoff_seconds = float(params["retry_backoff_seconds"])
            if default_timeout_seconds is None and params.get("timeout_seconds") is not None:
                default_timeout_seconds = float(params["timeout_seconds"])
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Invalid retry/timeout parameter: {exc}") from exc
        retry_cfg = RetryConfig(
            max_retries=(
                max_retries if max_retries is not None else self.default_retry_config.max_retries
            ),
            retry_backoff_seconds=(
                retry_backoff_seconds
                if retry_backoff_seconds is not None
                else self.default_retry_config.retry_backoff_seconds
            ),
            default_timeout_seconds=(
                default_timeout_seconds
                if default_timeout_seconds is not None
                else self.default_retry_config.default_timeout_seconds
            ),
        )
        task_id = uuid.uuid4().hex[:16]
        logs: list[dict[str, Any]] = []
        record_event(
            logs,
            task_id=task_id,
            project_id=pid,
            node="orchestrator",
            event="workflow_started",
            status=AgentStatus.RUNNING.value,
            details={"requested_agents": requested_agents},
        )
        initial_state: WorkflowState = {
            "project_id": pid,
            "project_path": project_path or "",
            "task_id": task_id,
            "instruction": instruction,
            "requested_agents": list(requested_agents) if requested_agents is not None else [],
            "selected_agents": [],
            "execution_plan": [],
            "routing_reason": "",
            "parameters": params,
            "model_provider": provider or params.get("provider"),
            "model_name": model or params.get("model"),
            "retry_config": retry_cfg.model_dump(mode="json"),
            "agent_outputs": {},
            "intelligence_report": None,
            "rag_indexed": False,
            "approval_required": False,
            "approval_status": ApprovalStatus.APPROVED.value,
            "approval_gate": {},
            "execution_logs": logs,
            "evaluation_summary": {},
            "errors": [],
            "summary": "",
            "status": AgentStatus.RUNNING.value,
            "started_at": utc_iso_now(),
            "memory_context": self.memory.recent(pid) if self.memory else [],
        }
        if self._checkpointer and not thread_id:
            thread_id = task_id
        config = self._build_config(thread_id)
        if config is not None:
            result = await self._graph.ainvoke(initial_state, config=config)
        else:
            result = await self._graph.ainvoke(initial_state)
        return self._remember(self._finalize_result(result, thread_id))

    async def resume_approval(
        self,
        *,
        thread_id: str,
        approved: bool,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Resume a checkpointer-paused workflow after an explicit human approval decision."""
        if not self._checkpointer:
            raise ValueError("Cannot resume approval without a configured LangGraph checkpointer.")
        decision = ApprovalDecision(approved=approved, actor=actor, reason=reason)
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = await self._graph.aget_state(config)
        if not snapshot.next:
            raise ValueError(f"No workflow is awaiting approval for thread_id '{thread_id}'.")
        result = await self._graph.ainvoke(
            Command(resume=decision.model_dump(mode="json")),
            config=config,
        )
        return self._remember(self._finalize_result(result, thread_id))

    def _remember(self, result: dict[str, Any]) -> dict[str, Any]:
        if self.memory is not None:
            self.memory.record(result)
        return result


@lru_cache(maxsize=1)
def get_orchestrator() -> CentralOrchestrator:
    """Process-wide orchestrator using env defaults and an in-memory approval checkpointer."""
    from langgraph.checkpoint.memory import MemorySaver

    settings = get_agent_settings()
    return CentralOrchestrator(
        max_retries=settings.agent_max_retries,
        retry_backoff_seconds=settings.agent_retry_backoff_seconds,
        default_timeout_seconds=settings.agent_default_timeout_seconds,
        checkpointer=MemorySaver(),
        memory=AgentMemory(max_runs=settings.agent_memory_max_runs),
    )
