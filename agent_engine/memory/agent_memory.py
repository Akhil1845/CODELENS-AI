"""Bounded in-process memory of past workflow runs per project (summaries only, no code)."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any


class AgentMemory:
    """Keeps the last ``max_runs`` workflow outcomes per project for follow-up requests."""

    def __init__(self, max_runs: int = 20) -> None:
        self._max_runs = max(0, max_runs)
        self._runs: dict[str, deque[dict[str, Any]]] = {}
        self._lock = threading.Lock()

    def record(self, result: dict[str, Any]) -> None:
        project_id = str(result.get("project_id") or "")
        if not project_id or self._max_runs == 0 or result.get("awaiting_approval"):
            return
        entry = {
            "task_id": result.get("task_id"),
            "instruction": result.get("instruction"),
            "status": result.get("status"),
            "summary": str(result.get("summary") or "")[:1000],
            "execution_plan": list(result.get("execution_plan") or []),
            "agent_statuses": {
                aid: out.get("status")
                for aid, out in (result.get("agent_outputs") or {}).items()
                if isinstance(out, dict)
            },
            "completed_at": result.get("completed_at"),
        }
        with self._lock:
            self._runs.setdefault(project_id, deque(maxlen=self._max_runs)).append(entry)

    def recent(self, project_id: str, limit: int = 5) -> list[dict[str, Any]]:
        with self._lock:
            runs = list(self._runs.get(project_id, ()))
        return runs[-limit:] if limit > 0 else []

    def clear(self, project_id: str | None = None) -> None:
        with self._lock:
            if project_id is None:
                self._runs.clear()
            else:
                self._runs.pop(project_id, None)
