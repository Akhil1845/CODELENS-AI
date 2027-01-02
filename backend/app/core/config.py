"""Environment-validated configuration for CodeLens AI."""

from __future__ import annotations

import json
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.app.core.env_crypto import decrypt_env_value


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

    secret_key: str = ""
    vault_master_key: str = ""
    vault_master_key_version: int = 1
    vault_previous_master_keys: dict[int, str] = Field(default_factory=dict)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    auth_register_rate_limit: int = 30
    auth_reset_rate_limit: int = 5
    auth_rate_limit_window_seconds: int = 300
    ollama_pull_rate_limit: int = Field(default=5, ge=1)
    ollama_pull_rate_limit_window_seconds: int = Field(default=300, ge=1)
    ollama_pull_max_concurrent: int = Field(default=2, ge=1)
    ollama_pull_max_model_bytes: int = Field(default=20 * 1024 * 1024 * 1024, ge=1)
    ollama_pull_timeout_seconds: float = Field(default=300.0, gt=0)
    google_oauth_client_id: str = ""
    mail_enabled: bool = False
    mail_host: str = ""
    mail_port: int = Field(default=465, ge=1, le=65535)
    mail_username: str = ""
    mail_password: str = ""
    mail_from: str = ""
    mail_use_ssl: bool = True
    mail_use_starttls: bool = False
    mail_timeout_seconds: int = Field(default=10, ge=1, le=60)
    password_reset_url: str = "http://localhost:5174/reset-password"  # noqa: S105

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:3000",
        ]
    )

    # Central PostgreSQL database (never duplicated per module)
    database_url: str = "postgresql+psycopg://localhost:5432/codelens"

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
    sandbox_image_pull_timeout_seconds: int = 180
    sandbox_auto_pull_missing_images: bool = True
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

    @model_validator(mode="after")
    def _validate_runtime_secrets(self) -> Settings:
        if self.app_env.lower() in {"production", "prod"}:
            if len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must contain at least 32 characters in production.")
            if len(self.vault_master_key) < 32:
                raise ValueError(
                    "VAULT_MASTER_KEY must contain at least 32 characters in production."
                )
            if self.vault_master_key == self.secret_key:
                raise ValueError("VAULT_MASTER_KEY must be distinct from SECRET_KEY.")
        else:
            self.ensure_storage_directories()
            if not self.secret_key:
                dev_secret_file = self.storage_root / ".secret_dev_key"
                if dev_secret_file.exists():
                    self.secret_key = dev_secret_file.read_text(encoding="utf-8").strip()
                if len(self.secret_key) < 32:
                    self.secret_key = secrets.token_urlsafe(48)
                    dev_secret_file.write_text(self.secret_key, encoding="utf-8")
            if not self.vault_master_key:
                dev_vault_file = self.storage_root / ".vault_dev_key"
                if dev_vault_file.exists():
                    self.vault_master_key = dev_vault_file.read_text(encoding="utf-8").strip()
                if len(self.vault_master_key) < 32:
                    self.vault_master_key = secrets.token_urlsafe(48)
                    dev_vault_file.write_text(self.vault_master_key, encoding="utf-8")
        if len(self.vault_master_key) < 32:
            raise ValueError("VAULT_MASTER_KEY must contain at least 32 characters.")

        encrypted_fields = (
            ("mail_password", "MAIL_PASSWORD"),
            ("openai_api_key", "OPENAI_API_KEY"),
            ("anthropic_api_key", "ANTHROPIC_API_KEY"),
            ("gemini_api_key", "GEMINI_API_KEY"),
            ("github_token", "GITHUB_TOKEN"),
            ("database_url", "DATABASE_URL"),
        )
        for attr, env_name in encrypted_fields:
            raw_val = getattr(self, attr)
            if raw_val:
                setattr(
                    self,
                    attr,
                    decrypt_env_value(raw_val, master_key=self.vault_master_key, key_name=env_name),
                )
        return self

    @field_validator("vault_previous_master_keys", mode="before")
    @classmethod
    def _parse_previous_keys(cls, value: Any) -> dict[int, str]:
        if not value:
            return {}
        if isinstance(value, str):
            parsed = json.loads(value.strip())
            return {int(k): str(v) for k, v in parsed.items()}
        if isinstance(value, dict):
            return {int(k): str(v) for k, v in value.items()}
        return {}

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
