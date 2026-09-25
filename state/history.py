from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from model.ast import Program


@dataclass(slots=True)
class HistoryEntry:
    before: Program
    after: Program
    description: str


class History:
    def __init__(self, limit: int = 50):
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("撤销记录上限必须是正整数")
        self.limit = limit
        self.past: list[HistoryEntry] = []
        self.future: list[HistoryEntry] = []

    def record(self, before: Program, after: Program, description: str) -> None:
        self.past.append(HistoryEntry(deepcopy(before), deepcopy(after), description))
        if len(self.past) > self.limit:
            self.past.pop(0)
        self.future.clear()

    def record_owned(self, before: Program, after: Program, description: str) -> None:
        """记录调用方已隔离的快照，避免编辑事务再次深拷贝大型项目。

        ``ProjectDocument.commit`` 会在调用此方法前分别生成 before/after
        快照，并且之后不再修改这两个对象；撤销和重做仍会在取出记录时
        深拷贝，保证历史记录不会把可变 AST 暴露给界面代码。
        """
        self.past.append(HistoryEntry(before, after, description))
        if len(self.past) > self.limit:
            self.past.pop(0)
        self.future.clear()

    def undo(self, current: Program) -> Program | None:
        if not self.past:
            return None
        entry = self.past.pop()
        self.future.append(HistoryEntry(deepcopy(entry.before), deepcopy(current), entry.description))
        return deepcopy(entry.before)

    def redo(self, current: Program) -> Program | None:
        if not self.future:
            return None
        entry = self.future.pop()
        self.past.append(HistoryEntry(deepcopy(current), deepcopy(entry.after), entry.description))
        return deepcopy(entry.after)

    @property
    def can_undo(self) -> bool:
        return bool(self.past)

    @property
    def can_redo(self) -> bool:
        return bool(self.future)

    def clear(self) -> None:
        self.past.clear()
        self.future.clear()
