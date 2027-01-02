"""Regression tests for HttpOnly cookie auth, CSRF protection, and JWT revocation (SEC-003)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.api.v1.endpoints import auth as auth_endpoints
from backend.app.auth import service as auth_service_mod
from backend.app.core import rate_limit as rate_limit_mod
from backend.app.core.config import get_settings
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies import auth as auth_deps
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.middleware.csrf import ACCESS_COOKIE_NAME, CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager


class _FakeRedis:
    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self._store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self._store[key] = str(value)
        return True

    def exists(self, key: str) -> int:
        return 1 if key in self._store else 0

    def incr(self, key: str) -> int:
        val = int(self._store.get(key, "0")) + 1
        self._store[key] = str(val)
        return val

    def expire(self, key: str, seconds: int) -> bool:
        return True

    def delete(self, key: str) -> int:
        return 1 if self._store.pop(key, None) is not None else 0


def _install_fake_redis(monkeypatch) -> _FakeRedis:
    fake = _FakeRedis()
    monkeypatch.setattr(auth_endpoints, "get_redis_client", lambda: fake)
    monkeypatch.setattr(auth_service_mod, "get_redis_client", lambda: fake)
    monkeypatch.setattr(auth_deps, "get_redis_client", lambda: fake)
    monkeypatch.setattr(rate_limit_mod, "get_redis_client", lambda: fake)
    return fake


def _build_client(tmp_path: Path) -> TestClient:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'session_csrf.sqlite'}")
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory(engine)
    storage = FileStorageService(storage_root=tmp_path / "storage")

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


def test_cookie_auth_csrf_and_logout_revocation(tmp_path: Path, monkeypatch) -> None:
    _install_fake_redis(monkeypatch)
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "cookie-user@codelens.local",
                "full_name": "Cookie User",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        set_cookies = reg.headers.get_list("set-cookie")
        access_cookie_header = next(c for c in set_cookies if f"{ACCESS_COOKIE_NAME}=" in c)
        csrf_cookie_header = next(c for c in set_cookies if f"{CSRF_COOKIE_NAME}=" in c)

        assert "HttpOnly" in access_cookie_header
        assert "samesite=lax" in access_cookie_header.lower()
        assert "HttpOnly" not in csrf_cookie_header

        csrf_token = client.cookies.get(CSRF_COOKIE_NAME)
        assert csrf_token
        bearer_token = reg.json()["access_token"]

        # Cookie-only GET works without Authorization header
        me_res = client.get("/api/v1/users/me")
        assert me_res.status_code == 200
        assert me_res.json()["email"] == "cookie-user@codelens.local"

        # Cookie-authenticated state-changing request WITHOUT X-CSRF-Token is rejected (403)
        missing_csrf = client.post(
            "/api/v1/projects",
            json={"name": "No CSRF Project", "description": "Should fail"},
        )
        assert missing_csrf.status_code == 403
        assert missing_csrf.json()["error"]["code"] == "csrf_failed"

        # Mismatched X-CSRF-Token is rejected (403)
        bad_csrf = client.post(
            "/api/v1/projects",
            json={"name": "Bad CSRF Project", "description": "Should fail"},
            headers={CSRF_HEADER_NAME: "wrong-token"},
        )
        assert bad_csrf.status_code == 403

        # Matching X-CSRF-Token succeeds (201)
        ok_csrf = client.post(
            "/api/v1/projects",
            json={"name": "CSRF Verified Project", "description": "Should succeed"},
            headers={CSRF_HEADER_NAME: csrf_token},
        )
        assert ok_csrf.status_code == 201

        # Logout with CSRF clears cookies and revokes the JWT jti
        logout_res = client.post("/api/v1/auth/logout", headers={CSRF_HEADER_NAME: csrf_token})
        assert logout_res.status_code == 200
        assert logout_res.json()["message"] == "Signed out."

        # Subsequent cookie-only request is rejected
        after_logout = client.get("/api/v1/users/me")
        assert after_logout.status_code == 401

        # Even if an attacker replays the old Bearer token after logout, jti revocation rejects it
        replay_res = client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {bearer_token}"},
        )
        assert replay_res.status_code == 401


def test_remember_me_and_production_secure_cookie_flags(tmp_path: Path, monkeypatch) -> None:
    _install_fake_redis(monkeypatch)
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "remember@codelens.local",
                "full_name": "Remember User",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201

        settings = get_settings()
        monkeypatch.setattr(settings, "app_env", "production")

        login_res = client.post(
            "/api/v1/auth/login",
            json={
                "email": "remember@codelens.local",
                "password": "StrongPassword123!",
                "remember_me": True,
            },
        )
        assert login_res.status_code == 200
        set_cookies = login_res.headers.get_list("set-cookie")
        access_cookie_header = next(c for c in set_cookies if f"{ACCESS_COOKIE_NAME}=" in c)
        assert "Max-Age=2592000" in access_cookie_header
        assert "Secure" in access_cookie_header
        assert "HttpOnly" in access_cookie_header


def test_bearer_client_bypasses_csrf_and_expired_jwt_rejected(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    with client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "api-client@codelens.local",
                "full_name": "API Client",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        user_id = reg.json()["user"]["id"]

        # Clear cookies to simulate pure Bearer API/SDK/VS Code client
        client.cookies.clear()
        bearer_post = client.post(
            "/api/v1/projects",
            json={"name": "Bearer Client Project", "description": "API client"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert bearer_post.status_code == 201

        # Expired JWT must be rejected
        settings = get_settings()
        expired = jwt.encode(
            {
                "sub": user_id,
                "jti": "expired-jti-test",
                "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
                "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
            },
            settings.secret_key,
            algorithm=settings.jwt_algorithm,
        )
        expired_res = client.get(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {expired}"},
        )
        assert expired_res.status_code == 401


def test_agent_stream_and_approval_enforce_auth_csrf_and_project_rbac(tmp_path: Path) -> None:
    client = _build_client(tmp_path)
    with client:
        owner = client.post(
            "/api/v1/auth/register",
            json={
                "email": "agent-owner@codelens.local",
                "full_name": "Agent Owner",
                "password": "StrongPassword123!",
            },
        )
        assert owner.status_code == 201
        owner_csrf = client.cookies.get(CSRF_COOKIE_NAME)
        assert owner_csrf

        # Cookie-authenticated POST /agents/run/stream without X-CSRF-Token -> 403
        no_csrf = client.post(
            "/api/v1/agents/run/stream",
            json={"project_id": "nonexistent", "instruction": "Analyze"},
        )
        assert no_csrf.status_code == 403
        assert no_csrf.json()["error"]["code"] == "csrf_failed"

        proj = client.post(
            "/api/v1/projects",
            json={"name": "Private Agent Project", "description": "RBAC test"},
            headers={CSRF_HEADER_NAME: owner_csrf},
        )
        assert proj.status_code == 201
        project_id = proj.json()["id"]

        # Unauthenticated requests to stream & approval endpoints -> 401
        client.cookies.clear()
        assert (
            client.post(
                "/api/v1/agents/run/stream",
                json={"project_id": project_id, "instruction": "Analyze"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/agents/approvals/thread-1",
                json={"approved": True},
            ).status_code
            == 401
        )

        # Separate non-member user cannot stream agents on owner's private project -> 403
        other = client.post(
            "/api/v1/auth/register",
            json={
                "email": "agent-intruder@codelens.local",
                "full_name": "Intruder",
                "password": "StrongPassword123!",
            },
        )
        assert other.status_code == 201
        other_token = other.json()["access_token"]
        client.cookies.clear()

        # Separate non-member user cannot stream agents on owner's private project (404 to prevent IDOR enumeration)
        cross_user = client.post(
            "/api/v1/agents/run/stream",
            json={"project_id": project_id, "instruction": "Analyze"},
            headers={"Authorization": f"Bearer {other_token}"},
        )
        assert cross_user.status_code in {403, 404}

