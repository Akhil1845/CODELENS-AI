"""Evidence-backed intelligence report builder."""

from __future__ import annotations

from shared.enums import EvidenceStatus, SeverityLevel
from shared.schemas import Finding, IntelligenceReport, TechnologyMatch


def build_intelligence_findings(report: IntelligenceReport) -> list[Finding]:
    """Emit transparent summary findings noting confirmed components and absence of unverified ones."""
    findings: list[Finding] = []
    if not report.llms:
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:no_llm",
                title="No LLM integration detected",
                description="Static inspection found neither active LLM API invocations nor LLM SDK dependencies.",
                category="intelligence_discovery",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.NOT_DETECTED,
            )
        )
    if not report.agents:
        findings.append(
            Finding(
                id=f"{report.project_id}:intel:no_agent",
                title="No AI agent orchestration detected",
                description="No LangGraph/LangChain/CrewAI/BaseAgent orchestration constructs were found.",
                category="intelligence_discovery",
                severity=SeverityLevel.INFO,
                evidence_status=EvidenceStatus.NOT_DETECTED,
            )
        )

    def _emit_matches(items: list[TechnologyMatch], category: str) -> None:
        for idx, item in enumerate(items[:10]):
            first_ev = item.evidence[0] if item.evidence else None
            findings.append(
                Finding(
                    id=f"{report.project_id}:intel:{category}:{idx}",
                    title=f"Detected {item.name} ({category})",
                    description=item.notes or f"Confirmed {item.name} in project workspace.",
                    category=category,
                    severity=SeverityLevel.INFO,
                    evidence_status=item.status,
                    file_path=first_ev.file_path if first_ev else None,
                    line_start=first_ev.line_start if first_ev else None,
                    line_end=first_ev.line_end if first_ev else None,
                    evidence=item.evidence,
                )
            )

    _emit_matches(report.frameworks, "framework")
    _emit_matches(report.databases, "database")
    _emit_matches(report.llms, "llm")
    _emit_matches(report.agents, "agent")
    _emit_matches(report.rag_components, "rag")
    return findings
