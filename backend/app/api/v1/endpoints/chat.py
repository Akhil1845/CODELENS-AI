"""RAG-grounded project chat endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import Conversation, User
from backend.app.schemas.api import ChatAskRequest, ChatAskResponse
from backend.app.services.orchestration_bridge import BackendModuleCoordinator
from shared.exceptions import ResourceNotFoundError, ValidationError

router = APIRouter(prefix="/chat", tags=["RAG Chat"])
_coordinator = BackendModuleCoordinator()


def _serialize_conversation(convo: Conversation) -> dict:
    messages = [
        {
            "role": message.role,
            "content": message.content,
            "citations": message.citations,
            "created_at": message.created_at.isoformat(),
        }
        for message in convo.chat_messages
    ] or list(convo.messages or [])
    return {
        "id": convo.id,
        "project_id": convo.project_id,
        "title": convo.title,
        "messages": messages,
        "updated_at": convo.updated_at.isoformat(),
    }


def _get_owned_conversation(
    db: Session, project_id: str, conversation_id: str, user_id: str
) -> Conversation:
    convo = (
        db.query(Conversation)
        .filter(
            Conversation.id == conversation_id,
            Conversation.project_id == project_id,
            (Conversation.user_id == user_id) | (Conversation.user_id.is_(None)),
        )
        .first()
    )
    if not convo:
        raise ResourceNotFoundError("Conversation not found.")
    return convo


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
    return [_serialize_conversation(c) for c in convos]


@router.get("/{project_id}/conversations/search", response_model=list[dict])
def search_conversations(
    project_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    project = get_accessible_project(db, project_id, current_user)
    needle = q.strip().lower()
    if not needle:
        raise ValidationError("Search query must not be empty.")
    convos = (
        db.query(Conversation)
        .filter(
            Conversation.project_id == project.id,
            (Conversation.user_id == current_user.id) | (Conversation.user_id.is_(None)),
        )
        .order_by(Conversation.updated_at.desc())
        .all()
    )
    matched: list[dict] = []
    for convo in convos:
        serialized = _serialize_conversation(convo)
        in_title = needle in (serialized["title"] or "").lower()
        in_messages = any(
            needle in str(msg.get("content", "")).lower() for msg in serialized["messages"]
        )
        if in_title or in_messages:
            matched.append(serialized)
    return matched


@router.get("/{project_id}/conversations/{conversation_id}", response_model=dict)
def get_conversation(
    project_id: str,
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    project = get_accessible_project(db, project_id, current_user)
    convo = _get_owned_conversation(db, project.id, conversation_id, current_user.id)
    return _serialize_conversation(convo)


@router.get("/{project_id}/conversations/{conversation_id}/export")
def export_conversation(
    project_id: str,
    conversation_id: str,
    format: str = Query(default="markdown"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    project = get_accessible_project(db, project_id, current_user)
    convo = _get_owned_conversation(db, project.id, conversation_id, current_user.id)
    serialized = _serialize_conversation(convo)

    fmt = format.strip().lower()
    if fmt == "json":
        return JSONResponse(
            content=serialized,
            headers={
                "Content-Disposition": f'attachment; filename="conversation-{convo.id}.json"'
            },
        )
    if fmt == "markdown":
        lines = [
            f"# {serialized['title']}",
            "",
            f"- **Project ID:** `{serialized['project_id']}`",
            f"- **Conversation ID:** `{serialized['id']}`",
            f"- **Updated At:** {serialized['updated_at']}",
            "",
        ]
        for msg in serialized["messages"]:
            role = str(msg.get("role", "user")).capitalize()
            lines.append(f"## {role}")
            lines.append("")
            lines.append(str(msg.get("content", "")))
            citations = msg.get("citations") or []
            if citations:
                lines.append("")
                lines.append("**Citations:**")
                for c in citations:
                    lines.append(
                        f"- `{c.get('file_path', '')}` (L{c.get('line_start', 1)}-L{c.get('line_end', 1)})"
                    )
            lines.append("")
        return PlainTextResponse(
            content="\n".join(lines),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="conversation-{convo.id}.md"'
            },
        )
    raise ValidationError("Unsupported export format. Use 'markdown' or 'json'.")


class VoiceCommandRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=128)
    transcript: str = Field(min_length=1, max_length=4000)


def _classify_voice_intent(transcript: str) -> str:
    lower = transcript.lower()
    if any(w in lower for w in ("security", "vulnerab", "scan", "sbom")):
        return "security_scan"
    if any(w in lower for w in ("generate", "create", "scaffold", "build")):
        return "generate_code"
    if any(w in lower for w in ("test", "pytest", "coverage")):
        return "run_tests"
    if any(w in lower for w in ("explain", "how", "what", "why", "where")):
        return "explain_code"
    return "chat"


@router.post("/voice-command", response_model=dict)
async def handle_voice_command(
    payload: VoiceCommandRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Parse a voice transcript into a structured intent and execute project-grounded RAG chat."""
    project = get_accessible_project(db, payload.project_id, current_user)
    intent = _classify_voice_intent(payload.transcript)
    chat_res = await _coordinator.answer_project_question(
        db,
        project=project,
        user_id=current_user.id,
        question=payload.transcript.strip(),
        conversation_id=None,
    )
    return {
        "project_id": project.id,
        "intent": intent,
        "transcript": payload.transcript.strip(),
        "answer": chat_res["answer"],
        "conversation_id": chat_res["conversation_id"],
        "citations": [c.model_dump(mode="json") for c in chat_res.get("citations", [])],
    }
