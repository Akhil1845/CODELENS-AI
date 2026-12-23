"""Project-scoped short-term memory tracking queries and context snapshots."""

from __future__ import annotations

from collections import defaultdict, deque


class ProjectMemoryStore:
    """In-memory ring buffer storing recent project-isolated retrieval queries."""

    def __init__(self, max_entries_per_project: int = 25) -> None:
        self._history: dict[str, deque[dict[str, object]]] = defaultdict(
            lambda: deque(maxlen=max_entries_per_project)
        )

    def record_query(self, project_id: str, query: str, matched_files: list[str]) -> None:
        self._history[project_id].append({"query": query, "matched_files": matched_files})

    def get_recent(self, project_id: str) -> list[dict[str, object]]:
        return list(self._history.get(project_id, ()))

    def clear_project(self, project_id: str) -> None:
        self._history.pop(project_id, None)
