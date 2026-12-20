"""源码审批与节点配对共用的原位替换和重复序列匹配。"""

from collections import Counter
from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import TypeVar

T = TypeVar("T")


def replacement_ranges(old: Sequence[T], new: Sequence[T]) -> list[tuple[int, int]] | None:
    """返回连续改写的半开区间。变化项在两侧都有出现时，交给移动匹配处理。"""
    if len(old) != len(new):
        return None
    ranges: list[tuple[int, int]] = []
    removed: set[T] = set()
    added: set[T] = set()
    start = None
    for index, (left, right) in enumerate(zip(old, new, strict=True)):
        if left == right:
            if start is not None:
                ranges.append((start, index))
                start = None
            continue
        if left in added or right in removed:
            return None
        removed.add(left)
        added.add(right)
        if start is None:
            start = index
    if start is not None:
        ranges.append((start, len(old)))
    return ranges


Opcode = tuple[str, int, int, int, int]


def sequence_opcodes(old: Sequence[T], new: Sequence[T]) -> Sequence[Opcode]:
    """重复密集时按最少插删对齐，避免最长重复块掩盖中间的移动与独立编辑。"""
    if max(len(old), len(new)) < 128:
        return SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
    counts = Counter(new)
    if sum(counts[item] for item in old) < 16 * (len(old) + len(new)):
        return SequenceMatcher(None, old, new, autojunk=False).get_opcodes()

    # Myers 按编辑距离扩展对角线。限制历史层数和扫描量，超出时保守合并中间区间。
    n, m = len(old), len(new)
    frontier = {1: 0}
    history: list[dict[int, int]] = []
    budget = 8 * (n + m) + 65536
    for distance in range(257):
        history.append(frontier.copy())
        for diagonal in range(-distance, distance + 1, 2):
            x = _previous_x(frontier, diagonal, distance)[0]
            y = x - diagonal
            while x < n and y < m and old[x] == new[y]:
                x += 1
                y += 1
                budget -= 1
            frontier[diagonal] = x
            if x == n and y == m:
                return _backtrack(history, n, m)
            if budget <= 0:
                break
        if budget <= 0:
            break

    start = 0
    while start < min(n, m) and old[start] == new[start]:
        start += 1
    end, other = n, m
    while min(end, other) > start and old[end - 1] == new[other - 1]:
        end -= 1
        other -= 1
    return _from_matches([(0, 0, start), (end, other, n - end)], n, m)


def _previous_x(frontier: dict[int, int], diagonal: int, distance: int) -> tuple[int, int]:
    """同样远时优先删除，回溯和前进必须采用相同的选择。"""
    if diagonal == -distance or (diagonal != distance and frontier[diagonal - 1] < frontier[diagonal + 1]):
        return frontier[diagonal + 1], diagonal + 1
    return frontier[diagonal - 1] + 1, diagonal - 1


def _backtrack(history: list[dict[int, int]], n: int, m: int) -> list[Opcode]:
    matches = []
    x, y = n, m
    for distance in reversed(range(len(history))):
        diagonal = x - y
        start, previous = _previous_x(history[distance], diagonal, distance)
        if start < x:
            matches.append((start, start - diagonal, x - start))
        x = history[distance][previous]
        y = x - previous
    matches.reverse()
    return _from_matches(matches, n, m)


def _from_matches(matches: list[tuple[int, int, int]], n: int, m: int) -> list[Opcode]:
    result: list[Opcode] = []
    x = y = 0
    for i, j, length in [*matches, (n, m, 0)]:
        if x != i or y != j:
            tag = "insert" if x == i else "delete" if y == j else "replace"
            result.append((tag, x, i, y, j))
        if length:
            result.append(("equal", i, i + length, j, j + length))
        x, y = i + length, j + length
    return result
