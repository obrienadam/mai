"""FastAPI entry point and Web App API for Mai."""

from collections import OrderedDict
from contextlib import asynccontextmanager
import hmac
import logging
from pathlib import Path
from typing import Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import get_settings
from app.context import AdaptiveContextManager, ChatTurn
from app.parser import CommandType, detect_translation_direction
from app.translator import (
    MODEL_PRESET_MAP,
    MODEL_PRESETS,
    DecodeConfidence,
    DecodeResult,
    MaiTranslator,
    ModelPreset,
    TranslationDirection,
    infer_preset_for_model,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _configure_logging(level_name: str) -> None:
    """Configure application-wide structured logging."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


class DialectPreferenceStore:
    """Bounded per-chat and default dialect preferences (e.g., Isaan mode)."""

    def __init__(self, default_isaan: bool = False, max_chats: int = 500) -> None:
        self.default_isaan = default_isaan
        self.max_chats = max_chats
        self._chat_isaan: OrderedDict[str, bool] = OrderedDict()

    def is_isaan_enabled(self, chat_id: str | None = None) -> bool:
        """Return whether Isaan dialect mode is active for ``chat_id``."""
        if chat_id and chat_id in self._chat_isaan:
            self._chat_isaan.move_to_end(chat_id)
            return self._chat_isaan[chat_id]
        return self.default_isaan

    def set_isaan(self, enabled: bool, chat_id: str | None = None) -> bool:
        """Enable or disable Isaan dialect mode for ``chat_id`` or globally."""
        if chat_id:
            self._chat_isaan[chat_id] = enabled
            self._chat_isaan.move_to_end(chat_id)
            while len(self._chat_isaan) > self.max_chats:
                self._chat_isaan.popitem(last=False)
        else:
            self.default_isaan = enabled
        return enabled


class ModelPreferenceStore:
    """Bounded per-chat and default runtime model preset preferences."""

    def __init__(
        self,
        default_model: str = "gemini-3.5-flash-lite",
        default_thinking_level: str | None = None,
        max_chats: int = 500,
    ) -> None:
        self.default_model = default_model
        self.default_thinking_level = default_thinking_level
        self.default_preset: str | None = infer_preset_for_model(default_model)
        self.max_chats = max_chats
        self._chat_presets: OrderedDict[str, str] = OrderedDict()

    def resolve(
        self,
        chat_id: str | None = None,
        override_preset: str | None = None,
    ) -> tuple[str | None, str, str | None, bool]:
        """Return ``(preset_id, model, thinking_level, is_override)``."""
        if override_preset is not None:
            cleaned = override_preset.strip().lower()
            preset = MODEL_PRESET_MAP.get(cleaned)
            if preset is None:
                raise ValueError(
                    f"Unknown model preset '{override_preset}'. "
                    f"Valid options: {', '.join(MODEL_PRESET_MAP)}."
                )
            return preset.id, preset.model, preset.thinking_level, True

        if chat_id and chat_id in self._chat_presets:
            self._chat_presets.move_to_end(chat_id)
            preset_id = self._chat_presets[chat_id]
            preset = MODEL_PRESET_MAP[preset_id]
            return preset.id, preset.model, preset.thinking_level, True

        if self.default_preset and self.default_preset in MODEL_PRESET_MAP:
            preset = MODEL_PRESET_MAP[self.default_preset]
            is_changed = (
                preset.model != self.default_model
                or preset.thinking_level != self.default_thinking_level
            )
            if is_changed:
                return preset.id, preset.model, preset.thinking_level, True
            return preset.id, self.default_model, self.default_thinking_level, False

        return None, self.default_model, self.default_thinking_level, False

    def set_preset(self, preset_id: str, chat_id: str | None = None) -> ModelPreset:
        """Select a named model preset for ``chat_id`` or globally."""
        cleaned = preset_id.strip().lower()
        preset = MODEL_PRESET_MAP.get(cleaned)
        if preset is None:
            raise ValueError(
                f"Unknown model preset '{preset_id}'. "
                f"Valid options: {', '.join(MODEL_PRESET_MAP)}."
            )
        if chat_id:
            self._chat_presets[chat_id] = preset.id
            self._chat_presets.move_to_end(chat_id)
            while len(self._chat_presets) > self.max_chats:
                self._chat_presets.popitem(last=False)
        else:
            self.default_preset = preset.id
        return preset

    @staticmethod
    def list_presets() -> list[dict[str, str | None]]:
        """Serialize available runtime presets for API/UI consumers."""
        return [
            {
                "id": p.id,
                "model": p.model,
                "thinking_level": p.thinking_level,
                "label_en": p.label_en,
                "label_th": p.label_th,
            }
            for p in MODEL_PRESETS
        ]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize settings, adaptive context memory, and Gemini translator."""
    settings = get_settings()
    _configure_logging(settings.log_level)

    app.state.settings = settings
    app.state.translator = MaiTranslator(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
        timeout_ms=settings.gemini_timeout_ms,
        thinking_level=settings.gemini_thinking_level,
    )
    app.state.context_manager = AdaptiveContextManager(
        session_gap_seconds=settings.context_session_gap_seconds,
        max_substantive_turns=settings.context_max_substantive_turns,
        max_context_chars=settings.context_max_chars,
        summary_interval=settings.context_summary_interval,
    )
    app.state.dialect_prefs = DialectPreferenceStore(
        default_isaan=settings.isaan_dialect_enabled,
    )
    app.state.model_prefs = ModelPreferenceStore(
        default_model=settings.gemini_model,
        default_thinking_level=settings.gemini_thinking_level,
    )

    logger.info(
        "Mai translation service started (model=%s, thinking_level=%s, isaan_default=%s).",
        settings.gemini_model,
        settings.gemini_thinking_level or "default",
        settings.isaan_dialect_enabled,
    )
    yield
    logger.info("Mai translation service shutting down.")


app = FastAPI(
    title="Mai Cultural Translator",
    version="2.1.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def verify_api_key(request: Request) -> None:
    """Enforce ``X-API-Key`` when ``MAI_API_KEY`` is configured."""
    settings = getattr(request.app.state, "settings", None)
    expected_key = getattr(settings, "mai_api_key", None)
    if not expected_key:
        return
    provided = request.headers.get("x-api-key") or ""
    if not hmac.compare_digest(provided, expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )


class WebMessageRequest(BaseModel):
    """Structured menu-driven payload for the standalone Mai Web UI."""

    text: str = Field(default="", max_length=4000)
    mode: Literal["translate", "explain", "decode", "context"] = "translate"
    target_lang: Literal["auto", "en", "th"] = "auto"
    ui_lang: Literal["en", "th"] = "en"
    quoted_text: str | None = Field(default=None, max_length=4000)
    chat_id: str | None = Field(default=None, max_length=256)
    sender_id: str | None = Field(default=None, max_length=256)
    sender_name: str | None = Field(default=None, max_length=128)
    timestamp: float | None = None
    isaan_mode: bool | None = None
    model_preset: str | None = None


class ContextResetRequest(BaseModel):
    """Optional chat target for clearing adaptive context memory."""

    chat_id: str | None = None


class DialectSettingsRequest(BaseModel):
    """Toggle Isaan dialect mode for a specific chat or globally."""

    enabled: bool
    chat_id: str | None = None


class ModelSettingsRequest(BaseModel):
    """Select a runtime model preset for a specific chat or globally."""

    preset: Literal["fast", "balanced", "quality"]
    chat_id: str | None = None


class MessageResponse(BaseModel):
    """Processed reply and routing metadata returned to the Web UI."""

    should_reply: bool = True
    reply_text: str | None = None
    command: CommandType | None = None
    direction: TranslationDirection | None = None
    output_lang: Literal["en", "th"] | None = None
    payload: str = ""
    cultural_note: str | None = None
    tone: str | None = None
    is_fallback: bool = False
    isaan_mode: bool = False
    model_preset: str | None = None
    model: str | None = None
    decode_confidence: DecodeConfidence | None = None
    looks_machine_translated: bool | None = None
    likely_thai: str | None = None
    likely_english: str | None = None
    alternative_readings: list[str] = Field(default_factory=list)
    clarifying_reply_th: str | None = None
    clarifying_reply_en: str | None = None


def _detect_decode_source_lang(text: str) -> Literal["en", "th"]:
    """Detect whether a Decode input is broken Thai (EN->TH MT) or broken English (TH->EN MT)."""
    direction, _ = detect_translation_direction(text, fallback_lang="th")
    return "th" if direction == TranslationDirection.TH_TO_EN else "en"


def _resolve_decode_model(
    active_preset: str | None,
    active_model: str | None,
    active_thinking: str | None,
) -> tuple[str, str, str]:
    """Ensure Decode always uses at least balanced (gemini-3.5-flash, low thinking)."""
    if active_preset == "quality" or active_model == MODEL_PRESET_MAP["quality"].model:
        q = MODEL_PRESET_MAP["quality"]
        return q.id, q.model, "low"
    if (
        active_model
        and active_preset is None
        and "lite" not in active_model.lower()
    ):
        return "custom", active_model, active_thinking or "low"
    b = MODEL_PRESET_MAP["balanced"]
    return b.id, b.model, "low"


def _format_decode_reply(result: DecodeResult) -> str:
    """Format a structured ``DecodeResult`` into a clean Web UI reply."""
    if result.source_lang == "th":
        if result.is_fallback:
            return (
                f"{result.best_reading}\n"
                "⚠️ ระบบแกะคำแปลขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ"
            )
        if not result.looks_machine_translated:
            note = (
                result.why_note
                or "ข้อความนี้เป็นภาษาไทยที่ชัดเจนดีอยู่แล้ว ไม่พบร่องรอยการแปลเพี้ยนค่ะ"
            )
            return f"{result.best_reading}\n💡 หมายเหตุ: {note}"

        lines = [result.best_reading]
        if result.likely_english:
            lines.append(f"🇬🇧 น่าจะมาจากภาษาอังกฤษ: {result.likely_english}")
        if result.alternative_readings:
            lines.append(f"🔀 หรืออาจจะหมายถึง: {' / '.join(result.alternative_readings)}")
        if result.why_note:
            lines.append(f"💡 หมายเหตุ: {result.why_note}")
        if result.clarifying_reply_en:
            lines.append(f"💬 ถามกลับเป็นภาษาอังกฤษ: {result.clarifying_reply_en}")
        return "\n".join(lines)

    if result.is_fallback:
        return (
            f"{result.best_reading}\n"
            "⚠️ Decode temporarily unavailable — original message shown above."
        )

    if not result.looks_machine_translated:
        note = (
            result.why_note
            or "Looks like clear English — no obvious Thai machine-translation error detected."
        )
        return f"{result.best_reading}\n💡 Note: {note}"

    lines = [result.best_reading]
    if result.likely_thai:
        lines.append(f"🇹🇭 Likely Thai: {result.likely_thai}")
    if result.alternative_readings:
        lines.append(f"🔀 Or possibly: {' / '.join(result.alternative_readings)}")
    if result.why_note:
        lines.append(f"💡 Note: {result.why_note}")
    if result.clarifying_reply_th:
        lines.append(f"💬 Ask in Thai: {result.clarifying_reply_th}")
    return "\n".join(lines)


def _infer_web_speaker_name(
    payload: WebMessageRequest,
    *,
    inferred_role: Literal["Me", "Partner"],
) -> str:
    """Infer a lightweight Me/Partner role label for Web UI turns lacking sender_name."""
    if payload.sender_name and payload.sender_name.strip():
        return payload.sender_name.strip()
    return inferred_role


def _resolve_model_selection(
    model_prefs: ModelPreferenceStore | None,
    chat_id: str | None,
    override_preset: str | None,
) -> tuple[str | None, str | None, str | None, bool]:
    """Resolve ``(preset_id, model_name, thinking_level, is_override)`` or raise 400."""
    if model_prefs is None:
        if override_preset is not None:
            cleaned = override_preset.strip().lower()
            preset = MODEL_PRESET_MAP.get(cleaned)
            if preset is None:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Unknown model preset '{override_preset}'. "
                        f"Valid options: {', '.join(MODEL_PRESET_MAP)}."
                    ),
                )
            return preset.id, preset.model, preset.thinking_level, True
        return None, None, None, False
    try:
        return model_prefs.resolve(chat_id=chat_id, override_preset=override_preset)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


async def _resolve_prompt_context(
    context_manager: AdaptiveContextManager | None,
    translator: MaiTranslator,
    chat_id: str | None,
    quoted_text: str | None,
    payload_text: str,
    timestamp: float | None,
    enable_summary: bool,
    summary_lang: Literal["en", "th"] = "en",
) -> str | None:
    """Refresh Tier-2 summary if due and assemble the formatted context prompt."""
    if context_manager is None or not chat_id:
        return None

    if enable_summary:
        async def _summarize(
            existing_summary: str | None, turns: list[ChatTurn]
        ) -> str | None:
            if summary_lang == "th":
                return await translator.summarize_context(
                    existing_summary, turns, summary_lang="th"
                )
            return await translator.summarize_context(existing_summary, turns)

        await context_manager.maybe_update_summary(
            chat_id,
            _summarize,
            now=timestamp,
        )

    effective_quoted = (
        quoted_text
        if quoted_text and quoted_text.strip() and quoted_text.strip() != payload_text
        else None
    )
    snapshot = context_manager.get_context_window(
        chat_id,
        now=timestamp,
        quoted_text=effective_quoted,
    )
    return snapshot.format_for_prompt()


async def process_web_message(
    payload: WebMessageRequest,
    translator: MaiTranslator,
    context_manager: AdaptiveContextManager | None = None,
    dialect_prefs: DialectPreferenceStore | None = None,
    enable_summary: bool = True,
    model_prefs: ModelPreferenceStore | None = None,
) -> MessageResponse:
    """Process a structured, menu-driven Web UI request."""
    inline_text = payload.text.strip()
    cleaned_quote = (payload.quoted_text or "").strip()
    effective_text = inline_text or cleaned_quote
    from_quote = not inline_text and bool(cleaned_quote)

    if not effective_text:
        empty_detail = (
            "กรุณาพิมพ์ข้อความหรือวางข้อความอ้างอิงนะคะ"
            if payload.ui_lang == "th"
            else "Please enter text or quote a message."
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=empty_detail,
        )

    effective_isaan = (
        payload.isaan_mode
        if payload.isaan_mode is not None
        else (
            dialect_prefs.is_isaan_enabled(chat_id=payload.chat_id)
            if dialect_prefs is not None
            else False
        )
    )
    active_preset, active_model, active_thinking, is_model_override = (
        _resolve_model_selection(
            model_prefs,
            chat_id=payload.chat_id,
            override_preset=payload.model_preset,
        )
    )

    if payload.mode == "context":
        if context_manager is not None and payload.chat_id:
            context_manager.record_turn(
                payload.chat_id,
                effective_text,
                sender_id=payload.sender_id or "unknown",
                sender_name=payload.sender_name,
                timestamp=payload.timestamp,
            )
        return MessageResponse(
            should_reply=False,
            payload=effective_text,
            isaan_mode=effective_isaan,
        )

    if payload.mode == "explain":
        if payload.target_lang == "auto":
            _, explain_lang = detect_translation_direction(
                effective_text, fallback_lang="en"
            )
        else:
            explain_lang = payload.target_lang

        context_str = await _resolve_prompt_context(
            context_manager=context_manager,
            translator=translator,
            chat_id=payload.chat_id,
            quoted_text=payload.quoted_text,
            payload_text=effective_text,
            timestamp=payload.timestamp,
            enable_summary=enable_summary,
            summary_lang=payload.ui_lang,
        )
        explain_kwargs: dict[str, object] = {}
        if context_str is not None:
            explain_kwargs["context"] = context_str
        if effective_isaan:
            explain_kwargs["isaan_mode"] = True
        if is_model_override and active_model is not None:
            explain_kwargs["model"] = active_model
            explain_kwargs["thinking_level"] = active_thinking
            explain_kwargs["use_override_thinking"] = True
        explanation = await translator.explain(
            effective_text,
            explain_lang,
            **explain_kwargs,
        )
        return MessageResponse(
            should_reply=True,
            reply_text=explanation,
            command=CommandType.EXPLAIN,
            direction=None,
            output_lang=explain_lang,
            payload=effective_text,
            isaan_mode=effective_isaan,
            model_preset=active_preset,
            model=active_model,
        )

    if payload.mode == "decode":
        decode_source_lang = _detect_decode_source_lang(effective_text)
        context_str = await _resolve_prompt_context(
            context_manager=context_manager,
            translator=translator,
            chat_id=payload.chat_id,
            quoted_text=payload.quoted_text,
            payload_text=effective_text,
            timestamp=payload.timestamp,
            enable_summary=enable_summary,
            summary_lang=payload.ui_lang,
        )
        decode_preset, decode_model, decode_thinking = _resolve_decode_model(
            active_preset, active_model, active_thinking
        )
        decode_kwargs: dict[str, object] = {
            "source_lang": decode_source_lang,
            "model": decode_model,
            "thinking_level": decode_thinking,
            "use_override_thinking": True,
        }
        if context_str is not None:
            decode_kwargs["context"] = context_str
        if effective_isaan:
            decode_kwargs["isaan_mode"] = True
        decode_result = await translator.decode(effective_text, **decode_kwargs)

        if context_manager is not None and payload.chat_id:
            decoded_note = (
                f"[decoded: {decode_result.best_reading}]"
                if (
                    not decode_result.is_fallback
                    and decode_result.looks_machine_translated
                    and decode_result.confidence == "high"
                )
                else None
            )
            if from_quote:
                if decoded_note:
                    context_manager.attach_translation(
                        payload.chat_id, effective_text, decoded_note
                    )
            else:
                context_manager.record_turn(
                    payload.chat_id,
                    effective_text,
                    sender_id=payload.sender_id or "unknown",
                    sender_name=_infer_web_speaker_name(
                        payload, inferred_role="Partner"
                    ),
                    timestamp=payload.timestamp,
                    translated_text=decoded_note,
                )

        return MessageResponse(
            should_reply=True,
            reply_text=_format_decode_reply(decode_result),
            command=CommandType.DECODE,
            direction=None,
            output_lang=decode_source_lang,
            payload=effective_text,
            cultural_note=decode_result.why_note,
            is_fallback=decode_result.is_fallback,
            isaan_mode=effective_isaan,
            model_preset=decode_preset,
            model=decode_model,
            decode_confidence=decode_result.confidence,
            looks_machine_translated=decode_result.looks_machine_translated,
            likely_thai=decode_result.likely_thai,
            likely_english=decode_result.likely_english,
            alternative_readings=decode_result.alternative_readings,
            clarifying_reply_th=decode_result.clarifying_reply_th,
            clarifying_reply_en=decode_result.clarifying_reply_en,
        )

    if payload.target_lang == "th":
        direction = TranslationDirection.EN_TO_TH
        output_lang: Literal["en", "th"] = "th"
    elif payload.target_lang == "en":
        direction = TranslationDirection.TH_TO_EN
        output_lang = "en"
    else:
        direction, output_lang = detect_translation_direction(
            effective_text, fallback_lang="th"
        )

    is_outgoing_user_turn = (
        direction == TranslationDirection.TH_TO_EN
        if payload.ui_lang == "th"
        else direction == TranslationDirection.EN_TO_TH
    )
    inferred_speaker = _infer_web_speaker_name(
        payload,
        inferred_role="Me" if is_outgoing_user_turn else "Partner",
    )

    context_str = await _resolve_prompt_context(
        context_manager=context_manager,
        translator=translator,
        chat_id=payload.chat_id,
        quoted_text=payload.quoted_text,
        payload_text=effective_text,
        timestamp=payload.timestamp,
        enable_summary=enable_summary,
        summary_lang=payload.ui_lang,
    )
    translate_kwargs: dict[str, object] = {}
    if context_str is not None:
        translate_kwargs["context"] = context_str
        translate_kwargs["sender_name"] = inferred_speaker
    if effective_isaan:
        translate_kwargs["isaan_mode"] = True
    if payload.ui_lang == "th":
        translate_kwargs["tone_lang"] = "th"
    if is_model_override and active_model is not None:
        translate_kwargs["model"] = active_model
        translate_kwargs["thinking_level"] = active_thinking
        translate_kwargs["use_override_thinking"] = True

    result = await translator.translate(
        effective_text,
        direction,
        **translate_kwargs,
    )

    if context_manager is not None and payload.chat_id:
        translated = result.translated_text if not result.is_fallback else None
        if from_quote:
            if translated:
                context_manager.attach_translation(
                    payload.chat_id, effective_text, translated
                )
        else:
            context_manager.record_turn(
                payload.chat_id,
                effective_text,
                sender_id=payload.sender_id or "unknown",
                sender_name=inferred_speaker,
                timestamp=payload.timestamp,
                translated_text=translated,
            )

    outbound_text = result.translated_text
    if result.is_fallback:
        fallback_note = (
            "\n⚠️ Translation temporarily unavailable — original message shown above."
            if direction == TranslationDirection.TH_TO_EN
            else "\n⚠️ ระบบแปลภาษาขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ"
        )
        outbound_text = f"{outbound_text}{fallback_note}"
    elif result.cultural_note:
        note_prefix = (
            "💡 Note:"
            if direction == TranslationDirection.TH_TO_EN
            else "💡 หมายเหตุ:"
        )
        outbound_text = f"{outbound_text}\n{note_prefix} {result.cultural_note}"

    return MessageResponse(
        should_reply=True,
        reply_text=outbound_text,
        command=CommandType.TRANSLATE,
        direction=direction,
        output_lang=output_lang,
        payload=effective_text,
        cultural_note=result.cultural_note,
        tone=result.tone,
        is_fallback=result.is_fallback,
        isaan_mode=effective_isaan,
        model_preset=active_preset,
        model=active_model,
    )


@app.api_route("/", methods=["GET", "HEAD"])
async def web_console() -> FileResponse:
    """Serve the self-contained Mai Web UI."""
    return FileResponse(
        STATIC_DIR / "index.html",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    """Serve the Mai icon for browser tabs."""
    return FileResponse(STATIC_DIR / "mai-icon.svg", media_type="image/svg+xml")


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok", "service": "mai-translator"}


@app.post(
    "/api/web",
    response_model=MessageResponse,
    dependencies=[Depends(verify_api_key)],
)
async def web_app_message(
    payload: WebMessageRequest,
    request: Request,
) -> MessageResponse:
    """Process a structured menu-driven request from the Mai Web UI."""
    translator: MaiTranslator = request.app.state.translator
    context_manager: AdaptiveContextManager | None = getattr(
        request.app.state, "context_manager", None
    )
    dialect_prefs: DialectPreferenceStore | None = getattr(
        request.app.state, "dialect_prefs", None
    )
    model_prefs: ModelPreferenceStore | None = getattr(
        request.app.state, "model_prefs", None
    )
    settings = getattr(request.app.state, "settings", None)
    enable_summary = settings.context_enable_summary if settings else True
    return await process_web_message(
        payload,
        translator,
        context_manager=context_manager,
        dialect_prefs=dialect_prefs,
        enable_summary=enable_summary,
        model_prefs=model_prefs,
    )


@app.get("/api/dialect", dependencies=[Depends(verify_api_key)])
async def get_dialect_settings(
    request: Request,
    chat_id: str | None = Query(default=None),
) -> dict[str, bool | str | None]:
    """Return the active Isaan dialect setting for ``chat_id`` or globally."""
    dialect_prefs: DialectPreferenceStore | None = getattr(
        request.app.state, "dialect_prefs", None
    )
    enabled = (
        dialect_prefs.is_isaan_enabled(chat_id=chat_id)
        if dialect_prefs is not None
        else False
    )
    return {"isaan_mode": enabled, "chat_id": chat_id}


@app.post("/api/dialect", dependencies=[Depends(verify_api_key)])
async def update_dialect_settings(
    payload: DialectSettingsRequest,
    request: Request,
) -> dict[str, str | bool | None]:
    """Enable or disable Isaan dialect mode for ``chat_id`` or globally."""
    dialect_prefs: DialectPreferenceStore | None = getattr(
        request.app.state, "dialect_prefs", None
    )
    if dialect_prefs is None:
        dialect_prefs = DialectPreferenceStore()
        request.app.state.dialect_prefs = dialect_prefs
    enabled = dialect_prefs.set_isaan(payload.enabled, chat_id=payload.chat_id)
    return {"status": "ok", "isaan_mode": enabled, "chat_id": payload.chat_id}


@app.get("/api/model", dependencies=[Depends(verify_api_key)])
async def get_model_settings(
    request: Request,
    chat_id: str | None = Query(default=None),
) -> dict[str, object]:
    """Return the active runtime model preset and available presets."""
    model_prefs: ModelPreferenceStore | None = getattr(
        request.app.state, "model_prefs", None
    )
    if model_prefs is None:
        settings = getattr(request.app.state, "settings", None)
        model_prefs = ModelPreferenceStore(
            default_model=getattr(settings, "gemini_model", "gemini-3.5-flash-lite"),
            default_thinking_level=getattr(settings, "gemini_thinking_level", None),
        )
        request.app.state.model_prefs = model_prefs
    preset_id, model_name, thinking_level, _ = model_prefs.resolve(chat_id=chat_id)
    return {
        "preset": preset_id,
        "model": model_name,
        "thinking_level": thinking_level,
        "chat_id": chat_id,
        "presets": model_prefs.list_presets(),
    }


@app.post("/api/model", dependencies=[Depends(verify_api_key)])
async def update_model_settings(
    payload: ModelSettingsRequest,
    request: Request,
) -> dict[str, object]:
    """Select a runtime model preset for ``chat_id`` or globally."""
    model_prefs: ModelPreferenceStore | None = getattr(
        request.app.state, "model_prefs", None
    )
    if model_prefs is None:
        settings = getattr(request.app.state, "settings", None)
        model_prefs = ModelPreferenceStore(
            default_model=getattr(settings, "gemini_model", "gemini-3.5-flash-lite"),
            default_thinking_level=getattr(settings, "gemini_thinking_level", None),
        )
        request.app.state.model_prefs = model_prefs
    preset = model_prefs.set_preset(payload.preset, chat_id=payload.chat_id)
    return {
        "status": "ok",
        "preset": preset.id,
        "model": preset.model,
        "thinking_level": preset.thinking_level,
        "chat_id": payload.chat_id,
    }


@app.get("/api/context", dependencies=[Depends(verify_api_key)])
async def get_context_state(
    request: Request,
    chat_id: str = Query(..., min_length=1, max_length=256),
    now: float | None = Query(default=None),
) -> dict[str, object]:
    """Return the active context snapshot (turns + rolling summary) for ``chat_id``."""
    context_manager: AdaptiveContextManager | None = getattr(
        request.app.state, "context_manager", None
    )
    if context_manager is None:
        return {
            "chat_id": chat_id,
            "summary": None,
            "turn_count": 0,
            "substantive_count": 0,
            "turns": [],
        }
    snapshot = context_manager.get_context_window(chat_id, now=now)
    return {
        "chat_id": chat_id,
        "summary": snapshot.summary,
        "turn_count": len(snapshot.recent_turns),
        "substantive_count": sum(1 for t in snapshot.recent_turns if not t.is_noise),
        "turns": [t.model_dump() for t in snapshot.recent_turns],
    }


@app.post("/api/context/reset", dependencies=[Depends(verify_api_key)])
async def reset_context(
    request: Request,
    payload: ContextResetRequest | None = Body(default=None),
) -> dict[str, str | None]:
    """Clear stored conversation context for one chat or all chats."""
    context_manager: AdaptiveContextManager | None = getattr(
        request.app.state, "context_manager", None
    )
    chat_id = payload.chat_id if payload is not None else None
    if context_manager is not None:
        context_manager.clear(chat_id)
    return {"status": "ok", "chat_id": chat_id}
