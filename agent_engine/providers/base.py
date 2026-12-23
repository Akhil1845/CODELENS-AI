"""Abstract base contract for local and cloud LLM provider adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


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
