"""Tests for AgentRegistry, Pydantic contracts, ModelRouter, and LangGraph CentralOrchestrator."""

from pathlib import Path

from agent_engine.model_router.router import ModelRouter
from agent_engine.orchestrator.graph import CentralOrchestrator
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry
from shared.enums import AgentStatus


def test_agent_registry_and_topological_plan() -> None:
    registry = register_default_agents(AgentRegistry())
    descriptors = registry.list_descriptors()
    assert len(descriptors) == 14

    plan = registry.resolve_execution_plan(["documentation", "code_review"])
    assert plan.index("project_analysis") < plan.index("rag_discovery")
    assert plan.index("rag_discovery") < plan.index("documentation")
    assert plan.index("code_analysis") < plan.index("code_review")


async def test_model_router_reports_unconfigured_cloud_honestly() -> None:
    router = ModelRouter()
    avail = await router.check_availability()
    assert "ollama" in avail["providers"]
    assert "openai" in avail["providers"]
    res = await router.generate("hello", provider="openai", allow_fallback=False)
    # Unless user intentionally set OPENAI_API_KEY in env, it reports not configured without crashing
    if not res["available"]:
        assert "not configured" in res["error"].lower()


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
