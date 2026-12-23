"""Docker configuration inspector."""

from __future__ import annotations

from pathlib import Path
from typing import Any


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
