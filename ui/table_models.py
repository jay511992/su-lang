from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from model.ast import Assembly, DataType, TypeDefinition
from model.data_types import type_choices, type_label
from model.declarations import is_blank_name
from model.e_language_colors import settings_for_e_language_table
from model.editor_settings import EditorSettings
from model.identifiers import is_identifier
from model.resources import RESOURCE_KINDS
from modules.flow_commands import is_flow_tail
from modules.syntax_registry import SyntaxRegistry
from state.structure_editor import SECTION_FIELDS, StructureEditor
from storage.source_identity import visible_value
from ui import themes

# 作为 rowCount/columnCount 的默认父索引，避免在函数默认参数中重复构造。
_INVALID_INDEX = QModelIndex()
_NAME_LABELS = {
    "assembly": "程序集",
    "assembly_variables": "程序集变量",
    "global_variables": "全局变量",
    "declaration": "子程序",
    "parameters": "参数",
    "variables": "局部变量",
    "type_definitions": "数据类型",
    "members": "成员",
    "constants": "常量",
    "resources": "资源",
    "dll_commands": "DLL命令",
    "dll_parameters": "参数",
}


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
        TableColumn("类型名称", "name", width=180),
        TableColumn("公开", "is_public", "bool", 44),
        TableColumn("备注", "remark", width=180),
    ),
    "members": (
        TableColumn("成员名", "name", width=180), TableColumn("类型", "type", "type"),
        TableColumn("数组", "is_array", "bool", 44),
        TableColumn("备注", "remark", width=180),
    ),
    "constants": (
        TableColumn("常量名", "name", width=180),
        TableColumn("值", "value", width=260),
        TableColumn("公开", "is_public", "bool", 44),
        TableColumn("备注", "remark", width=180),
    ),
    "statements": (TableColumn("流程", "", "flow", 36), TableColumn("代码语句", "text", width=600)),
}

TABLE_COLUMNS["global_variables"] = TABLE_COLUMNS["variables"]
TABLE_COLUMNS["assembly_variables"] = TABLE_COLUMNS["variables"]
TABLE_COLUMNS["resources"] = (
    TableColumn("名称", "name", width=180),
    TableColumn("类型", "kind", "resource_kind", 110),
    TableColumn("资源 ID", "resource_id", width=110),
    TableColumn("文件", "path", "readonly", 240),
    TableColumn("公开", "is_public", "bool", 44),
    TableColumn("备注", "remark", width=180),
)
TABLE_COLUMNS["dll_commands"] = (
    TableColumn("DLL命令名", "name", width=150),
    TableColumn("返回值类型", "return_type", "type"),
    TableColumn("DLL库文件名", "library", width=150),
    TableColumn("DLL库中对应命令名", "function", width=160),
    TableColumn("公开", "is_public", "bool", 44),
    TableColumn("备注", "remark", width=150),
)
TABLE_COLUMNS["dll_parameters"] = (
    TableColumn("参数名", "name", width=150), TableColumn("类型", "type", "type"),
    TableColumn("传址", "by_ref", "bool", 44), TableColumn("数组", "is_array", "bool", 44),
    TableColumn("备注", "remark", width=150),
)


class StructureTableModel(QAbstractTableModel):
    changed = Signal()
    validation_failed = Signal(str)

    def __init__(
        self,
        commands: StructureEditor,
        section: str,
        parent=None,
        syntax_registry: SyntaxRegistry | None = None,
        *,
        read_only: bool = False,
    ):
        super().__init__(parent)
        self.commands = commands
        self.section = section
        self.columns = TABLE_COLUMNS[section]
        self.syntax_registry = syntax_registry
        self.read_only = read_only
        self._rows = self._read_rows()
        scope = self._read_scope() if section in {"assembly", "assembly_variables"} else None
        if isinstance(scope, Assembly) and section == "assembly" and scope.is_class:
            self.columns = (
                TableColumn("类名", "name", width=self.columns[0].width),
                TableColumn("基类", "base_class", width=180),
                *self.columns[2:],
            )
        elif isinstance(scope, Assembly) and scope.is_class and section == "assembly_variables":
            self.columns = (TableColumn("类成员", "name", width=self.columns[0].width),
                            *self.columns[1:])
        self.before_edit = lambda: True
        self.last_error = ""
        self.navigation_changed = True
        self._editor_settings: EditorSettings | None = None

    def apply_editor_settings(self, settings: EditorSettings) -> EditorSettings:
        """同步表头与单元格语义色，不再回退到应用主题的固定语法色。"""
        self._editor_settings = settings_for_e_language_table(settings, self.section)
        if self._rows and self.columns:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, len(self.columns) - 1),
                [Qt.ItemDataRole.ForegroundRole],
            )
        if self.columns:
            self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(self.columns) - 1)
        return self._editor_settings

    def _name_color(self) -> str:
        settings = self._editor_settings
        if settings is None:
            return themes.current_palette().keyword_color
        if self.section == "assembly_variables":
            scope = self.commands.snapshot()
            if isinstance(scope, Assembly) and not scope.is_class:
                return settings.assembly_color
        field = {
            "assembly": "assembly_color",
            "declaration": "function_color",
            "parameters": "parameter_color",
            "variables": "local_variable_color",
            "global_variables": "global_variable_color",
            "assembly_variables": "member_variable_color",
            "type_definitions": "user_type_color",
            "members": "member_variable_color",
            "constants": "constant_color",
            "resources": "constant_color",
            "dll_commands": "function_color",
            "dll_parameters": "parameter_color",
        }.get(self.section, "table_foreground")
        return str(getattr(settings, field))

    def _type_color(self, value: object = None) -> str:
        settings = self._editor_settings
        if settings is None:
            return themes.current_palette().type_color
        if isinstance(value, DataType) and value.is_custom:
            return settings.user_type_color
        return settings.builtin_type_color

    def _comment_color(self) -> str:
        return (
            self._editor_settings.comment_color
            if self._editor_settings is not None else themes.current_palette().comment_color
        )

    def _read_scope(self):
        # 表格模型只读文档当前对象；这里不需要为每个表格深拷贝整棵
        # 子程序。编辑提交后文档会替换对象，调用 refresh() 时重新取值即可。
        # 大型项目每个函数有三个声明表，逐表 snapshot 会把初始化成本
        # 放大为 O(函数数 * AST 大小)。声明文件在尚未关联程序集时仍
        # 保留 snapshot 的合成程序集行为，避免读取阶段修改项目。
        document = getattr(self.commands, "document", None)
        # 测试/扩展中的轻量命令适配器可能只提供 snapshot()；保留该
        # 兼容路径，同时让正式编辑器使用当前 AST 避免深拷贝。
        if document is None:
            return self.commands.snapshot()
        program = document.program
        if hasattr(self.commands, "_existing_scope"):
            routine = self.commands._existing_scope(program)
            return self.commands.snapshot() if routine is None else routine
        return self.commands._scope(program)

    def _read_rows(self) -> list:
        routine = self._read_scope()
        # 工程常量表需要排除模块常量，过滤逻辑放在编辑命令里，
        # 模型统一走同一条读取路径，避免只读页面和编辑表格看到不同行。
        if hasattr(self.commands, "_rows"):
            return self.commands._rows(routine, self.section)
        return self._rows_from_scope(routine)

    def _rows_from_scope(self, routine):
        if self.section in {"assembly", "declaration"}:
            return [routine]
        if self.section == "type_definitions" and isinstance(routine, TypeDefinition):
            return [routine]
        if self.section == "type_definitions" and isinstance(routine, Assembly):
            return routine.type_definitions
        return getattr(routine, self.section)

    def refresh(self, rows: list | None = None) -> None:
        rows = self._read_rows() if rows is None else rows
        if rows == self._rows:
            self._rows = rows
            return
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def refresh_after_insert(self, position: int, node_id: str) -> bool:
        """单行插入使用 Qt 增量通知，避免重算整张表的每一列。"""
        rows = self._read_rows()
        if (
            len(rows) == len(self._rows) + 1
            and 0 <= position < len(rows)
            and rows[position].id == node_id
        ):
            self.beginInsertRows(_INVALID_INDEX, position, position)
            self._rows = rows
            self.endInsertRows()
            return True
        self.refresh(rows)
        return False

    def rowCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def node_id(self, row: int) -> str:
        return self._rows[row].id

    def column_for_index(self, index) -> TableColumn:
        """普通表格列固定；混合行模型可覆写为逐行列定义。"""
        return self.columns[index.column()]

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
                return QColor(self._comment_color())
            return None
        if column.kind == "reserved":
            return None
        value = getattr(node, column.field)
        if column.kind == "resource_kind":
            if role == Qt.ItemDataRole.EditRole:
                return str(value)
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
                return RESOURCE_KINDS.get(str(value), str(value))
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor(self._type_color(value))
            return None
        if column.kind == "readonly":
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.ToolTipRole):
                return visible_value(value)
            return None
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
                return QColor(self._type_color(value))
            if column.field == "remark":
                return QColor(self._comment_color())
            if column.field == "name":
                return QColor(self._name_color())
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and self._editor_settings is not None:
            if role == Qt.ItemDataRole.ForegroundRole:
                return QColor(self._editor_settings.table_header_foreground)
            if role == Qt.ItemDataRole.BackgroundRole:
                return QColor(self._editor_settings.table_header_background)
        if role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section].title if orientation == Qt.Orientation.Horizontal else str(section + 1)
        if role == Qt.ItemDataRole.TextAlignmentRole and orientation == Qt.Orientation.Horizontal and self.columns[section].kind == "bool":
            return Qt.AlignmentFlag.AlignCenter
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if self.read_only:
            return flags
        kind = self.columns[index.column()].kind
        if kind == "bool":
            return flags | Qt.ItemFlag.ItemIsUserCheckable
        return flags if kind in {"flow", "reserved", "readonly"} else flags | Qt.ItemFlag.ItemIsEditable

    def fail(self, error: Exception) -> bool:
        self.last_error = str(error)
        self.validation_failed.emit(self.last_error)
        return False

    def _validate_name_input(self, value: Any) -> bool:
        """在提交前快速校验声明名称，避免非法输入触发整项目校验。"""
        if not isinstance(value, str):
            return self.fail(ValueError("名称必须是文本"))
        name = value
        label = _NAME_LABELS.get(self.section, "声明")
        if self.section == "assembly_variables":
            scope = self._read_scope()
            if isinstance(scope, Assembly) and scope.is_class:
                label = "类成员"
        if is_blank_name(name):
            return True
        if not is_identifier(name):
            return self.fail(ValueError(f"{label}名称不符合标识符规则：{name}"))
        return True

    def setData(self, index, value: Any, role=Qt.ItemDataRole.EditRole) -> bool:
        if self.read_only or not index.isValid() or not 0 <= index.row() < self.rowCount():
            return False
        column = self.columns[index.column()]
        if column.kind in {"flow", "reserved"} or role not in {Qt.ItemDataRole.EditRole, Qt.ItemDataRole.CheckStateRole}:
            return False
        if role == Qt.ItemDataRole.CheckStateRole:
            if column.kind != "bool":
                return False
            value = value == Qt.CheckState.Checked or value == Qt.CheckState.Checked.value
        # 旧声明只点击后离开时不重新提交，允许用户导航到其他错误逐个修正。
        if role == Qt.ItemDataRole.EditRole and value == index.data(Qt.ItemDataRole.EditRole):
            return True
        if (
            column.field == "name" and role == Qt.ItemDataRole.EditRole
            and not self._validate_name_input(value)
        ):
            return False
        if not self.before_edit():
            return False
        try:
            changed = self.commands.update_field(self.section, self.node_id(index.row()), column.field, value)
        except (ValueError, KeyError) as error:
            return self.fail(error)
        self.last_error = ""
        self._rows = self._read_rows()
        self.dataChanged.emit(index, index)
        if changed:
            # 只刷新树中可见文字和悬停提示会用到的字段。
            navigation_fields = {
                "resources": {"kind", "resource_id", "path"},
                "global_variables": {"type", "remark", "is_array"},
                "type_definitions": {"remark"},
            }.get(self.section)
            self.navigation_changed = column.field == "name" or (
                navigation_fields is not None and column.field in navigation_fields
            )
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

    def available_resource_kinds(self) -> list[tuple[str, str]]:
        return list(RESOURCE_KINDS.items())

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
        self.refresh_after_insert(position if position is not None else len(self._rows), node_id)
        self.navigation_changed = not blank_name
        self.changed.emit()
        return node_id

    def update_name_and_insert(
        self,
        row: int,
        name: str,
        target_section: str,
        position: int,
    ) -> str | None:
        """名称回车只发出一次结构变更，避免两次完整项目事务。"""
        if not 0 <= row < self.rowCount() or not self._validate_name_input(name):
            return None
        if not self.before_edit():
            return None
        old_name = self.data(self.index(row, 0), Qt.ItemDataRole.EditRole)
        try:
            node_id = self.commands.update_name_and_insert(
                self.section, self.node_id(row), name, target_section, position
            )
        except (ValueError, TypeError, KeyError) as error:
            self.fail(error)
            return None
        self.last_error = ""
        if target_section == self.section:
            if self.refresh_after_insert(position, node_id):
                updated_row = row + int(position <= row)
                self.dataChanged.emit(self.index(updated_row, 0), self.index(updated_row, 0))
        else:
            self._rows = self._read_rows()
            self.dataChanged.emit(self.index(row, 0), self.index(row, 0))
        self.navigation_changed = (
            name.strip() != str(old_name).strip()
            or (target_section == "members" and not is_blank_name(name))
        )
        self.changed.emit()
        return node_id

    def delete_rows(self, rows: list[int], *, notify_changed: bool = True) -> bool:
        if not self.before_edit():
            return False
        try:
            changed = self.commands.delete_rows(self.section, [self.node_id(row) for row in sorted(set(rows))])
        except (ValueError, KeyError) as error:
            return self.fail(error)
        if changed:
            self.refresh()
            # 视图必须收到 modelReset 才能更新行几何；批量删除时只需
            # 合并页面级 changed 通知，不能屏蔽整个模型的 Qt 信号。
            if notify_changed:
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
