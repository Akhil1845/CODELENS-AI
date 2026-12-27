"""Deterministic Software Bill of Materials (SBOM) generator from project manifests."""

from __future__ import annotations

import json
import re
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
                "source_file": str(path.name),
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
                    "source_file": str(path.name),
                }
            )
    return components


def generate_project_sbom(project_id: str, project_path: Path | str) -> dict[str, Any]:
    """Generate a CycloneDX-compatible JSON SBOM from observed dependency manifests."""
    root = Path(project_path).resolve()
    components: list[dict[str, str]] = []
    manifests_scanned: list[str] = []

    if root.exists():
        for req_file in root.rglob("requirements*.txt"):
            if any(part in {".venv", "node_modules", ".git"} for part in req_file.parts):
                continue
            manifests_scanned.append(req_file.relative_to(root).as_posix())
            components.extend(_parse_requirements_txt(req_file))

        for pkg_file in root.rglob("package.json"):
            if any(part in {".venv", "node_modules", ".git"} for part in pkg_file.parts):
                continue
            manifests_scanned.append(pkg_file.relative_to(root).as_posix())
            components.extend(_parse_package_json(pkg_file))

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "project_id": project_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "manifests_scanned": sorted(set(manifests_scanned)),
        "component_count": len(components),
        "components": components,
    }
