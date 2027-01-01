"""Execution tests for declarative multi-step custom agents (REQ-47)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from agent_engine.custom_agents.executor import CustomAgent
from agent_engine.custom_agents.schema import CustomAgentDefinition, CustomAgentStep
from agent_engine.tools.shared_tools import SharedAgentToolbox
from shared.contracts.agent_interface import AgentInput
from shared.enums import AgentStatus


class _FakeModelRouter:
    def __init__(self, responses: list[dict[str, Any]] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    async def generate(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append({"prompt": prompt, **kwargs})
        if self.responses:
            return self.responses.pop(0)
        return {
            "available": True,
            "provider": "fake",
            "model": "fake-1",
            "text": f"echo:{prompt}",
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }


class _FakeMcpRegistry:
    def __init__(self, result: Any = None) -> None:
        self.result = result
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    async def call_tool(
        self, server: str, tool: str, arguments: dict[str, Any] | None = None
    ) -> Any:
        self.calls.append((server, tool, arguments or {}))
        if self.result is not None:
            return self.result
        from agent_engine.mcp.models import McpCallResult

        return McpCallResult(ok=True, server=server, tool=tool, content=[{"text": "mcp-out"}])


class _FakeCodeEngine:
    def analyze_traceback(self, text: str) -> dict[str, Any]:
        return {"exception_type": "ValueError", "frames": []}


def _toolbox(
    router: _FakeModelRouter | None = None,
    mcp: _FakeMcpRegistry | None = None,
) -> SharedAgentToolbox:
    return SharedAgentToolbox(
        model_router=router,  # type: ignore[arg-type]
        mcp=mcp,  # type: ignore[arg-type]
        code_engine=_FakeCodeEngine(),  # type: ignore[arg-type]
    )


def _input(tmp_path: Path, **params: Any) -> AgentInput:
    return AgentInput(
        project_id="proj_test",
        task_id="task_test",
        instruction="do the thing",
        project_path=str(tmp_path),
        parameters=params,
    )


def _definition(steps: list[CustomAgentStep], **overrides: Any) -> CustomAgentDefinition:
    return CustomAgentDefinition(
        agent_id=overrides.pop("agent_id", "custom_test"),
        name="Custom Test",
        steps=steps,
        **overrides,
    )


async def test_llm_steps_execute_sequentially_with_templates(tmp_path: Path) -> None:
    router = _FakeModelRouter()
    agent = CustomAgent(
        _definition(
            [
                CustomAgentStep(id="a", type="llm", prompt="first {{instruction}}"),
                CustomAgentStep(id="b", type="llm", prompt="second sees {{steps.a}}"),
            ]
        ),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    assert len(router.calls) == 2
    assert router.calls[0]["prompt"] == "first do the thing"
    assert "echo:first do the thing" in router.calls[1]["prompt"]
    assert out.metadata["steps_executed"] == 2
    assert out.metadata["custom_agent"] is True


async def test_tool_steps_read_and_list_files(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("print('hi')\n", encoding="utf-8")
    agent = CustomAgent(
        _definition(
            [
                CustomAgentStep(id="ls", type="tool", tool_name="list_files"),
                CustomAgentStep(id="rd", type="tool", tool_name="read_file", arguments={"path": "main.py"}),
            ]
        ),
        toolbox=_toolbox(),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    outputs = out.artifacts["step_outputs"]
    assert "main.py" in outputs["ls"]
    assert "print('hi')" in outputs["rd"]


async def test_tool_step_fails_without_project_path() -> None:
    agent = CustomAgent(
        _definition([CustomAgentStep(id="rd", type="tool", tool_name="read_file", arguments={"path": "x"})]),
        toolbox=_toolbox(),
    )
    agent_input = AgentInput(
        project_id="p", task_id="t", instruction="i", project_path=None
    )
    out = await agent.execute(agent_input)
    assert out.status == AgentStatus.FAILED
    assert any("project_path" in e for e in out.errors)


async def test_condition_step_branches_on_previous_output(tmp_path: Path) -> None:
    router = _FakeModelRouter(
        responses=[
            {"available": True, "provider": "fake", "model": "m", "text": "contains-target"},
            {"available": True, "provider": "fake", "model": "m", "text": "took-true-branch"},
        ]
    )
    agent = CustomAgent(
        _definition(
            [
                CustomAgentStep(id="gen", type="llm", prompt="make text"),
                CustomAgentStep(
                    id="cond",
                    type="condition",
                    source_step="gen",
                    operator="contains",
                    value="target",
                    on_true="yes",
                    on_false="no",
                ),
                CustomAgentStep(id="yes", type="llm", prompt="branch yes"),
                CustomAgentStep(id="no", type="llm", prompt="branch no"),
            ]
        ),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    assert "branch yes" in router.calls[1]["prompt"]
    assert len(router.calls) == 2  # 'no' step never ran


async def test_condition_false_branch(tmp_path: Path) -> None:
    router = _FakeModelRouter(
        responses=[
            {"available": True, "provider": "fake", "model": "m", "text": "nothing"},
            {"available": True, "provider": "fake", "model": "m", "text": "took-false"},
        ]
    )
    agent = CustomAgent(
        _definition(
            [
                CustomAgentStep(id="gen", type="llm", prompt="x"),
                CustomAgentStep(
                    id="cond",
                    type="condition",
                    source_step="gen",
                    operator="equals",
                    value="target",
                    on_true="yes",
                    on_false="no",
                ),
                CustomAgentStep(id="yes", type="llm", prompt="yes"),
                CustomAgentStep(id="no", type="llm", prompt="no-branch"),
            ]
        ),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    assert "no-branch" in router.calls[1]["prompt"]


async def test_mcp_step_calls_registry(tmp_path: Path) -> None:
    mcp = _FakeMcpRegistry()
    agent = CustomAgent(
        _definition(
            [CustomAgentStep(id="m", type="mcp", server="srv", tool_name="echo", arguments={"text": "hi"})]
        ),
        toolbox=_toolbox(mcp=mcp),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    assert mcp.calls == [("srv", "echo", {"text": "hi"})]
    assert out.artifacts["step_outputs"]["m"]


async def test_mcp_step_failure_marks_agent_failed(tmp_path: Path) -> None:
    from agent_engine.mcp.models import McpCallResult

    mcp = _FakeMcpRegistry(result=McpCallResult(ok=False, server="s", tool="t", is_error=True, error="boom"))
    agent = CustomAgent(
        _definition([CustomAgentStep(id="m", type="mcp", server="s", tool_name="t")]),
        toolbox=_toolbox(mcp=mcp),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.FAILED
    assert "boom" in out.errors[0]


async def test_llm_provider_unavailable_fails_step(tmp_path: Path) -> None:
    router = _FakeModelRouter(
        responses=[{"available": False, "error": "down", "error_type": "unreachable"}]
    )
    agent = CustomAgent(
        _definition([CustomAgentStep(id="a", type="llm", prompt="x")]),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.FAILED
    assert "down" in out.errors[0]


async def test_step_retry_then_success(tmp_path: Path) -> None:
    router = _FakeModelRouter(
        responses=[
            {"available": False, "error": "flaky", "error_type": "timeout"},
            {"available": True, "provider": "fake", "model": "m", "text": "recovered"},
        ]
    )
    agent = CustomAgent(
        _definition([CustomAgentStep(id="a", type="llm", prompt="x", max_retries=1)]),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    assert len(router.calls) == 2
    trace = out.artifacts["step_results"]
    assert trace[0]["attempts"] == 2


async def test_step_timeout_fails_agent(tmp_path: Path) -> None:
    class _SlowRouter:
        async def generate(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
            await asyncio.sleep(5)
            return {"available": True, "text": "late"}

    agent = CustomAgent(
        _definition([CustomAgentStep(id="a", type="llm", prompt="x", timeout_seconds=0.05)]),
        toolbox=SharedAgentToolbox(model_router=_SlowRouter()),  # type: ignore[arg-type]
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.FAILED
    assert any("timed out" in e for e in out.errors)


async def test_max_total_steps_guard(tmp_path: Path) -> None:
    # A self-loop is rejected by schema; emulate runaway via next_step chain capped by max_total_steps.
    steps = [CustomAgentStep(id=f"s{i}", type="llm", prompt=f"p{i}", next_step=f"s{(i + 1) % 3}") for i in range(3)]
    # next_step "s0" from s2 creates cycle — schema only rejects self-reference, not cycles.
    # max_total_steps must still bound execution.
    definition = _definition(steps, max_total_steps=5)
    agent = CustomAgent(definition, toolbox=_toolbox(_FakeModelRouter()))
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.FAILED
    assert any("max_total_steps" in e for e in out.errors)


async def test_outputs_are_secret_redacted(tmp_path: Path) -> None:
    router = _FakeModelRouter(
        responses=[{"available": True, "provider": "fake", "model": "m", "text": "key=sk-abcdefghijklmnop"}]
    )
    agent = CustomAgent(
        _definition([CustomAgentStep(id="a", type="llm", prompt="x")]),
        toolbox=_toolbox(router),
    )
    out = await agent.execute(_input(tmp_path))
    stored = out.artifacts["step_outputs"]["a"]
    assert "sk-abcdefghijklmnop" not in stored


async def test_parse_pytest_report_tool_step(tmp_path: Path) -> None:
    agent = CustomAgent(
        _definition(
            [
                CustomAgentStep(
                    id="t",
                    type="tool",
                    tool_name="parse_pytest_report",
                    arguments={"text": "===== 2 passed in 0.1s ====="},
                )
            ]
        ),
        toolbox=_toolbox(),
    )
    out = await agent.execute(_input(tmp_path))
    assert out.status == AgentStatus.COMPLETED
    parsed = json.loads(out.artifacts["step_outputs"]["t"])
    assert isinstance(parsed, dict)
