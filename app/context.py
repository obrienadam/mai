"""Adaptive, tiered conversation-context memory for Mai."""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import logging
import re
import time
import unicodedata

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

MEDIA_PLACEHOLDERS = frozenset(
    {
        "[image]",
        "[gif]",
        "[album message]",
        "[sticker]",
        "[video]",
        "[audio]",
        "[unknown message]",
    }
)
LAUGH_TOKEN_RE = re.compile(
    r"^(?:5{3,}\+?|h(?:[ae]+h)+[ae]*|l+o+l+|l+m+a+o+|ฮ่า+)$",
    re.IGNORECASE,
)
ASCII_ACK_TOKENS = frozenset({"ok", "okay", "k", "kk"})
THAI_CHAR_RE = re.compile(r"[\u0E00-\u0E7F]")


class ChatTurn(BaseModel):
    """A single recorded message turn within a WhatsApp chat."""

    sender_id: str
    sender_name: str | None = None
    text: str
    timestamp: float
    translated_text: str | None = None
    is_noise: bool = False


def format_turn_line(turn: ChatTurn) -> str:
    """Format a turn concisely for inclusion in a disambiguation or summary prompt."""
    speaker = (turn.sender_name or turn.sender_id or "User").strip()
    line = f"- {speaker}: {turn.text.strip()}"
    if (
        turn.translated_text
        and turn.translated_text.strip()
        and turn.translated_text.strip() != turn.text.strip()
    ):
        line = f"{line} (translated: {turn.translated_text.strip()})"
    return line


def _format_gap_marker(gap_seconds: float) -> str | None:
    """Return a concise elapsed-time separator when turns are >= 5 minutes apart."""
    if gap_seconds < 300:
        return None
    minutes = int(round(gap_seconds / 60))
    if minutes < 60:
        return f"--- {minutes}m later ---"
    hours = minutes // 60
    rem_mins = minutes % 60
    if rem_mins >= 10:
        return f"--- {hours}h {rem_mins}m later ---"
    return f"--- {hours}h later ---"


class ContextSnapshot(BaseModel):
    """Tiered context window assembled for a translation or explanation call."""

    summary: str | None = None
    recent_turns: list[ChatTurn] = Field(default_factory=list)
    quoted_text: str | None = None

    def format_for_prompt(self) -> str | None:
        """Render non-empty context tiers with explicit anti-translation delimiters."""
        sections: list[str] = []

        if self.summary and self.summary.strip():
            sections.append(
                "[CHAT PROFILE & RECENT SUMMARY]\n"
                f"{self.summary.strip()}"
            )

        if self.recent_turns:
            turn_lines: list[str] = []
            prev_ts: float | None = None
            for turn in self.recent_turns:
                if prev_ts is not None:
                    gap_marker = _format_gap_marker(turn.timestamp - prev_ts)
                    if gap_marker:
                        turn_lines.append(gap_marker)
                turn_lines.append(format_turn_line(turn))
                prev_ts = turn.timestamp
            sections.append(
                "[RECENT CONVERSATION CONTEXT — FOR DISAMBIGUATION ONLY, DO NOT TRANSLATE]\n"
                + "\n".join(turn_lines)
            )

        if self.quoted_text and self.quoted_text.strip():
            sections.append(
                "[QUOTED MESSAGE BEING REPLIED TO]\n"
                f"{self.quoted_text.strip()}"
            )

        if not sections:
            return None
        return "\n\n".join(sections)


def is_noise_turn(text: str) -> bool:
    """Return True for reactions, emojis, laughs, or placeholders that lack topic info.

    Short substantive Thai/English replies (e.g. ``ได้``, ``เยี่ยม``, ``อาจจะ``)
    are explicitly preserved as non-noise so they remain in context.
    """
    stripped = text.strip()
    if not stripped:
        return True

    lowered = stripped.lower()
    if lowered in MEDIA_PLACEHOLDERS:
        return True

    has_thai = bool(THAI_CHAR_RE.search(stripped))
    has_alnum = any(ch.isalnum() for ch in stripped)
    if not has_thai and not has_alnum:
        # Pure emoji, whitespace, or punctuation bubble (regardless of length).
        return True

    # Handle variation selectors / emoji modifiers mixed only with punctuation.
    meaningful_chars = [
        ch
        for ch in stripped
        if ch.isalnum() or unicodedata.category(ch).startswith(("L", "N"))
    ]
    if not meaningful_chars:
        return True

    if len(stripped) > 12:
        return False

    if lowered in ASCII_ACK_TOKENS or LAUGH_TOKEN_RE.match(stripped):
        return True

    return False


@dataclass
class _ChatMemory:
    """Internal per-chat state holding turns and rolling Tier-2 summary."""

    turns: list[ChatTurn] = field(default_factory=list)
    summary: str | None = None
    turns_since_summary: int = 0
    pending_rollover_summary: bool = False
    summary_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    summary_retry_after_turns: int = 0
    summary_retry_after_ts: float = 0.0


SummarizerFn = Callable[[str | None, list[ChatTurn]], Awaitable[str | None]]


class AdaptiveContextManager:
    """Three-tier adaptive memory: session-aware window, rolling summary, quoted anchor."""

    def __init__(
        self,
        session_gap_seconds: float = 2700.0,
        max_substantive_turns: int = 12,
        max_total_turns: int = 24,
        max_context_chars: int = 2400,
        summary_interval: int = 15,
        max_chats: int = 200,
        max_stored_turns: int = 80,
        summary_failure_backoff_seconds: float = 120.0,
        summary_failure_backoff_turns: int = 5,
    ) -> None:
        self.session_gap_seconds = session_gap_seconds
        self.max_substantive_turns = max_substantive_turns
        self.max_total_turns = max_total_turns
        self.max_context_chars = max_context_chars
        self.summary_interval = summary_interval
        self.max_chats = max_chats
        self.max_stored_turns = max_stored_turns
        self.summary_failure_backoff_seconds = summary_failure_backoff_seconds
        self.summary_failure_backoff_turns = summary_failure_backoff_turns
        self._chats: OrderedDict[str, _ChatMemory] = OrderedDict()

    def _get_or_create(self, chat_id: str) -> _ChatMemory:
        if chat_id in self._chats:
            self._chats.move_to_end(chat_id)
            return self._chats[chat_id]

        memory = _ChatMemory()
        self._chats[chat_id] = memory
        while len(self._chats) > self.max_chats:
            self._chats.popitem(last=False)
        return memory

    def record_turn(
        self,
        chat_id: str,
        text: str,
        sender_id: str = "unknown",
        sender_name: str | None = None,
        timestamp: float | None = None,
        translated_text: str | None = None,
    ) -> ChatTurn:
        """Record a message turn for ``chat_id`` and update LRU/summary counters."""
        ts = time.time() if timestamp is None else float(timestamp)
        turn = ChatTurn(
            sender_id=sender_id,
            sender_name=sender_name,
            text=text,
            timestamp=ts,
            translated_text=translated_text,
            is_noise=is_noise_turn(text),
        )
        memory = self._get_or_create(chat_id)
        if (
            memory.turns
            and (ts - memory.turns[-1].timestamp > self.session_gap_seconds)
            and memory.turns_since_summary >= 4
        ):
            memory.pending_rollover_summary = True
        memory.turns.append(turn)
        if len(memory.turns) > self.max_stored_turns:
            memory.turns = memory.turns[-self.max_stored_turns :]
        memory.turns_since_summary += 1
        return turn

    def attach_translation(
        self,
        chat_id: str,
        original_text: str,
        translated_text: str,
    ) -> bool:
        """Attach ``translated_text`` to the most recent matching turn without duplicating it."""
        memory = self._chats.get(chat_id)
        if memory is None:
            return False
        needle = original_text.strip()
        if not needle:
            return False
        for turn in reversed(memory.turns):
            if turn.text.strip() == needle:
                turn.translated_text = translated_text
                return True
        return False

    def get_context_window(
        self,
        chat_id: str,
        now: float | None = None,
        quoted_text: str | None = None,
    ) -> ContextSnapshot:
        """Build a session-aware, noise-resilient context snapshot for ``chat_id``."""
        cleaned_quote = quoted_text.strip() if quoted_text and quoted_text.strip() else None
        memory = self._chats.get(chat_id)
        if memory is None:
            return ContextSnapshot(
                summary=None,
                recent_turns=[],
                quoted_text=cleaned_quote,
            )

        self._chats.move_to_end(chat_id)
        if not memory.turns:
            return ContextSnapshot(
                summary=memory.summary,
                recent_turns=[],
                quoted_text=cleaned_quote,
            )

        effective_now = time.time() if now is None else float(now)
        selected_reversed: list[ChatTurn] = []
        substantive_count = 0
        total_count = 0
        total_chars = 0
        prev_ts = effective_now

        for turn in reversed(memory.turns):
            if prev_ts - turn.timestamp > self.session_gap_seconds:
                break
            prev_ts = min(prev_ts, turn.timestamp)

            if total_count >= self.max_total_turns:
                break
            if not turn.is_noise and substantive_count >= self.max_substantive_turns:
                break

            line_len = len(format_turn_line(turn)) + 1
            if selected_reversed and total_chars + line_len > self.max_context_chars:
                break

            if not selected_reversed and line_len > self.max_context_chars:
                # Keep the newest turn even if very long, trimmed to fit budget.
                budget = max(80, self.max_context_chars - 32)
                turn = turn.model_copy(update={"text": turn.text[:budget].rstrip() + "..."})
                line_len = len(format_turn_line(turn)) + 1

            selected_reversed.append(turn)
            total_count += 1
            if not turn.is_noise:
                substantive_count += 1
            total_chars += line_len

        selected_reversed.reverse()
        return ContextSnapshot(
            summary=memory.summary,
            recent_turns=selected_reversed,
            quoted_text=cleaned_quote,
        )

    def needs_summary(self, chat_id: str, now: float | None = None) -> bool:
        """Return True when enough unsummarized turns or a session rollover occurred."""
        memory = self._chats.get(chat_id)
        if memory is None or not memory.turns:
            return False

        effective_now = time.time() if now is None else float(now)
        if memory.summary_retry_after_turns > 0:
            if (
                memory.turns_since_summary < memory.summary_retry_after_turns
                and effective_now < memory.summary_retry_after_ts
            ):
                return False

        if memory.pending_rollover_summary or memory.turns_since_summary >= self.summary_interval:
            return True

        latest_ts = memory.turns[-1].timestamp
        if (
            effective_now - latest_ts > self.session_gap_seconds
            and memory.turns_since_summary >= 4
        ):
            return True

        return False

    async def maybe_update_summary(
        self,
        chat_id: str,
        summarizer: SummarizerFn,
        now: float | None = None,
    ) -> str | None:
        """Lazily refresh the Tier-2 rolling summary with per-chat locking and backoff."""
        if not self.needs_summary(chat_id, now=now):
            return None

        memory = self._chats.get(chat_id)
        if memory is None:
            return None

        async with memory.summary_lock:
            if not self.needs_summary(chat_id, now=now):
                return None

            effective_now = time.time() if now is None else float(now)
            try:
                updated = await summarizer(memory.summary, list(memory.turns[-30:]))
            except Exception:
                logger.exception("Context summarizer raised unexpectedly for chat %s.", chat_id)
                updated = None

            if updated and updated.strip():
                memory.summary = updated.strip()
                memory.turns_since_summary = 0
                memory.pending_rollover_summary = False
                memory.summary_retry_after_turns = 0
                memory.summary_retry_after_ts = 0.0
                return memory.summary

            # Back off after empty/failed summarization to prevent per-turn retry storms.
            memory.pending_rollover_summary = False
            memory.summary_retry_after_turns = (
                memory.turns_since_summary + self.summary_failure_backoff_turns
            )
            memory.summary_retry_after_ts = (
                effective_now + self.summary_failure_backoff_seconds
            )
            return None

    def clear(self, chat_id: str | None = None) -> None:
        """Clear memory for one chat or all chats."""
        if chat_id is None:
            self._chats.clear()
        else:
            self._chats.pop(chat_id, None)
