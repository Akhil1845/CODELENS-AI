"""Project-scoped short-term memory tracking queries and context snapshots."""

from __future__ import annotations

import json
import logging
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path

from shared.utilities import redact_secrets, safe_resolve_path, validate_project_id

logger = logging.getLogger(__name__)


class ProjectMemoryStore:
    """Ring buffer storing recent project-isolated retrieval queries with optional JSON persistence."""

    def __init__(
        self,
        max_entries_per_project: int = 25,
        memory_dir: Path | str | None = None,
    ) -> None:
        self.max_entries_per_project = max_entries_per_project
        self._memory_dir = Path(memory_dir).resolve() if memory_dir is not None else None
        if self._memory_dir is not None:
            self._memory_dir.mkdir(parents=True, exist_ok=True)
        self._history: dict[str, deque[dict[str, object]]] = defaultdict(
            lambda: deque(maxlen=self.max_entries_per_project)
        )

    def _memory_path(self, project_id: str) -> Path | None:
        if self._memory_dir is None:
            return None
        pid = validate_project_id(project_id)
        return safe_resolve_path(self._memory_dir, f"{pid}.json")

    def _load_if_needed(self, project_id: str) -> None:
        if project_id in self._history:
            return
        path = self._memory_path(project_id)
        if path is not None and path.exists():
            try:
                entries = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(entries, list):
                    self._history[project_id] = deque(
                        entries, maxlen=self.max_entries_per_project
                    )
            except Exception as exc:
                logger.warning("Failed to load project memory for %s: %s", project_id, exc)

    def _persist(self, project_id: str) -> None:
        path = self._memory_path(project_id)
        if path is None:
            return
        try:
            path.write_text(
                json.dumps(list(self._history.get(project_id, ())), indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("Failed to persist project memory for %s: %s", project_id, exc)

    def record_query(self, project_id: str, query: str, matched_files: list[str]) -> None:
        pid = validate_project_id(project_id)
        self._load_if_needed(pid)
        self._history[pid].append(
            {
                "query": redact_secrets(query),
                "matched_files": list(matched_files),
                "recorded_at": datetime.now(UTC).isoformat(),
            }
        )
        self._persist(pid)

    def get_recent(self, project_id: str) -> list[dict[str, object]]:
        pid = validate_project_id(project_id)
        self._load_if_needed(pid)
        return list(self._history.get(pid, ()))

    def clear_project(self, project_id: str) -> None:
        pid = validate_project_id(project_id)
        self._history.pop(pid, None)
        path = self._memory_path(pid)
        if path is not None and path.exists():
            path.unlink()
