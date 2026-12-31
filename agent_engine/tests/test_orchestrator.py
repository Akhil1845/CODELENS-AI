"""Tests for AgentRegistry, Pydantic contracts, ModelRouter, approvals, and CentralOrchestrator."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from langgraph.checkpoint.memory import MemorySaver

from agent_engine.checkpoints.approval import evaluate_workflow_approval, requires_human_approval
from agent_engine.evaluation.evaluator import evaluate_agent_output, evaluate_workflow
from agent_engine.model_router.router import ModelRouter
from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.providers.base import LLMProviderAdapter, build_error_response
from agent_engine.providers.cloud import AnthropicAdapter, GeminiAdapter, OpenAICompatibleAdapter
from agent_engine.providers.ollama import OllamaProviderAdapter
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry
from shared.contracts.agent_interface import AgentDescriptor, AgentInput, AgentOutput, BaseAgent
from shared.enums import AgentStatus, ApprovalStatus
from shared.exceptions import ResourceNotFoundError, ValidationError


class _StubAgent(BaseAgent):
    """Minimal deterministic test agent with configurable behavior."""

    def __init__(
        self,
        agent_id: str,
        *,
        depends_on: list[str] | None = None,
        supports_parallel: bool = False,
        timeout_seconds: int = 30,
        owner_module: str = "agent_engine",
        fn: Any = None,
    ) -> None:
        self._descriptor = AgentDescriptor(
            agent_id=agent_id,
            name=f"Stub {agent_id}",
            description=f"Test stub for {agent_id}.",
            owner_module=owner_module,
            supports_parallel=supports_parallel,
            depends_on=depends_on or [],
            timeout_seconds=timeout_seconds,
        )
        self._fn = fn

    @property
    def descriptor(self) -> AgentDescriptor:
        return self._descriptor

    async def run(self, agent_input: AgentInput) -> AgentOutput:
        if self._fn is not None:
            return await self._fn(agent_input)
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=f"Completed {self.descriptor.agent_id}.",
        )


class _CrashingExecuteAgent(_StubAgent):
    """Agent overriding execute() to simulate an unhandled orchestrator-level error."""

    async def execute(self, agent_input: AgentInput) -> AgentOutput:
        raise RuntimeError("boom outside run()")


class _FakeProviderAdapter(LLMProviderAdapter):
    def __init__(
        self,
        name: str,
        *,
        configured: bool = True,
        default_model: str = "fake-model",
        response: dict[str, Any] | None = None,
    ) -> None:
        self._name = name
        self._configured = configured
        self._default_model = default_model
        self._response = response or {
            "available": True,
            "provider": name,
            "model": default_model,
            "text": f"response-from-{name}",
        }
        self.calls: list[dict[str, Any]] = []

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def default_model(self) -> str:
        return self._default_model

    def is_configured(self) -> bool:
        return self._configured

    async def check_availability(self) -> dict[str, Any]:
        return {
            "provider": self._name,
            "configured": self._configured,
            "reachable": None,
            "default_model": self._default_model,
        }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        resolved_model = model or self._default_model
        self.calls.append({"prompt": prompt, "model": resolved_model})
        return {**self._response, "model": resolved_model}


def test_agent_registry_and_topological_plan() -> None:
    registry = register_default_agents(AgentRegistry())
    descriptors = registry.list_descriptors()
    assert len(descriptors) == 15

    plan = registry.resolve_execution_plan(["documentation", "code_review"])
    assert plan.index("project_analysis") < plan.index("rag_discovery")
    assert plan.index("rag_discovery") < plan.index("documentation")
    assert plan.index("code_analysis") < plan.index("code_review")


def test_agent_registry_capabilities_validation_and_routing() -> None:
    registry = register_default_agents(AgentRegistry())

    security_agents = registry.find_by_capability("security")
    assert [a.descriptor.agent_id for a in security_agents] == ["security"]

    selected = registry.select_agents_for_task("Run security scan and review docker deployment")
    assert "security" in selected
    assert "devops" in selected
    assert "code_review" in selected

    custom = _StubAgent("custom_audit", supports_parallel=True)
    registry.register(custom, capabilities=["audit", "compliance"])
    assert registry.get_capabilities("custom_audit") == ("audit", "compliance")
    assert [a.descriptor.agent_id for a in registry.find_by_capability("audit")] == ["custom_audit"]

    with pytest.raises(ValidationError):
        registry.register(custom)

    registry.register(custom, replace=True, capabilities=["audit"])
    registry.unregister("custom_audit")
    assert not registry.has("custom_audit")

    with pytest.raises(ResourceNotFoundError):
        registry.get("nonexistent_agent")

    cyc_registry = AgentRegistry()
    cyc_registry.register(_StubAgent("a", depends_on=["b"]))
    cyc_registry.register(_StubAgent("b", depends_on=["a"]))
    with pytest.raises(ValidationError, match="Cyclic"):
        cyc_registry.resolve_execution_plan(["a"])


async def test_model_router_reports_unconfigured_cloud_honestly() -> None:
    router = ModelRouter()
    avail = await router.check_availability()
    assert "ollama" in avail["providers"]
    assert "openai" in avail["providers"]
    assert avail["providers"]["openai"]["reachable"] is None
    res = await router.generate("hello", provider="openai", allow_fallback=False)
    if not res["available"]:
        assert "not configured" in res["error"].lower()
        assert res["error_type"] in {"not_configured", "unreachable", "http_error"}


async def test_model_router_task_routing_unknown_provider_and_telemetry() -> None:
    ollama = _FakeProviderAdapter(
        "ollama",
        configured=True,
        default_model="llama3.2",
        response=build_error_response(
            provider="ollama",
            model="llama3.2",
            error="model not found",
            error_type="model_unavailable",
        ),
    )
    cloud = _FakeProviderAdapter("openai", configured=True, default_model="gpt-4o-mini")
    router = ModelRouter(
        adapters=[ollama, cloud],
        default_provider="ollama",
        agent_model_routes={"code_review": ("openai", "gpt-4o")},
    )

    unknown = await router.generate("hi", provider="unknown_xyz", allow_fallback=False)
    assert unknown["available"] is False
    assert unknown["error_type"] == "unknown_provider"

    routed = await router.generate("review this", task_type="code_review", allow_fallback=False)
    assert routed["available"] is True
    assert routed["provider"] == "openai"
    assert routed["model"] == "gpt-4o"

    strict_fail = await router.generate("hi", provider="ollama", allow_fallback=False)
    assert strict_fail["available"] is False
    assert strict_fail["error_type"] == "model_unavailable"

    fallback_ok = await router.generate("hi", provider="ollama", allow_fallback=True)
    assert fallback_ok["available"] is True
    assert fallback_ok["provider"] == "openai"
    assert len(fallback_ok["attempts"]) == 1

    avail = await router.check_availability()
    assert avail["usage_calls"]["openai"] == 2
    assert avail["error_counts"]["ollama"] == 2
    assert avail["error_counts"]["unknown_xyz"] == 1


async def test_provider_adapters_classify_timeouts_and_missing_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    openai = OpenAICompatibleAdapter(api_key="", default_model="gpt-4o-mini")
    assert openai.is_configured() is False
    openai_res = await openai.generate("hello")
    assert openai_res["available"] is False
    assert openai_res["error_type"] == "not_configured"

    anthropic = AnthropicAdapter(api_key="", default_model="claude-test")
    assert (await anthropic.check_availability())["reachable"] is None
    assert (await anthropic.generate("hello"))["error_type"] == "not_configured"

    gemini = GeminiAdapter(api_key="", default_model="gemini-test")
    assert (await gemini.check_availability())["reachable"] is None
    assert (await gemini.generate("hello"))["error_type"] == "not_configured"

    class _TimeoutClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> _TimeoutClient:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def post(self, *args: Any, **kwargs: Any) -> Any:
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "AsyncClient", _TimeoutClient)
    ollama = OllamaProviderAdapter(base_url="http://localhost:11434", default_model="llama3.2")
    timeout_res = await ollama.generate("hello", timeout_seconds=1.0)
    assert timeout_res["available"] is False
    assert timeout_res["error_type"] == "timeout"


async def test_parallel_execution_runs_independent_agents_concurrently() -> None:
    started: set[str] = set()
    both_started = asyncio.Event()

    async def _worker(agent_input: AgentInput) -> AgentOutput:
        name = agent_input.parameters.get("marker", "")
        started.add(name)
        if len(started) == 2:
            both_started.set()
        await asyncio.wait_for(both_started.wait(), timeout=2.0)
        return AgentOutput(
            agent_id="tmp",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=f"Ran {name} concurrently.",
        )

    async def _worker_a(agent_input: AgentInput) -> AgentOutput:
        return await _worker(agent_input.model_copy(update={"parameters": {"marker": "a"}}))

    async def _worker_b(agent_input: AgentInput) -> AgentOutput:
        return await _worker(agent_input.model_copy(update={"parameters": {"marker": "b"}}))

    registry = AgentRegistry()
    registry.register(_StubAgent("custom_a", supports_parallel=True, fn=_worker_a))
    registry.register(_StubAgent("custom_b", supports_parallel=True, fn=_worker_b))
    registry.register(_StubAgent("custom_c", depends_on=["custom_a", "custom_b"]))

    orchestrator = CentralOrchestrator(registry=registry)
    result = await orchestrator.execute(
        project_id="proj_parallel",
        project_path=None,
        instruction="Run custom parallel pipeline",
        requested_agents=["custom_c"],
    )
    assert result["status"] == AgentStatus.COMPLETED.value
    assert set(result["agent_outputs"].keys()) == {"custom_a", "custom_b", "custom_c"}
    assert result["evaluation_summary"]["agents_executed"] == 3


async def test_retries_timeouts_and_exception_isolation() -> None:
    attempts: dict[str, int] = {"flaky": 0, "blocked": 0}

    async def _flaky(agent_input: AgentInput) -> AgentOutput:
        attempts["flaky"] += 1
        if attempts["flaky"] < 2:
            return AgentOutput(
                agent_id="flaky",
                status=AgentStatus.FAILED,
                project_id=agent_input.project_id,
                errors=["transient error"],
                summary="Failed transiently.",
            )
        return AgentOutput(
            agent_id="flaky",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Succeeded on retry.",
        )

    async def _slow(agent_input: AgentInput) -> AgentOutput:
        await asyncio.sleep(1.0)
        return AgentOutput(
            agent_id="slow",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Should have timed out.",
        )

    async def _blocked(agent_input: AgentInput) -> AgentOutput:
        attempts["blocked"] += 1
        return AgentOutput(
            agent_id="blocked",
            status=AgentStatus.BLOCKED,
            project_id=agent_input.project_id,
            errors=["missing prereq"],
            summary="Blocked.",
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("flaky", supports_parallel=True, fn=_flaky))
    registry.register(_StubAgent("slow", supports_parallel=True, fn=_slow))
    registry.register(_StubAgent("blocked", supports_parallel=True, fn=_blocked))
    registry.register(_CrashingExecuteAgent("crasher", supports_parallel=True))

    orchestrator = CentralOrchestrator(
        registry=registry,
        max_retries=1,
        retry_backoff_seconds=0.0,
        default_timeout_seconds=0.05,
    )
    result = await orchestrator.execute(
        project_id="proj_resilience",
        project_path=None,
        instruction="Test resilience",
        requested_agents=["flaky", "slow", "blocked", "crasher"],
    )

    outputs = result["agent_outputs"]
    assert result["status"] == AgentStatus.PARTIALLY_COMPLETED.value
    assert outputs["flaky"]["status"] == AgentStatus.COMPLETED.value
    assert outputs["flaky"]["metadata"]["attempts"] == 2
    assert outputs["slow"]["status"] == AgentStatus.FAILED.value
    assert outputs["slow"]["metadata"]["timed_out"] is True
    assert outputs["blocked"]["status"] == AgentStatus.BLOCKED.value
    assert attempts["blocked"] == 1
    assert outputs["crasher"]["status"] == AgentStatus.FAILED.value
    assert result["evaluation_summary"]["retry_count"] >= 1
    assert result["evaluation_summary"]["timeout_count"] == 1


async def test_human_approval_gate_stateless_and_checkpointer_interrupt() -> None:
    gate = requires_human_approval("production_deploy", {"environment": "production"})
    assert gate["requires_approval"] is True
    assert gate["status"] == ApprovalStatus.PENDING.value

    wf_gate = evaluate_workflow_approval(["devops"], {"environment": "production"})
    assert wf_gate.requires_approval is True
    assert wf_gate.status == ApprovalStatus.PENDING

    ran: list[str] = []

    async def _recorder(agent_input: AgentInput) -> AgentOutput:
        ran.append("executed")
        return AgentOutput(
            agent_id="deploy_step",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Deployed after approval.",
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("deploy_step", supports_parallel=True, fn=_recorder))

    stateless = CentralOrchestrator(registry=registry)
    blocked = await stateless.execute(
        project_id="proj_approval",
        project_path=None,
        instruction="Deploy to production",
        requested_agents=["deploy_step"],
        parameters={"environment": "production"},
    )
    assert blocked["status"] == AgentStatus.BLOCKED.value
    assert blocked["approval_required"] is True
    assert blocked["approval_status"] == ApprovalStatus.PENDING.value
    assert blocked["agent_outputs"] == {}
    assert ran == []

    approved = await stateless.execute(
        project_id="proj_approval",
        project_path=None,
        instruction="Deploy to production",
        requested_agents=["deploy_step"],
        parameters={"environment": "production", "approval_granted": True, "approved_by": "ops"},
    )
    assert approved["status"] == AgentStatus.COMPLETED.value
    assert approved["approval_status"] == ApprovalStatus.APPROVED.value
    assert ran == ["executed"]

    ran.clear()
    interrupting = CentralOrchestrator(registry=registry, checkpointer=MemorySaver())
    paused = await interrupting.execute(
        project_id="proj_approval",
        project_path=None,
        instruction="Deploy with interrupt",
        requested_agents=["deploy_step"],
        parameters={"require_approval": True},
        thread_id="approval-thread-1",
    )
    assert "__interrupt__" not in paused
    assert paused["status"] == AgentStatus.BLOCKED.value
    assert paused["approval_status"] == ApprovalStatus.PENDING.value
    assert paused["awaiting_approval"] is True
    assert paused["thread_id"] == "approval-thread-1"
    assert paused["approval_gate"]["requires_approval"] is True
    assert ran == []

    with pytest.raises(ValueError, match="No workflow is awaiting approval"):
        await interrupting.resume_approval(thread_id="unknown-thread", approved=True)

    resumed = await interrupting.resume_approval(
        thread_id="approval-thread-1",
        approved=True,
        actor="lead-engineer",
    )
    assert resumed["status"] == AgentStatus.COMPLETED.value
    assert resumed["approval_status"] == ApprovalStatus.APPROVED.value
    assert ran == ["executed"]


def test_evaluator_handles_malformed_output_and_aggregates_workflow() -> None:
    bad = evaluate_agent_output({"agent_id": "broken"})
    assert bad["contract_valid"] is False
    assert bad["issues"]

    summary = evaluate_workflow(
        {
            "broken": {"agent_id": "broken"},
            "ok": {
                "agent_id": "ok",
                "status": "completed",
                "project_id": "p1",
                "summary": "All good.",
                "execution_time": 0.2,
                "metadata": {"attempts": 1},
            },
        },
        [{"event": "agent_retry_scheduled"}],
        total_execution_time=0.2,
    )
    assert summary["agents_executed"] == 2
    assert summary["contract_valid_count"] == 1
    assert summary["contract_invalid_count"] == 1
    assert summary["retry_count"] == 1


async def test_auto_routing_executes_only_selected_agents(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    orchestrator = CentralOrchestrator(registry=register_default_agents(AgentRegistry()))
    result = await orchestrator.execute(
        project_id="proj_autoroute",
        project_path=str(tmp_path),
        instruction="Analyze project structure only",
        requested_agents=None,
        parameters={"auto_route": True},
    )
    assert result["routing_reason"] == "intent:architecture_review"
    assert "project_analysis" in result["agent_outputs"]
    assert "devops" not in result["agent_outputs"]
    assert "documentation" not in result["agent_outputs"]
    assert any(e["event"] == "workflow_started" for e in result["execution_logs"])
    assert any(e["event"] == "workflow_completed" for e in result["execution_logs"])


async def test_langgraph_orchestrator_end_to_end(tmp_path: Path) -> None:
    (tmp_path / "service.py").write_text(
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/items')\n"
        "def list_items():\n"
        "    return []\n",
        encoding="utf-8",
    )

    orchestrator = CentralOrchestrator(registry=register_default_agents(AgentRegistry()))
    result = await orchestrator.execute(
        project_id="proj_orch_1",
        project_path=str(tmp_path),
        instruction="Analyze architecture, code quality, and security",
        requested_agents=[
            "project_analysis",
            "technology_detection",
            "code_analysis",
            "security",
            "devops",
            "code_review",
        ],
    )
    assert result["project_id"] == "proj_orch_1"
    assert "project_analysis" in result["agent_outputs"]
    assert "code_analysis" in result["agent_outputs"]
    assert result["agent_outputs"]["project_analysis"]["status"] == AgentStatus.COMPLETED.value
    assert result["agent_outputs"]["code_analysis"]["evaluation"]["contract_valid"] is True
    assert result["evaluation_summary"]["agents_executed"] == len(result["agent_outputs"])
    # Read-only DevOps inspection must keep approval fields consistent.
    assert result["approval_required"] is False
    assert result["approval_status"] == ApprovalStatus.APPROVED.value
    assert result["approval_gate"]["requires_approval"] is False
    assert result["agent_outputs"]["devops"]["metadata"]["requires_approval"] is True


async def test_model_router_preserves_preferred_error_type_on_fallback_failure() -> None:
    ollama = _FakeProviderAdapter(
        "ollama",
        configured=True,
        default_model="llama3.2",
        response=build_error_response(
            provider="ollama",
            model="llama3.2",
            error="connection refused",
            error_type="unreachable",
        ),
    )
    openai = _FakeProviderAdapter("openai", configured=False, default_model="gpt-4o-mini")
    anthropic = _FakeProviderAdapter("anthropic", configured=False, default_model="claude-test")
    router = ModelRouter(adapters=[ollama, openai, anthropic], default_provider="ollama")

    res = await router.generate("hello", provider="ollama", allow_fallback=True)
    assert res["available"] is False
    assert res["provider"] == "ollama"
    assert res["error_type"] == "unreachable"
    assert [(a["provider"], a["error_type"]) for a in res["attempts"]] == [
        ("ollama", "unreachable"),
        ("openai", "not_configured"),
        ("anthropic", "not_configured"),
    ]


class _CustomExecuteAgent(_StubAgent):
    """Agent overriding execute() without populating metadata provenance."""

    async def execute(self, agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id=self.descriptor.agent_id,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Executed custom override.",
        )


async def test_custom_execute_metadata_builtin_deps_rag_partial_and_wall_clock() -> None:
    order: list[str] = []

    async def _sleep_worker(agent_input: AgentInput, name: str, delay: float) -> AgentOutput:
        order.append(f"start:{name}")
        await asyncio.sleep(delay)
        order.append(f"end:{name}")
        return AgentOutput(
            agent_id=name,
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary=f"Done {name}.",
        )

    async def _proj(agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id="project_analysis",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Analyzed.",
        )

    async def _rag_partial(agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id="rag_discovery",
            status=AgentStatus.PARTIALLY_COMPLETED,
            project_id=agent_input.project_id,
            errors=["1 file skipped"],
            summary="Partially indexed.",
            artifacts={"indexing_summary": {"indexed_files": 2}},
        )

    async def _sec(agent_input: AgentInput) -> AgentOutput:
        return await _sleep_worker(agent_input, "security", 0.15)

    async def _test(agent_input: AgentInput) -> AgentOutput:
        return await _sleep_worker(agent_input, "testing", 0.15)

    async def _code(agent_input: AgentInput) -> AgentOutput:
        order.append("run:code_analysis")
        return AgentOutput(
            agent_id="code_analysis",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            summary="Ran after security.",
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("project_analysis", fn=_proj))
    registry.register(_StubAgent("rag_discovery", depends_on=["project_analysis"], fn=_rag_partial))
    registry.register(
        _StubAgent("security", depends_on=["project_analysis"], supports_parallel=True, fn=_sec)
    )
    registry.register(
        _StubAgent("testing", depends_on=["project_analysis"], supports_parallel=True, fn=_test)
    )
    # Built-in parallel specialist depending on another built-in parallel specialist.
    registry.register(
        _StubAgent(
            "code_analysis",
            depends_on=["project_analysis", "security"],
            supports_parallel=True,
            fn=_code,
        )
    )
    registry.register(
        _CustomExecuteAgent("custom_exec", supports_parallel=True, owner_module="custom_mod")
    )

    orchestrator = CentralOrchestrator(registry=registry)
    result = await orchestrator.execute(
        project_id="proj_edge_cases",
        project_path=None,
        instruction="Verify edge cases",
        requested_agents=[
            "project_analysis",
            "rag_discovery",
            "security",
            "testing",
            "code_analysis",
            "custom_exec",
        ],
    )

    # Built-in dependency respected (code_analysis waited for security).
    assert order.index("end:security") < order.index("run:code_analysis")
    # Partial RAG indexing with indexed_files > 0 sets rag_indexed=True.
    assert result["rag_indexed"] is True
    # Custom execute() override still receives metadata provenance from orchestrator.
    custom_meta = result["agent_outputs"]["custom_exec"]["metadata"]
    assert custom_meta["task_id"] == result["task_id"]
    assert custom_meta["correlation_id"] == result["task_id"]
    assert custom_meta["owner_module"] == "custom_mod"
    # Wall-clock duration reflects parallel overlap (less than sum of 0.15s + 0.15s).
    sum_agent_times = sum(out["execution_time"] for out in result["agent_outputs"].values())
    assert result["total_execution_time"] < sum_agent_times
    assert result["evaluation_summary"]["total_execution_time"] == result["total_execution_time"]


async def test_rag_partial_without_indexed_files_stays_unindexed() -> None:
    async def _rag_empty(agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id="rag_discovery",
            status=AgentStatus.PARTIALLY_COMPLETED,
            project_id=agent_input.project_id,
            errors=["parse failed"],
            summary="No files indexed.",
            artifacts={"indexing_summary": {"indexed_files": 0}},
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("rag_discovery", fn=_rag_empty))
    orchestrator = CentralOrchestrator(registry=registry)
    result = await orchestrator.execute(
        project_id="proj_rag_zero",
        project_path=None,
        instruction="Test empty partial RAG",
        requested_agents=["rag_discovery"],
    )
    assert result["rag_indexed"] is False




async def test_agent_outputs_carry_task_id() -> None:
    registry = AgentRegistry()
    registry.register(_StubAgent("alpha"))

    async def _boom(agent_input: AgentInput) -> AgentOutput:
        raise RuntimeError("explode")

    registry.register(_StubAgent("beta", fn=_boom))
    orchestrator = CentralOrchestrator(registry=registry)
    result = await orchestrator.execute(
        project_id="proj_task_ids",
        project_path=None,
        instruction="Run stubs",
        requested_agents=["alpha", "beta"],
    )
    task_id = result["task_id"]
    assert result["agent_outputs"]["alpha"]["task_id"] == task_id
    assert result["agent_outputs"]["beta"]["task_id"] == task_id
    assert result["agent_outputs"]["beta"]["status"] == AgentStatus.FAILED.value


def test_model_router_registers_all_supported_providers() -> None:
    router = ModelRouter()
    assert set(router.list_providers()) == {
        "ollama",
        "openai",
        "anthropic",
        "gemini",
        "groq",
        "huggingface",
    }


class _RecordingAdapter:
    def __init__(self, name: str) -> None:
        self._name = name
        self.calls: list[str | None] = []

    @property
    def provider_name(self) -> str:
        return self._name

    @property
    def default_model(self) -> str:
        return f"{self._name}-default"

    def is_configured(self) -> bool:
        return True

    async def check_availability(self) -> dict[str, Any]:
        return {"provider": self._name, "configured": True}

    async def generate(self, prompt: str, *, model: str | None = None, **_: Any) -> dict[str, Any]:
        self.calls.append(model)
        return {"available": True, "provider": self._name, "model": model, "text": "ok"}


async def test_model_router_complexity_profiles_and_offline_mode() -> None:
    ollama = _RecordingAdapter("ollama")
    groq = _RecordingAdapter("groq")
    router = ModelRouter(
        adapters=[ollama, groq],  # type: ignore[list-item]
        default_provider="ollama",
        complexity_routes={"code": "groq:llama-3.3-70b", "simple": "ollama:llama3.2:3b"},
        offline_only=False,
    )
    assert router.resolve_route(task_type="code_generation") == ("groq", "llama-3.3-70b")
    assert router.resolve_route(task_type="documentation") == ("ollama", "llama3.2:3b")
    assert router.resolve_route(task_type="debugging") == ("ollama", None)
    assert router.resolve_route(task_type="code_generation", provider="ollama") == (
        "ollama",
        None,
    )

    routed = await router.generate("x", task_type="code_generation", allow_fallback=False)
    assert routed["provider"] == "groq"
    assert groq.calls == ["llama-3.3-70b"]

    offline = await router.generate("x", task_type="code_generation", offline=True)
    assert offline["available"] is True
    assert offline["provider"] == "ollama"
    assert groq.calls == ["llama-3.3-70b"]

    refused = await router.generate("x", provider="groq", offline=True)
    assert refused["available"] is False
    assert refused["error_type"] == "not_configured"
    assert "Offline mode" in refused["error"]
    assert groq.calls == ["llama-3.3-70b"]


async def test_run_after_orders_without_pulling_agents_into_plan() -> None:
    order: list[str] = []

    def _recorder(name: str) -> Any:
        async def _fn(agent_input: AgentInput) -> AgentOutput:
            seen = sorted((agent_input.context.get("agent_outputs") or {}).keys())
            order.append(f"{name}:{','.join(seen)}")
            return AgentOutput(
                agent_id=name, status=AgentStatus.COMPLETED, project_id=agent_input.project_id
            )

        return _fn

    registry = AgentRegistry()
    second = _StubAgent("second", fn=_recorder("second"))
    second.descriptor.run_after.append("first")
    registry.register(second)
    registry.register(_StubAgent("first", fn=_recorder("first")))
    orchestrator = CentralOrchestrator(registry=registry)

    both = await orchestrator.execute(
        project_id="proj_run_after",
        project_path=None,
        instruction="ordered",
        requested_agents=["second", "first"],
    )
    assert both["status"] == AgentStatus.COMPLETED.value
    assert order == ["first:", "second:first"]

    order.clear()
    alone = await orchestrator.execute(
        project_id="proj_run_after",
        project_path=None,
        instruction="alone",
        requested_agents=["second"],
    )
    assert alone["execution_plan"] == ["second"]
    assert order == ["second:"]


def test_classify_intent_maps_requests_to_workflows() -> None:
    from agent_engine.orchestrator.intent import classify_intent

    cases = {
        "Find bugs in my project and fix them": "bug_fix",
        "Implement a function that parses CSV": "code_generation",
        "Check for leaked secrets": "security_audit",
        "Here is a traceback, help me": "debugging",
        "Increase test coverage": "testing",
        "Review my code quality": "code_review",
        "Generate a README": "documentation",
        "Prepare docker deployment": "deployment_readiness",
        "Scaffold a new project": "project_generation",
        "Explain the tech stack": "architecture_review",
        "Where is the login handled?": "rag_assistant",
    }
    for text, expected in cases.items():
        assert classify_intent(text).workflow_name == expected, text
    assert classify_intent("hello there").workflow_name is None
    assert "fix" in classify_intent("fix the crash").matched_terms


async def test_auto_route_falls_back_to_capabilities_without_intent() -> None:
    registry = AgentRegistry()
    registry.register(_StubAgent("security"))
    orchestrator = CentralOrchestrator(registry=registry)
    result = await orchestrator.execute(
        project_id="proj_intent_fallback",
        project_path=None,
        instruction="Run an OWASP security audit",
        parameters={"auto_route": True},
    )
    assert result["routing_reason"] == "capability_keyword_routing"
    assert list(result["agent_outputs"]) == ["security"]


async def test_retry_and_timeout_parameters_override_defaults() -> None:
    attempts: list[int] = []

    async def _flaky(agent_input: AgentInput) -> AgentOutput:
        attempts.append(1)
        await asyncio.sleep(0.5 if len(attempts) == 1 else 0)
        return AgentOutput(
            agent_id="flaky", status=AgentStatus.COMPLETED, project_id=agent_input.project_id
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("flaky", fn=_flaky))
    result = await CentralOrchestrator(registry=registry).execute(
        project_id="proj_param_retry",
        project_path=None,
        instruction="flaky",
        requested_agents=["flaky"],
        parameters={"max_retries": 1, "timeout_seconds": 0.1},
    )
    assert result["retry_config"]["max_retries"] == 1
    assert result["retry_config"]["default_timeout_seconds"] == 0.1
    assert result["agent_outputs"]["flaky"]["status"] == AgentStatus.COMPLETED.value
    assert len(attempts) == 2


async def test_aggregate_lists_unapplied_proposals_as_pending_actions() -> None:
    async def _propose(agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            agent_id="code_generation",
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
            artifacts={"proposed_changes": [{"file_path": "a.py", "diff": "+x"}]},
            metadata={"requires_approval": True, "approval_action": "apply_code_patch"},
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("code_generation", fn=_propose))
    registry.register(_StubAgent("testing"))
    result = await CentralOrchestrator(registry=registry).execute(
        project_id="proj_pending",
        project_path=None,
        instruction="fix",
        requested_agents=["code_generation", "testing"],
    )
    assert result["pending_actions"] == [
        {
            "agent_id": "code_generation",
            "action": "apply_code_patch",
            "files": ["a.py"],
            "requires_approval": True,
            "applied": False,
        }
    ]
    assert result["fix_verification"]["status"] == "not_verified"
    assert result["fix_verification"]["tests_ran_on_unmodified_workspace"] is True
    assert "Pending approval" in result["summary"]

    plain = await CentralOrchestrator(registry=registry).execute(
        project_id="proj_pending",
        project_path=None,
        instruction="test",
        requested_agents=["testing"],
    )
    assert plain["pending_actions"] == []
    assert plain["fix_verification"] == {}


async def test_on_event_streams_progress_and_listener_errors_are_contained() -> None:
    registry = AgentRegistry()
    registry.register(_StubAgent("alpha"))
    registry.register(_StubAgent("beta"))
    seen: list[str] = []
    result = await CentralOrchestrator(registry=registry).execute(
        project_id="proj_progress",
        project_path=None,
        instruction="stream",
        requested_agents=["alpha", "beta"],
        on_event=lambda event: seen.append(event["event"]),
    )
    assert seen[0] == "workflow_started" and seen[-1] == "workflow_completed"
    assert seen.count("agent_completed") == 2
    assert result["progress"]["finished_agents"] == 2
    assert result["progress"]["percent"] == 100.0

    def _broken(_: dict[str, Any]) -> None:
        raise RuntimeError("listener down")

    ok = await CentralOrchestrator(registry=registry).execute(
        project_id="proj_progress",
        project_path=None,
        instruction="stream",
        requested_agents=["alpha"],
        on_event=_broken,
    )
    assert ok["status"] == AgentStatus.COMPLETED.value


async def test_agent_memory_feeds_previous_runs_into_agent_context() -> None:
    from agent_engine.memory.agent_memory import AgentMemory

    seen_memory: list[list[dict[str, Any]]] = []

    async def _capture(agent_input: AgentInput) -> AgentOutput:
        seen_memory.append(list(agent_input.context.get("memory") or []))
        return AgentOutput(
            agent_id="alpha", status=AgentStatus.COMPLETED, project_id=agent_input.project_id
        )

    registry = AgentRegistry()
    registry.register(_StubAgent("alpha", fn=_capture))
    memory = AgentMemory(max_runs=2)
    orchestrator = CentralOrchestrator(registry=registry, memory=memory)
    for i in range(3):
        await orchestrator.execute(
            project_id="proj_memory",
            project_path=None,
            instruction=f"run {i}",
            requested_agents=["alpha"],
        )
    assert seen_memory[0] == []
    assert seen_memory[1][0]["instruction"] == "run 0"
    assert seen_memory[1][0]["agent_statuses"] == {"alpha": AgentStatus.COMPLETED.value}
    assert [r["instruction"] for r in memory.recent("proj_memory")] == ["run 1", "run 2"]
    assert memory.recent("other_project") == []


async def test_independent_specialists_run_as_parallel_langgraph_branches() -> None:
    async def _slow(agent_input: AgentInput) -> AgentOutput:
        await asyncio.sleep(0.3)
        return AgentOutput(
            agent_id=str(agent_input.parameters.get("_agent", "x")),
            status=AgentStatus.COMPLETED,
            project_id=agent_input.project_id,
        )

    registry = AgentRegistry()
    for aid in ("branch_a", "branch_b", "branch_c"):
        registry.register(_StubAgent(aid, fn=_slow))
    orchestrator = CentralOrchestrator(registry=registry)
    graph_nodes = set(orchestrator._graph.get_graph().nodes)
    assert {"run_specialist", "join_specialists"} <= graph_nodes
    assert "parallel_specialists" not in graph_nodes

    started = time.perf_counter()
    result = await orchestrator.execute(
        project_id="proj_fanout",
        project_path=None,
        instruction="fan out",
        requested_agents=["branch_c", "branch_a", "branch_b"],
    )
    elapsed = time.perf_counter() - started
    assert set(result["agent_outputs"]) == {"branch_a", "branch_b", "branch_c"}
    assert elapsed < 0.8
    assert "branch_results" not in result or result["branch_results"] == []


def test_progress_does_not_count_retried_timeout_as_finished() -> None:
    from agent_engine.observability import progress_from_events

    events = [
        {"event": "agent_started", "agent_id": "slow"},
        {"event": "agent_timed_out", "agent_id": "slow"},
        {"event": "agent_retry_scheduled", "agent_id": "slow"},
    ]
    mid = progress_from_events(events, ["slow"])
    assert mid["finished_agents"] == 0
    assert mid["percent"] == 0.0

    done = progress_from_events([*events, {"event": "agent_completed", "agent_id": "slow"}], ["slow"])
    assert done["finished_agents"] == 1
    assert done["percent"] == 100.0


async def test_invalid_retry_or_timeout_parameter_raises_validation_error() -> None:
    orchestrator = CentralOrchestrator(registry=AgentRegistry())
    with pytest.raises(ValidationError, match="Invalid retry/timeout parameter"):
        await orchestrator.execute(
            project_id="proj_bad_param",
            project_path=None,
            instruction="test",
            parameters={"max_retries": "not-an-int"},
        )
