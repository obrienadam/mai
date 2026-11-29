"""Unit tests for application configuration using Google absltest."""

import os
from unittest import mock

from absl.testing import absltest
from absl.testing import parameterized
from pydantic import ValidationError

from app.config import Settings, get_settings


class ConfigTest(parameterized.TestCase):
    """Tests for ``Settings`` validation and normalization."""

    def setUp(self) -> None:
        super().setUp()
        get_settings.cache_clear()

    def tearDown(self) -> None:
        get_settings.cache_clear()
        super().tearDown()

    def test_loads_without_participant_phone_numbers_and_uses_default_model(self) -> None:
        env = {
            "TWILIO_ACCOUNT_SID": "AC1234567890",
            "TWILIO_AUTH_TOKEN": "secret-token",
            "TWILIO_WHATSAPP_NUMBER": "+14155238886",
            "GEMINI_API_KEY": "test-gemini-key",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(settings.gemini_model, "gemini-3.8-flash")
        self.assertEqual(settings.twilio_whatsapp_number, "whatsapp:+14155238886")
        self.assertFalse(hasattr(settings, "adam_phone_number"))
        self.assertFalse(hasattr(settings, "mai_phone_number"))

    @parameterized.named_parameters(
        dict(
            testcase_name="bare_e164",
            raw="+14155238886",
            expected="whatsapp:+14155238886",
        ),
        dict(
            testcase_name="already_prefixed_with_whitespace",
            raw="  whatsapp: +66812345678  ",
            expected="whatsapp:+66812345678",
        ),
        dict(
            testcase_name="uppercase_prefix",
            raw="WHATSAPP:+15551234567",
            expected="whatsapp:+15551234567",
        ),
    )
    def test_normalizes_twilio_whatsapp_number(self, raw: str, expected: str) -> None:
        settings = Settings(
            _env_file=None,
            twilio_account_sid="AC123",
            twilio_auth_token="tok",
            twilio_whatsapp_number=raw,
            gemini_api_key="key",
        )
        self.assertEqual(settings.twilio_whatsapp_number, expected)

    def test_rejects_empty_whatsapp_number(self) -> None:
        with self.assertRaises(ValidationError):
            Settings(
                _env_file=None,
                twilio_account_sid="AC123",
                twilio_auth_token="tok",
                twilio_whatsapp_number="   ",
                gemini_api_key="key",
            )

    @parameterized.named_parameters(
        dict(
            testcase_name="strips_trailing_slash",
            raw="https://mai.example.com/// ",
            expected="https://mai.example.com",
        ),
        dict(
            testcase_name="blank_becomes_none",
            raw="   ",
            expected=None,
        ),
        dict(
            testcase_name="none_stays_none",
            raw=None,
            expected=None,
        ),
    )
    def test_normalizes_public_base_url(
        self, raw: str | None, expected: str | None
    ) -> None:
        settings = Settings(
            _env_file=None,
            twilio_account_sid="AC123",
            twilio_auth_token="tok",
            twilio_whatsapp_number="whatsapp:+14155238886",
            gemini_api_key="key",
            public_base_url=raw,
        )
        self.assertEqual(settings.public_base_url, expected)


if __name__ == "__main__":
    absltest.main()
