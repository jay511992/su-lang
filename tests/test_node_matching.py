"""稳定 ID 内容配对算法的回归测试。

覆盖 ``state.node_matching`` 的三轮配对语义、一对一约束、重复键歧义诊断，
以及 ``ProjectDocument`` 委托后与历史实现的一致性。
"""
from __future__ import annotations

from difflib import SequenceMatcher

from state.document import ProjectDocument
from state.node_matching import ambiguous_keys, match_indices, match_nodes


def _legacy_match_indices(old_items: list, new_items: list, key) -> list[tuple[int, int]]:
    """历史实现的逐字复刻，用于验证提取后行为完全一致。"""
    old_keys = [key(item) for item in old_items]
    new_keys = [key(item) for item in new_items]
    matcher = SequenceMatcher(a=old_keys, b=new_keys, autojunk=False)
    pairs: list[tuple[int, int]] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()

    def add(old_index: int, new_index: int) -> None:
        if old_index in matched_old or new_index in matched_new:
            return
        matched_old.add(old_index)
        matched_new.add(new_index)
        pairs.append((old_index, new_index))

    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
                add(old_index, new_index)
    old_positions: dict[object, list[int]] = {}
    new_positions: dict[object, list[int]] = {}
    for index, item_key in enumerate(old_keys):
        old_positions.setdefault(item_key, []).append(index)
    for index, item_key in enumerate(new_keys):
        new_positions.setdefault(item_key, []).append(index)
    for item_key, old_indexes in old_positions.items():
        new_indexes = new_positions.get(item_key, [])
        if len(old_indexes) == 1 and len(new_indexes) == 1:
            add(old_indexes[0], new_indexes[0])
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag != "replace":
            continue
        for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
            add(old_index, new_index)
    return sorted(pairs)


def test_match_indices_matches_legacy_implementation():
    """随机序列验证提取后算法与历史实现逐例一致。"""
    alphabet = "ABCDE"
    sequences = [
        (["x", "y", "z"], ["y", "x", "z"]),
        (["a", "b", "c"], ["a", "c"]),
        (["a", "a", "b"], ["a", "b", "a"]),
        ([], ["x"]),
        (["x"], []),
    ]
    # 补充确定性组合，避免完全依赖随机数种子。
    for left_count in range(5):
        for right_count in range(5):
            left = [alphabet[(left_count + index) % len(alphabet)] for index in range(left_count)]
            right = [alphabet[index % len(alphabet)] for index in range(right_count)]
            sequences.append((left, right))
    for old, new in sequences:
        assert match_indices(old, new, lambda item: item) == _legacy_match_indices(old, new, lambda item: item)


def test_multiple_edits_preserve_ids_among_repeated_statements():
    old = ["重复"] * 2000
    new = old.copy()
    new[450] = "改写"
    new[900] = "另一处改写"
    new[901] = "连续改写"
    assert match_indices(old, new, str) == [(i, i) for i in range(2000)]


def test_external_insert_after_formatting_preserves_manifest_ids(tmp_path):
    document = ProjectDocument.create_default()
    project = document.save(tmp_path / "demo.suproj")
    routine = document.program.assemblies[0].subroutines[0]
    original_ids = [statement.id for statement in routine.statements]
    source = tmp_path / document.program.code_files[0].relative_path
    text = source.read_text(encoding="utf-8")
    first = document.serializer.statement_source(routine.statements[0])
    assert first in text
    source.write_text(text.replace(first, "' 插入注释\n" + first, 1), encoding="utf-8")
    restored = ProjectDocument.load(project).get_subroutine(routine.id)
    assert [item.id for item in restored.statements[1:]] == original_ids


def test_match_indices_uses_each_index_at_most_once():
    """任何配对结果中，两侧索引都不可重复使用。"""
    old = ["a", "b", "a", "c"]
    new = ["a", "a", "d", "b"]
    pairs = match_indices(old, new, lambda item: item)
    assert len({item[0] for item in pairs}) == len(pairs)
    assert len({item[1] for item in pairs}) == len(pairs)


def test_match_nodes_returns_paired_objects():
    """配对对象按旧序列顺序返回。"""
    assert list(match_nodes(["x", "y", "z"], ["y", "x", "z"], lambda item: item)) == [
        ("x", "x"), ("y", "y"), ("z", "z"),
    ]


def test_ambiguous_keys_reports_duplicates_on_either_side():
    """重复键在任一侧出现两次即被标记，含仅在新侧重复的键。"""
    assert ambiguous_keys(["a", "a", "b"], ["a", "c", "c"], lambda item: item) == {
        "a": (2, 1), "c": (0, 2),
    }
    assert ambiguous_keys(["a", "b"], ["c", "d"], lambda item: item) == {}


def test_project_document_delegates_to_node_matching():
    """ProjectDocument 静态方法与新模块返回一致结果。"""
    old = ["a", "b", "c"]
    new = ["c", "a", "b"]
    assert ProjectDocument._match_indices(old, new, lambda item: item) == match_indices(
        old, new, lambda item: item,
    )
