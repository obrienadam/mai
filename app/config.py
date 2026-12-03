"""Application configuration validated via Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ThinkingLevelSetting = Literal["minimal", "low", "medium", "high"]


class Settings(BaseSettings):
    """Environment-backed runtime settings for the Mai translation service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Required Gemini API configuration
    gemini_api_key: str = Field(..., min_length=1)

    # Optional runtime overrides
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_thinking_level: ThinkingLevelSetting | None = None
    gemini_timeout_ms: int = Field(default=25000, ge=1000, le=120000)
    log_level: str = "INFO"

    @field_validator("gemini_thinking_level", mode="before")
    @classmethod
    def _normalize_thinking_level(cls, value: object) -> object:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value
    host: str = "0.0.0.0"
    port: int = 8000
    mai_api_key: str | None = None

    # Adaptive conversation-context settings
    context_session_gap_seconds: float = 2700.0
    context_max_substantive_turns: int = 12
    context_max_chars: int = 2400
    context_summary_interval: int = 15
    context_enable_summary: bool = True

    # Regional dialect settings
    isaan_dialect_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton ``Settings`` instance."""
    return Settings()
