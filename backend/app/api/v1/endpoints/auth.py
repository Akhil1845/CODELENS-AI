"""Authentication endpoints (register & login)."""

from __future__ import annotations

import logging
import secrets
import smtplib
from datetime import UTC, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from backend.app.auth.email import send_password_reset_email
from backend.app.auth.service import AuthService
from backend.app.core.config import get_settings
from backend.app.core.rate_limit import check_rate_limit
from backend.app.core.security import decode_access_token
from backend.app.database.session import get_db, get_session_factory
from backend.app.jobs.redis_client import get_redis_client
from backend.app.middleware.csrf import ACCESS_COOKIE_NAME, CSRF_COOKIE_NAME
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


def _client_rate_limit_id(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def _set_auth_cookies(response: Response, token: str, *, remember_me: bool = False) -> None:
    settings = get_settings()
    is_prod = settings.app_env.lower() in {"production", "prod"}
    max_age = 30 * 24 * 3600 if remember_me else None
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=is_prod,
        samesite="lax",
        path="/",
        max_age=max_age,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=secrets.token_urlsafe(32),
        httponly=False,
        secure=is_prod,
        samesite="lax",
        path="/",
        max_age=max_age,
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE_NAME, path="/")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/")


@router.post("/register", response_model=AuthResponse, status_code=201)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AuthResponse:
    settings = get_settings()
    check_rate_limit(
        f"auth:register:{_client_rate_limit_id(request)}",
        limit=settings.auth_register_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    user, token = _auth_service.register_user(
        db,
        email=payload.email,
        full_name=payload.full_name,
        password=payload.password,
        organization_name=payload.organization_name,
        google_signup_token=payload.google_signup_token,
    )
    _set_auth_cookies(response, token, remember_me=False)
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
    response: Response,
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
    _set_auth_cookies(response, token, remember_me=False)
    return GoogleAuthResponse(
        needs_registration=False,
        access_token=token,
        user=UserResponse.model_validate(user),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)) -> AuthResponse:
    user, token = _auth_service.authenticate_user(
        db,
        email=payload.email,
        password=payload.password,
        remember_me=payload.remember_me,
    )
    _set_auth_cookies(response, token, remember_me=payload.remember_me)
    return AuthResponse(access_token=token, user=UserResponse.model_validate(user))


def _deliver_password_reset_email(recipient: str, token: str) -> None:
    settings = get_settings()
    parsed_url = urlsplit(settings.password_reset_url)
    query = dict(parse_qsl(parsed_url.query, keep_blank_values=True))
    query["token"] = token
    reset_url = urlunsplit(parsed_url._replace(query=urlencode(query)))

    db = get_session_factory()()
    try:
        send_password_reset_email(recipient, reset_url, db=db)
    except (ProviderUnavailableError, smtplib.SMTPException, OSError) as exc:
        _logger.warning("Password reset email delivery failed (%s).", type(exc).__name__)
    finally:
        db.close()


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
    request: Request,
    db: Session = Depends(get_db),
) -> PasswordResetResponse:
    settings = get_settings()
    check_rate_limit(
        f"auth:password_reset:{_client_rate_limit_id(request)}",
        limit=settings.auth_reset_rate_limit,
        window_seconds=settings.auth_rate_limit_window_seconds,
    )
    _auth_service.reset_password(
        db,
        token=payload.token,
        new_password=payload.new_password,
    )
    return PasswordResetResponse(message="Password reset successful.")


_logout_bearer = HTTPBearer(auto_error=False)


@router.post("/logout", response_model=PasswordResetResponse)
def logout(
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(_logout_bearer),
) -> PasswordResetResponse:
    token = credentials.credentials if credentials else request.cookies.get(ACCESS_COOKIE_NAME)
    if token:
        try:
            payload = decode_access_token(token)
            jti = payload.get("jti")
            exp = payload.get("exp")
            if isinstance(jti, str) and jti and isinstance(exp, int | float):
                ttl = max(1, int(exp - datetime.now(UTC).timestamp()))
                get_redis_client().set(f"auth:jwt:revoked:{jti}", "1", ex=ttl)
        except (jwt.PyJWTError, RedisError) as exc:
            _logger.debug("Logout token revocation skipped (%s).", type(exc).__name__)
    _clear_auth_cookies(response)
    return PasswordResetResponse(message="Signed out.")
