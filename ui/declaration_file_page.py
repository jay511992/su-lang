from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, DeclarationFileEditor, TypeDefinitionEditor
from ui.table_code_page import TableCodePage
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView

TYPE_DEFINITION_BLOCK_SPACING = 8


class DeclarationFilePage(TableCodePage):
    """全局变量和数据类型文件的表格、易源码与 C++ 源码页。"""

    def __init__(
        self,
        document: ProjectDocument,
        code_file_id: str,
        parent=None,
        syntax_registry: SyntaxRegistry | None = None,
        editor_settings: EditorSettings | None = None,
        defer_source_load: bool = False,
    ):
        code_file = document.get_code_file(code_file_id)
        if code_file.file_kind not in {"globals", "types"}:
            raise ValueError("声明布局只支持全局变量或数据类型文件")
        super().__init__(
            document, code_file_id, parent,
            syntax_registry=syntax_registry, editor_settings=editor_settings,
            defer_source_load=defer_source_load,
        )
        self.code_file = code_file
        self.content = QWidget()
        self._register_context_menu_widget(self.content)
        # 声明表格的行数和列宽都可能超过编辑区；外层滚动区负责承载
        # 全局变量与数据类型页面，避免内容高度把整个主窗口顶出屏幕。
        self.content.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 8, 24, 24)
        # 类型声明表和成员表在块内相接；不同数据类型块之间保留与函数块
        # 一致的窗口间隔，便于区分相邻声明。
        self.content_layout.setSpacing(TYPE_DEFINITION_BLOCK_SPACING)
        self.content_scroll = QScrollArea()
        self.content_scroll.setObjectName("DeclarationContentScrollArea")
        self.content_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.content_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.content_scroll.setWidget(self.content)
        self._install_content(self.content_scroll)
        self.tables: list[StructureTableView] = []
        self._active_table: StructureTableView | None = None
        self._table_locations: dict[StructureTableView, tuple[str, str]] = {}
        self._table_layout_key: tuple | None = None
        self._synchronizing_type_table_widths = False
        self._document_change_timer = QTimer(self)
        self._document_change_timer.setSingleShot(True)
        self._document_change_timer.timeout.connect(self._flush_document_change)
        self.refresh_from_document()
        self._register_context_menu_descendants(self)

    def build_context_menu(
        self, position: QPoint, source: QWidget | None = None
    ) -> QMenu | None:
        """构建声明页空白区域的精简菜单。"""
        table = source
        while table is not None and not isinstance(table, StructureTableView):
            table = table.parentWidget()
        table = table or self.active_table() or (self.tables[0] if self.tables else None)
        if table is None:
            return None
        local = table.viewport().mapFromGlobal(position)
        return table.build_context_menu(local)

    def clear_table_selection(self) -> None:
        """打开声明文件根节点时不自动选中第一张表格的行。"""
        for table in self.tables:
            table.selectionModel().clearSelection()
            table.setCurrentIndex(table.model().index(-1, -1))
        self._active_table = None

    @property
    def has_pending(self) -> bool:
        return any(table.cell_delegate.pending for table in self.tables)

    def sync(self, *, validate: bool = True) -> None:
        """提交所有活动单元格；结构校验由表格命令执行。"""
        del validate
        for table in self.tables:
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的声明编辑")

    def _shutdown_table_content(self) -> None:
        self._document_change_timer.stop()
        for table in self.tables:
            table.cell_delegate.cancel()

    def _clear_tables(self) -> None:
        for table in self.tables:
            table.cell_delegate.cancel()
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self.tables.clear()
        self._active_table = None
        self._table_locations.clear()

    def _refresh_table_content(self) -> None:
        """优先刷新已有表格，仅在声明块增删时重建布局并恢复活动编辑。"""
        self.code_file = self.document.get_code_file(self.code_file_id)
        assembly_ids = set(self.code_file.assembly_ids)
        layout_key = tuple(
            (assembly.id, tuple(
                (item.id, bool(item.members)) for item in assembly.type_definitions
            )
             if self.file_kind == "types" else ())
            for assembly in self.document.program.assemblies if assembly.id in assembly_ids
        )
        if layout_key == self._table_layout_key:
            # 回车新增和单元格提交都会通知主窗口刷新，不能销毁刚获得焦点的编辑框。
            for table in self.tables:
                table.refresh_from_document()
            self._synchronize_type_table_widths()
            return
        active = self.active_table()
        location = self._table_locations.get(active) if active is not None else None
        section = active.model().section if active is not None else ""
        current_node_id = (
            active.model().node_id(active.currentIndex().row())
            if active is not None and active.currentIndex().isValid()
            else ""
        )
        selected_node_ids = (
            [
                active.model().node_id(row)
                for row in active.selected_rows()
                if 0 <= row < active.model().rowCount()
            ]
            if active is not None
            else []
        )
        current_column = (
            active.currentIndex().column()
            if active is not None and active.currentIndex().isValid()
            else None
        )
        editing = None
        if active is not None and active.cell_delegate.active_editor is not None:
            line = active.cell_delegate._line_editor(active.cell_delegate.active_editor)
            if QApplication.focusWidget() is line or active.cell_delegate.active_editor.hasFocus():
                editing = (line.text(), line.cursorPosition(), line.selectionStart(), line.selectionLength())
        self._clear_tables()
        has_assembly = False
        for assembly in self.document.program.assemblies:
            if assembly.id not in assembly_ids:
                continue
            has_assembly = True
            if self.code_file.file_kind == "globals":
                self._add_table(
                    AssemblyEditor(self.document, assembly.id),
                    "global_variables",
                    assembly.id,
                )
                continue
            if not assembly.type_definitions:
                self._add_table(
                    AssemblyEditor(self.document, assembly.id),
                    "type_definitions",
                    assembly.id,
                )
                continue
            for definition in assembly.type_definitions:
                self._add_type_definition_block(
                    assembly.id, definition.id, has_members=bool(definition.members)
                )
        if not has_assembly:
            self._add_table(
                DeclarationFileEditor(self.document, self.code_file_id),
                "global_variables" if self.code_file.file_kind == "globals" else "type_definitions",
                "",
            )
        self.content_layout.addStretch(1)
        self._synchronize_type_table_widths()
        if location is not None:
            self._active_table = next((
                item for item in self.tables
                if self._table_locations.get(item) == location and item.model().section == section
            ), None)
        anchors = set(selected_node_ids)
        if current_node_id:
            anchors.add(current_node_id)
        if anchors and (
            self._active_table is None
            or not any(
                self._active_table.model().node_id(row) in anchors
                for row in range(self._active_table.model().rowCount())
            )
        ):
            self._active_table = next((
                item for item in self.tables
                if item.model().section == section
                and any(
                    item.model().node_id(row) in anchors
                    for row in range(item.model().rowCount())
                )
            ), self._active_table)
        if self._active_table is not None and (selected_node_ids or current_node_id):
            self._active_table.select_node_ids(
                selected_node_ids,
                current_column,
                current_node_id=current_node_id,
            )
        self._table_layout_key = layout_key
        if editing is not None and self._active_table is not None:
            table = self._active_table
            if table.edit_from_end(table.currentIndex()) and table.cell_delegate.active_editor is not None:
                line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
                text, cursor, selection_start, selection_length = editing
                line.setText(text)
                line.setCursorPosition(cursor)
                if selection_start >= 0:
                    line.setSelection(selection_start, selection_length)
        self._register_context_menu_descendants(self)

    def _synchronize_type_table_widths(self) -> None:
        """让每个数据类型块的声明表和成员表共享同一宽度。"""
        if self._synchronizing_type_table_widths:
            return
        self._synchronizing_type_table_widths = True
        try:
            self._synchronize_type_table_widths_impl()
        finally:
            self._synchronizing_type_table_widths = False

    def _synchronize_type_table_widths_impl(self) -> None:
        blocks: dict[QWidget, list[StructureTableView]] = {}
        for table in self.tables:
            if table.model().section in {"type_definitions", "members"}:
                blocks.setdefault(table.parentWidget(), []).append(table)
        for tables in blocks.values():
            width = max((table.width() for table in tables), default=0)
            for table in tables:
                table.set_uniform_width(width)

    def _add_type_definition_block(
        self,
        assembly_id: str,
        definition_id: str,
        *,
        has_members: bool,
    ) -> None:
        """按函数声明块的方式连续显示数据类型声明及其成员。"""
        block = QWidget(self.content)
        block.setObjectName("TypeDefinitionBlock")
        block_layout = QVBoxLayout(block)
        block_layout.setContentsMargins(0, 0, 0, 0)
        # 类型声明表和成员表纵向相接，避免中间出现额外空白。
        block_layout.setSpacing(0)
        commands = TypeDefinitionEditor(self.document, definition_id)
        declaration = self._add_table(
            commands,
            "type_definitions",
            assembly_id,
            parent=block,
            target_layout=block_layout,
        )
        declaration.set_context_delete_callback(
            lambda node_ids, target_assembly=assembly_id:
            self._delete_type_definitions(target_assembly, node_ids)
        )
        declaration.set_enter_add_callback(
            lambda _target, _row, target_definition=definition_id:
            self._add_member_for_type(target_definition, blank_name=True)
        )
        # 没有成员时不创建成员表，连同表头一起隐藏；首次新增成员后，
        # layout_key 会变化并重建该类型块，成员表再正常显示。
        if has_members:
            self._add_table(
                commands,
                "members",
                assembly_id,
                parent=block,
                target_layout=block_layout,
            )
            # 类型名称表与成员表相接时只保留成员表顶边，避免两条边线
            # 在同一接缝处叠加成粗线；成员表底边仍保持完整。
            declaration.set_outer_border_sides(bottom=False)
        self.content_layout.addWidget(block, 0, Qt.AlignmentFlag.AlignLeft)

    def _add_table(
        self,
        commands,
        section: str,
        assembly_id: str,
        *,
        parent: QWidget | None = None,
        target_layout: QVBoxLayout | None = None,
    ) -> StructureTableView:
        table = StructureTableView(
            StructureTableModel(
                commands,
                section,
                syntax_registry=self.syntax_registry,
            ),
            parent or self.content,
            self.syntax_registry,
        )
        table.set_context_menu_registrar(self._register_context_menu_widget)
        if self.editor_settings is not None:
            table.apply_editor_settings(self.editor_settings)
        table.model().changed.connect(self._changed)
        table.model().validation_failed.connect(self.show_error)
        table.draft_changed.connect(self._table_draft_changed)
        table.position_changed.connect(self.cursor_changed)
        table.focused.connect(self._set_active_table)
        table.clicked.connect(lambda _index, target=table: self._set_active_table(target))
        table.set_context_add_callback(
            lambda target=table, target_section=section:
            self._add_from_context_menu(target, target_section),
            handles_row_insertion=(
                section == "type_definitions"
                and isinstance(commands, TypeDefinitionEditor)
            ),
        )
        table.selectionModel().currentChanged.connect(
            lambda index, _previous, target=table: self._selection_changed(target, index)
        )
        if target_layout is None:
            self.content_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            target_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        self.tables.append(table)
        if section in {"type_definitions", "members"}:
            table.dimensions_changed.connect(self._synchronize_type_table_widths)
        self._table_locations[table] = (assembly_id, commands.node_id)
        self._register_context_menu_widget(table.parentWidget())
        return table

    def _delete_type_definitions(
        self,
        assembly_id: str,
        node_ids: list[str],
    ) -> None:
        """删除完整数据类型块，避免声明行与成员表残留。"""
        if not node_ids:
            return
        if not AssemblyEditor(self.document, assembly_id).delete_rows(
            "type_definitions", node_ids
        ):
            return
        self.refresh_from_document()
        # 删除多个类型后，活动表可能已被重建；清除旧表选区，避免
        # Qt 继续把已销毁行当成当前选择并影响下一次删除。
        self.clear_table_selection()
        self.document_changed.emit()

    def _add_from_context_menu(
        self, table: StructureTableView, section: str
    ) -> None:
        """按右键所在行的下一项新增，避免沿用其他表格的活动状态。"""
        self._set_active_table(table)
        if section == "members":
            self.add_member()
        else:
            self.add_row()

    def _first_assembly_id(self) -> str:
        return next((
            assembly.id
            for assembly in self.document.program.assemblies
            if assembly.id in set(self.code_file.assembly_ids)
        ), "")

    def _target_assembly_id(self) -> str:
        """优先使用当前表格所属程序集，未选择表格时使用第一个程序集。"""
        table = self.active_table()
        if table is not None and table in self._table_locations:
            return self._table_locations[table][0]
        return self._first_assembly_id()

    def select_node(self, node_id: str, *, edit_name_at_end: bool = False) -> None:
        """定位声明或成员；新建入口可直接编辑名称末尾。"""
        for table in self.tables:
            for row in range(table.model().rowCount()):
                if table.model().node_id(row) == node_id:
                    index = table.model().index(row, 0)
                    if edit_name_at_end:
                        table.edit_from_end(index)
                    else:
                        table.setCurrentIndex(index)
                        table.setFocus()
                    self._set_active_table(table)
                    table.scrollTo(index)
                    return

    def active_table(self) -> StructureTableView | None:
        """返回最后获得焦点的声明表格。"""
        if self._active_table in self.tables:
            return self._active_table
        return next((item for item in self.tables if item.currentIndex().isValid()), None)

    def _set_active_table(self, table: StructureTableView) -> None:
        self._active_table = table

    @staticmethod
    def _next_table_row(table: StructureTableView | None) -> int | None:
        if table is None or not table.currentIndex().isValid():
            return None
        return table.currentIndex().row() + 1

    def add_row(self) -> None:
        assembly_id = self._target_assembly_id()
        if not assembly_id:
            table = self.active_table() or next(iter(self.tables), None)
            if table is not None:
                table.add_row()
            return
        if self.code_file.file_kind == "globals":
            position = self._next_table_row(self.active_table())
            node_id = AssemblyEditor(self.document, assembly_id).insert_row(
                "global_variables",
                position,
            )
        else:
            table = self.active_table()
            position = None
            if table is not None and table.model().section in {"type_definitions", "members"}:
                current = table.currentIndex()
                current_id = (
                    table.model().node_id(current.row())
                    if table.model().section == "type_definitions" and current.isValid()
                    else table.model().commands.node_id
                )
                definitions = next(
                    assembly.type_definitions
                    for assembly in self.document.program.assemblies
                    if assembly.id == assembly_id
                )
                position = next((
                    index + 1
                    for index, definition in enumerate(definitions)
                    if definition.id == current_id
                ), None)
            node_id = AssemblyEditor(self.document, assembly_id).add_type_definition(
                position=position
            )
        self.refresh_from_document()
        self.select_node(node_id, edit_name_at_end=True)
        self.document_changed.emit()

    def add_member(self) -> None:
        """给当前数据类型追加一个成员并进入名称编辑。"""
        if self.code_file.file_kind != "types":
            return
        table = self.active_table()
        if table is None or table.model().section not in {"type_definitions", "members"}:
            table = next((item for item in self.tables if item.model().section == "members"), None)
        if table is None:
            return
        if table.model().section == "type_definitions":
            index = table.currentIndex()
            if not index.isValid() and table.model().rowCount():
                index = table.model().index(0, 0)
            if not index.isValid():
                return
            definition_id = table.model().node_id(index.row())
        else:
            definition_id = table.model().commands.node_id
        self._add_member_for_type(definition_id)

    def add_member_for_type(self, definition_id: str) -> None:
        """在指定类型的当前成员光标之后新增成员。"""
        self._add_member_for_type(definition_id)

    def _add_member_for_type(
        self,
        definition_id: str,
        *,
        blank_name: bool = False,
    ) -> None:
        """向指定类型的当前成员下一行新增，并进入名称编辑。"""
        table = self.active_table()
        position = None
        if table is not None and table.model().commands.node_id == definition_id:
            if table.model().section == "members":
                position = self._next_table_row(table)
            elif table.model().section == "type_definitions":
                position = 0
        TypeDefinitionEditor(self.document, definition_id).insert_row(
            "members",
            position,
            blank_name=blank_name,
        )
        self.refresh_from_document()
        member_table = next((
            item for item in self.tables
            if item.model().section == "members" and item.model().commands.node_id == definition_id
        ), None)
        if member_table is not None and member_table.model().rowCount():
            inserted_row = (
                member_table.model().rowCount() - 1
                if position is None
                else min(position, member_table.model().rowCount() - 1)
            )
            index = member_table.model().index(inserted_row, 0)
            self._set_active_table(member_table)
            member_table.edit_from_end(index)
        self.document_changed.emit()

    def remove_selected(self) -> None:
        table = self.active_table()
        if table is None or not table.currentIndex().isValid():
            return
        table.delete_selected()

    def _table_clipboard_action(self, action: str) -> None:
        """把剪贴板命令转发到当前表格或只读源码视图。"""
        target = self.active_table()
        if target is not None:
            getattr(target, action)()

    def _table_settings_targets(self) -> list[QWidget]:
        return list(self.tables)

    def _syntax_registry_changed(self) -> None:
        for table in self.tables:
            table.model().syntax_registry = self.syntax_registry

    def _selection_changed(self, table: StructureTableView, index) -> None:
        if not index.isValid():
            return
        self._set_active_table(table)
        node_id = table.model().node_id(index.row())
        kind = {
            "global_variables": "global_variable",
            "type_definitions": "type_definition",
            "members": "type_member",
        }.get(table.model().section)
        if kind is not None:
            self.selection_changed.emit(kind, node_id)

    def _changed(self) -> None:
        self._invalidate_cpp_source()
        # 单元格提交和回车新增会连续发出两次 changed；合并为一次页面级
        # 刷新，避免当前编辑器刚关闭就被外层重复重建而闪烁。
        if not self._document_change_timer.isActive():
            self._document_change_timer.start(0)

    def _flush_document_change(self) -> None:
        """提交后本地刷新声明布局，再通知主窗口更新其他页面。"""
        self._refresh_table_content()
        self.document_changed.emit()

    def _table_draft_changed(self) -> None:
        """与函数布局一致，单元格输入立即更新草稿标记和预览缓存。"""
        self._invalidate_cpp_source()
        self.draft_changed.emit()
