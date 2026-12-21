from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    app_name: str = "Marketing Review Analyzer"
    database_url: str = f"sqlite:///{ROOT_DIR / 'data' / 'marketing_reviews.db'}"
    environment: Literal["development", "production"] = "development"
    api_key: SecretStr | None = None
    llm_provider: Literal["mock", "openai-compatible"] = "mock"
    llm_model: str = "mock-rules-v1"
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    batch_size: int = Field(default=50, ge=1, le=500)
    max_text_length: int = Field(default=4000, ge=1, le=4000)
    max_request_bytes: int = Field(default=8 * 1024 * 1024, gt=0)
    model_config = SettingsConfigDict(
        env_file=".env", env_prefix="MRA_", extra="ignore", hide_input_in_errors=True
    )

    @field_validator("database_url")
    @classmethod
    def require_sqlite_file(cls, value: str) -> str:
        path = value.removeprefix("sqlite:///")
        if path == value or not path.strip() or path == ":memory:":
            raise ValueError("MRA_DATABASE_URL must specify a SQLite file using sqlite:///")
        return value

    @model_validator(mode="after")
    def check_credentials(self):
        if self.environment == "production":
            if not self.api_key or len(self.api_key.get_secret_value().strip()) < 32:
                raise ValueError("Production requires a strong MRA_API_KEY of at least 32 characters")
        if self.llm_provider == "openai-compatible":
            url = urlsplit(self.llm_base_url or "")
            if url.scheme not in {"http", "https"} or not url.hostname or not self.llm_api_key:
                raise ValueError("Set MRA_LLM_BASE_URL and MRA_LLM_API_KEY for the external provider")
            if self.environment == "production" and url.scheme != "https" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("Production requires HTTPS for a remote model provider")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
