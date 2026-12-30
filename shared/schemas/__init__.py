"""Shared Pydantic v2 schemas for cross-module communication in CodeLens AI."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from shared.enums import (
    DeploymentStatus,
    EvidenceStatus,
    ProjectSourceType,
    SeverityLevel,
)


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


class EvidenceItem(BaseModel):
    """Concrete verifiable evidence supporting an observation or finding."""

    source: str
    file_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    snippet: str | None = None
    status: EvidenceStatus = EvidenceStatus.SOURCE_CONFIRMED
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    collector: str
    details: dict[str, Any] = Field(default_factory=dict)


class Finding(BaseModel):
    """Normalized finding emitted by intelligence, code, security, or QA modules."""

    id: str
    title: str
    description: str
    category: str
    severity: SeverityLevel = SeverityLevel.INFO
    evidence_status: EvidenceStatus
    file_path: str | None = None
    line_start: int | None = None
    line_end: int | None = None
    recommendation: str | None = None
    evidence: list[EvidenceItem] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Citation(BaseModel):
    """Source citation referencing an indexed project chunk."""

    project_id: str
    document_id: str
    file_path: str
    line_start: int
    line_end: int
    chunk_id: str
    score: float
    excerpt: str
    content_hash: str


class RetrievalChunk(BaseModel):
    """Retrieved chunk along with metadata and citation."""

    chunk_id: str
    project_id: str
    document_id: str
    file_path: str
    language: str
    line_start: int
    line_end: int
    content: str
    score: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class RetrievalRequest(BaseModel):
    """Query request sent to the shared RAG Knowledge Engine."""

    project_id: str
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=50)
    use_reranker: bool = True
    file_filter: str | None = None


class RetrievalResponse(BaseModel):
    """Structured response returned by the shared RAG Knowledge Engine."""

    project_id: str
    query: str
    chunks: list[RetrievalChunk] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    context_text: str = ""
    retrieval_mode: str = "hybrid"
    status: EvidenceStatus = EvidenceStatus.RUNTIME_VERIFIED
    warnings: list[str] = Field(default_factory=list)


class IndexingSummary(BaseModel):
    """Outcome summary for project indexing into the Knowledge Engine."""

    project_id: str
    indexed_files: int = 0
    skipped_files: int = 0
    total_chunks: int = 0
    deleted_chunks: int = 0
    embedding_provider: str
    vector_store: str
    errors: list[str] = Field(default_factory=list)
    indexed_at: datetime = Field(default_factory=utc_now)


class TechnologyMatch(BaseModel):
    """Evidence-backed detection of a language, framework, database, LLM, agent, or RAG component."""

    name: str
    category: str
    version: str | None = None
    status: EvidenceStatus
    evidence: list[EvidenceItem] = Field(default_factory=list)
    notes: str | None = None


class IntelligenceReport(BaseModel):
    """Evidence-backed architectural & technological report produced by intelligence/."""

    project_id: str
    project_path: str
    file_count: int = 0
    total_lines: int = 0
    languages: list[TechnologyMatch] = Field(default_factory=list)
    frameworks: list[TechnologyMatch] = Field(default_factory=list)
    dependencies: list[TechnologyMatch] = Field(default_factory=list)
    databases: list[TechnologyMatch] = Field(default_factory=list)
    apis: list[TechnologyMatch] = Field(default_factory=list)
    llms: list[TechnologyMatch] = Field(default_factory=list)
    agents: list[TechnologyMatch] = Field(default_factory=list)
    rag_components: list[TechnologyMatch] = Field(default_factory=list)
    infrastructure: list[TechnologyMatch] = Field(default_factory=list)
    architecture_summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utc_now)


class CodeSymbol(BaseModel):
    """Extracted function, class, or method symbol."""

    name: str
    kind: str  # function | class | method
    file_path: str
    line_start: int
    line_end: int
    complexity: int = 1
    docstring: str | None = None


class CodeAnalysisReport(BaseModel):
    """Output of static AST and code structure analysis."""

    project_id: str
    files_analyzed: int = 0
    languages: dict[str, int] = Field(default_factory=dict)
    symbols: list[CodeSymbol] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    average_complexity: float = 0.0
    max_complexity: int = 0
    status: EvidenceStatus = EvidenceStatus.SOURCE_CONFIRMED
    errors: list[str] = Field(default_factory=list)


class ExecutionRequest(BaseModel):
    """Request to run code inside an isolated sandbox."""

    project_id: str
    language: str = "python"
    entrypoint: str | None = None
    code: str | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=60)
    network_disabled: bool = True


class ExecutionResult(BaseModel):
    """Observed outcome of sandboxed execution (never fabricated)."""

    project_id: str
    executed: bool
    status: EvidenceStatus
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    execution_time_seconds: float = 0.0
    sandbox_backend: str
    error_message: str | None = None


class SecurityScanReport(BaseModel):
    """Security analysis report built strictly from real scanner/analyzer evidence."""

    project_id: str
    scanners_executed: list[str] = Field(default_factory=list)
    scanners_unavailable: dict[str, str] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)
    status: EvidenceStatus
    scanned_at: datetime = Field(default_factory=utc_now)


class TestRunReport(BaseModel):
    """Automated test runner report reflecting actual executed commands."""

    project_id: str
    runner: str
    executed: bool
    status: EvidenceStatus
    total: int = 0
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    exit_code: int | None = None
    output: str = ""
    duration_seconds: float = 0.0


class ProjectMetadata(BaseModel):
    """Core project descriptor shared across backend and engineering modules."""

    project_id: str
    name: str
    description: str | None = None
    source_type: ProjectSourceType
    source_uri: str | None = None
    workspace_path: str | None = None
    created_at: datetime = Field(default_factory=utc_now)


class DevOpsActionProposal(BaseModel):
    """Prepared GitHub/deployment proposal requiring explicit approval before destructive/prod action."""

    project_id: str
    action_type: str
    target: str
    requires_approval: bool = True
    deployment_status: DeploymentStatus = DeploymentStatus.PREPARED
    details: dict[str, Any] = Field(default_factory=dict)


class HealthComponentStatus(BaseModel):
    """Observed health status of an infrastructure dependency or subsystem."""

    name: str
    healthy: bool
    status: str
    details: str | None = None


class HealthStatus(BaseModel):
    """Top-level platform health response."""

    status: str
    app_name: str
    version: str
    components: list[HealthComponentStatus] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=utc_now)
