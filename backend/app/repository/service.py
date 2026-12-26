"""Repository import service connecting storage, intelligence ingestion, and PostgreSQL."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.models.entities import Project, RepositorySource
from backend.app.projects.service import ProjectService
from intelligence.ingestion.importer import RepositoryIngestionService
from shared.enums import ProjectSourceType
from shared.exceptions import ValidationError


class RepositoryImportManager:
    """Handles importing GitHub repositories, ZIP uploads, local folders, or prompt specs."""

    def __init__(
        self,
        storage: FileStorageService | None = None,
        project_service: ProjectService | None = None,
        ingestion_service: RepositoryIngestionService | None = None,
    ) -> None:
        self.storage = storage or FileStorageService()
        self.project_service = project_service or ProjectService(self.storage)
        self.ingestion_service = ingestion_service or RepositoryIngestionService()

    def import_project(
        self,
        db: Session,
        *,
        name: str,
        source_type: ProjectSourceType,
        source_uri: str | None = None,
        description: str | None = None,
        branch: str | None = None,
        owner_id: str | None = None,
        organization_id: str | None = None,
    ) -> tuple[Project, dict[str, str | int | None]]:
        project = self.project_service.create_project(
            db,
            name=name,
            source_type=source_type,
            description=description,
            source_uri=source_uri,
            owner_id=owner_id,
            organization_id=organization_id,
        )
        workspace = Path(project.workspace_path or self.storage.get_project_dir(project.id))
        details: dict[str, str | int | None] = {"source_type": source_type.value}

        if source_type == ProjectSourceType.GITHUB_URL:
            if not source_uri:
                raise ValidationError("source_uri is required for github_url imports.")
            clone_info = self.ingestion_service.clone_github_repo(
                source_uri, workspace, branch=branch
            )
            details.update(clone_info)
            src = (
                db.query(RepositorySource)
                .filter(RepositorySource.project_id == project.id)
                .order_by(RepositorySource.ingested_at.desc())
                .first()
            )
            if src:
                src.branch = str(clone_info.get("branch") or "") or None
                src.commit_sha = str(clone_info.get("commit_sha") or "") or None
            project.status = "ingested"
        elif source_type == ProjectSourceType.LOCAL_DIRECTORY:
            if not source_uri:
                raise ValidationError("source_uri is required for local_directory imports.")
            self.storage.copy_local_directory(source_uri, project.id)
            project.status = "ingested"
        elif source_type == ProjectSourceType.NATURAL_LANGUAGE:
            spec_file = workspace / "PROJECT_SPEC.md"
            spec_file.write_text(
                f"# {name}\n\n{description or source_uri or ''}\n",
                encoding="utf-8",
            )
            project.status = "spec_initialized"
        elif source_type == ProjectSourceType.DEPLOYED_URL:
            project.status = "url_registered"
        else:
            project.status = "awaiting_upload"

        file_count = self.project_service.sync_project_files_metadata(db, project)
        details["synced_files"] = file_count
        db.commit()
        db.refresh(project)
        return project, details

    def import_zip_bytes(
        self,
        db: Session,
        *,
        project: Project,
        filename: str,
        content: bytes,
    ) -> int:
        archive_path = self.storage.save_upload_bytes(project.id, filename, content)
        return self.import_zip_path(db, project=project, archive_path=archive_path)

    def import_zip_path(
        self,
        db: Session,
        *,
        project: Project,
        archive_path: Path,
    ) -> int:
        self.storage.safe_extract_zip(archive_path, project.id)
        project.status = "ingested"
        file_count = self.project_service.sync_project_files_metadata(db, project)
        db.commit()
        db.refresh(project)
        return file_count
