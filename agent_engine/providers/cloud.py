"""Configurable cloud LLM adapters reading credentials strictly from environment settings."""

from __future__ import annotations

from typing import Any

import httpx

from agent_engine.providers.base import LLMProviderAdapter, build_error_response
from agent_engine.settings import get_agent_settings
from backend.app.core.config import get_settings


def _classify_http_error(status_code: int, body: str) -> str:
    lowered = body.lower()
    if status_code == 404 or "model_not_found" in lowered or "model not found" in lowered:
        return "model_unavailable"
    return "http_error"


class OpenAICompatibleAdapter(LLMProviderAdapter):
    """Adapter for OpenAI or OpenAI-compatible HTTP chat completions endpoints.

    Subclasses for other compatible vendors override the ``_settings_*`` hooks and labels.
    """

    display_name = "OpenAI"
    api_key_env = "OPENAI_API_KEY"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        default_model: str | None = None,
    ) -> None:
        self._api_key_override = api_key
        self._base_url_override = base_url
        self._default_model_override = default_model

    def _resolve_api_key(self) -> str:
        raw = (
            self._api_key_override
            if self._api_key_override is not None
            else self._settings_api_key()
        )
        return raw.strip()

    def _resolve_base_url(self) -> str:
        raw = (
            self._base_url_override
            if self._base_url_override is not None
            else self._settings_base_url()
        )
        return raw.strip().rstrip("/")

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def default_model(self) -> str:
        if self._default_model_override is not None:
            return self._default_model_override
        return self._settings_model()

    def _settings_api_key(self) -> str:
        return get_settings().openai_api_key

    def _settings_base_url(self) -> str:
        return get_settings().openai_base_url

    def _settings_model(self) -> str:
        return get_settings().openai_model

    def is_configured(self) -> bool:
        return bool(self._resolve_api_key())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "reachable": None,
            "default_model": self.default_model,
            "note": (
                "Credentials configured; live reachability not probed."
                if configured
                else f"{self.api_key_env} is not configured."
            ),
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
        api_key = self._resolve_api_key()
        if not api_key:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"{self.api_key_env} is not configured.",
                error_type="not_configured",
            )
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    f"{self._resolve_base_url()}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": target_model,
                        "messages": messages,
                        "temperature": temperature,
                    },
                )
            if resp.status_code >= 400:
                body = resp.text[:300]
                return build_error_response(
                    provider=self.provider_name,
                    model=target_model,
                    error=f"{self.display_name} HTTP {resp.status_code}: {body}",
                    error_type=_classify_http_error(resp.status_code, body),  # type: ignore[arg-type]
                    status_code=resp.status_code,
                )
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            return {
                "available": True,
                "provider": self.provider_name,
                "model": target_model,
                "text": text,
                "usage": data.get("usage", {}),
            }
        except httpx.TimeoutException as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"{self.display_name} request timed out after {timeout_seconds}s: {exc}",
                error_type="timeout",
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"{self.display_name} returned an invalid response payload: {exc}",
                error_type="invalid_response",
            )
        except Exception as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"{self.display_name} request failed: {type(exc).__name__}: {exc}",
                error_type="unreachable",
            )


class AnthropicAdapter(LLMProviderAdapter):
    """Adapter for Anthropic Messages API (requires ANTHROPIC_API_KEY)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        default_model: str | None = None,
    ) -> None:
        self._api_key_override = api_key
        self._default_model_override = default_model

    def _resolve_api_key(self) -> str:
        raw = (
            self._api_key_override
            if self._api_key_override is not None
            else get_settings().anthropic_api_key
        )
        return raw.strip()

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def default_model(self) -> str:
        if self._default_model_override is not None:
            return self._default_model_override
        return get_settings().anthropic_model

    def is_configured(self) -> bool:
        return bool(self._resolve_api_key())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "reachable": None,
            "default_model": self.default_model,
            "note": (
                "Credentials configured; live reachability not probed."
                if configured
                else "ANTHROPIC_API_KEY is not configured."
            ),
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
        api_key = self._resolve_api_key()
        if not api_key:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error="ANTHROPIC_API_KEY is not configured.",
                error_type="not_configured",
            )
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
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                    },
                    json=payload,
                )
            if resp.status_code >= 400:
                body = resp.text[:300]
                return build_error_response(
                    provider=self.provider_name,
                    model=target_model,
                    error=f"Anthropic HTTP {resp.status_code}: {body}",
                    error_type=_classify_http_error(resp.status_code, body),  # type: ignore[arg-type]
                    status_code=resp.status_code,
                )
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
        except httpx.TimeoutException as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Anthropic request timed out after {timeout_seconds}s: {exc}",
                error_type="timeout",
            )
        except (KeyError, TypeError, ValueError) as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Anthropic returned an invalid response payload: {exc}",
                error_type="invalid_response",
            )
        except Exception as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Anthropic request failed: {type(exc).__name__}: {exc}",
                error_type="unreachable",
            )


class GeminiAdapter(LLMProviderAdapter):
    """Adapter for Google Gemini REST API (requires GEMINI_API_KEY)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        default_model: str | None = None,
    ) -> None:
        self._api_key_override = api_key
        self._default_model_override = default_model

    def _resolve_api_key(self) -> str:
        raw = (
            self._api_key_override
            if self._api_key_override is not None
            else get_settings().gemini_api_key
        )
        return raw.strip()

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def default_model(self) -> str:
        if self._default_model_override is not None:
            return self._default_model_override
        return get_settings().gemini_model

    def is_configured(self) -> bool:
        return bool(self._resolve_api_key())

    async def check_availability(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            "provider": self.provider_name,
            "configured": configured,
            "reachable": None,
            "default_model": self.default_model,
            "note": (
                "Credentials configured; live reachability not probed."
                if configured
                else "GEMINI_API_KEY is not configured."
            ),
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
        api_key = self._resolve_api_key()
        if not api_key:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error="GEMINI_API_KEY is not configured.",
                error_type="not_configured",
            )
        combined_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{target_model}:generateContent"
        )
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                resp = await client.post(
                    url,
                    headers={"x-goog-api-key": api_key},
                    json={
                        "contents": [{"parts": [{"text": combined_prompt}]}],
                        "generationConfig": {"temperature": temperature},
                    },
                )
            if resp.status_code >= 400:
                body = resp.text[:300]
                return build_error_response(
                    provider=self.provider_name,
                    model=target_model,
                    error=f"Gemini HTTP {resp.status_code}: {body}",
                    error_type=_classify_http_error(resp.status_code, body),  # type: ignore[arg-type]
                    status_code=resp.status_code,
                )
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
        except httpx.TimeoutException as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Gemini request timed out after {timeout_seconds}s: {exc}",
                error_type="timeout",
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Gemini returned an invalid response payload: {exc}",
                error_type="invalid_response",
            )
        except Exception as exc:
            return build_error_response(
                provider=self.provider_name,
                model=target_model,
                error=f"Gemini request failed: {type(exc).__name__}: {exc}",
                error_type="unreachable",
            )


class GroqAdapter(OpenAICompatibleAdapter):
    """Groq exposes an OpenAI-compatible chat completions API."""

    display_name = "Groq"
    api_key_env = "GROQ_API_KEY"

    @property
    def provider_name(self) -> str:
        return "groq"

    def _settings_api_key(self) -> str:
        return get_agent_settings().groq_api_key

    def _settings_base_url(self) -> str:
        return get_agent_settings().groq_base_url

    def _settings_model(self) -> str:
        return get_agent_settings().groq_model


class HuggingFaceAdapter(OpenAICompatibleAdapter):
    """Hugging Face Inference Providers router (OpenAI-compatible chat completions)."""

    display_name = "Hugging Face"
    api_key_env = "HUGGINGFACE_API_KEY"

    @property
    def provider_name(self) -> str:
        return "huggingface"

    def _settings_api_key(self) -> str:
        return get_agent_settings().huggingface_api_key

    def _settings_base_url(self) -> str:
        return get_agent_settings().huggingface_base_url

    def _settings_model(self) -> str:
        return get_agent_settings().huggingface_model
