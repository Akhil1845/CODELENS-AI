"""CI/CD workflow configuration inspector."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def inspect_cicd_workflows(project_path: Path) -> dict[str, Any]:
    wf_dir = project_path / ".github" / "workflows"
    if not wf_dir.exists() or not wf_dir.is_dir():
        return {"workflows": [], "ci_configured": False}
    files = sorted(
        p.relative_to(project_path).as_posix()
        for p in wf_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".yml", ".yaml"}
    )
    return {"workflows": files, "ci_configured": bool(files)}
