"""Incremental index manifest storing SHA-256 content hashes per project."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from shared.utilities import safe_resolve_path, validate_project_id

logger = logging.getLogger(__name__)


class IndexManifestStore:
    """Persists file SHA-256 manifests under storage/chroma/manifests/ for incremental indexing."""

    def __init__(self, manifest_dir: Path | str = "./storage/chroma/manifests") -> None:
        self.base_dir = Path(manifest_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _manifest_path(self, project_id: str) -> Path:
        pid = validate_project_id(project_id)
        return safe_resolve_path(self.base_dir, f"{pid}.json")

    def load(self, project_id: str) -> dict[str, dict[str, str]]:
        path = self._manifest_path(project_id)
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return dict(data) if isinstance(data, dict) else {}
        except Exception as exc:
            logger.warning("Corrupted manifest for project %s ignored: %s", project_id, exc)
            return {}

    def save(self, project_id: str, data: dict[str, dict[str, str]]) -> None:
        path = self._manifest_path(project_id)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def delete(self, project_id: str) -> None:
        path = self._manifest_path(project_id)
        if path.exists():
            path.unlink()
