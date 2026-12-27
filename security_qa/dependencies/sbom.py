"""Deterministic Software Bill of Materials (SBOM) generator from project manifests & lockfiles."""

from __future__ import annotations

import json
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REQ_PATTERN = re.compile(r"^([A-Za-z0-9_.\-]+)\s*([=<>!~]=?.*)?$")


def _parse_requirements_txt(path: Path) -> list[dict[str, str]]:
    components: list[dict[str, str]] = []
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "git+", "http://", "https://")):
            continue
        match = _REQ_PATTERN.match(line)
        if not match:
            continue
        name = match.group(1)
        version = (match.group(2) or "unspecified").strip()
        components.append(
            {
                "type": "library",
                "ecosystem": "pypi",
                "name": name,
                "version": version,
                "purl": f"pkg:pypi/{name.lower()}@{version.lstrip('=<>!~')}",
                "source_file": path.name,
            }
        )
    return components


def _parse_pyproject_toml(path: Path) -> list[dict[str, str]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    components: list[dict[str, str]] = []
    project = data.get("project")
    if isinstance(project, dict):
        deps = project.get("dependencies")
        if isinstance(deps, list):
            for raw in deps:
                if not isinstance(raw, str):
                    continue
                match = _REQ_PATTERN.match(raw.split(";", 1)[0].strip())
                if not match:
                    continue
                name = match.group(1)
                version = (match.group(2) or "unspecified").strip()
                components.append(
                    {
                        "type": "library",
                        "ecosystem": "pypi",
                        "name": name,
                        "version": version,
                        "purl": f"pkg:pypi/{name.lower()}@{version.lstrip('=<>!~')}",
                        "source_file": path.name,
                    }
                )
    return components


def _parse_poetry_lock(path: Path) -> list[dict[str, str]]:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    components: list[dict[str, str]] = []
    packages = data.get("package")
    if isinstance(packages, list):
        for pkg in packages:
            if not isinstance(pkg, dict):
                continue
            name = str(pkg.get("name", "")).strip()
            version = str(pkg.get("version", "unspecified")).strip()
            if not name:
                continue
            components.append(
                {
                    "type": "library",
                    "ecosystem": "pypi",
                    "name": name,
                    "version": version,
                    "purl": f"pkg:pypi/{name.lower()}@{version}",
                    "source_file": path.name,
                }
            )
    return components


def _parse_package_json(path: Path) -> list[dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    components: list[dict[str, str]] = []
    for section in ("dependencies", "devDependencies"):
        deps = data.get(section)
        if not isinstance(deps, dict):
            continue
        for name, version in deps.items():
            ver_str = str(version)
            components.append(
                {
                    "type": "library",
                    "ecosystem": "npm",
                    "name": str(name),
                    "version": ver_str,
                    "scope": "dev" if section == "devDependencies" else "runtime",
                    "purl": f"pkg:npm/{name}@{ver_str.lstrip('^~>=<')}",
                    "source_file": path.name,
                }
            )
    return components


def _parse_package_lock_json(path: Path) -> list[dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []
    components: list[dict[str, str]] = []
    packages = data.get("packages")
    if isinstance(packages, dict):
        for pkg_path, meta in packages.items():
            if not pkg_path or not isinstance(meta, dict):
                continue
            name = pkg_path.split("node_modules/")[-1]
            version = str(meta.get("version", "unspecified"))
            components.append(
                {
                    "type": "library",
                    "ecosystem": "npm",
                    "name": name,
                    "version": version,
                    "purl": f"pkg:npm/{name}@{version}",
                    "source_file": path.name,
                }
            )
    return components


def generate_project_sbom(project_id: str, project_path: Path | str) -> dict[str, Any]:
    """Generate a CycloneDX-compatible JSON SBOM from observed dependency manifests & lockfiles."""
    root = Path(project_path).resolve()
    components: list[dict[str, str]] = []
    manifests_scanned: list[str] = []

    if root.exists():
        parsers: list[tuple[str, Any]] = [
            ("requirements*.txt", _parse_requirements_txt),
            ("pyproject.toml", _parse_pyproject_toml),
            ("poetry.lock", _parse_poetry_lock),
            ("package.json", _parse_package_json),
            ("package-lock.json", _parse_package_lock_json),
        ]
        for pattern, parser in parsers:
            for manifest in root.rglob(pattern):
                if any(part in {".venv", "node_modules", ".git"} for part in manifest.parts):
                    continue
                manifests_scanned.append(manifest.relative_to(root).as_posix())
                components.extend(parser(manifest))

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "project_id": project_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "manifests_scanned": sorted(set(manifests_scanned)),
        "component_count": len(components),
        "components": components,
    }
