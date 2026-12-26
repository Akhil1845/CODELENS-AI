"""RAG-grounded project chat endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import Conversation, User
from backend.app.schemas.api import ChatAskRequest, ChatAskResponse
from backend.app.services.orchestration_bridge import BackendModuleCoordinator

router = APIRouter(prefix="/chat", tags=["RAG Chat"])
_coordinator = BackendModuleCoordinator()


@router.post("/ask", response_model=ChatAskResponse)
async def ask_project_chat(
    payload: ChatAskRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ChatAskResponse:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    result = await _coordinator.answer_project_question(
        db,
        project=project,
        question=payload.question,
        conversation_id=payload.conversation_id,
        top_k=payload.top_k,
        provider=payload.provider,
        model=payload.model,
        user_id=current_user.id,
    )
    return ChatAskResponse(**result)


@router.get("/{project_id}/conversations", response_model=list[dict])
def list_conversations(
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    project = get_accessible_project(db, project_id, current_user)
    convos = (
        db.query(Conversation)
        .filter(
            Conversation.project_id == project.id,
            (Conversation.user_id == current_user.id) | (Conversation.user_id.is_(None)),
        )
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "project_id": c.project_id,
            "title": c.title,
            "messages": [
                {
                    "role": message.role,
                    "content": message.content,
                    "citations": message.citations,
                    "created_at": message.created_at.isoformat(),
                }
                for message in c.chat_messages
            ]
            or c.messages,
            "updated_at": c.updated_at.isoformat(),
        }
        for c in convos
    ]
