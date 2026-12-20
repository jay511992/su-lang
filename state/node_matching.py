"""基于内容键的节点配对与稳定 ID 保留算法。

``ProjectDocument`` 在每次编辑后以 ``to_dict``/``from_dict`` 往返重建 AST，
新对象的稳定 ID 需要依据内容从旧对象“迁移”回来。本模块把这段配对算法
从 ``ProjectDocument`` 抽为无状态纯函数，使其可独立测试与复用，同时提供
重复键歧义诊断，帮助定位同名节点被错绑的风险。

相同序列或无移动的等长改写直接按位置配对，其余情况分三轮且每个索引至多使用一次：

1. ``SequenceMatcher`` 的 ``equal`` 块按顺序直接配对；
2. 在两侧都恰好出现一次的内容键做全局唯一配对，捕获跨块的移动；
3. ``replace`` 块按位置顺序配对，作为改写了文本的节点的兜底。

不应把本模块与断点绑定的行号归一化混淆：这里只处理“旧节点 → 新节点”
的索引映射，不触碰任何文档状态。
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from typing import TypeVar

from state.sequence_changes import replacement_ranges, sequence_opcodes

T = TypeVar("T")
K = TypeVar("K")


def match_indices(old_items: Sequence[T], new_items: Sequence[T],
                  key: Callable[[T], K]) -> list[tuple[int, int]]:
    """返回旧/新序列中内容相同的节点索引对，按旧索引排序。

    结果中每个旧索引与新索引都至多出现一次。调用方据此把旧节点的稳定 ID
    赋给新节点，避免文本未变却因往返重建而丢失界面引用。
    """
    old_keys = [key(item) for item in old_items]
    new_keys = [key(item) for item in new_items]
    if replacement_ranges(old_keys, new_keys) is not None:
        return [(i, i) for i in range(len(old_keys))]
    opcodes = sequence_opcodes(old_keys, new_keys)
    pairs: list[tuple[int, int]] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()

    def add_pair(old_index: int, new_index: int) -> None:
        if old_index in matched_old or new_index in matched_new:
            return
        matched_old.add(old_index)
        matched_new.add(new_index)
        pairs.append((old_index, new_index))

    for tag, old_start, old_end, new_start, new_end in opcodes:
        if tag == "equal":
            for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
                add_pair(old_index, new_index)

    old_positions: dict[K, list[int]] = {}
    new_positions: dict[K, list[int]] = {}
    for index, item_key in enumerate(old_keys):
        old_positions.setdefault(item_key, []).append(index)
    for index, item_key in enumerate(new_keys):
        new_positions.setdefault(item_key, []).append(index)
    for item_key, old_indexes in old_positions.items():
        new_indexes = new_positions.get(item_key, [])
        if len(old_indexes) == 1 and len(new_indexes) == 1:
            add_pair(old_indexes[0], new_indexes[0])

    for tag, old_start, old_end, new_start, new_end in opcodes:
        if tag != "replace":
            continue
        for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
            add_pair(old_index, new_index)
    return sorted(pairs)


def match_nodes(old_items: Sequence[T], new_items: Sequence[T],
                key: Callable[[T], K]) -> Iterable[tuple[T, T]]:
    """按内容键配对的节点对象迭代器。"""
    return [
        (old_items[old_index], new_items[new_index])
        for old_index, new_index in match_indices(old_items, new_items, key)
    ]


def ambiguous_keys(old_items: Sequence[T], new_items: Sequence[T],
                   key: Callable[[T], K]) -> dict[K, tuple[int, int]]:
    """返回在任一侧重复出现、可能导致 ID 错绑的内容键及其出现次数。

    同名语句或同名声明在文本匹配下无法区分；调用方可用本函数提示用户，
    或在集成测试中断言某次迁移不存在歧义。键至少在一侧出现两次才会列入，
    计数值依次为旧侧、新侧出现次数。
    """
    old_counts = Counter(key(item) for item in old_items)
    new_counts = Counter(key(item) for item in new_items)
    return {
        item_key: (old_counts.get(item_key, 0), new_counts.get(item_key, 0))
        for item_key in old_counts.keys() | new_counts.keys()
        if old_counts.get(item_key, 0) > 1 or new_counts.get(item_key, 0) > 1
    }
