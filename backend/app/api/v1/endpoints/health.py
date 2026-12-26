"""Health and readiness endpoints reflecting actual observed infrastructure status."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.session import check_database_connectivity, get_db
from backend.app.jobs.redis_client import check_redis_connectivity
from shared.schemas import HealthComponentStatus, HealthStatus

router = APIRouter(prefix="/health", tags=["Health"])


@router.get("", response_model=HealthStatus, summary="Platform health check")
async def get_health(db: Session = Depends(get_db)) -> HealthStatus:
    settings = get_settings()
    db_ok, db_msg = check_database_connectivity(db.get_bind())
    redis_ok, redis_msg = check_redis_connectivity()

    from knowledge_engine.service import get_knowledge_service

    knowledge_service = get_knowledge_service()
    vs_ok, vs_msg = knowledge_service.check_health()
    if knowledge_service.vector_store.store_name == "in_memory_fallback":
        vs_ok = False
        vs_msg = "In-memory fallback is active; vector data will not persist across restarts."

    components = [
        HealthComponentStatus(
            name="api",
            healthy=True,
            status="healthy",
            details="FastAPI server is responsive.",
        ),
        HealthComponentStatus(
            name="database",
            healthy=db_ok,
            status="healthy" if db_ok else "unavailable",
            details=db_msg,
        ),
        HealthComponentStatus(
            name="redis",
            healthy=redis_ok,
            status="healthy" if redis_ok else "unavailable",
            details=redis_msg,
        ),
        HealthComponentStatus(
            name="vector_store",
            healthy=vs_ok,
            status="healthy" if vs_ok else "degraded",
            details=vs_msg,
        ),
    ]

    overall = "healthy" if all(component.healthy for component in components) else "degraded"
    return HealthStatus(
        status=overall,
        app_name=settings.app_name,
        version=settings.app_version,
        components=components,
    )
