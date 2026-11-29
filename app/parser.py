"""Inbound WhatsApp command and language-handle parser for Mai."""

from dataclasses import dataclass
from enum import Enum
import re
from typing import Literal

from app.translator import TranslationDirection

# Avoid \b word boundaries around Thai scripts because combining vowel/tone
# marks sit inside Thai words and break ASCII word-boundary assumptions.
HANDLE_RE = re.compile(r"^@(mai|ใหม่)(?:\s+(.*))?$", re.IGNORECASE | re.DOTALL)
COMMAND_RE = re.compile(
    r"^(explain|อธิบาย|translate|แปลเป็นภาษาไทย|แปลเป็นไทย|แปลเป็นภาษาอังกฤษ|แปลเป็นอังกฤษ|แปล|help|ช่วยเหลือ|ช่วยด้วย|ช่วย|วิธีใช้)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
TARGET_TH_RE = re.compile(
    r"^(?:to\s+(?:thai|th)|th|เป็น(?:ภาษา)?ไทย)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
TARGET_EN_RE = re.compile(
    r"^(?:to\s+(?:english|en)|en|เป็น(?:ภาษา)?อังกฤษ)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
THAI_LAUGH_RE = re.compile(r"(?:^|\s)5{3,}\+?(?:\s|$)")
THAI_HELP_COMMANDS = frozenset({"ช่วย", "ช่วยเหลือ", "ช่วยด้วย", "วิธีใช้"})
EXPLICIT_TH_COMMANDS = frozenset({"แปลเป็นไทย", "แปลเป็นภาษาไทย"})
EXPLICIT_EN_COMMANDS = frozenset({"แปลเป็นอังกฤษ", "แปลเป็นภาษาอังกฤษ"})


class CommandType(str, Enum):
    """Supported inbound command modes."""

    TRANSLATE = "TRANSLATE"
    EXPLAIN = "EXPLAIN"
    HELP = "HELP"


@dataclass(frozen=True)
class ParsedMessage:
    """Normalized routing instruction extracted from an inbound message body."""

    command: CommandType
    direction: TranslationDirection | None
    output_lang: Literal["en", "th"]
    payload: str
    used_handle: str | None = None


def _resolve_payload(inline_text: str, quoted_text: str | None) -> str:
    """Prefer inline text when present; otherwise fall back to quoted message text."""
    if inline_text:
        return inline_text
    return (quoted_text or "").strip()


def _extract_explicit_target(
    inline_text: str,
) -> tuple[TranslationDirection | None, str]:
    """Strip an explicit target-language modifier (e.g. ``to thai``, ``to en``)."""
    th_match = TARGET_TH_RE.match(inline_text)
    if th_match:
        return TranslationDirection.EN_TO_TH, (th_match.group(1) or "").strip()

    en_match = TARGET_EN_RE.match(inline_text)
    if en_match:
        return TranslationDirection.TH_TO_EN, (en_match.group(1) or "").strip()

    return None, inline_text


def _detect_direction(
    payload: str, fallback_lang: Literal["en", "th"]
) -> tuple[TranslationDirection, Literal["en", "th"]]:
    """Auto-detect Thai vs. English script on payload, falling back when empty."""
    if not payload:
        if fallback_lang == "en":
            return TranslationDirection.TH_TO_EN, "en"
        return TranslationDirection.EN_TO_TH, "th"

    if THAI_CHAR_RE.search(payload) or THAI_LAUGH_RE.search(payload):
        return TranslationDirection.TH_TO_EN, "en"
    return TranslationDirection.EN_TO_TH, "th"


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

    payload = _resolve_payload(inline_text, quoted_text)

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
        )

    direction, output_lang = _detect_direction(payload, fallback_lang=fallback_lang)
    return ParsedMessage(
        command=CommandType.TRANSLATE,
        direction=direction,
        output_lang=output_lang,
        payload=payload,
        used_handle=used_handle,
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
    handle_match = HANDLE_RE.match(text)

    if handle_match:
        raw_handle = handle_match.group(1)
        used_handle = f"@{raw_handle}"
        handle_lang: Literal["en", "th"] = "en" if raw_handle.lower() == "mai" else "th"
        remainder = (handle_match.group(2) or "").strip()

        cmd_match = COMMAND_RE.match(remainder)
        if cmd_match:
            cmd_word = cmd_match.group(1).lower()
            inline_payload = (cmd_match.group(2) or "").strip()

            if cmd_word == "explain":
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="en",
                    payload=_resolve_payload(inline_payload, quoted_text),
                    used_handle=used_handle,
                )
            if cmd_word == "อธิบาย":
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="th",
                    payload=_resolve_payload(inline_payload, quoted_text),
                    used_handle=used_handle,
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
