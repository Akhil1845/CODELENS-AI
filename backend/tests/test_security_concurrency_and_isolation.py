"""Regression tests for Redis lease concurrency, Ollama pull cleanup/limits, and Celery dispatch."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.rate_limit import (
    ConcurrencyLease,
    _memory_concurrency,
    acquire_concurrency_slot,
    release_concurrency_slot,
    reset_in_memory_rate_limits,
)
from backend.app.core.storage import FileStorageService
from backend.app.database.session import Base, create_db_engine, get_db, get_session_factory
from backend.app.dependencies.services import get_import_manager, get_project_service
from backend.app.jobs.celery_app import celery_app
from backend.app.main import create_app
from backend.app.models.entities import User
from backend.app.projects.service import ProjectService
from backend.app.repository.service import RepositoryImportManager
from shared.enums import UserRole


class _FakeRedisZSet:
    """In-memory simulation of Redis sorted-set lease Lua scripts."""

    def __init__(self) -> None:
        self.zsets: dict[str, dict[str, float]] = {}
        self.ttls: dict[str, int] = {}
        self.expire_calls: int = 0

    def eval(self, script: str, numkeys: int, *args):
        assert numkeys == 1
        key = str(args[0])
        lease_id = str(args[1])
        if "ZREMRANGEBYSCORE" in script:
            now_ms = float(args[2])
            expires_at_ms = float(args[3])
            limit = int(args[4])
            ttl_seconds = int(args[5])
            bucket = self.zsets.setdefault(key, {})
            for lid in [k for k, score in bucket.items() if score <= now_ms]:
                del bucket[lid]
            if len(bucket) >= limit:
                return 0
            bucket[lease_id] = expires_at_ms
            self.ttls[key] = ttl_seconds
            self.expire_calls += 1
            return 1
        bucket = self.zsets.get(key, {})
        removed = 1 if bucket.pop(lease_id, None) is not None else 0
        if not bucket:
            self.zsets.pop(key, None)
            self.ttls.pop(key, None)
        return removed


def test_concurrency_limit_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError):
        acquire_concurrency_slot("ollama:pull:concurrent", limit=0)
    with pytest.raises(ValueError):
        acquire_concurrency_slot("ollama:pull:concurrent", limit=-3)


def test_redis_lease_atomic_isolation_expiry_and_no_ttl_refresh_on_reject() -> None:
    fake = _FakeRedisZSet()
    with patch("backend.app.core.rate_limit.get_redis_client", return_value=fake):
        lease1 = acquire_concurrency_slot("ollama:pull:concurrent", limit=2, ttl_seconds=60)
        lease2 = acquire_concurrency_slot("ollama:pull:concurrent", limit=2, ttl_seconds=60)
        assert lease1.use_redis is True
        assert fake.expire_calls == 2

        # Third concurrent request is rejected and must NOT refresh TTL
        with pytest.raises(HTTPException) as exc_info:
            acquire_concurrency_slot("ollama:pull:concurrent", limit=2, ttl_seconds=60)
        assert exc_info.value.status_code == 429
        assert fake.expire_calls == 2

        # Forged/other lease cannot release lease1's or lease2's slot
        release_concurrency_slot(
            ConcurrencyLease(key="ollama:pull:concurrent", lease_id="other-request", use_redis=True)
        )
        assert len(fake.zsets["ollama:pull:concurrent"]) == 2

        # Releasing lease1 frees exactly one slot
        release_concurrency_slot(lease1)
        assert len(fake.zsets["ollama:pull:concurrent"]) == 1

        # Simulate lease2 expiring -> next acquisition cleans it up and succeeds
        fake.zsets["ollama:pull:concurrent"][lease2.lease_id] = time.time() * 1000 - 5000
        lease3 = acquire_concurrency_slot("ollama:pull:concurrent", limit=1, ttl_seconds=60)
        assert lease3.lease_id in fake.zsets["ollama:pull:concurrent"]
        release_concurrency_slot(lease3)
        assert "ollama:pull:concurrent" not in fake.zsets


def test_redis_release_error_does_not_decrement_memory_counter() -> None:
    reset_in_memory_rate_limits()
    mem_lease = ConcurrencyLease(key="ollama:pull:concurrent", lease_id="mem-1", use_redis=False)
    _memory_concurrency["ollama:pull:concurrent"] = {"mem-1": time.monotonic() + 60}

    class _BrokenRedis:
        def eval(self, *_args):
            raise RedisError("connection lost")

    redis_lease = ConcurrencyLease(key="ollama:pull:concurrent", lease_id="mem-1", use_redis=True)
    with patch("backend.app.core.rate_limit.get_redis_client", return_value=_BrokenRedis()):
        release_concurrency_slot(redis_lease)

    # In-memory lease must remain untouched
    assert "mem-1" in _memory_concurrency["ollama:pull:concurrent"]
    release_concurrency_slot(mem_lease)
    reset_in_memory_rate_limits()


def test_production_redis_unavailable_returns_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "prod-secret-key-with-sufficient-entropy-0123456789")
    monkeypatch.setenv("VAULT_MASTER_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")
    get_settings.cache_clear()
    try:
        class _BrokenRedis:
            def eval(self, *_args):
                raise RedisError("redis down")

        with patch("backend.app.core.rate_limit.get_redis_client", return_value=_BrokenRedis()):
            with pytest.raises(HTTPException) as exc_info:
                acquire_concurrency_slot("ollama:pull:concurrent", limit=2)
            assert exc_info.value.status_code == 503
    finally:
        get_settings.cache_clear()


def _build_admin_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, dict[str, str]]:
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("STORAGE_ROOT", str(storage_root))
    get_settings.cache_clear()
    reset_in_memory_rate_limits()
    engine = create_db_engine(f"sqlite:///{tmp_path / 'sec_ollama.sqlite'}")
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
    client = TestClient(app)
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "sec_admin@codelens.dev", "password": "StrongPassword123!", "full_name": "Sec Admin"},
    )
    assert reg.status_code == 201
    with session_factory() as db:
        user = db.query(User).filter(User.email == "sec_admin@codelens.dev").first()
        assert user is not None
        user.role = UserRole.ADMIN.value
        db.commit()
    return client, {"Authorization": f"Bearer {reg.json()['access_token']}"}


def test_ollama_slot_cleanup_on_errors_timeouts_and_knowledge_size_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OLLAMA_PULL_MAX_CONCURRENT", "1")
    monkeypatch.setenv("OLLAMA_PULL_RATE_LIMIT", "20")
    monkeypatch.setenv("OLLAMA_PULL_MAX_MODEL_BYTES", "1000")
    client, headers = _build_admin_client(tmp_path, monkeypatch)

    try:
        # 1. Timeout releases slot so subsequent pull succeeds
        with patch("httpx.AsyncClient.stream", side_effect=httpx.ReadTimeout("timed out")):
            r1 = client.post("/api/v1/agents/models/ollama/pull", json={"model": "llama3.2"}, headers=headers)
            assert r1.status_code == 200
            assert "Timed out" in r1.text
        assert not _memory_concurrency.get("ollama:pull:concurrent")

        # 2. Upstream HTTP 500 does not leak raw body and releases slot
        class _ErrStream:
            status_code = 500

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def aread(self):
                return b"INTERNAL_RAW_STACKTRACE_SECRET"

        with patch("httpx.AsyncClient.stream", return_value=_ErrStream()):
            r2 = client.post("/api/v1/agents/models/ollama/pull", json={"model": "llama3.2"}, headers=headers)
            assert r2.status_code == 200
            assert "INTERNAL_RAW_STACKTRACE_SECRET" not in r2.text
            assert "HTTP 500" in r2.text
        assert not _memory_concurrency.get("ollama:pull:concurrent")

        # 3. Knowledge pull enforces cumulative model-size limit and releases slot
        class _CumulativeOversizedStream:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def aiter_lines(self):
                yield json.dumps({"status": "downloading", "digest": "sha256:a", "completed": 600, "total": 600})
                yield json.dumps({"status": "downloading", "digest": "sha256:b", "completed": 600, "total": 600})

        with patch("httpx.AsyncClient.stream", return_value=_CumulativeOversizedStream()):
            r3 = client.post("/api/v1/knowledge/ollama/pull", json={"model": "llama3.2"}, headers=headers)
            assert r3.status_code == 413
        assert not _memory_concurrency.get("ollama:pull:concurrent")
    finally:
        get_settings.cache_clear()
        reset_in_memory_rate_limits()


def test_celery_worker_retries_preserved_while_api_dispatch_fails_fast() -> None:
    # Worker-global Celery configuration must NOT disable startup retries
    assert celery_app.conf.get("broker_connection_retry") is not False
    assert celery_app.conf.get("broker_connection_retry_on_startup") is not False
