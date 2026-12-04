"""Unit tests for Mai FastAPI endpoints and message processing pipeline."""

from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translator import DecodeResult, TranslationDirection, TranslationResult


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
        self.mock_translator.decode = mock.AsyncMock()
        self.mock_translator.summarize_context = mock.AsyncMock(return_value=None)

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
        self.assertIn("Mai — Cultural and Contextually Aware Translator", resp.text)
        self.assertIn("/static/mai-logo.svg", resp.text)
        self.assertIn("/static/mai-icon.svg", resp.text)
        self.assertIn("/api/web", resp.text)
        self.assertIn("/api/context", resp.text)
        self.assertIn("target-lang-select", resp.text)
        self.assertIn("model-preset-select", resp.text)
        self.assertIn("mode-decode-btn", resp.text)
        self.assertIn("actionCopyWithNote", resp.text)
        self.assertIn("/api/model", resp.text)
        self.assertIn('data-ui-lang="th"', resp.text)
        self.assertIn("URLSearchParams", resp.text)
        self.assertIn("100dvh", resp.text)
        self.assertIn("extractCopyableText", resp.text)
        self.assertIn("context-drawer", resp.text)
        self.assertIn("new-chat-btn", resp.text)
        self.assertNotIn("Group mode", resp.text)
        self.assertNotIn("Context only", resp.text)
        self.assertNotIn("chat-id-input", resp.text)
        self.assertNotIn("sender-name-input", resp.text)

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

    def test_passive_group_chatter_builds_context_and_reset_clears(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="Awesome!",
            cultural_note=None,
            tone="enthusiastic",
        )

        with TestClient(app) as client:
            chatter = client.post(
                "/api/message",
                json={
                    "body": "I just got promoted today!",
                    "is_group": True,
                    "chat_id": "group-123@g.us",
                    "sender_id": "u1",
                    "sender_name": "Alex",
                    "timestamp": 1000.0,
                },
            )
            self.assertEqual(chatter.status_code, 200)
            self.assertFalse(chatter.json()["should_reply"])

            translated = client.post(
                "/api/message",
                json={
                    "body": "@Mai เยี่ยม",
                    "is_group": True,
                    "chat_id": "group-123@g.us",
                    "sender_id": "u2",
                    "sender_name": "Ploy",
                    "timestamp": 1010.0,
                },
            )
            self.assertEqual(translated.status_code, 200)
            self.assertEqual(translated.json()["reply_text"], "Awesome!")

            call_kwargs = self.mock_translator.translate.await_args.kwargs
            self.assertIn("I just got promoted today!", call_kwargs["context"])
            self.assertEqual(call_kwargs["sender_name"], "Ploy")

            reset_resp = client.post(
                "/api/context/reset",
                json={"chat_id": "group-123@g.us"},
            )
            self.assertEqual(reset_resp.status_code, 200)
            self.assertEqual(
                reset_resp.json(),
                {"status": "ok", "cleared_chat_id": "group-123@g.us"},
            )

            # After reset, prior chatter is gone.
            self.mock_translator.translate.reset_mock()
            after_reset = client.post(
                "/api/message",
                json={
                    "body": "@Mai ได้",
                    "is_group": True,
                    "chat_id": "group-123@g.us",
                    "sender_id": "u2",
                    "sender_name": "Ploy",
                    "timestamp": 1020.0,
                },
            )
            self.assertEqual(after_reset.status_code, 200)
            self.assertNotIn("context", self.mock_translator.translate.await_args.kwargs)

    def test_bare_swipe_reply_does_not_self_quote_into_context(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="กินข้าวกลางวันหรือยัง",
            cultural_note=None,
            tone="caring",
        )

        with TestClient(app) as client:
            resp = client.post(
                "/api/message",
                json={
                    "body": "@ใหม่",
                    "quoted_text": "Did you eat lunch?",
                    "is_group": True,
                    "chat_id": "group-456@g.us",
                    "sender_id": "u2",
                    "timestamp": 2000.0,
                },
            )

        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("context", self.mock_translator.translate.await_args.kwargs)

    def test_isaan_chat_toggle_per_chat_isolation_and_propagation(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="คึดฮอดหลายเด้อ!",
            cultural_note=None,
            tone="affectionate",
        )
        self.mock_translator.explain.return_value = "Isaan explanation"

        with TestClient(app) as client:
            # Default is OFF.
            status_before = client.get("/api/dialect", params={"chat_id": "group-a@g.us"})
            self.assertEqual(status_before.status_code, 200)
            self.assertFalse(status_before.json()["isaan_mode"])

            # Enable Isaan in group-a via chat command.
            enable_resp = client.post(
                "/api/message",
                json={
                    "body": "@Mai isaan on",
                    "is_group": True,
                    "chat_id": "group-a@g.us",
                },
            )
            self.assertEqual(enable_resp.status_code, 200)
            enable_data = enable_resp.json()
            self.assertTrue(enable_data["should_reply"])
            self.assertEqual(enable_data["command"], "ISAAN")
            self.assertTrue(enable_data["isaan_mode"])
            self.assertIn("now ON", enable_data["reply_text"])

            # Translation in group-a receives isaan_mode=True.
            tr_a = client.post(
                "/api/message",
                json={
                    "body": "@ใหม่ Miss you so much!",
                    "is_group": True,
                    "chat_id": "group-a@g.us",
                },
            )
            self.assertEqual(tr_a.status_code, 200)
            self.assertTrue(tr_a.json()["isaan_mode"])
            self.assertTrue(
                self.mock_translator.translate.await_args.kwargs.get("isaan_mode")
            )

            # Explain in group-a also receives isaan_mode=True.
            ex_a = client.post(
                "/api/message",
                json={
                    "body": "@Mai explain คึดฮอดเด้อ",
                    "is_group": True,
                    "chat_id": "group-a@g.us",
                },
            )
            self.assertEqual(ex_a.status_code, 200)
            self.assertTrue(ex_a.json()["isaan_mode"])
            self.assertTrue(
                self.mock_translator.explain.await_args.kwargs.get("isaan_mode")
            )

            # Other chat (group-b) remains OFF (per-chat isolation).
            self.mock_translator.translate.reset_mock()
            tr_b = client.post(
                "/api/message",
                json={
                    "body": "@ใหม่ Miss you so much!",
                    "is_group": True,
                    "chat_id": "group-b@g.us",
                },
            )
            self.assertEqual(tr_b.status_code, 200)
            self.assertFalse(tr_b.json()["isaan_mode"])
            self.assertNotIn(
                "isaan_mode", self.mock_translator.translate.await_args.kwargs
            )

            # Disable in group-a using Thai command.
            disable_resp = client.post(
                "/api/message",
                json={
                    "body": "@ใหม่ อีสาน ปิด",
                    "is_group": True,
                    "chat_id": "group-a@g.us",
                },
            )
            self.assertEqual(disable_resp.status_code, 200)
            disable_data = disable_resp.json()
            self.assertEqual(disable_data["command"], "ISAAN")
            self.assertEqual(disable_data["output_lang"], "th")
            self.assertFalse(disable_data["isaan_mode"])
            self.assertIn("ปิดโหมดภาษาอีสาน", disable_data["reply_text"])

    def test_dialect_api_endpoints_and_per_request_override(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="Have you eaten yet?",
            cultural_note="Isaan expression.",
            tone="caring",
        )

        with TestClient(app) as client:
            # Toggle globally via REST API.
            post_resp = client.post("/api/dialect", json={"enabled": True})
            self.assertEqual(post_resp.status_code, 200)
            self.assertTrue(post_resp.json()["isaan_mode"])

            get_resp = client.get("/api/dialect")
            self.assertEqual(get_resp.status_code, 200)
            self.assertTrue(get_resp.json()["isaan_mode"])

            # Explicit isaan_mode=False overrides global True for a single request.
            override_resp = client.post(
                "/api/test",
                json={"body": "@Mai กินข้าวยัง", "isaan_mode": False},
            )
            self.assertEqual(override_resp.status_code, 200)
            self.assertFalse(override_resp.json()["isaan_mode"])
            self.assertNotIn(
                "isaan_mode", self.mock_translator.translate.await_args.kwargs
            )

            # Manual console HTML exposes the Isaan dialect toggle and endpoint.
            html_resp = client.get("/")
            self.assertEqual(html_resp.status_code, 200)
            self.assertIn("isaan-toggle", html_resp.text)
            self.assertIn("/api/dialect", html_resp.text)

    def test_quoted_swipe_reply_preserves_original_speaker_and_context_endpoint(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="ทานข้าวกลางวันหรือยังนะ",
            cultural_note=None,
            tone="caring",
        )

        with TestClient(app) as client:
            client.post(
                "/api/message",
                json={
                    "body": "Did you eat lunch?",
                    "is_group": True,
                    "chat_id": "group-quote@g.us",
                    "sender_id": "alice",
                    "sender_name": "Alice",
                    "timestamp": 1000.0,
                },
            )
            reply = client.post(
                "/api/message",
                json={
                    "body": "@ใหม่",
                    "quoted_text": "Did you eat lunch?",
                    "is_group": True,
                    "chat_id": "group-quote@g.us",
                    "sender_id": "bob",
                    "sender_name": "Bob",
                    "timestamp": 1010.0,
                },
            )
            self.assertEqual(reply.status_code, 200)

            ctx = client.get(
                "/api/context",
                params={"chat_id": "group-quote@g.us", "now": 1015.0},
            )
            self.assertEqual(ctx.status_code, 200)
            data = ctx.json()
            self.assertEqual(data["turn_count"], 1)
            self.assertEqual(data["substantive_count"], 1)
            self.assertEqual(data["turns"][0]["sender_name"], "Alice")
            self.assertEqual(
                data["turns"][0]["translated_text"], "ทานข้าวกลางวันหรือยังนะ"
            )

    def test_api_key_enforcement_and_payload_length_limit(self) -> None:
        self.settings.mai_api_key = "super-secret-key"
        with TestClient(app) as client:
            unauth = client.get("/api/dialect")
            self.assertEqual(unauth.status_code, 401)

            wrong = client.get("/api/dialect", headers={"X-API-Key": "wrong"})
            self.assertEqual(wrong.status_code, 401)

            authed = client.get(
                "/api/dialect", headers={"X-API-Key": "super-secret-key"}
            )
            self.assertEqual(authed.status_code, 200)

            too_long = client.post(
                "/api/message",
                json={"body": "x" * 4001},
                headers={"X-API-Key": "super-secret-key"},
            )
            self.assertEqual(too_long.status_code, 422)

    def test_static_vector_logo_and_favicon_assets_served(self) -> None:
        with TestClient(app) as client:
            for path in (
                "/static/mai-logo.svg",
                "/static/mai-icon.svg",
                "/static/mai-logo-mono.svg",
                "/favicon.ico",
            ):
                resp = client.get(path)
                self.assertEqual(resp.status_code, 200, msg=f"Failed for {path}")
                self.assertIn("svg", resp.headers.get("content-type", ""))
                self.assertIn("<svg", resp.text)

    def test_structured_web_api_modes_and_menu_options(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="Awesome!",
            cultural_note=None,
            tone="enthusiastic",
        )
        self.mock_translator.explain.return_value = "Explanation of rain check."

        with TestClient(app) as client:
            # 1. Context-only mode records turn silently without calling Gemini.
            ctx_only = client.post(
                "/api/web",
                json={
                    "text": "I just got promoted today!",
                    "mode": "context",
                    "chat_id": "web-session",
                    "sender_id": "alex",
                    "sender_name": "Alex",
                    "timestamp": 5000.0,
                },
            )
            self.assertEqual(ctx_only.status_code, 200)
            self.assertFalse(ctx_only.json()["should_reply"])
            self.mock_translator.translate.assert_not_awaited()

            # 2. Translate mode translates plain text (even command words like "help"!)
            # without WhatsApp command parsing, using recorded context & Isaan mode.
            tr_resp = client.post(
                "/api/web",
                json={
                    "text": "help",
                    "mode": "translate",
                    "target_lang": "th",
                    "chat_id": "web-session",
                    "sender_id": "ploy",
                    "sender_name": "Ploy",
                    "timestamp": 5010.0,
                    "isaan_mode": True,
                },
            )
            self.assertEqual(tr_resp.status_code, 200)
            tr_data = tr_resp.json()
            self.assertTrue(tr_data["should_reply"])
            self.assertEqual(tr_data["command"], "TRANSLATE")
            self.assertEqual(tr_data["direction"], "EN_TO_TH")
            self.assertEqual(tr_data["output_lang"], "th")
            self.assertTrue(tr_data["isaan_mode"])
            call_kwargs = self.mock_translator.translate.await_args.kwargs
            self.assertIn("I just got promoted today!", call_kwargs["context"])
            self.assertTrue(call_kwargs["isaan_mode"])

            # 3. Explain mode with auto language explains English phrase in Thai.
            ex_resp = client.post(
                "/api/web",
                json={
                    "text": "rain check",
                    "mode": "explain",
                    "target_lang": "auto",
                    "chat_id": "web-session",
                    "timestamp": 5020.0,
                },
            )
            self.assertEqual(ex_resp.status_code, 200)
            ex_data = ex_resp.json()
            self.assertEqual(ex_data["command"], "EXPLAIN")
            self.assertEqual(ex_data["output_lang"], "th")
            self.assertEqual(ex_data["reply_text"], "Explanation of rain check.")

            # 4. Quote-only explain (empty text, quoted_text present) succeeds.
            quote_ex = client.post(
                "/api/web",
                json={
                    "text": "",
                    "quoted_text": "กินข้าวยัง",
                    "mode": "explain",
                    "target_lang": "auto",
                },
            )
            self.assertEqual(quote_ex.status_code, 200)
            self.assertEqual(quote_ex.json()["output_lang"], "en")
            self.assertEqual(quote_ex.json()["payload"], "กินข้าวยัง")

            # 5. Empty text + empty quote returns 400.
            empty_resp = client.post("/api/web", json={"text": "   "})
            self.assertEqual(empty_resp.status_code, 400)

    def test_runtime_model_selector_api_and_chat_commands(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="สวัสดี",
            cultural_note=None,
            tone="warm",
        )

        with TestClient(app) as client:
            # 1. Default inferred from Settings (gemini-3.5-flash-lite -> fast).
            initial = client.get("/api/model?chat_id=chat-a")
            self.assertEqual(initial.status_code, 200)
            init_data = initial.json()
            self.assertEqual(init_data["preset"], "fast")
            self.assertEqual(init_data["model"], "gemini-3.5-flash-lite")
            self.assertEqual(len(init_data["presets"]), 3)

            # 2. Switch chat-a to balanced via POST /api/model; chat-b stays fast.
            updated = client.post(
                "/api/model",
                json={"preset": "balanced", "chat_id": "chat-a"},
            )
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["preset"], "balanced")
            self.assertEqual(updated.json()["model"], "gemini-3.5-flash")
            self.assertEqual(updated.json()["thinking_level"], "minimal")

            other = client.get("/api/model?chat_id=chat-b")
            self.assertEqual(other.json()["preset"], "fast")

            # 3. Web request on chat-a uses balanced (gemini-3.5-flash + minimal).
            web_resp = client.post(
                "/api/web",
                json={"text": "Hello!", "chat_id": "chat-a"},
            )
            self.assertEqual(web_resp.status_code, 200)
            self.assertEqual(web_resp.json()["model_preset"], "balanced")
            self.assertEqual(web_resp.json()["model"], "gemini-3.5-flash")
            kwargs = self.mock_translator.translate.await_args.kwargs
            self.assertEqual(kwargs["model"], "gemini-3.5-flash")
            self.assertEqual(kwargs["thinking_level"], "minimal")
            self.assertTrue(kwargs["use_override_thinking"])

            # 4. WhatsApp @Mai model quality switches chat-b to gemini-3.8-flash.
            cmd_resp = client.post(
                "/api/message",
                json={
                    "body": "@Mai model quality",
                    "is_group": True,
                    "chat_id": "chat-b",
                },
            )
            self.assertEqual(cmd_resp.status_code, 200)
            self.assertEqual(cmd_resp.json()["command"], "MODEL")
            self.assertEqual(cmd_resp.json()["model_preset"], "quality")
            self.assertEqual(cmd_resp.json()["model"], "gemini-3.8-flash")
            self.assertIn("High Quality", cmd_resp.json()["reply_text"])

            # 5. Subsequent message on chat-b translates with gemini-3.8-flash + low.
            msg_resp = client.post(
                "/api/message",
                json={
                    "body": "@Mai Hello!",
                    "is_group": True,
                    "chat_id": "chat-b",
                },
            )
            self.assertEqual(msg_resp.status_code, 200)
            self.assertEqual(msg_resp.json()["model_preset"], "quality")
            kwargs_b = self.mock_translator.translate.await_args.kwargs
            self.assertEqual(kwargs_b["model"], "gemini-3.8-flash")
            self.assertEqual(kwargs_b["thinking_level"], "low")

            # 6. Invalid model_preset on /api/web returns 400.
            bad_resp = client.post(
                "/api/web",
                json={"text": "Hello!", "model_preset": "nonexistent"},
            )
            self.assertEqual(bad_resp.status_code, 400)

    def test_decode_mode_floor_memory_guardrails_and_speaker_inference(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="เดี๋ยวผมยาวแล้วค่อยไปหา",
            cultural_note=None,
            tone="playful",
        )
        self.mock_translator.decode.side_effect = [
            DecodeResult(
                looks_machine_translated=True,
                confidence="high",
                likely_thai="ผมยังยาวไม่พอ มาไม่ได้เหรอ",
                best_reading="Your hair isn't long enough yet — can't you come?",
                why_note="Thai pro-drop swapped your hair to my hair.",
            ),
            DecodeResult(
                looks_machine_translated=True,
                confidence="low",
                likely_thai=None,
                best_reading="Sentence appears truncated.",
                alternative_readings=["Usually I'm selective"],
                why_note="Missing predicate after 'wants to be'.",
                clarifying_reply_th="เมื่อกี้แปลเพี้ยนนิดนึง ส่งเป็นภาษาไทยให้หน่อยได้ไหมนะ",
            ),
            DecodeResult(
                looks_machine_translated=True,
                confidence="high",
                likely_thai="ได้",
                best_reading="Sure, it's okay!",
                why_note="ได้ is often rendered as bare 'may'.",
            ),
        ]

        with TestClient(app) as client:
            # 1. Translate EN->TH via Web UI without sender_name -> inferred as "Me".
            tr_resp = client.post(
                "/api/web",
                json={
                    "text": "Once my hair grows back :p",
                    "mode": "translate",
                    "target_lang": "th",
                    "chat_id": "decode-chat",
                    "sender_id": "web-user",
                    "timestamp": 6000.0,
                },
            )
            self.assertEqual(tr_resp.status_code, 200)

            # 2. Decode with preset="fast" floors to balanced (gemini-3.5-flash, low).
            dec_high = client.post(
                "/api/web",
                json={
                    "text": "My hair isn't long enough yet, can you not come?",
                    "mode": "decode",
                    "chat_id": "decode-chat",
                    "sender_id": "web-user",
                    "model_preset": "fast",
                    "timestamp": 6010.0,
                },
            )
            self.assertEqual(dec_high.status_code, 200)
            high_data = dec_high.json()
            self.assertEqual(high_data["command"], "DECODE")
            self.assertEqual(high_data["decode_confidence"], "high")
            self.assertEqual(high_data["model"], "gemini-3.5-flash")
            self.assertIn("Likely Thai:", high_data["reply_text"])
            dec_kwargs = self.mock_translator.decode.await_args.kwargs
            self.assertEqual(dec_kwargs["model"], "gemini-3.5-flash")
            self.assertEqual(dec_kwargs["thinking_level"], "low")
            self.assertIn("- Me: Once my hair grows back :p", dec_kwargs["context"])

            # 3. Low-confidence decode with preset="quality" uses gemini-3.8-flash and
            # does NOT attach speculative decoded text into memory.
            dec_low = client.post(
                "/api/web",
                json={
                    "text": "I'm usually the type of person who wants to be.",
                    "mode": "decode",
                    "chat_id": "decode-chat",
                    "sender_id": "web-user",
                    "model_preset": "quality",
                    "timestamp": 6020.0,
                },
            )
            self.assertEqual(dec_low.status_code, 200)
            low_data = dec_low.json()
            self.assertEqual(low_data["decode_confidence"], "low")
            self.assertEqual(low_data["model"], "gemini-3.8-flash")
            self.assertTrue(low_data["clarifying_reply_th"])
            self.assertIn("Ask in Thai:", low_data["reply_text"])

            # Verify memory recorded Me/Partner speaker labels and anti-poisoning rule.
            ctx_data = client.get("/api/context?chat_id=decode-chat&now=6025.0").json()
            turns = ctx_data["turns"]
            self.assertEqual(len(turns), 3)
            self.assertEqual(turns[0]["sender_name"], "Me")
            self.assertEqual(turns[1]["sender_name"], "Partner")
            self.assertIn("[decoded:", turns[1]["translated_text"])
            self.assertEqual(turns[2]["sender_name"], "Partner")
            self.assertIsNone(turns[2]["translated_text"])

            # 4. WhatsApp @Mai decode command works and empty decode returns hint.
            wa_dec = client.post(
                "/api/message",
                json={"body": "@Mai decode may", "is_group": True},
            )
            self.assertEqual(wa_dec.status_code, 200)
            self.assertEqual(wa_dec.json()["command"], "DECODE")
            self.assertIn("Sure, it's okay!", wa_dec.json()["reply_text"])

            wa_hint = client.post(
                "/api/message",
                json={"body": "@Mai decode", "is_group": True},
            )
            self.assertEqual(wa_hint.status_code, 200)
            self.assertIn("@Mai decode", wa_hint.json()["reply_text"])

    def test_decode_broken_thai_from_english_for_thai_users(self) -> None:
        self.mock_translator.decode.return_value = DecodeResult(
            source_lang="th",
            looks_machine_translated=True,
            confidence="high",
            likely_english="Am I a high maintenance man?",
            best_reading="เราเป็นผู้ชายเรื่องเยอะหรือเปล่าเนี่ย",
            why_note="สำนวน high maintenance หมายถึงคนเรื่องเยอะหรือชอบการเอาใจใส่ค่ะ",
        )

        with TestClient(app) as client:
            resp = client.post(
                "/api/web",
                json={
                    "text": "ฉันเป็นผู้ชายที่บำรุงรักษาสูงเหรอ",
                    "mode": "decode",
                    "chat_id": "thai-decode-chat",
                    "sender_id": "web-user",
                },
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data["command"], "DECODE")
            self.assertEqual(data["output_lang"], "th")
            self.assertEqual(data["likely_english"], "Am I a high maintenance man?")
            self.assertIn("น่าจะมาจากภาษาอังกฤษ:", data["reply_text"])
            self.assertEqual(
                self.mock_translator.decode.await_args.kwargs["source_lang"],
                "th",
            )

    def test_thai_ui_lang_infers_me_and_partner_roles_correctly(self) -> None:
        self.mock_translator.translate.side_effect = [
            TranslationResult(translated_text="I miss you!", tone="warm"),
            TranslationResult(translated_text="คิดถึงเหมือนกันนะ!", tone="warm"),
        ]

        with TestClient(app) as client:
            # Thai user types Thai -> EN: outgoing turn should be tagged "Me".
            r1 = client.post(
                "/api/web",
                json={
                    "text": "คิดถึงนะ",
                    "mode": "translate",
                    "target_lang": "auto",
                    "ui_lang": "th",
                    "chat_id": "thai-ui-session",
                    "sender_id": "web-user",
                    "timestamp": 7000.0,
                },
            )
            self.assertEqual(r1.status_code, 200)

            # Thai user pastes partner's English -> TH: incoming turn tagged "Partner".
            r2 = client.post(
                "/api/web",
                json={
                    "text": "Miss you too!",
                    "mode": "translate",
                    "target_lang": "auto",
                    "ui_lang": "th",
                    "chat_id": "thai-ui-session",
                    "sender_id": "web-user",
                    "timestamp": 7010.0,
                },
            )
            self.assertEqual(r2.status_code, 200)

            ctx = client.get(
                "/api/context?chat_id=thai-ui-session&now=7015.0"
            ).json()
            self.assertEqual(ctx["turns"][0]["sender_name"], "Me")
            self.assertEqual(ctx["turns"][1]["sender_name"], "Partner")


if __name__ == "__main__":
    absltest.main()
