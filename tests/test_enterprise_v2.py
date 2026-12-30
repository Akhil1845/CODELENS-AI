"""Regression tests for enterprise v2 features: Webhooks, WebSocket collab, Billing, SOC2, Federation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.main import create_app
from backend.app.models.entities import User
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from shared.enums import UserRole


def _build_app(tmp_path: Path):
    engine = create_db_engine(f"sqlite:///{tmp_path / 'enterprise_v2.sqlite'}")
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
    return app, session_factory


def test_webhooks_billing_soc2_federation_and_ws(tmp_path: Path) -> None:
    app, session_factory = _build_app(tmp_path)
    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "email": "akhil-v2@codelens.local",
                "full_name": "Akhil",
                "password": "StrongPassword123!",
            },
        )
        assert reg.status_code == 201
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        # 1. Webhooks (SSRF rejected + public URL created + listed + deleted)
        bad_wh = client.post(
            "/api/v1/webhooks",
            headers=headers,
            json={"name": "BadLocal", "target_url": "http://127.0.0.1:9000/hook"},
        )
        assert bad_wh.status_code == 422

        ok_wh = client.post(
            "/api/v1/webhooks",
            headers=headers,
            json={"name": "ProdHook", "target_url": "https://example.com/webhooks/codelens"},
        )
        assert ok_wh.status_code == 201
        wh_id = ok_wh.json()["id"]
        assert ok_wh.json()["masked_secret"].startswith("whse")
        assert len(client.get("/api/v1/webhooks", headers=headers).json()) == 1
        assert client.delete(f"/api/v1/webhooks/{wh_id}", headers=headers).status_code == 200

        # 2. Billing & Marketplace Revenue Share
        sub_up = client.put(
            "/api/v1/billing/subscription",
            headers=headers,
            json={"plan_tier": "pro"},
        )
        assert sub_up.status_code == 200
        assert sub_up.json()["monthly_quota_usd"] == 49.0

        split = client.post(
            "/api/v1/billing/marketplace/payout-split",
            headers=headers,
            json={"author_share_pct": 80.0},
        )
        assert split.status_code == 200
        assert split.json()["platform_share_pct"] == 20.0
        assert client.get("/api/v1/billing/marketplace/revenue", headers=headers).json()["author_share_pct"] == 80.0

        # 3. Multi-Org Federation Trust
        org = client.post("/api/v1/organizations", headers=headers, json={"name": "AcmeSec"})
        assert org.status_code == 201
        org_id = org.json()["id"]
        fed = client.post(
            f"/api/v1/organizations/{org_id}/federation",
            headers=headers,
            json={"target_org_slug": "partner-org", "scopes": ["reports"]},
        )
        assert fed.status_code == 201
        assert len(client.get(f"/api/v1/organizations/{org_id}/federation", headers=headers).json()) == 1

        # 4. SOC2 Evidence (Admin-only)
        assert client.get("/api/v1/audit/soc2/evidence", headers=headers).status_code == 403
        with session_factory() as db:
            u = db.query(User).filter(User.email == "akhil-v2@codelens.local").first()
            assert u is not None
            u.role = UserRole.ADMIN
            db.commit()
        soc2 = client.get("/api/v1/audit/soc2/evidence", headers=headers)
        assert soc2.status_code == 200
        assert "CC8.1_audit_logging" in soc2.json()["criteria"]

        # 5. Real-time WebSocket Collaboration Room
        with (
            client.websocket_connect("/api/v1/projects/p-ws/comments/ws") as ws1,
            client.websocket_connect("/api/v1/projects/p-ws/comments/ws") as ws2,
        ):
            ws1.send_json({"type": "cursor", "line": 42})
            msg = ws2.receive_json()
            assert msg["project_id"] == "p-ws"
            assert msg["payload"]["line"] == 42
