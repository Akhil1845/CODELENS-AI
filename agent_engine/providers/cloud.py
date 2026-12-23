"""Configurable cloud LLM adapters reading credentials strictly from environment settings."""

from __future__ import annotations

from typing import Any

import httpx

from agent_engine.providers.base import LLMProviderAdapter
from backend.app.core.config import get_settings


class OpenAICompatibleAdapter(LLMProviderAdapter):
    """Adapter for OpenAI or OpenAI-compatible HTTP chat completions endpoints."""

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def default_model(self) -> str:
        return get_settings().openai_model

    def is_configured(self) -> bool:
        return bool(get_settings().openai_api_key.strip())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "reachable": None if not configured else True,
            "default_model": self.default_model,
            "note": None if configured else "OPENAI_API_KEY is not configured.",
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
        target_model = model or settings.openai_model
        if not self.is_configured():
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": "OPENAI_API_KEY is not configured.",
            }
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    f"{settings.openai_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={
                        "model": target_model,
                        "messages": messages,
                        "temperature": temperature,
                    },
                )
            if resp.status_code >= 400:
                return {
                    "available": False,
                    "provider": self.provider_name,
                    "model": target_model,
                    "error": f"OpenAI HTTP {resp.status_code}: {resp.text[:300]}",
                }
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            return {
                "available": True,
                "provider": self.provider_name,
                "model": target_model,
                "text": text,
                "usage": data.get("usage", {}),
            }
        except Exception as exc:
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": f"OpenAI request failed: {type(exc).__name__}: {exc}",
            }


class AnthropicAdapter(LLMProviderAdapter):
    """Adapter for Anthropic Messages API (requires ANTHROPIC_API_KEY)."""

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def default_model(self) -> str:
        return get_settings().anthropic_model

    def is_configured(self) -> bool:
        return bool(get_settings().anthropic_api_key.strip())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "default_model": self.default_model,
            "note": None if configured else "ANTHROPIC_API_KEY is not configured.",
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
        target_model = model or settings.anthropic_model
        if not self.is_configured():
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": "ANTHROPIC_API_KEY is not configured.",
            }
        payload: dict[str, Any] = {
            "model": target_model,
            "max_tokens": 1024,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_prompt:
            payload["system"] = system_prompt
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    "https://api.anthropic.com/v1/messages",
                    headers={
                        "x-api-key": settings.anthropic_api_key,
                        "anthropic-version": "2023-06-01",
                    },
                    json=payload,
                )
            if resp.status_code >= 400:
                return {
                    "available": False,
                    "provider": self.provider_name,
                    "model": target_model,
                    "error": f"Anthropic HTTP {resp.status_code}: {resp.text[:300]}",
                }
            data = resp.json()
            text = "".join(
                block.get("text", "")
                for block in data.get("content", [])
                if block.get("type") == "text"
            )
            return {
                "available": True,
                "provider": self.provider_name,
                "model": target_model,
                "text": text,
                "usage": data.get("usage", {}),
            }
        except Exception as exc:
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": f"Anthropic request failed: {type(exc).__name__}: {exc}",
            }


class GeminiAdapter(LLMProviderAdapter):
    """Adapter for Google Gemini REST API (requires GEMINI_API_KEY)."""

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def default_model(self) -> str:
        return get_settings().gemini_model

    def is_configured(self) -> bool:
        return bool(get_settings().gemini_api_key.strip())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "default_model": self.default_model,
            "note": None if configured else "GEMINI_API_KEY is not configured.",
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
        target_model = model or settings.gemini_model
        if not self.is_configured():
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": "GEMINI_API_KEY is not configured.",
            }
        combined_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{target_model}:generateContent"
        )
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": settings.gemini_api_key},
                    json={
                        "contents": [{"parts": [{"text": combined_prompt}]}],
                        "generationConfig": {"temperature": temperature},
                    },
                )
            if resp.status_code >= 400:
                return {
                    "available": False,
                    "provider": self.provider_name,
                    "model": target_model,
                    "error": f"Gemini HTTP {resp.status_code}: {resp.text[:300]}",
                }
            data = resp.json()
            candidates = data.get("candidates", [])
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            text = "".join(p.get("text", "") for p in parts)
            return {
                "available": True,
                "provider": self.provider_name,
                "model": target_model,
                "text": text,
                "usage": data.get("usageMetadata", {}),
            }
        except Exception as exc:
            return {
                "available": False,
                "provider": self.provider_name,
                "model": target_model,
                "error": f"Gemini request failed: {type(exc).__name__}: {exc}",
            }
