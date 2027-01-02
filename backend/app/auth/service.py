"""Authentication domain service."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import timedelta
from typing import Any

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token
from redis.exceptions import RedisError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.security import create_access_token, hash_password, verify_password
from backend.app.jobs.redis_client import get_redis_client
from backend.app.models.entities import Organization, OrganizationMembership, User
from shared.enums import UserRole
from shared.exceptions import ProviderUnavailableError, SecurityBoundaryError, ValidationError

_GOOGLE_NONCE_TTL_SECONDS = 300
_PASSWORD_RESET_TTL_SECONDS = 900
_PASSWORD_RESET_COOLDOWN_SECONDS = 60


_LOGIN_FAIL_WINDOW_SECONDS = 300
_LOGIN_MAX_FAILURES = 5


def _google_nonce_key(nonce: str) -> str:
    digest = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    return f"auth:google:nonce:{digest}"


def _google_signup_key(token: str) -> str:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"auth:google:signup:{digest}"


def _password_reset_key(token: str) -> str:
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return f"auth:password-reset:{digest}"


def _password_reset_request_key(email: str) -> str:
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
    return f"auth:password-reset:cooldown:{digest}"


def _login_failure_key(email: str) -> str:
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
    return f"auth:login:fail:{digest}"


def verify_google_id_token(credential: str, client_id: str) -> dict[str, Any]:
    try:
        return id_token.verify_oauth2_token(
            credential,
            GoogleAuthRequest(),
            audience=client_id,
        )
    except (GoogleAuthError, ValueError) as exc:
        raise SecurityBoundaryError("Google credential is invalid or expired.") from exc


class AuthService:
    """Handles user registration, login verification, and JWT issuance."""

    def create_google_login_nonce(self) -> str:
        nonce = secrets.token_urlsafe(32)
        try:
            stored = get_redis_client().set(
                _google_nonce_key(nonce),
                "1",
                ex=_GOOGLE_NONCE_TTL_SECONDS,
                nx=True,
            )
        except RedisError as exc:
            raise ProviderUnavailableError("Google sign-in is temporarily unavailable.") from exc
        if not stored:
            raise ProviderUnavailableError("Could not initialize Google sign-in.")
        return nonce

    def create_password_reset_token(self, user_id: str | None) -> str:
        token = secrets.token_urlsafe(32)
        try:
            stored = get_redis_client().set(
                _password_reset_key(token),
                user_id or "",
                ex=_PASSWORD_RESET_TTL_SECONDS,
                nx=True,
            )
        except RedisError as exc:
            raise ProviderUnavailableError(
                "Password reset is temporarily unavailable."
            ) from exc
        if not stored:
            raise ProviderUnavailableError("Could not initialize password reset.")
        return token

    def claim_password_reset_request(self, email: str) -> bool:
        try:
            return bool(
                get_redis_client().set(
                    _password_reset_request_key(email),
                    "1",
                    ex=_PASSWORD_RESET_COOLDOWN_SECONDS,
                    nx=True,
                )
            )
        except RedisError as exc:
            raise ProviderUnavailableError(
                "Password reset is temporarily unavailable."
            ) from exc

    def reset_password(self, db: Session, *, token: str, new_password: str) -> None:
        try:
            user_id = get_redis_client().getdel(_password_reset_key(token))
        except RedisError as exc:
            raise ProviderUnavailableError(
                "Password reset is temporarily unavailable."
            ) from exc
        if not user_id:
            raise SecurityBoundaryError("Password reset token is invalid or expired.")

        user = db.query(User).filter(User.id == user_id).first()
        if not user or not user.is_active:
            raise SecurityBoundaryError("Password reset token is invalid or expired.")

        user.hashed_password = hash_password(new_password)
        db.commit()

    def authenticate_google_user(
        self,
        db: Session,
        *,
        credential: str,
        nonce: str,
        client_id: str,
    ) -> tuple[User, str]:
        claims = verify_google_id_token(credential, client_id)
        subject = claims.get("sub")
        email = claims.get("email")
        if not isinstance(subject, str) or not subject:
            raise SecurityBoundaryError("Google identity is missing its stable subject.")
        if not isinstance(email, str) or not email.strip():
            raise SecurityBoundaryError("Google identity does not include an email address.")
        if claims.get("email_verified") is not True:
            raise SecurityBoundaryError("Google email address is not verified.")
        if claims.get("nonce") != nonce:
            raise SecurityBoundaryError("Google sign-in nonce did not match.")

        try:
            consumed_nonce = get_redis_client().getdel(_google_nonce_key(nonce))
        except RedisError as exc:
            raise ProviderUnavailableError("Google sign-in is temporarily unavailable.") from exc
        if consumed_nonce is None:
            raise SecurityBoundaryError("Google sign-in nonce expired or was already used.")

        normalized_email = email.strip().lower()
        user = db.query(User).filter(User.google_sub == subject).first()
        if user:
            if not user.is_active:
                raise SecurityBoundaryError("User account is inactive.")
            if user.email != normalized_email:
                email_owner = db.query(User).filter(User.email == normalized_email).first()
                if email_owner and email_owner.id != user.id:
                    raise ValidationError("This Google email is already associated with another account.")
                user.email = normalized_email
        else:
            user = db.query(User).filter(User.email == normalized_email).first()
            if user and user.google_sub and user.google_sub != subject:
                raise SecurityBoundaryError("This email is linked to a different Google account.")
            if user:
                user.google_sub = subject
            else:
                name = claims.get("name")
                full_name = name.strip()[:160] if isinstance(name, str) and name.strip() else email.split("@", 1)[0]
                user = User(
                    email=normalized_email,
                    full_name=full_name,
                    hashed_password=hash_password(secrets.token_urlsafe(48)),
                    role=UserRole.DEVELOPER.value,
                    google_sub=subject,
                )
                db.add(user)

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise SecurityBoundaryError("Google account could not be linked; try again.") from exc

        db.refresh(user)
        token = create_access_token(
            user.id,
            role=UserRole(user.role),
            extra_claims={"email": user.email},
        )
        return user, token

    def authenticate_google_or_pending(
        self,
        db: Session,
        *,
        credential: str,
        nonce: str,
        client_id: str,
    ) -> tuple[User | None, str | None, dict[str, str] | None]:
        """Authenticate an existing Google user, or return pending signup details for new emails."""
        claims = verify_google_id_token(credential, client_id)
        subject = claims.get("sub")
        email = claims.get("email")
        if not isinstance(subject, str) or not subject:
            raise SecurityBoundaryError("Google identity is missing its stable subject.")
        if not isinstance(email, str) or not email.strip():
            raise SecurityBoundaryError("Google identity does not include an email address.")
        if claims.get("email_verified") is not True:
            raise SecurityBoundaryError("Google email address is not verified.")
        if claims.get("nonce") != nonce:
            raise SecurityBoundaryError("Google sign-in nonce did not match.")

        try:
            consumed_nonce = get_redis_client().getdel(_google_nonce_key(nonce))
        except RedisError as exc:
            raise ProviderUnavailableError("Google sign-in is temporarily unavailable.") from exc
        if consumed_nonce is None:
            raise SecurityBoundaryError("Google sign-in nonce expired or was already used.")

        normalized_email = email.strip().lower()
        name = claims.get("name")
        full_name = (
            name.strip()[:160]
            if isinstance(name, str) and name.strip()
            else normalized_email.split("@", 1)[0]
        )

        user = db.query(User).filter(User.google_sub == subject).first()
        if user:
            if not user.is_active:
                raise SecurityBoundaryError("User account is inactive.")
            if user.email != normalized_email:
                email_owner = db.query(User).filter(User.email == normalized_email).first()
                if email_owner and email_owner.id != user.id:
                    raise ValidationError("This Google email is already associated with another account.")
                user.email = normalized_email
        else:
            user = db.query(User).filter(User.email == normalized_email).first()
            if user and user.google_sub and user.google_sub != subject:
                raise SecurityBoundaryError("This email is linked to a different Google account.")
            if user:
                if not user.is_active:
                    raise SecurityBoundaryError("User account is inactive.")
                user.google_sub = subject
            else:
                signup_token = secrets.token_urlsafe(32)
                pending_payload = json.dumps(
                    {"sub": subject, "email": normalized_email, "full_name": full_name}
                )
                try:
                    stored = get_redis_client().set(
                        _google_signup_key(signup_token),
                        pending_payload,
                        ex=_PASSWORD_RESET_TTL_SECONDS,
                        nx=True,
                    )
                except RedisError as exc:
                    raise ProviderUnavailableError(
                        "Google sign-up is temporarily unavailable."
                    ) from exc
                if not stored:
                    raise ProviderUnavailableError("Could not initialize Google sign-up.")
                return None, None, {
                    "signup_token": signup_token,
                    "email": normalized_email,
                    "full_name": full_name,
                }

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise SecurityBoundaryError("Google account could not be linked; try again.") from exc

        db.refresh(user)
        token = create_access_token(
            user.id,
            role=UserRole(user.role),
            extra_claims={"email": user.email},
        )
        return user, token, None

    def register_user(
        self,
        db: Session,
        *,
        email: str,
        full_name: str,
        password: str,
        role: UserRole = UserRole.DEVELOPER,
        organization_name: str | None = None,
        google_signup_token: str | None = None,
    ) -> tuple[User, str]:
        normalized_email = email.strip().lower()
        existing = db.query(User).filter(User.email == normalized_email).first()
        if existing:
            raise ValidationError(f"User with email '{normalized_email}' already exists.")

        google_sub: str | None = None
        if google_signup_token:
            try:
                raw_pending = get_redis_client().getdel(_google_signup_key(google_signup_token))
            except RedisError as exc:
                raise ProviderUnavailableError(
                    "Google sign-up is temporarily unavailable."
                ) from exc
            if not raw_pending:
                raise SecurityBoundaryError("Google sign-up session expired. Please continue with Google again.")
            pending = json.loads(raw_pending)
            if pending.get("email") != normalized_email:
                raise SecurityBoundaryError("Email does not match the verified Google account.")
            google_sub = pending.get("sub")

        organization: Organization | None = None
        if organization_name:
            clean_name = organization_name.strip()
            slug = re.sub(r"[^a-z0-9-]+", "-", clean_name.lower()).strip("-")
            if not slug:
                raise ValidationError("Organization name must contain letters or numbers.")
            if db.query(Organization).filter(Organization.slug == slug).first():
                raise ValidationError(
                    "An organization with this name already exists; ask an organization "
                    "owner to add you instead."
                )
            organization = Organization(name=clean_name, slug=slug)
            db.add(organization)
            db.flush()

        user = User(
            email=normalized_email,
            full_name=full_name.strip(),
            hashed_password=hash_password(password),
            role=role.value,
            organization_id=organization.id if organization else None,
            google_sub=google_sub,
        )
        db.add(user)
        if organization:
            db.flush()
            db.add(
                OrganizationMembership(
                    organization_id=organization.id,
                    user_id=user.id,
                    role=UserRole.OWNER.value,
                )
            )
        db.commit()
        db.refresh(user)
        token = create_access_token(user.id, role=UserRole(user.role), extra_claims={"email": user.email})
        return user, token

    def authenticate_user(
        self,
        db: Session,
        *,
        email: str,
        password: str,
        remember_me: bool = False,
    ) -> tuple[User, str]:
        normalized_email = email.strip().lower()
        fail_key = _login_failure_key(normalized_email)
        try:
            failures = get_redis_client().get(fail_key)
            if failures is not None and int(failures) >= _LOGIN_MAX_FAILURES:
                raise SecurityBoundaryError(
                    "Too many failed login attempts. Please try again in 5 minutes."
                )
        except (RedisError, AttributeError) as exc:
            from backend.app.core.config import get_settings

            if get_settings().app_env.lower() in {"production", "prod"}:
                from fastapi import HTTPException, status

                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication rate-limit service is temporarily unavailable.",
                ) from exc

        user = db.query(User).filter(User.email == normalized_email).first()
        if not user or not verify_password(password, user.hashed_password):
            try:
                client = get_redis_client()
                count = client.incr(fail_key)
                if count == 1:
                    client.expire(fail_key, _LOGIN_FAIL_WINDOW_SECONDS)
            except (RedisError, AttributeError):
                pass
            raise SecurityBoundaryError("Invalid email or password.")
        if not user.is_active:
            raise SecurityBoundaryError("User account is inactive.")
        try:
            get_redis_client().delete(fail_key)
        except (RedisError, AttributeError):
            pass
        token = create_access_token(
            user.id,
            role=UserRole(user.role),
            extra_claims={"email": user.email},
            expires_delta=timedelta(days=30) if remember_me else None,
        )
        return user, token
