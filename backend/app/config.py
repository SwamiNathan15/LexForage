"""Application settings loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration; secret values are never included in health responses."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    app_name: str = "LexForge API"
    app_version: str = "0.1.0"
    environment: str = "development"
    api_prefix: str = "/api/v1"
    database_url: str = "sqlite:///./data/lexforge.db"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]
    chroma_persist_directory: Path = Path("./data/chroma")
    chroma_collection_name: str = "lexforge_legal_clauses"
    embedding_model_name: str = "sentence-transformers/all-MiniLM-L6-v2"
    document_storage_path: Path = Path("./data/regulations")
    max_upload_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1_024)
    retrieval_default_top_k: int = Field(default=10, ge=1, le=100)
    retrieval_min_relevance: float = Field(default=0.3, ge=0.0, le=1.0)
    llm_provider: Literal["none", "openai", "gemini"] = "none"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    auth_session_ttl_hours: int = Field(default=8, ge=1, le=168)
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    @property
    def llm_configured(self) -> bool:
        if self.llm_provider == "openai":
            return self.openai_api_key is not None and bool(self.openai_api_key.get_secret_value())
        if self.llm_provider == "gemini":
            return self.gemini_api_key is not None and bool(self.gemini_api_key.get_secret_value())
        return False


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
