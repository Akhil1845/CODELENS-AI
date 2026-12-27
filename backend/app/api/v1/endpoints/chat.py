"""RAG-grounded project chat endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_optional_current_user
from backend.app.dependencies.services import get_project_service
from backend.app.models.entities import Conversation, User
from backend.app.projects.service import ProjectService
from backend.app.schemas.api import ChatAskRequest, ChatAskResponse
from backend.app.services.orchestration_bridge import BackendModuleCoordinator

router = APIRouter(prefix="/chat", tags=["RAG Chat"])
_coordinator = BackendModuleCoordinator()


@router.post("/ask", response_model=ChatAskResponse)
async def ask_project_chat(
    payload: ChatAskRequest,
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_optional_current_user),
    project_service: ProjectService = Depends(get_project_service),
) -> ChatAskResponse:
    project = project_service.get_project(db, payload.project_id)
    result = await _coordinator.answer_project_question(
        db,
        project=project,
        question=payload.question,
        conversation_id=payload.conversation_id,
        top_k=payload.top_k,
        provider=payload.provider,
        model=payload.model,
        user_id=current_user.id if current_user else None,
    )
    return ChatAskResponse(**result)


@router.get("/{project_id}/conversations", response_model=list[dict])
def list_conversations(
    project_id: str,
    db: Session = Depends(get_db),
    project_service: ProjectService = Depends(get_project_service),
) -> list[dict]:
    project = project_service.get_project(db, project_id)
    convos = (
        db.query(Conversation)
        .filter(Conversation.project_id == project.id)
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "project_id": c.project_id,
            "title": c.title,
            "messages": c.messages,
            "updated_at": c.updated_at.isoformat(),
        }
        for c in convos
    ]
