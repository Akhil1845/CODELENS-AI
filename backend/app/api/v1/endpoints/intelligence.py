"""Project intelligence analysis endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import IntelligenceReport, ProjectScopedRequest
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from intelligence.service import get_intelligence_service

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
    report = get_intelligence_service().analyze_project(project.id, workspace)
    _coordinator.persist_intelligence_report(db, project, report)
    return report


@router.post("/architecture-graph", response_model=dict)
def get_architecture_graph(
    payload: ProjectScopedRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Build an evidence-backed Mermaid architecture diagram and Knowledge Graph."""
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    report = get_intelligence_service().analyze_project(project.id, workspace)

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
    try:
        from intelligence.architecture.mermaid import generate_architecture_diagrams

        extra = generate_architecture_diagrams(report)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if isinstance(v, str) and v.strip():
                    diagrams[k] = v
    except Exception as exc:
        diagrams.setdefault("system_note", f"Fallback diagram active ({type(exc).__name__})")

    return {
        "project_id": project.id,
        "mermaid": diagrams["system"],
        "diagrams": diagrams,
        "nodes": nodes,
        "edges": edges,
        "evidence_note": "Confirmed nodes/edges are derived from parsed source files and manifests; dependency presence alone does not claim runtime activation.",
    }
