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
        "target",
        "storage",
    }
)
_ENV_VAR_RE = re.compile(r"^([A-Z][A-Z0-9_]{1,63})\s*=")


def _safe_read_text(path: Path, max_bytes: int = 200_000) -> str:
    try:
        return path.read_bytes()[:max_bytes].decode("utf-8", errors="ignore")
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


def _detect_python_version(project_path: Path, pyproject_text: str) -> tuple[str | None, float]:
    version_file = project_path / ".python-version"
    if version_file.is_file():
        raw = _safe_read_text(version_file).strip()
        if re.match(r"^\d+\.\d+", raw):
            return raw.split()[0], 0.95
    match = re.search(r'requires-python\s*=\s*["\']>=?\s*(\d+\.\d+)', pyproject_text)
    if match:
        return match.group(1), 0.9
    return None, 0.5


def _detect_node_version(project_path: Path, package_json: dict[str, Any]) -> tuple[str | None, float]:
    nvmrc = project_path / ".nvmrc"
    if nvmrc.is_file():
        raw = _safe_read_text(nvmrc).strip().lstrip("v")
        if re.match(r"^\d+", raw):
            return raw.split(".")[0], 0.95
    engines = package_json.get("engines")
    if isinstance(engines, dict) and isinstance(engines.get("node"), str):
        match = re.search(r"(\d+)", engines["node"])
        if match:
            return match.group(1), 0.9
    return None, 0.5


def _detect_java_version(build_text: str) -> tuple[str | None, float]:
    patterns = (
        r"<java\.version>\s*(\d+)",
        r"<maven\.compiler\.release>\s*(\d+)",
        r"JavaLanguageVersion\.of\((\d+)\)",
        r"sourceCompatibility\s*=\s*['\"]?(?:JavaVersion\.VERSION_)?(\d+)",
    )
    for pat in patterns:
        match = re.search(pat, build_text)
        if match:
            return match.group(1), 0.9
    return None, 0.5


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
        if child.is_dir() and child.name not in _SKIP_DIRS and (child / filename).is_file():
            return child
    return None


def _detect_python_entrypoint(py_dir: Path, framework: str) -> str | None:
    if framework == "django":
        return "manage.py" if (py_dir / "manage.py").is_file() else None
    candidates = (
        "app/main.py",
        "backend/app/main.py",
        "src/main.py",
        "main.py",
        "app.py",
        "wsgi.py",
        "asgi.py",
    )
    for rel in candidates:
        if (py_dir / rel).is_file():
            return rel
    return None


def _detect_python_app(project_path: Path) -> dict[str, Any] | None:
    py_dir = None
    for marker in ("pyproject.toml", "requirements.txt", "Pipfile", "manage.py"):
        py_dir = _find_manifest_dir(project_path, marker)
        if py_dir is not None:
            break
    if py_dir is None:
        return None

    evidence: list[str] = []
    warnings: list[str] = []
    combined_deps = ""
    pyproject_text = ""
    for fname in ("pyproject.toml", "requirements.txt", "Pipfile", "poetry.lock", "uv.lock"):
        fpath = py_dir / fname
        if fpath.is_file():
            evidence.append(fpath.relative_to(project_path).as_posix())
            if fname in {"pyproject.toml", "requirements.txt", "Pipfile"}:
                text = _safe_read_text(fpath)
                combined_deps += "\n" + text.lower()
                if fname == "pyproject.toml":
                    pyproject_text = text

    if (py_dir / "manage.py").is_file():
        evidence.append((py_dir / "manage.py").relative_to(project_path).as_posix())

    framework = "python"
    port = 8000
    health_path = "/health"
    start_command: str | None = None
    confidence = 0.75

    if "fastapi" in combined_deps:
        framework = "fastapi"
        confidence = 0.92
        entry = _detect_python_entrypoint(py_dir, framework)
        if entry:
            module = entry[:-3].replace("/", ".")
            start_command = f"uvicorn {module}:app --host 0.0.0.0 --port 8000"
        else:
            warnings.append("FastAPI entrypoint file could not be confirmed automatically.")
        health_path = "/api/v1/health"
    elif "django" in combined_deps or (py_dir / "manage.py").is_file():
        framework = "django"
        confidence = 0.92
        start_command = "gunicorn config.wsgi:application --bind 0.0.0.0:8000"
        warnings.append("Verify the exact Django WSGI module path before production deployment.")
    elif "flask" in combined_deps:
        framework = "flask"
        confidence = 0.9
        entry = _detect_python_entrypoint(py_dir, framework)
        if entry:
            module = entry[:-3].replace("/", ".")
            start_command = f"gunicorn {module}:app --bind 0.0.0.0:8000"
        else:
            warnings.append("Flask entrypoint file could not be confirmed automatically.")
    elif "streamlit" in combined_deps:
        framework = "streamlit"
        confidence = 0.9
        port = 8501
        if (py_dir / "app.py").is_file():
            start_command = "streamlit run app.py --server.port 8501 --server.address 0.0.0.0"

    py_ver, ver_conf = _detect_python_version(py_dir, pyproject_text)
    if py_ver is None:
        warnings.append("Python runtime version not declared in pyproject.toml or .python-version.")

    install_command = (
        "uv sync --frozen"
        if (py_dir / "uv.lock").is_file()
        else "poetry install --no-interaction --no-ansi"
        if (py_dir / "poetry.lock").is_file()
        else "pip install --no-cache-dir -r requirements.txt"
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
        "runtime_version": py_ver,
        "package_manager": "uv"
        if (py_dir / "uv.lock").is_file()
        else "poetry"
        if (py_dir / "poetry.lock").is_file()
        else "pip",
        "install_command": install_command,
        "build_command": "",
        "start_command": start_command,
        "port": port,
        "health_path": health_path,
        "output_dir": None,
        "confidence": round(min(confidence, max(0.7, ver_conf)), 2),
        "warnings": warnings,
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

    evidence = [pkg_path.relative_to(project_path).as_posix()]
    warnings: list[str] = []
    for cfg_name in (
        "next.config.js",
        "next.config.mjs",
        "next.config.ts",
        "vite.config.js",
        "vite.config.ts",
        "nuxt.config.ts",
        "angular.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "package-lock.json",
        "bun.lockb",
        "bun.lock",
    ):
        cfg_file = node_dir / cfg_name
        if cfg_file.is_file():
            evidence.append(cfg_file.relative_to(project_path).as_posix())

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
    start_cmd: str | None = f"{run_prefix} start" if "start" in scripts else None
    build_cmd = f"{run_prefix} build" if "build" in scripts else ""
    confidence = 0.8

    if "next" in dep_names:
        framework = "nextjs"
        app_type = "ssr_web"
        output_dir = ".next"
        confidence = 0.95
        start_cmd = f"{run_prefix} start" if "start" in scripts else "npx next start"
    elif "nuxt" in dep_names:
        framework = "nuxt"
        app_type = "ssr_web"
        output_dir = ".output"
        confidence = 0.93
    elif "@nestjs/core" in dep_names:
        framework = "nestjs"
        app_type = "backend_api"
        output_dir = "dist"
        health_path = "/health"
        confidence = 0.94
        start_cmd = "node dist/main.js"
    elif "express" in dep_names:
        framework = "express"
        app_type = "backend_api"
        health_path = "/health"
        confidence = 0.92
        if not start_cmd:
            warnings.append("No 'start' script found in package.json for Express app.")
    elif "vite" in dep_names and "react" in dep_names:
        framework = "react-vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
        confidence = 0.95
        start_cmd = f"{run_prefix} preview -- --host 0.0.0.0 --port 4173"
    elif "vite" in dep_names and "vue" in dep_names:
        framework = "vue-vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
        confidence = 0.94
    elif "vite" in dep_names:
        framework = "vite"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
        confidence = 0.9
    elif "@angular/core" in dep_names:
        framework = "angular"
        app_type = "frontend_spa"
        port = 80
        output_dir = "dist"
        confidence = 0.94
    elif "react-scripts" in dep_names or "react" in dep_names:
        framework = "react"
        app_type = "frontend_spa"
        port = 80
        output_dir = "build"
        confidence = 0.88

    node_ver, _ = _detect_node_version(node_dir, pkg)
    if node_ver is None:
        warnings.append("Node.js runtime version not declared in package.json engines or .nvmrc.")

    rel_dir = node_dir.relative_to(project_path).as_posix()
    return {
        "name": str(pkg.get("name") or node_dir.name),
        "path": rel_dir,
        "app_type": app_type,
        "language": "typescript" if "typescript" in dep_names else "javascript",
        "framework": framework,
        "runtime_version": node_ver,
        "package_manager": pm,
        "install_command": install_cmd,
        "build_command": build_cmd,
        "start_command": start_cmd,
        "port": port,
        "health_path": health_path,
        "output_dir": output_dir,
        "confidence": confidence,
        "warnings": warnings,
        "evidence_files": sorted(set(evidence)),
        "dependencies_text": "\n".join(sorted(dep_names)),
    }


def _detect_java_app(project_path: Path) -> dict[str, Any] | None:
    for marker in ("pom.xml", "build.gradle", "build.gradle.kts"):
        java_dir = _find_manifest_dir(project_path, marker)
        if java_dir is None:
            continue
        manifest = java_dir / marker
        text = _safe_read_text(manifest)
        lower = text.lower()
        is_spring = "spring-boot" in lower or "org.springframework.boot" in lower
        is_maven = marker == "pom.xml"
        java_ver, _ = _detect_java_version(text)
        warnings: list[str] = []
        if java_ver is None:
            warnings.append(f"Java version not declared in {marker}.")
        rel_dir = java_dir.relative_to(project_path).as_posix()
        return {
            "name": java_dir.name if rel_dir != "." else project_path.name,
            "path": rel_dir,
            "app_type": "backend_api",
            "language": "java",
            "framework": "spring-boot" if is_spring else "java",
            "runtime_version": java_ver,
            "package_manager": "maven" if is_maven else "gradle",
            "install_command": "./mvnw dependency:go-offline"
            if (is_maven and (java_dir / "mvnw").is_file())
            else ("mvn dependency:go-offline" if is_maven else "./gradlew dependencies"),
            "build_command": (
                "./mvnw -B package -DskipTests"
                if (is_maven and (java_dir / "mvnw").is_file())
                else ("mvn -B package -DskipTests" if is_maven else "./gradlew bootJar")
            ),
            "start_command": "java -jar app.jar",
            "port": 8080,
            "health_path": "/actuator/health" if is_spring else "/health",
            "output_dir": "target" if is_maven else "build/libs",
            "confidence": 0.94 if is_spring else 0.85,
            "warnings": warnings,
            "evidence_files": [manifest.relative_to(project_path).as_posix()],
            "dependencies_text": lower,
        }
    return None


def _detect_other_app(project_path: Path) -> dict[str, Any] | None:
    if (project_path / "go.mod").is_file():
        return {
            "name": project_path.name,
            "path": ".",
            "app_type": "backend_api",
            "language": "go",
            "framework": "go",
            "runtime_version": None,
            "package_manager": "go",
            "install_command": "go mod download",
            "build_command": "CGO_ENABLED=0 go build -o server .",
            "start_command": "./server",
            "port": 8080,
            "health_path": "/health",
            "output_dir": None,
            "confidence": 0.9,
            "warnings": [],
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
            "runtime_version": None,
            "package_manager": "cargo",
            "install_command": "cargo fetch",
            "build_command": "cargo build --release",
            "start_command": "./target/release/app",
            "port": 8080,
            "health_path": "/health",
            "output_dir": "target/release",
            "confidence": 0.9,
            "warnings": [],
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
            "runtime_version": None,
            "package_manager": "none",
            "install_command": "",
            "build_command": "",
            "start_command": "nginx -g 'daemon off;'",
            "port": 80,
            "health_path": "/",
            "output_dir": ".",
            "confidence": 0.85,
            "warnings": [],
            "evidence_files": ["index.html"],
            "dependencies_text": "",
        }
    return None


def _detect_docker_markers(project_path: Path) -> list[str]:
    found: list[str] = []
    for candidate in ("Dockerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        if (project_path / candidate).is_file():
            found.append(candidate)
    return found


def _detect_monorepo_markers(project_path: Path, apps: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    markers: list[str] = []
    for fname in ("pnpm-workspace.yaml", "lerna.json", "turbo.json", "nx.json"):
        if (project_path / fname).is_file():
            markers.append(fname)
    root_pkg = _safe_read_json(project_path / "package.json")
    if root_pkg.get("workspaces"):
        markers.append("package.json:workspaces")
    is_monorepo = bool(markers) or len(apps) > 1
    return is_monorepo, markers


def _detect_services(project_path: Path, deps_text: str, env_vars: list[str]) -> list[str]:
    services: set[str] = set()
    env_joined = " ".join(env_vars).lower()
    combined = f"{deps_text}\n{env_joined}"
    if any(k in combined for k in ("psycopg", "asyncpg", "postgres", "postgresql", "prisma", "database_url")):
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
    """Inspect project manifests, framework configs, Docker files, and layout for deployment."""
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
            "docker_files": [],
            "is_monorepo": False,
            "monorepo_markers": [],
            "confidence": 0.0,
            "warnings": [f"Project path does not exist or is not a directory: {root.name}"],
            "evidence_status": EvidenceStatus.NOT_DETECTED.value,
            "deployed": False,
        }

    apps: list[dict[str, Any]] = []
    deps_blob_parts: list[str] = []
    for detector in (_detect_python_app, _detect_node_app, _detect_java_app, _detect_other_app):
        found = detector(root)
        if found:
            deps_blob_parts.append(found.pop("dependencies_text", ""))
            apps.append(found)

    docker_files = _detect_docker_markers(root)
    if not apps and docker_files:
        apps.append(
            {
                "name": root.name,
                "path": ".",
                "app_type": "docker_app",
                "language": "unknown",
                "framework": "docker",
                "runtime_version": None,
                "package_manager": "docker",
                "install_command": "",
                "build_command": "docker compose build" if any("compose" in f for f in docker_files) else "docker build .",
                "start_command": "docker compose up -d" if any("compose" in f for f in docker_files) else None,
                "port": None,
                "health_path": None,
                "output_dir": None,
                "confidence": 0.8,
                "warnings": ["Detected Docker configuration without language manifest; inspect Dockerfile for runtime details."],
                "evidence_files": docker_files,
            }
        )

    is_monorepo, monorepo_markers = _detect_monorepo_markers(root, apps)
    env_vars = _extract_env_var_names(root)
    services = _detect_services(root, "\n".join(deps_blob_parts), env_vars)
    evidence_files = sorted({ef for app in apps for ef in app["evidence_files"]} | set(docker_files))
    warnings = [w for app in apps for w in app.get("warnings", [])]

    if not apps:
        app_type = "unknown"
        primary_framework = "unknown"
        evidence_status = EvidenceStatus.NOT_DETECTED.value
        confidence = 0.0
    elif len(apps) > 1 and any(a["app_type"] == "backend_api" for a in apps) and any(
        a["app_type"] in {"frontend_spa", "ssr_web", "static_site"} for a in apps
    ):
        app_type = "fullstack"
        primary_framework = apps[0]["framework"]
        evidence_status = EvidenceStatus.SOURCE_CONFIRMED.value
        confidence = round(sum(float(a.get("confidence", 0.7)) for a in apps) / len(apps), 2)
    else:
        app_type = apps[0]["app_type"]
        primary_framework = apps[0]["framework"]
        evidence_status = EvidenceStatus.SOURCE_CONFIRMED.value
        confidence = float(apps[0].get("confidence", 0.8))

    recommended_providers: list[str] = []
    if app_type in {"frontend_spa", "static_site", "ssr_web"}:
        recommended_providers.extend(["vercel", "netlify"])
    if app_type in {"backend_api", "fullstack", "python_app", "docker_app"}:
        recommended_providers.extend(["render", "railway", "fly.io", "docker"])
    if "postgresql" in services:
        recommended_providers.extend(["postgresql", "neon", "supabase"])

    return {
        "detected": bool(apps),
        "project_name": root.name,
        "app_type": app_type,
        "primary_framework": primary_framework,
        "is_monorepo": is_monorepo,
        "monorepo_markers": monorepo_markers,
        "docker_files": docker_files,
        "applications": apps,
        "services": services,
        "env_var_names": env_vars,
        "recommended_providers": list(dict.fromkeys(recommended_providers)),
        "evidence_files": evidence_files,
        "confidence": confidence,
        "warnings": warnings,
        "evidence_status": evidence_status,
        "deployed": False,
    }
