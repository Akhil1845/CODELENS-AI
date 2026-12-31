"""Central model router managing provider selection, availability, fallback, and telemetry."""

from __future__ import annotations

import time
from collections import Counter
from functools import lru_cache
from typing import Any

from agent_engine.metering.ledger import UsageLedger
from agent_engine.model_router.profiles import complexity_for_task, parse_route
from agent_engine.providers.base import LLMProviderAdapter
from agent_engine.providers.cloud import (
    AnthropicAdapter,
    GeminiAdapter,
    GroqAdapter,
    HuggingFaceAdapter,
    OpenAICompatibleAdapter,
)
from agent_engine.providers.ollama import OllamaProviderAdapter
from agent_engine.settings import get_agent_settings
from backend.app.core.config import get_settings


class ModelRouter:
    """Routes LLM calls across Ollama and optional cloud adapters (OpenAI, Anthropic, Gemini,
    Groq, Hugging Face) transparently."""

    def __init__(
        self,
        adapters: list[LLMProviderAdapter] | None = None,
        *,
        default_provider: str | None = None,
        agent_model_routes: dict[str, tuple[str, str | None]] | None = None,
        complexity_routes: dict[str, str] | None = None,
        offline_only: bool | None = None,
        ledger: UsageLedger | None = None,
    ) -> None:
        default_adapters: list[LLMProviderAdapter] = adapters or [
            OllamaProviderAdapter(),
            OpenAICompatibleAdapter(),
            AnthropicAdapter(),
            GeminiAdapter(),
            GroqAdapter(),
            HuggingFaceAdapter(),
        ]
        self._adapters: dict[str, LLMProviderAdapter] = {
            a.provider_name.lower(): a for a in default_adapters
        }
        self._default_provider_override = default_provider.lower() if default_provider else None
        self._agent_model_routes: dict[str, tuple[str, str | None]] = {
            k: (prov.lower(), mdl) for k, (prov, mdl) in (agent_model_routes or {}).items()
        }
        self._complexity_routes = complexity_routes
        self._offline_only = offline_only
        self._usage_counter: Counter[str] = Counter()
        self._error_counter: Counter[str] = Counter()
        self._last_errors: dict[str, str] = {}
        self.ledger: UsageLedger = ledger if ledger is not None else UsageLedger()

    def register_adapter(self, adapter: LLMProviderAdapter) -> None:
        """Register or replace an LLM provider adapter dynamically."""
        self._adapters[adapter.provider_name.lower()] = adapter

    def list_providers(self) -> list[str]:
        return list(self._adapters.keys())

    def _effective_default_provider(self) -> str:
        if self._default_provider_override:
            return self._default_provider_override
        return get_settings().default_llm_provider.lower()

    def is_offline_only(self) -> bool:
        if self._offline_only is not None:
            return self._offline_only
        return get_agent_settings().llm_offline_only

    def _complexity_route(self, task_type: str | None) -> tuple[str, str | None] | None:
        complexity = complexity_for_task(task_type)
        if complexity is None:
            return None
        if self._complexity_routes is not None:
            return parse_route(self._complexity_routes.get(complexity))
        settings = get_agent_settings()
        spec = {
            "simple": settings.llm_route_simple,
            "code": settings.llm_route_code,
            "reasoning": settings.llm_route_reasoning,
        }[complexity]
        return parse_route(spec)

    def resolve_route(
        self,
        *,
        provider: str | None = None,
        model: str | None = None,
        task_type: str | None = None,
    ) -> tuple[str, str | None]:
        """Resolve ``(provider, model)``.

        Precedence: explicit args, per-task routes, task-complexity profile, default provider.
        """
        routed_provider: str | None = None
        routed_model: str | None = None
        if task_type and task_type in self._agent_model_routes:
            routed_provider, routed_model = self._agent_model_routes[task_type]
        else:
            profile_route = self._complexity_route(task_type)
            if profile_route is not None:
                routed_provider, routed_model = profile_route

        chosen_provider = (
            provider or routed_provider or self._effective_default_provider()
        ).lower()
        chosen_model = model if model is not None else (
            routed_model if chosen_provider == routed_provider else None
        )
        return chosen_provider, chosen_model

    async def check_availability(self) -> dict[str, Any]:
        statuses = {}
        for name, adapter in self._adapters.items():
            statuses[name] = await adapter.check_availability()
        return {
            "default_provider": self._effective_default_provider(),
            "offline_only": self.is_offline_only(),
            "providers": statuses,
            "usage_calls": dict(self._usage_counter),
            "usage_summary": self.ledger.summary(),
            "error_counts": dict(self._error_counter),
            "last_errors": dict(self._last_errors),
        }

    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        task_type: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
        allow_fallback: bool = True,
        offline: bool | None = None,
        project_id: str | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        offline_only = self.is_offline_only() if offline is None else offline
        if offline_only and provider is None:
            provider = "ollama"
        preferred, target_model = self.resolve_route(
            provider=provider,
            model=model,
            task_type=task_type,
        )
        if offline_only and preferred != "ollama":
            msg = f"Offline mode only allows the local 'ollama' provider, not '{preferred}'."
            self._error_counter[preferred] += 1
            self._last_errors[preferred] = msg
            return {
                "available": False,
                "provider": preferred,
                "model": target_model,
                "error_type": "not_configured",
                "error": msg,
                "attempts": [
                    {
                        "provider": preferred,
                        "model": target_model,
                        "error_type": "not_configured",
                        "error": msg,
                    }
                ],
            }
        order = [preferred]
        if allow_fallback and not offline_only:
            for candidate in self._adapters:
                if candidate != preferred:
                    order.append(candidate)

        errors: list[str] = []
        attempts: list[dict[str, Any]] = []
        preferred_error_type: str | None = None
        last_error_type = "unreachable"

        for pname in order:
            adapter = self._adapters.get(pname)
            if not adapter:
                msg = f"Unknown provider '{pname}'."
                errors.append(msg)
                self._error_counter[pname] += 1
                self._last_errors[pname] = msg
                err_type = "unknown_provider"
                last_error_type = err_type
                if pname == preferred:
                    preferred_error_type = err_type
                attempts.append(
                    {
                        "provider": pname,
                        "model": target_model if pname == preferred else None,
                        "error_type": err_type,
                        "error": msg,
                    }
                )
                if not allow_fallback:
                    break
                continue

            if not adapter.is_configured():
                msg = f"{pname}: provider is not configured."
                errors.append(msg)
                self._error_counter[pname] += 1
                self._last_errors[pname] = msg
                err_type = "not_configured"
                last_error_type = err_type
                if pname == preferred:
                    preferred_error_type = err_type
                attempts.append(
                    {
                        "provider": pname,
                        "model": target_model if pname == preferred else adapter.default_model,
                        "error_type": err_type,
                        "error": msg,
                    }
                )
                if not allow_fallback:
                    break
                continue

            call_model = target_model if pname == preferred else None
            start = time.perf_counter()
            try:
                result = await adapter.generate(
                    prompt,
                    system_prompt=system_prompt,
                    model=call_model,
                    temperature=temperature,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as exc:
                result = {
                    "available": False,
                    "provider": pname,
                    "model": call_model or adapter.default_model,
                    "error_type": "unexpected_error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

            if result.get("available"):
                self._usage_counter[pname] += 1
                meter = self.ledger.record(
                    provider=str(result.get("provider") or pname),
                    model=result.get("model") or call_model or adapter.default_model,
                    raw_usage=result.get("usage"),
                    latency_ms=latency_ms,
                    task_type=task_type,
                    project_id=project_id,
                    task_id=task_id,
                )
                return {
                    **result,
                    "latency_ms": latency_ms,
                    "metering": meter.model_dump(mode="json"),
                    "attempts": attempts,
                }

            err_msg = str(result.get("error") or f"{pname} unavailable")
            err_type = str(result.get("error_type") or "unreachable")
            errors.append(err_msg)
            self._error_counter[pname] += 1
            self._last_errors[pname] = err_msg
            last_error_type = err_type
            if pname == preferred:
                preferred_error_type = err_type
            attempts.append(
                {
                    "provider": pname,
                    "model": result.get("model", call_model or adapter.default_model),
                    "error_type": err_type,
                    "error": err_msg,
                    "latency_ms": latency_ms,
                }
            )
            if not allow_fallback:
                break

        return {
            "available": False,
            "provider": preferred,
            "model": target_model,
            "error_type": preferred_error_type or last_error_type,
            "error": "; ".join(errors),
            "attempts": attempts,
        }


@lru_cache(maxsize=1)
def get_model_router() -> ModelRouter:
    return ModelRouter()
