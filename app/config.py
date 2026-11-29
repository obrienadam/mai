"""Application configuration validated via Pydantic Settings."""

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalize_whatsapp_number(value: str) -> str:
    """Strip whitespace and ensure numbers carry the Twilio ``whatsapp:`` prefix."""
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("WhatsApp phone number must not be empty.")
    if cleaned.lower().startswith("whatsapp:"):
        return f"whatsapp:{cleaned.split(':', 1)[1].strip()}"
    return f"whatsapp:{cleaned}"


class Settings(BaseSettings):
    """Environment-backed runtime settings for the Mai translation service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Required Twilio configuration
    twilio_account_sid: str = Field(..., min_length=1)
    twilio_auth_token: str = Field(..., min_length=1)
    twilio_whatsapp_number: str = Field(..., min_length=1)

    # Required Gemini API configuration
    gemini_api_key: str = Field(..., min_length=1)

    # Optional runtime overrides
    gemini_model: str = "gemini-3.8-flash"
    validate_twilio_signature: bool = False
    public_base_url: str | None = None
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8000

    @field_validator("twilio_whatsapp_number", mode="before")
    @classmethod
    def normalize_whatsapp_address(cls, value: str) -> str:
        """Normalize Twilio WhatsApp address."""
        if not isinstance(value, str):
            raise TypeError("WhatsApp number must be a string.")
        return _normalize_whatsapp_number(value)

    @field_validator("public_base_url", mode="before")
    @classmethod
    def normalize_public_base_url(cls, value: str | None) -> str | None:
        """Strip trailing slashes from ``public_base_url`` if configured."""
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        return cleaned or None


@lru_cache
def get_settings() -> Settings:
    """Return a cached singleton ``Settings`` instance."""
    return Settings()
