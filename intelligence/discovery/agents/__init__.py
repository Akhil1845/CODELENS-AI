"""Agent and MCP discovery package."""

from intelligence.discovery.agents.detector import (
    AgentDetectionDiagnostics,
    AgentDetectionResult,
    detect_agents,
    detect_agents_with_diagnostics,
)

__all__ = [
    "AgentDetectionDiagnostics",
    "AgentDetectionResult",
    "detect_agents",
    "detect_agents_with_diagnostics",
]
