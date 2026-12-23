"""Central LangGraph StateGraph orchestrator coordinating all specialist agents."""

from __future__ import annotations

import asyncio
import uuid
from functools import lru_cache
from typing import Any

from langgraph.graph import END, START, StateGraph

from agent_engine.checkpoints.approval import requires_human_approval
from agent_engine.evaluation.evaluator import evaluate_agent_output
from agent_engine.registry.bootstrap import register_default_agents
from agent_engine.registry.registry import AgentRegistry, get_agent_registry
from agent_engine.state.workflow_state import WorkflowState
from agent_engine.workflows.definitions import (
    DEFAULT_ANALYSIS_WORKFLOW,
    DEPENDENT_SPECIALISTS,
    DISCOVERY_FANOUT_AGENTS,
    PARALLEL_SPECIALISTS,
)
from shared.contracts.agent_interface import AgentInput
from shared.enums import AgentStatus
from shared.utilities import validate_project_id


class CentralOrchestrator:
    """Single central LangGraph orchestrator for CodeLens AI."""

    def __init__(self, registry: AgentRegistry | None = None) -> None:
        self.registry = registry or register_default_agents(get_agent_registry())
        self._graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(WorkflowState)
        builder.add_node("plan", self._plan_node)
        builder.add_node("discovery_stage", self._discovery_stage_node)
        builder.add_node("parallel_specialists", self._parallel_specialists_node)
        builder.add_node("dependent_specialists", self._dependent_specialists_node)
        builder.add_node("aggregate", self._aggregate_node)

        builder.add_edge(START, "plan")
        builder.add_conditional_edges(
            "plan",
            self._route_after_plan,
            {
                "discovery": "discovery_stage",
                "dependent_only": "dependent_specialists",
            },
        )
        builder.add_edge("discovery_stage", "parallel_specialists")
        builder.add_edge("parallel_specialists", "dependent_specialists")
        builder.add_edge("dependent_specialists", "aggregate")
        builder.add_edge("aggregate", END)
        return builder.compile()

    def _route_after_plan(self, state: WorkflowState) -> str:
        plan = state.get("execution_plan", [])
        if plan == ["project_generation"]:
            return "dependent_only"
        return "discovery"

    async def _plan_node(self, state: WorkflowState) -> dict[str, Any]:
        requested = state.get("requested_agents") or list(DEFAULT_ANALYSIS_WORKFLOW)
        plan = self.registry.resolve_execution_plan(requested)
        return {
            "execution_plan": plan,
            "agent_outputs": dict(state.get("agent_outputs", {})),
            "errors": list(state.get("errors", [])),
            "approval_required": False,
        }

    async def _run_single_agent(
        self, agent_id: str, state: WorkflowState
    ) -> tuple[str, dict[str, Any]]:
        agent = self.registry.get(agent_id)
        agent_input = AgentInput(
            project_id=state["project_id"],
            task_id=state["task_id"],
            instruction=state["instruction"],
            project_path=state.get("project_path"),
            context={
                "intelligence_report": state.get("intelligence_report"),
                "agent_outputs": state.get("agent_outputs", {}),
            },
            parameters=state.get("parameters", {}),
            timeout_seconds=agent.descriptor.timeout_seconds,
        )
        output = await agent.execute(agent_input)
        return agent_id, output.model_dump(mode="json")

    async def _discovery_stage_node(self, state: WorkflowState) -> dict[str, Any]:
        plan = state.get("execution_plan", [])
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))
        intel_report = state.get("intelligence_report")
        rag_indexed = bool(state.get("rag_indexed", False))

        if "project_analysis" in plan:
            aid, out = await self._run_single_agent("project_analysis", state)
            outputs[aid] = out
            errors.extend(out.get("errors", []))
            intel_report = out.get("artifacts", {}).get("intelligence_report")

        next_state: WorkflowState = {
            **state,
            "agent_outputs": outputs,
            "intelligence_report": intel_report,
        }
        fanout_targets = [aid for aid in DISCOVERY_FANOUT_AGENTS if aid in plan]
        if fanout_targets:
            results = await asyncio.gather(
                *(self._run_single_agent(aid, next_state) for aid in fanout_targets)
            )
            for aid, out in results:
                outputs[aid] = out
                errors.extend(out.get("errors", []))
                if aid == "rag_discovery" and out.get("status") == AgentStatus.COMPLETED.value:
                    rag_indexed = True

        return {
            "agent_outputs": outputs,
            "intelligence_report": intel_report,
            "rag_indexed": rag_indexed,
            "errors": errors,
        }

    async def _parallel_specialists_node(self, state: WorkflowState) -> dict[str, Any]:
        plan = state.get("execution_plan", [])
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))

        targets = [aid for aid in PARALLEL_SPECIALISTS if aid in plan]
        if targets:
            results = await asyncio.gather(
                *(self._run_single_agent(aid, state) for aid in targets)
            )
            for aid, out in results:
                outputs[aid] = out
                errors.extend(out.get("errors", []))

        approval_gate = requires_human_approval(
            "production_deploy" if "devops" in targets else "analysis",
            state.get("parameters"),
        )
        return {
            "agent_outputs": outputs,
            "errors": errors,
            "approval_required": bool(approval_gate["requires_approval"]),
        }

    async def _dependent_specialists_node(self, state: WorkflowState) -> dict[str, Any]:
        plan = state.get("execution_plan", [])
        outputs = dict(state.get("agent_outputs", {}))
        errors = list(state.get("errors", []))

        targets = [aid for aid in DEPENDENT_SPECIALISTS if aid in plan]
        if targets:
            results = await asyncio.gather(
                *(self._run_single_agent(aid, state) for aid in targets)
            )
            for aid, out in results:
                outputs[aid] = out
                errors.extend(out.get("errors", []))

        return {"agent_outputs": outputs, "errors": errors}

    async def _aggregate_node(self, state: WorkflowState) -> dict[str, Any]:
        outputs = state.get("agent_outputs", {})
        evaluations = {aid: evaluate_agent_output(out) for aid, out in outputs.items()}

        statuses = {out.get("status") for out in outputs.values()}
        if not outputs:
            overall = AgentStatus.COMPLETED
        elif statuses == {AgentStatus.COMPLETED.value}:
            overall = AgentStatus.COMPLETED
        elif AgentStatus.FAILED.value in statuses and AgentStatus.COMPLETED.value not in statuses:
            overall = AgentStatus.FAILED
        elif AgentStatus.BLOCKED.value in statuses and AgentStatus.COMPLETED.value not in statuses:
            overall = AgentStatus.BLOCKED
        else:
            overall = AgentStatus.PARTIALLY_COMPLETED

        summary_parts = [
            f"{aid}: {out.get('status')} — {out.get('summary', '')}"
            for aid, out in outputs.items()
        ]
        return {
            "status": overall.value,
            "summary": f"Executed {len(outputs)} agent(s). " + " | ".join(summary_parts[:6]),
            "agent_outputs": {
                aid: {**out, "evaluation": evaluations[aid]} for aid, out in outputs.items()
            },
        }

    async def execute(
        self,
        *,
        project_id: str,
        project_path: str | None,
        instruction: str,
        requested_agents: list[str] | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        initial_state: WorkflowState = {
            "project_id": pid,
            "project_path": project_path or "",
            "task_id": uuid.uuid4().hex[:16],
            "instruction": instruction,
            "requested_agents": requested_agents or list(DEFAULT_ANALYSIS_WORKFLOW),
            "execution_plan": [],
            "parameters": parameters or {},
            "agent_outputs": {},
            "intelligence_report": None,
            "rag_indexed": False,
            "approval_required": False,
            "errors": [],
            "summary": "",
            "status": AgentStatus.RUNNING.value,
        }
        return await self._graph.ainvoke(initial_state)


@lru_cache(maxsize=1)
def get_orchestrator() -> CentralOrchestrator:
    return CentralOrchestrator()
