"""Integration-style unit tests for the FastAPI WhatsApp webhook."""

from types import SimpleNamespace
from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from app.config import Settings
from app.main import EMPTY_TWIML_RESPONSE, app
from app.translator import TranslationDirection, TranslationResult


class WebhookTest(parameterized.TestCase):
    """Tests for ``/health`` and ``/webhook/whatsapp`` routing & responses."""

    def setUp(self) -> None:
        super().setUp()
        self.settings = Settings(
            _env_file=None,
            twilio_account_sid="AC123",
            twilio_auth_token="test-auth-token",
            twilio_whatsapp_number="whatsapp:+14155238886",
            gemini_api_key="test-gemini-key",
            gemini_model="gemini-3.8-flash",
            validate_twilio_signature=False,
            public_base_url="https://mai.example.com",
        )
        self.mock_translator = mock.MagicMock()
        self.mock_translator.translate = mock.AsyncMock()
        self.mock_translator.explain = mock.AsyncMock()

        self.mock_twilio_client = mock.MagicMock()
        self.mock_twilio_client.messages.create.return_value = SimpleNamespace(
            sid="SM123"
        )

        self.settings_patcher = mock.patch(
            "app.main.get_settings", return_value=self.settings
        )
        self.translator_patcher = mock.patch(
            "app.main.MaiTranslator", return_value=self.mock_translator
        )
        self.twilio_patcher = mock.patch(
            "app.main.TwilioClient", return_value=self.mock_twilio_client
        )

        self.settings_patcher.start()
        self.translator_patcher.start()
        self.twilio_patcher.start()
        self.addCleanup(self.settings_patcher.stop)
        self.addCleanup(self.translator_patcher.stop)
        self.addCleanup(self.twilio_patcher.stop)

    def test_health_check(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok", "service": "mai-translator"})

    @parameterized.named_parameters(
        dict(
            testcase_name="mai_handle_th_to_en_with_cultural_note",
            sender="+15551112222",
            body="@Mai กินข้าวยัง",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="กินข้าวยัง",
            result=TranslationResult(
                translated_text="Have you eaten yet?",
                cultural_note="Thai expression of affection.",
            ),
            expected_outbound="Have you eaten yet?\n💡 Note: Thai expression of affection.",
        ),
        dict(
            testcase_name="thai_handle_en_to_th_with_thai_cultural_note",
            sender="whatsapp:+66812345678",
            body="@ใหม่ Can I take a rain check?",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="Can I take a rain check?",
            result=TranslationResult(
                translated_text="ขอเลื่อนไปเป็นโอกาสหน้าก่อนได้ไหมนะ",
                cultural_note="สำนวนนี้แปลว่าขอเลื่อนไปครั้งหน้าแบบสุภาพค่ะ",
            ),
            expected_outbound=(
                "ขอเลื่อนไปเป็นโอกาสหน้าก่อนได้ไหมนะ\n"
                "💡 หมายเหตุ: สำนวนนี้แปลว่าขอเลื่อนไปครั้งหน้าแบบสุภาพค่ะ"
            ),
        ),
        dict(
            testcase_name="thai_handle_explicit_translate_to_en",
            sender="whatsapp:+15553334444",
            body="@ใหม่ translate ได้",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="ได้",
            result=TranslationResult(translated_text="Sure!", cultural_note=None),
            expected_outbound="Sure!",
        ),
        dict(
            testcase_name="en_handle_explicit_thai_translate_to_th",
            sender="whatsapp:+15553334444",
            body="@Mai แปล I miss you",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="I miss you",
            result=TranslationResult(translated_text="คิดถึงตัวเองนะ"),
            expected_outbound="คิดถึงตัวเองนะ",
        ),
        dict(
            testcase_name="bare_thai_autodetect",
            sender="whatsapp:+66899999999",
            body="รักนะ",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="รักนะ",
            result=TranslationResult(translated_text="Love you! ❤️"),
            expected_outbound="Love you! ❤️",
        ),
        dict(
            testcase_name="bare_english_autodetect",
            sender="whatsapp:+15557778888",
            body="Good morning!",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="Good morning!",
            result=TranslationResult(translated_text="อรุณสวัสดิ์นะครับ"),
            expected_outbound="อรุณสวัสดิ์นะครับ",
        ),
        dict(
            testcase_name="th_to_en_fallback_alert",
            sender="whatsapp:+15557778888",
            body="@Mai คิดถึง",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="คิดถึง",
            result=TranslationResult(translated_text="คิดถึง", is_fallback=True),
            expected_outbound="คิดถึง\n⚠️ Translation temporarily unavailable — original message shown above.",
        ),
        dict(
            testcase_name="en_to_th_fallback_alert",
            sender="whatsapp:+66899999999",
            body="@ใหม่ Good night",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="Good night",
            result=TranslationResult(translated_text="Good night", is_fallback=True),
            expected_outbound="Good night\n⚠️ ระบบแปลภาษาขัดข้องชั่วคราว — แสดงข้อความต้นฉบับด้านบนนะคะ",
        ),
    )
    def test_webhook_translations_reply_to_sender(
        self,
        sender: str,
        body: str,
        expected_dir: TranslationDirection,
        expected_payload: str,
        result: TranslationResult,
        expected_outbound: str,
    ) -> None:
        self.mock_translator.translate.return_value = result

        with TestClient(app) as client:
            resp = client.post(
                "/webhook/whatsapp",
                data={
                    "From": sender,
                    "To": "whatsapp:+14155238886",
                    "Body": body,
                    "NumMedia": "0",
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.text, EMPTY_TWIML_RESPONSE)
        self.mock_translator.translate.assert_awaited_once_with(
            expected_payload, expected_dir
        )

        expected_recipient = (
            sender if sender.startswith("whatsapp:") else f"whatsapp:{sender}"
        )
        self.mock_twilio_client.messages.create.assert_called_once_with(
            from_="whatsapp:+14155238886",
            to=expected_recipient,
            body=expected_outbound,
        )

    @parameterized.named_parameters(
        dict(
            testcase_name="mai_explain_en",
            body="@Mai explain เกรงใจ",
            expected_lang="en",
            expected_query="เกรงใจ",
        ),
        dict(
            testcase_name="thai_handle_explain_en",
            body="@ใหม่ explain นะ",
            expected_lang="en",
            expected_query="นะ",
        ),
        dict(
            testcase_name="mai_explain_th",
            body="@Mai อธิบาย rain check",
            expected_lang="th",
            expected_query="rain check",
        ),
        dict(
            testcase_name="thai_handle_explain_th",
            body="@ใหม่ อธิบาย hang in there",
            expected_lang="th",
            expected_query="hang in there",
        ),
    )
    def test_webhook_explain_commands(
        self, body: str, expected_lang: str, expected_query: str
    ) -> None:
        self.mock_translator.explain.return_value = "Cultural coaching response"

        with TestClient(app) as client:
            resp = client.post(
                "/webhook/whatsapp",
                data={
                    "From": "whatsapp:+15559990000",
                    "To": "whatsapp:+14155238886",
                    "Body": body,
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.mock_translator.explain.assert_awaited_once_with(
            expected_query, expected_lang
        )
        self.mock_twilio_client.messages.create.assert_called_once_with(
            from_="whatsapp:+14155238886",
            to="whatsapp:+15559990000",
            body="Cultural coaching response",
        )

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
    def test_empty_command_payload_sends_hint_without_calling_gemini(
        self, body: str, expected_snippet: str
    ) -> None:
        with TestClient(app) as client:
            resp = client.post(
                "/webhook/whatsapp",
                data={
                    "From": "whatsapp:+15559990000",
                    "To": "whatsapp:+14155238886",
                    "Body": body,
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.mock_translator.translate.assert_not_awaited()
        self.mock_translator.explain.assert_not_awaited()
        sent_body = self.mock_twilio_client.messages.create.call_args.kwargs["body"]
        self.assertIn(expected_snippet, sent_body)

    def test_ignores_blank_body_or_missing_sender(self) -> None:
        with TestClient(app) as client:
            resp_blank = client.post(
                "/webhook/whatsapp",
                data={"From": "whatsapp:+15559990000", "Body": "   ", "NumMedia": "1"},
            )
            resp_no_from = client.post(
                "/webhook/whatsapp",
                data={"From": "", "Body": "Hello"},
            )

        self.assertEqual(resp_blank.status_code, 200)
        self.assertEqual(resp_no_from.status_code, 200)
        self.mock_twilio_client.messages.create.assert_not_called()

    def test_twilio_signature_validation(self) -> None:
        self.settings.validate_twilio_signature = True
        form_data = {
            "From": "whatsapp:+15559990000",
            "To": "whatsapp:+14155238886",
            "Body": "Hello",
        }
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="สวัสดีครับ"
        )
        valid_sig = RequestValidator(self.settings.twilio_auth_token).compute_signature(
            "https://mai.example.com/webhook/whatsapp",
            form_data,
        )

        with TestClient(app) as client:
            missing = client.post("/webhook/whatsapp", data=form_data)
            invalid = client.post(
                "/webhook/whatsapp",
                data=form_data,
                headers={"X-Twilio-Signature": "invalid-sig"},
            )
            valid = client.post(
                "/webhook/whatsapp",
                data=form_data,
                headers={"X-Twilio-Signature": valid_sig},
            )

        self.assertEqual(missing.status_code, 403)
        self.assertEqual(invalid.status_code, 403)
        self.assertEqual(valid.status_code, 200)
        self.mock_twilio_client.messages.create.assert_called_once()

    @parameterized.named_parameters(
        dict(
            testcase_name="webhook_help_english",
            body="@Mai help",
            expected_snippet="I'm Mai — your culturally aware",
        ),
        dict(
            testcase_name="webhook_help_thai",
            body="@ใหม่ ช่วย",
            expected_snippet="สวัสดีค่ะ ใหม่ (Mai) พร้อมช่วยแปล",
        ),
    )
    def test_webhook_help_commands(self, body: str, expected_snippet: str) -> None:
        with TestClient(app) as client:
            resp = client.post(
                "/webhook/whatsapp",
                data={
                    "From": "whatsapp:+15559990000",
                    "To": "whatsapp:+14155238886",
                    "Body": body,
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.mock_translator.translate.assert_not_awaited()
        self.mock_translator.explain.assert_not_awaited()
        call_kwargs = self.mock_twilio_client.messages.create.call_args.kwargs
        self.assertEqual(call_kwargs["to"], "whatsapp:+15559990000")
        self.assertIn(expected_snippet, call_kwargs["body"])

    def test_manual_console_html_page(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/")

        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/html", resp.headers["content-type"])
        self.assertIn("Mai — Manual Test Console", resp.text)
        self.assertIn("/api/test", resp.text)

    @parameterized.named_parameters(
        dict(
            testcase_name="api_test_th_to_en_with_note",
            body="@Mai กินข้าวยัง",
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
            testcase_name="api_test_en_to_th",
            body="@ใหม่ Where are you?",
            translate_result=TranslationResult(
                translated_text="ตัวเองอยู่ไหนแล้วครับ",
                tone="warm",
            ),
            explain_reply=None,
            expected_cmd="TRANSLATE",
            expected_dir="EN_TO_TH",
            expected_lang="th",
            expected_reply="ตัวเองอยู่ไหนแล้วครับ",
        ),
        dict(
            testcase_name="api_test_explain_en",
            body="@Mai explain เกรงใจ",
            translate_result=None,
            explain_reply="English coaching explanation",
            expected_cmd="EXPLAIN",
            expected_dir=None,
            expected_lang="en",
            expected_reply="English coaching explanation",
        ),
        dict(
            testcase_name="api_test_explain_th",
            body="@ใหม่ อธิบาย rain check",
            translate_result=None,
            explain_reply="คำอธิบายภาษาไทย",
            expected_cmd="EXPLAIN",
            expected_dir=None,
            expected_lang="th",
            expected_reply="คำอธิบายภาษาไทย",
        ),
        dict(
            testcase_name="api_test_help_en",
            body="@Mai help",
            translate_result=None,
            explain_reply=None,
            expected_cmd="HELP",
            expected_dir=None,
            expected_lang="en",
            expected_reply=None,
        ),
        dict(
            testcase_name="api_test_help_th",
            body="@ใหม่ ช่วย",
            translate_result=None,
            explain_reply=None,
            expected_cmd="HELP",
            expected_dir=None,
            expected_lang="th",
            expected_reply=None,
        ),
    )
    def test_manual_api_endpoint(
        self,
        body: str,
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
            resp = client.post("/api/test", json={"body": body})

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["command"], expected_cmd)
        self.assertEqual(data["direction"], expected_dir)
        self.assertEqual(data["output_lang"], expected_lang)
        if expected_reply is not None:
            self.assertEqual(data["reply_text"], expected_reply)
        else:
            self.assertTrue(data["reply_text"])
        self.mock_twilio_client.messages.create.assert_not_called()

    def test_manual_api_rejects_blank_body(self) -> None:
        with TestClient(app) as client:
            resp = client.post("/api/test", json={"body": "   "})

        self.assertEqual(resp.status_code, 400)


if __name__ == "__main__":
    absltest.main()
