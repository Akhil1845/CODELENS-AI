"""Shared exception hierarchy for CodeLens AI."""


class CodeLensError(Exception):
    """Base exception for all CodeLens AI domain and boundary errors."""

    def __init__(self, message: str, *, code: str = "codelens_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class ValidationError(CodeLensError):
    """Raised when input data violates schema or domain constraints."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="validation_error")


class SecurityBoundaryError(CodeLensError):
    """Raised when an operation violates sandbox, upload, or safety boundaries."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="security_boundary_error")


class PathTraversalError(SecurityBoundaryError):
    """Raised when a path escapes its permitted project or storage root."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "path_traversal_error"


class ResourceNotFoundError(CodeLensError):
    """Raised when a requested project, file, report, or agent is not found."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="not_found")


class ProviderUnavailableError(CodeLensError):
    """Raised when an LLM, embedding, or vector provider is not configured or reachable."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="provider_unavailable")


class ExternalToolUnavailableError(CodeLensError):
    """Raised when an external CLI or runtime (Docker, Bandit, Semgrep, Trivy) is unavailable."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="external_tool_unavailable")


class ApprovalRequiredError(CodeLensError):
    """Raised when a sensitive action requires explicit human approval."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="approval_required")


class ProjectIsolationError(SecurityBoundaryError):
    """Raised when cross-project data mixing is detected."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.code = "project_isolation_error"
