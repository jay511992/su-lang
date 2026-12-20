"""Agent 源码的变更块选择和保守三方文本合并。"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from ide_api import ChangeHunk, MergeConflict
from state.sequence_changes import replacement_ranges, sequence_opcodes


@dataclass(frozen=True)
class _Edit:
    start: int
    end: int
    replacement: tuple[str, ...]


def _opcodes(base: list[str], target: list[str]) -> Iterable[list[tuple]]:
    """优先定位单处编辑，避免重复行把一次替换拆成远距离插入和删除。"""
    if base == target:
        return []
    if (ranges := replacement_ranges(base, target)) is not None:
        return [[("replace", start, end, start, end)] for start, end in ranges]
    if len(base) == len(target):
        return [[op] for op in sequence_opcodes(base, target) if op[0] != "equal"]
    if target[:len(base)] == base:
        return [[("insert", len(base), len(base), len(base), len(target))]]
    if base[:len(target)] == target:
        return [[("delete", len(target), len(base), len(target), len(target))]]
    start = 0
    while base[start] == target[start]:
        start += 1
    old_end, new_end = len(base), len(target)
    while old_end > start and new_end > start and base[old_end - 1] == target[new_end - 1]:
        old_end -= 1
        new_end -= 1
    if old_end == start or new_end == start:
        tag = "insert" if old_end == start else "delete"
        return [[(tag, start, old_end, start, new_end)]]
    return [[op] for op in sequence_opcodes(base, target) if op[0] != "equal"]


def _edits(base: list[str], target: list[str]) -> list[_Edit]:
    return [
        _Edit(start, end, tuple(target[new_start:new_end]))
        for group in _opcodes(base, target)
        for tag, start, end, new_start, new_end in group
        if tag != "equal"
    ]


def _groups(path: str, before: str, after: str) -> list[tuple[ChangeHunk, list[tuple]]]:
    base = before.splitlines(keepends=True)
    target = after.splitlines(keepends=True)
    result: list[tuple[ChangeHunk, list[tuple]]] = []
    # 审批需要最小独立编辑段；显示 diff 时再由界面补上下文。
    for group in _opcodes(base, target):
        changed = [item for item in group if item[0] != "equal"]
        if not changed:
            continue
        before_start, before_end = group[0][1], group[-1][2]
        after_start, after_end = group[0][3], group[-1][4]
        changed_lines = tuple(
            line
            for _tag, start, end, new_start, new_end in changed
            for line in (*base[start:end], *target[new_start:new_end])
        )
        fingerprint = "\0".join((
            path, str(before_start), str(before_end), str(after_start), str(after_end), *changed_lines,
        ))
        result.append((ChangeHunk(
            hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:20], path,
            before_start + 1, before_end - before_start,
            after_start + 1, after_end - after_start,
        ), group))
    return result


def source_hunks(path: str, before: str, after: str) -> tuple[ChangeHunk, ...]:
    """按相邻 diff 分组生成稳定的选择 ID。"""
    return tuple(hunk for hunk, _group in _groups(path, before, after))


def apply_hunk_selection(path: str, before: str, after: str,
                         selected: set[str] | None) -> tuple[str, tuple[ChangeHunk, ...]]:
    """从基线源码重放选中的变更块，避免字符串替换造成错位。"""
    groups = _groups(path, before, after)
    all_hunks = tuple(hunk for hunk, _group in groups)
    if selected is None:
        return after, all_hunks
    valid = {item.id for item in all_hunks}
    if selected - valid:
        raise ValueError("变更块标识已失效，请重新生成 Agent 方案")
    base = before.splitlines(keepends=True)
    target = after.splitlines(keepends=True)
    edits: list[tuple[int, int, list[str]]] = []
    for hunk, group in groups:
        if hunk.id in selected:
            edits.extend((item[1], item[2], target[item[3]:item[4]])
                         for item in group if item[0] != "equal")
    for start, end, replacement in sorted(edits, reverse=True):
        base[start:end] = replacement
    return "".join(base), all_hunks


def _overlap(left: _Edit, right: _Edit) -> bool:
    if left.start == left.end and right.start == right.end:
        return left.start == right.start
    if left.start == left.end:
        return right.start <= left.start < right.end
    if right.start == right.end:
        return left.start <= right.start < left.end
    return max(left.start, right.start) < min(left.end, right.end)


def three_way_merge(base: str, current: str, agent: str,
                    path: str = "") -> tuple[str, tuple[MergeConflict, ...]]:
    """合并相对同一基线的版本；重叠编辑保留三份内容供审阅。"""
    if current == base:
        return agent, ()
    if agent == base or current == agent:
        return current, ()
    base_lines = base.splitlines(keepends=True)
    current_edits = _edits(base_lines, current.splitlines(keepends=True))
    agent_edits = _edits(base_lines, agent.splitlines(keepends=True))
    # 两侧编辑均按基线坐标有序。只有区间和替换内容都相同才可去重，
    # 否则两次空替换会沿用已经失效的坐标，误删后续文本。
    index = 0
    for left in current_edits:
        while index < len(agent_edits):
            right = agent_edits[index]
            if right.start > left.end:
                break
            if left != right and _overlap(left, right):
                return current, (MergeConflict(
                    path, base, current, agent, "人工修改与 Agent 修改位于同一源码区域",
                ),)
            if right.end > left.end:
                break
            index += 1
    merged = list(base_lines)
    edits = set(current_edits).union(agent_edits)
    for item in sorted(edits, key=lambda value: (value.start, value.end), reverse=True):
        merged[item.start:item.end] = item.replacement
    return "".join(merged), ()
