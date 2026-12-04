"""Inbound WhatsApp command and language-handle parser for Mai."""

from dataclasses import dataclass
from enum import Enum
import re
from typing import Literal

from app.translator import TranslationDirection

# Avoid \b word boundaries around Thai scripts because combining vowel/tone
# marks sit inside Thai words and break ASCII word-boundary assumptions.
HANDLE_RE = re.compile(
    r"^@(mai|ใหม่)(?:$|[:,;]\s*(.*)|\s+(.*))$",
    re.IGNORECASE | re.DOTALL,
)
INLINE_HANDLE_RE = re.compile(
    r"(?:^|\s)@(mai|ใหม่)(?=$|\s|[:,;])",
    re.IGNORECASE,
)
INLINE_LEADIN_TOKENS = frozenset(
    {
        "hey",
        "hi",
        "hello",
        "yo",
        "ok",
        "okay",
        "pls",
        "please",
        "พี่",
        "น้อง",
        "ช่วย",
        "รบกวน",
        "ฝาก",
    }
)
COMMAND_RE = re.compile(
    r"^(explain|อธิบาย|decode|แกะคำแปลเพี้ยน|แกะคำแปล|translate|แปลเป็นภาษาไทย|แปลเป็นไทย|แปลเป็นภาษาอังกฤษ|แปลเป็นอังกฤษ|แปล|help|ช่วยเหลือ|ช่วยด้วย|ช่วย|วิธีใช้)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
TARGET_TH_RE = re.compile(
    r"^(?:to\s+(?:thai|th)|th|เป็น(?:ภาษา)?ไทย)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
TARGET_EN_RE = re.compile(
    r"^(to\s+(?:english|en)|en|เป็น(?:ภาษา)?อังกฤษ)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
EN_LOANWORD_NEXT_WORDS = frozenset(
    {
        "banc",
        "bloc",
        "famille",
        "fete",
        "fête",
        "garde",
        "masse",
        "passant",
        "pension",
        "place",
        "plein",
        "rapport",
        "route",
        "scene",
        "scène",
        "suite",
        "toto",
        "trance",
        "utero",
        "vitro",
        "vivo",
        "vogue",
    }
)
THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
THAI_LAUGH_RE = re.compile(
    r"(?:^|(?<![A-Za-z0-9\u0E00-\u0E7F\-/$฿]))5{3,}\+?(?![A-Za-z0-9\u0E00-\u0E7F\-/])"
)
THAI_HELP_COMMANDS = frozenset({"ช่วย", "ช่วยเหลือ", "ช่วยด้วย", "วิธีใช้"})
DECODE_COMMANDS = frozenset({"decode", "แกะคำแปล", "แกะคำแปลเพี้ยน"})
EXPLICIT_TH_COMMANDS = frozenset({"แปลเป็นไทย", "แปลเป็นภาษาไทย"})
EXPLICIT_EN_COMMANDS = frozenset({"แปลเป็นอังกฤษ", "แปลเป็นภาษาอังกฤษ"})
ISAAN_CMD_RE = re.compile(
    r"^(?:(isaan|isan|อีสาน)(?:\s+(on|off|enable|disable|toggle|status|เปิด|ปิด|สลับ|สถานะ))?|(เปิดอีสาน)|(ปิดอีสาน))$",
    re.IGNORECASE,
)
ISAAN_ENABLE_ACTIONS = frozenset({"on", "enable", "เปิด"})
ISAAN_DISABLE_ACTIONS = frozenset({"off", "disable", "ปิด"})
ISAAN_TOGGLE_ACTIONS = frozenset({"toggle", "สลับ"})
MODEL_CMD_RE = re.compile(
    r"^(?:model|โมเดล)(?:\s+(fast|lite|balanced|standard|quality|high|pro|status|เร็ว|สมดุล|คุณภาพสูง|คุณภาพ|สูง|สถานะ))?$",
    re.IGNORECASE,
)
MODEL_FAST_ALIASES = frozenset({"fast", "lite", "เร็ว"})
MODEL_BALANCED_ALIASES = frozenset({"balanced", "standard", "สมดุล"})
MODEL_QUALITY_ALIASES = frozenset({"quality", "high", "pro", "คุณภาพ", "คุณภาพสูง", "สูง"})


class CommandType(str, Enum):
    """Supported inbound command modes."""

    TRANSLATE = "TRANSLATE"
    EXPLAIN = "EXPLAIN"
    DECODE = "DECODE"
    HELP = "HELP"
    ISAAN = "ISAAN"
    MODEL = "MODEL"


IsaanAction = Literal["on", "off", "toggle", "status"]
ModelAction = Literal["fast", "balanced", "quality", "status"]


@dataclass(frozen=True)
class ParsedMessage:
    """Normalized routing instruction extracted from an inbound message body."""

    command: CommandType
    direction: TranslationDirection | None
    output_lang: Literal["en", "th"]
    payload: str
    used_handle: str | None = None
    isaan_action: IsaanAction | None = None
    model_action: ModelAction | None = None
    from_quote: bool = False


def _resolve_payload(inline_text: str, quoted_text: str | None) -> tuple[str, bool]:
    """Prefer inline text when present; otherwise fall back to quoted message text."""
    if inline_text:
        return inline_text, False
    cleaned_quote = (quoted_text or "").strip()
    return cleaned_quote, bool(cleaned_quote)


def _extract_explicit_target(
    inline_text: str,
) -> tuple[TranslationDirection | None, str]:
    """Strip an explicit target-language modifier (e.g. ``to thai``, ``to en``)."""
    th_match = TARGET_TH_RE.match(inline_text)
    if th_match:
        return TranslationDirection.EN_TO_TH, (th_match.group(1) or "").strip()

    en_match = TARGET_EN_RE.match(inline_text)
    if en_match:
        modifier = en_match.group(1).lower()
        remainder = (en_match.group(2) or "").strip()
        if modifier == "en" and remainder:
            first_word = remainder.split(None, 1)[0].strip(".,!?;:\"'()[]").lower()
            if first_word in EN_LOANWORD_NEXT_WORDS:
                return None, inline_text
        return TranslationDirection.TH_TO_EN, remainder

    return None, inline_text


def detect_translation_direction(
    payload: str, fallback_lang: Literal["en", "th"] = "th"
) -> tuple[TranslationDirection, Literal["en", "th"]]:
    """Auto-detect Thai vs. English script on payload, falling back when empty."""
    if not payload:
        if fallback_lang == "en":
            return TranslationDirection.TH_TO_EN, "en"
        return TranslationDirection.EN_TO_TH, "th"

    if THAI_CHAR_RE.search(payload) or THAI_LAUGH_RE.search(payload):
        return TranslationDirection.TH_TO_EN, "en"
    return TranslationDirection.EN_TO_TH, "th"


def _detect_direction(
    payload: str, fallback_lang: Literal["en", "th"]
) -> tuple[TranslationDirection, Literal["en", "th"]]:
    """Internal alias for ``detect_translation_direction``."""
    return detect_translation_direction(payload, fallback_lang=fallback_lang)


def _build_translation(
    inline_text: str,
    quoted_text: str | None,
    used_handle: str | None,
    fallback_lang: Literal["en", "th"],
    forced_direction: TranslationDirection | None = None,
) -> ParsedMessage:
    """Resolve direction, output language, and payload for a TRANSLATE command."""
    if forced_direction is None:
        forced_direction, inline_text = _extract_explicit_target(inline_text)

    payload, from_quote = _resolve_payload(inline_text, quoted_text)

    if forced_direction is not None:
        output_lang: Literal["en", "th"] = (
            "en" if forced_direction == TranslationDirection.TH_TO_EN else "th"
        )
        return ParsedMessage(
            command=CommandType.TRANSLATE,
            direction=forced_direction,
            output_lang=output_lang,
            payload=payload,
            used_handle=used_handle,
            from_quote=from_quote,
        )

    direction, output_lang = _detect_direction(payload, fallback_lang=fallback_lang)
    return ParsedMessage(
        command=CommandType.TRANSLATE,
        direction=direction,
        output_lang=output_lang,
        payload=payload,
        used_handle=used_handle,
        from_quote=from_quote,
    )


def parse_incoming_message(
    body: str,
    quoted_text: str | None = None,
    require_handle: bool = False,
) -> ParsedMessage | None:
    """Parse ``@Mai`` / ``@ใหม่`` handles, commands, and quoted replies.

    Routing rules:
    - When ``require_handle=True`` (group chat mode), messages without a leading
      ``@Mai`` or ``@ใหม่`` handle return ``None`` so normal group chatter is ignored.
    - Explicit commands determine intent:
      - ``explain`` -> ``EXPLAIN`` in English
      - ``อธิบาย`` -> ``EXPLAIN`` in Thai
      - ``help`` -> ``HELP`` in English
      - ``ช่วย`` / ``ช่วยเหลือ`` / ``ช่วยด้วย`` / ``วิธีใช้`` -> ``HELP`` in Thai
      - ``แปลเป็นไทย`` / ``แปลเป็นภาษาไทย`` -> ``TRANSLATE`` English -> Thai
      - ``แปลเป็นอังกฤษ`` / ``แปลเป็นภาษาอังกฤษ`` -> ``TRANSLATE`` Thai -> English
      - ``translate`` / ``แปล`` (or bare handle) -> supports explicit target
        modifiers (``to thai``, ``to th``, ``th``, ``เป็นไทย``, ``to english``,
        ``to en``, ``en``, ``เป็นอังกฤษ``); otherwise auto-detects script on the
        resolved payload (Thai script or ``555+`` -> Thai -> English; English ->
        English -> Thai), falling back to handle/command language when empty.
    - If a handle or command has no inline text, ``quoted_text`` (from a WhatsApp
      swipe-to-reply) is used as the payload.
    - Bare message without a handle (1:1 or test mode) auto-detects script.
    """
    text = body.strip()
    raw_handle: str | None = None
    remainder = ""

    handle_match = HANDLE_RE.match(text)
    if handle_match:
        raw_handle = handle_match.group(1)
        remainder = (handle_match.group(2) or handle_match.group(3) or "").strip()
    else:
        inline_match = INLINE_HANDLE_RE.search(text)
        if inline_match:
            raw_handle = inline_match.group(1)
            before = text[: inline_match.start()].strip()
            after = text[inline_match.end() :].lstrip(" :,;").strip()
            before_leadin = before.lower().rstrip(",!:")
            if (
                after
                and (not before or before_leadin in INLINE_LEADIN_TOKENS)
                and (
                    ISAAN_CMD_RE.match(after)
                    or MODEL_CMD_RE.match(after)
                    or COMMAND_RE.match(after)
                )
            ):
                remainder = after
            else:
                remainder = f"{before} {after}".strip()

    if raw_handle is not None:
        used_handle = f"@{raw_handle}"
        handle_lang: Literal["en", "th"] = "en" if raw_handle.lower() == "mai" else "th"

        isaan_match = ISAAN_CMD_RE.match(remainder)
        if isaan_match:
            if isaan_match.group(3):
                isaan_action: IsaanAction = "on"
            elif isaan_match.group(4):
                isaan_action = "off"
            else:
                raw_action = (isaan_match.group(2) or "").lower()
                if raw_action in ISAAN_ENABLE_ACTIONS:
                    isaan_action = "on"
                elif raw_action in ISAAN_DISABLE_ACTIONS:
                    isaan_action = "off"
                elif raw_action in ISAAN_TOGGLE_ACTIONS:
                    isaan_action = "toggle"
                else:
                    isaan_action = "status"
            isaan_lang: Literal["en", "th"] = (
                "th" if THAI_CHAR_RE.search(remainder) else "en"
            )
            return ParsedMessage(
                command=CommandType.ISAAN,
                direction=None,
                output_lang=isaan_lang,
                payload="",
                used_handle=used_handle,
                isaan_action=isaan_action,
            )

        model_match = MODEL_CMD_RE.match(remainder)
        if model_match:
            raw_model_action = (model_match.group(1) or "").lower()
            if raw_model_action in MODEL_FAST_ALIASES:
                model_action: ModelAction = "fast"
            elif raw_model_action in MODEL_BALANCED_ALIASES:
                model_action = "balanced"
            elif raw_model_action in MODEL_QUALITY_ALIASES:
                model_action = "quality"
            else:
                model_action = "status"
            model_lang: Literal["en", "th"] = (
                "th" if THAI_CHAR_RE.search(remainder) else "en"
            )
            return ParsedMessage(
                command=CommandType.MODEL,
                direction=None,
                output_lang=model_lang,
                payload="",
                used_handle=used_handle,
                model_action=model_action,
            )

        cmd_match = COMMAND_RE.match(remainder)
        if cmd_match:
            cmd_word = cmd_match.group(1).lower()
            inline_payload = (cmd_match.group(2) or "").strip()

            if cmd_word == "explain":
                explain_payload, from_quote = _resolve_payload(inline_payload, quoted_text)
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="en",
                    payload=explain_payload,
                    used_handle=used_handle,
                    from_quote=from_quote,
                )
            if cmd_word == "อธิบาย":
                explain_payload, from_quote = _resolve_payload(inline_payload, quoted_text)
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="th",
                    payload=explain_payload,
                    used_handle=used_handle,
                    from_quote=from_quote,
                )
            if cmd_word in DECODE_COMMANDS:
                decode_payload, from_quote = _resolve_payload(inline_payload, quoted_text)
                if decode_payload:
                    decode_lang: Literal["en", "th"] = (
                        "th" if THAI_CHAR_RE.search(decode_payload) else "en"
                    )
                else:
                    decode_lang = "th" if THAI_CHAR_RE.search(cmd_word) else "en"
                return ParsedMessage(
                    command=CommandType.DECODE,
                    direction=None,
                    output_lang=decode_lang,
                    payload=decode_payload,
                    used_handle=used_handle,
                    from_quote=from_quote,
                )
            if cmd_word in EXPLICIT_TH_COMMANDS:
                return _build_translation(
                    inline_text=inline_payload,
                    quoted_text=quoted_text,
                    used_handle=used_handle,
                    fallback_lang="th",
                    forced_direction=TranslationDirection.EN_TO_TH,
                )
            if cmd_word in EXPLICIT_EN_COMMANDS:
                return _build_translation(
                    inline_text=inline_payload,
                    quoted_text=quoted_text,
                    used_handle=used_handle,
                    fallback_lang="en",
                    forced_direction=TranslationDirection.TH_TO_EN,
                )
            if cmd_word == "translate":
                return _build_translation(
                    inline_text=inline_payload,
                    quoted_text=quoted_text,
                    used_handle=used_handle,
                    fallback_lang="en",
                )
            if cmd_word == "แปล":
                return _build_translation(
                    inline_text=inline_payload,
                    quoted_text=quoted_text,
                    used_handle=used_handle,
                    fallback_lang="th",
                )
            if cmd_word == "help":
                return ParsedMessage(
                    command=CommandType.HELP,
                    direction=None,
                    output_lang="en",
                    payload=inline_payload,
                    used_handle=used_handle,
                )
            if cmd_word in THAI_HELP_COMMANDS:
                return ParsedMessage(
                    command=CommandType.HELP,
                    direction=None,
                    output_lang="th",
                    payload=inline_payload,
                    used_handle=used_handle,
                )

        return _build_translation(
            inline_text=remainder,
            quoted_text=quoted_text,
            used_handle=used_handle,
            fallback_lang=handle_lang,
        )

    if require_handle:
        return None

    direction, output_lang = _detect_direction(text, fallback_lang="th")
    return ParsedMessage(
        command=CommandType.TRANSLATE,
        direction=direction,
        output_lang=output_lang,
        payload=text,
        used_handle=None,
    )
