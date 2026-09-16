"""编辑器纯文本命中与选择范围计算测试。"""

from __future__ import annotations

import pytest

from ui.text_ranges import TextRange, identifier_at, selection_in_block


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        ("alpha 中文_1", 0, TextRange(0, 5)),
        ("alpha 中文_1", 5, TextRange(0, 5)),
        ("alpha 中文_1", 6, TextRange(6, 4)),
        ("alpha 中文_1", 10, TextRange(6, 4)),
        ("123名称", 3, TextRange(3, 2)),
        ("_value", -10, TextRange(0, 6)),
        ("末尾", 99, TextRange(0, 2)),
        ("123", 1, None),
        ("alpha 中文", 5, TextRange(0, 5)),
    ],
)
def test_identifier_at_matches_editor_completion_rules(text, position, expected):
    assert identifier_at(text, position) == expected


@pytest.mark.parametrize(
    ("selection_start", "selection_end", "block_start", "block_length", "expected"),
    [
        (12, 16, 10, 10, TextRange(2, 4)),
        (2, 12, 10, 5, TextRange(0, 2)),
        (12, 30, 10, 5, TextRange(2, 3)),
        (30, 12, 10, 5, TextRange(2, 3)),
        (0, 10, 10, 5, None),
        (15, 20, 10, 5, None),
        (9, 11, 10, -5, None),
    ],
)
def test_selection_in_block_returns_local_intersection(
    selection_start,
    selection_end,
    block_start,
    block_length,
    expected,
):
    assert selection_in_block(selection_start, selection_end, block_start, block_length) == expected
