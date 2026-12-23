"""Manifest parser extracting declared dependencies from Python, Node, and Go manifests."""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass

from intelligence.repository.scanner import ScannedFile
from shared.enums import EvidenceStatus
from shared.schemas import EvidenceItem, TechnologyMatch

_REQ_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*([=<>!~]=?.*)?$")


@dataclass(frozen=True)
class DeclaredDependency:
    name: str
    version: str | None
    manifest_file: str
    line_number: int


def parse_declared_dependencies(files: list[ScannedFile]) -> list[DeclaredDependency]:
    """Parse package.json, requirements*.txt, and pyproject.toml without executing setup code."""
    deps: list[DeclaredDependency] = []
    for f in files:
        filename = f.relative_path.rsplit("/", 1)[-1]
        if filename == "package.json":
            deps.extend(_parse_package_json(f))
        elif filename.startswith("requirements") and filename.endswith(".txt"):
            deps.extend(_parse_requirements_txt(f))
        elif filename == "pyproject.toml":
            deps.extend(_parse_pyproject_toml(f))
    return deps


def to_dependency_matches(deps: list[DeclaredDependency]) -> list[TechnologyMatch]:
    """Convert manifest declarations to CONFIGURATION_CONFIRMED TechnologyMatch objects."""
    matches: list[TechnologyMatch] = []
    seen: set[tuple[str, str]] = set()
    for dep in deps:
        key = (dep.name.lower(), dep.manifest_file)
        if key in seen:
            continue
        seen.add(key)
        matches.append(
            TechnologyMatch(
                name=dep.name,
                category="dependency",
                version=dep.version,
                status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                evidence=[
                    EvidenceItem(
                        source=f"{dep.manifest_file}:{dep.line_number}",
                        file_path=dep.manifest_file,
                        line_start=dep.line_number,
                        line_end=dep.line_number,
                        snippet=f"{dep.name} {dep.version or ''}".strip(),
                        status=EvidenceStatus.CONFIGURATION_CONFIRMED,
                        confidence=1.0,
                        collector="manifest_parser",
                    )
                ],
            )
        )
    return matches


def _parse_package_json(f: ScannedFile) -> list[DeclaredDependency]:
    try:
        data = json.loads(f.content)
    except json.JSONDecodeError:
        return []
    result: list[DeclaredDependency] = []
    for section in ("dependencies", "devDependencies"):
        block = data.get(section)
        if isinstance(block, dict):
            for pkg, ver in block.items():
                result.append(
                    DeclaredDependency(
                        name=str(pkg),
                        version=str(ver),
                        manifest_file=f.relative_path,
                        line_number=1,
                    )
                )
    return result


def _parse_requirements_txt(f: ScannedFile) -> list[DeclaredDependency]:
    result: list[DeclaredDependency] = []
    for idx, line in enumerate(f.content.splitlines(), start=1):
        stripped = line.split("#", 1)[0].strip()
        if not stripped or stripped.startswith("-"):
            continue
        match = _REQ_LINE_RE.match(stripped)
        if match:
            name = match.group(1)
            version = (match.group(2) or "").strip() or None
            result.append(
                DeclaredDependency(
                    name=name,
                    version=version,
                    manifest_file=f.relative_path,
                    line_number=idx,
                )
            )
    return result


def _parse_pyproject_toml(f: ScannedFile) -> list[DeclaredDependency]:
    try:
        data = tomllib.loads(f.content)
    except tomllib.TOMLDecodeError:
        return []
    raw_deps: list[str] = []
    project_block = data.get("project")
    if isinstance(project_block, dict):
        raw_deps.extend(str(x) for x in project_block.get("dependencies", []))
    result: list[DeclaredDependency] = []
    for item in raw_deps:
        match = _REQ_LINE_RE.match(item.strip())
        if match:
            result.append(
                DeclaredDependency(
                    name=match.group(1),
                    version=(match.group(2) or "").strip() or None,
                    manifest_file=f.relative_path,
                    line_number=1,
                )
            )
    return result
