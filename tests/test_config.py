"""Unit tests for application configuration using Google absltest."""

import os
from unittest import mock

from absl.testing import absltest
from pydantic import ValidationError

from app.config import Settings, get_settings


class ConfigTest(absltest.TestCase):
    """Tests for ``Settings`` validation and defaults."""

    def setUp(self) -> None:
        super().setUp()
        get_settings.cache_clear()

    def tearDown(self) -> None:
        get_settings.cache_clear()
        super().tearDown()

    def test_loads_gemini_only_config_with_expected_defaults(self) -> None:
        env = {"GEMINI_API_KEY": "test-gemini-key"}
        with mock.patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(settings.gemini_api_key, "test-gemini-key")
        self.assertEqual(settings.gemini_model, "gemini-3.5-flash-lite")
        self.assertIsNone(settings.gemini_thinking_level)
        self.assertEqual(settings.log_level, "INFO")
        self.assertEqual(settings.host, "0.0.0.0")
        self.assertEqual(settings.port, 8000)
        self.assertFalse(settings.isaan_dialect_enabled)
        self.assertFalse(hasattr(settings, "twilio_account_sid"))
        self.assertFalse(hasattr(settings, "twilio_auth_token"))
        self.assertFalse(hasattr(settings, "twilio_whatsapp_number"))

    def test_loads_thinking_level_from_env(self) -> None:
        env = {
            "GEMINI_API_KEY": "test-gemini-key",
            "GEMINI_MODEL": "gemini-3.8-flash",
            "GEMINI_THINKING_LEVEL": "LOW",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertEqual(settings.gemini_model, "gemini-3.8-flash")
        self.assertEqual(settings.gemini_thinking_level, "low")

        env["GEMINI_THINKING_LEVEL"] = "   "
        with mock.patch.dict(os.environ, env, clear=True):
            blank_settings = Settings(_env_file=None)
        self.assertIsNone(blank_settings.gemini_thinking_level)

    def test_loads_isaan_dialect_enabled_from_env(self) -> None:
        env = {
            "GEMINI_API_KEY": "test-gemini-key",
            "ISAAN_DIALECT_ENABLED": "true",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            settings = Settings(_env_file=None)

        self.assertTrue(settings.isaan_dialect_enabled)

    def test_rejects_empty_gemini_api_key(self) -> None:
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, gemini_api_key="")


if __name__ == "__main__":
    absltest.main()
