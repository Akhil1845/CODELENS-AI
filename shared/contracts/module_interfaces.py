"""Documented inter-module Python interfaces (Protocols) for the 8 CodeLens AI teams."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from shared.schemas import (
    CodeAnalysisReport,
    DevOpsActionProposal,
    ExecutionRequest,
    ExecutionResult,
    IndexingSummary,
    IntelligenceReport,
    RetrievalResponse,
    SecurityScanReport,
    TestRunReport,
)


@runtime_checkable
class KnowledgeServiceProtocol(Protocol):
    """Contract owned by Member 5 (knowledge_engine/)."""

    def ingest_project(self, project_id: str, project_path: Path | str) -> IndexingSummary:
        """Parse, chunk, embed, and store project files under project_id isolation."""
        ...

    def retrieve_context(
        self,
        project_id: str,
        query: str,
        top_k: int = 5,
        *,
        use_reranker: bool = True,
        file_filter: str | None = None,
    ) -> RetrievalResponse:
        """Retrieve relevant project chunks and citations for a single project_id."""
        ...

    def delete_project_index(self, project_id: str) -> int:
        """Delete all vector chunks belonging to project_id."""
        ...

    def reindex_project(self, project_id: str, project_path: Path | str) -> IndexingSummary:
        """Perform incremental or clean reindexing for project_id."""
        ...


@runtime_checkable
class IntelligenceServiceProtocol(Protocol):
    """Contract owned by Member 3 (intelligence/)."""

    def analyze_project(self, project_id: str, project_path: Path | str) -> IntelligenceReport:
        """Inspect project files statically and emit evidence-backed technology/architecture findings."""
        ...


@runtime_checkable
class CodeEngineProtocol(Protocol):
    """Contract owned by Member 6 (code_engine/)."""

    def analyze_project(self, project_id: str, project_path: Path | str) -> CodeAnalysisReport:
        """Run AST and structural analysis over source files."""
        ...

    def execute_sandboxed(self, request: ExecutionRequest, project_path: Path | str | None = None) -> ExecutionResult:
        """Execute code strictly inside an isolated sandbox with timeout and resource caps."""
        ...


@runtime_checkable
class SecurityQAServiceProtocol(Protocol):
    """Contract owned by Member 7 (security_qa/)."""

    def scan_project(self, project_id: str, project_path: Path | str) -> SecurityScanReport:
        """Run static security scanners, secret checks, and dependency checks."""
        ...

    def run_tests(self, project_id: str, project_path: Path | str) -> TestRunReport:
        """Execute existing automated tests and report observed results."""
        ...


@runtime_checkable
class DevOpsServiceProtocol(Protocol):
    """Contract owned by Member 8 (devops/)."""

    def inspect_repository(self, project_id: str, project_path: Path | str) -> dict[str, Any]:
        """Inspect git metadata, Dockerfiles, and CI/CD configs without mutating remote state."""
        ...

    def prepare_deployment_plan(self, project_id: str, target_provider: str) -> DevOpsActionProposal:
        """Prepare a deployment proposal requiring explicit human approval."""
        ...


@runtime_checkable
class ModelRouterProtocol(Protocol):
    """Contract owned by Member 4 (agent_engine/model_router/)."""

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """Route a generation request to the configured local or cloud LLM adapter."""
        ...

    async def check_availability(self) -> dict[str, Any]:
        """Inspect configured providers without failing when cloud keys are absent."""
        ...
