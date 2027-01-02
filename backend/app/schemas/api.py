"""Pydantic v2 request and response schemas for FastAPI v1 API endpoints."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
    password: str = Field(min_length=6, max_length=128)
    organization_name: str | None = Field(default=None, max_length=160)
    google_signup_token: str | None = Field(default=None, max_length=256)

    @model_validator(mode="before")
    @classmethod
    def accept_frontend_name(cls, values: Any) -> Any:
        if isinstance(values, dict) and "name" in values and "full_name" not in values:
            return {**values, "full_name": values["name"]}
        return values


class LoginRequest(BaseModel):
    email: str
    password: str
    remember_me: bool = False


class GoogleAuthConfigResponse(BaseModel):
    enabled: bool
    client_id: str | None = None
    nonce: str | None = None


class GoogleSignInRequest(BaseModel):
    credential: str = Field(min_length=1, max_length=8192)
    nonce: str = Field(min_length=16, max_length=256)


class PasswordResetRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class PasswordResetConfirmRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    new_password: str = Field(min_length=6, max_length=128)


class PasswordResetResponse(BaseModel):
    message: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    full_name: str
    role: UserRole | str
    is_active: bool
    organization_id: str | None = None
    created_at: datetime


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    user: UserResponse


class GoogleAuthResponse(BaseModel):
    needs_registration: bool = False
    access_token: str | None = None
    token_type: str = "bearer"  # noqa: S105
    user: UserResponse | None = None
    signup_token: str | None = None
    email: str | None = None
    full_name: str | None = None


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    source_type: ProjectSourceType = ProjectSourceType.LOCAL_DIRECTORY
    source_uri: str | None = None
    organization_id: str | None = None


class UpdateProjectRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    source_uri: str | None = Field(default=None, max_length=500)


class DeleteProjectRequest(BaseModel):
    confirm_project_name: str = Field(min_length=1, max_length=200)


class ProjectImportRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    source_type: ProjectSourceType
    source_uri: str | None = None
    description: str | None = None
    branch: str | None = None
    auto_index: bool = True
    organization_id: str | None = None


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
    organization_id: str | None = None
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

    @field_validator("question")
    @classmethod
    def _validate_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Question must not be empty or whitespace.")
        return cleaned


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


class AgentApprovalRequest(BaseModel):
    approved: bool
    actor: str | None = Field(default=None, max_length=200)
    reason: str | None = Field(default=None, max_length=2000)


class DetailedCodeAnalysisReport(CodeAnalysisReport):
    languages: dict[str, int] = Field(default_factory=dict)
    imports: list[dict[str, Any]] = Field(default_factory=list)
    call_graph: list[dict[str, Any]] = Field(default_factory=list)
    circular_dependencies: list[list[str]] = Field(default_factory=list)
    dead_code: list[dict[str, Any]] = Field(default_factory=list)
    maintainability_score: float = 0.0
    file_metrics: list[dict[str, Any]] = Field(default_factory=list)


_OLLAMA_MODEL_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$")


def validate_ollama_model_name(value: str) -> str:
    """Validate an Ollama model identifier against traversal, whitespace, and malformed segments."""
    cleaned = value.strip()
    if (
        not cleaned
        or not _OLLAMA_MODEL_NAME_RE.fullmatch(cleaned)
        or ".." in cleaned
        or "//" in cleaned
        or cleaned.endswith(("/", ":"))
    ):
        raise ValueError(
            "Invalid Ollama model identifier. Use alphanumeric characters, '.', '_', '-', ':', or '/'."
        )
    return cleaned


class OllamaPullRequest(BaseModel):
    model: str = Field(min_length=1, max_length=128)

    @field_validator("model")
    @classmethod
    def _validate_model_name(cls, value: str) -> str:
        return validate_ollama_model_name(value)


class CodeExecuteRequest(BaseModel):
    project_id: str
    language: str = "python"
    entrypoint: str | None = None
    code: str | None = None
    timeout_seconds: int = Field(default=15, ge=1, le=60)
    capture_trace: bool = True
    max_trace_steps: int = Field(default=500, ge=1, le=2000)


class DetailedExecutionResult(ExecutionResult):
    trace_steps: list[dict[str, Any]] = Field(default_factory=list)
    trace_status: str = EvidenceStatus.NOT_DETECTED.value
    trace_backend: str | None = None


class DebugTraceRequest(BaseModel):
    project_id: str
    traceback_text: str = Field(min_length=1, max_length=20000)
    expected_output: str | None = None
    actual_output: str | None = None


class DebugTraceResponse(BaseModel):
    project_id: str
    language: str = "unknown"
    exception_type: str | None = None
    exception_message: str | None = None
    frames: list[dict[str, Any]] = Field(default_factory=list)
    failing_frame: dict[str, Any] | None = None
    output_comparison: dict[str, Any] = Field(default_factory=dict)
    status: EvidenceStatus


class BugReproduceRequest(BaseModel):
    project_id: str
    traceback_text: str = ""
    error_description: str = ""
    target_file: str | None = None
    repro_code: str | None = None
    language: str = "python"
    expected_output: str | None = None
    actual_output: str | None = None
    proposed_patched_code: str | None = None


class BugReproduceResponse(BaseModel):
    session_id: str
    project_id: str
    target_file: str | None = None
    language: str = "python"
    parsed_trace: dict[str, Any] = Field(default_factory=dict)
    output_comparison: dict[str, Any] = Field(default_factory=dict)
    reproduced: bool = False
    reproduction_status: str
    sandbox_execution: dict[str, Any] = Field(default_factory=dict)
    trace_steps: list[dict[str, Any]] = Field(default_factory=list)
    minimal_failing_test: str = ""
    proposed_diff: str = ""
    risk_assessment: dict[str, Any] = Field(default_factory=dict)
    approval_status: str
    patch_applied: bool = False
    rollback_available: bool = False


class BugPatchApplyRequest(BaseModel):
    project_id: str
    session_id: str
    approved: bool = False
    patched_content_override: str | None = None


class BugRollbackRequest(BaseModel):
    project_id: str
    session_id: str


class BugPatchActionResponse(BaseModel):
    session_id: str
    project_id: str
    target_file: str | None = None
    approval_status: str
    patch_applied: bool = False
    rollback_available: bool = False
    rolled_back: bool = False
    proposed_diff: str = ""
    regression_status: str | None = None
    regression_result: dict[str, Any] | None = None


class TestGenerateRequest(BaseModel):
    project_id: str
    target_file: str | None = None


class GitHubInspectRequest(BaseModel):
    project_id: str
    repo_url: str | None = Field(default=None, max_length=500)

    @field_validator("repo_url")
    @classmethod
    def _validate_github_repo_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        import re
        from urllib.parse import urlparse

        raw = value.strip()
        if not raw:
            raise ValueError("Repository URL must not be empty.")
        parsed = urlparse(raw)
        if parsed.scheme.lower() != "https":
            raise ValueError("Repository URL must use the https:// scheme.")
        if parsed.username or parsed.password:
            raise ValueError("Repository URL must not include embedded credentials.")
        host = (parsed.hostname or "").lower()
        if host not in {"github.com", "www.github.com"} or parsed.port is not None:
            raise ValueError("Repository URL host must be github.com.")
        if parsed.query or parsed.fragment or parsed.params:
            raise ValueError("Repository URL must not contain query parameters or fragments.")
        parts = [seg for seg in parsed.path.split("/") if seg]
        if len(parts) != 2:
            raise ValueError("Repository URL must follow https://github.com/<owner>/<repo>.")
        owner, repo = parts
        if repo.endswith(".git"):
            repo = repo[:-4]
        segment_re = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9])?$")
        if (
            not segment_re.match(owner)
            or not segment_re.match(repo)
            or ".." in owner
            or ".." in repo
        ):
            raise ValueError("Invalid GitHub owner or repository name.")
        return f"https://github.com/{owner}/{repo}"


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


class CreateOrganizationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class OrganizationResponse(BaseModel):
    id: str
    name: str
    slug: str
    role: UserRole
    created_at: datetime


class AddOrganizationMemberRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    role: Literal["maintainer", "developer", "viewer"] = "developer"


class OrganizationMemberResponse(BaseModel):
    user_id: str
    email: str
    full_name: str
    role: UserRole | str
    created_at: datetime


class BackgroundJobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None
    job_type: str
    status: str
    celery_task_id: str | None
    result: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class VaultCredentialCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    credential_type: Literal[
        "llm_api_key",
        "github_token",
        "oauth_credential",
        "cloud_credential",
        "db_credential",
        "mcp_token",
        "generic_secret",
    ]
    secret_value: str = Field(min_length=1, max_length=8192)
    provider: str | None = Field(default=None, max_length=80)
    scope: Literal["user", "project", "organization"] = "user"
    project_id: str | None = None
    organization_id: str | None = None
    expires_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class VaultCredentialRotateRequest(BaseModel):
    secret_value: str = Field(min_length=1, max_length=8192)
    expires_at: datetime | None = None


class VaultCredentialRevokeRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class VaultCredentialResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    credential_type: str
    provider: str | None = None
    scope: str
    owner_id: str
    organization_id: str | None = None
    project_id: str | None = None
    masked_value: str
    key_version: int
    status: str
    expires_at: datetime | None = None
    last_rotated_at: datetime | None = None
    revoked_at: datetime | None = None
    revoked_by: str | None = None
    last_used_at: datetime | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ApprovalCreateRequest(BaseModel):
    project_id: str
    action_type: Literal[
        "destructive_action",
        "db_schema_change",
        "git_push",
        "git_merge",
        "production_deployment",
        "sensitive_mcp_tool",
    ]
    resource_id: str | None = Field(default=None, max_length=120)
    details: dict[str, Any] = Field(default_factory=dict)
    expires_in_minutes: int | None = Field(default=60, ge=1, le=10080)


class ApprovalDecisionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    action_type: str
    status: str
    requested_by: str
    approved_by: str | None = None
    resource_id: str | None = None
    decision_reason: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    expires_at: datetime | None = None
    created_at: datetime
    decided_at: datetime | None = None


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None = None
    actor_id: str | None = None
    action: str
    resource_type: str
    resource_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class QuotaUpsertRequest(BaseModel):
    metric: Literal["api_requests", "agent_runs", "storage_bytes", "vault_credentials"]
    limit_value: int = Field(ge=0, le=1_000_000_000)
    window_seconds: int | None = Field(default=None, ge=60, le=31_536_000)


class QuotaResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    scope: str
    user_id: str | None = None
    project_id: str | None = None
    metric: str
    limit_value: int
    used_value: int
    remaining_value: int
    window_seconds: int | None = None
    reset_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


__all__ = [
    "AddOrganizationMemberRequest",
    "AgentRunRequest",
    "AgentRunResponse",
    "AggregateProjectReportResponse",
    "ApprovalCreateRequest",
    "ApprovalDecisionRequest",
    "ApprovalResponse",
    "AuditLogResponse",
    "AuthResponse",
    "BackgroundJobResponse",
    "BugPatchActionResponse",
    "BugPatchApplyRequest",
    "BugReproduceRequest",
    "BugReproduceResponse",
    "BugRollbackRequest",
    "ChatAskRequest",
    "ChatAskResponse",
    "CodeAnalysisReport",
    "CodeExecuteRequest",
    "CreateProjectRequest",
    "CreateOrganizationRequest",
    "DeleteProjectRequest",
    "DebugTraceRequest",
    "DebugTraceResponse",
    "DetailedCodeAnalysisReport",
    "DetailedExecutionResult",
    "DeploymentHealthRequest",
    "DeploymentPrepareRequest",
    "DevOpsActionProposal",
    "ExecutionResult",
    "GitHubInspectRequest",
    "GitHubPreparePRRequest",
    "GoogleAuthConfigResponse",
    "GoogleSignInRequest",
    "HealthStatus",
    "IndexingSummary",
    "IntelligenceReport",
    "KnowledgeRetrieveRequest",
    "LoginRequest",
    "OrganizationMemberResponse",
    "OrganizationResponse",
    "ProjectFileResponse",
    "ProjectImportRequest",
    "ProjectImportResponse",
    "ProjectResponse",
    "ProjectScopedRequest",
    "QuotaResponse",
    "QuotaUpsertRequest",
    "RegisterRequest",
    "RetrievalResponse",
    "SecurityScanReport",
    "TestGenerateRequest",
    "TestRunReport",
    "UpdateProjectRequest",
    "UserResponse",
    "VaultCredentialCreateRequest",
    "VaultCredentialResponse",
    "VaultCredentialRevokeRequest",
    "VaultCredentialRotateRequest",
]
