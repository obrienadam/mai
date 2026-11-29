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
    r"^(explain|อธิบาย|translate|แปล|help|ช่วยเหลือ|ช่วยด้วย|ช่วย|วิธีใช้)(?:\s+(.*))?$",
    re.IGNORECASE | re.DOTALL,
)
THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
THAI_HELP_COMMANDS = frozenset({"ช่วย", "ช่วยเหลือ", "ช่วยด้วย", "วิธีใช้"})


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


def parse_incoming_message(body: str) -> ParsedMessage:
    """Parse ``@Mai`` / ``@ใหม่`` handles and commands into a routing decision.

    Routing rules:
    - Explicit commands determine the output language regardless of handle:
      - ``explain`` -> ``EXPLAIN`` in English
      - ``อธิบาย`` -> ``EXPLAIN`` in Thai
      - ``translate`` -> ``TRANSLATE`` Thai -> English
      - ``แปล`` -> ``TRANSLATE`` English -> Thai
      - ``help`` -> ``HELP`` in English
      - ``ช่วย`` / ``ช่วยเหลือ`` / ``ช่วยด้วย`` / ``วิธีใช้`` -> ``HELP`` in Thai
    - Handle without an explicit command routes by handle language:
      - ``@Mai <text>`` -> ``TRANSLATE`` Thai -> English
      - ``@ใหม่ <text>`` -> ``TRANSLATE`` English -> Thai
    - Bare message without a handle auto-detects script:
      - Contains Thai characters -> ``TRANSLATE`` Thai -> English
      - Otherwise -> ``TRANSLATE`` English -> Thai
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
            payload = (cmd_match.group(2) or "").strip()

            if cmd_word == "explain":
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="en",
                    payload=payload,
                    used_handle=used_handle,
                )
            if cmd_word == "อธิบาย":
                return ParsedMessage(
                    command=CommandType.EXPLAIN,
                    direction=None,
                    output_lang="th",
                    payload=payload,
                    used_handle=used_handle,
                )
            if cmd_word == "translate":
                return ParsedMessage(
                    command=CommandType.TRANSLATE,
                    direction=TranslationDirection.TH_TO_EN,
                    output_lang="en",
                    payload=payload,
                    used_handle=used_handle,
                )
            if cmd_word == "แปล":
                return ParsedMessage(
                    command=CommandType.TRANSLATE,
                    direction=TranslationDirection.EN_TO_TH,
                    output_lang="th",
                    payload=payload,
                    used_handle=used_handle,
                )
            if cmd_word == "help":
                return ParsedMessage(
                    command=CommandType.HELP,
                    direction=None,
                    output_lang="en",
                    payload=payload,
                    used_handle=used_handle,
                )
            if cmd_word in THAI_HELP_COMMANDS:
                return ParsedMessage(
                    command=CommandType.HELP,
                    direction=None,
                    output_lang="th",
                    payload=payload,
                    used_handle=used_handle,
                )

        default_direction = (
            TranslationDirection.TH_TO_EN
            if handle_lang == "en"
            else TranslationDirection.EN_TO_TH
        )
        return ParsedMessage(
            command=CommandType.TRANSLATE,
            direction=default_direction,
            output_lang=handle_lang,
            payload=remainder,
            used_handle=used_handle,
        )

    if THAI_CHAR_RE.search(text):
        return ParsedMessage(
            command=CommandType.TRANSLATE,
            direction=TranslationDirection.TH_TO_EN,
            output_lang="en",
            payload=text,
            used_handle=None,
        )

    return ParsedMessage(
        command=CommandType.TRANSLATE,
        direction=TranslationDirection.EN_TO_TH,
        output_lang="th",
        payload=text,
        used_handle=None,
    )
