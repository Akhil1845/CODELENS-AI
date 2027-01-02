"""Project collaboration & code review comment endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.audit.service import AuditService
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import ReviewComment, User

router = APIRouter(prefix="/projects/{project_id}/comments", tags=["Collaboration"])
_audit = AuditService()
_COLLAB_ROOMS: dict[str, list[WebSocket]] = {}


class CommentCreateRequest(BaseModel):
    file_path: str = Field(default="", max_length=600)
    line_number: int | None = Field(default=None, ge=1)
    body: str = Field(min_length=1, max_length=4000)


class CommentResponse(BaseModel):
    id: str
    project_id: str
    author_id: str
    file_path: str
    line_number: int | None
    body: str
    resolved: bool
    created_at: datetime


def _serialize(comment: ReviewComment) -> CommentResponse:
    return CommentResponse(
        id=comment.id,
        project_id=comment.project_id,
        author_id=comment.author_id,
        file_path=comment.file_path,
        line_number=comment.line_number,
        body=comment.body,
        resolved=comment.resolved,
        created_at=comment.created_at,
    )


@router.get("", response_model=list[CommentResponse])
def list_comments(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[CommentResponse]:
    project = get_accessible_project(db, project_id, current_user)
    rows = (
        db.query(ReviewComment)
        .filter(ReviewComment.project_id == project.id)
        .order_by(ReviewComment.created_at.desc())
        .all()
    )
    return [_serialize(r) for r in rows]


@router.post("", response_model=CommentResponse, status_code=201)
def create_comment(
    project_id: str,
    payload: CommentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CommentResponse:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    comment = ReviewComment(
        project_id=project.id,
        author_id=current_user.id,
        file_path=payload.file_path.strip(),
        line_number=payload.line_number,
        body=payload.body.strip(),
    )
    db.add(comment)
    db.flush()
    _audit.record(
        db,
        actor_id=current_user.id,
        project_id=project.id,
        action="review_comment.created",
        resource_type="review_comment",
        resource_id=comment.id,
        details={"file_path": comment.file_path, "line_number": comment.line_number},
    )
    db.commit()
    db.refresh(comment)
    return _serialize(comment)


@router.post("/{comment_id}/resolve", response_model=CommentResponse)
def resolve_comment(
    project_id: str,
    comment_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CommentResponse:
    project = get_accessible_project(db, project_id, current_user, require_write=True)
    comment = (
        db.query(ReviewComment)
        .filter(ReviewComment.id == comment_id, ReviewComment.project_id == project.id)
        .first()
    )
    if not comment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Comment not found.")
    comment.resolved = True
    db.commit()
    db.refresh(comment)
    return _serialize(comment)


@router.websocket("/ws")
async def collaboration_websocket(websocket: WebSocket, project_id: str) -> None:
    """Real-time collaborative presence & edit-event broadcast room per project."""
    await websocket.accept()
    room = _COLLAB_ROOMS.setdefault(project_id, [])
    room.append(websocket)
    try:
        while True:
            raw: dict[str, Any] = await websocket.receive_json()
            event = {"project_id": project_id, "type": raw.get("type", "cursor"), "payload": raw}
            for peer in list(room):
                if peer is not websocket:
                    await peer.send_json(event)
    except WebSocketDisconnect:
        if websocket in room:
            room.remove(websocket)
