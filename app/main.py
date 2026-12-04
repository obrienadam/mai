"""FastAPI entry point and message routing API for Mai."""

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
from app.context import AdaptiveContextManager
from app.parser import (
    CommandType,
    detect_translation_direction,
    parse_incoming_message,
)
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

    def toggle_isaan(self, chat_id: str | None = None) -> bool:
        """Flip Isaan dialect mode for ``chat_id`` (or globally) and return new state."""
        return self.set_isaan(not self.is_isaan_enabled(chat_id), chat_id=chat_id)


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
        """Return ``(preset_id, model, thinking_level, is_override)``.

        ``is_override`` is True when the resolved config comes from an explicit
        per-request or per-chat preset selection (or updated global preset)
        rather than the initial startup ``.env`` defaults.
        """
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
    title="Mai Cultural WhatsApp Translator",
    version="2.0.0",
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


class MessageRequest(BaseModel):
    """Inbound payload for the Baileys WhatsApp bridge and command test API."""

    body: str = Field(..., max_length=4000)
    quoted_text: str | None = Field(default=None, max_length=4000)
    is_group: bool = False
    chat_id: str | None = Field(default=None, max_length=256)
    sender_id: str | None = Field(default=None, max_length=256)
    sender_name: str | None = Field(default=None, max_length=128)
    timestamp: float | None = None
    isaan_mode: bool | None = None
    model_preset: str | None = None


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
    """Processed reply and routing metadata returned to the bridge or test UI."""

    should_reply: bool = True
    reply_text: str | None = None
    command: CommandType | None = None
    direction: TranslationDirection | None = None
    output_lang: Literal["en", "th"] | None = None
    payload: str = ""
    used_handle: str | None = None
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


def format_welcome_message() -> str:
    """Return a concise bilingual greeting when Mai is added to a group chat."""
    return (
        "Hi everyone! I'm Mai — your Thai ⇄ English cultural translator.\n"
        "สวัสดีทุกคนค่ะ ใหม่ (Mai) พร้อมช่วยแปลและอธิบายวัฒนธรรมไทย ⇄ อังกฤษนะคะ\n\n"
        "• @Mai <text> or @ใหม่ <ข้อความ> (or swipe-reply) → Auto-translate Thai ⇄ English\n"
        "• @Mai to thai / @Mai to en → Force target language\n"
        "• @Mai isaan on/off or @ใหม่ อีสาน เปิด/ปิด → Toggle Isaan dialect (ภาษาอีสาน)\n"
        "• @Mai model fast/balanced/quality → Switch translation speed vs. quality\n"
        "• @Mai decode [text] → Unscramble confusing Thai→EN machine translations\n"
        "• @Mai explain / @ใหม่ อธิบาย → Explain cultural nuance & idioms\n"
        "• @Mai help / @ใหม่ ช่วย → Full command list"
    )


def format_help_message(output_lang: Literal["en", "th"]) -> str:
    """Return a WhatsApp-friendly command reference in English or Thai."""
    if output_lang == "th":
        return (
            "สวัสดีค่ะ ใหม่ (Mai) พร้อมช่วยแปลและอธิบายวัฒนธรรมไทย ⇄ อังกฤษนะคะ\n\n"
            "• @ใหม่ <ข้อความ> หรือ @Mai <ข้อความ> (หรือกดตอบกลับ) — แปลอัตโนมัติ ไทย ⇄ อังกฤษ พร้อมหมายเหตุวัฒนธรรม\n"
            "• @ใหม่ แปลเป็นไทย / @Mai to thai — ระบุให้แปลเป็นภาษาไทย\n"
            "• @ใหม่ แปลเป็นอังกฤษ / @Mai to en — ระบุให้แปลเป็นภาษาอังกฤษ\n"
            "• @ใหม่ อีสาน เปิด / ปิด (หรือ @Mai isaan on / off) — เปิด/ปิดโหมดแปลภาษาอีสาน\n"
            "• @ใหม่ โมเดล เร็ว / สมดุล / คุณภาพสูง (หรือ @Mai model fast / balanced / quality) — สลับความเร็วและคุณภาพของโมเดล\n"
            "• @Mai decode <ข้อความ> (หรือกดตอบกลับ) — แกะข้อความภาษาอังกฤษที่แปลจากภาษาไทยมาเพี้ยน\n"
            "• @ใหม่ อธิบาย <สำนวน/ประโยค> (หรือกดตอบกลับ) — อธิบายความหมายแฝงเป็นภาษาไทย\n"
            "• @Mai explain <คำ/ประโยค> (หรือกดตอบกลับ) — อธิบายวัฒนธรรมและน้ำเสียงเป็นภาษาอังกฤษ\n"
            "• @ใหม่ ช่วย / @Mai help — แสดงคู่มือการใช้งานนี้"
        )
    return (
        "Hi! I'm Mai — your culturally aware Thai ⇄ English WhatsApp translator.\n\n"
        "• @Mai <text> or @ใหม่ <text> (or swipe-reply) — Auto-translate Thai ⇄ English with cultural notes\n"
        "• @Mai to thai <text> / @Mai translate to thai <text> — Force English → Thai\n"
        "• @Mai to en <text> / @Mai translate to en <text> — Force Thai → English\n"
        "• @Mai isaan on / off / status (or @ใหม่ อีสาน เปิด / ปิด) — Toggle Isaan dialect (ภาษาอีสาน) translations\n"
        "• @Mai model fast / balanced / quality / status (or @ใหม่ โมเดล) — Switch Gemini model preset\n"
        "• @Mai decode [text] (or reply to a message) — Decode confusing Thai → English machine translations\n"
        "• @Mai explain [phrase] (or reply to a message) — Cultural nuance & slang coaching in English\n"
        "• @ใหม่ อธิบาย [phrase] (or reply to a message) — Cultural & idiom breakdown in Thai\n"
        "• @Mai help / @ใหม่ ช่วย — Show this command guide"
    )


def format_isaan_status_message(
    enabled: bool,
    output_lang: Literal["en", "th"],
    *,
    is_status_only: bool = False,
) -> str:
    """Return a confirmation or status message for the Isaan dialect toggle."""
    if output_lang == "th":
        if is_status_only:
            state_th = "เปิดอยู่ 🌾" if enabled else "ปิดอยู่"
            return (
                f"สถานะโหมดภาษาอีสานตอนนี้: {state_th}\n"
                "พิมพ์ @ใหม่ อีสาน เปิด หรือ @ใหม่ อีสาน ปิด เพื่อสลับโหมดได้นะคะ"
            )
        if enabled:
            return (
                "เปิดโหมดภาษาอีสานเรียบร้อยแล้วเด้อ! 🌾\n"
                "ใหม่จะช่วยแปลภาษาอีสานเป็นอังกฤษ และแปลภาษาอังกฤษเป็นภาษาอีสานให้นะคะ "
                "พิมพ์ @ใหม่ อีสาน ปิด เพื่อกลับไปใช้ภาษากลางได้ทุกเมื่อค่ะ"
            )
        return (
            "ปิดโหมดภาษาอีสานแล้วนะคะ\n"
            "กลับมาแปลภาษาไทยกลาง ⇄ อังกฤษตามปกติค่ะ "
            "พิมพ์ @ใหม่ อีสาน เปิด เพื่อเปิดใช้อีกครั้งได้ทุกเมื่อนะคะ"
        )

    if is_status_only:
        state_en = "ON 🌾" if enabled else "OFF"
        return (
            f"Isaan dialect mode (ภาษาอีสาน) is currently {state_en}.\n"
            "Send @Mai isaan on or @Mai isaan off to change it."
        )
    if enabled:
        return (
            "Isaan dialect mode (ภาษาอีสาน) is now ON! 🌾\n"
            "Translations will recognize Isaan expressions and translate English into warm Isaan dialect. "
            "Send @Mai isaan off to switch back to standard Thai."
        )
    return (
        "Isaan dialect mode is now OFF.\n"
        "Translations are back to standard Central Thai ⇄ English. "
        "Send @Mai isaan on anytime to re-enable."
    )


def format_model_status_message(
    preset_id: str | None,
    model_name: str,
    output_lang: Literal["en", "th"],
    *,
    is_status_only: bool = False,
) -> str:
    """Return a confirmation or status message for runtime model selection."""
    preset = MODEL_PRESET_MAP.get(preset_id or "")
    if output_lang == "th":
        display = preset.label_th if preset else model_name
        if is_status_only:
            return (
                f"โมเดลที่ใช้อยู่ตอนนี้: {display}\n"
                "พิมพ์ @ใหม่ โมเดล เร็ว / สมดุล / คุณภาพสูง เพื่อสลับโมเดลได้นะคะ"
            )
        return (
            f"เปลี่ยนโมเดลเป็น {display} เรียบร้อยแล้วค่ะ\n"
            "พิมพ์ @ใหม่ โมเดล เพื่อดูสถานะหรือเปลี่ยนกลับได้ทุกเมื่อนะคะ"
        )

    display = preset.label_en if preset else model_name
    if is_status_only:
        return (
            f"Current model: {display}.\n"
            "Send @Mai model fast, balanced, or quality to switch."
        )
    return (
        f"Switched model to {display}.\n"
        "Send @Mai model fast, balanced, or quality anytime to change it."
    )


def _explain_hint(output_lang: Literal["en", "th"]) -> str:
    """Return a usage hint when ``explain`` / ``อธิบาย`` has no inline or quoted text."""
    if output_lang == "th":
        return (
            "กรุณาพิมพ์ข้อความหรือตอบกลับข้อความที่อยากให้ช่วยอธิบายนะคะ เช่น:\n"
            "@Mai อธิบาย rain check"
        )
    return (
        "Please include the phrase or swipe-reply to a message you'd like explained, e.g.:\n"
        "@Mai explain กินข้าวยัง"
    )


def _decode_hint(output_lang: Literal["en", "th"] = "en") -> str:
    """Return a usage hint when ``decode`` has no inline or quoted text."""
    if output_lang == "th":
        return (
            "กรุณาวางข้อความที่ดูแปลเพี้ยนหรือกดตอบกลับข้อความนั้นนะคะ เช่น:\n"
            "@ใหม่ แกะคำแปล ฉันเป็นผู้ชายที่บำรุงรักษาสูงเหรอ"
        )
    return (
        "Please paste the confusing message or swipe-reply to it, e.g.:\n"
        "@Mai decode My hair isn't long enough yet, can you not come?"
    )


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
    """Format a structured ``DecodeResult`` into a clean WhatsApp/Web reply."""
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


def _translate_hint(output_lang: Literal["en", "th"]) -> str:
    """Return a usage hint when a translation handle has no inline or quoted text."""
    if output_lang == "th":
        return (
            "กรุณาพิมพ์ข้อความหรือตอบกลับข้อความที่ต้องการแปลนะคะ เช่น:\n"
            "@ใหม่ How are you?\n"
            "@ใหม่ แปล Where are you?"
        )
    return (
        "Please include the text or swipe-reply to a message you'd like translated, e.g.:\n"
        "@Mai กินข้าวยัง\n"
        "@Mai translate คิดถึงมาก"
    )


async def _resolve_prompt_context(
    context_manager: AdaptiveContextManager | None,
    translator: MaiTranslator,
    chat_id: str | None,
    quoted_text: str | None,
    payload_text: str,
    timestamp: float | None,
    enable_summary: bool,
) -> str | None:
    """Refresh Tier-2 summary if due and assemble the formatted context prompt."""
    if context_manager is None or not chat_id:
        return None

    if enable_summary:
        await context_manager.maybe_update_summary(
            chat_id,
            translator.summarize_context,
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


async def process_message_text(
    body: str,
    translator: MaiTranslator,
    quoted_text: str | None = None,
    is_group: bool = False,
    context_manager: AdaptiveContextManager | None = None,
    chat_id: str | None = None,
    sender_id: str | None = None,
    sender_name: str | None = None,
    timestamp: float | None = None,
    enable_summary: bool = True,
    dialect_prefs: DialectPreferenceStore | None = None,
    isaan_mode: bool | None = None,
    model_prefs: ModelPreferenceStore | None = None,
    model_preset: str | None = None,
) -> MessageResponse:
    """Run Mai's parser and translation/explanation pipeline on raw text."""
    parsed = parse_incoming_message(
        body,
        quoted_text=quoted_text,
        require_handle=is_group,
    )
    if parsed is None:
        if context_manager is not None and chat_id:
            context_manager.record_turn(
                chat_id,
                body,
                sender_id=sender_id or "unknown",
                sender_name=sender_name,
                timestamp=timestamp,
            )
        return MessageResponse(should_reply=False)

    if parsed.command == CommandType.ISAAN:
        action = parsed.isaan_action or "status"
        is_status_only = action == "status"
        if dialect_prefs is not None:
            if action == "on":
                new_enabled = dialect_prefs.set_isaan(True, chat_id=chat_id)
            elif action == "off":
                new_enabled = dialect_prefs.set_isaan(False, chat_id=chat_id)
            elif action == "toggle":
                new_enabled = dialect_prefs.toggle_isaan(chat_id=chat_id)
            else:
                new_enabled = dialect_prefs.is_isaan_enabled(chat_id=chat_id)
        else:
            if action == "on":
                new_enabled = True
            elif action == "off":
                new_enabled = False
            elif action == "toggle":
                new_enabled = not bool(isaan_mode)
            else:
                new_enabled = bool(isaan_mode)

        return MessageResponse(
            should_reply=True,
            reply_text=format_isaan_status_message(
                new_enabled,
                parsed.output_lang,
                is_status_only=is_status_only,
            ),
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
            isaan_mode=new_enabled,
        )

    effective_isaan = (
        isaan_mode
        if isaan_mode is not None
        else (
            dialect_prefs.is_isaan_enabled(chat_id=chat_id)
            if dialect_prefs is not None
            else False
        )
    )

    if parsed.command == CommandType.MODEL:
        action = parsed.model_action or "status"
        is_status_only = action == "status"
        if is_status_only:
            active_preset, active_model, _, _ = _resolve_model_selection(
                model_prefs, chat_id=chat_id, override_preset=model_preset
            )
            display_model = active_model or getattr(translator, "_model", "gemini-3.5-flash-lite")
        else:
            if model_prefs is not None:
                selected = model_prefs.set_preset(action, chat_id=chat_id)
            else:
                selected = MODEL_PRESET_MAP[action]
            active_preset = selected.id
            display_model = selected.model

        return MessageResponse(
            should_reply=True,
            reply_text=format_model_status_message(
                active_preset,
                display_model,
                parsed.output_lang,
                is_status_only=is_status_only,
            ),
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
            isaan_mode=effective_isaan,
            model_preset=active_preset,
            model=display_model,
        )

    active_preset, active_model, active_thinking, is_model_override = (
        _resolve_model_selection(
            model_prefs,
            chat_id=chat_id,
            override_preset=model_preset,
        )
    )

    if parsed.command == CommandType.HELP:
        return MessageResponse(
            should_reply=True,
            reply_text=format_help_message(parsed.output_lang),
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
            isaan_mode=effective_isaan,
        )

    if parsed.command == CommandType.EXPLAIN:
        if not parsed.payload:
            return MessageResponse(
                should_reply=True,
                reply_text=_explain_hint(parsed.output_lang),
                command=parsed.command,
                direction=None,
                output_lang=parsed.output_lang,
                payload=parsed.payload,
                used_handle=parsed.used_handle,
                isaan_mode=effective_isaan,
            )
        context_str = await _resolve_prompt_context(
            context_manager=context_manager,
            translator=translator,
            chat_id=chat_id,
            quoted_text=quoted_text,
            payload_text=parsed.payload,
            timestamp=timestamp,
            enable_summary=enable_summary,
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
            parsed.payload,
            parsed.output_lang,
            **explain_kwargs,
        )
        return MessageResponse(
            should_reply=True,
            reply_text=explanation,
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
            isaan_mode=effective_isaan,
            model_preset=active_preset,
            model=active_model,
        )

    if parsed.command == CommandType.DECODE:
        if not parsed.payload:
            return MessageResponse(
                should_reply=True,
                reply_text=_decode_hint(parsed.output_lang),
                command=parsed.command,
                direction=None,
                output_lang=parsed.output_lang,
                payload=parsed.payload,
                used_handle=parsed.used_handle,
                isaan_mode=effective_isaan,
            )
        decode_source_lang = _detect_decode_source_lang(parsed.payload)
        context_str = await _resolve_prompt_context(
            context_manager=context_manager,
            translator=translator,
            chat_id=chat_id,
            quoted_text=quoted_text,
            payload_text=parsed.payload,
            timestamp=timestamp,
            enable_summary=enable_summary,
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
        decode_result = await translator.decode(parsed.payload, **decode_kwargs)

        if context_manager is not None and chat_id:
            decoded_note = (
                f"[decoded: {decode_result.best_reading}]"
                if (
                    not decode_result.is_fallback
                    and decode_result.looks_machine_translated
                    and decode_result.confidence == "high"
                )
                else None
            )
            if parsed.from_quote:
                if decoded_note:
                    context_manager.attach_translation(
                        chat_id, parsed.payload, decoded_note
                    )
            else:
                context_manager.record_turn(
                    chat_id,
                    parsed.payload,
                    sender_id=sender_id or "unknown",
                    sender_name=sender_name,
                    timestamp=timestamp,
                    translated_text=decoded_note,
                )

        return MessageResponse(
            should_reply=True,
            reply_text=_format_decode_reply(decode_result),
            command=parsed.command,
            direction=None,
            output_lang=decode_source_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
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

    if not parsed.payload:
        return MessageResponse(
            should_reply=True,
            reply_text=_translate_hint(parsed.output_lang),
            command=parsed.command,
            direction=parsed.direction,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
            isaan_mode=effective_isaan,
        )

    assert parsed.direction is not None
    context_str = await _resolve_prompt_context(
        context_manager=context_manager,
        translator=translator,
        chat_id=chat_id,
        quoted_text=quoted_text,
        payload_text=parsed.payload,
        timestamp=timestamp,
        enable_summary=enable_summary,
    )
    translate_kwargs: dict[str, object] = {}
    if context_str is not None:
        translate_kwargs["context"] = context_str
        translate_kwargs["sender_name"] = sender_name
    if effective_isaan:
        translate_kwargs["isaan_mode"] = True
    if is_model_override and active_model is not None:
        translate_kwargs["model"] = active_model
        translate_kwargs["thinking_level"] = active_thinking
        translate_kwargs["use_override_thinking"] = True
    result = await translator.translate(
        parsed.payload,
        parsed.direction,
        **translate_kwargs,
    )

    if context_manager is not None and chat_id:
        translated = result.translated_text if not result.is_fallback else None
        if parsed.from_quote:
            if translated:
                context_manager.attach_translation(chat_id, parsed.payload, translated)
        else:
            context_manager.record_turn(
                chat_id,
                parsed.payload,
                sender_id=sender_id or "unknown",
                sender_name=sender_name,
                timestamp=timestamp,
                translated_text=translated,
            )

    outbound_text = result.translated_text

    if result.is_fallback:
        fallback_note = (
            "\n⚠️ Translation temporarily unavailable — original message shown above."
            if parsed.direction == TranslationDirection.TH_TO_EN
            else "\n⚠️ ระบบแปลภาษาขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ"
        )
        outbound_text = f"{outbound_text}{fallback_note}"
    elif result.cultural_note:
        note_prefix = (
            "💡 Note:"
            if parsed.direction == TranslationDirection.TH_TO_EN
            else "💡 หมายเหตุ:"
        )
        outbound_text = f"{outbound_text}\n{note_prefix} {result.cultural_note}"

    return MessageResponse(
        should_reply=True,
        reply_text=outbound_text,
        command=parsed.command,
        direction=parsed.direction,
        output_lang=parsed.output_lang,
        payload=parsed.payload,
        used_handle=parsed.used_handle,
        cultural_note=result.cultural_note,
        tone=result.tone,
        is_fallback=result.is_fallback,
        isaan_mode=effective_isaan,
        model_preset=active_preset,
        model=active_model,
    )


@app.get("/")
async def test_console() -> FileResponse:
    """Serve the self-contained manual testing web UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    """Serve the Mai icon for browser tabs."""
    return FileResponse(STATIC_DIR / "mai-icon.svg", media_type="image/svg+xml")


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok", "service": "mai-translator"}


@app.get("/api/welcome", dependencies=[Depends(verify_api_key)])
async def get_welcome_message() -> dict[str, str]:
    """Return the bilingual group welcome message for the WhatsApp bridge."""
    return {"welcome_text": format_welcome_message()}


async def _handle_message_api(
    payload: MessageRequest,
    request: Request,
) -> MessageResponse:
    """Shared handler for ``/api/message`` and ``/api/test``."""
    if not payload.body.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message body must not be empty.",
        )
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
    return await process_message_text(
        payload.body,
        translator,
        quoted_text=payload.quoted_text,
        is_group=payload.is_group,
        context_manager=context_manager,
        chat_id=payload.chat_id,
        sender_id=payload.sender_id,
        sender_name=payload.sender_name,
        timestamp=payload.timestamp,
        enable_summary=enable_summary,
        dialect_prefs=dialect_prefs,
        isaan_mode=payload.isaan_mode,
        model_prefs=model_prefs,
        model_preset=payload.model_preset,
    )


@app.post(
    "/api/message",
    response_model=MessageResponse,
    dependencies=[Depends(verify_api_key)],
)
async def bridge_message(
    payload: MessageRequest,
    request: Request,
) -> MessageResponse:
    """Process an inbound WhatsApp message forwarded by the Baileys bridge."""
    return await _handle_message_api(payload, request)


async def process_web_message(
    payload: WebMessageRequest,
    translator: MaiTranslator,
    context_manager: AdaptiveContextManager | None = None,
    dialect_prefs: DialectPreferenceStore | None = None,
    enable_summary: bool = True,
    model_prefs: ModelPreferenceStore | None = None,
) -> MessageResponse:
    """Process a structured, menu-driven Web UI request without chat command parsing."""
    inline_text = payload.text.strip()
    cleaned_quote = (payload.quoted_text or "").strip()
    effective_text = inline_text or cleaned_quote
    from_quote = not inline_text and bool(cleaned_quote)

    if not effective_text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter text or quote a message.",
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
    )
    translate_kwargs: dict[str, object] = {}
    if context_str is not None:
        translate_kwargs["context"] = context_str
        translate_kwargs["sender_name"] = inferred_speaker
    if effective_isaan:
        translate_kwargs["isaan_mode"] = True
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


@app.post(
    "/api/test",
    response_model=MessageResponse,
    dependencies=[Depends(verify_api_key)],
)
async def manual_test_message(
    payload: MessageRequest,
    request: Request,
) -> MessageResponse:
    """Process a command-format message for testing WhatsApp routing."""
    return await _handle_message_api(payload, request)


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
        context_manager.clear(chat_id=chat_id)
    return {"status": "ok", "cleared_chat_id": chat_id}
