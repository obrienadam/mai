"""Unit tests for the Gemini translation and explanation engine."""

import asyncio
from types import SimpleNamespace
from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from google.genai.errors import APIError

from app.prompts import (
    EN_TO_TH_SYSTEM_PROMPT,
    EXPLAIN_SYSTEM_PROMPT_EN,
    EXPLAIN_SYSTEM_PROMPT_TH,
    TH_TO_EN_SYSTEM_PROMPT,
)
from app.translator import (
    GeminiTranslationSchema,
    MaiTranslator,
    TranslationDirection,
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


if __name__ == "__main__":
    absltest.main()
