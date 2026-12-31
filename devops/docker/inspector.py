"""Docker configuration inspection, generation, and validation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - optional fallback for minimal environments
    yaml = None

from shared.enums import DeploymentStatus, EvidenceStatus

_SECRET_ENV_KEY_RE = re.compile(
    r"^(?:SECRET|PASSWORD|PASSWD|TOKEN|API_KEY|APIKEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL|DATABASE_URL)$"
    r"|(?:_SECRET|_PASSWORD|_TOKEN|_API_KEY|_PRIVATE_KEY)$",
    re.IGNORECASE,
)
_HARDCODED_SECRET_RE = re.compile(
    r"(?i)(sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z\-_]{20,})"
)
_SHELL_PIPE_RE = re.compile(r"(?i)(curl|wget)\s+.*\|\s*(sh|bash|zsh)")


def inspect_docker_setup(project_path: Path) -> dict[str, Any]:
    if not project_path.exists():
        return {"dockerfiles": [], "compose_files": []}
    dockerfiles = [
        p.relative_to(project_path).as_posix()
        for p in project_path.rglob("Dockerfile*")
        if p.is_file()
    ]
    compose_files = [
        p.relative_to(project_path).as_posix()
        for p in project_path.rglob("*compose*.y*ml")
        if p.is_file()
    ]
    return {
        "dockerfiles": sorted(dockerfiles),
        "compose_files": sorted(compose_files),
    }


def _select_primary_app(profile: dict[str, Any], target_framework: str | None = None) -> dict[str, Any]:
    apps = profile.get("applications") or []
    if target_framework:
        for app in apps:
            if app.get("framework", "").lower() == target_framework.lower():
                return app
    if apps:
        return apps[0]
    return {
        "name": profile.get("project_name", "app"),
        "framework": profile.get("primary_framework", "python"),
        "language": "python",
        "runtime_version": "3.12",
        "port": 8000,
        "install_command": "pip install --no-cache-dir -r requirements.txt",
        "build_command": "",
        "start_command": "uvicorn app.main:app --host 0.0.0.0 --port 8000",
        "health_path": "/health",
        "output_dir": "dist",
        "path": ".",
    }


def _split_cmd_json(command: str) -> str:
    tokens = [tok for tok in command.strip().split() if tok]
    if not tokens:
        return '["sh", "-c", "echo No start command configured"]'
    quoted = ", ".join(f'"{t}"' for t in tokens)
    return f"[{quoted}]"


def generate_dockerfile(profile: dict[str, Any], *, target_framework: str | None = None) -> dict[str, Any]:
    """Generate a hardened multi-stage Dockerfile tailored to the detected framework."""
    app = _select_primary_app(profile, target_framework=target_framework)
    framework = str(app.get("framework", "python")).lower()
    language = str(app.get("language", "python")).lower()
    version = str(app.get("runtime_version", "3.12"))
    port = int(app.get("port") or 8000)
    health_path = str(app.get("health_path") or "/health")
    start_cmd = str(app.get("start_command") or "")
    build_cmd = str(app.get("build_command") or "")
    install_cmd = str(app.get("install_command") or "")
    output_dir = str(app.get("output_dir") or "dist")

    if language == "python" or framework in {"fastapi", "django", "flask", "streamlit", "python"}:
        py_ver = version if re.match(r"^\d+\.\d+", version) else "3.12"
        dockerfile = f"""# syntax=docker/dockerfile:1
FROM python:{py_ver}-slim AS builder
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt* pyproject.toml* ./
RUN if [ -f requirements.txt ]; then pip install --no-cache-dir -r requirements.txt; \\
    elif [ -f pyproject.toml ]; then pip install --no-cache-dir .; fi

FROM python:{py_ver}-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1 \\
    PATH="/opt/venv/bin:$PATH"
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
COPY --from=builder /opt/venv /opt/venv
COPY . .
RUN chown -R appuser:appgroup /app
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \\
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:{port}{health_path}', timeout=3)" || exit 1
CMD {_split_cmd_json(start_cmd or 'python app.py')}
"""
    elif framework in {"react-vite", "vue-vite", "vite", "react", "angular", "static"}:
        if framework == "static":
            dockerfile = f"""# syntax=docker/dockerfile:1
FROM nginx:1.27-alpine AS runtime
COPY . /usr/share/nginx/html
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \\
    CMD wget -qO- http://127.0.0.1:{port}/ >/dev/null 2>&1 || exit 1
CMD ["nginx", "-g", "daemon off;"]
"""
        else:
            node_ver = version if re.match(r"^\d+", version) else "20"
            dockerfile = f"""# syntax=docker/dockerfile:1
FROM node:{node_ver}-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN {install_cmd or 'npm ci'}
COPY . .
RUN {build_cmd or 'npm run build'}

FROM nginx:1.27-alpine AS runtime
COPY --from=builder /app/{output_dir} /usr/share/nginx/html
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \\
    CMD wget -qO- http://127.0.0.1:{port}/ >/dev/null 2>&1 || exit 1
CMD ["nginx", "-g", "daemon off;"]
"""
    elif framework in {"nextjs", "nuxt", "nestjs", "express", "node"}:
        node_ver = version if re.match(r"^\d+", version) else "20"
        build_step = f"RUN {build_cmd}\n" if build_cmd else ""
        dockerfile = f"""# syntax=docker/dockerfile:1
FROM node:{node_ver}-alpine AS builder
WORKDIR /app
COPY package*.json ./
RUN {install_cmd or 'npm ci'}
COPY . .
{build_step}
FROM node:{node_ver}-alpine AS runtime
WORKDIR /app
ENV NODE_ENV=production
RUN addgroup -S appgroup && adduser -S appuser -G appgroup
COPY --from=builder --chown=appuser:appgroup /app ./
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \\
    CMD wget -qO- http://127.0.0.1:{port}{health_path} >/dev/null 2>&1 || exit 1
CMD {_split_cmd_json(start_cmd or 'node index.js')}
"""
    elif language == "java" or framework in {"spring-boot", "java"}:
        java_ver = version if re.match(r"^\d+", str(version or "")) else "21"
        is_gradle = str(app.get("package_manager") or "").lower() == "gradle"
        if is_gradle:
            dockerfile = f"""# syntax=docker/dockerfile:1
FROM eclipse-temurin:{java_ver}-jdk-alpine AS builder
WORKDIR /src
COPY gradlew* build.gradle* settings.gradle* ./
COPY gradle* ./gradle
COPY src ./src
RUN ./gradlew --no-daemon bootJar -x test || gradle --no-daemon bootJar -x test

FROM eclipse-temurin:{java_ver}-jre-alpine AS runtime
WORKDIR /app
RUN addgroup -S appgroup && adduser -S appuser -G appgroup
COPY --from=builder /src/build/libs/*.jar /app/app.jar
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \\
    CMD wget -qO- http://127.0.0.1:{port}{health_path} >/dev/null 2>&1 || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
"""
        else:
            dockerfile = f"""# syntax=docker/dockerfile:1
FROM maven:3.9-eclipse-temurin-{java_ver}-alpine AS builder
WORKDIR /src
COPY pom.xml ./
RUN mvn -B dependency:go-offline
COPY src ./src
RUN mvn -B package -DskipTests

FROM eclipse-temurin:{java_ver}-jre-alpine AS runtime
WORKDIR /app
RUN addgroup -S appgroup && adduser -S appuser -G appgroup
COPY --from=builder /src/target/*.jar /app/app.jar
USER appuser
EXPOSE {port}
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \\
    CMD wget -qO- http://127.0.0.1:{port}{health_path} >/dev/null 2>&1 || exit 1
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
"""
    elif language == "go":
        go_ver = version if re.match(r"^\d+\.\d+", version) else "1.23"
        dockerfile = f"""# syntax=docker/dockerfile:1
FROM golang:{go_ver}-alpine AS builder
WORKDIR /src
COPY go.mod go.sum* ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -o /out/server .

FROM gcr.io/distroless/static-debian12:nonroot AS runtime
COPY --from=builder /out/server /server
USER nonroot:nonroot
EXPOSE {port}
ENTRYPOINT ["/server"]
"""
    elif language == "rust":
        dockerfile = f"""# syntax=docker/dockerfile:1
FROM rust:1.82-slim AS builder
WORKDIR /src
COPY Cargo.toml Cargo.lock* ./
COPY src ./src
RUN cargo build --release

FROM debian:bookworm-slim AS runtime
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
COPY --from=builder /src/target/release/app /usr/local/bin/app
USER appuser
EXPOSE {port}
CMD ["/usr/local/bin/app"]
"""
    else:
        dockerfile = f"""# syntax=docker/dockerfile:1
FROM python:3.12-slim AS runtime
WORKDIR /app
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser
COPY . .
USER appuser
EXPOSE {port}
CMD ["python", "app.py"]
"""

    validation = validate_dockerfile(dockerfile)
    return {
        "filename": "Dockerfile",
        "framework": framework,
        "content": dockerfile,
        "validation": validation,
        "existing_file_detected": "Dockerfile" in (profile.get("docker_files") or []),
        "overwrite_requires_approval": "Dockerfile" in (profile.get("docker_files") or []),
        "deployment_status": DeploymentStatus.PREPARED.value,
        "evidence_status": EvidenceStatus.CONFIGURATION_CONFIRMED.value,
        "deployed": False,
        "note": "Dockerfile generated as preview only; no existing files overwritten and no image built or deployed.",
    }


def validate_dockerfile(content: str) -> dict[str, Any]:
    """Validate Dockerfile syntax, security posture, and production best practices."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []

    lines = content.splitlines()
    non_comment = [
        line.strip()
        for line in lines
        if line.strip() and not line.strip().startswith("#")
    ]
    if not non_comment:
        return {
            "valid": False,
            "errors": ["Dockerfile is empty."],
            "warnings": [],
            "security_findings": [],
            "stages": 0,
        }

    from_lines = [line for line in non_comment if line.upper().startswith("FROM ")]
    if not from_lines:
        errors.append("Dockerfile must contain at least one FROM instruction.")

    has_user = any(line.upper().startswith("USER ") for line in non_comment)
    has_healthcheck = any(line.upper().startswith("HEALTHCHECK ") for line in non_comment)
    has_cmd = any(
        line.upper().startswith(("CMD ", "ENTRYPOINT ")) for line in non_comment
    )
    has_expose = False
    is_nginx = any("nginx" in line.lower() for line in from_lines)

    for idx, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        upper = stripped.upper()

        if _HARDCODED_SECRET_RE.search(stripped):
            security_findings.append(
                f"Line {idx}: Potential hardcoded credential detected in Dockerfile."
            )

        if upper.startswith("FROM "):
            image = stripped.split()[1] if len(stripped.split()) > 1 else ""
            if image.endswith(":latest") or (":" not in image and image != "scratch" and "@" not in image):
                warnings.append(
                    f"Line {idx}: Base image '{image}' should be pinned to a specific version or digest."
                )

        if upper.startswith("EXPOSE "):
            has_expose = True
            for tok in stripped.split()[1:]:
                port_part = tok.split("/", 1)[0]
                if not port_part.isdigit() or not (1 <= int(port_part) <= 65535):
                    errors.append(f"Line {idx}: Invalid EXPOSE port '{tok}'.")

        if upper.startswith("ENV "):
            body = stripped[4:].strip()
            for match in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*[= ]\s*([^\s]+)", body):
                key, val = match.group(1), match.group(2).strip("'\"")
                if _SECRET_ENV_KEY_RE.search(key) and val and not val.startswith("$"):
                    security_findings.append(
                        f"Line {idx}: Sensitive ENV key '{key}' appears hardcoded."
                    )

        if upper.startswith("ADD ") and ("http://" in stripped.lower() or "https://" in stripped.lower()):
            security_findings.append(
                f"Line {idx}: Avoid ADD with remote URLs; use curl/wget with checksum verification."
            )

        if upper.startswith("RUN ") and _SHELL_PIPE_RE.search(stripped):
            security_findings.append(
                f"Line {idx}: Piping remote download directly into a shell is unsafe."
            )

        if upper.startswith("USER ") and stripped.split()[1].lower() in {"root", "0"}:
            security_findings.append(
                f"Line {idx}: Container explicitly switches to root user."
            )

    if not has_cmd:
        warnings.append("No CMD or ENTRYPOINT instruction found.")
    if not has_expose:
        warnings.append("No EXPOSE instruction found.")
    if not has_user and not is_nginx:
        warnings.append("Container runs as root; consider adding a non-root USER.")
    if not has_healthcheck:
        warnings.append("No HEALTHCHECK instruction defined.")

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "stages": len(from_lines),
        "has_healthcheck": has_healthcheck,
        "has_non_root_user": has_user,
    }


def _emit_yaml(data: Any, indent: int = 0) -> str:
    """Emit clean YAML using PyYAML when installed, or a deterministic stdlib fallback."""
    if yaml is not None:
        return yaml.safe_dump(data, sort_keys=False, default_flow_style=False)

    pad = " " * indent
    lines: list[str] = []
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                lines.append(f"{pad}{key}:")
                lines.append(_emit_yaml(value, indent + 2))
            elif isinstance(value, bool):
                lines.append(f"{pad}{key}: {'true' if value else 'false'}")
            elif value is None:
                lines.append(f"{pad}{key}: null")
            else:
                text = str(value)
                needs_quote = any(c in text for c in ":#{}[]&*!|>'\"%@`") or text.startswith(" ")
                rendered = f'"{text}"' if needs_quote else text
                lines.append(f"{pad}{key}: {rendered}")
    elif isinstance(data, list):
        for item in data:
            if isinstance(item, (dict, list)):
                lines.append(f"{pad}-")
                lines.append(_emit_yaml(item, indent + 2))
            else:
                text = str(item)
                needs_quote = any(c in text for c in ":#{}[]&*!|>'\"%@`")
                rendered = f'"{text}"' if needs_quote else text
                lines.append(f"{pad}- {rendered}")
    return "\n".join(lines) + ("\n" if indent == 0 else "")


def generate_docker_compose(
    profile: dict[str, Any],
    *,
    include_postgres: bool | None = None,
    include_redis: bool | None = None,
) -> dict[str, Any]:
    """Generate a validated docker-compose.yml using env placeholders (no hardcoded secrets)."""
    detected_services = set(profile.get("services") or [])
    use_pg = include_postgres if include_postgres is not None else "postgresql" in detected_services
    use_redis = include_redis if include_redis is not None else "redis" in detected_services

    apps = profile.get("applications") or [_select_primary_app(profile)]
    services: dict[str, Any] = {}
    volumes: dict[str, Any] = {}

    for idx, app in enumerate(apps):
        svc_name = "backend" if app.get("app_type") == "backend_api" else (
            "frontend" if app.get("app_type") in {"frontend_spa", "ssr_web", "static_site"} else f"app{idx + 1}"
        )
        if svc_name in services:
            svc_name = f"{svc_name}-{idx + 1}"
        port = int(app.get("port") or 8000)
        context = app.get("path") or "."
        service_def: dict[str, Any] = {
            "build": {
                "context": context if context != "." else ".",
                "dockerfile": "Dockerfile",
            },
            "ports": [f"{port}:{port}"],
            "restart": "unless-stopped",
            "environment": {},
        }
        deps: dict[str, Any] = {}
        if svc_name.startswith("backend"):
            if use_pg:
                service_def["environment"]["DATABASE_URL"] = (
                    "postgresql+psycopg://${POSTGRES_USER:-app}:${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB:-app}"
                )
                deps["postgres"] = {"condition": "service_healthy"}
            if use_redis:
                service_def["environment"]["REDIS_URL"] = "redis://redis:6379/0"
                deps["redis"] = {"condition": "service_healthy"}
        if deps:
            service_def["depends_on"] = deps
        if not service_def["environment"]:
            del service_def["environment"]
        services[svc_name] = service_def

    if use_pg:
        services["postgres"] = {
            "image": "postgres:16-alpine",
            "restart": "unless-stopped",
            "environment": {
                "POSTGRES_DB": "${POSTGRES_DB:-app}",
                "POSTGRES_USER": "${POSTGRES_USER:-app}",
                "POSTGRES_PASSWORD": "${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}",
            },
            "volumes": ["pg_data:/var/lib/postgresql/data"],
            "healthcheck": {
                "test": ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-app} -d ${POSTGRES_DB:-app}"],
                "interval": "10s",
                "timeout": "5s",
                "retries": 5,
            },
        }
        volumes["pg_data"] = {}

    if use_redis:
        services["redis"] = {
            "image": "redis:7-alpine",
            "restart": "unless-stopped",
            "healthcheck": {
                "test": ["CMD", "redis-cli", "ping"],
                "interval": "10s",
                "timeout": "5s",
                "retries": 5,
            },
        }

    compose_obj: dict[str, Any] = {"services": services}
    if volumes:
        compose_obj["volumes"] = volumes
    content = _emit_yaml(compose_obj)
    validation = validate_docker_compose(content)
    existing_compose = any("compose" in f.lower() for f in (profile.get("docker_files") or []))
    return {
        "filename": "docker-compose.yml",
        "content": content,
        "services": list(services.keys()),
        "validation": validation,
        "existing_file_detected": existing_compose,
        "overwrite_requires_approval": existing_compose,
        "deployment_status": DeploymentStatus.PREPARED.value,
        "evidence_status": EvidenceStatus.CONFIGURATION_CONFIRMED.value,
        "deployed": False,
        "note": "docker-compose.yml generated as preview only; no existing files overwritten and no containers launched.",
    }


def _fallback_parse_compose(content: str) -> tuple[bool, list[str], dict[str, Any]]:
    """Minimal structural fallback parser when PyYAML is not installed."""
    lines = content.splitlines()
    services: dict[str, dict[str, Any]] = {}
    in_services = False
    current_service: str | None = None
    for raw in lines:
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        stripped = raw.strip()
        if indent == 0:
            in_services = stripped == "services:"
            current_service = None
        elif in_services and indent == 2 and stripped.endswith(":"):
            current_service = stripped[:-1].strip()
            services[current_service] = {}
        elif in_services and current_service and ":" in stripped:
            k, _, v = stripped.partition(":")
            services[current_service][k.strip()] = v.strip()
    if not services:
        return False, ["Compose file must define a top-level 'services' mapping."], {}
    return True, [], {"services": services}


def validate_docker_compose(content: str) -> dict[str, Any]:
    """Validate Docker Compose YAML structure, dependencies, and security controls."""
    errors: list[str] = []
    warnings: list[str] = []
    security_findings: list[str] = []

    if not content or not content.strip():
        return {
            "valid": False,
            "errors": ["Docker Compose content is empty."],
            "warnings": [],
            "security_findings": [],
            "services": [],
        }

    if _HARDCODED_SECRET_RE.search(content):
        security_findings.append("Potential hardcoded credential detected in Compose file.")
    if "docker.sock" in content:
        security_findings.append("Mounting docker.sock grants container root-equivalent host access.")
    if re.search(r"(?m)^\s*privileged\s*:\s*true\b", content):
        security_findings.append("Container uses privileged: true, weakening isolation.")
    if re.search(r"(?m)^\s*network_mode\s*:\s*['\"]?host['\"]?\b", content):
        security_findings.append("Container uses network_mode: host, bypassing network isolation.")

    if yaml is not None:
        try:
            parsed = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            return {
                "valid": False,
                "errors": [f"Invalid YAML syntax: {exc}"],
                "warnings": warnings,
                "security_findings": security_findings,
                "services": [],
            }
        if not isinstance(parsed, dict) or not isinstance(parsed.get("services"), dict):
            return {
                "valid": False,
                "errors": ["Compose file must define a top-level 'services' mapping."],
                "warnings": warnings,
                "security_findings": security_findings,
                "services": [],
            }
        services = parsed["services"]
        service_names = set(services.keys())
        for name, cfg in services.items():
            if not isinstance(cfg, dict):
                errors.append(f"Service '{name}' must be a mapping.")
                continue
            image = cfg.get("image")
            if isinstance(image, str) and (image.endswith(":latest") or ":" not in image):
                warnings.append(f"Service '{name}' uses unpinned image '{image}'.")
            if "healthcheck" not in cfg and name in {"postgres", "redis", "db", "database"}:
                warnings.append(f"Service '{name}' is missing a healthcheck.")
            if "restart" not in cfg:
                warnings.append(f"Service '{name}' has no restart policy.")
            deps = cfg.get("depends_on")
            if isinstance(deps, list):
                for dep in deps:
                    if dep not in service_names:
                        errors.append(f"Service '{name}' depends_on unknown service '{dep}'.")
            elif isinstance(deps, dict):
                for dep in deps:
                    if dep not in service_names:
                        errors.append(f"Service '{name}' depends_on unknown service '{dep}'.")
            env = cfg.get("environment")
            if isinstance(env, dict):
                for k, v in env.items():
                    if _SECRET_ENV_KEY_RE.search(str(k)) and isinstance(v, str) and v and "${" not in v:
                        security_findings.append(
                            f"Service '{name}' hardcodes sensitive environment variable '{k}'."
                        )
            elif isinstance(env, list):
                for item in env:
                    if isinstance(item, str) and "=" in item:
                        k, _, v = item.partition("=")
                        if _SECRET_ENV_KEY_RE.search(k.strip()) and v.strip() and "${" not in v:
                            security_findings.append(
                                f"Service '{name}' hardcodes sensitive environment variable '{k.strip()}'."
                            )
            ports = cfg.get("ports")
            if isinstance(ports, list):
                for p in ports:
                    if not isinstance(p, (str, int)):
                        errors.append(f"Service '{name}' has invalid port entry: {p}")
    else:
        ok, parse_errors, parsed = _fallback_parse_compose(content)
        errors.extend(parse_errors)
        service_names = set((parsed.get("services") or {}).keys()) if ok else set()

    return {
        "valid": not errors and not security_findings,
        "errors": errors,
        "warnings": warnings,
        "security_findings": security_findings,
        "services": sorted(service_names),
    }
