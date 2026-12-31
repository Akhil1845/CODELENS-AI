"""Central DevOps and GitHub service implementing DevOpsServiceProtocol."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from devops.browser_testing.playwright_runner import (
    check_playwright_capability,
    compare_screenshots,
    run_browser_checks,
)
from devops.ci_cd.inspector import (
    analyze_ci_logs,
    inspect_cicd_workflows,
    inspect_workflow_files,
    mask_sensitive_log_data,
)
from devops.deployment.adapters.providers import CloudPlatformAdapter, DockerDeploymentAdapter
from devops.deployment.detector import detect_application
from devops.deployment.iac_configs import (
    SUPPORTED_PROVIDERS,
    generate_provider_config,
    normalize_provider_name,
    validate_provider_config,
)
from devops.deployment.validators import validate_deployment_config
from devops.docker.inspector import (
    generate_docker_compose,
    generate_dockerfile,
    inspect_docker_setup,
    validate_docker_compose,
    validate_dockerfile,
)
from devops.git.inspector import inspect_local_git_repo
from devops.github.client import GitHubClient
from devops.health.checker import probe_http_health
from devops.rollback.manager import (
    build_rollback_preview,
    compute_approval_expiry,
    evaluate_approval_gate,
    prepare_rollback_proposal,
    validate_deployment_history,
    validate_rollback_operation,
)
from shared.schemas import DevOpsActionProposal
from shared.utilities import validate_project_id


class DevOpsService:
    """Coordinates safe DevOps inspection, IaC generation, CI/CD intelligence, and browser checks."""

    def __init__(self) -> None:
        self.github = GitHubClient()
        self.docker_adapter = DockerDeploymentAdapter()

    def inspect_repository(self, project_id: str, project_path: Path | str) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        root = Path(project_path).resolve()
        return {
            "project_id": pid,
            "git": inspect_local_git_repo(root),
            "docker": inspect_docker_setup(root),
            "ci_cd": inspect_cicd_workflows(root),
            "application": detect_application(root),
            "github_token_configured": self.github.is_configured(),
            "playwright": check_playwright_capability(),
        }

    def detect_application(self, project_id: str, project_path: Path | str) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        profile = detect_application(project_path)
        return {"project_id": pid, **profile}

    def generate_docker_artifacts(
        self,
        project_id: str,
        project_path: Path | str,
        *,
        include_dockerfile: bool = True,
        include_compose: bool = True,
        target_framework: str | None = None,
        include_postgres: bool | None = None,
        include_redis: bool | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        profile = detect_application(project_path)
        result: dict[str, Any] = {
            "project_id": pid,
            "application": profile,
            "deployed": False,
        }
        if include_dockerfile:
            result["dockerfile"] = generate_dockerfile(profile, target_framework=target_framework)
        if include_compose:
            result["docker_compose"] = generate_docker_compose(
                profile,
                include_postgres=include_postgres,
                include_redis=include_redis,
            )
        return result

    def validate_docker_artifacts(
        self,
        *,
        dockerfile_content: str | None = None,
        compose_content: str | None = None,
    ) -> dict[str, Any]:
        report: dict[str, Any] = {}
        if dockerfile_content is not None:
            report["dockerfile"] = validate_dockerfile(dockerfile_content)
        if compose_content is not None:
            report["docker_compose"] = validate_docker_compose(compose_content)
        report["valid"] = all(v.get("valid", False) for v in report.values()) if report else True
        return report

    def generate_provider_configuration(
        self,
        project_id: str,
        project_path: Path | str,
        provider: str,
        *,
        environment: str = "production",
        api_url: str | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        profile = detect_application(project_path)
        generated = generate_provider_config(
            provider,
            profile,
            environment=environment,
            api_url=api_url,
        )
        return {"project_id": pid, **generated}

    def validate_provider_configuration(
        self,
        provider: str,
        content: str,
        *,
        environment: str = "production",
    ) -> dict[str, Any]:
        return validate_provider_config(provider, content, environment=environment)

    def validate_deployment(
        self,
        project_id: str,
        *,
        environment: str = "production",
        build_command: str | None = None,
        cors_origins: list[str] | None = None,
        cors_allow_credentials: bool = False,
        api_urls: list[str] | dict[str, str] | None = None,
        oauth_redirect_urls: list[str] | None = None,
        provider: str | None = None,
        provider_config_content: str | None = None,
        runtime: str | None = None,
        runtime_version: str | None = None,
        database_url: str | None = None,
        ports: list[int | str] | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        report = validate_deployment_config(
            environment=environment,
            build_command=build_command,
            cors_origins=cors_origins,
            cors_allow_credentials=cors_allow_credentials,
            api_urls=api_urls,
            oauth_redirect_urls=oauth_redirect_urls,
            provider=provider,
            provider_config_content=provider_config_content,
            runtime=runtime,
            runtime_version=runtime_version,
            database_url=database_url,
            ports=ports,
        )
        return {"project_id": pid, **report}

    def validate_history(self, project_id: str, history: list[dict[str, Any]]) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return {"project_id": pid, **validate_deployment_history(history)}

    def preview_rollback(
        self,
        project_id: str,
        *,
        target_revision: str,
        environment: str,
        history: list[dict[str, Any]],
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return build_rollback_preview(
            pid,
            target_revision=target_revision,
            environment=environment,
            history=history,
        )

    def approval_expiry(self, ttl_minutes: int = 60) -> str:
        return compute_approval_expiry(ttl_minutes)

    def evaluate_execution_gate(
        self,
        project_id: str,
        action: str,
        environment: str,
        *,
        approval_status: str | None = None,
        approved_by: str | None = None,
        approval_project_id: str | None = None,
        expected_action_prefix: str | None = None,
        approval_action_type: str | None = None,
        expires_at: str | None = None,
        consumed: bool = False,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return {
            "project_id": pid,
            **evaluate_approval_gate(
                action,
                environment,
                approval_status=approval_status,
                approved_by=approved_by,
                project_id=pid,
                approval_project_id=approval_project_id,
                expected_action_prefix=expected_action_prefix,
                approval_action_type=approval_action_type,
                expires_at=expires_at,
                consumed=consumed,
            ),
        }

    def prepare_pull_request_proposal(
        self,
        project_id: str,
        *,
        branch_name: str,
        title: str,
        body: str,
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        return self.github.prepare_pull_request_proposal(
            pid, branch_name=branch_name, title=title, body=body
        )

    def prepare_deployment_plan(
        self,
        project_id: str,
        target_provider: str,
        *,
        environment: str = "staging",
        project_path: Path | str | None = None,
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        provider = normalize_provider_name(target_provider)
        config_preview: dict[str, Any] | None = None
        if project_path is not None:
            if provider == "docker":
                artifacts = self.generate_docker_artifacts(pid, project_path)
                config_preview = {
                    "dockerfile_valid": artifacts["dockerfile"]["validation"]["valid"],
                    "compose_valid": artifacts["docker_compose"]["validation"]["valid"],
                }
            elif provider in SUPPORTED_PROVIDERS:
                config_preview = generate_provider_config(
                    provider,
                    detect_application(project_path),
                    environment=environment,
                )
        if provider == "docker":
            return self.docker_adapter.prepare_plan(
                pid, environment=environment, config_preview=config_preview
            )
        return CloudPlatformAdapter(provider).prepare_plan(
            pid, environment=environment, config_preview=config_preview
        )

    def prepare_rollback(
        self, project_id: str, *, target_revision: str, environment: str = "staging"
    ) -> DevOpsActionProposal:
        pid = validate_project_id(project_id)
        return prepare_rollback_proposal(
            pid, target_revision=target_revision, environment=environment
        )

    def validate_rollback(
        self,
        project_id: str,
        *,
        target_revision: str,
        environment: str = "staging",
        history: list[dict[str, Any]] | None = None,
        approval_status: str | None = None,
        approved_by: str | None = None,
    ) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return validate_rollback_operation(
            pid,
            target_revision=target_revision,
            environment=environment,
            history=history,
            approval_status=approval_status,
            approved_by=approved_by,
        )

    def inspect_workflows(self, project_id: str, project_path: Path | str) -> dict[str, Any]:
        pid = validate_project_id(project_id)
        return {"project_id": pid, **inspect_workflow_files(project_path)}

    def analyze_build_logs(
        self,
        log_text: str,
        *,
        workflow_name: str | None = None,
        job_name: str | None = None,
        step_name: str | None = None,
    ) -> dict[str, Any]:
        return analyze_ci_logs(
            log_text,
            workflow_name=workflow_name,
            job_name=job_name,
            step_name=step_name,
        )

    def mask_logs(self, log_text: str) -> str:
        return mask_sensitive_log_data(log_text)

    async def check_endpoint_health(self, url: str) -> dict[str, Any]:
        return await probe_http_health(url)

    async def run_playwright_checks(
        self,
        target_url: str,
        *,
        timeout_seconds: int = 20,
        check_links: bool = True,
        crawl_depth: int = 1,
        max_pages: int = 25,
        same_origin_only: bool = True,
        viewport: str = "desktop",
        auth_config: dict[str, Any] | None = None,
        screenshot_name: str | None = None,
        baseline_screenshot: str | None = None,
        diff_output_name: str | None = None,
        screenshot_dir: Path | str | None = None,
    ) -> dict[str, Any]:
        return await run_browser_checks(
            target_url,
            timeout_seconds=timeout_seconds,
            check_links=check_links,
            crawl_depth=crawl_depth,
            max_pages=max_pages,
            same_origin_only=same_origin_only,
            viewport=viewport,
            auth_config=auth_config,
            screenshot_name=screenshot_name,
            baseline_screenshot=baseline_screenshot,
            diff_output_name=diff_output_name,
            screenshot_dir=screenshot_dir,
        )

    def compare_browser_screenshots(
        self,
        baseline_path: Path | str,
        current_path: Path | str,
        *,
        allowed_dir: Path | str | None = None,
        threshold_ratio: float = 0.01,
    ) -> dict[str, Any]:
        return compare_screenshots(
            baseline_path,
            current_path,
            allowed_dir=allowed_dir,
            threshold_ratio=threshold_ratio,
        )


@lru_cache(maxsize=1)
def get_devops_service() -> DevOpsService:
    return DevOpsService()
