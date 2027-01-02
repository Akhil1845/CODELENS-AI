"""Registers all 15 CodeLens AI specialist agents into the central AgentRegistry."""

from __future__ import annotations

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
from agent_engine.agents.testing.agent import TestingAgent
from agent_engine.registry.registry import AgentRegistry, get_agent_registry


def register_default_agents(registry: AgentRegistry | None = None) -> AgentRegistry:
    """Register every specialist agent idempotently."""
    target = registry or get_agent_registry()
    agents = [
        ProjectAnalysisAgent(),
        TechnologyDetectionAgent(),
        LlmDiscoveryAgent(),
        AgentDiscoveryAgent(),
        RagDiscoveryAgent(),
        CodeAnalysisAgent(),
        DebuggingAgent(),
        SecurityAgent(),
        TestingAgent(),
        DocumentationAgent(),
        ProjectGenerationAgent(),
        CodeGenerationAgent(),
        CodeReviewAgent(),
        RefactoringAgent(),
        DevOpsAgent(),
    ]
    for agent in agents:
        target.register(agent, replace=True)
    return target
