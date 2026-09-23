from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from model.ast import Assembly, DataType, TypeDefinition
from model.data_types import type_choices, type_label
from modules.flow_commands import is_flow_tail
from modules.syntax_registry import SyntaxRegistry
from state.structure_editor import SECTION_FIELDS, StructureEditor
from storage.source_identity import visible_value

# 作为 rowCount/columnCount 的默认父索引，避免在函数默认参数中重复构造。
_INVALID_INDEX = QModelIndex()


@dataclass(frozen=True)
class TableColumn:
    title: str
    field: str
    kind: str = "text"
    width: int = 116


TABLE_COLUMNS = {
    "assembly": (
        TableColumn("程序集名", "name", width=210),
        TableColumn("保留", "", "reserved", 48), TableColumn("保留", "", "reserved", 48),
        TableColumn("备注", "remark", width=140),
    ),
    "declaration": (
        TableColumn("子程序名", "name", width=180),
        TableColumn("返回值类型", "return_type", "type"),
        TableColumn("公开", "is_public", "bool", 44),
        TableColumn("备注", "remark", width=150),
    ),
    "parameters": (
        TableColumn("参数名", "name", width=180), TableColumn("类型", "type", "type"),
        TableColumn("参考", "is_by_ref", "bool", 44), TableColumn("可空", "is_nullable", "bool", 44),
        TableColumn("数组", "is_array", "bool", 44), TableColumn("备注", "remark", width=180),
    ),
    "variables": (
        TableColumn("变量名", "name", width=180), TableColumn("类型", "type", "type"),
        TableColumn("静态", "is_static", "bool", 44), TableColumn("数组", "is_array", "bool", 44),
        TableColumn("备注", "remark", width=150),
    ),
    "type_definitions": (
        TableColumn("数据类型名", "name", width=180),
        TableColumn("类型", "kind", width=100),
        TableColumn("备注", "remark", width=180),
    ),
    "members": (
        TableColumn("成员名", "name", width=180), TableColumn("类型", "type", "type"),
        TableColumn("静态", "is_static", "bool", 44), TableColumn("数组", "is_array", "bool", 44),
        TableColumn("备注", "remark", width=180),
    ),
    "statements": (TableColumn("流程", "", "flow", 36), TableColumn("代码语句", "text", width=600)),
}

TABLE_COLUMNS["global_variables"] = TABLE_COLUMNS["variables"]


class StructureTableModel(QAbstractTableModel):
    changed = Signal()
    validation_failed = Signal(str)

    def __init__(
        self,
        commands: StructureEditor,
        section: str,
        parent=None,
        syntax_registry: SyntaxRegistry | None = None,
    ):
        super().__init__(parent)
        self.commands = commands
        self.section = section
        self.columns = TABLE_COLUMNS[section]
        self.syntax_registry = syntax_registry
        self._rows = self._read_rows()
        self.before_edit = lambda: True
        self.last_error = ""

    def _read_rows(self) -> list:
        routine = self.commands.snapshot()
        if self.section in {"assembly", "declaration"}:
            return [routine]
        if self.section == "type_definitions" and isinstance(routine, TypeDefinition):
            return [routine]
        if self.section == "type_definitions" and isinstance(routine, Assembly):
            return routine.type_definitions
        return getattr(routine, self.section)

    def refresh(self) -> None:
        rows = self._read_rows()
        if rows == self._rows:
            return
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def rowCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def node_id(self, row: int) -> str:
        return self._rows[row].id

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        column = self.columns[index.column()]
        node = self._rows[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return node.id
        if column.kind == "flow":
            if role == Qt.ItemDataRole.DisplayRole:
                # 提取完整标识符再查询语义，避免把“判断结束1”等变量当作尾节点。
                match = re.match(r"^\s*\.?\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)", node.text)
                if match and is_flow_tail(match.group(1)):
                    return "└"
                return {"if": "┌", "loop": "┌", "return": "↩", "break": "↪"}.get(node.kind, "│")
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor("#6a9955")
            return None
        if column.kind == "reserved":
            return None
        value = getattr(node, column.field)
        if column.kind == "bool":
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
            if role == Qt.ItemDataRole.CheckStateRole:
                return Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
            if role == Qt.ItemDataRole.EditRole:
                return value
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole):
            if isinstance(value, DataType):
                return visible_value(type_label(value))
            return visible_value(value)
        if role == Qt.ItemDataRole.ForegroundRole:
            if column.kind == "type":
                return QColor("#4ec9b0")
            if column.field == "remark":
                return QColor("#6a9955")
            if column.field == "name":
                return QColor("#dcdcaa")
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section].title if orientation == Qt.Orientation.Horizontal else str(section + 1)
        if role == Qt.ItemDataRole.TextAlignmentRole and orientation == Qt.Orientation.Horizontal and self.columns[section].kind == "bool":
            return Qt.AlignmentFlag.AlignCenter
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        kind = self.columns[index.column()].kind
        if kind == "bool":
            return flags | Qt.ItemFlag.ItemIsUserCheckable
        return flags if kind in {"flow", "reserved"} else flags | Qt.ItemFlag.ItemIsEditable

    def fail(self, error: Exception) -> bool:
        self.last_error = str(error)
        self.validation_failed.emit(self.last_error)
        return False

    def setData(self, index, value: Any, role=Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or not 0 <= index.row() < self.rowCount():
            return False
        column = self.columns[index.column()]
        if column.kind in {"flow", "reserved"} or role not in {Qt.ItemDataRole.EditRole, Qt.ItemDataRole.CheckStateRole}:
            return False
        if role == Qt.ItemDataRole.CheckStateRole:
            if column.kind != "bool":
                return False
            value = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
        if not self.before_edit():
            return False
        try:
            changed = self.commands.update_field(self.section, self.node_id(index.row()), column.field, value)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        self.last_error = ""
        self._rows = self._read_rows()
        self.dataChanged.emit(self.index(index.row(), 0), self.index(index.row(), self.columnCount() - 1))
        if changed:
            self.changed.emit()
        return True

    def available_types(self, column: int) -> list[str]:
        names = type_choices(
            self.commands.document.program,
            self.columns[column].field == "return_type",
        )
        if self.syntax_registry is not None:
            names.extend(self.syntax_registry.primary_names("library_type"))
        return list(dict.fromkeys(names))

    def insert_row(
        self,
        position: int | None = None,
        *,
        blank_name: bool = False,
    ) -> str | None:
        if not self.before_edit():
            return None
        try:
            node_id = self.commands.insert_row(
                self.section,
                position,
                blank_name=blank_name,
            )
        except (ValueError, KeyError) as error:
            self.fail(error)
            return None
        self.refresh()
        self.changed.emit()
        return node_id

    def delete_rows(self, rows: list[int]) -> bool:
        if not self.before_edit():
            return False
        try:
            changed = self.commands.delete_rows(self.section, [self.node_id(row) for row in sorted(set(rows))])
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return changed

    def serialize_rows(self, rows: list[int]) -> str:
        """把所选整行按模型顺序导出为易源码。"""
        selected = sorted({row for row in rows if 0 <= row < self.rowCount()})
        if not selected:
            return ""
        return self.commands.serialize_rows(
            self.section,
            [self.node_id(row) for row in selected],
        )

    def move_row(self, row: int, direction: int) -> bool:
        if not self.before_edit():
            return False
        try:
            changed = self.commands.move_row(self.section, self.node_id(row), direction)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return changed

    def move_rows(self, rows: list[int], direction: int) -> bool:
        if not self.before_edit():
            return False
        selected = sorted({row for row in rows if 0 <= row < self.rowCount()})
        if not selected:
            return False
        try:
            changed = self.commands.move_rows(
                self.section,
                [self.node_id(row) for row in selected],
                direction,
            )
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return changed

    def paste_source_rows(self, row: int, source: str) -> list[str]:
        """把易源码作为结构行插入，并返回最终选中的稳定 ID。"""
        if not self.before_edit():
            return []
        try:
            node_ids = self.commands.paste_source_rows(self.section, row, source)
        except (ValueError, KeyError) as error:
            self.fail(error)
            return []
        if node_ids:
            self.refresh()
            self.changed.emit()
        return node_ids

    def paste_cells(self, row: int, column: int, matrix: list[list[str]]) -> bool:
        fields = SECTION_FIELDS[self.section]
        if not matrix or not 0 <= column < len(self.columns):
            return self.fail(ValueError("粘贴位置或内容无效"))
        if self.columns[column].field not in fields:
            return self.fail(ValueError("保留列不能粘贴"))
        if self.section == "assembly" and len(matrix[0]) > 1:
            return self.fail(ValueError("程序集表请逐个粘贴名称或备注，保留列不可写"))
        column = fields.index(self.columns[column].field)
        if not self.before_edit():
            return False
        try:
            changed = self.commands.paste_cells(self.section, row, column, matrix)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return True
