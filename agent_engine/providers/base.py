"""Abstract base contract and shared error helpers for LLM provider adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

ProviderErrorType = Literal[
    "not_configured",
    "unknown_provider",
    "unreachable",
    "timeout",
    "model_unavailable",
    "http_error",
    "invalid_response",
    "unexpected_error",
]


def build_error_response(
    *,
    provider: str,
    model: str | None,
    error: str,
    error_type: ProviderErrorType,
    status_code: int | None = None,
) -> dict[str, Any]:
    """Return a consistent structured error payload without fabricating model output."""
    payload: dict[str, Any] = {
        "available": False,
        "provider": provider,
        "model": model,
        "error": error,
        "error_type": error_type,
    }
    if status_code is not None:
        payload["status_code"] = status_code
    return payload


class LLMProviderAdapter(ABC):
    """Provider-agnostic interface implemented by Ollama and Cloud LLM adapters."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Short provider identifier (e.g., ollama, openai, anthropic, gemini)."""

    @property
    @abstractmethod
    def default_model(self) -> str:
        """Configured default model name."""

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if required configuration/credentials exist."""

    @abstractmethod
    async def check_availability(self) -> dict[str, Any]:
        """Probe provider availability honestly without raising."""

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        model: str | None = None,
        temperature: float = 0.1,
        timeout_seconds: float = 30.0,
    ) -> dict[str, Any]:
        """Generate completion text or return structured unavailability payload."""
