"""Authentication endpoints (register & login)."""

from __future__ import annotations

import logging
import smtplib
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from backend.app.auth.email import send_password_reset_email
from backend.app.auth.service import AuthService
from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.models.entities import User
from backend.app.schemas.api import (
    AuthResponse,
    GoogleAuthConfigResponse,
    GoogleAuthResponse,
    GoogleSignInRequest,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    PasswordResetResponse,
    RegisterRequest,
    UserResponse,
)
from shared.exceptions import ProviderUnavailableError

router = APIRouter(prefix="/auth", tags=["Authentication"])
_auth_service = AuthService()
_logger = logging.getLogger(__name__)
_GENERIC_RESET_MESSAGE = (
    "If an active account exists for that email, password reset instructions will be sent."
)


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, token = _auth_service.register_user(
        db,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        organization_name=payload.organization_name,
        google_signup_token=payload.google_signup_token,
    )
    return AuthResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/google/config", response_model=GoogleAuthConfigResponse)
def google_auth_config() -> GoogleAuthConfigResponse:
    client_id = get_settings().google_oauth_client_id.strip()
    if not client_id:
        return GoogleAuthConfigResponse(enabled=False)
    return GoogleAuthConfigResponse(
        enabled=True,
        client_id=client_id,
        nonce=_auth_service.create_google_login_nonce(),
    )


@router.post("/google", response_model=GoogleAuthResponse)
def google_sign_in(
    payload: GoogleSignInRequest,
    db: Session = Depends(get_db),
) -> GoogleAuthResponse:
    client_id = get_settings().google_oauth_client_id.strip()
    if not client_id:
        raise ProviderUnavailableError("Google sign-in is not configured.")
    user, token, pending = _auth_service.authenticate_google_or_pending(
        db,
        credential=payload.credential,
        nonce=payload.nonce,
        client_id=client_id,
    )
    if pending:
        return GoogleAuthResponse(
            needs_registration=True,
            signup_token=pending["signup_token"],
            email=pending["email"],
            full_name=pending["full_name"],
        )
    assert user is not None and token is not None
    return GoogleAuthResponse(
        needs_registration=False,
        access_token=token,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user, token = _auth_service.authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        remember_me=payload.remember_me,
    )
    return AuthResponse(access_token=token, user=UserResponse.model_validate(user))


def _deliver_password_reset_email(recipient: str, token: str) -> None:
    settings = get_settings()
    parsed_url = urlsplit(settings.password_reset_url)
    query = dict(parse_qsl(parsed_url.query, keep_blank_values=True))
    query["token"] = token
    reset_url = urlunsplit(parsed_url._replace(query=urlencode(query)))

    try:
        send_password_reset_email(recipient, reset_url)
    except (ProviderUnavailableError, smtplib.SMTPException, OSError) as exc:
        _logger.warning("Password reset email delivery failed (%s).", type(exc).__name__)


@router.post(
    "/password/forgot",
    response_model=PasswordResetResponse,
    status_code=202,
)
def request_password_reset(
    payload: PasswordResetRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> PasswordResetResponse:
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    user_id = user.id if user and user.is_active else None
    can_send_email = _auth_service.claim_password_reset_request(normalized_email)

    if can_send_email:
        token = _auth_service.create_password_reset_token(user_id)
        if user_id:
            background_tasks.add_task(_deliver_password_reset_email, user.email, token)

    return PasswordResetResponse(message=_GENERIC_RESET_MESSAGE)


@router.post("/password/reset", response_model=PasswordResetResponse)
def reset_password(
    payload: PasswordResetConfirmRequest,
    db: Session = Depends(get_db),
) -> PasswordResetResponse:
    _auth_service.reset_password(
        db,
        token=payload.token,
        new_password=payload.new_password,
    )
    return PasswordResetResponse(message="Password reset successful.")
