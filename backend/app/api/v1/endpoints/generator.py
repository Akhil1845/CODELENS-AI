"""Artifact and template generation endpoint for project workspaces."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User

router = APIRouter(prefix="/generator", tags=["Generator"])


class GenerateArtifactRequest(BaseModel):
    projectId: str = Field(min_length=1, max_length=128)
    templateId: str = Field(min_length=1, max_length=128)


class GenerateArtifactResponse(BaseModel):
    filename: str
    content: str


@router.post("", response_model=GenerateArtifactResponse)
def generate_project_artifact(
    payload: GenerateArtifactRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GenerateArtifactResponse:
    project = get_accessible_project(db, payload.projectId, current_user)
    safe_slug = "".join(
        ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in project.name.lower()
    ).strip("_") or "project"

    if payload.templateId == "api-client-wrapper":
        return GenerateArtifactResponse(
            filename=f"{safe_slug}-client.ts",
            content=(
                f"// Generated TypeScript API client for {project.name} ({project.id})\n"
                "export async function fetchProjectSummary(baseUrl = '/api/v1') {\n"
                f"  const res = await fetch(`${{baseUrl}}/projects/{project.id}/report`);\n"
                "  if (!res.ok) throw new Error(`Request failed: ${res.status}`);\n"
                "  return res.json();\n"
                "}\n"
            ),
        )

    if payload.templateId == "verification-test":
        return GenerateArtifactResponse(
            filename=f"test_{safe_slug}_verification.py",
            content=(
                f'"""Generated verification test for {project.name}."""\n\n'
                "def test_project_health(client):\n"
                '    resp = client.get("/api/v1/health")\n'
                "    assert resp.status_code == 200\n"
                '    assert resp.json()["status"] in {"healthy", "degraded"}\n'
            ),
        )

    return GenerateArtifactResponse(
        filename=f"{safe_slug}-scan.yaml",
        content=(
            f"project_id: {project.id}\n"
            f"project_name: {project.name}\n"
            f"source_type: {project.source_type}\n"
            "exclude:\n"
            "  - node_modules\n"
            "  - .venv\n"
            "  - dist\n"
        ),
    )
