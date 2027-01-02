"""Project intelligence analysis endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.jobs.redis_client import check_redis_connectivity
from backend.app.jobs.tasks import run_intelligence_analysis_task
from backend.app.models.entities import AnalysisReport, BackgroundJob, User
from backend.app.schemas.api import (
    BackgroundJobResponse,
    IntelligenceReport,
    ProjectScopedRequest,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from intelligence.service import get_intelligence_service
from shared.enums import EvidenceStatus, JobStatus

router = APIRouter(prefix="/intelligence", tags=["Project Intelligence"])
_coordinator = BackendModuleCoordinator()


@router.post("/analyze", response_model=IntelligenceReport)
def analyze_project_intelligence(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IntelligenceReport:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    max_bytes = get_settings().max_index_file_bytes
    report = get_intelligence_service().analyze_project(
        project.id, workspace, max_file_bytes=max_bytes
    )
    _coordinator.persist_intelligence_report(db, project, report)
    return report


@router.post("/analyze-async", response_model=BackgroundJobResponse, status_code=202)
def analyze_project_intelligence_async(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BackgroundJobResponse:
    """Queue asynchronous Project Intelligence analysis for larger repositories."""
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    max_bytes = get_settings().max_index_file_bytes
    job = BackgroundJob(
        project_id=project.id,
        job_type="intelligence_analysis",
        status=JobStatus.QUEUED.value,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        broker_url = get_settings().celery_broker_url
        if broker_url.startswith(("redis://", "rediss://")):
            redis_ok, redis_msg = check_redis_connectivity()
            if not redis_ok:
                raise ConnectionError(redis_msg)
        task = run_intelligence_analysis_task.apply_async(
            args=[job.id, project.id, str(workspace), max_bytes],
            retry=False,
            retry_policy={"max_retries": 0},
        )
        job.celery_task_id = task.id
        db.commit()
    except Exception as exc:
        job.error_message = f"Broker dispatch deferred: {type(exc).__name__}"
        db.commit()
    return BackgroundJobResponse(
        id=job.id,
        project_id=job.project_id,
        job_type=job.job_type,
        status=JobStatus(job.status),
        celery_task_id=job.celery_task_id,
        result=job.result,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("/reports/{project_id}", response_model=list[dict])
def get_persisted_intelligence_reports(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Retrieve persisted Project Intelligence reports for a project."""
    project = get_accessible_project(db, project_id, current_user)
    rows = (
        db.query(AnalysisReport)
        .filter(
            AnalysisReport.project_id == project.id,
            AnalysisReport.report_type == "intelligence",
        )
        .order_by(AnalysisReport.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "id": r.id,
            "project_id": r.project_id,
            "evidence_status": r.evidence_status,
            "summary": r.summary,
            "payload": r.payload,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/architecture-graph", response_model=dict)
def get_architecture_graph(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Build and persist an evidence-backed Phase E Mermaid architecture diagram and Knowledge Graph."""
    project = get_accessible_project(
        db, payload.project_id, current_user
    )
    workspace = resolve_project_workspace(project)
    max_bytes = get_settings().max_index_file_bytes
    svc = get_intelligence_service()
    report, phase_e_diagrams = svc.analyze_project_with_diagrams(
        project.id, workspace, max_file_bytes=max_bytes
    )

    nodes: list[dict] = [{"id": "project", "label": project.name, "kind": "project", "evidence": "workspace"}]
    edges: list[dict] = []
    seen_ids = {"project"}

    for fw in report.frameworks[:8]:
        nid = f"fw_{fw.name.lower().replace(' ', '_').replace('-', '_')}"
        if nid not in seen_ids:
            seen_ids.add(nid)
            nodes.append({"id": nid, "label": fw.name, "kind": "framework", "evidence": fw.status.value})
            edges.append({"from": "project", "to": nid, "label": "uses", "status": fw.status.value})

    for db_item in report.databases[:6]:
        nid = f"db_{db_item.name.lower().replace(' ', '_').replace('-', '_')}"
        if nid not in seen_ids:
            seen_ids.add(nid)
            nodes.append({"id": nid, "label": db_item.name, "kind": "database", "evidence": db_item.status.value})
            edges.append({"from": "project", "to": nid, "label": "persists_to", "status": db_item.status.value})

    for ep in report.apis[:8]:
        nid = f"ep_{len(nodes)}"
        nodes.append({"id": nid, "label": ep.name, "kind": "api", "evidence": ep.status.value})
        edges.append({"from": "project", "to": nid, "label": "exposes", "status": ep.status.value})

    for llm in report.llms[:4]:
        nid = f"llm_{llm.name.lower().replace(' ', '_')}"
        if nid not in seen_ids:
            seen_ids.add(nid)
            nodes.append({"id": nid, "label": llm.name, "kind": "llm", "evidence": llm.status.value})
            edges.append({"from": "project", "to": nid, "label": "invokes", "status": llm.status.value})

    for ag in report.agents[:4]:
        nid = f"ag_{ag.name.lower().replace(' ', '_')}"
        if nid not in seen_ids:
            seen_ids.add(nid)
            nodes.append({"id": nid, "label": ag.name, "kind": "agent", "evidence": ag.status.value})
            edges.append({"from": "project", "to": nid, "label": "orchestrates", "status": ag.status.value})

    mermaid_lines = ["flowchart LR"]
    for n in nodes:
        safe_label = str(n["label"]).replace('"', "'")
        mermaid_lines.append(f'  {n["id"]}["{safe_label}"]')
    for e in edges:
        mermaid_lines.append(f'  {e["from"]} -->|"{e["label"]} ({e["status"]})"| {e["to"]}')

    diagrams: dict[str, str] = {"system": "\n".join(mermaid_lines)}
    for k, v in phase_e_diagrams.items():
        if isinstance(v, str) and v.strip():
            diagrams[k] = v

    response_payload = {
        "project_id": project.id,
        "mermaid": diagrams["system"],
        "diagrams": diagrams,
        "nodes": nodes,
        "edges": edges,
        "evidence_note": "Confirmed nodes/edges are derived from parsed source files and manifests; dependency presence alone does not claim runtime activation.",
    }
    record = AnalysisReport(
        project_id=project.id,
        report_type="architecture_graph",
        evidence_status=(
            EvidenceStatus.SOURCE_CONFIRMED.value
            if len(nodes) > 1
            else EvidenceStatus.NOT_DETECTED.value
        ),
        summary=f"Architecture graph ({len(nodes)} nodes, {len(edges)} edges)",
        payload=response_payload,
    )
    db.add(record)
    db.commit()
    return response_payload


@router.get("/architecture-graph/{project_id}", response_model=dict)
def get_persisted_architecture_graph(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retrieve the latest persisted Phase E architecture graph for a project."""
    project = get_accessible_project(db, project_id, current_user)
    row = (
        db.query(AnalysisReport)
        .filter(
            AnalysisReport.project_id == project.id,
            AnalysisReport.report_type == "architecture_graph",
        )
        .order_by(AnalysisReport.created_at.desc())
        .first()
    )
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No persisted architecture graph found for this project.",
        )
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        **(row.payload if isinstance(row.payload, dict) else {}),
    }
