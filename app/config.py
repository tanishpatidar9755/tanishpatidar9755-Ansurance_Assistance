"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for the Insurance Billing Assistant."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="Insurance Billing Assistant")
    database_path: str = Field(default="data/billing.db")
    log_level: str = Field(default="INFO")

    llm_provider: str = Field(default="openai_compatible")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_api_key: str = Field(default="")
    groq_api_key: str = Field(default="")
    llm_base_url: str | None = Field(default=None)
    llm_timeout_seconds: float = Field(default=15.0, gt=0.0)

    @property
    def resolved_llm_api_key(self) -> str:
        """Return LLM_API_KEY if set, otherwise fall back to GROQ_API_KEY."""
        return self.llm_api_key or self.groq_api_key


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
