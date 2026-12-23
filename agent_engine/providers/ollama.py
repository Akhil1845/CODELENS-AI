"""Local Ollama LLM provider adapter."""

from __future__ import annotations

from typing import Any

import httpx

from agent_engine.providers.base import LLMProviderAdapter
from backend.app.core.config import get_settings


class OllamaProviderAdapter(LLMProviderAdapter):
    """Calls local Ollama HTTP API without requiring cloud API keys."""

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def default_model(self) -> str:
        return get_settings().ollama_model

    def is_configured(self) -> bool:
        return bool(get_settings().ollama_base_url.strip())

    async def check_availability(self) -> dict[str, Any]:
        settings = get_settings()
        base = settings.ollama_base_url.rstrip("/")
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
                "error": f"HTTP {resp.status_code}",
            }
        except Exception as exc:
            return {
                "provider": self.provider_name,
                "configured": True,
                "reachable": False,
                "base_url": base,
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
        settings = get_settings()
        target_model = model or settings.ollama_model
        base = settings.ollama_base_url.rstrip("/")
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
                return {
                    "available": False,
                    "provider": self.provider_name,
                    "model": target_model,
                    "error": f"Ollama returned HTTP {resp.status_code}: {resp.text[:300]}",
                }
            data = resp.json()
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
        except Exception as exc:
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": f"Ollama unreachable at {base}: {type(exc).__name__}: {exc}",
            }
