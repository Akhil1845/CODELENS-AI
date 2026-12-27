"""Environment-validated configuration for CodeLens AI."""

from __future__ import annotations

import json
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized settings read from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CodeLens AI"
    app_version: str = "0.1.0"
    app_env: str = "development"
    app_debug: bool = True
    api_v1_prefix: str = "/api/v1"

    secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(48))
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"]
    )

    # Central PostgreSQL database (never duplicated per module)
    database_url: str = (
        "postgresql+psycopg://codelens:codelens_dev_password@localhost:5432/codelens"
    )

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Storage & safety limits
    storage_root: Path = Path("./storage")
    max_upload_size_mb: int = 100
    max_index_file_size_kb: int = 2048

    # Sandbox execution limits
    sandbox_enabled: bool = True
    sandbox_docker_image: str = "python:3.12-slim"
    sandbox_timeout_seconds: int = 15
    sandbox_memory_limit: str = "256m"
    sandbox_cpu_limit: str = "0.5"
    sandbox_network_disabled: bool = True

    # RAG & Vector Store (single primary vector DB: ChromaDB)
    vector_store_provider: str = "chromadb"
    chroma_persist_dir: Path = Path("./storage/chroma")
    chroma_host: str = ""
    chroma_port: int = 8001
    embedding_provider: str = "sentence_transformers"
    embedding_model_name: str = "all-MiniLM-L6-v2"
    rag_top_k_default: int = 5

    # LLM providers (cloud keys are strictly optional)
    default_llm_provider: str = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"

    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    anthropic_api_key: str = ""
    anthropic_model: str = "claude-3-5-sonnet-latest"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.0-flash"

    # GitHub integration (optional)
    github_token: str = ""
    github_api_url: str = "https://api.github.com"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith("["):
                return list(json.loads(stripped))
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return list(value)

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def max_index_file_bytes(self) -> int:
        return self.max_index_file_size_kb * 1024

    def ensure_storage_directories(self) -> None:
        """Create required local storage folders if missing."""
        for sub in ("uploads", "projects", "reports", "temporary", "chroma"):
            (self.storage_root / sub).mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    settings = Settings()
    settings.ensure_storage_directories()
    return settings
