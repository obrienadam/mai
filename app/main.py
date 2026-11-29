"""FastAPI entry point and message routing API for Mai."""

from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import get_settings
from app.parser import CommandType, parse_incoming_message
from app.translator import MaiTranslator, TranslationDirection

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _configure_logging(level_name: str) -> None:
    """Configure application-wide structured logging."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize settings and Gemini translator."""
    settings = get_settings()
    _configure_logging(settings.log_level)

    app.state.settings = settings
    app.state.translator = MaiTranslator(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
    )

    logger.info(
        "Mai translation service started (model=%s).",
        settings.gemini_model,
    )
    yield
    logger.info("Mai translation service shutting down.")


app = FastAPI(
    title="Mai Cultural WhatsApp Translator",
    version="2.0.0",
    lifespan=lifespan,
)


class MessageRequest(BaseModel):
    """Inbound payload for the Baileys WhatsApp bridge and manual test console."""

    body: str
    quoted_text: str | None = None
    is_group: bool = False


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


def format_welcome_message() -> str:
    """Return a concise bilingual greeting when Mai is added to a group chat."""
    return (
        "Hi everyone! I'm Mai — your Thai ⇄ English cultural translator.\n"
        "สวัสดีทุกคนค่ะ ใหม่ (Mai) พร้อมช่วยแปลและอธิบายวัฒนธรรมไทย ⇄ อังกฤษนะคะ\n\n"
        "• @Mai <text> or @ใหม่ <ข้อความ> (or swipe-reply) → Auto-translate Thai ⇄ English\n"
        "• @Mai to thai / @Mai to en → Force target language\n"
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
            "• @ใหม่ อธิบาย <สำนวน/ประโยค> (หรือกดตอบกลับ) — อธิบายความหมายแฝงเป็นภาษาไทย\n"
            "• @Mai explain <คำ/ประโยค> (หรือกดตอบกลับ) — อธิบายวัฒนธรรมและน้ำเสียงเป็นภาษาอังกฤษ\n"
            "• @ใหม่ ช่วย / @Mai help — แสดงคู่มือการใช้งานนี้"
        )
    return (
        "Hi! I'm Mai — your culturally aware Thai ⇄ English WhatsApp translator.\n\n"
        "• @Mai <text> or @ใหม่ <text> (or swipe-reply) — Auto-translate Thai ⇄ English with cultural notes\n"
        "• @Mai to thai <text> / @Mai translate to thai <text> — Force English → Thai\n"
        "• @Mai to en <text> / @Mai translate to en <text> — Force Thai → English\n"
        "• @Mai explain [phrase] (or reply to a message) — Cultural nuance & slang coaching in English\n"
        "• @ใหม่ อธิบาย [phrase] (or reply to a message) — Cultural & idiom breakdown in Thai\n"
        "• @Mai help / @ใหม่ ช่วย — Show this command guide"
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


async def process_message_text(
    body: str,
    translator: MaiTranslator,
    quoted_text: str | None = None,
    is_group: bool = False,
) -> MessageResponse:
    """Run Mai's parser and translation/explanation pipeline on raw text."""
    parsed = parse_incoming_message(
        body,
        quoted_text=quoted_text,
        require_handle=is_group,
    )
    if parsed is None:
        return MessageResponse(should_reply=False)

    if parsed.command == CommandType.HELP:
        return MessageResponse(
            should_reply=True,
            reply_text=format_help_message(parsed.output_lang),
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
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
            )
        explanation = await translator.explain(parsed.payload, parsed.output_lang)
        return MessageResponse(
            should_reply=True,
            reply_text=explanation,
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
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
        )

    assert parsed.direction is not None
    result = await translator.translate(parsed.payload, parsed.direction)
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
    )


@app.get("/")
async def test_console() -> FileResponse:
    """Serve the self-contained manual testing web UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok", "service": "mai-translator"}


@app.get("/api/welcome")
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
    return await process_message_text(
        payload.body,
        translator,
        quoted_text=payload.quoted_text,
        is_group=payload.is_group,
    )


@app.post("/api/message", response_model=MessageResponse)
async def bridge_message(
    payload: MessageRequest,
    request: Request,
) -> MessageResponse:
    """Process an inbound WhatsApp message forwarded by the Baileys bridge."""
    return await _handle_message_api(payload, request)


@app.post("/api/test", response_model=MessageResponse)
async def manual_test_message(
    payload: MessageRequest,
    request: Request,
) -> MessageResponse:
    """Process a message submitted from the local manual testing web UI."""
    return await _handle_message_api(payload, request)
