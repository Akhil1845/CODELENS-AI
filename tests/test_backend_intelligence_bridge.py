"""Tests for workspace validation, intelligence persistence/retrieval, Phase E Mermaid, and async job."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import Project
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from shared.enums import EvidenceStatus
from shared.exceptions import ResourceNotFoundError, SecurityBoundaryError
from shared.schemas import IntelligenceReport


def test_resolve_project_workspace_rejects_missing_and_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage_root = tmp_path / "storage"
    (storage_root / "projects").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    try:
        with pytest.raises(ResourceNotFoundError):
            resolve_project_workspace(
                Project(id="proj_empty", name="Empty", source_type="local_directory", workspace_path=None)
            )

        with pytest.raises(ResourceNotFoundError):
            resolve_project_workspace(
                Project(
                    id="proj_nope",
                    name="Missing",
                    source_type="local_directory",
                    workspace_path=str(storage_root / "projects" / "proj_nope"),
                )
            )

        root_path = str(Path(tmp_path.anchor))
        with pytest.raises(SecurityBoundaryError):
            resolve_project_workspace(
                Project(id="proj_root", name="Root", source_type="local_directory", workspace_path=root_path)
            )
    finally:
        get_settings.cache_clear()


def test_resolve_project_workspace_enforces_storage_containment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage_root = tmp_path / "storage"
    projects_root = storage_root / "projects"
    valid_ws = projects_root / "proj_valid"
    valid_ws.mkdir(parents=True, exist_ok=True)
    other_ws = projects_root / "proj_other"
    other_ws.mkdir(parents=True, exist_ok=True)
    outside_ws = tmp_path / "outside_dir"
    outside_ws.mkdir(parents=True, exist_ok=True)
    uploads_ws = storage_root / "uploads" / "proj_upload"
    uploads_ws.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    try:
        assert resolve_project_workspace(
            Project(id="proj_valid", name="Valid", source_type="local_directory", workspace_path=str(valid_ws))
        ) == valid_ws.resolve()

        # Outside storage_root / projects/<project_id> (including cross-project path)
        for bad_path in (outside_ws, uploads_ws, projects_root, other_ws, projects_root / ".." / "outside_dir"):
            with pytest.raises(SecurityBoundaryError):
                resolve_project_workspace(
                    Project(id="proj_valid", name="Bad", source_type="local_directory", workspace_path=str(bad_path))
                )

        # Cross-project symlink escape must be rejected
        symlink_ws = valid_ws / "escape_to_other"
        try:
            symlink_ws.symlink_to(other_ws, target_is_directory=True)
            target_for_symlink = symlink_ws
        except (OSError, NotImplementedError):
            symlink_ws.mkdir(parents=True, exist_ok=True)
            target_for_symlink = symlink_ws
            orig_resolve = Path.resolve

            def _mock_resolve(self: Path, strict: bool = False) -> Path:
                if self == symlink_ws:
                    return other_ws.resolve()
                return orig_resolve(self, strict=strict)

            monkeypatch.setattr(Path, "resolve", _mock_resolve)

        with pytest.raises(SecurityBoundaryError):
            resolve_project_workspace(
                Project(
                    id="proj_valid",
                    name="CrossProjectSymlink",
                    source_type="local_directory",
                    workspace_path=str(target_for_symlink),
                )
            )

        # Symlink loop / OSError during path resolution must raise SecurityBoundaryError
        loop_ws = valid_ws / "loop_dir"
        loop_ws.mkdir(parents=True, exist_ok=True)

        def _loop_resolve(self: Path, strict: bool = False) -> Path:
            if self == loop_ws:
                raise RuntimeError("Symlink loop encountered")
            return Path.__dict__["resolve"](self, strict=strict)

        monkeypatch.setattr(Path, "resolve", _loop_resolve)
        with pytest.raises(SecurityBoundaryError):
            resolve_project_workspace(
                Project(id="proj_valid", name="Loop", source_type="local_directory", workspace_path=str(loop_ws))
            )
    finally:
        get_settings.cache_clear()


def test_persist_intelligence_report_derives_honest_status(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'bridge.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    with session_factory() as db:
        proj = Project(id="p-empty", name="Empty", source_type="local_directory", workspace_path=str(tmp_path))
        db.add(proj)
        db.commit()
        empty_report = IntelligenceReport(project_id="p-empty", project_path=str(tmp_path), file_count=0)
        rec = BackendModuleCoordinator().persist_intelligence_report(db, proj, empty_report)
        assert rec.evidence_status == EvidenceStatus.NOT_DETECTED.value


def test_intelligence_retrieval_mermaid_and_async_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    engine = create_db_engine(f"sqlite:///{tmp_path / 'intel_api.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=storage_root)
    app = create_app()

    def override_db():
        db: Session = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_project_service] = lambda: ProjectService(storage)
    app.dependency_overrides[get_import_manager] = lambda: RepositoryImportManager(
        storage=storage, project_service=ProjectService(storage)
    )

    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "yesh-bridge@codelens.local",
                "full_name": "Yesh",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        proj = client.post(
            "/api/v1/projects",
            headers=headers,
            json={"name": "IntelBridge", "source_type": "local_directory"},
        )
        assert proj.status_code == 201
        pid = proj.json()["id"]
        ws = Path(proj.json()["workspace_path"])
        ws.mkdir(parents=True, exist_ok=True)
        (ws / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n", encoding="utf-8")

        analyze = client.post("/api/v1/intelligence/analyze", headers=headers, json={"project_id": pid})
        assert analyze.status_code == 200

        reports = client.get(f"/api/v1/intelligence/reports/{pid}", headers=headers)
        assert reports.status_code == 200
        assert len(reports.json()) == 1

        graph = client.post("/api/v1/intelligence/architecture-graph", headers=headers, json={"project_id": pid})
        assert graph.status_code == 200
        diagrams = graph.json()["diagrams"]
        assert diagrams["layered_architecture"].strip()
        assert diagrams["module_dependencies"].strip()

        persisted_graph = client.get(f"/api/v1/intelligence/architecture-graph/{pid}", headers=headers)
        assert persisted_graph.status_code == 200
        assert "diagrams" in persisted_graph.json()

        async_job = client.post("/api/v1/intelligence/analyze-async", headers=headers, json={"project_id": pid})
        assert async_job.status_code == 202
        assert async_job.json()["job_type"] == "intelligence_analysis"
        # When Redis is unavailable, API dispatch fails fast and records deferred status
        if async_job.json().get("error_message"):
            assert "Broker dispatch deferred:" in async_job.json()["error_message"]
