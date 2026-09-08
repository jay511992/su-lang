from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from model.ast import DataType
from model.data_types import type_choices, type_label
from state.subroutine_editor import SubroutineEditor


@dataclass(frozen=True)
class TableColumn:
    title: str
    field: str
    kind: str = "text"
    width: int = 140


TABLE_COLUMNS = {
    "declaration": (
        TableColumn("子程序名", "name", width=190),
        TableColumn("返回值类型", "return_type", "type"),
        TableColumn("公开", "is_public", "bool", 56),
        TableColumn("易包", "is_package", "bool", 56),
        TableColumn("备注", "remark", width=200),
    ),
    "parameters": (
        TableColumn("参数名", "name", width=190), TableColumn("类型", "type", "type"),
        TableColumn("参考", "is_by_ref", "bool", 56), TableColumn("可空", "is_nullable", "bool", 56),
        TableColumn("数组", "is_array", "bool", 56), TableColumn("备注", "remark", width=180),
    ),
    "variables": (
        TableColumn("变量名", "name", width=190), TableColumn("类型", "type", "type"),
        TableColumn("静态", "is_static", "bool", 56), TableColumn("数组", "is_array", "bool", 56),
        TableColumn("备注", "remark", width=200),
    ),
    "statements": (TableColumn("流程", "", "flow", 36), TableColumn("代码语句", "text", width=600)),
}


class StructureTableModel(QAbstractTableModel):
    changed = Signal()
    validation_failed = Signal(str)

    def __init__(self, commands: SubroutineEditor, section: str, parent=None):
        super().__init__(parent)
        self.commands = commands
        self.section = section
        self.columns = TABLE_COLUMNS[section]
        self._rows = self._read_rows()
        self.last_error = ""

    def _read_rows(self) -> list:
        routine = self.commands.snapshot()
        return [routine] if self.section == "declaration" else getattr(routine, self.section)

    def refresh(self) -> None:
        self.beginResetModel()
        self._rows = self._read_rows()
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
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
                text = node.text.strip()
                if text.startswith((".如果结束", ".计次循环尾", ".循环尾", ".判断结束")):
                    return "└"
                return {"if": "┌", "loop": "┌", "return": "↩", "break": "↪"}.get(node.kind, "│")
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor("#6a9955")
            return None
        value = getattr(node, column.field)
        if column.kind == "bool":
            if role == Qt.ItemDataRole.CheckStateRole:
                return Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
            if role == Qt.ItemDataRole.EditRole:
                return value
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole):
            return type_label(value) if isinstance(value, DataType) else value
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
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        kind = self.columns[index.column()].kind
        if kind == "bool":
            return flags | Qt.ItemFlag.ItemIsUserCheckable
        return flags if kind == "flow" else flags | Qt.ItemFlag.ItemIsEditable

    def fail(self, error: Exception) -> bool:
        self.last_error = str(error)
        self.validation_failed.emit(self.last_error)
        return False

    def setData(self, index, value: Any, role=Qt.ItemDataRole.EditRole) -> bool:
        if not index.isValid() or not 0 <= index.row() < self.rowCount():
            return False
        column = self.columns[index.column()]
        if column.kind == "flow" or role not in {Qt.ItemDataRole.EditRole, Qt.ItemDataRole.CheckStateRole}:
            return False
        if role == Qt.ItemDataRole.CheckStateRole:
            if column.kind != "bool":
                return False
            value = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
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
        return type_choices(self.commands.document.program, self.columns[column].field == "return_type")

    def insert_row(self, position: int | None = None) -> str | None:
        try:
            node_id = self.commands.insert_row(self.section, position)
        except (ValueError, KeyError) as error:
            self.fail(error)
            return None
        self.refresh()
        self.changed.emit()
        return node_id

    def delete_rows(self, rows: list[int]) -> bool:
        try:
            changed = self.commands.delete_rows(self.section, [self.node_id(row) for row in sorted(set(rows))])
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return changed

    def move_row(self, row: int, direction: int) -> bool:
        try:
            changed = self.commands.move_row(self.section, self.node_id(row), direction)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return changed

    def paste_cells(self, row: int, column: int, matrix: list[list[str]]) -> bool:
        if self.section == "statements":
            column = 0
        try:
            changed = self.commands.paste_cells(self.section, row, column, matrix)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            self.changed.emit()
        return True
