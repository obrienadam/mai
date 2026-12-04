"""Gemini Flash translation engine and cultural explanation service."""

from dataclasses import dataclass
from enum import Enum
import logging
from typing import Literal

from google import genai
from google.genai import types
from google.genai.errors import APIError
from pydantic import BaseModel, Field, ValidationError

from app.context import ChatTurn, format_turn_line
from app.prompts import (
    CONTEXT_SUMMARY_SYSTEM_PROMPT,
    CONTEXT_SUMMARY_SYSTEM_PROMPT_TH,
    DECODE_EN_TO_TH_SYSTEM_PROMPT,
    DECODE_SYSTEM_PROMPT,
    EN_TO_TH_SYSTEM_PROMPT,
    EXPLAIN_SYSTEM_PROMPT_EN,
    EXPLAIN_SYSTEM_PROMPT_TH,
    ISAAN_DECODE_ADDENDUM,
    ISAAN_DECODE_EN_TO_TH_ADDENDUM,
    ISAAN_EN_TO_TH_ADDENDUM,
    ISAAN_EXPLAIN_ADDENDUM_EN,
    ISAAN_EXPLAIN_ADDENDUM_TH,
    ISAAN_TH_TO_EN_ADDENDUM,
    TH_TO_EN_SYSTEM_PROMPT,
    THAI_TONE_OUTPUT_ADDENDUM,
)

logger = logging.getLogger(__name__)


class TranslationDirection(str, Enum):
    """Supported bi-directional translation routes."""

    EN_TO_TH = "EN_TO_TH"
    TH_TO_EN = "TH_TO_EN"


ModelPresetId = Literal["fast", "balanced", "quality"]


@dataclass(frozen=True)
class ModelPreset:
    """Named runtime Gemini model & thinking-level preset."""

    id: ModelPresetId
    model: str
    thinking_level: str | None
    label_en: str
    label_th: str


MODEL_PRESETS: tuple[ModelPreset, ...] = (
    ModelPreset(
        id="fast",
        model="gemini-3.5-flash-lite",
        thinking_level=None,
        label_en="Fast (3.5 Flash-Lite)",
        label_th="เร็ว (3.5 Flash-Lite)",
    ),
    ModelPreset(
        id="balanced",
        model="gemini-3.5-flash",
        thinking_level="minimal",
        label_en="Balanced (3.5 Flash)",
        label_th="สมดุล (3.5 Flash)",
    ),
    ModelPreset(
        id="quality",
        model="gemini-3.8-flash",
        thinking_level="low",
        label_en="High Quality (3.8 Flash)",
        label_th="คุณภาพสูง (3.8 Flash)",
    ),
)
MODEL_PRESET_MAP: dict[str, ModelPreset] = {p.id: p for p in MODEL_PRESETS}


def infer_preset_for_model(model: str) -> ModelPresetId | None:
    """Return the preset ID matching ``model``, or ``None`` for a custom model."""
    cleaned = model.strip().lower()
    for preset in MODEL_PRESETS:
        if preset.model.lower() == cleaned:
            return preset.id
    return None


class GeminiTranslationSchema(BaseModel):
    """Structured JSON schema expected from Gemini translation calls."""

    translated_text: str = Field(..., min_length=1)
    cultural_note: str | None = None
    tone: str | None = None


class TranslationResult(BaseModel):
    """Final translation result returned to the API handler."""

    translated_text: str
    cultural_note: str | None = None
    tone: str | None = None
    is_fallback: bool = False


DecodeConfidence = Literal["high", "medium", "low"]


class GeminiDecodeSchema(BaseModel):
    """Structured JSON schema expected from Gemini broken-MT decode calls."""

    looks_machine_translated: bool
    confidence: DecodeConfidence
    likely_thai: str | None = None
    likely_english: str | None = None
    best_reading: str = Field(..., min_length=1)
    alternative_readings: list[str] = Field(default_factory=list)
    why_note: str | None = None
    clarifying_reply_th: str | None = None
    clarifying_reply_en: str | None = None


class DecodeResult(BaseModel):
    """Final decode result for reconstructing poor TH <-> EN machine translations."""

    source_lang: Literal["en", "th"] = "en"
    looks_machine_translated: bool = False
    confidence: DecodeConfidence = "low"
    likely_thai: str | None = None
    likely_english: str | None = None
    best_reading: str
    alternative_readings: list[str] = Field(default_factory=list)
    why_note: str | None = None
    clarifying_reply_th: str | None = None
    clarifying_reply_en: str | None = None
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


def format_contextual_input(
    text: str,
    context: str | None = None,
    sender_name: str | None = None,
) -> str:
    """Format message input with optional disambiguation context delimiters.

    Returns ``text`` unchanged when ``context`` is ``None`` or blank.
    """
    if not context or not context.strip():
        return text
    speaker_prefix = (
        f"{sender_name.strip()}: " if sender_name and sender_name.strip() else ""
    )
    return (
        f"{context.strip()}\n\n"
        "[CURRENT MESSAGE TO TRANSLATE ONLY]\n"
        f"{speaker_prefix}{text}"
    )


class MaiTranslator:
    """Async wrapper around ``google-genai`` for contextual translation and coaching."""

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        timeout_ms: int = 15000,
        thinking_level: str | None = None,
    ) -> None:
        """Initialize the Gemini GenAI client and model configuration."""
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )
        self._model = model
        self._thinking_config = self._build_thinking_config(thinking_level)

    @staticmethod
    def _build_thinking_config(
        thinking_level: str | None,
    ) -> types.ThinkingConfig | None:
        """Build a Gemini ``ThinkingConfig`` when a thinking level is configured."""
        if not thinking_level or not thinking_level.strip():
            return None
        level = types.ThinkingLevel[thinking_level.strip().upper()]
        return types.ThinkingConfig(thinking_level=level)

    def _resolve_model_and_thinking(
        self,
        model: str | None = None,
        thinking_level: str | None = None,
        use_override_thinking: bool = False,
    ) -> tuple[str, types.ThinkingConfig | None]:
        """Resolve effective model and thinking config for a single API call."""
        effective_model = model.strip() if model and model.strip() else self._model
        if use_override_thinking:
            effective_thinking = self._build_thinking_config(thinking_level)
        elif thinking_level is not None:
            effective_thinking = self._build_thinking_config(thinking_level)
        elif model is not None and effective_model != self._model:
            effective_thinking = None
        else:
            effective_thinking = self._thinking_config
        return effective_model, effective_thinking

    async def translate(
        self,
        text: str,
        direction: TranslationDirection,
        *,
        context: str | None = None,
        sender_name: str | None = None,
        isaan_mode: bool = False,
        tone_lang: Literal["en", "th"] = "en",
        model: str | None = None,
        thinking_level: str | None = None,
        use_override_thinking: bool = False,
    ) -> TranslationResult:
        """Translate a message between Thai and English with cultural nuance.

        When ``isaan_mode=True``, activates Isaan (Northeastern Thai / ภาษาอีสาน)
        dialect recognition (TH -> EN) and Isaan dialect output (EN -> TH).

        Falls back gracefully to returning the original text with ``is_fallback=True``
        when Gemini returns an API error, rate limit, or malformed payload.
        """
        if direction == TranslationDirection.TH_TO_EN:
            system_instruction = (
                f"{TH_TO_EN_SYSTEM_PROMPT}{ISAAN_TH_TO_EN_ADDENDUM}"
                if isaan_mode
                else TH_TO_EN_SYSTEM_PROMPT
            )
        else:
            system_instruction = (
                f"{EN_TO_TH_SYSTEM_PROMPT}{ISAAN_EN_TO_TH_ADDENDUM}"
                if isaan_mode
                else EN_TO_TH_SYSTEM_PROMPT
            )
        if tone_lang == "th":
            system_instruction = f"{system_instruction}{THAI_TONE_OUTPUT_ADDENDUM}"
        contents = format_contextual_input(
            text,
            context=context,
            sender_name=sender_name,
        )

        effective_model, effective_thinking = self._resolve_model_and_thinking(
            model=model,
            thinking_level=thinking_level,
            use_override_thinking=use_override_thinking,
        )

        try:
            config_kwargs: dict[str, object] = {
                "system_instruction": system_instruction,
                "response_mime_type": "application/json",
                "response_schema": GeminiTranslationSchema,
                "temperature": 0.3,
            }
            if effective_thinking is not None:
                config_kwargs["thinking_config"] = effective_thinking
            response = await self._client.aio.models.generate_content(
                model=effective_model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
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
        *,
        context: str | None = None,
        isaan_mode: bool = False,
        model: str | None = None,
        thinking_level: str | None = None,
        use_override_thinking: bool = False,
    ) -> str:
        """Explain cultural nuance, idioms, or subtext directly to the requester."""
        if requester_lang == "en":
            system_instruction = (
                f"{EXPLAIN_SYSTEM_PROMPT_EN}{ISAAN_EXPLAIN_ADDENDUM_EN}"
                if isaan_mode
                else EXPLAIN_SYSTEM_PROMPT_EN
            )
        else:
            system_instruction = (
                f"{EXPLAIN_SYSTEM_PROMPT_TH}{ISAAN_EXPLAIN_ADDENDUM_TH}"
                if isaan_mode
                else EXPLAIN_SYSTEM_PROMPT_TH
            )
        contents = (
            f"{context.strip()}\n\n[PHRASE OR MESSAGE TO EXPLAIN]\n{text}"
            if context and context.strip()
            else text
        )

        effective_model, effective_thinking = self._resolve_model_and_thinking(
            model=model,
            thinking_level=thinking_level,
            use_override_thinking=use_override_thinking,
        )

        try:
            config_kwargs: dict[str, object] = {
                "system_instruction": system_instruction,
                "temperature": 0.4,
            }
            if effective_thinking is not None:
                config_kwargs["thinking_config"] = effective_thinking
            response = await self._client.aio.models.generate_content(
                model=effective_model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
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

    async def decode(
        self,
        text: str,
        *,
        source_lang: Literal["en", "th"] = "en",
        context: str | None = None,
        isaan_mode: bool = False,
        model: str | None = None,
        thinking_level: str | None = None,
        use_override_thinking: bool = False,
    ) -> DecodeResult:
        """Reconstruct likely source text and intended meaning from poor TH <-> EN MT.

        - ``source_lang="en"``: decodes confusing English (poor TH -> EN) for English readers.
        - ``source_lang="th"``: decodes confusing Thai (poor EN -> TH) for Thai readers.
        """
        if source_lang == "th":
            system_instruction = (
                f"{DECODE_EN_TO_TH_SYSTEM_PROMPT}{ISAAN_DECODE_EN_TO_TH_ADDENDUM}"
                if isaan_mode
                else DECODE_EN_TO_TH_SYSTEM_PROMPT
            )
            target_header = "[TARGET THAI MESSAGE TO DECODE ONLY]"
        else:
            system_instruction = (
                f"{DECODE_SYSTEM_PROMPT}{ISAAN_DECODE_ADDENDUM}"
                if isaan_mode
                else DECODE_SYSTEM_PROMPT
            )
            target_header = "[TARGET ENGLISH MESSAGE TO DECODE ONLY]"

        contents = (
            f"{context.strip()}\n\n{target_header}\n{text}"
            if context and context.strip()
            else f"{target_header}\n{text}"
        )
        effective_model, effective_thinking = self._resolve_model_and_thinking(
            model=model,
            thinking_level=thinking_level,
            use_override_thinking=use_override_thinking,
        )

        try:
            config_kwargs: dict[str, object] = {
                "system_instruction": system_instruction,
                "response_mime_type": "application/json",
                "response_schema": GeminiDecodeSchema,
                "temperature": 0.2,
            }
            if effective_thinking is not None:
                config_kwargs["thinking_config"] = effective_thinking
            response = await self._client.aio.models.generate_content(
                model=effective_model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            raw_output = response.text
            if not raw_output or not raw_output.strip():
                raise ValueError("Gemini returned an empty decode response.")

            parsed = GeminiDecodeSchema.model_validate_json(
                _strip_json_fences(raw_output)
            )
            cleaned_alts = [
                alt.strip()
                for alt in parsed.alternative_readings
                if isinstance(alt, str) and alt.strip()
            ][:2]
            return DecodeResult(
                source_lang=source_lang,
                looks_machine_translated=parsed.looks_machine_translated,
                confidence=parsed.confidence,
                likely_thai=_clean_optional_text(parsed.likely_thai),
                likely_english=_clean_optional_text(parsed.likely_english),
                best_reading=parsed.best_reading.strip(),
                alternative_readings=cleaned_alts,
                why_note=_clean_optional_text(parsed.why_note),
                clarifying_reply_th=_clean_optional_text(parsed.clarifying_reply_th),
                clarifying_reply_en=_clean_optional_text(parsed.clarifying_reply_en),
                is_fallback=False,
            )
        except APIError as exc:
            logger.error(
                "Gemini API error during decode (%s, status=%s): %s",
                source_lang,
                getattr(exc, "code", "unknown"),
                exc,
            )
        except (ValidationError, ValueError) as exc:
            logger.error("Failed to parse Gemini structured decode output: %s", exc)
        except Exception:
            logger.exception("Unexpected error during decode (%s).", source_lang)

        return DecodeResult(
            source_lang=source_lang,
            looks_machine_translated=False,
            confidence="low",
            likely_thai=None,
            likely_english=None,
            best_reading=text,
            alternative_readings=[],
            why_note=None,
            clarifying_reply_th=None,
            clarifying_reply_en=None,
            is_fallback=True,
        )

    async def summarize_context(
        self,
        existing_summary: str | None,
        turns: list[ChatTurn],
        *,
        summary_lang: Literal["en", "th"] = "en",
    ) -> str | None:
        """Compress recent turns into a compact Tier-2 relationship/topic profile."""
        if not turns:
            return existing_summary

        turn_lines = [format_turn_line(turn) for turn in turns]

        parts: list[str] = []
        if existing_summary and existing_summary.strip():
            parts.append(f"[EXISTING SUMMARY]\n{existing_summary.strip()}")
        parts.append("[RECENT TURNS]\n" + "\n".join(turn_lines))
        contents = "\n\n".join(parts)
        system_instruction = (
            CONTEXT_SUMMARY_SYSTEM_PROMPT_TH
            if summary_lang == "th"
            else CONTEXT_SUMMARY_SYSTEM_PROMPT
        )

        try:
            config_kwargs: dict[str, object] = {
                "system_instruction": system_instruction,
                "temperature": 0.2,
            }
            if self._thinking_config is not None:
                config_kwargs["thinking_config"] = self._thinking_config
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=contents,
                config=types.GenerateContentConfig(**config_kwargs),
            )
            summary = (response.text or "").strip()
            if summary:
                return summary
        except APIError as exc:
            logger.warning(
                "Gemini API error during context summarization (status=%s): %s",
                getattr(exc, "code", "unknown"),
                exc,
            )
        except Exception:
            logger.exception("Unexpected error during context summarization.")

        return existing_summary
