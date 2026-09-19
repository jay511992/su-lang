from __future__ import annotations

import pytest

from modules.code_punctuation import (
    empty_call_completion,
    normalize_code_punctuation,
    normalize_code_spacing,
)
from ui.text_input import normalize_paste_text, protected_indent_characters


def test_code_punctuation_normalizes_nested_calls_and_operators():
    source = "结果 ＝ 外层（内层（1，2），3）＋4；"

    assert normalize_code_punctuation(source) == "结果 = 外层(内层(1,2),3)+4;"


def test_code_punctuation_preserves_string_and_comment_content():
    source = '输出（“中文，内容（保留）”） // 注释（，）\n返回（1）'

    assert normalize_code_punctuation(source) == (
        '输出("中文，内容（保留）") // 注释（，）\n返回(1)'
    )


def test_code_punctuation_preserves_apostrophe_comment_content():
    source = "输出（1） ' 注释（，）"

    assert normalize_code_punctuation(source) == "输出(1) ' 注释（，）"


def test_code_spacing_formats_calls_arguments_and_operators():
    source = '函数（参数1，参数2，参数3）\n判断（a＝1）\n变量1＝“”'

    assert normalize_code_spacing(source) == (
        '函数 (参数1, 参数2, 参数3)\n判断 (a = 1)\n变量1 = ""'
    )


def test_empty_call_completion_keeps_visible_slots_and_cursor_position():
    assert empty_call_completion("函数", 3) == ("函数 (, , )", -5)
    assert empty_call_completion("函数", 0) == ("函数 ()", 0)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("  第一行\r\n    第二行  ", "第一行\n      第二行"),
        ("  第一行\r    第二行\t", "第一行\n      第二行"),
    ],
)
def test_normalize_paste_text_unifies_line_endings_and_rebases_indent(source, expected):
    assert normalize_paste_text(source, "    目标") == expected


def test_normalize_paste_text_keeps_relative_levels_and_blank_placeholders():
    source = "    第一行  \n\n        第二行   \n"
    assert normalize_paste_text(source, "\t目标") == "第一行\n    \n        第二行\n    "


def test_normalize_paste_text_ignores_an_invalid_target_line():
    assert normalize_paste_text("  第一行\n    第二行", "\t目标", target_valid=False) == "第一行\n  第二行"


@pytest.mark.parametrize("source", ["", "  ", "\t\r\n \r\t"])
def test_normalize_paste_text_preserves_all_whitespace_input(source):
    expected = source.replace("\r\n", "\n").replace("\r", "\n")
    assert normalize_paste_text(source, "    目标") == expected


@pytest.mark.parametrize(
    ("line", "minimum_indent", "expected"),
    [
        ("        内容", 4, 4),
        ("        内容", 8, 8),
        ("\t\t内容", 4, 1),
        ("\t\t内容", 8, 2),
        (" \t  内容", 4, 2),
        ("  内容", 8, 2),
        ("内容", 4, 0),
        ("    内容", 0, 0),
        ("    内容", -4, 0),
    ],
)
def test_protected_indent_characters_counts_source_characters(line, minimum_indent, expected):
    assert protected_indent_characters(line, minimum_indent) == expected


def test_protected_indent_characters_rejects_invalid_tab_width():
    with pytest.raises(ValueError, match="制表符宽度"):
        protected_indent_characters("\t内容", 4, tab_width=0)
