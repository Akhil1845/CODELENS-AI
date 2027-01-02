"""Backend API, authentication, SQLAlchemy schema, and safe upload tests."""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models import __all__ as orm_models
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


def _build_test_client(tmp_path: Path) -> TestClient:
    storage_root = tmp_path / "storage"
    os.environ["STORAGE_ROOT"] = str(storage_root)
    get_settings.cache_clear()
    db_file = tmp_path / "test_backend.sqlite"
    engine = create_db_engine(f"sqlite:///{db_file}")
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
    return TestClient(app)


def test_all_sqlalchemy_models_exported() -> None:
    assert len(orm_models) == 28


def test_registration_accepts_frontend_name_field(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": "frontend-name@codelens.local",
                "name": "Frontend Name",
                "password": "SecurePassword123!",
            },
        )

    assert response.status_code == 201
    assert response.json()["user"]["full_name"] == "Frontend Name"


def test_google_auth_config_reports_disabled_without_client_id(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.api.v1.endpoints import auth

    monkeypatch.setattr(
        auth,
        "get_settings",
        lambda: SimpleNamespace(google_oauth_client_id=""),
    )
    with _build_test_client(tmp_path) as client:
        response = client.get("/api/v1/auth/google/config")

    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "client_id": None,
        "nonce": None,
    }


def test_google_auth_creates_user_and_rejects_replayed_nonce(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.auth import service as auth_service_module
    from backend.app.auth.service import AuthService
    from shared.exceptions import SecurityBoundaryError

    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        def set(self, key: str, value: str, *, ex: int, nx: bool) -> bool:
            if nx and key in self.values:
                return False
            self.values[key] = value
            return True

        def getdel(self, key: str) -> str | None:
            return self.values.pop(key, None)

    engine = create_db_engine(f"sqlite:///{tmp_path / 'google_auth.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    fake_redis = FakeRedis()
    monkeypatch.setattr(auth_service_module, "get_redis_client", lambda: fake_redis)
    monkeypatch.setattr(
        auth_service_module,
        "create_access_token",
        lambda *_args, **_kwargs: "issued-jwt",
    )
    service = AuthService()
    nonce = service.create_google_login_nonce()
    claims = {
        "sub": "google-user-123",
        "email": "Google.User@example.com",
        "email_verified": True,
        "nonce": nonce,
        "name": "Google User",
    }
    monkeypatch.setattr(
        auth_service_module,
        "verify_google_id_token",
        lambda _credential, _client_id: claims,
    )

    try:
        with session_factory() as db:
            user, token = service.authenticate_google_user(
                db,
                credential="verified-test-credential",
                nonce=nonce,
                client_id="test-client-id",
            )
            assert user.email == "google.user@example.com"
            assert user.google_sub == "google-user-123"
            assert user.full_name == "Google User"
            assert token

            with pytest.raises(SecurityBoundaryError, match="already used"):
                service.authenticate_google_user(
                    db,
                    credential="verified-test-credential",
                    nonce=nonce,
                    client_id="test-client-id",
                )
    finally:
        engine.dispose()


def test_google_auth_rejects_unverified_email(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.auth import service as auth_service_module
    from backend.app.auth.service import AuthService
    from shared.exceptions import SecurityBoundaryError

    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        def set(self, key: str, value: str, *, ex: int, nx: bool) -> bool:
            self.values[key] = value
            return True

    engine = create_db_engine(f"sqlite:///{tmp_path / 'google_unverified.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    fake_redis = FakeRedis()
    monkeypatch.setattr(auth_service_module, "get_redis_client", lambda: fake_redis)
    service = AuthService()
    nonce = service.create_google_login_nonce()
    monkeypatch.setattr(
        auth_service_module,
        "verify_google_id_token",
        lambda _credential, _client_id: {
            "sub": "google-user-456",
            "email": "unverified@example.com",
            "email_verified": False,
            "nonce": nonce,
        },
    )

    try:
        with session_factory() as db, pytest.raises(
            SecurityBoundaryError, match="not verified"
        ):
            service.authenticate_google_user(
                db,
                credential="verified-test-credential",
                nonce=nonce,
                client_id="test-client-id",
            )
    finally:
        engine.dispose()


def test_password_reset_is_generic_and_token_is_one_time(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.api.v1.endpoints import auth
    from backend.app.auth import service as auth_service_module

    class FakeRedis:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        def set(self, key: str, value: str, *, ex: int, nx: bool) -> bool:
            if nx and key in self.values:
                return False
            self.values[key] = value
            return True

        def getdel(self, key: str) -> str | None:
            return self.values.pop(key, None)

    fake_redis = FakeRedis()
    deliveries: list[tuple[str, str]] = []
    monkeypatch.setattr(auth_service_module, "get_redis_client", lambda: fake_redis)
    monkeypatch.setattr(
        auth,
        "_deliver_password_reset_email",
        lambda email, token: deliveries.append((email, token)),
    )

    with _build_test_client(tmp_path) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "reset-user@example.com",
                "full_name": "Reset User",
                "password": "OldPassword123!",
            },
        )
        assert registered.status_code == 201

        known_account = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "RESET-USER@example.com"},
        )
        repeated_request = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "reset-user@example.com"},
        )
        unknown_account = client.post(
            "/api/v1/auth/password/forgot",
            json={"email": "missing-user@example.com"},
        )
        assert known_account.status_code == 202
        assert repeated_request.status_code == 202
        assert known_account.json() == unknown_account.json()
        assert known_account.json() == repeated_request.json()
        assert len(deliveries) == 1
        assert deliveries[0][0] == "reset-user@example.com"

        reset = client.post(
            "/api/v1/auth/password/reset",
            json={
                "token": deliveries[0][1],
                "new_password": "NewPassword456!",
            },
        )
        assert reset.status_code == 200
        replay = client.post(
            "/api/v1/auth/password/reset",
            json={
                "token": deliveries[0][1],
                "new_password": "AnotherPassword789!",
            },
        )
        assert replay.status_code == 403
        assert client.post(
            "/api/v1/auth/login",
            json={
                "email": "reset-user@example.com",
                "password": "OldPassword123!",
            },
        ).status_code == 403
        assert client.post(
            "/api/v1/auth/login",
            json={
                "email": "reset-user@example.com",
                "password": "NewPassword456!",
            },
        ).status_code == 200


def test_password_reset_email_uses_configured_smtp_ssl(monkeypatch) -> None:
    from backend.app.auth import email as auth_email
    from backend.app.core.config import Settings

    sent_messages = []

    class FakeSMTP:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def login(self, _username: str, _password: str) -> None:
            return None

        def send_message(self, message) -> None:
            sent_messages.append(message)

    settings = Settings(
        _env_file=None,
        mail_enabled=True,
        mail_host="smtp.example.test",
        mail_port=465,
        mail_username="sender@example.test",
        mail_password="x" * 32,
        mail_from="sender@example.test",
        mail_use_ssl=True,
    )
    monkeypatch.setattr(auth_email, "get_settings", lambda: settings)
    monkeypatch.setattr(auth_email.smtplib, "SMTP_SSL", lambda *_args, **_kwargs: FakeSMTP())

    auth_email.send_password_reset_email(
        "recipient@example.test",
        "http://localhost:5174/reset-password?token=example",
    )

    assert len(sent_messages) == 1
    assert sent_messages[0]["To"] == "recipient@example.test"
    assert "token=example" in sent_messages[0].get_content()


def test_password_reset_mail_is_disabled_by_default(monkeypatch) -> None:
    from backend.app.auth import email as auth_email
    from backend.app.core.config import Settings
    from shared.exceptions import ProviderUnavailableError

    monkeypatch.setattr(
        auth_email,
        "get_settings",
        lambda: Settings(_env_file=None, mail_enabled=False),
    )
    with pytest.raises(ProviderUnavailableError, match="not enabled"):
        auth_email.send_password_reset_email(
            "recipient@example.test",
            "http://localhost:5174/reset-password?token=example",
        )


def test_health_marks_in_memory_vector_store_as_degraded(
    tmp_path: Path, monkeypatch
) -> None:
    import knowledge_engine.service as knowledge_service
    from backend.app.api.v1.endpoints import health

    class InMemoryKnowledgeService:
        vector_store = SimpleNamespace(store_name="in_memory_fallback")

        def check_health(self) -> tuple[bool, str]:
            return True, "In-memory fallback vector store active."

    monkeypatch.setattr(
        knowledge_service,
        "get_knowledge_service",
        lambda: InMemoryKnowledgeService(),
    )
    monkeypatch.setattr(
        health,
        "check_redis_connectivity",
        lambda: (True, "Redis PING succeeded."),
    )

    with _build_test_client(tmp_path) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    vector_store = next(
        component for component in data["components"] if component["name"] == "vector_store"
    )
    assert data["status"] == "degraded"
    assert vector_store["healthy"] is False
    assert "will not persist" in vector_store["details"]


def test_health_and_project_crud_and_safe_zip_upload(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        health_resp = client.get("/api/v1/health")
        assert health_resp.status_code == 200
        health_data = health_resp.json()
        assert health_data["app_name"] == "CodeLens AI"
        db_comp = next(c for c in health_data["components"] if c["name"] == "database")
        assert db_comp["healthy"] is True
        if any(not component["healthy"] for component in health_data["components"]):
            assert health_data["status"] == "degraded"

        # Register + login + RBAC check
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "dev1@codelens.local",
                "full_name": "Dev One",
                "password": "SecurePassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]

        me = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["email"] == "dev1@codelens.local"

        client.cookies.clear()
        assert client.get("/api/v1/projects").status_code == 401
        auth_headers = {"Authorization": f"Bearer {token}"}

        # Developer role cannot list all users (requires ADMIN/OWNER)
        forbidden = client.get("/api/v1/users", headers=auth_headers)
        assert forbidden.status_code == 403

        # Create project
        created = client.post(
            "/api/v1/projects",
            json={
                "name": "Demo Service",
                "source_type": "zip_archive",
                "description": "Uploaded archive test",
            },
            headers=auth_headers,
        )
        assert created.status_code == 201
        project_id = created.json()["id"]

        updated = client.patch(
            f"/api/v1/projects/{project_id}",
            json={"name": "Demo Service Updated"},
            headers=auth_headers,
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Demo Service Updated"

        other_reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "dev2@codelens.local",
                "full_name": "Dev Two",
                "password": "SecurePassword456!",
            },
        )
        other_headers = {
            "Authorization": f"Bearer {other_reg.json()['access_token']}"
        }
        assert client.get(
            f"/api/v1/projects/{project_id}", headers=other_headers
        ).status_code == 404
        assert client.get("/api/v1/projects", headers=other_headers).json() == []

        # Valid ZIP upload
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("app/main.py", "def hello():\n    return 'world'\n")
        buf.seek(0)
        up = client.post(
            f"/api/v1/projects/{project_id}/upload",
            files={"file": ("demo.zip", buf.getvalue(), "application/zip")},
            headers=auth_headers,
        )
        assert up.status_code == 200
        assert up.json()["synced_files"] == 1

        files_resp = client.get(
            f"/api/v1/projects/{project_id}/files", headers=auth_headers
        )
        assert files_resp.status_code == 200
        assert files_resp.json()[0]["relative_path"] == "app/main.py"

        # Zip-slip traversal upload MUST be rejected with 403
        bad_buf = io.BytesIO()
        with zipfile.ZipFile(bad_buf, "w") as zf:
            zf.writestr("safe.txt", "should not be extracted")
            zf.writestr("../../evil.txt", "pwned")
        bad_buf.seek(0)
        bad_up = client.post(
            f"/api/v1/projects/{project_id}/upload",
            files={"file": ("evil.zip", bad_buf.getvalue(), "application/zip")},
            headers=auth_headers,
        )
        assert bad_up.status_code == 403
        assert not (Path(created.json()["workspace_path"]) / "safe.txt").exists()


def test_invalid_project_id_validation(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "validation@codelens.local",
                "full_name": "Validation User",
                "password": "SecurePassword123!",
            },
        )
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        resp = client.get("/api/v1/projects/!invalid!", headers=headers)
        assert resp.status_code == 422


def test_organization_registration_creates_owner_membership(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "owner@codelens.local",
                "full_name": "Org Owner",
                "password": "SecurePassword123!",
                "organization_name": "Example Team",
            },
        )
        assert registered.status_code == 201
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}

        duplicate_org_name = client.post(
            "/api/v1/auth/register",
            json={
                "email": "second-owner@codelens.local",
                "full_name": "Second Owner",
                "password": "SecurePassword456!",
                "organization_name": "Example Team",
            },
        )
        assert duplicate_org_name.status_code == 422

        organizations = client.get("/api/v1/organizations/me", headers=headers)
        assert organizations.status_code == 200
        assert organizations.json()[0]["role"] == "owner"

        second_org = client.post(
            "/api/v1/organizations",
            json={"name": "Second Team"},
            headers=headers,
        )
        assert second_org.status_code == 201
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "Team Project",
                "organization_id": second_org.json()["id"],
            },
            headers=headers,
        )
        assert project.status_code == 201
        assert project.json()["organization_id"] == second_org.json()["id"]


def test_organization_membership_and_read_only_role(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        owner = client.post(
            "/api/v1/auth/register",
            json={
                "email": "team-owner@codelens.local",
                "full_name": "Team Owner",
                "password": "SecurePassword123!",
                "organization_name": "Read Only Team",
            },
        )
        owner_headers = {"Authorization": f"Bearer {owner.json()['access_token']}"}
        org_id = owner.json()["user"]["organization_id"]
        project = client.post(
            "/api/v1/projects",
            json={"name": "Shared Workspace"},
            headers=owner_headers,
        ).json()

        member = client.post(
            "/api/v1/auth/register",
            json={
                "email": "team-viewer@codelens.local",
                "full_name": "Team Viewer",
                "password": "SecurePassword456!",
            },
        )
        added = client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"email": "team-viewer@codelens.local", "role": "viewer"},
            headers=owner_headers,
        )
        assert added.status_code == 201
        viewer_headers = {"Authorization": f"Bearer {member.json()['access_token']}"}
        assert client.get(
            f"/api/v1/projects/{project['id']}", headers=viewer_headers
        ).status_code == 200
        assert client.patch(
            f"/api/v1/projects/{project['id']}",
            json={"name": "Unauthorized Rename"},
            headers=viewer_headers,
        ).status_code == 404
        assert client.request(
            "DELETE",
            f"/api/v1/projects/{project['id']}",
            json={"confirm_project_name": project["name"]},
            headers=viewer_headers,
        ).status_code == 404


def test_index_job_submission_and_access_control(
    tmp_path: Path, monkeypatch
) -> None:
    from backend.app.api.v1.endpoints import jobs

    monkeypatch.setattr(
        jobs.index_project_task,
        "delay",
        lambda *args: SimpleNamespace(id="celery-test-task"),
    )
    with _build_test_client(tmp_path) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "job-owner@codelens.local",
                "full_name": "Job Owner",
                "password": "SecurePassword123!",
            },
        )
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        project = client.post(
            "/api/v1/projects",
            json={"name": "Job Project"},
            headers=headers,
        ).json()

        response = client.post(
            "/api/v1/jobs/index",
            json={"project_id": project["id"]},
            headers=headers,
        )
        assert response.status_code == 202
        assert response.json()["celery_task_id"] == "celery-test-task"
        assert client.get(
            f"/api/v1/jobs/{response.json()['id']}", headers=headers
        ).status_code == 200
        other = client.post(
            "/api/v1/auth/register",
            json={
                "email": "job-other@codelens.local",
                "full_name": "Other User",
                "password": "SecurePassword456!",
            },
        )
        other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
        assert client.get(
            f"/api/v1/jobs/{response.json()['id']}", headers=other_headers
        ).status_code == 404


def test_chat_ask_persists_normalized_messages(
    tmp_path: Path, monkeypatch
) -> None:
    import knowledge_engine.service as knowledge_service

    class EmptyRetrieval:
        warnings: list[str] = []
        chunks: list[object] = []
        citations: list[object] = []

    class FakeKnowledgeService:
        def retrieve_context(self, project_id: str, question: str, *, top_k: int):
            return EmptyRetrieval()

    monkeypatch.setattr(
        knowledge_service,
        "get_knowledge_service",
        lambda: FakeKnowledgeService(),
    )
    with _build_test_client(tmp_path) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "chat-owner@codelens.local",
                "full_name": "Chat Owner",
                "password": "SecurePassword123!",
            },
        )
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        project = client.post(
            "/api/v1/projects",
            json={"name": "Chat Project"},
            headers=headers,
        ).json()

        answer = client.post(
            "/api/v1/chat/ask",
            json={"project_id": project["id"], "question": "What is in this repo?"},
            headers=headers,
        )
        assert answer.status_code == 200
        conversations = client.get(
            f"/api/v1/chat/{project['id']}/conversations",
            headers=headers,
        )
        assert conversations.status_code == 200
        messages = conversations.json()[0]["messages"]
        assert [message["role"] for message in messages] == ["user", "assistant"]


def test_production_settings_require_configured_secret() -> None:
    with pytest.raises(PydanticValidationError):
        Settings(_env_file=None, app_env="production")
    assert len(
        Settings(
            _env_file=None,
            app_env="production",
            secret_key="s" * 32,
            vault_master_key="v" * 32,
        ).secret_key
    ) == 32


def test_project_delete_requires_explicit_name_confirmation(
    tmp_path: Path, monkeypatch
) -> None:
    import knowledge_engine.service as knowledge_service

    monkeypatch.setattr(
        knowledge_service,
        "get_knowledge_service",
        lambda: SimpleNamespace(delete_project_index=lambda _project_id: 0),
    )
    with _build_test_client(tmp_path) as client:
        registered = client.post(
            "/api/v1/auth/register",
            json={
                "email": "delete-owner@codelens.local",
                "full_name": "Delete Owner",
                "password": "SecurePassword123!",
            },
        )
        headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        project = client.post(
            "/api/v1/projects",
            json={"name": "Confirm Before Delete"},
            headers=headers,
        ).json()
        workspace = Path(project["workspace_path"])

        rejected = client.request(
            "DELETE",
            f"/api/v1/projects/{project['id']}",
            json={"confirm_project_name": "Wrong Name"},
            headers=headers,
        )
        assert rejected.status_code == 409
        assert workspace.exists()

        deleted = client.request(
            "DELETE",
            f"/api/v1/projects/{project['id']}",
            json={"confirm_project_name": project["name"]},
            headers=headers,
        )
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert not workspace.exists()
        assert client.get(
            f"/api/v1/projects/{project['id']}", headers=headers
        ).status_code == 404


def test_agent_run_routes_workflow_and_approval_resume(tmp_path: Path) -> None:
    with _build_test_client(tmp_path) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "agent-runner@codelens.local",
                "full_name": "Agent Runner",
                "password": "SecurePassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
        client.cookies.clear()

        project_id = client.post(
            "/api/v1/projects",
            json={"name": "Agent Demo", "source_type": "zip_archive"},
            headers=headers,
        ).json()["id"]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("app/main.py", "def hello():\n    return 'world'\n")
        client.post(
            f"/api/v1/projects/{project_id}/upload",
            files={"file": ("demo.zip", buf.getvalue(), "application/zip")},
            headers=headers,
        )

        run = client.post(
            "/api/v1/agents/run",
            json={
                "project_id": project_id,
                "instruction": "Analyze the project",
                "workflow_name": "project_analysis",
                "max_retries": 0,
                "timeout_seconds": 60,
            },
            headers=headers,
        )
        assert run.status_code == 200
        body = run.json()
        assert body["routing_reason"] == "named_workflow:project_analysis"
        assert body["execution_plan"] == ["project_analysis"]
        assert body["agent_outputs"]["project_analysis"]["task_id"] == body["task_id"]
        assert body["progress"]["finished_agents"] == 1

        paused = client.post(
            "/api/v1/agents/run",
            json={
                "project_id": project_id,
                "instruction": "Analyze before release",
                "workflow_name": "project_analysis",
                "parameters": {"environment": "production"},
            },
            headers=headers,
        ).json()
        assert paused["awaiting_approval"] is True
        assert paused["status"] == "blocked"
        assert paused["agent_outputs"] == {}

        approved = client.post(
            f"/api/v1/agents/approvals/{paused['thread_id']}",
            json={"approved": True, "actor": "reviewer"},
            headers=headers,
        )
        assert approved.status_code == 200
        assert approved.json()["awaiting_approval"] is False
        assert "project_analysis" in approved.json()["agent_outputs"]

        missing = client.post(
            "/api/v1/agents/approvals/unknown",
            json={"approved": True},
            headers=headers,
        )
        assert missing.status_code == 404

        with client.stream(
            "POST",
            "/api/v1/agents/run/stream",
            json={
                "project_id": project_id,
                "instruction": "Analyze the project",
                "workflow_name": "project_analysis",
            },
            headers=headers,
        ) as stream:
            assert stream.headers["content-type"].startswith("text/event-stream")
            raw = "".join(stream.iter_text())
        events = [block for block in raw.split("\n\n") if block.strip()]
        names = [block.split("\n", 1)[0].removeprefix("event: ") for block in events]
        assert names[-1] == "result"
        assert names.count("progress") >= 3
        assert '"workflow_started"' in events[0]
        final = json.loads(events[-1].split("data: ", 1)[1])
        assert final["agent_outputs"]["project_analysis"]["status"] == "completed"
        assert final["execution_id"]
