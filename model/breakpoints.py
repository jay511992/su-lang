"""断点的数据结构与集合管理（与调试器无关的纯模型层）。

断点数据与序列化契约放置于 model 层，使 state/storage 无需反向依赖 debug；
调试器集成仍从 ``debug.breakpoints`` 重导出这些类型，保持既有导入兼容。
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from uuid import uuid4


@dataclass(slots=True)
class Breakpoint:
    file_id: str
    line: int
    statement_id: str = ""
    enabled: bool = True
    condition: str = ""
    hit_count: int = 0
    id: str = ""

    def __post_init__(self) -> None:
        if not self.id:
            self.id = f"bp_{uuid4().hex}"
        if not isinstance(self.file_id, str) or not self.file_id.strip():
            raise ValueError("断点必须关联有效的源文件")
        if isinstance(self.line, bool) or not isinstance(self.line, int) or self.line < 1:
            raise ValueError("断点行号必须大于零")
        if isinstance(self.hit_count, bool) or not isinstance(self.hit_count, int) or self.hit_count < 0:
            raise ValueError("断点命中次数不能为负数")
        if not isinstance(self.statement_id, str):
            raise TypeError("断点语句标识必须是字符串")
        if not isinstance(self.enabled, bool):
            raise TypeError("断点启用状态必须是布尔值")
        if not isinstance(self.condition, str):
            raise TypeError("断点条件必须是字符串")

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Breakpoint:
        file_id = data.get("file_id", "")
        line = data.get("line", 0)
        statement_id = data.get("statement_id", "")
        enabled = data.get("enabled", True)
        condition = data.get("condition", "")
        hit_count = data.get("hit_count", 0)
        breakpoint_id = data.get("id", "")
        if not isinstance(file_id, str) or not isinstance(line, int) or isinstance(line, bool):
            raise TypeError("断点文件标识或行号无效")
        if not isinstance(statement_id, str) or not isinstance(enabled, bool) or not isinstance(condition, str):
            raise TypeError("断点属性无效")
        if not isinstance(hit_count, int) or isinstance(hit_count, bool) or not isinstance(breakpoint_id, str):
            raise TypeError("断点命中次数或标识无效")
        return cls(file_id=file_id, line=line, statement_id=statement_id, enabled=enabled,
                   condition=condition, hit_count=hit_count, id=breakpoint_id)


class BreakpointManager:
    """Project-independent breakpoint collection keyed by source file and line."""

    def __init__(self, breakpoints: Iterable[Breakpoint] = ()):
        self._items: dict[tuple[str, int], Breakpoint] = {}
        for item in breakpoints:
            if not isinstance(item, Breakpoint):
                continue
            self._items[(item.file_id, item.line)] = item

    def all(self) -> list[Breakpoint]:
        return sorted(self._items.values(), key=lambda item: (item.file_id, item.line))

    def for_file(self, file_id: str) -> list[Breakpoint]:
        return sorted((item for item in self._items.values() if item.file_id == file_id), key=lambda item: item.line)

    def get(self, file_id: str, line: int) -> Breakpoint | None:
        return self._items.get((file_id, line))

    def for_statement(self, file_id: str, statement_id: str) -> Breakpoint | None:
        return next((item for item in self._items.values()
                     if item.file_id == file_id and item.statement_id == statement_id), None)

    def toggle(self, file_id: str, line: int, statement_id: str = "") -> Breakpoint | None:
        if statement_id:
            existing = self.for_statement(file_id, statement_id)
            if existing is not None:
                self.remove(existing.file_id, existing.line)
                return None
        key = (file_id, line)
        if key in self._items:
            del self._items[key]
            return None
        breakpoint = Breakpoint(file_id, line, statement_id)
        self._items[key] = breakpoint
        return breakpoint

    def set_enabled(self, file_id: str, line: int, enabled: bool) -> Breakpoint:
        breakpoint = self._items.get((file_id, line))
        if breakpoint is None:
            raise KeyError("找不到断点")
        breakpoint.enabled = bool(enabled)
        return breakpoint

    def remove(self, file_id: str, line: int) -> bool:
        return self._items.pop((file_id, line), None) is not None

    def clear(self) -> None:
        self._items.clear()

    def bind_statement(self, file_id: str, line: int, statement_id: str) -> Breakpoint | None:
        breakpoint = self.get(file_id, line)
        if breakpoint is not None:
            breakpoint.statement_id = statement_id
        return breakpoint

    def to_list(self) -> list[dict[str, object]]:
        return [item.to_dict() for item in self.all()]

    @classmethod
    def from_list(cls, data: object) -> BreakpointManager:
        if not isinstance(data, list):
            return cls()
        items = []
        for item in data:
            if isinstance(item, dict):
                try:
                    items.append(Breakpoint.from_dict(item))
                except (TypeError, ValueError):
                    continue
        return cls(items)
