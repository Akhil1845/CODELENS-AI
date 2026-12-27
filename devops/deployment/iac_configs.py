"""IaC & cloud/database deployment configuration generators and validators.

Supported targets:
- vercel
- netlify
- render
- railway
- fly.io (alias: flyio)
- postgresql (alias: postgres)
- neon
- supabase

All generated configurations explicitly carry ``deployed=False`` and
``deployment_status=prepared`` so configs are never reported as live deployments.
"""

from __future__ import annotations

import json
import re
from typing import Any

from devops.docker.inspector import _emit_yaml, _select_primary_app
from shared.enums import DeploymentStatus, EvidenceStatus

SUPPORTED_PROVIDERS = (
    "vercel",
    "netlify",
    "render",
    "railway",
    "fly.io",
    "postgresql",
    "neon",
    "supabase",
)

_PROVIDER_ALIASES = {
    "vercel": "vercel",
    "netlify": "netlify",
    "render": "render",
    "railway": "railway",
    "fly": "fly.io",
    "flyio": "fly.io",
    "fly.io": "fly.io",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "neon": "neon",
    "supabase": "supabase",
    "docker": "docker",
}

_HARDCODED_SECRET_RE = re.compile(
    r"(?i)(sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|"
    r"postgres(?:ql)?://[^:\s]+:(?!\$\{|<)[^@\s]+@)"
)


def normalize_provider_name(provider: str) -> str:
    key = provider.strip().lower()
    return _PROVIDER_ALIASES.get(key, key)


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    return cleaned[:48] or "codelens-app"


def _build_base_result(
    provider: str,
    filename: str,
    content: str,
    validation: dict[str, Any],
    *,
    env_vars: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "provider": provider,
        "filename": filename,
        "content": content,
        "required_env_vars": env_vars or [],
        "validation": validation,
        "deployment_status": DeploymentStatus.PREPARED.value,
        "evidence_status": EvidenceStatus.CONFIGURATION_CONFIRMED.value,
        "deployed": False,
        "requires_approval": True,
        "note": (
            f"{provider} configuration generated and validated only; "
            "this is NOT a completed deployment."
        ),
    }


def generate_provider_config(
    provider: str,
    profile: dict[str, Any],
    *,
    environment: str = "production",
    api_url: str | None = None,
) -> dict[str, Any]:
    """Generate and validate a deployment configuration for a supported provider."""
    norm = normalize_provider_name(provider)
    app = _select_primary_app(profile)
    name = _slug(str(profile.get("project_name") or app.get("name") or "app"))
    framework = str(app.get("framework") or "python")
    install_cmd = str(app.get("install_command") or "")
    build_cmd = str(app.get("build_command") or "")
    start_cmd = str(app.get("start_command") or "")
    output_dir = str(app.get("output_dir") or "dist")
    port = int(app.get("port") or 8000)
    health_path = str(app.get("health_path") or "/health")
    detected_env = list(profile.get("env_var_names") or [])

    if norm == "vercel":
        cfg: dict[str, Any] = {
            "$schema": "https://openapi.vercel.sh/vercel.json",
            "buildCommand": build_cmd or None,
            "installCommand": install_cmd or None,
            "outputDirectory": output_dir if framework not in {"nextjs"} else None,
            "framework": "nextjs" if framework == "nextjs" else (
                "vite" if "vite" in framework else None
            ),
            "headers": [
                {
                    "source": "/(.*)",
                    "headers": [
                        {"key": "X-Content-Type-Options", "value": "nosniff"},
                        {"key": "X-Frame-Options", "value": "DENY"},
                        {"key": "Referrer-Policy", "value": "strict-origin-when-cross-origin"},
                    ],
                }
            ],
        }
        if framework in {"react-vite", "vue-vite", "vite", "react", "angular"}:
            cfg["rewrites"] = [{"source": "/(.*)", "destination": "/index.html"}]
        cleaned = {k: v for k, v in cfg.items() if v is not None}
        content = json.dumps(cleaned, indent=2) + "\n"
        filename = "vercel.json"
        env_vars = sorted(set(detected_env + (["VITE_API_BASE_URL"] if "vite" in framework else [])))

    elif norm == "netlify":
        publish = output_dir if output_dir else "."
        redirect_block = ""
        if framework in {"react-vite", "vue-vite", "vite", "react", "angular"}:
            redirect_block = (
                '\n[[redirects]]\n'
                '  from = "/*"\n'
                '  to = "/index.html"\n'
                '  status = 200\n'
            )
        content = (
            "[build]\n"
            f'  command = "{build_cmd or "echo No build command"}"\n'
            f'  publish = "{publish}"\n\n'
            "[[headers]]\n"
            '  for = "/*"\n'
            "  [headers.values]\n"
            '    X-Content-Type-Options = "nosniff"\n'
            '    X-Frame-Options = "DENY"\n'
            '    Referrer-Policy = "strict-origin-when-cross-origin"\n'
            f"{redirect_block}"
        )
        filename = "netlify.toml"
        env_vars = sorted(set(detected_env))

    elif norm == "render":
        is_static = app.get("app_type") in {"frontend_spa", "static_site"}
        service: dict[str, Any] = {
            "type": "web",
            "name": name,
            "runtime": "static" if is_static else "docker",
            "plan": "starter",
            "region": "oregon",
            "healthCheckPath": health_path if not is_static else None,
            "buildCommand": build_cmd or install_cmd or None,
            "staticPublishPath": output_dir if is_static else None,
            "startCommand": None if is_static else (start_cmd or None),
            "envVars": [
                {"key": var, "sync": False} for var in sorted(set(detected_env or ["APP_ENV"]))
            ],
        }
        service = {k: v for k, v in service.items() if v is not None}
        render_obj = {"services": [service]}
        content = _emit_yaml(render_obj)
        filename = "render.yaml"
        env_vars = sorted(set(detected_env or ["APP_ENV"]))

    elif norm == "railway":
        railway_obj: dict[str, Any] = {
            "$schema": "https://railway.app/railway.schema.json",
            "build": {
                "builder": "DOCKERFILE",
                "buildCommand": build_cmd or None,
            },
            "deploy": {
                "startCommand": start_cmd or None,
                "healthcheckPath": health_path,
                "healthcheckTimeout": 60,
                "restartPolicyType": "ON_FAILURE",
                "restartPolicyMaxRetries": 5,
            },
        }
        railway_obj["build"] = {k: v for k, v in railway_obj["build"].items() if v is not None}
        railway_obj["deploy"] = {k: v for k, v in railway_obj["deploy"].items() if v is not None}
        content = json.dumps(railway_obj, indent=2) + "\n"
        filename = "railway.json"
        env_vars = sorted(set(detected_env))

    elif norm == "fly.io":
        content = (
            f'app = "{name}"\n'
            'primary_region = "iad"\n\n'
            "[build]\n"
            '  dockerfile = "Dockerfile"\n\n'
            "[env]\n"
            f'  APP_ENV = "{environment}"\n'
            f'  PORT = "{port}"\n\n'
            "[http_service]\n"
            f"  internal_port = {port}\n"
            "  force_https = true\n"
            "  auto_stop_machines = true\n"
            "  auto_start_machines = true\n"
            "  min_machines_running = 1\n\n"
            "  [[http_service.checks]]\n"
            '    interval = "30s"\n'
            '    timeout = "5s"\n'
            '    method = "GET"\n'
            f'    path = "{health_path}"\n'
        )
        filename = "fly.toml"
        env_vars = sorted(set(detected_env + ["FLY_API_TOKEN"]))

    elif norm == "postgresql":
        content = (
            "# PostgreSQL configuration template (replace placeholders via secret manager)\n"
            "POSTGRES_HOST=<your-postgres-host>\n"
            "POSTGRES_PORT=5432\n"
            f"POSTGRES_DB={name.replace('-', '_')}\n"
            "POSTGRES_USER=<your-postgres-user>\n"
            "POSTGRES_PASSWORD=<set-via-secret-manager>\n"
            "DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<db>?sslmode=require\n"
            "DB_POOL_SIZE=10\n"
            "DB_MAX_OVERFLOW=20\n"
        )
        filename = "postgresql.env.template"
        env_vars = ["DATABASE_URL", "POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"]

    elif norm == "neon":
        neon_obj = {
            "provider": "neon",
            "environment": environment,
            "postgres_version": "16",
            "sslmode": "require",
            "pooling_enabled": True,
            "env_vars": {
                "DATABASE_URL": "postgresql://<user>:<password>@<endpoint>-pooler.<region>.aws.neon.tech/<db>?sslmode=require",
                "DIRECT_URL": "postgresql://<user>:<password>@<endpoint>.<region>.aws.neon.tech/<db>?sslmode=require",
            },
            "notes": [
                "Use DATABASE_URL (pooled) for serverless/app traffic.",
                "Use DIRECT_URL (unpooled) for Alembic/Prisma schema migrations.",
            ],
        }
        content = json.dumps(neon_obj, indent=2) + "\n"
        filename = "neon.config.json"
        env_vars = ["DATABASE_URL", "DIRECT_URL", "NEON_API_KEY"]

    elif norm == "supabase":
        site_url = api_url or "https://<your-frontend-domain>"
        content = (
            f'project_id = "{name}"\n\n'
            "[api]\n"
            "enabled = true\n"
            "port = 54321\n"
            'schemas = ["public", "storage"]\n\n'
            "[db]\n"
            "port = 54322\n"
            "major_version = 15\n\n"
            "[auth]\n"
            "enabled = true\n"
            f'site_url = "{site_url}"\n'
            f'additional_redirect_urls = ["{site_url}/auth/callback"]\n'
            "jwt_expiry = 3600\n"
            "enable_signup = true\n"
        )
        filename = "supabase/config.toml"
        env_vars = [
            "SUPABASE_URL",
            "SUPABASE_ANON_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
            "DATABASE_URL",
        ]

    else:
        raise ValueError(
            f"Unsupported provider '{provider}'. Supported: {', '.join(SUPPORTED_PROVIDERS)}."
        )

    validation = validate_provider_config(norm, content, environment=environment)
    return _build_base_result(norm, filename, content, validation, env_vars=env_vars)


def validate_provider_config(
    provider: str,
    content: str,
    *,
    environment: str = "production",
) -> dict[str, Any]:
    """Validate provider-specific configuration structure and security hygiene."""
    norm = normalize_provider_name(provider)
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []

    if not content or not content.strip():
        return {
            "valid": False,
            "provider": norm,
            "errors": ["Configuration content is empty."],
            "warnings": [],
            "security_findings": [],
        }

    if _HARDCODED_SECRET_RE.search(content):
        security_findings.append("Potential hardcoded secret or database credential detected.")

    if norm in {"vercel", "railway", "neon"}:
        try:
            data = json.loads(content)
            if not isinstance(data, dict):
                errors.append("JSON configuration must be an object.")
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid JSON syntax: {exc}")
            data = {}

        if norm == "vercel" and data:
            if "headers" not in data:
                warnings.append("Missing security headers configuration in vercel.json.")
        elif norm == "railway" and data:
            deploy = data.get("deploy") if isinstance(data.get("deploy"), dict) else {}
            if not deploy.get("healthcheckPath"):
                warnings.append("Missing deploy.healthcheckPath in railway.json.")
        elif norm == "neon" and data:
            if data.get("sslmode") != "require":
                security_findings.append("Neon connections must enforce sslmode=require.")
            env_vars = data.get("env_vars") if isinstance(data.get("env_vars"), dict) else {}
            for key in ("DATABASE_URL", "DIRECT_URL"):
                url = str(env_vars.get(key) or "")
                if url and "sslmode=require" not in url:
                    security_findings.append(f"Neon {key} must include sslmode=require.")

    elif norm == "netlify":
        if "[build]" not in content:
            errors.append("netlify.toml must define a [build] section.")
        if "publish =" not in content:
            warnings.append("netlify.toml [build] should specify a publish directory.")

    elif norm == "render":
        if "services:" not in content:
            errors.append("render.yaml must define a top-level 'services:' list.")
        if "healthCheckPath" not in content:
            warnings.append("Consider defining healthCheckPath in render.yaml.")

    elif norm == "fly.io":
        if not re.search(r'(?m)^app\s*=\s*"[^"]+"', content):
            errors.append("fly.toml must define an app name.")
        if "[http_service]" in content and "force_https = true" not in content and environment == "production":
            security_findings.append("fly.toml should set force_https = true in production.")
        if "checks" not in content:
            warnings.append("fly.toml is missing HTTP health check configuration.")

    elif norm == "postgresql":
        if "DATABASE_URL=" not in content:
            errors.append("PostgreSQL config must declare DATABASE_URL.")
        if environment in {"production", "prod"} and "sslmode=require" not in content:
            security_findings.append("Production PostgreSQL connections should enforce sslmode=require.")

    elif norm == "supabase":
        if "project_id" not in content:
            errors.append("supabase/config.toml must specify project_id.")
        if "[auth]" in content and "site_url" not in content:
            warnings.append("Supabase [auth] section should define site_url.")
        if "service_role" in content.lower() and re.search(r"eyJ[A-Za-z0-9_-]{20,}", content):
            security_findings.append("Hardcoded Supabase JWT/service_role key detected.")

    else:
        errors.append(f"Unsupported provider '{provider}'.")

    return {
        "valid": not errors and not security_findings,
        "provider": norm,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
    }
