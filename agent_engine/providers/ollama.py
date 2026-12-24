"""Local Ollama LLM provider adapter."""

from __future__ import annotations

from typing import Any

import httpx

from agent_engine.providers.base import LLMProviderAdapter, build_error_response
from backend.app.core.config import get_settings


class OllamaProviderAdapter(LLMProviderAdapter):
    """Calls local Ollama HTTP API without requiring cloud API keys."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        default_model: str | None = None,
    ) -> None:
        self._base_url_override = base_url
        self._default_model_override = default_model

    def _resolve_base_url(self) -> str:
        raw = (
            self._base_url_override
            if self._base_url_override is not None
            else get_settings().ollama_base_url
        )
        return raw.strip().rstrip("/")

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def default_model(self) -> str:
        if self._default_model_override is not None:
            return self._default_model_override
        return get_settings().ollama_model

    def is_configured(self) -> bool:
        return bool(self._resolve_base_url())

    async def check_availability(self) -> dict[str, Any]:
        base = self._resolve_base_url()
        if not base:
            return {
                "provider": self.provider_name,
                "configured": False,
                "reachable": False,
                "base_url": "",
                "default_model": self.default_model,
                "error_type": "not_configured",
                "error": "OLLAMA_BASE_URL is not configured.",
            }
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.get(f"{base}/api/tags")
            if resp.status_code == 200:
                models = [m.get("name") for m in resp.json().get("models", [])]
                return {
                    "provider": self.provider_name,
                    "configured": True,
                    "reachable": True,
                    "base_url": base,
                    "default_model": self.default_model,
                    "available_models": models,
                }
            return {
                "provider": self.provider_name,
                "configured": True,
                "reachable": False,
                "base_url": base,
                "default_model": self.default_model,
                "error_type": "http_error",
                "error": f"HTTP {resp.status_code}",
            }
        except httpx.TimeoutException as exc:
            return {
                "provider": self.provider_name,
                "configured": True,
                "reachable": False,
                "base_url": base,
                "default_model": self.default_model,
                "error_type": "timeout",
                "error": f"{type(exc).__name__}: {exc}",
            }
        except Exception as exc:
            return {
                "provider": self.provider_name,
                "configured": True,
                "reachable": False,
                "base_url": base,
                "default_model": self.default_model,
                "error_type": "unreachable",
                "error": f"{type(exc).__name__}: {exc}",
            }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        target_model = model or self.default_model
        base = self._resolve_base_url()
        if not base:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error="OLLAMA_BASE_URL is not configured.",
                error_type="not_configured",
            )
        if not target_model:
            return build_error_response(
                provider=self.provider_name,
                model=None,
                error="OLLAMA_MODEL is not configured.",
                error_type="model_unavailable",
            )

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    f"{base}/api/chat",
                    json={
                        "model": target_model,
                        "messages": messages,
                        "stream": False,
                        "options": {"temperature": temperature},
                    },
                )
            if resp.status_code >= 400:
                body = resp.text[:300]
                is_missing_model = resp.status_code == 404 or "not found" in body.lower()
                return build_error_response(
                    provider=self.provider_name,
                    model=target_model,
                    error=f"Ollama returned HTTP {resp.status_code}: {body}",
                    error_type="model_unavailable" if is_missing_model else "http_error",
                    status_code=resp.status_code,
                )
            data = resp.json()
            if not isinstance(data, dict) or "message" not in data:
                return build_error_response(
                    provider=self.provider_name,
                    model=target_model,
                    error="Ollama returned an unexpected response payload.",
                    error_type="invalid_response",
                )
            text = data.get("message", {}).get("content", "")
            return {
                "available": True,
                "provider": self.provider_name,
                "model": target_model,
                "text": text,
                "usage": {
                    "prompt_eval_count": data.get("prompt_eval_count", 0),
                    "eval_count": data.get("eval_count", 0),
                },
            }
        except httpx.TimeoutException as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Ollama request timed out after {timeout_seconds}s: {exc}",
                error_type="timeout",
            )
        except ValueError as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Ollama returned invalid JSON: {exc}",
                error_type="invalid_response",
            )
        except Exception as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Ollama unreachable at {base}: {type(exc).__name__}: {exc}",
                error_type="unreachable",
            )
