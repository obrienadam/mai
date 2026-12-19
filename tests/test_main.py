"""Unit tests for Mai FastAPI Web UI and API endpoints."""

from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.translator import DecodeResult, TranslationDirection, TranslationResult


class WebApiTest(parameterized.TestCase):
    """Tests for ``/``, ``/health``, ``/api/web``, ``/api/dialect``, ``/api/model``, and ``/api/context``."""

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

    def test_web_ui_html_and_static_assets(self) -> None:
        with TestClient(app) as client:
            resp = client.get("/")
            head_resp = client.head("/")
            logo = client.get("/static/mai-logo.svg")
            icon = client.get("/static/mai-icon.svg")
            mono = client.get("/static/mai-logo-mono.svg")
            og_img = client.get("/static/mai-og.png")
            og_head = client.head("/static/mai-og.png")
            apple_icon = client.get("/static/mai-apple-touch-icon.png")
            fav = client.get("/favicon.ico")

        self.assertEqual(resp.status_code, 200)
        self.assertEqual(head_resp.status_code, 200)
        self.assertIn("text/html", resp.headers["content-type"])
        self.assertEqual(resp.headers.get("cache-control"), "no-cache")
        self.assertIn("Mai — Cultural and Contextually Aware Translator", resp.text)
        self.assertIn('property="og:image" content="https://mai.feralas.net/static/mai-og.png"', resp.text)
        self.assertIn('property="og:image:width" content="1200"', resp.text)
        self.assertIn('property="og:image:height" content="630"', resp.text)
        self.assertIn('property="og:title"', resp.text)
        self.assertIn('property="og:description"', resp.text)
        self.assertIn('name="twitter:card" content="summary_large_image"', resp.text)
        self.assertIn('rel="apple-touch-icon"', resp.text)
        self.assertIn("/api/web", resp.text)
        self.assertIn("/api/model", resp.text)
        self.assertIn("/api/context", resp.text)
        self.assertIn("target-lang-select", resp.text)
        self.assertIn("model-preset-select", resp.text)
        self.assertIn("mode-decode-btn", resp.text)
        self.assertIn("actionCopyWithNote", resp.text)
        self.assertIn('data-ui-lang="th"', resp.text)
        self.assertIn("extractCopyableText", resp.text)
        self.assertIn("context-drawer", resp.text)
        self.assertIn("new-chat-btn", resp.text)
        self.assertIn("interactive-widget=resizes-content", resp.text)
        self.assertNotIn("viewport-fit=cover", resp.text)
        self.assertIn("--vv-bottom", resp.text)
        self.assertIn("--vv-offset-top", resp.text)
        self.assertIn("syncMobileViewport", resp.text)
        self.assertIn("keyboard-open", resp.text)
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(icon.status_code, 200)
        self.assertEqual(mono.status_code, 200)
        self.assertEqual(og_img.status_code, 200)
        self.assertEqual(og_img.headers["content-type"], "image/png")
        self.assertTrue(og_img.content.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(og_head.status_code, 200)
        self.assertEqual(apple_icon.status_code, 200)
        self.assertEqual(apple_icon.headers["content-type"], "image/png")
        self.assertEqual(fav.status_code, 200)

    def test_whatsapp_endpoints_removed(self) -> None:
        with TestClient(app) as client:
            self.assertEqual(client.get("/api/welcome").status_code, 404)
            self.assertEqual(client.post("/api/message", json={"body": "hi"}).status_code, 404)
            self.assertEqual(client.post("/api/test", json={"body": "hi"}).status_code, 404)

    def test_api_key_authentication_when_configured(self) -> None:
        self.settings = Settings(
            _env_file=None,
            gemini_api_key="test-gemini-key",
            mai_api_key="super-secret-key",
        )
        self.settings_patcher.stop()
        self.settings_patcher = mock.patch(
            "app.main.get_settings", return_value=self.settings
        )
        self.settings_patcher.start()

        with TestClient(app) as client:
            unauth = client.get("/api/dialect")
            wrong = client.get("/api/dialect", headers={"X-API-Key": "wrong"})
            authed = client.get("/api/dialect", headers={"X-API-Key": "super-secret-key"})

        self.assertEqual(unauth.status_code, 401)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(authed.status_code, 200)

    def test_web_translate_explain_context_and_empty_validation(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="ช่วยหน่อยนะ",
            cultural_note="Softened request.",
            tone="warm",
        )
        self.mock_translator.explain.return_value = "Explanation of rain check."

        with TestClient(app) as client:
            # 1. Context mode silently records turn without calling translator.
            ctx_only = client.post(
                "/api/web",
                json={
                    "text": "I just got promoted today!",
                    "mode": "context",
                    "chat_id": "web-session",
                    "sender_id": "u1",
                    "sender_name": "Alex",
                    "timestamp": 5000.0,
                },
            )
            self.assertEqual(ctx_only.status_code, 200)
            self.assertFalse(ctx_only.json()["should_reply"])
            self.mock_translator.translate.assert_not_awaited()

            # 2. Translate mode translates plain text using recorded context & Isaan mode.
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
            self.assertIn("💡 หมายเหตุ: Softened request.", tr_data["reply_text"])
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

            # 4. Quote-only explain succeeds.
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

            # 5. Empty text + empty quote returns localized 400.
            empty_en = client.post("/api/web", json={"text": "   ", "ui_lang": "en"})
            self.assertEqual(empty_en.status_code, 400)
            self.assertIn("Please enter text", empty_en.json()["detail"])

            empty_th = client.post("/api/web", json={"text": "   ", "ui_lang": "th"})
            self.assertEqual(empty_th.status_code, 400)
            self.assertIn("กรุณาพิมพ์ข้อความ", empty_th.json()["detail"])

    def test_fallback_warnings_in_both_directions(self) -> None:
        self.mock_translator.translate.side_effect = [
            TranslationResult(translated_text="รักนะ", is_fallback=True),
            TranslationResult(translated_text="Miss you", is_fallback=True),
        ]

        with TestClient(app) as client:
            th_fb = client.post("/api/web", json={"text": "รักนะ"})
            en_fb = client.post("/api/web", json={"text": "Miss you"})

        self.assertTrue(th_fb.json()["is_fallback"])
        self.assertIn("Translation temporarily unavailable", th_fb.json()["reply_text"])
        self.assertTrue(en_fb.json()["is_fallback"])
        self.assertIn("ระบบแปลภาษาขัดข้องชั่วคราว", en_fb.json()["reply_text"])

    def test_dialect_preferences_per_chat_isolation(self) -> None:
        with TestClient(app) as client:
            self.assertFalse(client.get("/api/dialect?chat_id=a").json()["isaan_mode"])
            upd = client.post("/api/dialect", json={"enabled": True, "chat_id": "a"})
            self.assertEqual(upd.status_code, 200)
            self.assertTrue(client.get("/api/dialect?chat_id=a").json()["isaan_mode"])
            self.assertFalse(client.get("/api/dialect?chat_id=b").json()["isaan_mode"])

    def test_runtime_model_selector_api_and_per_chat_isolation(self) -> None:
        self.mock_translator.translate.return_value = TranslationResult(
            translated_text="สวัสดี",
            cultural_note=None,
            tone="warm",
        )

        with TestClient(app) as client:
            initial = client.get("/api/model?chat_id=chat-a")
            self.assertEqual(initial.status_code, 200)
            init_data = initial.json()
            self.assertEqual(init_data["preset"], "fast")
            self.assertEqual(init_data["model"], "gemini-3.5-flash-lite")
            self.assertEqual(len(init_data["presets"]), 3)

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
                source_lang="en",
                looks_machine_translated=True,
                confidence="high",
                likely_thai="ผมยังยาวไม่พอ มาไม่ได้เหรอ",
                best_reading="Your hair isn't long enough yet — can't you come?",
                why_note="Thai pro-drop swapped your hair to my hair.",
            ),
            DecodeResult(
                source_lang="en",
                looks_machine_translated=True,
                confidence="low",
                likely_thai=None,
                best_reading="Sentence appears truncated.",
                alternative_readings=["Usually I'm selective"],
                why_note="Missing predicate after 'wants to be'.",
                clarifying_reply_th="เมื่อกี้แปลเพี้ยนนิดนึง ส่งเป็นภาษาไทยให้หน่อยได้ไหมนะ",
            ),
        ]

        with TestClient(app) as client:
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

            # fast preset auto-floors to balanced (gemini-3.5-flash, low).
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

            # Low-confidence decode uses quality preset and does NOT poison memory.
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

            ctx_data = client.get("/api/context?chat_id=decode-chat&now=6025.0").json()
            turns = ctx_data["turns"]
            self.assertEqual(len(turns), 3)
            self.assertEqual(turns[0]["sender_name"], "Me")
            self.assertEqual(turns[1]["sender_name"], "Partner")
            self.assertIn("[decoded:", turns[1]["translated_text"])
            self.assertEqual(turns[2]["sender_name"], "Partner")
            self.assertIsNone(turns[2]["translated_text"])

            # Reset clears chat memory cleanly.
            reset = client.post("/api/context/reset", json={"chat_id": "decode-chat"})
            self.assertEqual(reset.status_code, 200)
            after_reset = client.get("/api/context?chat_id=decode-chat&now=6030.0").json()
            self.assertEqual(after_reset["turn_count"], 0)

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
                    "ui_lang": "th",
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

    def test_thai_ui_lang_infers_roles_and_requests_thai_tone(self) -> None:
        self.mock_translator.translate.side_effect = [
            TranslationResult(translated_text="I miss you!", tone="อบอุ่นและห่วงใย"),
            TranslationResult(translated_text="คิดถึงเหมือนกันนะ!", tone="อ้อนและน่ารัก"),
        ]

        with TestClient(app) as client:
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
            self.assertEqual(r1.json()["tone"], "อบอุ่นและห่วงใย")
            self.assertEqual(
                self.mock_translator.translate.await_args.kwargs["tone_lang"], "th"
            )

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
            self.assertEqual(r2.json()["tone"], "อ้อนและน่ารัก")

            ctx = client.get(
                "/api/context?chat_id=thai-ui-session&now=7015.0"
            ).json()
            self.assertEqual(ctx["turns"][0]["sender_name"], "Me")
            self.assertEqual(ctx["turns"][1]["sender_name"], "Partner")


if __name__ == "__main__":
    absltest.main()
