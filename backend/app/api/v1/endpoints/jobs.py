"""Project-scoped Celery job submission and status endpoints."""

from __future__ import annotations

from celery import Task
from celery.exceptions import CeleryError
from fastapi import APIRouter, Depends, HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.jobs.tasks import index_project_task, run_workflow_task
from backend.app.models.entities import BackgroundJob, User
from backend.app.schemas.api import (
    AgentRunRequest,
    BackgroundJobResponse,
    ProjectScopedRequest,
)
from backend.app.services.orchestration_bridge import resolve_project_workspace
from shared.enums import JobStatus
from shared.exceptions import ExternalToolUnavailableError

router = APIRouter(prefix="/jobs", tags=["Background Jobs"])


def _enqueue_job(
    db: Session, job: BackgroundJob, task: Task, *args: str
) -> BackgroundJob:
    try:
        celery_result = task.delay(*args)
    except (CeleryError, OperationalError, OSError) as exc:
        job.status = JobStatus.FAILED.value
        job.error_message = f"{type(exc).__name__}: {exc}"
        db.commit()
        raise ExternalToolUnavailableError(
            "Background job could not be queued; verify the Celery broker is available."
        ) from exc

    job.celery_task_id = celery_result.id
    db.commit()
    db.refresh(job)
    return job


@router.post("/index", response_model=BackgroundJobResponse, status_code=202)
def enqueue_project_index(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BackgroundJobResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    job = BackgroundJob(
        project_id=project.id,
        job_type="project_index",
        status=JobStatus.QUEUED.value,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    queued = _enqueue_job(db, job, index_project_task, job.id, project.id, str(workspace))
    return BackgroundJobResponse.model_validate(queued)


@router.post("/workflow", response_model=BackgroundJobResponse, status_code=202)
def enqueue_workflow(
    payload: AgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BackgroundJobResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    job = BackgroundJob(
        project_id=project.id,
        job_type="agent_workflow",
        status=JobStatus.QUEUED.value,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    queued = _enqueue_job(
        db,
        job,
        run_workflow_task,
        job.id,
        project.id,
        str(workspace),
        payload.instruction,
    )
    return BackgroundJobResponse.model_validate(queued)


@router.get("/{job_id}", response_model=BackgroundJobResponse)
def read_job(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BackgroundJobResponse:
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    if not job or not job.project_id:
        raise HTTPException(status_code=404, detail="Job not found.")
    get_accessible_project(db, job.project_id, current_user)
    return BackgroundJobResponse.model_validate(job)
