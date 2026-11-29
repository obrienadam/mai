"""Gemini Flash translation engine and cultural explanation service."""

from enum import Enum
import logging
from typing import Literal

from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, Field, ValidationError

from app.prompts import (
    EN_TO_TH_SYSTEM_PROMPT,
    EXPLAIN_SYSTEM_PROMPT_EN,
    EXPLAIN_SYSTEM_PROMPT_TH,
    TH_TO_EN_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)


class TranslationDirection(str, Enum):
    """Supported bi-directional translation routes."""

    EN_TO_TH = "EN_TO_TH"
    TH_TO_EN = "TH_TO_EN"


class GeminiTranslationSchema(BaseModel):
    """Structured JSON schema expected from Gemini translation calls."""

    translated_text: str = Field(..., min_length=1)
    cultural_note: str | None = None
    tone: str | None = None


class TranslationResult(BaseModel):
    """Final translation result returned to the WhatsApp relay handler."""

    translated_text: str
    cultural_note: str | None = None
    tone: str | None = None
    is_fallback: bool = False


def _strip_json_fences(raw_text: str) -> str:
    """Remove optional Markdown code fences if a model wraps JSON output."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    return cleaned


def _clean_optional_text(value: str | None) -> str | None:
    """Normalize empty or whitespace-only optional strings to ``None``."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class MaiTranslator:
    """Async wrapper around ``google-genai`` for contextual translation and coaching."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        timeout_ms: int = 15000,
    ) -> None:
        """Initialize the Gemini GenAI client and model configuration."""
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        self._model = model

    async def translate(
        self,
        text: str,
        direction: TranslationDirection,
    ) -> TranslationResult:
        """Translate a message between Thai and English with cultural nuance.

        Falls back gracefully to returning the original text with ``is_fallback=True``
        when Gemini returns an API error, rate limit, or malformed payload.
        """
        system_instruction = (
            TH_TO_EN_SYSTEM_PROMPT
            if direction == TranslationDirection.TH_TO_EN
            else EN_TO_TH_SYSTEM_PROMPT
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=text,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=GeminiTranslationSchema,
                    temperature=0.3,
                ),
            )
            raw_output = response.text
            if not raw_output or not raw_output.strip():
                raise ValueError("Gemini returned an empty translation response.")

            parsed = GeminiTranslationSchema.model_validate_json(
                _strip_json_fences(raw_output)
            )
            return TranslationResult(
                translated_text=parsed.translated_text.strip(),
                cultural_note=_clean_optional_text(parsed.cultural_note),
                tone=_clean_optional_text(parsed.tone),
                is_fallback=False,
            )
        except APIError as exc:
            logger.error(
                "Gemini API error during %s translation (status=%s): %s",
                direction.value,
                getattr(exc, "code", "unknown"),
                exc,
            )
        except (ValidationError, ValueError) as exc:
            logger.error(
                "Failed to parse Gemini structured translation output (%s): %s",
                direction.value,
                exc,
            )
        except Exception:
            logger.exception(
                "Unexpected error during %s translation.",
                direction.value,
            )

        return TranslationResult(
            translated_text=text,
            cultural_note=None,
            tone=None,
            is_fallback=True,
        )

    async def explain(
        self,
        text: str,
        requester_lang: Literal["en", "th"],
    ) -> str:
        """Explain cultural nuance, idioms, or subtext directly to the requester."""
        system_instruction = (
            EXPLAIN_SYSTEM_PROMPT_EN
            if requester_lang == "en"
            else EXPLAIN_SYSTEM_PROMPT_TH
        )

        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=text,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.4,
                ),
            )
            explanation = (response.text or "").strip()
            if not explanation:
                raise ValueError("Gemini returned an empty explanation response.")
            return explanation
        except APIError as exc:
            logger.error(
                "Gemini API error during @Mai explain (%s, status=%s): %s",
                requester_lang,
                getattr(exc, "code", "unknown"),
                exc,
            )
        except Exception:
            logger.exception(
                "Unexpected error during @Mai explain (%s).",
                requester_lang,
            )

        if requester_lang == "th":
            return (
                "⚠️ ขออภัยค่ะ ระบบอธิบายความหมายขัดข้องชั่วคราว "
                "กรุณาลองใหม่อีกครั้งในอีกสักครู่นะคะ"
            )
        return (
            "⚠️ Sorry, I couldn't generate an explanation right now due to a "
            "temporary AI service error. Please try again in a moment."
        )
