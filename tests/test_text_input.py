from __future__ import annotations

import pytest

from ui.text_input import normalize_paste_text, protected_indent_characters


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
