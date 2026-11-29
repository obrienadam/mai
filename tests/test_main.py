"""Unit tests for Mai FastAPI endpoints and message processing pipeline."""

from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translator import TranslationDirection, TranslationResult


class ApiTest(parameterized.TestCase):
    """Tests for ``/``, ``/health``, ``/api/welcome``, ``/api/message``, and ``/api/test``."""

    def setUp(self) -> None:
        super().setUp()
        self.settings = Settings(
            _env_file=None,
            gemini_api_key="test-gemini-key",
            gemini_model="gemini-3.5-flash-lite",
        )
        self.mock_translator = mock.MagicMock()
        self.mock_translator.translate = mock.AsyncMock()
        self.mock_translator.explain = mock.AsyncMock()

        self.settings_patcher = mock.patch(
            "app.main.get_settings", return_value=self.settings
        )
        self.translator_patcher = mock.patch(
            "app.main.MaiTranslator", return_value=self.mock_translator
        )

        self.settings_patcher.start()
        self.translator_patcher.start()
        self.addCleanup(self.settings_patcher.stop)
        self.addCleanup(self.translator_patcher.stop)

    def test_health_check(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok", "service": "mai-translator"})

    def test_welcome_endpoint_returns_bilingual_greeting(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/api/welcome")
        self.assertEqual(resp.status_code, 200)
        text = resp.json()["welcome_text"]
        self.assertIn("@Mai", text)
        self.assertIn("@ใหม่", text)
        self.assertIn("สวัสดี", text)

    def test_manual_console_html_page(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/")

        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/html", resp.headers["content-type"])
        self.assertIn("Mai — Manual Test Console", resp.text)
        self.assertIn("/api/test", resp.text)

    @parameterized.named_parameters(
        dict(
            testcase_name="api_message_th_to_en_with_note",
            endpoint="/api/message",
            payload={"body": "@Mai กินข้าวยัง", "is_group": True},
            translate_result=TranslationResult(
                translated_text="Have you eaten yet?",
                cultural_note="Common Thai expression of care.",
                tone="caring",
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="TH_TO_EN",
            expected_lang="en",
            expected_reply="Have you eaten yet?\n💡 Note: Common Thai expression of care.",
        ),
        dict(
            testcase_name="api_message_en_to_th_with_thai_note",
            endpoint="/api/message",
            payload={"body": "@ใหม่ Can I take a rain check?", "is_group": True},
            translate_result=TranslationResult(
                translated_text="ขอเลื่อนไปเป็นโอกาสหน้าก่อนได้ไหมนะ",
                cultural_note="สำนวนนี้แปลว่าขอเลื่อนไปครั้งหน้าแบบสุภาพค่ะ",
                tone="polite & warm",
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="EN_TO_TH",
            expected_lang="th",
            expected_reply=(
                "ขอเลื่อนไปเป็นโอกาสหน้าก่อนได้ไหมนะ\n"
                "💡 หมายเหตุ: สำนวนนี้แปลว่าขอเลื่อนไปครั้งหน้าแบบสุภาพค่ะ"
            ),
        ),
        dict(
            testcase_name="api_test_en_to_th_without_note",
            endpoint="/api/test",
            payload={"body": "@ใหม่ Where are you?"},
            translate_result=TranslationResult(
                translated_text="อยู่ไหนแล้วเอ่ย",
                tone="warm",
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="EN_TO_TH",
            expected_lang="th",
            expected_reply="อยู่ไหนแล้วเอ่ย",
        ),
        dict(
            testcase_name="api_message_quoted_swipe_reply_translate",
            endpoint="/api/message",
            payload={
                "body": "@ใหม่",
                "quoted_text": "Did you eat lunch?",
                "is_group": True,
            },
            translate_result=TranslationResult(
                translated_text="ทานข้าวกลางวันหรือยังนะ",
                tone="caring",
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="EN_TO_TH",
            expected_lang="th",
            expected_reply="ทานข้าวกลางวันหรือยังนะ",
        ),
        dict(
            testcase_name="api_message_quoted_swipe_reply_explain_en",
            endpoint="/api/message",
            payload={
                "body": "@Mai explain",
                "quoted_text": "กินข้าวยัง",
                "is_group": True,
            },
            translate_result=None,
            explain_reply="Asking if someone has eaten is a common Thai way of showing care.",
            expected_cmd="EXPLAIN",
            expected_dir=None,
            expected_lang="en",
            expected_reply="Asking if someone has eaten is a common Thai way of showing care.",
        ),
        dict(
            testcase_name="api_test_explain_th",
            endpoint="/api/test",
            payload={"body": "@ใหม่ อธิบาย rain check"},
            translate_result=None,
            explain_reply="คำอธิบายภาษาไทย",
            expected_cmd="EXPLAIN",
            expected_dir=None,
            expected_lang="th",
            expected_reply="คำอธิบายภาษาไทย",
        ),
        dict(
            testcase_name="api_test_help_en",
            endpoint="/api/test",
            payload={"body": "@Mai help"},
            translate_result=None,
            explain_reply=None,
            expected_cmd="HELP",
            expected_dir=None,
            expected_lang="en",
            expected_reply=None,
        ),
        dict(
            testcase_name="api_message_help_th",
            endpoint="/api/message",
            payload={"body": "@ใหม่ ช่วย", "is_group": True},
            translate_result=None,
            explain_reply=None,
            expected_cmd="HELP",
            expected_dir=None,
            expected_lang="th",
            expected_reply=None,
        ),
        dict(
            testcase_name="api_message_th_to_en_fallback",
            endpoint="/api/message",
            payload={"body": "@Mai คิดถึง"},
            translate_result=TranslationResult(
                translated_text="คิดถึง",
                is_fallback=True,
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="TH_TO_EN",
            expected_lang="en",
            expected_reply="คิดถึง\n⚠️ Translation temporarily unavailable — original message shown above.",
        ),
        dict(
            testcase_name="api_message_en_to_th_fallback",
            endpoint="/api/message",
            payload={"body": "@ใหม่ Good night"},
            translate_result=TranslationResult(
                translated_text="Good night",
                is_fallback=True,
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="EN_TO_TH",
            expected_lang="th",
            expected_reply="Good night\n⚠️ ระบบแปลภาษาขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ",
        ),
    )
    def test_message_and_test_endpoints(
        self,
        endpoint: str,
        payload: dict,
        translate_result: TranslationResult | None,
        explain_reply: str | None,
        expected_cmd: str,
        expected_dir: str | None,
        expected_lang: str,
        expected_reply: str | None,
    ) -> None:
        if translate_result is not None:
            self.mock_translator.translate.return_value = translate_result
        if explain_reply is not None:
            self.mock_translator.explain.return_value = explain_reply

        with TestClient(app) as client:
            resp = client.post(endpoint, json=payload)

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["should_reply"])
        self.assertEqual(data["command"], expected_cmd)
        self.assertEqual(data["direction"], expected_dir)
        self.assertEqual(data["output_lang"], expected_lang)
        if expected_reply is not None:
            self.assertEqual(data["reply_text"], expected_reply)
        else:
            self.assertTrue(data["reply_text"])

    @parameterized.named_parameters(
        dict(testcase_name="group_ignores_bare_english", body="Hey everyone!"),
        dict(testcase_name="group_ignores_bare_thai", body="เจอกันเย็นนี้นะ"),
    )
    def test_group_mode_ignores_unmentioned_chatter(self, body: str) -> None:
        with TestClient(app) as client:
            resp = client.post(
                "/api/message",
                json={"body": body, "is_group": True},
            )

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertFalse(data["should_reply"])
        self.assertIsNone(data["reply_text"])
        self.mock_translator.translate.assert_not_awaited()
        self.mock_translator.explain.assert_not_awaited()

    @parameterized.named_parameters(
        dict(
            testcase_name="empty_mai_handle",
            body="@Mai",
            expected_snippet="@Mai translate",
        ),
        dict(
            testcase_name="empty_thai_handle",
            body="@ใหม่",
            expected_snippet="@ใหม่ แปล",
        ),
        dict(
            testcase_name="empty_explain_en",
            body="@Mai explain",
            expected_snippet="@Mai explain กินข้าวยัง",
        ),
        dict(
            testcase_name="empty_explain_th",
            body="@ใหม่ อธิบาย",
            expected_snippet="@Mai อธิบาย rain check",
        ),
    )
    def test_empty_command_without_quote_returns_hint(
        self, body: str, expected_snippet: str
    ) -> None:
        with TestClient(app) as client:
            resp = client.post("/api/message", json={"body": body, "is_group": True})

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["should_reply"])
        self.assertIn(expected_snippet, data["reply_text"])
        self.mock_translator.translate.assert_not_awaited()
        self.mock_translator.explain.assert_not_awaited()

    @parameterized.named_parameters(
        dict(testcase_name="blank_api_test", endpoint="/api/test"),
        dict(testcase_name="blank_api_message", endpoint="/api/message"),
    )
    def test_rejects_blank_body(self, endpoint: str) -> None:
        with TestClient(app) as client:
            resp = client.post(endpoint, json={"body": "   "})

        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    absltest.main()
