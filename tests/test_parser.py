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
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="explainable",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="multiline_payload_preserved",
            body="@Mai translate\nLine 1\nLine 2",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="Line 1\nLine 2",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="mai_translate_english_autodetects_en_to_th",
            body="@Mai translate hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="mai_bare_english_autodetects_en_to_th",
            body="@Mai hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="mai_thai_food_does_not_strip_thai_word",
            body="@Mai thai food is great",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="thai food is great",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="thai_handle_thai_text_autodetects_th_to_en",
            body="@ใหม่ กินข้าวยัง",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="กินข้าวยัง",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explicit_to_thai_modifier",
            body="@Mai to thai hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_translate_to_thai_modifier",
            body="@Mai translate to thai hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_short_th_modifier",
            body="@Mai th hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_to_en_modifier",
            body="@Mai to en 555",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="555",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_translate_to_english_modifier",
            body="@Mai translate to english กินข้าวยัง",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="กินข้าวยัง",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="explicit_thai_cmd_to_english",
            body="@ใหม่ แปลเป็นอังกฤษ กินข้าวยัง",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_lang="en",
            expected_payload="กินข้าวยัง",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="explicit_thai_cmd_to_thai",
            body="@Mai แปลเป็นไทย hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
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
            testcase_name="quoted_direct_mai_handle_autodetects_english_quote",
            body="@Mai",
            quoted_text="hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
        ),
        dict(
            testcase_name="quoted_explicit_to_thai_modifier",
            body="@Mai to thai",
            quoted_text="hey whaddup dog",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_lang="th",
            expected_payload="hey whaddup dog",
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

    @parameterized.named_parameters(
        dict(
            testcase_name="isaan_on_en",
            body="@Mai isaan on",
            expected_action="on",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isan_alias_off_en",
            body="@Mai ISAN off",
            expected_action="off",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_enable_en",
            body="@ใหม่ isaan enable",
            expected_action="on",
            expected_lang="en",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="isaan_disable_en",
            body="@Mai isaan disable",
            expected_action="off",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_toggle_en",
            body="@Mai isaan toggle",
            expected_action="toggle",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_status_bare_en",
            body="@Mai isaan",
            expected_action="status",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_status_explicit_en",
            body="@Mai isaan status",
            expected_action="status",
            expected_lang="en",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_on_th_spaced",
            body="@ใหม่ อีสาน เปิด",
            expected_action="on",
            expected_lang="th",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="isaan_off_th_spaced",
            body="@ใหม่ อีสาน ปิด",
            expected_action="off",
            expected_lang="th",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="isaan_on_th_compact",
            body="@ใหม่ เปิดอีสาน",
            expected_action="on",
            expected_lang="th",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="isaan_off_th_compact",
            body="@Mai ปิดอีสาน",
            expected_action="off",
            expected_lang="th",
            expected_handle="@Mai",
        ),
        dict(
            testcase_name="isaan_status_bare_th",
            body="@ใหม่ อีสาน",
            expected_action="status",
            expected_lang="th",
            expected_handle="@ใหม่",
        ),
        dict(
            testcase_name="isaan_toggle_th",
            body="@ใหม่ อีสาน สลับ",
            expected_action="toggle",
            expected_lang="th",
            expected_handle="@ใหม่",
        ),
    )
    def test_isaan_toggle_commands(
        self,
        body: str,
        expected_action: str,
        expected_lang: str,
        expected_handle: str,
    ) -> None:
        parsed = parse_incoming_message(body, require_handle=True)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, CommandType.ISAAN)
        self.assertIsNone(parsed.direction)
        self.assertEqual(parsed.output_lang, expected_lang)
        self.assertEqual(parsed.isaan_action, expected_action)
        self.assertEqual(parsed.used_handle, expected_handle)

    @parameterized.named_parameters(
        dict(
            testcase_name="english_sentence_starting_with_isaan",
            body="@Mai isaan food is delicious",
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="isaan food is delicious",
        ),
        dict(
            testcase_name="thai_sentence_starting_with_isaan",
            body="@ใหม่ อีสาน แซ่บหลาย",
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="อีสาน แซ่บหลาย",
        ),
    )
    def test_isaan_word_in_regular_sentence_does_not_trigger_toggle(
        self,
        body: str,
        expected_dir: TranslationDirection,
        expected_payload: str,
    ) -> None:
        parsed = parse_incoming_message(body, require_handle=True)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, CommandType.TRANSLATE)
        self.assertEqual(parsed.direction, expected_dir)
        self.assertEqual(parsed.payload, expected_payload)
        self.assertIsNone(parsed.isaan_action)

    @parameterized.named_parameters(
        dict(
            testcase_name="punctuated_thai_laugh_bang",
            body="@Mai 555!",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="555!",
        ),
        dict(
            testcase_name="punctuated_thai_laugh_ellipsis",
            body="@Mai 555...",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="555...",
        ),
        dict(
            testcase_name="punctuated_thai_laugh_emoji",
            body="@Mai 555😂",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="555😂",
        ),
        dict(
            testcase_name="phone_number_555_not_thai_laugh",
            body="@Mai Call 555-1234",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="Call 555-1234",
        ),
        dict(
            testcase_name="currency_555_not_thai_laugh",
            body="@Mai It costs $555",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="It costs $555",
        ),
        dict(
            testcase_name="mention_followed_by_comma",
            body="@Mai, help",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_payload="",
        ),
        dict(
            testcase_name="mention_followed_by_colon",
            body="@Mai: กินข้าวยัง",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="กินข้าวยัง",
        ),
        dict(
            testcase_name="mid_message_mention_with_command",
            body="Hey @Mai help",
            expected_cmd=CommandType.HELP,
            expected_dir=None,
            expected_payload="",
        ),
        dict(
            testcase_name="trailing_mention_translates_preceding_text",
            body="กินข้าวยัง @Mai",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.TH_TO_EN,
            expected_payload="กินข้าวยัง",
        ),
        dict(
            testcase_name="french_loanword_en_route_not_stripped",
            body="@Mai en route",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="en route",
        ),
        dict(
            testcase_name="french_loanword_en_garde_not_stripped",
            body="@Mai en garde!",
            expected_cmd=CommandType.TRANSLATE,
            expected_dir=TranslationDirection.EN_TO_TH,
            expected_payload="en garde!",
        ),
    )
    def test_qa_regression_parser_edge_cases(
        self,
        body: str,
        expected_cmd: CommandType,
        expected_dir: TranslationDirection | None,
        expected_payload: str,
    ) -> None:
        parsed = parse_incoming_message(body, require_handle=True)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, expected_cmd)
        self.assertEqual(parsed.direction, expected_dir)
        self.assertEqual(parsed.payload, expected_payload)

    def test_email_address_not_treated_as_group_mention(self) -> None:
        self.assertIsNone(
            parse_incoming_message("email me at foo@mai.com", require_handle=True)
        )

    def test_from_quote_flag_distinguishes_quoted_vs_inline(self) -> None:
        quoted = parse_incoming_message("@ใหม่", quoted_text="Did you eat?")
        assert quoted is not None
        self.assertTrue(quoted.from_quote)

        inline = parse_incoming_message("@ใหม่ Hello", quoted_text="Ignored quote")
        assert inline is not None
        self.assertFalse(inline.from_quote)

    @parameterized.named_parameters(
        dict(
            testcase_name="model_status_en",
            body="@Mai model",
            expected_action="status",
            expected_lang="en",
        ),
        dict(
            testcase_name="model_fast_en",
            body="@Mai model fast",
            expected_action="fast",
            expected_lang="en",
        ),
        dict(
            testcase_name="model_balanced_en",
            body="@Mai model balanced",
            expected_action="balanced",
            expected_lang="en",
        ),
        dict(
            testcase_name="model_quality_en",
            body="@Mai model quality",
            expected_action="quality",
            expected_lang="en",
        ),
        dict(
            testcase_name="model_status_th",
            body="@ใหม่ โมเดล",
            expected_action="status",
            expected_lang="th",
        ),
        dict(
            testcase_name="model_quality_th",
            body="@ใหม่ โมเดล คุณภาพสูง",
            expected_action="quality",
            expected_lang="th",
        ),
        dict(
            testcase_name="model_balanced_th",
            body="@ใหม่ โมเดล สมดุล",
            expected_action="balanced",
            expected_lang="th",
        ),
    )
    def test_model_command_parsing(
        self, body: str, expected_action: str, expected_lang: str
    ) -> None:
        parsed = parse_incoming_message(body, require_handle=True)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, CommandType.MODEL)
        self.assertEqual(parsed.model_action, expected_action)
        self.assertEqual(parsed.output_lang, expected_lang)

    def test_model_word_in_regular_sentence_still_translates(self) -> None:
        parsed = parse_incoming_message("@Mai model airplane", require_handle=True)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, CommandType.TRANSLATE)
        self.assertEqual(parsed.payload, "model airplane")

    @parameterized.named_parameters(
        dict(
            testcase_name="decode_inline_en",
            body="@Mai decode Noi style",
            quoted_text=None,
            expected_payload="Noi style",
            expected_from_quote=False,
        ),
        dict(
            testcase_name="decode_quoted_en",
            body="@Mai decode",
            quoted_text="My hair isn't long enough yet",
            expected_payload="My hair isn't long enough yet",
            expected_from_quote=True,
        ),
        dict(
            testcase_name="decode_inline_th_alias",
            body="@ใหม่ แกะคำแปล may",
            quoted_text=None,
            expected_payload="may",
            expected_from_quote=False,
        ),
    )
    def test_decode_command_parsing(
        self,
        body: str,
        quoted_text: str | None,
        expected_payload: str,
        expected_from_quote: bool,
    ) -> None:
        parsed = parse_incoming_message(
            body, quoted_text=quoted_text, require_handle=True
        )
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.command, CommandType.DECODE)
        self.assertEqual(parsed.output_lang, "en")
        self.assertEqual(parsed.payload, expected_payload)
        self.assertEqual(parsed.from_quote, expected_from_quote)


if __name__ == "__main__":
    absltest.main()
