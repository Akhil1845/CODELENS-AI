"""Artifact and template generation endpoint for project workspaces."""

from __future__ import annotations

import io
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from code_engine.generator.project_builder import (
    build_and_verify_project,
    build_project_zip_bytes,
)
from code_engine.generator.ui_builder import generate_ui_component

router = APIRouter(prefix="/generator", tags=["Generator"])


class GenerateArtifactRequest(BaseModel):
    projectId: str = Field(min_length=1, max_length=128)
    templateId: str = Field(min_length=1, max_length=128)


class GenerateArtifactResponse(BaseModel):
    filename: str
    content: str


class GenerateProjectRequest(BaseModel):
    project_name: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=5, max_length=4000)
    stack: Literal["auto", "python-fastapi", "node-express"] = "auto"
    include_database: bool | None = None
    verify_in_sandbox: bool = True
    project_id: str | None = Field(default=None, max_length=128)


class GeneratedFileSchema(BaseModel):
    path: str
    language: str
    content: str


class GenerateProjectResponse(BaseModel):
    project_name: str
    slug: str
    stack: str
    include_database: bool
    entry_command: str
    files: list[GeneratedFileSchema]
    verified: bool
    verification_status: str
    verification_exit_code: int | None = None
    verification_stdout: str = ""
    verification_stderr: str = ""
    verification_error: str | None = None


@router.post("/project", response_model=GenerateProjectResponse)
def generate_full_project(
    payload: GenerateProjectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GenerateProjectResponse:
    """Generate a multi-file runnable project and verify it inside the Docker sandbox."""
    project_id = "generator_preview"
    if payload.project_id:
        project = get_accessible_project(db, payload.project_id, current_user)
        project_id = project.id

    built = build_and_verify_project(
        project_name=payload.project_name,
        description=payload.description,
        stack=payload.stack,
        include_database=payload.include_database,
        verify_in_sandbox=payload.verify_in_sandbox,
        project_id=project_id,
    )
    return GenerateProjectResponse(
        project_name=built.project_name,
        slug=built.slug,
        stack=built.stack,
        include_database=built.include_database,
        entry_command=built.entry_command,
        files=[
            GeneratedFileSchema(path=f.path, language=f.language, content=f.content)
            for f in built.files
        ],
        verified=built.verified,
        verification_status=built.verification_status,
        verification_exit_code=built.verification_exit_code,
        verification_stdout=built.verification_stdout,
        verification_stderr=built.verification_stderr,
        verification_error=built.verification_error,
    )


@router.post("/project/download")
def download_generated_project_zip(
    payload: GenerateProjectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Download a generated multi-file project as a traversal-safe ZIP archive."""
    project_id = "generator_preview"
    if payload.project_id:
        project = get_accessible_project(db, payload.project_id, current_user)
        project_id = project.id

    built = build_and_verify_project(
        project_name=payload.project_name,
        description=payload.description,
        stack=payload.stack,
        include_database=payload.include_database,
        verify_in_sandbox=False,
        project_id=project_id,
    )
    zip_bytes = build_project_zip_bytes(built)
    return StreamingResponse(
        io.BytesIO(zip_bytes),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{built.slug}.zip"'},
    )


class GenerateUiRequest(BaseModel):
    component_name: str = Field(min_length=2, max_length=80)
    prompt: str = Field(min_length=5, max_length=2000)
    design_notes: str = Field(default="", max_length=1000)


class GenerateUiResponse(BaseModel):
    component_name: str
    filename: str
    test_filename: str
    tsx_code: str
    test_code: str


@router.post("/ui", response_model=GenerateUiResponse)
def generate_ui(
    payload: GenerateUiRequest,
    current_user: User = Depends(get_current_user),
) -> GenerateUiResponse:
    """Visual UI Builder / Design-to-Code endpoint producing accessible React + Tailwind TSX."""
    _ = current_user
    res = generate_ui_component(
        component_name=payload.component_name,
        prompt=payload.prompt,
        design_notes=payload.design_notes,
    )
    return GenerateUiResponse(
        component_name=res.component_name,
        filename=res.filename,
        test_filename=res.test_filename,
        tsx_code=res.tsx_code,
        test_code=res.test_code,
    )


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
