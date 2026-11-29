"""FastAPI entry point and Twilio WhatsApp webhook handler for Mai."""

import asyncio
from contextlib import asynccontextmanager
import logging
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response, status
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from twilio.rest import Client as TwilioClient

from app.config import Settings, _normalize_whatsapp_number, get_settings
from app.parser import CommandType, parse_incoming_message
from app.translator import MaiTranslator, TranslationDirection

logger = logging.getLogger(__name__)

EMPTY_TWIML_RESPONSE = '<?xml version="1.0" encoding="UTF-8"?><Response/>'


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


async def _handle_explain_command(
    translator: MaiTranslator,
    twilio_client: TwilioClient,
    settings: Settings,
    sender: str,
    sender_lang: Literal["en", "th"],
    query: str,
) -> None:
    """Process ``@Mai explain`` / ``@Mai อธิบาย`` and reply directly to sender."""
    if not query:
        hint = (
            "กรุณาพิมพ์ข้อความหรือสำนวนที่อยากให้ช่วยอธิบายหลังคำสั่งนะคะ เช่น:\n"
            "@Mai อธิบาย rain check"
            if sender_lang == "th"
            else (
                "Please include the phrase or message you'd like explained, e.g.:\n"
                "@Mai explain กินข้าวยัง"
            )
        )
        await send_whatsapp_message(
            twilio_client=twilio_client,
            from_number=settings.twilio_whatsapp_number,
            to_number=sender,
            body=hint,
        )
        return

    explanation = await translator.explain(query, sender_lang)
    await send_whatsapp_message(
        twilio_client=twilio_client,
        from_number=settings.twilio_whatsapp_number,
        to_number=sender,
        body=explanation,
    )


async def _handle_empty_translate_hint(
    twilio_client: TwilioClient,
    settings: Settings,
    sender: str,
    output_lang: Literal["en", "th"],
) -> None:
    """Reply with a concise usage hint when a translation handle has no text."""
    hint = (
        "กรุณาพิมพ์ข้อความที่ต้องการแปลหลังคำสั่งนะคะ เช่น:\n"
        "@ใหม่ How are you?\n"
        "@ใหม่ แปล Where are you?"
        if output_lang == "th"
        else (
            "Please include the text you'd like me to translate, e.g.:\n"
            "@Mai กินข้าวยัง\n"
            "@Mai translate คิดถึงมาก"
        )
    )
    await send_whatsapp_message(
        twilio_client=twilio_client,
        from_number=settings.twilio_whatsapp_number,
        to_number=sender,
        body=hint,
    )


async def _handle_standard_translation(
    translator: MaiTranslator,
    twilio_client: TwilioClient,
    settings: Settings,
    body: str,
    direction: TranslationDirection,
    recipient: str,
) -> None:
    """Translate a message and reply to the requester."""
    result = await translator.translate(body, direction)
    outbound_text = result.translated_text

    if result.is_fallback:
        fallback_note = (
            "\n⚠️ Translation temporarily unavailable — original message shown above."
            if direction == TranslationDirection.TH_TO_EN
            else "\n⚠️ ระบบแปลภาษาขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ"
        )
        outbound_text = f"{outbound_text}{fallback_note}"
    elif direction == TranslationDirection.TH_TO_EN and result.cultural_note:
        outbound_text = f"{outbound_text}\n💡 Note: {result.cultural_note}"

    await send_whatsapp_message(
        twilio_client=twilio_client,
        from_number=settings.twilio_whatsapp_number,
        to_number=recipient,
        body=outbound_text,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe endpoint."""
    return {"status": "ok", "service": "mai-translator"}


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

    parsed = parse_incoming_message(body)

    if parsed.command == CommandType.EXPLAIN:
        logger.info(
            "Queued explain command from %s (output_lang=%s, handle=%s).",
            sender,
            parsed.output_lang,
            parsed.used_handle,
        )
        background_tasks.add_task(
            _handle_explain_command,
            translator,
            twilio_client,
            settings,
            sender,
            parsed.output_lang,
            parsed.payload,
        )
        return _twiml_ok()

    if not parsed.payload:
        logger.info(
            "Queued empty-payload usage hint for %s (output_lang=%s).",
            sender,
            parsed.output_lang,
        )
        background_tasks.add_task(
            _handle_empty_translate_hint,
            twilio_client,
            settings,
            sender,
            parsed.output_lang,
        )
        return _twiml_ok()

    assert parsed.direction is not None
    logger.info(
        "Queued %s translation for %s (handle=%s).",
        parsed.direction.value,
        sender,
        parsed.used_handle,
    )
    background_tasks.add_task(
        _handle_standard_translation,
        translator,
        twilio_client,
        settings,
        parsed.payload,
        parsed.direction,
        sender,
    )
    return _twiml_ok()
