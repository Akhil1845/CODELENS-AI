"""Background job definitions for repository indexing and multi-agent analysis."""

from __future__ import annotations

import asyncio
from typing import Any

from backend.app.database.session import get_session_factory
from backend.app.jobs.celery_app import celery_app
from backend.app.models.entities import BackgroundJob
from shared.enums import JobStatus


@celery_app.task(name="codelens.jobs.index_project")
def index_project_task(job_id: str, project_id: str, project_path: str) -> dict[str, Any]:
    """Celery task that indexes a project into Knowledge Engine and updates job status."""
    from knowledge_engine.service import get_knowledge_service

    session_factory = get_session_factory()
    db = session_factory()
    try:
        job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
        if job:
            job.status = JobStatus.RUNNING.value
            db.commit()

        summary = get_knowledge_service().ingest_project(project_id, project_path)
        payload = summary.model_dump(mode="json")

        if job:
            job.status = JobStatus.COMPLETED.value
            job.result = payload
            db.commit()
        return payload
    except Exception as exc:
        if job := db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first():
            job.status = JobStatus.FAILED.value
            job.error_message = f"{type(exc).__name__}: {exc}"
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="codelens.jobs.run_workflow")
def run_workflow_task(
    job_id: str, project_id: str, project_path: str, instruction: str
) -> dict[str, Any]:
    """Celery task that executes the central LangGraph workflow."""
    from agent_engine.orchestrator.graph import get_orchestrator

    session_factory = get_session_factory()
    db = session_factory()
    try:
        job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
        if job:
            job.status = JobStatus.RUNNING.value
            db.commit()

        result = asyncio.run(
            get_orchestrator().execute(
                project_id=project_id,
                project_path=project_path,
                instruction=instruction,
            )
        )
        if job:
            job.status = JobStatus.COMPLETED.value
            job.result = result
            db.commit()
        return result
    except Exception as exc:
        if job := db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first():
            job.status = JobStatus.FAILED.value
            job.error_message = f"{type(exc).__name__}: {exc}"
            db.commit()
        raise
    finally:
        db.close()


@celery_app.task(name="codelens.jobs.analyze_intelligence")
def run_intelligence_analysis_task(
    job_id: str, project_id: str, project_path: str, max_file_bytes: int | None = None
) -> dict[str, Any]:
    """Celery task that runs Project Intelligence asynchronously and persists the report."""
    from backend.app.models.entities import Project
    from backend.app.services.orchestration_bridge import BackendModuleCoordinator
    from intelligence.service import get_intelligence_service

    session_factory = get_session_factory()
    db = session_factory()
    try:
        job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
        if job:
            job.status = JobStatus.RUNNING.value
            db.commit()

        report = get_intelligence_service().analyze_project(
            project_id, project_path, max_file_bytes=max_file_bytes
        )
        project = db.query(Project).filter(Project.id == project_id).first()
        if project:
            BackendModuleCoordinator().persist_intelligence_report(db, project, report)
        payload = report.model_dump(mode="json")

        if job:
            job.status = JobStatus.COMPLETED.value
            job.result = payload
            db.commit()
        return payload
    except Exception as exc:
        if job := db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first():
            job.status = JobStatus.FAILED.value
            job.error_message = f"{type(exc).__name__}: {exc}"
            db.commit()
        raise
    finally:
        db.close()
