"""FastAPI entry point and Twilio WhatsApp webhook handler for Mai."""

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from twilio.rest import Client as TwilioClient

from app.config import Settings, _normalize_whatsapp_number, get_settings
from app.parser import CommandType, parse_incoming_message
from app.translator import MaiTranslator, TranslationDirection

logger = logging.getLogger(__name__)

EMPTY_TWIML_RESPONSE = '<?xml version="1.0" encoding="UTF-8"?><Response/>'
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
    """Initialize settings, Gemini translator, and Twilio REST client."""
    settings = get_settings()
    _configure_logging(settings.log_level)

    app.state.settings = settings
    app.state.translator = MaiTranslator(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
    )
    app.state.twilio_client = TwilioClient(
        settings.twilio_account_sid,
        settings.twilio_auth_token,
    )

    logger.info(
        "Mai translation service started (model=%s, signature_validation=%s).",
        settings.gemini_model,
        settings.validate_twilio_signature,
    )
    yield
    logger.info("Mai translation service shutting down.")


app = FastAPI(
    title="Mai WhatsApp Cultural Translator",
    version="1.0.0",
    lifespan=lifespan,
)


def _twiml_ok() -> Response:
    """Return an empty TwiML XML response so Twilio does not auto-reply."""
    return Response(content=EMPTY_TWIML_RESPONSE, media_type="application/xml")


def _build_validation_url(request: Request, settings: Settings) -> str:
    """Reconstruct the public webhook URL for Twilio request signature checks."""
    if settings.public_base_url:
        query = f"?{request.url.query}" if request.url.query else ""
        return f"{settings.public_base_url}{request.url.path}{query}"
    return str(request.url)


def _verify_twilio_signature(
    request: Request,
    form_params: dict[str, str],
    settings: Settings,
) -> None:
    """Validate X-Twilio-Signature when enabled in settings."""
    if not settings.validate_twilio_signature:
        return

    signature = request.headers.get("X-Twilio-Signature", "")
    if not signature:
        logger.warning("Rejected request missing X-Twilio-Signature header.")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing Twilio signature.",
        )

    validator = RequestValidator(settings.twilio_auth_token)
    validation_url = _build_validation_url(request, settings)
    if not validator.validate(validation_url, form_params, signature):
        logger.warning(
            "Invalid Twilio signature for URL %s.",
            validation_url,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid Twilio signature.",
        )


async def send_whatsapp_message(
    twilio_client: TwilioClient,
    from_number: str,
    to_number: str,
    body: str,
) -> None:
    """Send a WhatsApp message asynchronously using Twilio's REST client."""
    try:
        message = await asyncio.to_thread(
            twilio_client.messages.create,
            from_=from_number,
            to=to_number,
            body=body,
        )
        logger.info("Relayed WhatsApp message (sid=%s, to=%s).", message.sid, to_number)
    except TwilioRestException as exc:
        logger.error(
            "Twilio REST error sending message to %s (code=%s, status=%s): %s",
            to_number,
            exc.code,
            exc.status,
            exc.msg,
        )
    except Exception:
        logger.exception("Unexpected error sending WhatsApp message to %s.", to_number)


class TestMessageRequest(BaseModel):
    """Inbound payload for the manual web testing API."""

    body: str


class TestMessageResponse(BaseModel):
    """Processed reply and routing metadata returned to the manual test console."""

    reply_text: str
    command: CommandType
    direction: TranslationDirection | None = None
    output_lang: Literal["en", "th"]
    payload: str
    used_handle: str | None = None
    cultural_note: str | None = None
    tone: str | None = None
    is_fallback: bool = False


def format_help_message(output_lang: Literal["en", "th"]) -> str:
    """Return a WhatsApp-friendly command reference in English or Thai."""
    if output_lang == "th":
        return (
            "สวัสดีค่ะ ใหม่ (Mai) พร้อมช่วยแปลและอธิบายวัฒนธรรมไทย ⇄ อังกฤษนะคะ\n\n"
            "• @ใหม่ <ข้อความ> หรือ @ใหม่ แปล <ข้อความ> — แปลเป็นภาษาไทยแบบอบอุ่นเป็นธรรมชาติ\n"
            "• @Mai <ข้อความ> หรือ @Mai translate <ข้อความ> — แปลเป็นภาษาอังกฤษพร้อมบริบท\n"
            "• @ใหม่ อธิบาย <สำนวน/ประโยค> — อธิบายความหมายแฝงหรือสำนวนเป็นภาษาไทย\n"
            "• @Mai explain <คำ/ประโยค> — อธิบายวัฒนธรรมและน้ำเสียงเป็นภาษาอังกฤษ\n"
            "• @ใหม่ ช่วย / @Mai help — แสดงคู่มือการใช้งานนี้"
        )
    return (
        "Hi! I'm Mai — your culturally aware Thai ⇄ English WhatsApp translator.\n\n"
        "• @Mai <text> or @Mai translate <text> — Translate into natural English\n"
        "• @ใหม่ <text> or @ใหม่ แปล <text> — Translate into warm, natural Thai\n"
        "• @Mai explain <phrase> — Cultural nuance & slang coaching in English\n"
        "• @ใหม่ อธิบาย <phrase> — Cultural & idiom breakdown in Thai\n"
        "• @Mai help / @ใหม่ ช่วย — Show this command guide"
    )


def _explain_hint(output_lang: Literal["en", "th"]) -> str:
    """Return a usage hint when ``explain`` / ``อธิบาย`` has no payload."""
    if output_lang == "th":
        return (
            "กรุณาพิมพ์ข้อความหรือสำนวนที่อยากให้ช่วยอธิบายหลังคำสั่งนะคะ เช่น:\n"
            "@Mai อธิบาย rain check"
        )
    return (
        "Please include the phrase or message you'd like explained, e.g.:\n"
        "@Mai explain กินข้าวยัง"
    )


def _translate_hint(output_lang: Literal["en", "th"]) -> str:
    """Return a usage hint when a translation handle/command has no payload."""
    if output_lang == "th":
        return (
            "กรุณาพิมพ์ข้อความที่ต้องการแปลหลังคำสั่งนะคะ เช่น:\n"
            "@ใหม่ How are you?\n"
            "@ใหม่ แปล Where are you?"
        )
    return (
        "Please include the text you'd like me to translate, e.g.:\n"
        "@Mai กินข้าวยัง\n"
        "@Mai translate คิดถึงมาก"
    )


async def process_message_text(
    body: str,
    translator: MaiTranslator,
) -> TestMessageResponse:
    """Run Mai's parser and translation/explanation pipeline on raw text."""
    parsed = parse_incoming_message(body)

    if parsed.command == CommandType.HELP:
        return TestMessageResponse(
            reply_text=format_help_message(parsed.output_lang),
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
        )

    if parsed.command == CommandType.EXPLAIN:
        if not parsed.payload:
            return TestMessageResponse(
                reply_text=_explain_hint(parsed.output_lang),
                command=parsed.command,
                direction=None,
                output_lang=parsed.output_lang,
                payload=parsed.payload,
                used_handle=parsed.used_handle,
            )
        explanation = await translator.explain(parsed.payload, parsed.output_lang)
        return TestMessageResponse(
            reply_text=explanation,
            command=parsed.command,
            direction=None,
            output_lang=parsed.output_lang,
            payload=parsed.payload,
            used_handle=parsed.used_handle,
        )

    if not parsed.payload:
        return TestMessageResponse(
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

    return TestMessageResponse(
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


async def _process_and_reply(
    translator: MaiTranslator,
    twilio_client: TwilioClient,
    settings: Settings,
    sender: str,
    body: str,
) -> None:
    """Process an inbound message and send the reply back via Twilio."""
    processed = await process_message_text(body, translator)
    await send_whatsapp_message(
        twilio_client=twilio_client,
        from_number=settings.twilio_whatsapp_number,
        to_number=sender,
        body=processed.reply_text,
    )


@app.get("/")
async def test_console() -> FileResponse:
    """Serve the self-contained manual testing web UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok", "service": "mai-translator"}


@app.post("/api/test", response_model=TestMessageResponse)
async def manual_test_message(
    payload: TestMessageRequest,
    request: Request,
) -> TestMessageResponse:
    """Run the Mai parser and translation/explain pipeline directly for testing."""
    if not payload.body.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message body must not be empty.",
        )
    translator: MaiTranslator = request.app.state.translator
    return await process_message_text(payload.body, translator)


@app.post("/webhook/whatsapp")
async def whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> Response:
    """Receive inbound Twilio WhatsApp webhooks and route translation tasks."""
    settings: Settings = request.app.state.settings
    translator: MaiTranslator = request.app.state.translator
    twilio_client: TwilioClient = request.app.state.twilio_client

    raw_form = await request.form()
    form_params = {key: str(value) for key, value in raw_form.items()}
    _verify_twilio_signature(request, form_params, settings)

    raw_sender = form_params.get("From", "").strip()
    sender = _normalize_whatsapp_number(raw_sender) if raw_sender else ""
    recipient_channel = form_params.get("To", "").strip()
    body = form_params.get("Body", "")
    num_media = form_params.get("NumMedia", "0")

    if not sender:
        logger.warning(
            "Ignoring WhatsApp webhook missing From address (to=%s).",
            recipient_channel,
        )
        return _twiml_ok()

    if not body.strip():
        logger.info(
            "Ignoring empty message body from %s (NumMedia=%s).",
            sender,
            num_media,
        )
        return _twiml_ok()

    logger.info("Queued WhatsApp message processing for %s.", sender)
    background_tasks.add_task(
        _process_and_reply,
        translator,
        twilio_client,
        settings,
        sender,
        body,
    )
    return _twiml_ok()
