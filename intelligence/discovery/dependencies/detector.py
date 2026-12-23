"""Dependency discovery facade."""

from __future__ import annotations

from intelligence.repository.scanner import ScannedFile
from intelligence.scanners.manifest_parser import parse_declared_dependencies, to_dependency_matches
from shared.schemas import TechnologyMatch


def detect_dependencies(files: list[ScannedFile]) -> list[TechnologyMatch]:
    deps = parse_declared_dependencies(files)
    return to_dependency_matches(deps)
