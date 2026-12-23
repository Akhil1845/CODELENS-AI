"""User management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user, require_roles
from backend.app.models.entities import User
from backend.app.schemas.api import UserResponse
from backend.app.users.service import UserService
from shared.enums import UserRole

router = APIRouter(prefix="/users", tags=["Users"])
_user_service = UserService()


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.get(
    "",
    response_model=list[UserResponse],
    dependencies=[Depends(require_roles(UserRole.ADMIN, UserRole.OWNER))],
)
def list_users(db: Session = Depends(get_db)) -> list[UserResponse]:
    return [UserResponse.model_validate(u) for u in _user_service.list_users(db)]
