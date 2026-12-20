"""重叠编辑的基线坐标必须保持有效。"""

import pytest

from services.source_merge import apply_hunk_selection, source_hunks, three_way_merge


@pytest.mark.parametrize("old,new", [("重复\n", "修改\n"), ("", "新增\n"), ("独有\n", "")])
def test_one_middle_edit_has_one_approval_range(old, new):
    prefix, suffix = "重复\n" * 450, "重复\n" * 1549
    before, after = prefix + old + suffix, prefix + new + suffix
    hunk, = source_hunks("a.su", before, after)
    assert (hunk.before_start, hunk.after_start) == (451, 451)
    assert (hunk.before_count, hunk.after_count) == (int(bool(old)), int(bool(new)))
    assert apply_hunk_selection("a.su", before, after, {hunk.id})[0] == after
    assert apply_hunk_selection("a.su", before, after, set())[0] == before


def test_multiple_edits_in_repeated_lines_are_independently_selectable():
    lines = ["重复\n"] * 2000
    before = "".join(lines)
    lines[450] = "改写甲\n"
    first_only = "".join(lines)
    lines[900:902] = ["改写乙\n", "改写丙\n"]
    after = "".join(lines)
    first, second = source_hunks("a.su", before, after)
    assert (first.before_start, first.before_count) == (451, 1)
    assert (second.before_start, second.before_count) == (901, 2)
    assert apply_hunk_selection("a.su", before, after, {first.id})[0] == first_only
    assert three_way_merge(before, first_only, after) == (after, ())


def test_separate_replacements_in_repeated_lines_merge_at_original_positions():
    lines = ["重复\n"] * 2000
    base = "".join(lines)
    lines[450] = "人工\n"
    current = "".join(lines)
    lines[450], lines[900] = "重复\n", "助手\n"
    agent = "".join(lines)
    lines[450] = "人工\n"
    assert three_way_merge(base, current, agent) == ("".join(lines), ())
    assert three_way_merge(base, current, current.replace("人工", "助手"))[1]


@pytest.mark.parametrize(("left", "right"), [
    ("acd", "ad"), ("ad", "acd"), ("ad", "ab"), ("axcd", "axd"),
    ("axbcd", "aybcd"),
])
def test_overlapping_edits_require_review(left, right):
    current = "\n".join(left)
    merged, conflicts = three_way_merge("a\nb\nc\nd", current, "\n".join(right))
    assert conflicts and merged == current


def test_identical_delete_and_independent_changes():
    merged, conflicts = three_way_merge("a\nb\nc\nd\ne", "A\nb\nd\ne", "a\nb\nd\nE")
    assert not conflicts and merged == "A\nb\nd\nE"


def test_mixed_move_insert_delete_among_repetitions():
    from state.node_matching import match_indices

    run = "重复\n" * 2000
    before = run + "移动\n" + run + "删除\n" + run + "锚点\n" + run
    after = run + run + "插入\n" + run + "锚点\n" + run + "移动\n"
    hunks = source_hunks("a", before, after)
    assert [(h.before_count, h.after_count) for h in hunks] == [(1, 0), (1, 1), (0, 1)]
    assert apply_hunk_selection("a", before, after, {h.id for h in hunks})[0] == after
    assert apply_hunk_selection("a", before, after, set())[0] == before
    assert apply_hunk_selection("a", before, after, {hunks[1].id})[0] == before.replace("删除", "插入")
    assert three_way_merge(before, before.replace("删除", "人工"), after)[1]
    pairs = match_indices(before.splitlines(), after.splitlines(), str)
    assert (2000, 8002) in pairs
    assert len(pairs) == len(dict(pairs)) == len({j for _, j in pairs}) == 8003
