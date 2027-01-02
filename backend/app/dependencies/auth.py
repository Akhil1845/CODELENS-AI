"""FastAPI authentication and role-based authorization dependencies."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.app.core.security import decode_access_token
from backend.app.database.session import get_db
from backend.app.jobs.redis_client import get_redis_client
from backend.app.models.entities import (
    Organization,
    OrganizationMembership,
    Project,
    ProjectMember,
    User,
)
from shared.enums import UserRole
from shared.utilities import validate_project_id

_bearer_scheme = HTTPBearer(auto_error=False)


def get_optional_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Resolve authenticated user from Bearer header or HttpOnly session cookie."""
    token = credentials.credentials if credentials else request.cookies.get("codelens_access_token")
    if not token:
        return None
    try:
        payload = decode_access_token(token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject claim.",
        )
    jti = payload.get("jti")
    if isinstance(jti, str) and jti:
        try:
            if get_redis_client().get(f"auth:jwt:revoked:{jti}") is not None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication token has been revoked.",
                )
        except RedisError:
            pass
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user does not exist or is inactive.",
        )
    return user


def get_current_user(
    user: User | None = Depends(get_optional_current_user),
) -> User:
    """Require an authenticated active user."""
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


def require_roles(*allowed_roles: UserRole):
    """Build an RBAC dependency checking that the user holds one of allowed_roles."""

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in {role.value for role in allowed_roles}:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this operation.",
            )
        return user

    return _checker


def get_accessible_project(
    db: Session,
    project_id: str,
    user: User,
    *,
    require_write: bool = False,
    require_manage: bool = False,
) -> Project:
    """Return a project only when the user has membership and the requested access level."""
    pid = validate_project_id(project_id)
    project = db.query(Project).filter(Project.id == pid).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")

    if user.role == UserRole.ADMIN.value or project.owner_id == user.id:
        return project

    manager_roles = {
        UserRole.ADMIN.value,
        UserRole.OWNER.value,
        UserRole.MAINTAINER.value,
    }
    project_membership = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project.id, ProjectMember.user_id == user.id)
        .first()
    )
    if project_membership:
        if require_manage and project_membership.role in manager_roles:
            return project
        if not require_manage and (
            not require_write or project_membership.role != UserRole.VIEWER.value
        ):
            return project

    organization_membership = None
    if project.organization_id:
        organization_membership = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == project.organization_id,
                OrganizationMembership.user_id == user.id,
            )
            .first()
        )
    legacy_org_member = (
        project.organization_id is not None
        and project.organization_id == user.organization_id
    )
    role = (
        organization_membership.role
        if organization_membership
        else user.role if legacy_org_member else None
    )
    if role and require_manage and role in manager_roles:
        return project
    if role and not require_manage and (
        not require_write or role != UserRole.VIEWER.value
    ):
        return project

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")


def list_accessible_projects(db: Session, user: User, *, limit: int = 100) -> list[Project]:
    """List projects visible to a user without exposing projects from other tenants."""
    query = db.query(Project)
    if user.role != UserRole.ADMIN.value:
        clauses = [
            Project.owner_id == user.id,
            Project.id.in_(
                db.query(ProjectMember.project_id).filter(ProjectMember.user_id == user.id)
            ),
            Project.id.in_(
                db.query(Project.id)
                .join(
                    OrganizationMembership,
                    Project.organization_id == OrganizationMembership.organization_id,
                )
                .filter(OrganizationMembership.user_id == user.id)
            ),
        ]
        if user.organization_id:
            clauses.append(Project.organization_id == user.organization_id)
        query = query.filter(or_(*clauses))
    return query.order_by(Project.created_at.desc()).limit(limit).all()


def get_organization_role(db: Session, organization_id: str, user: User) -> str | None:
    """Return the user's organization role, retaining legacy single-org membership."""
    if user.role == UserRole.ADMIN.value:
        return UserRole.ADMIN.value
    membership = (
        db.query(OrganizationMembership)
        .filter(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user.id,
        )
        .first()
    )
    if membership:
        return membership.role
    if user.organization_id == organization_id:
        return user.role
    return None


def get_accessible_organization(
    db: Session,
    organization_id: str,
    user: User,
    *,
    require_manage: bool = False,
) -> Organization:
    organization = (
        db.query(Organization).filter(Organization.id == organization_id).first()
    )
    role = get_organization_role(db, organization_id, user)
    if not organization or not role:
        raise HTTPException(status_code=404, detail="Organization not found.")
    if require_manage and role not in {
        UserRole.ADMIN.value,
        UserRole.OWNER.value,
        UserRole.MAINTAINER.value,
    }:
        raise HTTPException(status_code=404, detail="Organization not found.")
    return organization
