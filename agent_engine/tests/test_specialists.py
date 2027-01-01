"""Focused unit tests covering all 15 specialist agents and named workflows."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from agent_engine.agents.agent_discovery.agent import AgentDiscoveryAgent
from agent_engine.agents.code_analysis.agent import CodeAnalysisAgent
from agent_engine.agents.code_generation.agent import CodeGenerationAgent
from agent_engine.agents.code_review.agent import CodeReviewAgent
from agent_engine.agents.debugging.agent import DebuggingAgent
from agent_engine.agents.devops.agent import DevOpsAgent
from agent_engine.agents.documentation.agent import DocumentationAgent
from agent_engine.agents.llm_discovery.agent import LlmDiscoveryAgent
from agent_engine.agents.project_analysis.agent import ProjectAnalysisAgent
from agent_engine.agents.project_generation.agent import ProjectGenerationAgent
from agent_engine.agents.rag_discovery.agent import RagDiscoveryAgent
from agent_engine.agents.refactoring.agent import RefactoringAgent
from agent_engine.agents.security.agent import SecurityAgent
from agent_engine.agents.technology_detection.agent import TechnologyDetectionAgent
from agent_engine.agents.testing.agent import TestingAgent as QaTestingAgent
from agent_engine.model_router.router import ModelRouter
from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.providers.base import LLMProviderAdapter, build_error_response
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry
from agent_engine.tools.shared_tools import SharedAgentToolbox
from agent_engine.workflows.definitions import NAMED_WORKFLOWS, resolve_workflow_agents
from shared.contracts.agent_interface import AgentInput
from shared.enums import AgentStatus, EvidenceStatus, SeverityLevel
from shared.exceptions import ValidationError
from shared.schemas import (
    Citation,
    CodeAnalysisReport,
    DevOpsActionProposal,
    EvidenceItem,
    Finding,
    IndexingSummary,
    IntelligenceReport,
    RetrievalResponse,
    SecurityScanReport,
)
from shared.schemas import TestRunReport as QaTestRunReport


class _RecordingProvider(LLMProviderAdapter):
    def __init__(self, *, response: dict[str, Any] | None = None) -> None:
        self._response = response
        self.calls: list[dict[str, Any]] = []

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def default_model(self) -> str:
        return "llama3.2"

    def is_configured(self) -> bool:
        return True

    async def check_availability(self) -> dict[str, Any]:
        return {"provider": "ollama", "configured": True, "reachable": True}

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model": model,
                "temperature": temperature,
                "timeout_seconds": timeout_seconds,
            }
        )
        if self._response is not None:
            return self._response
        return {
            "available": True,
            "provider": "ollama",
            "model": model or "llama3.2",
            "text": "synthesized-output",
        }


def _make_input(
    *,
    project_path: str | None = None,
    instruction: str = "Analyze project",
    context: dict[str, Any] | None = None,
    parameters: dict[str, Any] | None = None,
) -> AgentInput:
    return AgentInput(
        project_id="proj_spec_1",
        task_id="task_spec_1",
        instruction=instruction,
        project_path=project_path,
        context=context or {},
        parameters=parameters or {},
    )


def _sample_evidence() -> EvidenceItem:
    return EvidenceItem(
        source="app.py",
        file_path="app.py",
        line_start=1,
        line_end=3,
        snippet="app = FastAPI()",
        collector="test",
    )


async def test_intelligence_subset_agents_block_when_workspace_missing() -> None:
    intel_mock = MagicMock()
    toolbox = SharedAgentToolbox(intelligence=intel_mock)
    agents = [
        ProjectAnalysisAgent(toolbox=toolbox),
        TechnologyDetectionAgent(toolbox=toolbox),
        LlmDiscoveryAgent(toolbox=toolbox),
        AgentDiscoveryAgent(toolbox=toolbox),
    ]
    for agent in agents:
        out = await agent.execute(_make_input(project_path=None))
        assert out.status == AgentStatus.BLOCKED
        assert out.errors
    intel_mock.analyze_project.assert_not_called()


async def test_project_analysis_forwards_evidence_and_warnings(tmp_path: Path) -> None:
    finding = Finding(
        id="f1",
        title="FastAPI detected",
        description="Found FastAPI import",
        category="framework",
        severity=SeverityLevel.INFO,
        evidence_status=EvidenceStatus.SOURCE_CONFIRMED,
        evidence=[_sample_evidence()],
    )
    report = IntelligenceReport(
        project_id="proj_spec_1",
        project_path=str(tmp_path),
        architecture_summary="Simple FastAPI app.",
        findings=[finding],
        warnings=["Skipped binary asset."],
    )
    intel_mock = MagicMock()
    intel_mock.analyze_project.return_value = report
    toolbox = SharedAgentToolbox(intelligence=intel_mock)

    out = await ProjectAnalysisAgent(toolbox=toolbox).execute(
        _make_input(project_path=str(tmp_path))
    )
    assert out.status == AgentStatus.COMPLETED
    assert len(out.evidence) == 1
    assert out.metadata["warnings"] == ["Skipped binary asset."]


async def test_rag_discovery_and_code_analysis_report_errors_honestly(tmp_path: Path) -> None:
    intel_mock = MagicMock()
    intel_mock.analyze_project.return_value = IntelligenceReport(
        project_id="proj_spec_1",
        project_path=str(tmp_path),
    )
    knowledge_mock = MagicMock()
    knowledge_mock.ingest_project.return_value = IndexingSummary(
        project_id="proj_spec_1",
        indexed_files=1,
        total_chunks=2,
        embedding_provider="test",
        vector_store="in_memory",
        errors=["Failed to parse bad.py"],
    )
    code_mock = MagicMock()
    code_mock.analyze_project.return_value = CodeAnalysisReport(
        project_id="proj_spec_1",
        files_analyzed=0,
        errors=["SyntaxError in app.py"],
    )
    toolbox = SharedAgentToolbox(
        intelligence=intel_mock,
        knowledge=knowledge_mock,
        code_engine=code_mock,
    )

    rag_out = await RagDiscoveryAgent(toolbox=toolbox).execute(
        _make_input(project_path=str(tmp_path))
    )
    assert rag_out.status == AgentStatus.PARTIALLY_COMPLETED
    assert rag_out.errors == ["Failed to parse bad.py"]

    code_out = await CodeAnalysisAgent(toolbox=toolbox).execute(
        _make_input(project_path=str(tmp_path))
    )
    assert code_out.status == AgentStatus.FAILED
    assert code_out.errors == ["SyntaxError in app.py"]


async def test_security_testing_and_devops_agents_report_real_status(tmp_path: Path) -> None:
    sec_mock = MagicMock()
    sec_mock.scan_project.return_value = SecurityScanReport(
        project_id="proj_spec_1",
        scanners_executed=[],
        scanners_unavailable={"bandit": "not installed"},
        status=EvidenceStatus.BLOCKED,
    )
    sec_mock.run_tests.return_value = QaTestRunReport(
        project_id="proj_spec_1",
        runner="docker",
        executed=False,
        status=EvidenceStatus.BLOCKED,
        output="Docker daemon not available",
    )
    sec_mock.generate_test_drafts.return_value = {"drafts": "not-a-list"}

    devops_mock = MagicMock()
    devops_mock.inspect_repository.return_value = {
        "docker": {"dockerfiles": ["Dockerfile"]},
        "ci_cd": {"workflows": [".github/workflows/ci.yml"]},
    }
    devops_mock.prepare_deployment_plan.return_value = DevOpsActionProposal(
        project_id="proj_spec_1",
        action_type="deploy",
        target="flyio",
        requires_approval=True,
    )

    toolbox = SharedAgentToolbox(security_qa=sec_mock, devops=devops_mock)

    sec_out = await SecurityAgent(toolbox=toolbox).execute(_make_input(project_path=str(tmp_path)))
    assert sec_out.status == AgentStatus.BLOCKED
    assert sec_out.errors
    assert sec_out.metadata["scanners_unavailable"] == {"bandit": "not installed"}

    test_out = await QaTestingAgent(toolbox=toolbox).execute(
        _make_input(project_path=str(tmp_path), parameters={"target_file": "app.py"})
    )
    assert test_out.status == AgentStatus.BLOCKED
    assert "Docker daemon not available" in test_out.errors[0]
    assert "Draft templates generated: 0." in test_out.summary
    sec_mock.generate_test_drafts.assert_called_once_with(
        "proj_spec_1", tmp_path, target_file="app.py"
    )

    devops_out = await DevOpsAgent(toolbox=toolbox).execute(
        _make_input(
            project_path=str(tmp_path),
            parameters={"provider": "ollama", "deploy_provider": "flyio"},
        )
    )
    assert devops_out.status == AgentStatus.COMPLETED
    assert devops_out.metadata["deploy_provider"] == "flyio"
    assert devops_out.metadata["requires_approval"] is True
    devops_mock.prepare_deployment_plan.assert_called_once_with("proj_spec_1", "flyio")


async def test_dependent_agents_surface_upstream_failures() -> None:
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.return_value = RetrievalResponse(
        project_id="proj_spec_1",
        query="q",
        citations=[
            Citation(
                project_id="proj_spec_1",
                document_id="d1",
                file_path="app.py",
                line_start=1,
                line_end=5,
                chunk_id="c1",
                score=0.9,
                excerpt="def main(): pass",
                content_hash="abc",
            )
        ],
        warnings=["Using fallback retriever."],
    )
    toolbox = SharedAgentToolbox(knowledge=knowledge_mock)
    ctx = {
        "agent_outputs": {
            "code_analysis": {"status": "failed", "errors": ["AST crash"]},
            "rag_discovery": {"status": "blocked", "errors": ["No workspace"]},
        }
    }

    review_out = await CodeReviewAgent(toolbox=toolbox).execute(_make_input(context=ctx))
    assert review_out.status == AgentStatus.PARTIALLY_COMPLETED
    assert len(review_out.errors) == 2
    assert review_out.metadata["warnings"] == ["Using fallback retriever."]

    debug_out = await DebuggingAgent(toolbox=toolbox).execute(_make_input(context=ctx))
    assert debug_out.status == AgentStatus.PARTIALLY_COMPLETED
    assert "code_analysis" in debug_out.errors[0]

    refactor_out = await RefactoringAgent(toolbox=toolbox).execute(_make_input(context=ctx))
    assert refactor_out.status == AgentStatus.PARTIALLY_COMPLETED
    assert "code_analysis" in refactor_out.errors[0]


async def test_documentation_and_project_generation_forward_llm_options() -> None:
    provider = _RecordingProvider()
    router = ModelRouter(
        adapters=[provider],
        default_provider="ollama",
        agent_model_routes={"project_generation": ("ollama", "codellama")},
    )
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.return_value = RetrievalResponse(
        project_id="proj_spec_1",
        query="arch",
    )
    toolbox = SharedAgentToolbox(knowledge=knowledge_mock, model_router=router)

    doc_out = await DocumentationAgent(toolbox=toolbox).execute(
        _make_input(
            context={"intelligence_report": {"architecture_summary": "Verified summary."}},
            parameters={"provider": "ollama", "model": "mistral", "temperature": 0.3},
        )
    )
    assert doc_out.status == AgentStatus.COMPLETED
    assert doc_out.artifacts["llm_synthesized"] is True
    assert doc_out.metadata["llm_model"] == "mistral"
    assert doc_out.metadata["llm_metering"]["provider"] == "ollama"
    assert doc_out.metadata["llm_metering"]["usage"]["measured"] is False
    assert provider.calls[0]["model"] == "mistral"
    assert provider.calls[0]["temperature"] == 0.3
    assert "UNTRUSTED" in provider.calls[0]["prompt"].upper()

    gen_out = await ProjectGenerationAgent(toolbox=toolbox).execute(
        _make_input(
            instruction="Build a CLI tool",
            parameters={"allow_fallback": False},
        )
    )
    assert gen_out.status == AgentStatus.COMPLETED
    assert gen_out.artifacts["model"] == "codellama"
    assert gen_out.metadata["llm_metering"]["model"] == "codellama"
    assert provider.calls[1]["model"] == "codellama"

    failing_provider = _RecordingProvider(
        response=build_error_response(
            provider="ollama",
            model="llama3.2",
            error="model missing",
            error_type="model_unavailable",
        )
    )
    fail_toolbox = SharedAgentToolbox(
        knowledge=knowledge_mock,
        model_router=ModelRouter(adapters=[failing_provider], default_provider="ollama"),
    )
    doc_fallback = await DocumentationAgent(toolbox=fail_toolbox).execute(
        _make_input(context={"intelligence_report": {"architecture_summary": "Plain summary."}})
    )
    assert doc_fallback.status == AgentStatus.COMPLETED
    assert doc_fallback.artifacts["llm_synthesized"] is False
    assert doc_fallback.artifacts["documentation_markdown"] == "Plain summary."
    assert doc_fallback.metadata["llm_error_type"] == "model_unavailable"

    gen_blocked = await ProjectGenerationAgent(toolbox=fail_toolbox).execute(
        _make_input(instruction="Build an API")
    )
    assert gen_blocked.status == AgentStatus.BLOCKED
    assert gen_blocked.metadata["llm_error_type"] == "model_unavailable"


async def test_named_workflows_and_orchestrator_routing(tmp_path: Path) -> None:
    assert "full_analysis" in NAMED_WORKFLOWS
    assert resolve_workflow_agents("security_audit") == ["project_analysis", "security"]

    with pytest.raises(ValidationError, match="Unknown workflow"):
        resolve_workflow_agents("does_not_exist")

    (tmp_path / "main.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    orchestrator = CentralOrchestrator(registry=register_default_agents(AgentRegistry()))
    result = await orchestrator.execute(
        project_id="proj_named_wf",
        project_path=str(tmp_path),
        instruction="Run security audit",
        workflow_name="security_audit",
    )
    assert result["routing_reason"] == "named_workflow:security_audit"
    assert set(result["agent_outputs"].keys()) == {"project_analysis", "security"}
    assert result["status"] == AgentStatus.COMPLETED.value


async def test_full_default_workflow_executes_all_twelve_agents(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n",
        encoding="utf-8",
    )
    orchestrator = CentralOrchestrator(registry=register_default_agents(AgentRegistry()))
    result = await orchestrator.execute(
        project_id="proj_full_wf",
        project_path=str(tmp_path),
        instruction="Run full analysis",
        workflow_name="full_analysis",
    )
    expected = set(NAMED_WORKFLOWS["full_analysis"])
    assert result["routing_reason"] == "named_workflow:full_analysis"
    assert set(result["agent_outputs"].keys()) == expected
    assert result["evaluation_summary"]["agents_executed"] == len(expected)
    assert result["evaluation_summary"]["contract_invalid_count"] == 0


async def test_blocking_domain_call_does_not_defeat_orchestrator_timeout(tmp_path: Path) -> None:
    import time

    from agent_engine.orchestrator.graph import CentralOrchestrator as _Orchestrator

    intelligence = MagicMock()

    def _slow_analyze(project_id: str, path: Path) -> IntelligenceReport:
        time.sleep(1.5)
        return IntelligenceReport(project_id=project_id, project_path=str(path))

    intelligence.analyze_project.side_effect = _slow_analyze
    registry = AgentRegistry()
    registry.register(ProjectAnalysisAgent(toolbox=SharedAgentToolbox(intelligence=intelligence)))
    orchestrator = _Orchestrator(registry=registry, default_timeout_seconds=0.2)

    start = time.perf_counter()
    result = await orchestrator.execute(
        project_id="proj_blocking",
        project_path=str(tmp_path),
        instruction="Analyze project",
        requested_agents=["project_analysis"],
    )
    elapsed = time.perf_counter() - start

    output = result["agent_outputs"]["project_analysis"]
    assert output["status"] == AgentStatus.FAILED.value
    assert output["metadata"]["timed_out"] is True
    assert elapsed < 1.2


async def test_code_generation_proposes_diffs_without_writing(tmp_path: Path) -> None:
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    llm_text = "```python path=calc.py\ndef add(a, b):\n    return a + b\n```\nFix operator.\n"
    provider = _RecordingProvider(
        response={"available": True, "provider": "ollama", "model": "m", "text": llm_text}
    )
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.return_value = RetrievalResponse(
        project_id="proj_spec_1", query="q"
    )
    toolbox = SharedAgentToolbox(
        knowledge=knowledge_mock,
        model_router=ModelRouter(adapters=[provider], default_provider="ollama"),
    )
    ctx = {
        "agent_outputs": {
            "debugging": {
                "status": "completed",
                "summary": "add() subtracts",
                "findings": [{"title": "Wrong operator", "description": "uses -"}],
            }
        }
    }
    out = await CodeGenerationAgent(toolbox=toolbox).execute(
        _make_input(
            project_path=str(tmp_path),
            instruction="Fix add()",
            context=ctx,
            parameters={"target_files": ["calc.py", "../etc/passwd"]},
        )
    )
    assert out.status == AgentStatus.PARTIALLY_COMPLETED
    assert any("../etc/passwd" in e for e in out.errors)
    change = out.artifacts["proposed_changes"][0]
    assert change["file_path"] == "calc.py"
    assert "+    return a + b" in change["diff"]
    assert change["applied"] is False
    assert out.metadata["requires_approval"] is True
    assert "Wrong operator" in provider.calls[0]["prompt"]
    assert "return a - b" in provider.calls[0]["prompt"]
    assert (tmp_path / "calc.py").read_text(encoding="utf-8").endswith("a - b\n")


async def test_code_generation_blocks_without_llm_and_fails_without_blocks(
    tmp_path: Path,
) -> None:
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.side_effect = RuntimeError("index missing")
    failing = _RecordingProvider(
        response=build_error_response(
            provider="ollama", model="m", error="down", error_type="unreachable"
        )
    )
    blocked = await CodeGenerationAgent(
        toolbox=SharedAgentToolbox(
            knowledge=knowledge_mock,
            model_router=ModelRouter(adapters=[failing], default_provider="ollama"),
        )
    ).execute(_make_input(project_path=str(tmp_path), instruction="Add a helper"))
    assert blocked.status == AgentStatus.BLOCKED
    assert blocked.artifacts == {}
    assert "down" in blocked.errors[-1]

    no_blocks = await CodeGenerationAgent(
        toolbox=SharedAgentToolbox(
            knowledge=knowledge_mock,
            model_router=ModelRouter(adapters=[_RecordingProvider()], default_provider="ollama"),
        )
    ).execute(_make_input(project_path=str(tmp_path), instruction="Add a helper"))
    assert no_blocks.status == AgentStatus.FAILED
    assert no_blocks.artifacts["proposed_changes"] == []
    assert no_blocks.artifacts["raw_response"] == "synthesized-output"
    assert "index missing" in no_blocks.metadata["warnings"][0]

    missing = await CodeGenerationAgent().execute(_make_input(instruction="x"))
    assert missing.status == AgentStatus.BLOCKED


def test_bug_fix_workflow_orders_code_generation_after_review() -> None:
    plan = resolve_workflow_agents("bug_fix")
    assert plan.index("code_generation") > plan.index("code_review") > plan.index("debugging")


async def test_debugging_maps_traceback_frames_to_project_source(tmp_path: Path) -> None:
    from code_engine.service import CodeEngineService

    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "calc.py").write_text(
        "def div(a, b):\n    return a / b\n\n\nprint(div(1, 0))\n", encoding="utf-8"
    )
    traceback_text = (
        "Traceback (most recent call last):\n"
        f'  File "{tmp_path / "pkg" / "calc.py"}", line 5, in <module>\n'
        "    print(div(1, 0))\n"
        '  File "pkg/calc.py", line 2, in div\n'
        "    return a / b\n"
        '  File "/usr/lib/python3.12/outside.py", line 9, in other\n'
        "    pass\n"
        "ZeroDivisionError: division by zero\n"
    )
    toolbox = SharedAgentToolbox(code_engine=CodeEngineService())
    out = await DebuggingAgent(toolbox=toolbox).execute(
        _make_input(project_path=str(tmp_path), parameters={"traceback_text": traceback_text})
    )
    assert out.status == AgentStatus.COMPLETED
    frames = out.artifacts["project_frames"]
    assert [f["project_file"] for f in frames] == ["pkg/calc.py", "pkg/calc.py"]
    assert out.artifacts["innermost_project_frame"]["line"] == 2
    assert "return a / b" in frames[-1]["context"]
    assert "pkg/calc.py:2" in out.summary


async def test_testing_agent_interprets_supplied_pytest_report(tmp_path: Path) -> None:
    from shared.schemas import TestRunReport

    qa = MagicMock()
    qa.run_tests.return_value = TestRunReport(
        project_id="proj_spec_1",
        runner="pytest",
        executed=True,
        status=EvidenceStatus.RUNTIME_VERIFIED,
    )
    qa.generate_test_drafts.return_value = {"drafts": []}
    out = await QaTestingAgent(toolbox=SharedAgentToolbox(security_qa=qa)).execute(
        _make_input(
            project_path=str(tmp_path),
            parameters={"test_report": "FAILED t.py::test_x - boom\n== 1 failed in 0.1s ==\n"},
        )
    )
    analysis = out.artifacts["supplied_report_analysis"]
    assert analysis["failed"] == 1
    assert analysis["failures"][0]["test"] == "t.py::test_x"
    assert "Supplied report: passed=0, failed=1" in out.summary

    garbage = await QaTestingAgent(toolbox=SharedAgentToolbox(security_qa=qa)).execute(
        _make_input(project_path=str(tmp_path), parameters={"test_report": "no summary"})
    )
    assert "no recognizable pytest summary" in garbage.errors[0]


async def test_documentation_doc_types_fall_back_to_verified_facts() -> None:
    failing = _RecordingProvider(
        response=build_error_response(
            provider="ollama", model="m", error="down", error_type="unreachable"
        )
    )
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.return_value = RetrievalResponse(
        project_id="proj_spec_1", query="q"
    )
    toolbox = SharedAgentToolbox(
        knowledge=knowledge_mock,
        model_router=ModelRouter(adapters=[failing], default_provider="ollama"),
    )
    intel = {
        "architecture_summary": "FastAPI service.",
        "languages": [{"name": "Python"}],
        "frameworks": [{"name": "FastAPI"}],
    }
    readme = await DocumentationAgent(toolbox=toolbox).execute(
        _make_input(context={"intelligence_report": intel}, parameters={"doc_type": "readme"})
    )
    doc = readme.artifacts["documentation_markdown"]
    assert readme.artifacts["doc_type"] == "readme"
    assert "## Languages\n- Python" in doc and "## Frameworks\n- FastAPI" in doc
    assert "Databases" not in doc
    query = knowledge_mock.retrieve_context.call_args.args[1]
    assert "usage" in query

    unknown = await DocumentationAgent(toolbox=toolbox).execute(
        _make_input(context={"intelligence_report": intel}, parameters={"doc_type": "poem"})
    )
    assert unknown.artifacts["doc_type"] == "summary"
    assert unknown.status == AgentStatus.PARTIALLY_COMPLETED
    assert "Unknown doc_type" in unknown.errors[0]


async def test_code_review_merges_quality_duplication_and_security_findings() -> None:
    knowledge_mock = MagicMock()
    knowledge_mock.retrieve_context.return_value = RetrievalResponse(
        project_id="proj_spec_1", query="q"
    )
    ctx = {
        "agent_outputs": {
            "code_analysis": {
                "status": "completed",
                "findings": [
                    {"category": "duplicate_code", "title": "dup"},
                    {"category": "syntax_error", "title": "bad"},
                    {"category": "inventory", "title": "ignored"},
                ],
            },
            "rag_discovery": {"status": "completed"},
            "security": {
                "status": "completed",
                "findings": [{"category": "secret_exposure", "title": "key"}],
            },
        }
    }
    out = await CodeReviewAgent(toolbox=SharedAgentToolbox(knowledge=knowledge_mock)).execute(
        _make_input(context=ctx)
    )
    assert out.status == AgentStatus.COMPLETED
    assert out.artifacts["category_counts"] == {
        "duplicate_code": 1,
        "syntax_error": 1,
        "secret_exposure": 1,
    }
    assert len(out.artifacts["security_concerns"]) == 1
    assert "1 security concern(s)" in out.summary
