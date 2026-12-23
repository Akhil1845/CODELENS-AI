"""AI Agent orchestration discovery requiring real agent/graph constructs (never class name alone)."""

from __future__ import annotations

import re

from intelligence.detectors.pattern_matcher import DetectionRule, evaluate_detection_rules
from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import DeclaredDependency
from shared.schemas import TechnologyMatch

_AGENT_RULES: tuple[DetectionRule, ...] = (
    DetectionRule(
        name="LangGraph Orchestrator",
        category="ai_agent_framework",
        source_patterns=(
            re.compile(r"\bStateGraph\(|\.add_node\(|\.add_edge\(|\.compile\("),
        ),
        dependency_names=("langgraph",),
        extensions=(".py", ".ts", ".js"),
        notes="Confirmed stateful graph orchestration primitives.",
    ),
    DetectionRule(
        name="CodeLens BaseAgent Specialist",
        category="ai_agent_implementation",
        source_patterns=(
            re.compile(r"class\s+\w+\(BaseAgent\):"),
        ),
        extensions=(".py",),
        notes="Confirmed subclass implementing shared BaseAgent contract.",
    ),
    DetectionRule(
        name="LangChain AgentExecutor",
        category="ai_agent_framework",
        source_patterns=(
            re.compile(r"\bAgentExecutor\(|\bcreate_tool_calling_agent\(|\bcreate_react_agent\("),
        ),
        dependency_names=("langchain",),
        extensions=(".py",),
    ),
    DetectionRule(
        name="CrewAI / AutoGen",
        category="ai_agent_framework",
        source_patterns=(
            re.compile(r"\bfrom\s+crewai\b.*\bCrew\(|\bfrom\s+autogen\b.*\bAssistantAgent\("),
        ),
        dependency_names=("crewai", "pyautogen"),
        extensions=(".py",),
    ),
)


def detect_agents(
    files: list[ScannedFile], deps: list[DeclaredDependency]
) -> list[TechnologyMatch]:
    """Identify AI agents strictly via orchestration/contract evidence, never mere naming."""
    return evaluate_detection_rules(files, deps, _AGENT_RULES, collector="agent_detector")
