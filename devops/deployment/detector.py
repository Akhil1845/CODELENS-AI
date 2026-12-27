"""Deployment-focused application type, framework, runtime, and database detection."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from shared.enums import EvidenceStatus

_SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".next",
        "storage",
    }
)
_ENV_VAR_RE = re.compile(r"^([A-Z][A-Z0-9_]{1,63})\s*=")


def _safe_read_text(path: Path, max_bytes: int = 200_000) -> str:
    try:
        data = path.read_bytes()[:max_bytes]
        return data.decode("utf-8", errors="ignore")
    except OSError:
        return ""


def _safe_read_json(path: Path) -> dict[str, Any]:
    raw = _safe_read_text(path)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_env_var_names(project_path: Path) -> list[str]:
    names: set[str] = set()
    for candidate in (".env.example", ".env.sample", ".env.template"):
        env_file = project_path / candidate
        if env_file.is_file():
            for line in _safe_read_text(env_file).splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                match = _ENV_VAR_RE.match(stripped)
                if match:
                    names.add(match.group(1))
    return sorted(names)


def _detect_python_version(project_path: Path, pyproject_text: str) -> str:
    version_file = project_path / ".python-version"
    if version_file.is_file():
        raw = _safe_read_text(version_file).strip()
        if re.match(r"^\d+\.\d+", raw):
            return raw.split()[0]
    match = re.search(r'requires-python\s*=\s*["\']>=?\s*(\d+\.\d+)', pyproject_text)
    if match:
        return match.group(1)
    return "3.12"


def _detect_node_version(project_path: Path, package_json: dict[str, Any]) -> str:
    nvmrc = project_path / ".nvmrc"
    if nvmrc.is_file():
        raw = _safe_read_text(nvmrc).strip().lstrip("v")
        if re.match(r"^\d+", raw):
            return raw.split(".")[0]
    engines = package_json.get("engines")
    if isinstance(engines, dict) and isinstance(engines.get("node"), str):
        match = re.search(r"(\d+)", engines["node"])
        if match:
            return match.group(1)
    return "20"


def _detect_node_package_manager(root: Path) -> str:
    if (root / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (root / "yarn.lock").is_file():
        return "yarn"
    if (root / "bun.lockb").is_file() or (root / "bun.lock").is_file():
        return "bun"
    return "npm"


def _find_manifest_dir(project_path: Path, filename: str) -> Path | None:
    direct = project_path / filename
    if direct.is_file():
        return project_path
    for child in sorted(project_path.iterdir()):
        if child.is_dir() and child.name not in _SKIP_DIRS:
            if (child / filename).is_file():
                return child
    return None


def _detect_python_entrypoint(py_dir: Path, framework: str) -> str:
    if framework == "django":
        return "manage.py"
    candidates = [
        "app/main.py",
        "backend/app/main.py",
        "src/main.py",
        "main.py",
        "app.py",
        "wsgi.py",
        "asgi.py",
    ]
    for rel in candidates:
        candidate = py_dir / rel
        if candidate.is_file():
            return rel
    return "app/main.py" if framework == "fastapi" else "app.py"


def _detect_python_app(project_path: Path) -> dict[str, Any] | None:
    py_dir = None
    for marker in ("pyproject.toml", "requirements.txt", "Pipfile", "manage.py"):
        py_dir = _find_manifest_dir(project_path, marker)
        if py_dir is not None:
            break
    if py_dir is None:
        return None

    evidence: list[str] = []
    combined_deps = ""
    pyproject_text = ""
    for fname in ("pyproject.toml", "requirements.txt", "Pipfile"):
        fpath = py_dir / fname
        if fpath.is_file():
            rel = fpath.relative_to(project_path).as_posix()
            evidence.append(rel)
            text = _safe_read_text(fpath)
            combined_deps += "\n" + text.lower()
            if fname == "pyproject.toml":
                pyproject_text = text

    if (py_dir / "manage.py").is_file():
        evidence.append((py_dir / "manage.py").relative_to(project_path).as_posix())

    framework = "python"
    port = 8000
    health_path = "/health"
    start_command = "python app.py"
    if "fastapi" in combined_deps:
        framework = "fastapi"
        entry = _detect_python_entrypoint(py_dir, framework)
        module = entry[:-3].replace("/", ".") if entry.endswith(".py") else "app.main"
        start_command = f"uvicorn {module}:app --host 0.0.0.0 --port 8000"
        health_path = "/api/v1/health"
    elif "django" in combined_deps or (py_dir / "manage.py").is_file():
        framework = "django"
        start_command = "gunicorn config.wsgi:application --bind 0.0.0.0:8000"
    elif "flask" in combined_deps:
        framework = "flask"
        entry = _detect_python_entrypoint(py_dir, framework)
        module = entry[:-3].replace("/", ".") if entry.endswith(".py") else "app"
        start_command = f"gunicorn {module}:app --bind 0.0.0.0:8000"
    elif "streamlit" in combined_deps:
        framework = "streamlit"
        port = 8501
        start_command = "streamlit run app.py --server.port 8501 --server.address 0.0.0.0"

    install_command = (
        "pip install --no-cache-dir -r requirements.txt"
        if (py_dir / "requirements.txt").is_file()
        else "pip install --no-cache-dir ."
    )
    rel_dir = py_dir.relative_to(project_path).as_posix()
    return {
        "name": py_dir.name if rel_dir != "." else project_path.name,
        "path": rel_dir,
        "app_type": "backend_api" if framework in {"fastapi", "django", "flask"} else "python_app",
        "language": "python",
        "framework": framework,
        "runtime_version": _detect_python_version(py_dir, pyproject_text),
        "package_manager": "poetry"
        if (py_dir / "poetry.lock").is_file()
        else "uv"
        if (py_dir / "uv.lock").is_file()
        else "pip",
        "install_command": install_command,
        "build_command": "",
        "start_command": start_command,
        "port": port,
        "health_path": health_path,
        "output_dir": None,
        "evidence_files": sorted(set(evidence)),
        "dependencies_text": combined_deps,
    }


def _detect_node_app(project_path: Path) -> dict[str, Any] | None:
    node_dir = _find_manifest_dir(project_path, "package.json")
    if node_dir is None:
        return None
    pkg_path = node_dir / "package.json"
    pkg = _safe_read_json(pkg_path)
    if not pkg:
        return None

    deps: dict[str, Any] = {}
    for section in ("dependencies", "devDependencies"):
        sec = pkg.get(section)
        if isinstance(sec, dict):
            deps.update(sec)
    dep_names = {k.lower() for k in deps}
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    pm = _detect_node_package_manager(node_dir)

    install_cmd = {
        "pnpm": "pnpm install --frozen-lockfile",
        "yarn": "yarn install --frozen-lockfile",
        "bun": "bun install --frozen-lockfile",
        "npm": "npm ci" if (node_dir / "package-lock.json").is_file() else "npm install",
    }[pm]
    run_prefix = f"{pm} run" if pm != "npm" else "npm run"

    framework = "node"
    app_type = "backend_api"
    port = 3000
    output_dir: str | None = None
    health_path = "/"
    start_cmd = str(scripts.get("start") or f"{run_prefix} start")
    build_cmd = f"{run_prefix} build" if "build" in scripts else ""

    if "next" in dep_names:
        framework = "nextjs"
        app_type = "ssr_web"
        output_dir = ".next"
        start_cmd = f"{run_prefix} start"
    elif "nuxt" in dep_names:
        framework = "nuxt"
        app_type = "ssr_web"
        output_dir = ".output"
    elif "@nestjs/core" in dep_names:
        framework = "nestjs"
        app_type = "backend_api"
        output_dir = "dist"
        health_path = "/health"
        start_cmd = "node dist/main.js"
    elif "express" in dep_names:
        framework = "express"
        app_type = "backend_api"
        health_path = "/health"
        start_cmd = f"{run_prefix} start" if "start" in scripts else "node index.js"
    elif "vite" in dep_names and "react" in dep_names:
        framework = "react-vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
        start_cmd = f"{run_prefix} preview -- --host 0.0.0.0 --port 4173"
    elif "vite" in dep_names and "vue" in dep_names:
        framework = "vue-vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
    elif "vite" in dep_names:
        framework = "vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
    elif "@angular/core" in dep_names:
        framework = "angular"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
    elif "react-scripts" in dep_names or "react" in dep_names:
        framework = "react"
        app_type = "frontend_spa"
        port = 80
        output_dir = "build"

    rel_dir = node_dir.relative_to(project_path).as_posix()
    return {
        "name": str(pkg.get("name") or node_dir.name),
        "path": rel_dir,
        "app_type": app_type,
        "language": "typescript" if "typescript" in dep_names else "javascript",
        "framework": framework,
        "runtime_version": _detect_node_version(node_dir, pkg),
        "package_manager": pm,
        "install_command": install_cmd,
        "build_command": build_cmd,
        "start_command": start_cmd,
        "port": port,
        "health_path": health_path,
        "output_dir": output_dir,
        "evidence_files": [pkg_path.relative_to(project_path).as_posix()],
        "dependencies_text": "\n".join(sorted(dep_names)),
    }


def _detect_other_app(project_path: Path) -> dict[str, Any] | None:
    if (project_path / "go.mod").is_file():
        return {
            "name": project_path.name,
            "path": ".",
            "app_type": "backend_api",
            "language": "go",
            "framework": "go",
            "runtime_version": "1.23",
            "package_manager": "go",
            "install_command": "go mod download",
            "build_command": "CGO_ENABLED=0 go build -o server .",
            "start_command": "./server",
            "port": 8080,
            "health_path": "/health",
            "output_dir": None,
            "evidence_files": ["go.mod"],
            "dependencies_text": _safe_read_text(project_path / "go.mod").lower(),
        }
    if (project_path / "Cargo.toml").is_file():
        return {
            "name": project_path.name,
            "path": ".",
            "app_type": "backend_api",
            "language": "rust",
            "framework": "rust",
            "runtime_version": "1.82",
            "package_manager": "cargo",
            "install_command": "cargo fetch",
            "build_command": "cargo build --release",
            "start_command": "./target/release/app",
            "port": 8080,
            "health_path": "/health",
            "output_dir": "target/release",
            "evidence_files": ["Cargo.toml"],
            "dependencies_text": _safe_read_text(project_path / "Cargo.toml").lower(),
        }
    if (project_path / "index.html").is_file():
        return {
            "name": project_path.name,
            "path": ".",
            "app_type": "static_site",
            "language": "html",
            "framework": "static",
            "runtime_version": "nginx-alpine",
            "package_manager": "none",
            "install_command": "",
            "build_command": "",
            "start_command": "nginx -g 'daemon off;'",
            "port": 80,
            "health_path": "/",
            "output_dir": ".",
            "evidence_files": ["index.html"],
            "dependencies_text": "",
        }
    return None


def _detect_services(project_path: Path, deps_text: str, env_vars: list[str]) -> list[str]:
    services: set[str] = set()
    env_joined = " ".join(env_vars).lower()
    combined = f"{deps_text}\n{env_joined}"
    if any(k in combined for k in ("psycopg", "asyncpg", "postgres", "pg", "prisma", "database_url")):
        services.add("postgresql")
    if "neon" in combined or "@neondatabase/serverless" in combined:
        services.add("neon")
    if "supabase" in combined or (project_path / "supabase").is_dir():
        services.add("supabase")
    if "redis" in combined or "ioredis" in combined or "celery" in combined:
        services.add("redis")
    if "chromadb" in combined or "chroma" in combined:
        services.add("chromadb")
    return sorted(services)


def detect_application(project_path: Path | str) -> dict[str, Any]:
    """Inspect project manifests and layout to build a deployment-ready app profile."""
    root = Path(project_path).resolve()
    if not root.exists() or not root.is_dir():
        return {
            "detected": False,
            "app_type": "unknown",
            "primary_framework": "unknown",
            "applications": [],
            "services": [],
            "env_var_names": [],
            "evidence_files": [],
            "evidence_status": EvidenceStatus.NOT_DETECTED.value,
            "reason": f"Project path does not exist or is not a directory: {root.name}",
        }

    apps: list[dict[str, Any]] = []
    deps_blob_parts: list[str] = []
    for detector in (_detect_python_app, _detect_node_app, _detect_other_app):
        found = detector(root)
        if found:
            deps_blob_parts.append(found.pop("dependencies_text", ""))
            apps.append(found)

    env_vars = _extract_env_var_names(root)
    services = _detect_services(root, "\n".join(deps_blob_parts), env_vars)
    evidence_files = sorted({ef for app in apps for ef in app["evidence_files"]})

    # Determine top-level architecture classification.
    if not apps:
        app_type = "unknown"
        primary_framework = "unknown"
        evidence_status = EvidenceStatus.NOT_DETECTED.value
    elif len(apps) > 1 and any(a["app_type"] == "backend_api" for a in apps) and any(
        a["app_type"] in {"frontend_spa", "ssr_web", "static_site"} for a in apps
    ):
        app_type = "fullstack"
        primary_framework = apps[0]["framework"]
        evidence_status = EvidenceStatus.SOURCE_CONFIRMED.value
    else:
        app_type = apps[0]["app_type"]
        primary_framework = apps[0]["framework"]
        evidence_status = EvidenceStatus.SOURCE_CONFIRMED.value

    recommended_providers: list[str] = []
    if app_type in {"frontend_spa", "static_site", "ssr_web"}:
        recommended_providers.extend(["vercel", "netlify"])
    if app_type in {"backend_api", "fullstack", "python_app"}:
        recommended_providers.extend(["render", "railway", "fly.io", "docker"])
    if "postgresql" in services:
        recommended_providers.extend(["postgresql", "neon", "supabase"])

    return {
        "detected": bool(apps),
        "project_name": root.name,
        "app_type": app_type,
        "primary_framework": primary_framework,
        "applications": apps,
        "services": services,
        "env_var_names": env_vars,
        "recommended_providers": list(dict.fromkeys(recommended_providers)),
        "evidence_files": evidence_files,
        "evidence_status": evidence_status,
        "deployed": False,
    }
