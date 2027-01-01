"""Pydantic v2 request and response schemas for FastAPI v1 API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent_engine.custom_agents.schema import CustomAgentDefinition
from agent_engine.mcp.models import McpServerConfig
from shared.enums import AgentStatus, EvidenceStatus, ProjectSourceType, UserRole
from shared.schemas import (
    Citation,
    CodeAnalysisReport,
    DevOpsActionProposal,
    ExecutionResult,
    HealthStatus,
    IndexingSummary,
    IntelligenceReport,
    RetrievalResponse,
    SecurityScanReport,
    TestRunReport,
)


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    organization_name: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    role: UserRole | str
    is_active: bool
    organization_id: str | None = None
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    user: UserResponse


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    source_type: ProjectSourceType = ProjectSourceType.LOCAL_DIRECTORY
    source_uri: str | None = None


class ProjectImportRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    source_type: ProjectSourceType
    source_uri: str | None = None
    description: str | None = None
    branch: str | None = None
    auto_index: bool = True


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None = None
    source_type: str
    source_uri: str | None = None
    workspace_path: str | None = None
    status: str
    owner_id: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectImportResponse(BaseModel):
    project: ProjectResponse
    import_details: dict[str, Any] = Field(default_factory=dict)
    indexing: IndexingSummary | None = None


class ProjectFileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    relative_path: str
    language: str
    size_bytes: int
    line_count: int
    sha256: str


class ProjectScopedRequest(BaseModel):
    project_id: str


class KnowledgeRetrieveRequest(BaseModel):
    project_id: str
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=50)
    use_reranker: bool = True
    file_filter: str | None = None


class ChatAskRequest(BaseModel):
    project_id: str
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    provider: str | None = None
    model: str | None = None


class ChatAskResponse(BaseModel):
    conversation_id: str
    project_id: str
    answer: str
    answer_status: EvidenceStatus
    citations: list[Citation] = Field(default_factory=list)
    llm_provider: str | None = None
    llm_used: bool = False
    warnings: list[str] = Field(default_factory=list)


class AgentRunRequest(BaseModel):
    project_id: str
    instruction: str = Field(min_length=1, max_length=4000)
    agents: list[str] | None = None
    workflow_name: str | None = Field(default=None, max_length=64)
    auto_route: bool = False
    provider: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=200)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    timeout_seconds: float | None = Field(default=None, gt=0.0, le=600.0)
    parameters: dict[str, Any] = Field(default_factory=dict)


class AgentRunResponse(BaseModel):
    execution_id: str
    project_id: str
    task_id: str | None = None
    thread_id: str | None = None
    status: AgentStatus
    routing_reason: str = ""
    execution_plan: list[str]
    agent_outputs: dict[str, Any]
    summary: str
    errors: list[str] = Field(default_factory=list)
    awaiting_approval: bool = False
    approval_gate: dict[str, Any] = Field(default_factory=dict)
    pending_actions: list[dict[str, Any]] = Field(default_factory=list)
    fix_verification: dict[str, Any] = Field(default_factory=dict)
    progress: dict[str, Any] = Field(default_factory=dict)
    evaluation_summary: dict[str, Any] = Field(default_factory=dict)
    llm_usage: dict[str, Any] = Field(default_factory=dict)


class AgentApprovalRequest(BaseModel):
    approved: bool
    actor: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=2000)


class CustomAgentUpsertRequest(BaseModel):
    """Create or replace a declarative multi-step custom agent (REQ-47)."""

    definition: CustomAgentDefinition


class CustomAgentResponse(BaseModel):
    id: str
    agent_id: str
    name: str
    description: str = ""
    definition: dict[str, Any]
    created_by: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class McpServerUpsertRequest(BaseModel):
    """Register an MCP server config at runtime (in-memory; env/file config is durable)."""

    config: McpServerConfig


class McpToolCallRequest(BaseModel):
    tool_name: str = Field(min_length=1, max_length=200)
    arguments: dict[str, Any] = Field(default_factory=dict)


class CustomAgentRunRequest(BaseModel):
    """Execute a persisted custom agent through the central orchestrator."""

    project_id: str
    instruction: str = Field(min_length=1, max_length=4000)
    provider: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=200)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    timeout_seconds: float | None = Field(default=None, gt=0.0, le=600.0)
    parameters: dict[str, Any] = Field(default_factory=dict)


class CodeExecuteRequest(BaseModel):
    project_id: str
    language: str = "python"
    entrypoint: str | None = None
    code: str | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=60)


class DebugTraceRequest(BaseModel):
    project_id: str
    traceback_text: str = Field(min_length=1, max_length=20000)


class DebugTraceResponse(BaseModel):
    project_id: str
    exception_type: str | None = None
    exception_message: str | None = None
    frames: list[dict[str, Any]] = Field(default_factory=list)
    status: EvidenceStatus


class TestGenerateRequest(BaseModel):
    project_id: str
    target_file: str | None = None


class GitHubInspectRequest(BaseModel):
    project_id: str


class GitHubPreparePRRequest(BaseModel):
    project_id: str
    branch_name: str
    title: str
    body: str


class DeploymentPrepareRequest(BaseModel):
    project_id: str
    provider: str = "docker"
    environment: str = "staging"


class DeploymentHealthRequest(BaseModel):
    url: str


class AggregateProjectReportResponse(BaseModel):
    project: ProjectResponse
    reports: list[dict[str, Any]] = Field(default_factory=list)
    findings: list[dict[str, Any]] = Field(default_factory=list)
    agent_executions: list[dict[str, Any]] = Field(default_factory=list)


__all__ = [
    "AgentRunRequest",
    "AgentRunResponse",
    "AggregateProjectReportResponse",
    "AuthResponse",
    "ChatAskRequest",
    "ChatAskResponse",
    "CodeAnalysisReport",
    "CodeExecuteRequest",
    "CreateProjectRequest",
    "CustomAgentResponse",
    "CustomAgentRunRequest",
    "CustomAgentUpsertRequest",
    "McpServerUpsertRequest",
    "McpToolCallRequest",
    "DebugTraceRequest",
    "DebugTraceResponse",
    "DeploymentHealthRequest",
    "DeploymentPrepareRequest",
    "DevOpsActionProposal",
    "ExecutionResult",
    "GitHubInspectRequest",
    "GitHubPreparePRRequest",
    "HealthStatus",
    "IndexingSummary",
    "IntelligenceReport",
    "KnowledgeRetrieveRequest",
    "LoginRequest",
    "ProjectFileResponse",
    "ProjectImportRequest",
    "ProjectImportResponse",
    "ProjectResponse",
    "ProjectScopedRequest",
    "RegisterRequest",
    "RetrievalResponse",
    "SecurityScanReport",
    "TestGenerateRequest",
    "TestRunReport",
    "UserResponse",
]
