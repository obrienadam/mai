"""Unit tests for Mai's adaptive three-tier conversation context manager."""

import asyncio
from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized

from app.context import (
    AdaptiveContextManager,
    ContextSnapshot,
    is_noise_turn,
)


class ContextManagerTest(parameterized.TestCase):
    """Tests for noise filtering, session cutoffs, budgets, LRU, and Tier-2 summaries."""

    @parameterized.named_parameters(
        dict(testcase_name="empty", text="   ", expected=True),
        dict(testcase_name="emoji_only", text="😂😂", expected=True),
        dict(testcase_name="long_emoji_burst", text="😂" * 15, expected=True),
        dict(testcase_name="heart_sparkles", text="❤️✨", expected=True),
        dict(testcase_name="thai_laugh", text="5555+", expected=True),
        dict(testcase_name="english_laugh", text="hahaha", expected=True),
        dict(testcase_name="lol", text="lol", expected=True),
        dict(testcase_name="short_ok", text="ok", expected=True),
        dict(testcase_name="image_placeholder", text="[Image]", expected=True),
        dict(testcase_name="album_placeholder", text="[album message]", expected=True),
        dict(testcase_name="thai_dai", text="ได้", expected=False),
        dict(testcase_name="thai_yiam", text="เยี่ยม", expected=False),
        dict(testcase_name="thai_maybe", text="อาจจะ", expected=False),
        dict(testcase_name="english_phrase", text="One sec", expected=False),
        dict(testcase_name="thai_question", text="กินข้าวยัง", expected=False),
    )
    def test_is_noise_turn(self, text: str, expected: bool) -> None:
        self.assertEqual(is_noise_turn(text), expected)

    def test_session_gap_drops_old_turns_while_keeping_summary_and_quote(self) -> None:
        mgr = AdaptiveContextManager(session_gap_seconds=2700.0)
        mgr.record_turn("chat-1", "Going to the hospital", sender_id="u1", timestamp=1000.0)
        mgr.record_turn("chat-1", "Hope everything is okay", sender_id="u2", timestamp=1030.0)

        # Manually seed Tier-2 summary to verify it survives session gap cutoff.
        mgr._chats["chat-1"].summary = "- Warm supportive tone between friends."

        # 2 hours later, a new session starts.
        mgr.record_turn("chat-1", "Just got promoted!", sender_id="u1", timestamp=8200.0)
        snap = mgr.get_context_window("chat-1", now=8210.0, quoted_text="Congrats!")

        self.assertEqual([t.text for t in snap.recent_turns], ["Just got promoted!"])
        self.assertEqual(snap.summary, "- Warm supportive tone between friends.")
        self.assertEqual(snap.quoted_text, "Congrats!")

        formatted = snap.format_for_prompt()
        self.assertIsNotNone(formatted)
        assert formatted is not None
        self.assertIn("[CHAT PROFILE & RECENT SUMMARY]", formatted)
        self.assertIn("[RECENT CONVERSATION CONTEXT", formatted)
        self.assertIn("[QUOTED MESSAGE BEING REPLIED TO]", formatted)
        self.assertNotIn("hospital", formatted)

    def test_empty_turns_after_gap_still_keeps_summary_and_quote(self) -> None:
        mgr = AdaptiveContextManager(session_gap_seconds=1800.0)
        mgr.record_turn("chat-1", "Old topic", sender_id="u1", timestamp=1000.0)
        mgr._chats["chat-1"].summary = "- Casual friends."

        snap = mgr.get_context_window("chat-1", now=5000.0, quoted_text="Earlier quote")
        self.assertEqual(snap.recent_turns, [])
        self.assertEqual(snap.summary, "- Casual friends.")
        self.assertEqual(snap.quoted_text, "Earlier quote")

    def test_noise_burst_does_not_evict_substantive_turns(self) -> None:
        mgr = AdaptiveContextManager(
            max_substantive_turns=2,
            max_total_turns=12,
        )
        mgr.record_turn("chat-1", "Older topic", sender_id="u1", timestamp=100.0)
        mgr.record_turn("chat-1", "Are you free at 7?", sender_id="u1", timestamp=110.0)
        mgr.record_turn("chat-1", "Let's grab sushi", sender_id="u2", timestamp=115.0)
        for idx, noise in enumerate(["😂", "5555", "❤️", "ok", "[GIF]", "lol"]):
            mgr.record_turn("chat-1", noise, sender_id="u1", timestamp=120.0 + idx)

        snap = mgr.get_context_window("chat-1", now=130.0)
        texts = [t.text for t in snap.recent_turns]

        self.assertNotIn("Older topic", texts)
        self.assertIn("Are you free at 7?", texts)
        self.assertIn("Let's grab sushi", texts)
        self.assertEqual(len([t for t in snap.recent_turns if not t.is_noise]), 2)

    def test_char_budget_truncates_older_turns(self) -> None:
        mgr = AdaptiveContextManager(max_context_chars=120)
        mgr.record_turn("chat-1", "A" * 70, sender_id="u1", sender_name="S1", timestamp=10.0)
        mgr.record_turn("chat-1", "B" * 70, sender_id="u2", sender_name="S2", timestamp=20.0)

        snap = mgr.get_context_window("chat-1", now=25.0)
        self.assertEqual(len(snap.recent_turns), 1)
        self.assertEqual(snap.recent_turns[0].text, "B" * 70)

        # Single oversized turn is truncated safely rather than dropped.
        mgr.clear("chat-1")
        mgr.record_turn("chat-1", "X" * 300, sender_id="u1", timestamp=30.0)
        snap_long = mgr.get_context_window("chat-1", now=35.0)
        self.assertEqual(len(snap_long.recent_turns), 1)
        self.assertTrue(snap_long.recent_turns[0].text.endswith("..."))

    def test_lru_eviction_keeps_most_recently_used_chats(self) -> None:
        mgr = AdaptiveContextManager(max_chats=2)
        mgr.record_turn("chat-a", "msg a", timestamp=10.0)
        mgr.record_turn("chat-b", "msg b", timestamp=11.0)
        # Touch chat-a so chat-b becomes least recently used.
        mgr.get_context_window("chat-a", now=12.0)
        mgr.record_turn("chat-c", "msg c", timestamp=13.0)

        self.assertIn("chat-a", mgr._chats)
        self.assertNotIn("chat-b", mgr._chats)
        self.assertIn("chat-c", mgr._chats)

    def test_maybe_update_summary_on_interval_and_session_rollover(self) -> None:
        mgr = AdaptiveContextManager(session_gap_seconds=1000.0, summary_interval=5)
        summarizer = mock.AsyncMock(return_value="- Friendly planning chat.")

        for i in range(4):
            mgr.record_turn("chat-1", f"turn {i}", timestamp=100.0 + i)
        # Below interval and no session gap yet -> should not summarize.
        res1 = asyncio.run(mgr.maybe_update_summary("chat-1", summarizer, now=110.0))
        self.assertIsNone(res1)
        summarizer.assert_not_awaited()

        # Cross session gap with 4 unsummarized turns -> triggers rollover summary.
        res2 = asyncio.run(mgr.maybe_update_summary("chat-1", summarizer, now=2000.0))
        self.assertEqual(res2, "- Friendly planning chat.")
        summarizer.assert_awaited_once()
        self.assertEqual(mgr._chats["chat-1"].turns_since_summary, 0)

        # Next: verify passive post-gap turn also sets pending_rollover_summary.
        summarizer.reset_mock()
        for i in range(4):
            mgr.record_turn("chat-1", f"session2 turn {i}", timestamp=2010.0 + i)
        mgr.record_turn("chat-1", "session3 passive turn", timestamp=4000.0)
        res3 = asyncio.run(mgr.maybe_update_summary("chat-1", summarizer, now=4005.0))
        self.assertEqual(res3, "- Friendly planning chat.")
        summarizer.assert_awaited_once()

    def test_clear_one_or_all_chats(self) -> None:
        mgr = AdaptiveContextManager()
        mgr.record_turn("chat-1", "hello", timestamp=1.0)
        mgr.record_turn("chat-2", "world", timestamp=2.0)

        mgr.clear("chat-1")
        self.assertNotIn("chat-1", mgr._chats)
        self.assertIn("chat-2", mgr._chats)

        mgr.clear()
        self.assertEqual(len(mgr._chats), 0)

    def test_empty_snapshot_formats_as_none(self) -> None:
        snap = ContextSnapshot()
        self.assertIsNone(snap.format_for_prompt())

    def test_summary_failure_applies_backoff_and_prevents_retry_storm(self) -> None:
        mgr = AdaptiveContextManager(
            summary_interval=2,
            summary_failure_backoff_seconds=120.0,
            summary_failure_backoff_turns=3,
        )
        mgr.record_turn("chat-1", "First message", timestamp=100.0)
        mgr.record_turn("chat-1", "Second message", timestamp=110.0)
        self.assertTrue(mgr.needs_summary("chat-1", now=115.0))

        failing_summarizer = mock.AsyncMock(return_value=None)
        res = asyncio.run(
            mgr.maybe_update_summary("chat-1", failing_summarizer, now=115.0)
        )
        self.assertIsNone(res)
        # Immediately after failure, backoff suppresses retry storm.
        self.assertFalse(mgr.needs_summary("chat-1", now=120.0))
        # Once backoff duration elapses, summarization can retry.
        self.assertTrue(mgr.needs_summary("chat-1", now=250.0))

    def test_concurrent_maybe_update_summary_serializes_with_lock(self) -> None:
        mgr = AdaptiveContextManager(summary_interval=2)
        mgr.record_turn("chat-1", "Topic one", timestamp=10.0)
        mgr.record_turn("chat-1", "Topic two", timestamp=20.0)

        call_count = 0

        async def slow_summarizer(_existing, _turns):
            nonlocal call_count
            call_count += 1
            await asyncio.sleep(0.02)
            return "- Concise summary."

        async def run_both():
            return await asyncio.gather(
                mgr.maybe_update_summary("chat-1", slow_summarizer, now=25.0),
                mgr.maybe_update_summary("chat-1", slow_summarizer, now=25.0),
            )

        results = asyncio.run(run_both())
        self.assertEqual(call_count, 1)
        self.assertIn("- Concise summary.", results)

    def test_attach_translation_updates_original_speaker_turn(self) -> None:
        mgr = AdaptiveContextManager()
        mgr.record_turn(
            "chat-1",
            "Did you eat lunch?",
            sender_id="alice",
            sender_name="Alice",
            timestamp=100.0,
        )
        updated = mgr.attach_translation(
            "chat-1", "Did you eat lunch?", "ทานข้าวกลางวันหรือยังนะ"
        )
        self.assertTrue(updated)
        turns = mgr.get_context_window("chat-1", now=110.0).recent_turns
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0].sender_name, "Alice")
        self.assertEqual(turns[0].translated_text, "ทานข้าวกลางวันหรือยังนะ")

    def test_format_for_prompt_inserts_time_gap_markers(self) -> None:
        mgr = AdaptiveContextManager(session_gap_seconds=3600.0)
        mgr.record_turn("chat-1", "Sorry I have to cancel tonight", sender_name="Me", timestamp=1000.0)
        mgr.record_turn("chat-1", "ไม่เป็นไร", sender_name="Partner", timestamp=1900.0)
        formatted = mgr.get_context_window("chat-1", now=1910.0).format_for_prompt()
        self.assertIsNotNone(formatted)
        assert formatted is not None
        self.assertIn("--- 15m later ---", formatted)


if __name__ == "__main__":
    absltest.main()
