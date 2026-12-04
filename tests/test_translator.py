"""Unit tests for the Gemini translation and explanation engine."""

import asyncio
from types import SimpleNamespace
from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from google.genai.errors import APIError

from app.context import ChatTurn
from app.prompts import (
    CONTEXT_SUMMARY_SYSTEM_PROMPT,
    CONTEXT_SUMMARY_SYSTEM_PROMPT_TH,
    DECODE_EN_TO_TH_SYSTEM_PROMPT,
    DECODE_SYSTEM_PROMPT,
    EN_TO_TH_SYSTEM_PROMPT,
    EXPLAIN_SYSTEM_PROMPT_EN,
    EXPLAIN_SYSTEM_PROMPT_TH,
    ISAAN_DECODE_ADDENDUM,
    ISAAN_DECODE_EN_TO_TH_ADDENDUM,
    ISAAN_EN_TO_TH_ADDENDUM,
    ISAAN_EXPLAIN_ADDENDUM_EN,
    ISAAN_EXPLAIN_ADDENDUM_TH,
    ISAAN_TH_TO_EN_ADDENDUM,
    TH_TO_EN_SYSTEM_PROMPT,
    THAI_TONE_OUTPUT_ADDENDUM,
)
from app.translator import (
    GeminiDecodeSchema,
    GeminiTranslationSchema,
    MaiTranslator,
    TranslationDirection,
    format_contextual_input,
)


class _FakeAPIError(APIError):
    """Test double matching ``google.genai.errors.APIError`` regardless of init args."""

    def __init__(self, code: int = 429, message: str = "Rate limit exceeded") -> None:
        Exception.__init__(self, message)
        self.code = code


class TranslatorTest(parameterized.TestCase):
    """Tests for ``MaiTranslator`` bi-directional translation and error fallbacks."""

    def setUp(self) -> None:
        super().setUp()
        self.generate_content = mock.AsyncMock()
        fake_client = SimpleNamespace(
            aio=SimpleNamespace(
                models=SimpleNamespace(generate_content=self.generate_content)
            )
        )
        client_patcher = mock.patch(
            "app.translator.genai.Client",
            return_value=fake_client,
        )
        self.mock_client_cls = client_patcher.start()
        self.addCleanup(client_patcher.stop)

        self.translator = MaiTranslator(api_key="test-key")

    def test_default_model_and_timeout(self) -> None:
        self.assertEqual(self.translator._model, "gemini-3.5-flash-lite")
        self.mock_client_cls.assert_called_once()
        call_kwargs = self.mock_client_cls.call_args.kwargs
        self.assertEqual(call_kwargs["api_key"], "test-key")
        self.assertEqual(call_kwargs["http_options"].timeout, 15000)

    def test_prompts_are_not_hardcoded_to_specific_people(self) -> None:
        for prompt in (
            TH_TO_EN_SYSTEM_PROMPT,
            EN_TO_TH_SYSTEM_PROMPT,
            EXPLAIN_SYSTEM_PROMPT_EN,
            EXPLAIN_SYSTEM_PROMPT_TH,
            CONTEXT_SUMMARY_SYSTEM_PROMPT,
            CONTEXT_SUMMARY_SYSTEM_PROMPT_TH,
            DECODE_SYSTEM_PROMPT,
            DECODE_EN_TO_TH_SYSTEM_PROMPT,
            ISAAN_DECODE_ADDENDUM,
            ISAAN_DECODE_EN_TO_TH_ADDENDUM,
            ISAAN_TH_TO_EN_ADDENDUM,
            ISAAN_EN_TO_TH_ADDENDUM,
            ISAAN_EXPLAIN_ADDENDUM_EN,
            ISAAN_EXPLAIN_ADDENDUM_TH,
        ):
            self.assertNotIn("Adam", prompt)
            self.assertNotIn("อดัม", prompt)

    @parameterized.named_parameters(
        dict(
            testcase_name="th_to_en_with_cultural_note",
            direction=TranslationDirection.TH_TO_EN,
            input_text="กินข้าวยัง",
            expected_prompt=TH_TO_EN_SYSTEM_PROMPT,
            raw_json='{"translated_text": "Have you eaten yet?", "cultural_note": "Common Thai expression of care.", "tone": "caring"}',
            expected_text="Have you eaten yet?",
            expected_note="Common Thai expression of care.",
            expected_tone="caring",
        ),
        dict(
            testcase_name="en_to_th_strips_fences_and_blank_note",
            direction=TranslationDirection.EN_TO_TH,
            input_text="Where are you?",
            expected_prompt=EN_TO_TH_SYSTEM_PROMPT,
            raw_json='```json\n{"translated_text": "ตัวเองอยู่ไหนแล้วครับ", "cultural_note": "   ", "tone": "warm"}\n```',
            expected_text="ตัวเองอยู่ไหนแล้วครับ",
            expected_note=None,
            expected_tone="warm",
        ),
    )
    def test_translate_both_directions(
        self,
        direction: TranslationDirection,
        input_text: str,
        expected_prompt: str,
        raw_json: str,
        expected_text: str,
        expected_note: str | None,
        expected_tone: str | None,
    ) -> None:
        self.generate_content.return_value = SimpleNamespace(text=raw_json)

        result = asyncio.run(self.translator.translate(input_text, direction))

        self.assertFalse(result.is_fallback)
        self.assertEqual(result.translated_text, expected_text)
        self.assertEqual(result.cultural_note, expected_note)
        self.assertEqual(result.tone, expected_tone)

        call_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash-lite")
        self.assertEqual(call_kwargs["contents"], input_text)
        config = call_kwargs["config"]
        self.assertEqual(config.system_instruction, expected_prompt)
        self.assertEqual(config.response_mime_type, "application/json")
        self.assertIs(config.response_schema, GeminiTranslationSchema)

    @parameterized.named_parameters(
        dict(
            testcase_name="api_error_th_to_en",
            direction=TranslationDirection.TH_TO_EN,
            input_text="รักนะ",
            side_effect=_FakeAPIError(code=429, message="Quota exceeded"),
            return_text=None,
        ),
        dict(
            testcase_name="invalid_json_en_to_th",
            direction=TranslationDirection.EN_TO_TH,
            input_text="Miss you",
            side_effect=None,
            return_text="{not valid json",
        ),
        dict(
            testcase_name="empty_response_th_to_en",
            direction=TranslationDirection.TH_TO_EN,
            input_text="ได้",
            side_effect=None,
            return_text="   ",
        ),
        dict(
            testcase_name="unexpected_exception_en_to_th",
            direction=TranslationDirection.EN_TO_TH,
            input_text="Good night",
            side_effect=RuntimeError("network drop"),
            return_text=None,
        ),
    )
    def test_translate_graceful_fallback(
        self,
        direction: TranslationDirection,
        input_text: str,
        side_effect: Exception | None,
        return_text: str | None,
    ) -> None:
        if side_effect is not None:
            self.generate_content.side_effect = side_effect
        else:
            self.generate_content.return_value = SimpleNamespace(text=return_text)

        result = asyncio.run(self.translator.translate(input_text, direction))

        self.assertTrue(result.is_fallback)
        self.assertEqual(result.translated_text, input_text)
        self.assertIsNone(result.cultural_note)
        self.assertIsNone(result.tone)

    @parameterized.named_parameters(
        dict(
            testcase_name="explain_in_english",
            lang="en",
            expected_prompt=EXPLAIN_SYSTEM_PROMPT_EN,
            query="เกรงใจ",
            model_reply="Kreng-jai means being considerate of not imposing on someone.",
        ),
        dict(
            testcase_name="explain_in_thai",
            lang="th",
            expected_prompt=EXPLAIN_SYSTEM_PROMPT_TH,
            query="rain check",
            model_reply="rain check หมายถึงขอเลื่อนไปเป็นโอกาสหน้านะคะ",
        ),
    )
    def test_explain_success(
        self,
        lang: str,
        expected_prompt: str,
        query: str,
        model_reply: str,
    ) -> None:
        self.generate_content.return_value = SimpleNamespace(text=f"  {model_reply}  ")

        reply = asyncio.run(self.translator.explain(query, lang))  # type: ignore[arg-type]

        self.assertEqual(reply, model_reply)
        config = self.generate_content.await_args.kwargs["config"]
        self.assertEqual(config.system_instruction, expected_prompt)

    @parameterized.named_parameters(
        dict(
            testcase_name="explain_fallback_english",
            lang="en",
            expected_substring="couldn't generate an explanation",
        ),
        dict(
            testcase_name="explain_fallback_thai",
            lang="th",
            expected_substring="ขออภัยค่ะ",
        ),
    )
    def test_explain_error_fallback(
        self, lang: str, expected_substring: str
    ) -> None:
        self.generate_content.side_effect = _FakeAPIError(code=503, message="Down")

        reply = asyncio.run(self.translator.explain("test", lang))  # type: ignore[arg-type]

        self.assertIn(expected_substring, reply)

    def test_format_contextual_input(self) -> None:
        self.assertEqual(format_contextual_input("ได้", context=None), "ได้")
        self.assertEqual(format_contextual_input("ได้", context="   "), "ได้")
        formatted = format_contextual_input(
            "ได้",
            context="[RECENT CONVERSATION CONTEXT]\n- Friend: Promise?",
            sender_name="Nong",
        )
        self.assertIn("[CURRENT MESSAGE TO TRANSLATE ONLY]", formatted)
        self.assertIn("Nong: ได้", formatted)

    def test_translate_with_context_and_sender_name(self) -> None:
        self.generate_content.return_value = SimpleNamespace(
            text='{"translated_text": "Awesome!", "cultural_note": null, "tone": "enthusiastic"}'
        )

        result = asyncio.run(
            self.translator.translate(
                "เยี่ยม",
                TranslationDirection.TH_TO_EN,
                context="[RECENT CONVERSATION CONTEXT]\n- Friend: I got promoted!",
                sender_name="Beam",
            )
        )

        self.assertEqual(result.translated_text, "Awesome!")
        sent_contents = self.generate_content.await_args.kwargs["contents"]
        self.assertIn("[RECENT CONVERSATION CONTEXT]", sent_contents)
        self.assertIn("[CURRENT MESSAGE TO TRANSLATE ONLY]\nBeam: เยี่ยม", sent_contents)

    def test_explain_with_context(self) -> None:
        self.generate_content.return_value = SimpleNamespace(text="Explanation here.")

        reply = asyncio.run(
            self.translator.explain(
                "เฉยๆ",
                "en",
                context="[RECENT CONVERSATION CONTEXT]\n- Friend: Thai or sushi?",
            )
        )

        self.assertEqual(reply, "Explanation here.")
        sent_contents = self.generate_content.await_args.kwargs["contents"]
        self.assertIn("[RECENT CONVERSATION CONTEXT]", sent_contents)
        self.assertIn("[PHRASE OR MESSAGE TO EXPLAIN]\nเฉยๆ", sent_contents)

    def test_summarize_context_success_and_error_fallback(self) -> None:
        turns = [
            ChatTurn(
                sender_id="u1",
                sender_name="Alex",
                text="How was work?",
                timestamp=100.0,
            ),
            ChatTurn(
                sender_id="u2",
                sender_name="Ploy",
                text="เหนื่อยมากเลย",
                timestamp=110.0,
                translated_text="So tired!",
            ),
        ]
        self.generate_content.return_value = SimpleNamespace(
            text="  - Warm friends checking in after work.  "
        )
        summary = asyncio.run(self.translator.summarize_context(None, turns))
        self.assertEqual(summary, "- Warm friends checking in after work.")
        config = self.generate_content.await_args.kwargs["config"]
        self.assertEqual(config.system_instruction, CONTEXT_SUMMARY_SYSTEM_PROMPT)

        # On API error, existing summary is preserved gracefully.
        self.generate_content.side_effect = _FakeAPIError(code=500, message="Server error")
        preserved = asyncio.run(
            self.translator.summarize_context("- Existing summary.", turns)
        )
        self.assertEqual(preserved, "- Existing summary.")

    @parameterized.named_parameters(
        dict(
            testcase_name="isaan_th_to_en",
            direction=TranslationDirection.TH_TO_EN,
            text="คึดฮอดหลายเด้อ",
            expected_prompt=f"{TH_TO_EN_SYSTEM_PROMPT}{ISAAN_TH_TO_EN_ADDENDUM}",
            raw_json='{"translated_text": "Miss you so much!", "cultural_note": "Isaan expression of deep affection.", "tone": "warm"}',
        ),
        dict(
            testcase_name="isaan_en_to_th",
            direction=TranslationDirection.EN_TO_TH,
            text="Miss you so much!",
            expected_prompt=f"{EN_TO_TH_SYSTEM_PROMPT}{ISAAN_EN_TO_TH_ADDENDUM}",
            raw_json='{"translated_text": "คึดฮอดหลายเด้อ!", "cultural_note": null, "tone": "affectionate"}',
        ),
    )
    def test_translate_with_isaan_mode_appends_dialect_addendum(
        self,
        direction: TranslationDirection,
        text: str,
        expected_prompt: str,
        raw_json: str,
    ) -> None:
        self.generate_content.return_value = SimpleNamespace(text=raw_json)

        result = asyncio.run(
            self.translator.translate(text, direction, isaan_mode=True)
        )

        self.assertFalse(result.is_fallback)
        config = self.generate_content.await_args.kwargs["config"]
        self.assertEqual(config.system_instruction, expected_prompt)

    @parameterized.named_parameters(
        dict(
            testcase_name="isaan_explain_en",
            lang="en",
            expected_prompt=f"{EXPLAIN_SYSTEM_PROMPT_EN}{ISAAN_EXPLAIN_ADDENDUM_EN}",
        ),
        dict(
            testcase_name="isaan_explain_th",
            lang="th",
            expected_prompt=f"{EXPLAIN_SYSTEM_PROMPT_TH}{ISAAN_EXPLAIN_ADDENDUM_TH}",
        ),
    )
    def test_explain_with_isaan_mode_appends_dialect_addendum(
        self,
        lang: str,
        expected_prompt: str,
    ) -> None:
        self.generate_content.return_value = SimpleNamespace(text="Isaan nuance explanation.")

        reply = asyncio.run(
            self.translator.explain("คึดฮอดเด้อ", lang, isaan_mode=True)  # type: ignore[arg-type]
        )

        self.assertEqual(reply, "Isaan nuance explanation.")
        config = self.generate_content.await_args.kwargs["config"]
        self.assertEqual(config.system_instruction, expected_prompt)

    def test_thinking_level_passed_to_generate_content_config(self) -> None:
        translator = MaiTranslator(
            api_key="test-key",
            model="gemini-3.8-flash",
            thinking_level="low",
        )
        self.generate_content.return_value = SimpleNamespace(
            text='{"translated_text": "Sure!", "cultural_note": null, "tone": "warm"}'
        )

        result = asyncio.run(
            translator.translate("ได้", TranslationDirection.TH_TO_EN)
        )

        self.assertFalse(result.is_fallback)
        call_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.8-flash")
        self.assertEqual(
            call_kwargs["config"].thinking_config.thinking_level.value,
            "LOW",
        )

    def test_per_call_model_and_thinking_override(self) -> None:
        self.generate_content.return_value = SimpleNamespace(
            text='{"translated_text": "Sure!", "cultural_note": null, "tone": "warm"}'
        )

        result = asyncio.run(
            self.translator.translate(
                "ได้",
                TranslationDirection.TH_TO_EN,
                model="gemini-3.5-flash",
                thinking_level="minimal",
                use_override_thinking=True,
            )
        )
        self.assertFalse(result.is_fallback)
        call_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash")
        self.assertEqual(
            call_kwargs["config"].thinking_config.thinking_level.value,
            "MINIMAL",
        )

        # Overriding back to a non-thinking preset clears thinking_config cleanly.
        self.generate_content.return_value = SimpleNamespace(text="Explanation.")
        reply = asyncio.run(
            self.translator.explain(
                "เกรงใจ",
                "en",
                model="gemini-3.5-flash-lite",
                thinking_level=None,
                use_override_thinking=True,
            )
        )
        self.assertEqual(reply, "Explanation.")
        explain_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(explain_kwargs["model"], "gemini-3.5-flash-lite")
        self.assertIsNone(explain_kwargs["config"].thinking_config)

    def test_decode_success_with_isaan_and_fallback(self) -> None:
        self.generate_content.return_value = SimpleNamespace(
            text=(
                '{"looks_machine_translated": true, "confidence": "high", '
                '"likely_thai": "ได้ พูดได้", '
                '"best_reading": "Sure, you can talk about it!", '
                '"alternative_readings": ["Alt 1", "Alt 2", "Alt 3"], '
                '"why_note": "ได้ is often mistranslated as bare may.", '
                '"clarifying_reply_th": null}'
            )
        )

        result = asyncio.run(
            self.translator.decode(
                "may",
                context="[RECENT CONVERSATION CONTEXT]\n- Me: Sorry for asking",
                isaan_mode=True,
                model="gemini-3.5-flash",
                thinking_level="low",
                use_override_thinking=True,
            )
        )

        self.assertFalse(result.is_fallback)
        self.assertTrue(result.looks_machine_translated)
        self.assertEqual(result.confidence, "high")
        self.assertEqual(result.likely_thai, "ได้ พูดได้")
        self.assertEqual(result.best_reading, "Sure, you can talk about it!")
        self.assertEqual(result.alternative_readings, ["Alt 1", "Alt 2"])
        call_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash")
        self.assertEqual(
            call_kwargs["config"].system_instruction,
            f"{DECODE_SYSTEM_PROMPT}{ISAAN_DECODE_ADDENDUM}",
        )
        self.assertIs(call_kwargs["config"].response_schema, GeminiDecodeSchema)
        self.assertEqual(
            call_kwargs["config"].thinking_config.thinking_level.value,
            "LOW",
        )

        # Fallback on API error preserves original message safely.
        self.generate_content.side_effect = _FakeAPIError(code=503, message="Down")
        fallback = asyncio.run(self.translator.decode("may"))
        self.assertTrue(fallback.is_fallback)
        self.assertEqual(fallback.best_reading, "may")
        self.assertEqual(fallback.confidence, "low")

    def test_decode_en_to_th_for_thai_users(self) -> None:
        self.generate_content.return_value = SimpleNamespace(
            text=(
                '{"looks_machine_translated": true, "confidence": "high", '
                '"likely_thai": null, "likely_english": "Am I a high maintenance man?", '
                '"best_reading": "เราเป็นผู้ชายเรื่องเยอะ/ดูแลยากหรือเปล่าเนี่ย", '
                '"alternative_readings": [], '
                '"why_note": "คำว่า high maintenance แปลว่าคนเรื่องเยอะหรือต้องการการเอาใจใส่สูง ไม่ใช่เรื่องบำรุงรักษาค่ะ", '
                '"clarifying_reply_th": null, "clarifying_reply_en": null}'
            )
        )

        result = asyncio.run(
            self.translator.decode(
                "ฉันเป็นผู้ชายที่บำรุงรักษาสูงเหรอ",
                source_lang="th",
                isaan_mode=True,
                model="gemini-3.5-flash",
                thinking_level="low",
                use_override_thinking=True,
            )
        )

        self.assertFalse(result.is_fallback)
        self.assertEqual(result.source_lang, "th")
        self.assertEqual(result.likely_english, "Am I a high maintenance man?")
        self.assertIn("เรื่องเยอะ", result.best_reading)
        call_kwargs = self.generate_content.await_args.kwargs
        self.assertEqual(
            call_kwargs["config"].system_instruction,
            f"{DECODE_EN_TO_TH_SYSTEM_PROMPT}{ISAAN_DECODE_EN_TO_TH_ADDENDUM}",
        )
        self.assertIn("[TARGET THAI MESSAGE TO DECODE ONLY]", call_kwargs["contents"])

    def test_thai_tone_and_thai_summary_prompts(self) -> None:
        self.generate_content.return_value = SimpleNamespace(
            text='{"translated_text": "คิดถึงนะ", "cultural_note": null, "tone": "อบอุ่นและห่วงใย"}'
        )
        res = asyncio.run(
            self.translator.translate(
                "Miss you", TranslationDirection.EN_TO_TH, tone_lang="th"
            )
        )
        self.assertEqual(res.tone, "อบอุ่นและห่วงใย")
        tr_cfg = self.generate_content.await_args.kwargs["config"]
        self.assertTrue(tr_cfg.system_instruction.endswith(THAI_TONE_OUTPUT_ADDENDUM))

        turns = [ChatTurn(sender_id="u1", sender_name="Me", text="คิดถึงนะ", timestamp=1.0)]
        self.generate_content.return_value = SimpleNamespace(text="- คู่รักที่คุยกันอบอุ่น")
        summary = asyncio.run(
            self.translator.summarize_context(None, turns, summary_lang="th")
        )
        self.assertEqual(summary, "- คู่รักที่คุยกันอบอุ่น")
        sum_cfg = self.generate_content.await_args.kwargs["config"]
        self.assertEqual(sum_cfg.system_instruction, CONTEXT_SUMMARY_SYSTEM_PROMPT_TH)


if __name__ == "__main__":
    absltest.main()
