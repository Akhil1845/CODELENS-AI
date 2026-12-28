"""Official lightweight Python SDK for the CodeLens AI /api/v1 REST API."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any


class CodeLensSDKError(RuntimeError):
    """Raised when the CodeLens AI API returns a non-2xx response."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class CodeLensClient:
    """Zero-dependency Python client for CodeLens AI."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000/api/v1",
        token: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        clean_base = base_url.rstrip("/")
        if not clean_base.startswith(("http://", "https://")):
            raise ValueError("base_url must use http:// or https://")
        self.base_url = clean_base
        self.token = token
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(f"{self.base_url}{path}", data=body, headers=headers, method=method)  # noqa: S310
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise CodeLensSDKError(detail or str(exc), status_code=exc.code) from exc

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def login(self, email: str, password: str, *, remember_me: bool = False) -> dict[str, Any]:
        data = self._request("POST", "/auth/login", {"email": email, "password": password, "remember_me": remember_me})
        self.token = data["access_token"]
        return data

    def list_projects(self) -> list[dict[str, Any]]:
        return self._request("GET", "/projects")

    def analyze_project(self, project_id: str) -> dict[str, Any]:
        return self._request("POST", "/intelligence/analyze", {"project_id": project_id})

    def scan_security(self, project_id: str) -> dict[str, Any]:
        return self._request("POST", "/security/scan", {"project_id": project_id})

    def execute_code(self, project_id: str, language: str, code: str) -> dict[str, Any]:
        return self._request("POST", "/code/execute", {"project_id": project_id, "language": language, "code": code})
