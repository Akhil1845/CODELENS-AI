"""Shared dependency providers bridging FastAPI routes with domain modules."""

from __future__ import annotations

from backend.app.core.storage import FileStorageService
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


def get_storage_service() -> FileStorageService:
    return FileStorageService()


def get_project_service() -> ProjectService:
    return ProjectService(get_storage_service())


def get_import_manager() -> RepositoryImportManager:
    storage = get_storage_service()
    return RepositoryImportManager(storage=storage, project_service=ProjectService(storage))
