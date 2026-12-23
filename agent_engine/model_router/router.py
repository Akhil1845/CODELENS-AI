"""Central model router managing provider selection, availability, fallback, and usage tracking."""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from typing import Any

from agent_engine.providers.base import LLMProviderAdapter
from agent_engine.providers.cloud import AnthropicAdapter, GeminiAdapter, OpenAICompatibleAdapter
from agent_engine.providers.ollama import OllamaProviderAdapter
from backend.app.core.config import get_settings


class ModelRouter:
    """Routes LLM calls across Ollama and optional cloud adapters with transparent fallback."""

    def __init__(self, adapters: list[LLMProviderAdapter] | None = None) -> None:
        default_adapters: list[LLMProviderAdapter] = adapters or [
            OllamaProviderAdapter(),
            OpenAICompatibleAdapter(),
            AnthropicAdapter(),
            GeminiAdapter(),
        ]
        self._adapters: dict[str, LLMProviderAdapter] = {
            a.provider_name: a for a in default_adapters
        }
        self._usage_counter: Counter[str] = Counter()

    def list_providers(self) -> list[str]:
        return list(self._adapters.keys())

    async def check_availability(self) -> dict[str, Any]:
        settings = get_settings()
        statuses = {}
        for name, adapter in self._adapters.items():
            statuses[name] = await adapter.check_availability()
        return {
            "default_provider": settings.default_llm_provider,
            "providers": statuses,
            "usage_calls": dict(self._usage_counter),
        }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
        allow_fallback: bool = True,
    ) -> dict[str, Any]:
        settings = get_settings()
        preferred = (provider or settings.default_llm_provider).lower()
        order = [preferred]
        if allow_fallback:
            for candidate in ("ollama", "openai", "anthropic", "gemini"):
                if candidate != preferred:
                    order.append(candidate)

        errors: list[str] = []
        for pname in order:
            adapter = self._adapters.get(pname)
            if not adapter:
                errors.append(f"Unknown provider '{pname}'.")
                continue
            if pname != "ollama" and not adapter.is_configured():
                errors.append(f"{pname}: API key not configured.")
                continue
            result = await adapter.generate(
                prompt,
                system_prompt=system_prompt,
                model=model if pname == preferred else None,
                temperature=temperature,
                timeout_seconds=timeout_seconds,
            )
            if result.get("available"):
                self._usage_counter[pname] += 1
                return result
            errors.append(str(result.get("error") or f"{pname} unavailable"))
            if not allow_fallback:
                break

        return {
            "available": False,
            "provider": preferred,
            "model": model,
            "error": "; ".join(errors),
        }


@lru_cache(maxsize=1)
def get_model_router() -> ModelRouter:
    return ModelRouter()
