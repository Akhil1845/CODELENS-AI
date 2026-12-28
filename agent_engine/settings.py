"""Agent-engine specific settings read from environment variables (never hard-coded secrets)."""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentEngineSettings(BaseSettings):
    """Optional provider and execution settings owned by ``agent_engine``.

    Core provider settings (Ollama/OpenAI/Anthropic/Gemini) stay in ``backend.app.core.config``.
    """

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "llama-3.1-8b-instant"

    huggingface_api_key: str = ""
    huggingface_base_url: str = "https://router.huggingface.co/v1"
    huggingface_model: str = "meta-llama/Llama-3.1-8B-Instruct"

    # Complexity profiles in "provider:model" form; empty means "use the default provider".
    llm_route_simple: str = ""
    llm_route_code: str = ""
    llm_route_reasoning: str = ""
    llm_offline_only: bool = False

    agent_max_retries: int = Field(default=0, ge=0, le=5)
    agent_retry_backoff_seconds: float = Field(default=0.0, ge=0.0, le=30.0)
    agent_default_timeout_seconds: float | None = Field(default=None, gt=0.0, le=600.0)
    agent_memory_max_runs: int = Field(default=20, ge=0, le=500)


@lru_cache
def get_agent_settings() -> AgentEngineSettings:
    return AgentEngineSettings()
