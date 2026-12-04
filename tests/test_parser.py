"""Unit tests for Thai/English script and direction auto-detection."""

from absl.testing import absltest
from absl.testing import parameterized

from app.parser import CommandType, detect_translation_direction
from app.translator import TranslationDirection


class ScriptDetectionTest(parameterized.TestCase):
    """Tests for ``detect_translation_direction`` across scripts and chat slang."""

    @parameterized.named_parameters(
        dict(
            testcase_name="thai_text",
            text="กินข้าวยัง",
            fallback="th",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
        ),
        dict(
            testcase_name="english_text",
            text="Miss you so much!",
            fallback="th",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
        ),
        dict(
            testcase_name="mixed_thai_and_english",
            text="ส่ง link มาหน่อย",
            fallback="th",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
        ),
        dict(
            testcase_name="thai_laugh_555",
            text="555",
            fallback="th",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
        ),
        dict(
            testcase_name="thai_laugh_with_punctuation",
            text="5555+!",
            fallback="th",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
        ),
        dict(
            testcase_name="english_sentence_with_price_555_stays_english",
            text="It costs $555 today",
            fallback="th",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
        ),
        dict(
            testcase_name="english_phone_number_555_stays_english",
            text="Call 555-1234",
            fallback="th",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
        ),
        dict(
            testcase_name="empty_fallback_th",
            text="",
            fallback="th",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
        ),
        dict(
            testcase_name="empty_fallback_en",
            text="",
            fallback="en",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
        ),
    )
    def test_detect_translation_direction(
        self,
        text: str,
        fallback: str,
        expected_dir: TranslationDirection,
        expected_lang: str,
    ) -> None:
        direction, output_lang = detect_translation_direction(
            text, fallback_lang=fallback  # type: ignore[arg-type]
        )
        self.assertEqual(direction, expected_dir)
        self.assertEqual(output_lang, expected_lang)

    def test_command_type_contains_web_modes(self) -> None:
        self.assertEqual(
            {c.value for c in CommandType},
            {"TRANSLATE", "EXPLAIN", "DECODE"},
        )


if __name__ == "__main__":
    absltest.main()
