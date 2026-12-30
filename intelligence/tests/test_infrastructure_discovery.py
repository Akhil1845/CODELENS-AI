"""Tests for Phase D static infrastructure, CI/CD, IaC, K8s/Helm, and deployment discovery."""

from __future__ import annotations

import json
from pathlib import Path

from intelligence.discovery.infrastructure import (
    analyze_infrastructure_with_diagnostics,
    detect_infrastructure,
)
from intelligence.repository.scanner import ScannedFile, scan_repository
from intelligence.service import IntelligenceService
from shared.enums import EvidenceStatus


def _sf(rel_path: str, content: str, *, category: str = "infrastructure") -> ScannedFile:
    fname = rel_path.rsplit("/", 1)[-1]
    ext = f".{fname.rsplit('.', 1)[-1].lower()}" if "." in fname else ""
    return ScannedFile(
        relative_path=rel_path,
        absolute_path=Path(rel_path),
        filename=fname,
        extension=ext,
        language="yaml" if ext in {".yml", ".yaml"} else "config",
        category=category,
        size_bytes=len(content.encode("utf-8")),
        line_count=max(1, len(content.splitlines())),
        content=content,
        is_readable=True,
        scan_status="scanned",
    )


def test_dockerfile_multistage_and_containerfile_privacy() -> None:
    arg_sentinel = "ARG_PRIVATE_VAL_998877"
    env_sentinel = "ENV_PRIVATE_VAL_445566"
    dockerfile = _sf(
        "Dockerfile",
        f"""
        FROM python:3.12-slim AS builder
        ARG BUILD_KEY={arg_sentinel}
        WORKDIR /src
        RUN pip install --no-cache-dir -r requirements.txt

        FROM builder AS runtime
        ENV APP_KEY={env_sentinel}
        COPY --from=builder /src /app
        EXPOSE 8000 8443/tcp
        HEALTHCHECK CMD curl -f http://localhost:8000/health || exit 1
        CMD ["uvicorn", "app:app"]
        """,
    )
    containerfile = _sf(
        "Containerfile",
        "FROM node:20-alpine\nWORKDIR /app\nEXPOSE 3000\n",
    )
    matches = detect_infrastructure([dockerfile, containerfile])
    assert len(matches) == 2

    docker_m = next(m for m in matches if m.name == "Docker Image")
    assert docker_m.status == EvidenceStatus.CONFIGURATION_CONFIRMED
    assert docker_m.evidence[0].snippet is None
    det = docker_m.evidence[0].details
    assert det["is_multistage"] is True
    assert det["stage_count"] == 2
    assert det["stage_aliases"] == ["builder", "runtime"]
    assert det["stages"][0]["role"] == "build"
    assert det["stages"][1]["role"] == "runtime"
    assert det["stages"][1]["derives_from_stage"] is True
    assert det["exposed_ports"] == ["8000", "8443/tcp"]
    assert det["has_healthcheck"] is True
    assert det["runtime_verified"] is False
    assert det["arg_instruction_count"] == 1
    assert det["env_instruction_count"] == 1

    cf_m = next(m for m in matches if m.name == "Containerfile Image")
    assert cf_m.evidence[0].details["file_kind"] == "containerfile"

    serialized = json.dumps([m.model_dump(mode="json") for m in matches])
    assert arg_sentinel not in serialized
    assert env_sentinel not in serialized


def test_compose_topology_roles_and_redaction() -> None:
    pw_sentinel = "COMPOSE_FAKE_CRED_12345"
    cmd_sentinel = "CMD_FLAG_CRED_67890"
    compose = _sf(
        "docker-compose.prod.yml",
        f"""
services:
  api:
    build: .
    ports:
      - "127.0.0.1:8000:8000"
    depends_on:
      db:
        condition: service_healthy
      cache:
        condition: service_started
    environment:
      DB_PASS: {pw_sentinel}
    command: python app.py --key {cmd_sentinel}
    healthcheck:
      test: ["CMD", "curl", "http://localhost:8000/health"]
    networks:
      - backend
    profiles:
      - prod
  db:
    image: postgres:16-alpine
    volumes:
      - pgdata:/var/lib/postgresql/data
    networks:
      - backend
  cache:
    image: redis:7-alpine
    networks:
      - backend
networks:
  backend:
volumes:
  pgdata:
""",
    )
    matches = detect_infrastructure([compose])
    assert len(matches) == 1
    m = matches[0]
    assert m.name == "Docker Compose"
    assert m.category == "orchestration"
    assert m.evidence[0].snippet is None
    det = m.evidence[0].details
    assert det["service_count"] == 3
    assert det["services_truncated"] is False
    assert det["data_services"] == ["cache", "db"]
    assert det["networks"] == ["backend"]
    assert det["volumes"] == ["pgdata"]
    assert det["runtime_verified"] is False
    assert {"source": "api", "target": "db", "relation": "depends_on"} in det["topology_edges"]
    assert {"source": "api", "target": "cache", "relation": "depends_on"} in det["topology_edges"]

    api_svc = next(s for s in det["services"] if s["name"] == "api")
    assert api_svc["has_build"] is True
    assert api_svc["has_healthcheck"] is True
    assert api_svc["ports"] == ["8000:8000"]
    assert api_svc["profiles"] == ["prod"]
    assert api_svc["environment_entry_count"] == 1

    serialized = json.dumps(m.model_dump(mode="json"))
    assert pw_sentinel not in serialized
    assert cmd_sentinel not in serialized


def test_github_actions_and_other_cicd_with_secret_exclusion() -> None:
    script_sentinel = "GHA_SCRIPT_VAL_112233"
    gha = _sf(
        ".github/workflows/ci.yml",
        f"""
name: CI Pipeline
on:
  push:
    branches: [main]
    paths: ["src/**"]
  pull_request:
jobs:
  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.11", "3.12"]
    services:
      postgres:
        image: postgres:16
    steps:
      - uses: actions/checkout@v4
      - uses: actions/cache@v4
      - name: Run tests
        env:
          API_KEY: ${{{{ secrets.PROD_KEY }}}}
        run: echo {script_sentinel}
      - uses: actions/upload-artifact@v4
  deploy:
    uses: ./.github/workflows/reusable-deploy.yml
""",
    )
    gitlab = _sf(
        ".gitlab-ci.yml",
        "stages:\n  - build\n  - test\n  - deploy\nbuild_app:\n  stage: build\n  script: echo ok\n",
    )
    jenkins = _sf(
        "Jenkinsfile",
        """
pipeline {
  agent any
  stages {
    stage('Build') { steps { sh 'make build' } }
    stage('Test') { steps { sh 'pytest' } }
    stage('Deploy') { steps { sh 'echo deploy' } }
  }
}
""",
    )
    azure = _sf(
        "azure-pipelines.yml",
        "stages:\n  - stage: Build\njobs:\n  - job: UnitTests\n",
    )
    bitbucket = _sf(
        "bitbucket-pipelines.yml",
        "pipelines:\n  default:\n    - step:\n        script:\n          - echo ok\n",
    )
    circleci = _sf(
        ".circleci/config.yml",
        "version: 2.1\njobs:\n  test:\n    docker:\n      - image: cimg/python:3.12\nworkflows:\n  ci:\n    jobs:\n      - test\n",
    )
    matches = detect_infrastructure([gha, gitlab, jenkins, azure, bitbucket, circleci])
    names = {m.name for m in matches}
    assert names == {
        "GitHub Actions Workflow",
        "GitLab CI",
        "Jenkins Pipeline",
        "Azure Pipelines",
        "Bitbucket Pipelines",
        "CircleCI",
    }

    gha_m = next(m for m in matches if m.name == "GitHub Actions Workflow")
    det = gha_m.evidence[0].details
    assert det["workflow_name"] == "CI Pipeline"
    assert det["triggers"] == ["pull_request", "push"]
    assert det["has_branch_filter"] is True
    assert det["has_path_filter"] is True
    assert det["has_matrix"] is True
    assert det["has_services"] is True
    assert det["has_cache"] is True
    assert det["has_artifacts"] is True
    assert det["has_deploy_indicator"] is True
    assert det["reusable_workflows"] == ["./.github/workflows/reusable-deploy.yml"]
    assert det["step_count"] == 4
    assert det["runtime_verified"] is False

    jenkins_det = next(m for m in matches if m.name == "Jenkins Pipeline").evidence[0].details
    assert jenkins_det["stages"] == ["Build", "Test", "Deploy"]
    assert jenkins_det["has_build_stage"] is True
    assert jenkins_det["has_test_stage"] is True
    assert jenkins_det["has_deploy_stage"] is True

    serialized = json.dumps([m.model_dump(mode="json") for m in matches])
    assert script_sentinel not in serialized
    assert "secrets.PROD_KEY" not in serialized


def test_terraform_parsing_defaults_excluded_and_syntax_error() -> None:
    default_sentinel = "TF_DEFAULT_CRED_990011"
    valid_tf = _sf(
        "infra/main.tf",
        f"""
terraform {{
  backend "s3" {{}}
  required_providers {{
    aws = {{
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }}
  }}
}}
provider "aws" {{
  region = "us-east-1"
}}
data "aws_caller_identity" "current" {{}}
module "vpc" {{
  source = "./modules/vpc"
}}
resource "aws_s3_bucket" "assets" {{
  bucket = "codelens-assets"
}}
variable "db_pass" {{
  default = "{default_sentinel}"
}}
output "bucket_name" {{
  value = aws_s3_bucket.assets.bucket
}}
""",
    )
    broken_tf = _sf("infra/broken.tf", 'resource "aws_vpc" "main" {\n  cidr_block = "10.0.0.0/16"\n')
    result = analyze_infrastructure_with_diagnostics([valid_tf, broken_tf])
    assert len(result.matches) == 1
    assert result.diagnostics.infra_parse_errors == 1
    assert result.diagnostics.infra_error_files == ("infra/broken.tf",)

    det = result.matches[0].evidence[0].details
    assert det["technology"] == "terraform"
    assert det["providers"] == ["aws"]
    assert det["required_providers"]["aws"] == {"source": "hashicorp/aws", "version": "~> 5.0"}
    assert det["backends"] == ["s3"]
    assert det["resource_types"] == ["aws_s3_bucket"]
    assert det["data_source_types"] == ["aws_caller_identity"]
    assert det["modules"][0]["name"] == "vpc"
    assert det["variable_names"] == ["db_pass"]
    assert det["output_names"] == ["bucket_name"]
    assert det["runtime_verified"] is False
    assert default_sentinel not in json.dumps(result.matches[0].model_dump(mode="json"))


def test_tfvars_excluded_from_reading_and_counted_via_service(tmp_path: Path) -> None:
    tfvars_sentinel = "TFVARS_NEVER_READ_334455"
    (tmp_path / "main.tf").write_text('provider "aws" {}\n', encoding="utf-8")
    (tmp_path / "prod.tfvars").write_text(f'db_pass = "{tfvars_sentinel}"\n', encoding="utf-8")

    scan_result = scan_repository(tmp_path)
    assert all(f.relative_path != "prod.tfvars" for f in scan_result.files)
    assert any(r.relative_path == "prod.tfvars" for r in scan_result.skipped_files)

    report = IntelligenceService().analyze_project("proj-tf", tmp_path)
    serialized = json.dumps(report.model_dump(mode="json"))
    assert tfvars_sentinel not in serialized
    cov_findings = [
        f for f in report.findings if f.metadata.get("tfvars_files_excluded") == 1
    ]
    assert cov_findings


def test_kubernetes_secret_exclusion_helm_and_deployment_configs() -> None:
    k8s_value_sentinel = "SzhzU2VjcmV0RmFrZVZhbA=="
    k8s = _sf(
        "k8s/app.yaml",
        f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: prod
spec:
  replicas: 2
  selector:
    matchLabels:
      app: web
  template:
    spec:
      containers:
        - name: web
          image: ghcr.io/org/web:1.0
          ports:
            - containerPort: 8000
---
apiVersion: v1
kind: Service
metadata:
  name: web-svc
spec:
  selector:
    app: web
  ports:
    - port: 80
---
apiVersion: v1
kind: Secret
metadata:
  name: web-secret
data:
  apiKey: {k8s_value_sentinel}
stringData:
  password: {k8s_value_sentinel}
""",
    )
    helm_chart = _sf(
        "charts/app/Chart.yaml",
        "apiVersion: v2\nname: codelens\nversion: 1.2.3\nappVersion: 0.9.0\ndependencies:\n  - name: postgresql\n    version: 15.0.0\n",
    )
    helm_tmpl = _sf(
        "charts/app/templates/deployment.yaml",
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {{ .Release.Name }}\n",
    )
    other_files = [
        _sf("Procfile", "web: gunicorn app:app\nworker: celery -A app worker\n"),
        _sf("vercel.json", '{"version": 2, "rewrites": []}'),
        _sf("netlify.toml", '[build]\npublish = "dist"\n'),
        _sf("fly.toml", 'app = "demo"\n'),
        _sf("render.yaml", "services:\n  - type: web\n    name: api\n"),
        _sf("railway.json", '{"build": {"builder": "NIXPACKS"}}'),
        _sf("serverless.yml", "service: demo\nprovider:\n  name: aws\n"),
        _sf("nginx.conf", "server { listen 80; }\n"),
        _sf("Caddyfile", "example.com {\n  reverse_proxy localhost:8000\n}\n"),
        _sf("alembic.ini", "[alembic]\nscript_location = migrations\n"),
        _sf("Makefile", "build:\n\techo build\ntest:\n\tpytest\n"),
    ]
    bad_yaml = _sf(".github/workflows/broken.yml", "name: Broken\njobs: [unclosed\n")

    result = analyze_infrastructure_with_diagnostics([k8s, helm_chart, helm_tmpl, *other_files, bad_yaml])
    assert result.diagnostics.infra_parse_errors == 1
    assert result.diagnostics.infra_error_files == (".github/workflows/broken.yml",)

    names = {m.name for m in result.matches}
    assert {
        "Kubernetes Manifest",
        "Helm Chart",
        "Kubernetes Manifest (Helm Template)",
        "Procfile",
        "Vercel Config",
        "Netlify Config",
        "Fly.io Config",
        "Render Blueprint",
        "Railway Config",
        "Serverless Framework",
        "Nginx Config",
        "Caddyfile",
        "Alembic Migrations",
        "Makefile",
    }.issubset(names)

    k8s_m = next(m for m in result.matches if m.name == "Kubernetes Manifest")
    sec_entry = next(r for r in k8s_m.evidence[0].details["resources"] if r["kind"] == "Secret")
    assert sec_entry["secret_data_excluded"] is True
    assert k8s_value_sentinel not in json.dumps(k8s_m.model_dump(mode="json"))

    helm_t = next(m for m in result.matches if m.name == "Kubernetes Manifest (Helm Template)")
    assert helm_t.status == EvidenceStatus.INFERRED
    assert helm_t.evidence[0].details["is_helm_template"] is True

    proc_m = next(m for m in result.matches if m.name == "Procfile")
    assert proc_m.evidence[0].details["process_types"] == ["web", "worker"]

    make_m = next(m for m in result.matches if m.name == "Makefile")
    assert make_m.evidence[0].details["targets"] == ["build", "test"]


def test_terraform_preserves_quoted_hashes_and_urls_and_ignores_comment_braces() -> None:
    tf = _sf(
        "infra/urls.tf",
        '# example comment with unbalanced brace {\n'
        'resource "aws_ssm_parameter" "endpoint" { value = "https://example.com/a#b" }\n'
        '/* block comment with brace { */\n'
        'output "url" { value = aws_ssm_parameter.endpoint.value }\n',
    )
    res = analyze_infrastructure_with_diagnostics([tf])
    assert res.diagnostics.infra_parse_errors == 0
    assert len(res.matches) == 1
    det = res.matches[0].evidence[0].details
    assert det["resource_types"] == ["aws_ssm_parameter"]
    assert det["output_names"] == ["url"]
