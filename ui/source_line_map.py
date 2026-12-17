"""源码行与编辑器物理行、视觉行之间的双向映射。

映射是编辑器的派生状态，不会改写 `.su` 源码。物理行始终保留，
折叠和表格模式的“隐藏”只改变显示策略，避免绘制层与输入层各自猜测行语义。
"""

from __future__ import annotations

import re
from copy import copy
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING

from modules.flow_commands import (
    FLOW_COMMAND_REGISTRY,
    is_flow_only_table_command,
)

if TYPE_CHECKING:
    from ui.flow_guides import FlowGuideLayout


class FlowDisplayMode(str, Enum):
    NORMAL = "normal"
    FLOW_ONLY = "flow_only"
    GHOST = "ghost"


class FlowEditPolicy(str, Enum):
    EDITABLE = "editable"
    STRUCTURAL = "structural"
    READ_ONLY = "readonly"


FLOW_ONLY_COMMANDS = FLOW_COMMAND_REGISTRY.flow_only_table_commands()
_FLOW_COMMAND_TOKEN = re.compile(r"^\s*\.?\s*([^\s（(]+)")


def is_flow_only_text(text: str) -> bool:
    """判断源码行是否属于表格模式只绘制流程线的结构节点。

    该判定用于流程布局尚未完成重建的短暂阶段，保证文本编辑层不会
    因读取到旧布局而重新显示“否则/如果结束”源码。
    """
    match = _FLOW_COMMAND_TOKEN.match(str(text))
    return bool(match and is_flow_only_table_command(match.group(1)))


@dataclass(frozen=True, slots=True)
class SourceLineRef:
    """一条源码行在编辑器中的派生位置和交互策略。"""

    file_id: str
    source_line: int
    physical_row: int
    visual_row: int | None = None
    statement_id: str = ""
    role: str = "body"
    command: str = ""
    display_mode: FlowDisplayMode = FlowDisplayMode.NORMAL
    edit_policy: FlowEditPolicy = FlowEditPolicy.EDITABLE
    paired_row: int | None = None
    hidden: bool = False


class SourceLineMap:
    """提供源码行、编辑器物理行和视觉行的双向查询。"""

    def __init__(self, refs: tuple[SourceLineRef, ...] = ()) -> None:
        self._refs = refs
        self._source_line_offset = 0
        self._by_source = {(item.file_id, item.source_line): item for item in refs}
        self._by_physical = {item.physical_row: item for item in refs}
        self._by_statement = {
            item.statement_id: item for item in refs if item.statement_id
        }
        # 表格可见编号只压缩永久隐藏的流程结构行。用户主动折叠的正文
        # 仍保留编号跨度，展开前后不会导致后续代码整体改号。
        self._display_rows: dict[int, int] = {}
        structural_hidden = 0
        for item in refs:
            self._display_rows[item.physical_row] = item.physical_row - structural_hidden
            if item.display_mode == FlowDisplayMode.FLOW_ONLY:
                structural_hidden += 1
        self._display_count = max(0, len(refs) - structural_hidden)

    @property
    def refs(self) -> tuple[SourceLineRef, ...]:
        if not self._source_line_offset:
            return self._refs
        return tuple(replace(item, source_line=item.source_line + self._source_line_offset) for item in self._refs)

    def shifted(self, offset: int) -> SourceLineMap:
        """上方代码增删只平移绝对行号，共用已有的行与语句索引。"""
        if not offset:
            return self
        shifted = copy(self)
        shifted._source_line_offset += offset
        return shifted

    def _shift_ref(self, ref: SourceLineRef | None) -> SourceLineRef | None:
        if ref is None or not self._source_line_offset:
            return ref
        return replace(ref, source_line=ref.source_line + self._source_line_offset)

    @classmethod
    def from_flow_layout(
        cls,
        lines: list[str],
        layout: FlowGuideLayout,
        *,
        file_id: str = "",
        first_source_line: int = 1,
        embedded: bool = False,
        hidden_rows: set[int] | None = None,
        statement_ids: dict[int, str] | None = None,
    ) -> SourceLineMap:
        """根据流程布局建立稳定的逐行映射。"""
        hidden_rows = hidden_rows or set()
        statement_ids = statement_ids or {}
        fold_starts: dict[int, int] = {}
        for start, end in layout.fold_ranges.items():
            fold_starts.setdefault(end, start)
        rows: list[SourceLineRef] = []
        visual_row = 0
        for physical_row, _text in enumerate(lines):
            row = layout.rows[physical_row] if physical_row < len(layout.rows) else None
            command = row.command if row is not None else ""
            role = row.role if row is not None else "body"
            structural = role in {"start", "branch", "tail"}
            # 表格模式只能隐藏已经由布局成功配对的分支和尾部。孤立的
            # “否则/如果结束”仍是需要用户修正的源码，必须保留文本、
            # 行号和编辑入口，不能只因为命令名称匹配就把它藏起来。
            flow_only = bool(
                embedded
                and row is not None
                and row.role in {"branch", "tail"}
                and row.lane >= 0
                and is_flow_only_table_command(command)
            )
            hidden = physical_row in hidden_rows or flow_only
            display_mode = FlowDisplayMode.FLOW_ONLY if flow_only else FlowDisplayMode.NORMAL
            paired_row = None
            if row is not None and row.role == "start":
                paired_row = layout.fold_ranges.get(physical_row)
            elif row is not None and row.role == "tail":
                paired_row = fold_starts.get(physical_row)
            rows.append(
                SourceLineRef(
                    file_id=file_id,
                    source_line=first_source_line + physical_row,
                    physical_row=physical_row,
                    visual_row=None if hidden else visual_row,
                    statement_id=statement_ids.get(physical_row, ""),
                    role=role,
                    command=command,
                    display_mode=display_mode,
                    edit_policy=(
                        FlowEditPolicy.STRUCTURAL if structural and embedded
                        else FlowEditPolicy.EDITABLE
                    ),
                    paired_row=paired_row,
                    hidden=hidden,
                )
            )
            if not hidden:
                visual_row += 1
        return cls(tuple(rows))

    def source_to_editor(self, file_id: str, source_line: int) -> SourceLineRef | None:
        """将源码文件行映射到编辑器行。"""
        return self._shift_ref(self._by_source.get((file_id, int(source_line) - self._source_line_offset)))

    def editor_to_source(self, physical_row: int) -> SourceLineRef | None:
        """将编辑器物理行映射回源码行。"""
        return self._shift_ref(self._by_physical.get(int(physical_row)))

    def statement_to_editor(self, statement_id: str) -> SourceLineRef | None:
        """按稳定语句 ID 查询编辑器位置。"""
        return self._shift_ref(self._by_statement.get(statement_id))

    def visible_row(self, physical_row: int) -> int | None:
        ref = self._by_physical.get(int(physical_row))
        return ref.visual_row if ref else None

    def display_row(self, physical_row: int) -> int | None:
        """返回排除永久隐藏结构行后的稳定显示行序号。"""
        return self._display_rows.get(int(physical_row))

    def display_count(self) -> int:
        """返回永久隐藏结构行不占号时的正文行数。"""
        return self._display_count
