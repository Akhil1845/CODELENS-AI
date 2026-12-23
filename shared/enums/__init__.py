"""Shared enumerations used across all CodeLens AI modules."""

from enum import StrEnum


class EvidenceStatus(StrEnum):
    """Classification of how a discovery, finding, or integration was verified."""

    SOURCE_CONFIRMED = "source_confirmed"
    CONFIGURATION_CONFIRMED = "configuration_confirmed"
    RUNTIME_VERIFIED = "runtime_verified"
    INFERRED = "inferred"
    UNKNOWN = "unknown"
    NOT_DETECTED = "not_detected"
    NOT_IMPLEMENTED = "not_implemented"
    BLOCKED = "blocked"


class AgentStatus(StrEnum):
    """Standard lifecycle status returned by every CodeLens AI agent."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    BLOCKED = "blocked"


class ProjectSourceType(StrEnum):
    """Supported project input sources."""

    GITHUB_URL = "github_url"
    ZIP_ARCHIVE = "zip_archive"
    LOCAL_DIRECTORY = "local_directory"
    DEPLOYED_URL = "deployed_url"
    NATURAL_LANGUAGE = "natural_language"


class SeverityLevel(StrEnum):
    """Normalized severity levels for code, architecture, and security findings."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ApprovalStatus(StrEnum):
    """Human-in-the-loop approval states for sensitive operations."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class DeploymentStatus(StrEnum):
    """Status of deployment preparation or execution."""

    PENDING = "pending"
    PREPARED = "prepared"
    RUNNING = "running"
    HEALTHY = "healthy"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"
    BLOCKED = "blocked"


class JobStatus(StrEnum):
    """Status of background execution jobs."""

    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class UserRole(StrEnum):
    """Role-based access control levels."""

    ADMIN = "admin"
    OWNER = "owner"
    MAINTAINER = "maintainer"
    DEVELOPER = "developer"
    VIEWER = "viewer"
