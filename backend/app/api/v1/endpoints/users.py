"""User management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.security import hash_password, verify_password
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_current_user, require_roles
from backend.app.models.entities import User
from backend.app.schemas.api import (
    ChangePasswordRequest,
    PasswordResetResponse,
    UpdateProfileRequest,
    UserResponse,
)
from backend.app.users.service import UserService
from shared.enums import UserRole
from shared.exceptions import SecurityBoundaryError

router = APIRouter(prefix="/users", tags=["Users"])
_user_service = UserService()


@router.get("/me", response_model=UserResponse)
def read_current_user(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)


@router.patch("/me", response_model=UserResponse)
def update_current_user_profile(
    payload: UpdateProfileRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> UserResponse:
    current_user.full_name = payload.full_name.strip()
    db.commit()
    db.refresh(current_user)
    return UserResponse.model_validate(current_user)


@router.post("/me/change-password", response_model=PasswordResetResponse)
def change_current_user_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> PasswordResetResponse:
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise SecurityBoundaryError("Current password is incorrect.")
    current_user.hashed_password = hash_password(payload.new_password)
    db.commit()
    return PasswordResetResponse(message="Password updated successfully.")


@router.get(
    "",
    response_model=list[UserResponse],
    dependencies=[Depends(require_roles(UserRole.ADMIN, UserRole.OWNER))],
)
def list_users(db: Session = Depends(get_db)) -> list[UserResponse]:
    return [UserResponse.model_validate(u) for u in _user_service.list_users(db)]
