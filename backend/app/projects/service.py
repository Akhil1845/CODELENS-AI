"""Central project lifecycle and persistence service."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.models.entities import (
    AgentExecution,
    AgentResult,
    AnalysisReport,
    Approval,
    AuditLog,
    BackgroundJob,
    ChatMessage,
    CodeChange,
    Conversation,
    Deployment,
    Document,
    EmbeddingMetadata,
    FindingRecord,
    Project,
    ProjectFile,
    ProjectMember,
    RepositorySource,
)
from shared.constants import (
    IGNORED_DIRECTORIES,
    SUPPORTED_CODE_EXTENSIONS,
    SUPPORTED_CONFIG_EXTENSIONS,
    SUPPORTED_DOC_EXTENSIONS,
)
from shared.enums import ProjectSourceType
from shared.exceptions import ResourceNotFoundError
from shared.utilities import generate_project_id, sha256_text, validate_project_id


class ProjectService:
    """Coordinates project records in PostgreSQL and isolated workspaces on disk."""

    def __init__(self, storage: FileStorageService | None = None) -> None:
        self.storage = storage or FileStorageService()

    def create_project(
        self,
        db: Session,
        *,
        name: str,
        source_type: ProjectSourceType,
        description: str | None = None,
        source_uri: str | None = None,
        owner_id: str | None = None,
        organization_id: str | None = None,
        project_id: str | None = None,
    ) -> Project:
        pid = validate_project_id(project_id) if project_id else generate_project_id()
        workspace_dir = self.storage.get_project_dir(pid)

        project = Project(
            id=pid,
            name=name.strip(),
            description=description,
            source_type=source_type.value,
            source_uri=source_uri,
            workspace_path=str(workspace_dir),
            status="created",
            owner_id=owner_id,
            organization_id=organization_id,
        )
        db.add(project)
        if owner_id:
            db.add(ProjectMember(project_id=pid, user_id=owner_id, role="owner"))
        db.add(
            RepositorySource(
                project_id=pid,
                source_type=source_type.value,
                source_uri=source_uri,
            )
        )
        db.add(
            AuditLog(
                project_id=pid,
                actor_id=owner_id,
                action="project.created",
                resource_type="project",
                resource_id=pid,
                details={"source_type": source_type.value, "name": project.name},
            )
        )
        db.commit()
        db.refresh(project)
        return project

    def get_project(self, db: Session, project_id: str) -> Project:
        pid = validate_project_id(project_id)
        project = db.query(Project).filter(Project.id == pid).first()
        if not project:
            raise ResourceNotFoundError(f"Project '{pid}' not found.")
        return project

    def list_projects(self, db: Session, limit: int = 100) -> list[Project]:
        return db.query(Project).order_by(Project.created_at.desc()).limit(limit).all()

    def update_project(
        self,
        db: Session,
        project: Project,
        *,
        name: str | None = None,
        description: str | None = None,
        source_uri: str | None = None,
        actor_id: str | None = None,
        update_description: bool = False,
        update_source_uri: bool = False,
    ) -> Project:
        if name is not None:
            project.name = name.strip()
        if update_description:
            project.description = description
        if update_source_uri:
            project.source_uri = source_uri
        db.add(
            AuditLog(
                project_id=project.id,
                actor_id=actor_id,
                action="project.updated",
                resource_type="project",
                resource_id=project.id,
                details={"updated_fields": sorted(
                    field
                    for field, update_requested in (
                        ("name", name is not None),
                        ("description", update_description),
                        ("source_uri", update_source_uri),
                    )
                    if update_requested
                )},
            )
        )
        db.commit()
        db.refresh(project)
        return project

    def delete_project(
        self, db: Session, project: Project, *, actor_id: str | None = None
    ) -> None:
        """Delete project records and isolated data after removing its vector index."""
        from knowledge_engine.service import get_knowledge_service

        get_knowledge_service().delete_project_index(project.id)
        project_id = project.id

        conversation_ids = db.query(Conversation.id).filter(
            Conversation.project_id == project_id
        )
        db.query(ChatMessage).filter(ChatMessage.conversation_id.in_(conversation_ids)).delete(
            synchronize_session=False
        )
        for model in (
            AgentResult,
            FindingRecord,
            EmbeddingMetadata,
            Document,
            ProjectFile,
            RepositorySource,
            ProjectMember,
            Conversation,
            AnalysisReport,
            AgentExecution,
            CodeChange,
            Deployment,
            Approval,
            BackgroundJob,
        ):
            db.query(model).filter(model.project_id == project_id).delete(
                synchronize_session=False
            )
        db.add(
            AuditLog(
                project_id=project_id,
                actor_id=actor_id,
                action="project.deleted",
                resource_type="project",
                resource_id=project_id,
                details={"name": project.name},
            )
        )
        db.delete(project)
        db.commit()
        self.storage.delete_project_files(project_id)

    def sync_project_files_metadata(self, db: Session, project: Project) -> int:
        """Scan project workspace on disk and persist file metadata (never raw file contents)."""
        if not project.workspace_path:
            return 0
        root = Path(project.workspace_path)
        if not root.exists():
            return 0

        ext_map = {
            **SUPPORTED_CODE_EXTENSIONS,
            **SUPPORTED_CONFIG_EXTENSIONS,
            **SUPPORTED_DOC_EXTENSIONS,
        }
        existing_paths = {
            row.relative_path: row
            for row in db.query(ProjectFile).filter(ProjectFile.project_id == project.id).all()
        }
        count = 0
        for item in root.rglob("*"):
            if not item.is_file():
                continue
            if any(part in IGNORED_DIRECTORIES for part in item.parts):
                continue
            rel_path = item.relative_to(root).as_posix()
            raw_bytes = item.read_bytes()
            text_preview = raw_bytes.decode("utf-8", errors="replace")
            line_count = text_preview.count("\n") + (1 if text_preview else 0)
            digest = sha256_text(text_preview)
            language = ext_map.get(item.suffix.lower(), "other")

            record = existing_paths.get(rel_path)
            if record:
                record.size_bytes = len(raw_bytes)
                record.line_count = line_count
                record.sha256 = digest
                record.language = language
            else:
                db.add(
                    ProjectFile(
                        project_id=project.id,
                        relative_path=rel_path,
                        language=language,
                        size_bytes=len(raw_bytes),
                        line_count=line_count,
                        sha256=digest,
                    )
                )
            count += 1
        db.commit()
        return count

    def get_project_reports(self, db: Session, project_id: str) -> list[AnalysisReport]:
        pid = validate_project_id(project_id)
        return (
            db.query(AnalysisReport)
            .filter(AnalysisReport.project_id == pid)
            .order_by(AnalysisReport.created_at.desc())
            .all()
        )
