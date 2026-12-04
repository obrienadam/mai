"""Language script detection and command enums for Mai."""

from enum import Enum
import re
from typing import Literal

from app.translator import TranslationDirection

THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")
THAI_LAUGH_RE = re.compile(
    r"(?:^|(?<![A-Za-z0-9\u0E00-\u0E7F\-/$฿]))5{3,}\+?(?![A-Za-z0-9\u0E00-\u0E7F\-/])"
)


class CommandType(str, Enum):
    """Supported Web UI action modes returned in API responses."""

    TRANSLATE = "TRANSLATE"
    EXPLAIN = "EXPLAIN"
    DECODE = "DECODE"


def detect_translation_direction(
    payload: str, fallback_lang: Literal["en", "th"] = "th"
) -> tuple[TranslationDirection, Literal["en", "th"]]:
    """Auto-detect Thai vs. English script on payload, falling back when empty.

    Thai Unicode characters or standalone Thai chat laughs (``555``, ``5555+``)
    route to ``TH_TO_EN``; all other text routes to ``EN_TO_TH``.
    """
    if not payload:
        if fallback_lang == "en":
            return TranslationDirection.TH_TO_EN, "en"
        return TranslationDirection.EN_TO_TH, "th"

    if THAI_CHAR_RE.search(payload) or THAI_LAUGH_RE.search(payload):
        return TranslationDirection.TH_TO_EN, "en"
    return TranslationDirection.EN_TO_TH, "th"
