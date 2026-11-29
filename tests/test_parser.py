"""Unit tests for @Mai / @ใหม่ handle and command parsing."""

from absl.testing import absltest
from absl.testing import parameterized

from app.parser import CommandType, parse_incoming_message
from app.translator import TranslationDirection


class ParserTest(parameterized.TestCase):
    """Comprehensive routing tests across handles, commands, and bare scripts."""

    @parameterized.named_parameters(
        dict(
            testcase_name="mai_handle_thai_to_en",
            body="@Mai กินข้าวยัง",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="กินข้าวยัง",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="mai_lowercase_digits_slang",
            body="@mai 555",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="555",
            expected_handle="@mai",
        ),
        dict(
            testcase_name="mai_uppercase_handle",
            body="@MAI ได้",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="ได้",
            expected_handle="@MAI",
        ),
        dict(
            testcase_name="thai_handle_en_to_th",
            body="@ใหม่ Miss you so much!",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Miss you so much!",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explicit_translate_with_en_handle",
            body="@Mai translate รักนะ",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="รักนะ",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_translate_overrides_thai_handle",
            body="@ใหม่ translate คิดถึงมาก",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="คิดถึงมาก",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explicit_thai_translate_with_thai_handle",
            body="@ใหม่ แปล Where are you?",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Where are you?",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explicit_thai_translate_overrides_en_handle",
            body="@Mai แปล Did you get home safely?",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Did you get home safely?",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explain_en_with_en_handle",
            body="@Mai explain เกรงใจ",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="en",
            expected_payload="เกรงใจ",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explain_en_with_thai_handle",
            body="@ใหม่ EXPLAIN จ้ะ",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="en",
            expected_payload="จ้ะ",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explain_th_with_en_handle",
            body="@Mai อธิบาย rain check",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="th",
            expected_payload="rain check",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explain_th_with_thai_handle",
            body="@ใหม่ อธิบาย under the weather",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="th",
            expected_payload="under the weather",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="bare_thai_autodetects_th_to_en",
            body="ถึงบ้านแล้วนะ",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="ถึงบ้านแล้วนะ",
            expected_handle=None,
        ),
        dict(
            testcase_name="bare_mixed_thai_english_autodetects_th_to_en",
            body="Dinner วันนี้โอเคไหม",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="Dinner วันนี้โอเคไหม",
            expected_handle=None,
        ),
        dict(
            testcase_name="bare_english_autodetects_en_to_th",
            body="Want to grab dinner tonight?",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Want to grab dinner tonight?",
            expected_handle=None,
        ),
        dict(
            testcase_name="false_positive_handle_prefix_treated_as_bare",
            body="@mailbox hello",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="@mailbox hello",
            expected_handle=None,
        ),
        dict(
            testcase_name="false_positive_command_prefix_stays_in_payload",
            body="@Mai explainable",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="explainable",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="multiline_payload_preserved",
            body="@Mai translate\nLine 1\nLine 2",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="Line 1\nLine 2",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="empty_payload_en_handle",
            body="  @Mai  ",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="empty_payload_th_handle",
            body="@ใหม่",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="empty_payload_explain_en",
            body="@Mai explain",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="en",
            expected_payload="",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="empty_payload_explain_th",
            body="@ใหม่ อธิบาย",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="empty_payload_translate_cmd",
            body="@ใหม่ translate",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="empty_payload_thai_translate_cmd",
            body="@Mai แปล",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="help_en_with_mai_handle",
            body="@Mai help",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="en",
            expected_payload="",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="help_en_with_thai_handle",
            body="@ใหม่ HELP",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="en",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="help_th_chuey_with_thai_handle",
            body="@ใหม่ ช่วย",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="help_th_chuey_with_mai_handle",
            body="@Mai ช่วย",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="help_th_chuey_luea",
            body="@ใหม่ ช่วยเหลือ",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="help_th_chuey_duay",
            body="@ใหม่ ช่วยด้วย",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="help_th_withi_chai",
            body="@ใหม่ วิธีใช้",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_lang="th",
            expected_payload="",
            expected_handle="@ใหม่",
        ),
    )
    def test_parse_incoming_message(
        self,
        body: str,
        expected_cmd: CommandType,
        expected_dir: TranslationDirection | None,
        expected_lang: str,
        expected_payload: str,
        expected_handle: str | None,
    ) -> None:
        parsed = parse_incoming_message(body)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, expected_cmd)
        self.assertEqual(parsed.direction, expected_dir)
        self.assertEqual(parsed.output_lang, expected_lang)
        self.assertEqual(parsed.payload, expected_payload)
        self.assertEqual(parsed.used_handle, expected_handle)

    @parameterized.named_parameters(
        dict(
            testcase_name="quoted_explain_en",
            body="@Mai explain",
            quoted_text="  กินข้าวยัง  ",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="en",
            expected_payload="กินข้าวยัง",
        ),
        dict(
            testcase_name="quoted_explain_th",
            body="@ใหม่ อธิบาย",
            quoted_text="Can I take a rain check?",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="th",
            expected_payload="Can I take a rain check?",
        ),
        dict(
            testcase_name="quoted_direct_mai_handle",
            body="@Mai",
            quoted_text="ถึงบ้านแล้วนะ",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="ถึงบ้านแล้วนะ",
        ),
        dict(
            testcase_name="quoted_direct_thai_handle",
            body="@ใหม่",
            quoted_text="Did you get home safely?",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Did you get home safely?",
        ),
        dict(
            testcase_name="quoted_explicit_translate_cmd",
            body="@ใหม่ translate",
            quoted_text="ไม่เป็นไรนะ",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="ไม่เป็นไรนะ",
        ),
        dict(
            testcase_name="inline_text_takes_precedence_over_quote",
            body="@Mai explain เกรงใจ",
            quoted_text="ignored quote",
            expected_cmd=CommandType.EXPLAIN,
            expected_dir=None,
            expected_lang="en",
            expected_payload="เกรงใจ",
        ),
    )
    def test_parse_quoted_reply_fallback_and_precedence(
        self,
        body: str,
        quoted_text: str,
        expected_cmd: CommandType,
        expected_dir: TranslationDirection | None,
        expected_lang: str,
        expected_payload: str,
    ) -> None:
        parsed = parse_incoming_message(body, quoted_text=quoted_text)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, expected_cmd)
        self.assertEqual(parsed.direction, expected_dir)
        self.assertEqual(parsed.output_lang, expected_lang)
        self.assertEqual(parsed.payload, expected_payload)

    @parameterized.named_parameters(
        dict(
            testcase_name="group_ignores_bare_english",
            body="Hey what are we having for dinner?",
            expected_ignored=True,
        ),
        dict(
            testcase_name="group_ignores_bare_thai",
            body="วันนี้อากาศดีจัง",
            expected_ignored=True,
        ),
        dict(
            testcase_name="group_processes_mai_handle",
            body="@Mai วันนี้อากาศดีจัง",
            expected_ignored=False,
        ),
        dict(
            testcase_name="group_processes_thai_handle",
            body="@ใหม่ Good morning!",
            expected_ignored=False,
        ),
    )
    def test_group_mode_require_handle(
        self, body: str, expected_ignored: bool
    ) -> None:
        parsed = parse_incoming_message(body, require_handle=True)
        if expected_ignored:
            self.assertIsNone(parsed)
        else:
            self.assertIsNotNone(parsed)


if __name__ == "__main__":
    absltest.main()
