from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from model.ast import Program


def _share_snapshot(previous: Any, current: Any) -> Any:
    """只在私有序列化快照间共享未变节点，不向可变 AST 暴露引用。"""
    if previous == current:
        return previous
    if isinstance(previous, dict) and isinstance(current, dict):
        return {key: _share_snapshot(previous.get(key), value) for key, value in current.items()}
    if isinstance(previous, list) and isinstance(current, list):
        # 稳定 ID 保证插入/移动一行后，后续未修改节点仍能复用。
        by_id = {item["id"]: item for item in previous if isinstance(item, dict) and "id" in item}
        return [_share_snapshot(by_id.get(item.get("id")), item)
                if isinstance(item, dict) and "id" in item else
                _share_snapshot(previous[index] if index < len(previous) else None, item)
                for index, item in enumerate(current)]
    return current


@dataclass(slots=True, init=False)
class HistoryEntry:
    _before: dict[str, Any]
    _after: dict[str, Any]
    description: str

    def __init__(self, before: Program, after: Program, description: str):
        self._before = before.to_dict()
        self._after = _share_snapshot(self._before, after.to_dict())
        self.description = description

    @classmethod
    def from_data(cls, before: dict[str, Any], after: dict[str, Any], description: str) -> HistoryEntry:
        """接管独立快照；调用方之后不得修改传入字典。"""
        entry = cls.__new__(cls)
        entry._before = before
        entry._after = _share_snapshot(before, after)
        entry.description = description
        return entry

    @property
    def before(self) -> Program:
        return Program.from_dict(self._before)

    @property
    def after(self) -> Program:
        return Program.from_dict(self._after)

    def __deepcopy__(self, memo):
        # 私有快照只读，界面事务备份撤销栈时无需复制整棵项目。
        entry = type(self).__new__(type(self))
        entry._before, entry._after, entry.description = self._before, self._after, self.description
        memo[id(self)] = entry
        return entry


class History:
    def __init__(self, limit: int = 50):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("撤销记录上限必须是正整数")
        self.limit = limit
        self.past: list[HistoryEntry] = []
        self.future: list[HistoryEntry] = []

    def record(self, before: Program, after: Program, description: str) -> None:
        self.record_data(before.to_dict(), after.to_dict(), description)

    def record_owned(self, before: Program, after: Program, description: str) -> None:
        """保留兼容入口，历史仅持有与外部 AST 隔离的数据。"""
        self.record(before, after, description)

    def record_data(self, before: dict[str, Any], after: dict[str, Any], description: str) -> None:
        """复用事务已产生的字典，连续记录共享未修改的子树。"""
        if self.past:
            before = _share_snapshot(self.past[-1]._after, before)
        self.past.append(HistoryEntry.from_data(before, after, description))
        if len(self.past) > self.limit:
            self.past.pop(0)
        self.future.clear()

    def coalesce_after(self, previous: HistoryEntry | None, description: str) -> bool:
        """合并同一操作的连续记录，复用已脱离工作文档的快照。"""
        start_index = next((index + 1 for index, entry in enumerate(self.past) if entry is previous), 0)
        if start_index >= len(self.past) - 1:
            return False
        self.past[start_index:] = [HistoryEntry.from_data(
            self.past[start_index]._before, self.past[-1]._after, description,
        )]
        self.future.clear()
        return True

    def undo(self, current: Program) -> Program | None:
        if not self.past:
            return None
        entry = self.past.pop()
        self.future.append(HistoryEntry.from_data(entry._before, current.to_dict(), entry.description))
        return entry.before

    def redo(self, current: Program) -> Program | None:
        if not self.future:
            return None
        entry = self.future.pop()
        self.past.append(HistoryEntry.from_data(current.to_dict(), entry._after, entry.description))
        return entry.after

    @property
    def can_undo(self) -> bool:
        return bool(self.past)

    @property
    def can_redo(self) -> bool:
        return bool(self.future)

    def clear(self) -> None:
        self.past.clear()
        self.future.clear()
