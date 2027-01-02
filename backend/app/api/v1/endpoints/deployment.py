"""Deployment preparation, IaC generation, validation, rollback gates, and browser check endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.database.session import get_db
from backend.app.dependencies.auth import get_accessible_project, get_current_user
from backend.app.models.entities import Approval, AuditLog, Deployment, User
from backend.app.schemas.api import (
    DeploymentHealthRequest,
    DeploymentPrepareRequest,
    DevOpsActionProposal,
)
from backend.app.services.orchestration_bridge import (
    BackendModuleCoordinator,
    resolve_project_workspace,
)
from devops.service import get_devops_service
from shared.enums import ApprovalStatus, DeploymentStatus

router = APIRouter(prefix="/deployment", tags=["Deployment & Monitoring"])
_coordinator = BackendModuleCoordinator()


class DeploymentProjectRequest(BaseModel):
    project_id: str


class DockerGenerateRequest(BaseModel):
    project_id: str
    include_dockerfile: bool = True
    include_compose: bool = True
    target_framework: str | None = None
    include_postgres: bool | None = None
    include_redis: bool | None = None


class DockerValidateRequest(BaseModel):
    project_id: str
    dockerfile_content: str | None = Field(default=None, max_length=100_000)
    compose_content: str | None = Field(default=None, max_length=100_000)


class KubernetesValidateRequest(BaseModel):
    project_id: str
    content: str = Field(min_length=1, max_length=100_000)


class ProviderConfigGenerateRequest(BaseModel):
    project_id: str
    provider: str = Field(min_length=1, max_length=40)
    environment: str = Field(default="production", max_length=40)
    api_url: str | None = Field(default=None, max_length=500)


class DeploymentValidateRequest(BaseModel):
    project_id: str
    environment: str = Field(default="production", max_length=40)
    build_command: str | None = Field(default=None, max_length=1000)
    cors_origins: list[str] | None = None
    cors_allow_credentials: bool = False
    api_urls: list[str] | dict[str, str] | None = None
    oauth_redirect_urls: list[str] | None = None
    provider: str | None = None
    provider_config_content: str | None = Field(default=None, max_length=100_000)
    runtime: str | None = Field(default=None, max_length=40)
    runtime_version: str | None = Field(default=None, max_length=40)
    database_url: str | None = Field(default=None, max_length=1000)
    ports: list[int | str] | None = None


class RollbackPrepareRequest(BaseModel):
    project_id: str
    target_revision: str = Field(min_length=1, max_length=128)
    environment: str = Field(default="staging", max_length=40)


class DeploymentExecuteRequest(BaseModel):
    project_id: str
    deployment_id: str
    approval_id: str | None = None


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=500)


class BrowserAuthConfigRequest(BaseModel):
    authorized: bool = False
    login_url: str = Field(min_length=1, max_length=500)
    username_selector: str = Field(min_length=1, max_length=200)
    password_selector: str = Field(min_length=1, max_length=200)
    submit_selector: str = Field(min_length=1, max_length=200)
    success_selector: str | None = Field(default=None, max_length=200)
    logout_selector: str | None = Field(default=None, max_length=200)
    protected_url: str | None = Field(default=None, max_length=500)
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=512)


class BrowserTestRequest(BaseModel):
    project_id: str
    target_url: str = Field(min_length=1, max_length=500)
    timeout_seconds: int = Field(default=20, ge=1, le=60)
    check_links: bool = True
    crawl_depth: int = Field(default=1, ge=1, le=3)
    max_pages: int = Field(default=25, ge=1, le=25)
    same_origin_only: bool = True
    viewport: Literal["desktop", "mobile"] = "desktop"
    screenshot_name: str | None = Field(default=None, max_length=160)
    baseline_screenshot: str | None = Field(default=None, max_length=160)
    diff_output_name: str | None = Field(default=None, max_length=160)
    auth_config: BrowserAuthConfigRequest | None = None


def _record_audit(
    db: Session,
    *,
    project_id: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str | None,
    details: dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            project_id=project_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            details=details,
        )
    )
    db.commit()


def _serialize_deployment_row(row: Deployment) -> dict[str, Any]:
    return {
        "id": row.id,
        "project_id": row.project_id,
        "provider": row.provider,
        "environment": row.environment,
        "status": row.status,
        "target_url": row.target_url,
        "approval_id": row.approval_id,
        "details": row.details,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.post("/prepare", response_model=DevOpsActionProposal)
def prepare_deployment(
    payload: DeploymentPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DevOpsActionProposal:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    proposal = get_devops_service().prepare_deployment_plan(
        project.id,
        payload.provider,
        environment=payload.environment,
        project_path=workspace if workspace.exists() else None,
    )
    proposal.details["expires_at"] = get_devops_service().approval_expiry()
    _coordinator.persist_deployment_proposal(
        db,
        project_id=project.id,
        provider=payload.provider,
        environment=payload.environment,
        details=proposal.details,
        actor_id=current_user.email,
    )
    return proposal


@router.post("/health", response_model=dict)
async def check_target_health(
    payload: DeploymentHealthRequest,
    _current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await get_devops_service().check_endpoint_health(payload.url)


@router.post("/detect", response_model=dict)
def detect_project_application(
    payload: DeploymentProjectRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    workspace = resolve_project_workspace(project)
    return get_devops_service().detect_application(project.id, workspace)


@router.post("/docker/generate", response_model=dict)
def generate_docker_configs(
    payload: DockerGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    return get_devops_service().generate_docker_artifacts(
        project.id,
        workspace,
        include_dockerfile=payload.include_dockerfile,
        include_compose=payload.include_compose,
        target_framework=payload.target_framework,
        include_postgres=payload.include_postgres,
        include_redis=payload.include_redis,
    )


@router.post("/docker/validate", response_model=dict)
def validate_docker_configs(
    payload: DockerValidateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    get_accessible_project(db, payload.project_id, current_user)
    return get_devops_service().validate_docker_artifacts(
        dockerfile_content=payload.dockerfile_content,
        compose_content=payload.compose_content,
    )


@router.post("/kubernetes/validate", response_model=dict)
def validate_kubernetes(
    payload: KubernetesValidateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from devops.deployment.iac_validation import validate_kubernetes_manifest

    project = get_accessible_project(db, payload.project_id, current_user)
    return {"project_id": project.id, **validate_kubernetes_manifest(payload.content)}


@router.post("/terraform/validate", response_model=dict)
def validate_terraform(
    payload: KubernetesValidateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    from devops.deployment.iac_validation import validate_terraform_syntax

    project = get_accessible_project(db, payload.project_id, current_user)
    return {"project_id": project.id, **validate_terraform_syntax(payload.content)}


@router.post("/config/generate", response_model=dict)
def generate_iac_config(
    payload: ProviderConfigGenerateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    workspace = resolve_project_workspace(project)
    try:
        return get_devops_service().generate_provider_configuration(
            project.id,
            workspace,
            payload.provider,
            environment=payload.environment,
            api_url=payload.api_url,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.post("/validate", response_model=dict)
def validate_deployment_preflight(
    payload: DeploymentValidateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    return get_devops_service().validate_deployment(
        project.id,
        environment=payload.environment,
        build_command=payload.build_command,
        cors_origins=payload.cors_origins,
        cors_allow_credentials=payload.cors_allow_credentials,
        api_urls=payload.api_urls,
        oauth_redirect_urls=payload.oauth_redirect_urls,
        provider=payload.provider,
        provider_config_content=payload.provider_config_content,
        runtime=payload.runtime,
        runtime_version=payload.runtime_version,
        database_url=payload.database_url,
        ports=payload.ports,
    )


@router.get("/history/{project_id}", response_model=dict)
def get_deployment_history(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(db, project_id, current_user)
    rows = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.created_at.desc())
        .limit(100)
        .all()
    )
    serialized = [_serialize_deployment_row(row) for row in rows]
    validation = get_devops_service().validate_history(project.id, serialized)
    return {
        "project_id": project.id,
        "deployments": serialized,
        "validation": validation,
    }


@router.post("/rollback/preview", response_model=dict)
def preview_rollback(
    payload: RollbackPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(db, payload.project_id, current_user)
    rows = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.created_at.desc())
        .limit(100)
        .all()
    )
    history = [_serialize_deployment_row(row) for row in rows]
    return get_devops_service().preview_rollback(
        project.id,
        target_revision=payload.target_revision,
        environment=payload.environment,
        history=history,
    )


@router.post("/rollback/prepare", response_model=DevOpsActionProposal)
def prepare_rollback(
    payload: RollbackPrepareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DevOpsActionProposal:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    rows = (
        db.query(Deployment)
        .filter(Deployment.project_id == project.id)
        .order_by(Deployment.created_at.desc())
        .limit(100)
        .all()
    )
    history = [_serialize_deployment_row(row) for row in rows]
    rollback_check = get_devops_service().validate_rollback(
        project.id,
        target_revision=payload.target_revision,
        environment=payload.environment,
        history=[item for item in history if item["environment"].lower() == payload.environment.lower()],
    )
    if not rollback_check["valid"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="; ".join(rollback_check["errors"]),
        )

    try:
        proposal = get_devops_service().prepare_rollback(
            project.id,
            target_revision=payload.target_revision,
            environment=payload.environment,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    approval = Approval(
        project_id=project.id,
        action_type=f"rollback:{payload.environment}:{payload.target_revision}",
        status=ApprovalStatus.PENDING.value,
        requested_by=current_user.email,
        details=proposal.details,
    )
    db.add(approval)
    db.flush()

    deployment = Deployment(
        project_id=project.id,
        provider="rollback",
        environment=payload.environment,
        status=DeploymentStatus.PREPARED.value,
        approval_id=approval.id,
        details={**proposal.details, "approval_id": approval.id},
    )
    db.add(deployment)
    db.commit()
    db.refresh(approval)
    db.refresh(deployment)

    proposal.details["approval_id"] = approval.id
    proposal.details["deployment_id"] = deployment.id
    _record_audit(
        db,
        project_id=project.id,
        actor_id=current_user.email,
        action="deployment.rollback_prepared",
        resource_type="deployment",
        resource_id=deployment.id,
        details={"environment": payload.environment, "target_revision": payload.target_revision},
    )
    return proposal


@router.post("/approvals/{approval_id}/decide", response_model=dict)
def decide_deployment_approval(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    approval = db.query(Approval).filter(Approval.id == approval_id).first()
    if not approval:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    # Require owner/maintainer/admin permissions to approve sensitive operations.
    get_accessible_project(db, approval.project_id, current_user, require_manage=True)

    details = dict(approval.details or {})
    if payload.comment:
        details["decision_comment"] = payload.comment
    changed = (
        db.query(Approval)
        .filter(Approval.id == approval_id, Approval.status == ApprovalStatus.PENDING.value)
        .update({Approval.status: payload.decision, Approval.approved_by: current_user.email,
                 Approval.decided_at: datetime.now(UTC), Approval.details: details},
                synchronize_session=False)
    )
    if changed != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Approval is no longer pending.")
    db.commit()
    db.refresh(approval)

    _record_audit(
        db,
        project_id=approval.project_id,
        actor_id=current_user.email,
        action=f"deployment.approval_{payload.decision}",
        resource_type="approval",
        resource_id=approval.id,
        details={"action_type": approval.action_type},
    )
    return {
        "approval_id": approval.id,
        "project_id": approval.project_id,
        "action_type": approval.action_type,
        "status": approval.status,
        "approved_by": approval.approved_by,
        "decided_at": approval.decided_at.isoformat() if approval.decided_at else None,
    }


@router.post("/execute", response_model=dict)
def execute_deployment_gate(
    payload: DeploymentExecuteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Verify explicit human approval before executing production deployments or rollbacks.

    This endpoint intentionally never fabricates a live cloud deployment; once approval is
    verified it reports that external provider execution credentials/runner are required.
    """
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    deployment = (
        db.query(Deployment)
        .filter(Deployment.id == payload.deployment_id, Deployment.project_id == project.id)
        .first()
    )
    if not deployment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deployment not found.")

    if payload.approval_id and payload.approval_id != deployment.approval_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approval is not linked to this deployment.")
    approval_id = deployment.approval_id
    approval = (
        db.query(Approval)
        .filter(Approval.id == approval_id, Approval.project_id == project.id)
        .first()
        if approval_id
        else None
    )

    action = "rollback" if deployment.provider == "rollback" else "deploy"
    expected_prefix = (
        f"rollback:{deployment.environment}:{(deployment.details or {}).get('target_revision', '')}"
        if action == "rollback" else f"deploy:{deployment.provider}:{deployment.environment}"
    )
    approval_details = (approval.details or {}) if approval else {}
    if approval and (approval.action_type != expected_prefix or not approval_details.get("expires_at")):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approval binding or expiry is invalid.")
    gate = get_devops_service().evaluate_execution_gate(
        project.id,
        action,
        deployment.environment,
        approval_status=approval.status if approval else None,
        approved_by=approval.approved_by if approval else None,
        approval_project_id=approval.project_id if approval else None,
        expected_action_prefix=expected_prefix,
        approval_action_type=approval.action_type if approval else None,
        expires_at=approval_details.get("expires_at"),
        consumed=bool(approval_details.get("consumed", False)),
    )
    if not gate["allowed"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=gate["reason"],
        )

    # Compare-and-set status prevents concurrent requests from consuming the same approval.
    if approval is not None and gate.get("requires_approval"):
        consumed_details = {**approval_details, "consumed": True, "consumed_at": datetime.now(UTC).isoformat()}
        changed = (
            db.query(Approval)
            .filter(Approval.id == approval.id, Approval.project_id == project.id,
                    Approval.status == ApprovalStatus.APPROVED.value)
            .update({Approval.status: "consumed", Approval.details: consumed_details}, synchronize_session=False)
        )
        if changed != 1:
            db.rollback()
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Approval has already been consumed.")
        db.commit()

    _record_audit(
        db,
        project_id=project.id,
        actor_id=current_user.email,
        action="deployment.execution_gate_passed",
        resource_type="deployment",
        resource_id=deployment.id,
        details={"environment": deployment.environment, "action": action, "approval_id": approval_id},
    )
    return {
        "project_id": project.id,
        "deployment_id": deployment.id,
        "approval_verified": True,
        "deployed": False,
        "status": DeploymentStatus.PREPARED.value,
        "approval_gate": gate,
        "note": (
            "Approval gate verified. Live provider execution is not performed automatically "
            "from this API without a connected deployment runner."
        ),
    }


@router.post("/browser-test", response_model=dict)
async def run_browser_automation_test(
    payload: BrowserTestRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    project = get_accessible_project(
        db, payload.project_id, current_user, require_write=True
    )
    screenshot_dir = get_settings().storage_root / "reports" / project.id / "screenshots"
    # Never persist or log auth_config credentials.
    auth_dict = payload.auth_config.model_dump() if payload.auth_config else None
    result = await get_devops_service().run_playwright_checks(
        payload.target_url,
        timeout_seconds=payload.timeout_seconds,
        check_links=payload.check_links,
        crawl_depth=payload.crawl_depth,
        max_pages=payload.max_pages,
        same_origin_only=payload.same_origin_only,
        viewport=payload.viewport,
        auth_config=auth_dict,
        screenshot_name=payload.screenshot_name,
        baseline_screenshot=payload.baseline_screenshot,
        diff_output_name=payload.diff_output_name,
        screenshot_dir=screenshot_dir,
    )
    _record_audit(
        db,
        project_id=project.id,
        actor_id=current_user.email,
        action="deployment.browser_test",
        resource_type="project",
        resource_id=project.id,
        details={
            "target_url": payload.target_url,
            "status": result.get("status"),
            "executed": result.get("executed"),
            "auth_flow_requested": payload.auth_config is not None,
        },
    )
    return {"project_id": project.id, **result}


_CLOUD_PROVIDER_URLS: dict[str, str] = {
    "vercel": "https://api.vercel.com/v2/user",
    "render": "https://api.render.com/v1/services?limit=1",
    "railway": "https://backboard.railway.app/graphql/v2",
    "neon": "https://console.neon.tech/api/v2/projects?limit=1",
    "supabase": "https://api.supabase.com/v1/projects",
}


class CloudDeployRequest(BaseModel):
    project_id: str
    provider: Literal["vercel", "render", "railway", "neon", "supabase"]
    environment: str = Field(default="production", max_length=40)
    approved: bool = False
    credential_id: str | None = None


def _select_cloud_credential(
    credentials: list[Any], provider: str, project_id: str, credential_id: str | None
) -> Any | None:
    return next(
        (c for c in credentials if c.provider and c.provider.lower() == provider
         and (not credential_id or c.id == credential_id)
         and (not c.project_id or c.project_id == project_id)),
        None,
    )


@router.post("/cloud/deploy", response_model=dict)
async def deploy_to_cloud_provider(
    payload: CloudDeployRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Approval-gated, Vault-backed cloud deployment verification for Vercel/Render/Railway/Neon/Supabase."""
    import httpx

    from backend.app.vault.service import VaultService

    project = get_accessible_project(db, payload.project_id, current_user, require_write=True)
    if not payload.approved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Explicit approval (approved=true) is required before contacting {payload.provider}.",
        )

    vault = VaultService()
    creds = vault.list_credentials(db, user=current_user, status="active")
    matched = _select_cloud_credential(creds, payload.provider, project.id, payload.credential_id)
    if not matched:
        return {
            "project_id": project.id,
            "provider": payload.provider,
            "deployed": False,
            "status": "missing_credential",
            "setup_instructions": (
                f"Store your {payload.provider.title()} API token in Credential Vault "
                f"(provider='{payload.provider}') before deploying."
            ),
        }

    token = vault.resolve_secret_for_internal_use(db, credential_id=matched.id, user=current_user)
    url = _CLOUD_PROVIDER_URLS[payload.provider]
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if payload.provider == "railway":
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"query": "{ me { id } }"},
                )
            else:
                resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
        verified = 200 <= resp.status_code < 300
        _record_audit(
            db,
            project_id=project.id,
            actor_id=current_user.email,
            action="deployment.cloud.verify",
            resource_type="project",
            resource_id=project.id,
            details={"provider": payload.provider, "http_status": resp.status_code, "verified": verified},
        )
        return {
            "project_id": project.id,
            "provider": payload.provider,
            "environment": payload.environment,
            "deployed": False,
            "provider_verified": verified,
            "provider_http_status": resp.status_code,
            "status": "provider_ready" if verified else "provider_auth_failed",
        }
    except Exception as exc:
        return {
            "project_id": project.id,
            "provider": payload.provider,
            "deployed": False,
            "provider_verified": False,
            "status": "provider_unreachable",
            "error": type(exc).__name__,
        }
    finally:
        token = ""
