"""Multi-agent orchestration and model router inspection endpoints."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from agent_engine.model_router.router import get_model_router
from agent_engine.orchestrator.graph import get_orchestrator
from agent_engine.providers.ollama import OllamaProviderAdapter
from agent_engine.registry.registry import get_agent_registry
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import User
from backend.app.schemas.api import AgentRunRequest, AgentRunResponse, OllamaPullRequest
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from shared.enums import AgentStatus

router = APIRouter(prefix="/agents", tags=["Multi-Agent Engine"])
_coordinator = BackendModuleCoordinator()


@router.get("/registry", response_model=list[dict])
def list_registered_agents() -> list[dict]:
    registry = get_agent_registry()
    return [desc.model_dump(mode="json") for desc in registry.list_descriptors()]


@router.get("/models", response_model=dict)
async def list_model_providers() -> dict:
    return await get_model_router().check_availability()


@router.get("/models/ollama/status", response_model=dict)
async def get_ollama_status(
    _current_user: User = Depends(get_current_user),
) -> dict:
    adapter = OllamaProviderAdapter()
    base = adapter._resolve_base_url()
    if not base:
        return {
            "configured": False,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "not_configured",
            "error": "OLLAMA_BASE_URL is not configured.",
        }
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(f"{base}/api/tags")
        if resp.status_code == 200:
            raw_models = resp.json().get("models") or []
            models = [
                {
                    "name": m.get("name", ""),
                    "size": m.get("size"),
                    "digest": m.get("digest"),
                    "modified_at": m.get("modified_at"),
                    "details": m.get("details") or {},
                }
                for m in raw_models
                if isinstance(m, dict)
            ]
            return {
                "configured": True,
                "reachable": True,
                "default_model": adapter.default_model,
                "models": models,
                "error_type": None,
                "error": None,
            }
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "http_error",
            "error": f"Ollama returned HTTP {resp.status_code}.",
        }
    except httpx.TimeoutException:
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "timeout",
            "error": "Timed out connecting to local Ollama service.",
        }
    except Exception:
        return {
            "configured": True,
            "reachable": False,
            "default_model": adapter.default_model,
            "models": [],
            "error_type": "unreachable",
            "error": "Local Ollama service is unreachable.",
        }


@router.post("/models/ollama/pull")
async def pull_ollama_model(
    payload: OllamaPullRequest,
    request: Request,
    _current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    adapter = OllamaProviderAdapter()
    base = adapter._resolve_base_url()

    async def event_stream() -> AsyncIterator[str]:
        if not base:
            yield json.dumps({"status": "error", "error": "OLLAMA_BASE_URL is not configured."}) + "\n"
            return
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST",
                    f"{base}/api/pull",
                    json={"name": payload.model, "stream": True},
                ) as resp:
                    if resp.status_code != 200:
                        body = (await resp.aread()).decode("utf-8", errors="replace")
                        yield json.dumps(
                            {
                                "status": "error",
                                "error": body or f"Ollama returned HTTP {resp.status_code}.",
                            }
                        ) + "\n"
                        return
                    async for line in resp.aiter_lines():
                        if await request.is_disconnected():
                            break
                        stripped = line.strip()
                        if not stripped:
                            continue
                        try:
                            event = json.loads(stripped)
                        except json.JSONDecodeError:
                            continue
                        total = event.get("total")
                        completed = event.get("completed")
                        if (
                            isinstance(total, (int, float))
                            and total > 0
                            and isinstance(completed, (int, float))
                        ):
                            event["percentage"] = round(
                                min(100.0, max(0.0, (completed / total) * 100.0)), 1
                            )
                        yield json.dumps(event) + "\n"
        except httpx.TimeoutException:
            yield json.dumps({"status": "error", "error": "Timed out streaming from Ollama."}) + "\n"
        except Exception as exc:
            yield json.dumps(
                {"status": "error", "error": f"Ollama pull failed: {type(exc).__name__}"}
            ) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


@router.post("/run", response_model=AgentRunResponse)
async def run_agent_workflow(
    payload: AgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgentRunResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    orchestrator = get_orchestrator()
    result = await orchestrator.execute(
        project_id=project.id,
        project_path=str(workspace),
        instruction=payload.instruction,
        requested_agents=payload.agents,
        parameters=payload.parameters,
    )
    execution = _coordinator.persist_agent_execution(
        db,
        project_id=project.id,
        workflow_name="langgraph_central_orchestrator",
        instruction=payload.instruction,
        result_payload=result,
    )
    return AgentRunResponse(
        execution_id=execution.id,
        project_id=project.id,
        status=AgentStatus(result["status"]),
        execution_plan=result.get("execution_plan", []),
        agent_outputs=result.get("agent_outputs", {}),
        summary=result.get("summary", ""),
        errors=result.get("errors", []),
    )
