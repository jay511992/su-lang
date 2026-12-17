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
from ui.declaration_empty_hint import DeclarationEmptyHint
from ui.declaration_selection import DeclarationSelectionController
from ui.table_background_selection import BackgroundTableGesture
from ui.table_code_page import TableCodePage
from ui.table_editor import create_section_editor
from ui.table_view import StructureTableView
from ui.type_block_viewport import TypeBlockViewport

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
        self._background_selection_widgets: set[QWidget] = set()
        self._background_gesture = BackgroundTableGesture(self)
        self._register_background_selection_widget(self.content)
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
        self._empty_hint = DeclarationEmptyHint(self.content)
        self.content_layout.addWidget(self._empty_hint, 1)
        self._register_background_selection_widget(self._empty_hint)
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
        self._register_background_selection_widget(self.content_scroll.viewport())
        self._install_content(self.content_scroll)
        self._register_context_menu_descendants(self.content_scroll)
        self._register_background_selection_widget(self)
        self.tables: list[StructureTableView] = []
        self._active_table: StructureTableView | None = None
        self._selection_controller = DeclarationSelectionController(self)
        self._table_locations: dict[StructureTableView, tuple[str, str]] = {}
        self._table_layout_key: tuple | None = None
        self._synchronizing_type_table_widths = False
        self._navigation_refresh_needed = False
        self._type_viewport = TypeBlockViewport(self)
        self._document_change_timer = QTimer(self)
        self._document_change_timer.setSingleShot(True)
        self._document_change_timer.timeout.connect(self._flush_document_change)
        self.refresh_from_document()

    def build_context_menu(
        self, position: QPoint, source: QWidget | None = None
    ) -> QMenu | None:
        """构建声明页空白区域的精简菜单。"""
        if isinstance(source, DeclarationEmptyHint) and (menu := source.build_context_menu()) is not None:
            return menu
        table = source
        while table is not None and not isinstance(table, StructureTableView):
            table = table.parentWidget()
        table = table or self.active_table() or (self.tables[0] if self.tables else None)
        if table is None:
            return None
        local = table.viewport().mapFromGlobal(position)
        return table.build_context_menu(local)

    def _register_background_selection_widget(self, widget: QWidget) -> None:
        """让类型块及页面空白区接收与函数编辑器相同的鼠标手势。"""
        if widget not in self._background_selection_widgets:
            self._background_selection_widgets.add(widget)
            widget.installEventFilter(self)
            widget.destroyed.connect(
                lambda: self._background_selection_widgets.discard(widget)
            )

    def _begin_background_selection(self, watched: QWidget, event) -> bool:
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        position = self._event_global_position(event)
        point = self._selection_controller._point(position)
        if point is None:
            return False
        if not self._background_gesture.begin(watched, position, event.modifiers(), point[0]):
            return False
        self._selection_controller.selection_mouse_press(point[0], position, event.modifiers())
        self._selection_controller.selection_mouse_pressed(point[0], position, event.modifiers())
        return True

    def _move_background_selection(self, position: QPoint) -> None:
        if not self._background_gesture.move(position):
            return
        point = self._selection_controller._point(position)
        if point is not None:
            self._selection_controller.selection_mouse_move(point[0], position)
            if not self._selection_controller.has_composite_selection():
                # 同一张表内从右侧空白拖动也要建立整行选区。
                source = self._selection_controller.mouse_anchor
                if source is not None and source[0] is point[0]:
                    first, last = sorted((max(0, source[1]), max(0, point[1])))
                    point[0].select_rows(
                        list(range(first, last + 1)),
                        header_selection=source[1] == -1 or point[1] == -1,
                    )

    def _finish_background_selection(self, event) -> bool:
        if self._background_gesture.source is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        position = self._event_global_position(event)
        dragged, target = self._background_gesture.dragged, self._background_gesture.cursor_target
        if dragged:
            point = self._selection_controller._point(position)
            if point is not None:
                self._selection_controller.selection_mouse_release(point[0], position)
        else:
            self._selection_controller.clear()
            self._selection_controller.mouse_anchor = None
        self._background_gesture.finish()
        if target is not None and not dragged:
            table, row = target
            if table.focus_row_at_end(row):
                self._set_active_table(table)
                self._selection_controller.anchor = (table, row)
        return True

    def eventFilter(self, watched, event) -> bool:
        if self._background_gesture.dispatch_event(
            watched, event,
            position=self._event_global_position,
            begin=self._begin_background_selection,
            move=self._move_background_selection,
            finish=self._finish_background_selection,
            allow_begin=watched in self._background_selection_widgets,
        ):
            return True
        return super().eventFilter(watched, event)

    def clear_table_selection(self) -> None:
        """打开声明文件根节点时不自动选中第一张表格的行。"""
        self._selection_controller.clear()
        for table in self.tables:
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
        self._type_viewport.timer.stop()
        self._document_change_timer.stop()
        self._background_gesture.finish()
        for table in self.tables:
            table.cell_delegate.cancel()

    def _refresh_table_content(self) -> None:
        """按稳定 ID 复用未变化的声明块和活动单元格。"""
        self.code_file = self.document.get_code_file(self.code_file_id)
        assembly_ids = set(self.code_file.assembly_ids)
        layout_key = self._declaration_layout_key(assembly_ids)
        if layout_key == self._table_layout_key:
            # 外部提交可能替换声明对象，当前编辑中的表仍由视图保护。
            for table in self.tables:
                table.refresh_from_document()
            self._update_empty_hint()
            return
        self._refresh_declaration_layout(assembly_ids, layout_key)

    def _declaration_layout_key(self, assembly_ids: set[str]) -> tuple:
        return tuple(
            (assembly.id, tuple(
                (item.id, len(item.members)) for item in assembly.type_definitions
            )
             if self.file_kind == "types" else ())
            for assembly in self.document.program.assemblies if assembly.id in assembly_ids
        )

    def _refresh_declaration_layout(self, assembly_ids: set[str], layout_key: tuple) -> None:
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
        self._reconcile_tables(assembly_ids)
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
        self._update_empty_hint()
        if (editing is not None and self._active_table is not None
                and self._active_table.cell_delegate.active_editor is None):
            table = self._active_table
            if table.edit_from_end(table.currentIndex()) and table.cell_delegate.active_editor is not None:
                line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
                text, cursor, selection_start, selection_length = editing
                line.setText(text)
                line.setCursorPosition(cursor)
                if selection_start >= 0:
                    line.setSelection(selection_start, selection_length)

    def _reconcile_tables(self, assembly_ids: set[str], *, refresh_tables: bool = True) -> None:
        """只增删发生变化的类型块，避免回车后重建全部表格。"""
        existing: dict[tuple[str, str, bool], list[StructureTableView]] = {}
        for table in self.tables:
            key = (*self._table_locations[table], isinstance(table.model().commands, TypeDefinitionEditor))
            existing.setdefault(key, []).append(table)
        desired: list[tuple[tuple[str, str, bool], bool]] = []
        for assembly in self.document.program.assemblies:
            if assembly.id not in assembly_ids:
                continue
            if self.file_kind == "types":
                # 数据类型页只为真正含有类型的程序集建块；没有类型的程序集
                # 不应生成一张只有表头的空表，否则会堆出一排“类型名称”空白块。
                desired.extend((
                    (assembly.id, definition.id, True), bool(definition.members)
                ) for definition in assembly.type_definitions)
            elif assembly.global_variables:
                desired.append(((assembly.id, assembly.id, False), False))
        if not desired:
            desired.append((("", self.code_file_id, False), False))

        ordered_tables: list[StructureTableView] = []
        ordered_widgets: list[QWidget] = []
        wanted = self._type_viewport.wanted(desired, existing)
        for key, has_members in desired:
            assembly_id, _scope_id, is_type = key
            group = existing.pop(key, [])
            if is_type and key not in wanted:
                block = group[0].parentWidget() if group else None
                ordered_widgets.append(self._type_viewport.placeholder(
                    key, block.height() if block else None, block.width() if block else None,
                ))
                if block is not None:
                    self.content_layout.removeWidget(block)
                    for table in group:
                        self._remove_table(table)
                    block.hide()
                    block.deleteLater()
                continue
            self._type_viewport.remove_placeholder(key)
            if not group:
                if is_type:
                    group = self._add_type_definition_block(
                        assembly_id, key[1], has_members=has_members,
                    )
                else:
                    commands = (AssemblyEditor(self.document, assembly_id) if assembly_id
                                else DeclarationFileEditor(self.document, self.code_file_id))
                    section = "global_variables" if self.file_kind == "globals" else "type_definitions"
                    group = [self._add_table(commands, section, assembly_id)]
            elif is_type:
                declaration = group[0]
                if has_members and len(group) == 1:
                    group.append(self._create_member_table(declaration))
                elif not has_members and len(group) == 2:
                    self._remove_table(group.pop())
                declaration.set_outer_border_sides(bottom=not has_members)
                self._member_empty_hint(declaration).setVisible(not has_members)
                self._synchronize_type_block_height(declaration.parentWidget())
            ordered_tables.extend(group)
            ordered_widgets.append(group[0].parentWidget() if is_type else group[0])

        for key, group in existing.items():
            widget = group[0].parentWidget() if key[2] else group[0]
            self.content_layout.removeWidget(widget)
            for table in group:
                self._remove_table(table)
            if key[2]:
                widget.hide()
                widget.deleteLater()
        self.tables = ordered_tables
        for position, widget in enumerate(ordered_widgets):
            item = self.content_layout.itemAt(position)
            if item is None or item.widget() is not widget:
                self.content_layout.insertWidget(position, widget, 0, Qt.AlignmentFlag.AlignLeft)
            widget.show()
        for table in self.tables:
            if refresh_tables:
                table.refresh_from_document()
            table.show()
        self._synchronize_type_table_widths()
        self.content_layout.activate()

    def _update_empty_hint(self) -> None:
        self._empty_hint.set_empty(
            not self._type_viewport.placeholders and not any(table.model().rowCount() for table in self.tables)
        )

    def _remove_table(self, table: StructureTableView) -> None:
        """移除失效表格，同时清理选择锚点和活动位置。"""
        table.cell_delegate.cancel()
        if self._active_table is table:
            self._active_table = None
        if self._selection_controller.anchor is not None and self._selection_controller.anchor[0] is table:
            self._selection_controller.clear()
        self._table_locations.pop(table, None)
        table.parentWidget().layout().removeWidget(table)
        table.hide()
        table.deleteLater()

    def _create_member_table(self, declaration: StructureTableView) -> StructureTableView:
        """首次有成员时只给对应数据类型块补建成员表。"""
        block = declaration.parentWidget()
        table = self._add_table(
            declaration.model().commands, "members", self._table_locations[declaration][0],
            parent=block, target_layout=block.layout(),
        )
        self._member_empty_hint(declaration).hide()
        declaration.set_outer_border_sides(bottom=False)
        self._synchronize_type_block_height(block)
        return table

    @staticmethod
    def _member_empty_hint(declaration: StructureTableView) -> DeclarationEmptyHint:
        hint = declaration.parentWidget().findChild(DeclarationEmptyHint)
        assert hint is not None
        return hint

    @staticmethod
    def _synchronize_type_block_height(block: QWidget) -> None:
        """同步类型块高度，防止首个成员新增时绘制旧尺寸。"""
        layout = block.layout()
        if layout is None:
            return
        widgets = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if isinstance(widget, StructureTableView) or (widget is not None and not widget.isHidden()):
                widgets.append(widget)
        if not widgets:
            return
        margins = layout.contentsMargins()
        height = (margins.top() + margins.bottom()
                  + sum(widget.height() if isinstance(widget, StructureTableView) else widget.sizeHint().height()
                        for widget in widgets)
                  + layout.spacing() * (len(widgets) - 1))
        if block.height() != height:
            block.setFixedHeight(height)
        layout.activate()

    def _synchronize_type_table_widths(self, block: QWidget | None = None) -> None:
        """让每个数据类型块的声明表和成员表共享同一宽度。"""
        if self._synchronizing_type_table_widths:
            return
        self._synchronizing_type_table_widths = True
        try:
            self._synchronize_type_table_widths_impl(block)
        finally:
            self._synchronizing_type_table_widths = False

    def _synchronize_type_table_widths_impl(self, block: QWidget | None = None) -> None:
        blocks: dict[QWidget, list[StructureTableView]] = {}
        for table in self.tables:
            if table.model().section in {"type_definitions", "members"} and (
                block is None or table.parentWidget() is block
            ):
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
        layout_index: int = -1,
    ) -> list[StructureTableView]:
        """按函数声明块的方式连续显示数据类型声明及其成员。"""
        block = QWidget(self.content)
        block.setObjectName("TypeDefinitionBlock")
        self._register_background_selection_widget(block)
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
            bottom_border=not has_members,
        )
        declaration.set_context_delete_callback(
            lambda node_ids, target_assembly=assembly_id:
            self._delete_type_definitions(target_assembly, node_ids)
        )
        declaration.set_enter_add_callback(
            lambda _target, _row, target_definition=definition_id:
            self._add_member_for_type(target_definition, blank_name=True)
        )
        declaration.set_enter_insert_target(
            "members",
            lambda _node_id, _position: self._reveal_first_member(declaration),
        )
        hint = DeclarationEmptyHint(block, label="成员")
        hint.set_empty(True)
        hint.setContentsMargins(0, 4, 0, 4)
        hint.set_add_actions(("新建成员", lambda: self.add_member_for_type(definition_id)))
        block_layout.addWidget(hint)
        self._register_context_menu_widget(hint)
        tables = [declaration]
        if has_members:
            tables.append(self._create_member_table(declaration))
        self.content_layout.insertWidget(layout_index, block, 0, Qt.AlignmentFlag.AlignLeft)
        self._synchronize_type_block_height(block)
        return tables

    def _add_table(
        self,
        commands,
        section: str,
        assembly_id: str,
        *,
        parent: QWidget | None = None,
        target_layout: QVBoxLayout | None = None,
        bottom_border: bool | None = None,
    ) -> StructureTableView:
        table = create_section_editor(
            section, commands,
            parent or self.content,
            self.syntax_registry,
            self.editor_settings,
            self._selection_controller,
        )
        if bottom_border is not None:
            table.set_outer_border_sides(bottom=bottom_border)
        table.set_context_menu_registrar(self._register_context_menu_widget)
        table.model().changed.connect(
            lambda target=table: self._changed(target.model().navigation_changed)
        )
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
        if section in {"global_variables", "members"}:
            table.set_enter_insert_target(
                section,
                lambda node_id, _position, target=table:
                self._reveal_inserted_row(target, node_id),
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
            table.dimensions_changed.connect(
                lambda target=table: self._synchronize_type_table_widths(target.parentWidget())
            )
            table.dimensions_changed.connect(
                lambda target=table: self._synchronize_type_block_height(target.parentWidget())
            )
        self._table_locations[table] = (assembly_id, commands.node_id)
        self._register_context_menu_widget(table.parentWidget())
        self._register_context_menu_descendants(table)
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

    def _reveal_inserted_row(self, table: StructureTableView, node_id: str) -> None:
        """单次事务提交后只打开新增行的编辑器。"""
        for row in range(table.model().rowCount()):
            if table.model().node_id(row) == node_id:
                self._set_active_table(table)
                table.edit_from_end(table.model().index(row, 0))
                self.content_scroll.ensureWidgetVisible(table, 20, 30)
                if table.model().section == "members":
                    self._table_layout_key = self._declaration_layout_key(set(self.code_file.assembly_ids))
                return

    def _reveal_first_member(self, declaration: StructureTableView) -> None:
        """类型名称回车后在首次绘制前补建成员表。"""
        definition_id = declaration.model().commands.node_id
        member_table = next((
            table for table in self.tables
            if table.model().section == "members" and table.model().commands.node_id == definition_id
        ), None)
        block = declaration.parentWidget()
        updates_enabled = self.content_scroll.updatesEnabled()
        if member_table is None and updates_enabled:
            self.content_scroll.setUpdatesEnabled(False)
        try:
            if member_table is None:
                member_table = self._create_member_table(declaration)
                # 成员表应紧随声明表，避免下一轮刷新为了重排而重扫可见区。
                self.tables.remove(member_table)
                self.tables.insert(self.tables.index(declaration) + 1, member_table)
            else:
                member_table.refresh_from_document()
            if member_table.model().rowCount():
                self._set_active_table(member_table)
                member_table.edit_from_end(member_table.model().index(0, 0))
                block.layout().activate()
                self._synchronize_type_block_height(block)
                self.content_layout.activate()
                self.content_scroll.ensureWidgetVisible(member_table, 20, 30)
            self._table_layout_key = self._declaration_layout_key(set(self.code_file.assembly_ids))
        finally:
            if updates_enabled and not self.content_scroll.updatesEnabled():
                self.content_scroll.setUpdatesEnabled(True)
                self.content_scroll.viewport().update()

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
        if not self._select_visible_node(node_id, edit_name_at_end=edit_name_at_end):
            self._type_viewport.ensure_node(node_id)
            self._select_visible_node(node_id, edit_name_at_end=edit_name_at_end)

    def _select_visible_node(self, node_id: str, *, edit_name_at_end: bool) -> bool:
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
                    self.content_scroll.ensureWidgetVisible(table, 20, 30)
                    self._type_viewport.forced.clear()
                    return True
        return False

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
                self._update_empty_hint()
            return
        if self.code_file.file_kind == "globals":
            table = self.active_table() or next(iter(self.tables), None)
            if table is not None:
                table.add_row(self._next_table_row(table))
                self._update_empty_hint()
            return
        table = self.active_table()
        commands = AssemblyEditor(self.document, assembly_id)
        definitions = commands._scope(self.document.program).type_definitions
        position = len(definitions)
        if table is not None and isinstance(table.model().commands, TypeDefinitionEditor):
            current_id = table.model().commands.node_id
            position = next((index + 1 for index, item in enumerate(definitions) if item.id == current_id), position)
        node_id = commands.add_type_definition(position=position)
        self.code_file = self.document.get_code_file(self.code_file_id)
        assembly_ids = set(self.code_file.assembly_ids)
        layout_key = self._declaration_layout_key(assembly_ids)
        if self._table_layout_key and any(rows for _assembly_id, rows in self._table_layout_key):
            self._insert_type_block(assembly_id, node_id, layout_key)
        else:
            self._type_viewport.forced.add(node_id)
            self.refresh_from_document()
            self.select_node(node_id, edit_name_at_end=True)
        self._invalidate_cpp_source()
        self.document_changed.emit()

    def _insert_type_block(self, assembly_id: str, node_id: str, layout_key: tuple) -> None:
        """按声明顺序插入一个块，避免新建时重新装配视口边缘的其他类型。"""
        order = [definition_id for _assembly_id, rows in layout_key for definition_id, _members in rows]
        if self._type_viewport.enabled != (len(order) > self._type_viewport.THRESHOLD):
            self._type_viewport.forced.add(node_id)
            self.refresh_from_document()
            self.select_node(node_id, edit_name_at_end=True)
            return
        layout_index = order.index(node_id)
        added, = self._add_type_definition_block(assembly_id, node_id, has_members=False, layout_index=layout_index)
        self.tables.remove(added)
        table_index = next((i for i, item in enumerate(self.tables)
                            if self.content_layout.indexOf(item.parentWidget()) > layout_index), len(self.tables))
        self.tables.insert(table_index, added)
        self._table_layout_key = layout_key
        self._update_empty_hint()
        added.parentWidget().show()
        self.content_layout.activate()
        self._set_active_table(added)
        added.edit_from_end(added.model().index(0, 0))
        self.content_scroll.ensureWidgetVisible(added, 20, 30)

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
        if not any(item.model().commands.node_id == definition_id for item in self.tables):
            self._type_viewport.ensure_node(definition_id)
        table = self.active_table()
        position = None
        if table is not None and table.model().commands.node_id == definition_id:
            if table.model().section == "members":
                position = self._next_table_row(table)
            elif table.model().section == "type_definitions":
                position = 0
        member_table = next((
            item for item in self.tables
            if item.model().section == "members" and item.model().commands.node_id == definition_id
        ), None)
        created = member_table is None
        if created:
            declaration = next((
                item for item in self.tables
                if item.model().section == "type_definitions" and item.model().commands.node_id == definition_id
            ), None)
            if declaration is None:
                return
            member_table = self._create_member_table(declaration)
            self._table_layout_key = None
        if member_table is None:
            return
        self._set_active_table(member_table)
        old_count = member_table.model().rowCount()
        member_table.add_row(position, blank_name=blank_name)
        if member_table.model().rowCount() != old_count:
            self._table_layout_key = self._declaration_layout_key(set(self.code_file.assembly_ids))
        self.content_scroll.ensureWidgetVisible(member_table, 20, 30)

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

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        super().apply_editor_settings(settings)
        if hasattr(self, "_type_viewport"):
            self._type_viewport.schedule()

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

    def _changed(self, navigation_changed: bool = True) -> None:
        self._navigation_refresh_needed |= navigation_changed
        self._invalidate_cpp_source()
        # 单元格提交和回车新增会连续发出两次 changed；合并为一次页面级
        # 刷新，避免当前编辑器刚关闭就被外层重复重建而闪烁。
        if not self._document_change_timer.isActive():
            self._document_change_timer.start(0)

    def _flush_document_change(self) -> None:
        """提交后本地刷新声明布局，再通知主窗口更新其他页面。"""
        # 表格模型已同步本次改动，只在块结构变化时对齐布局。
        self.code_file = self.document.get_code_file(self.code_file_id)
        assembly_ids = set(self.code_file.assembly_ids)
        layout_key = self._declaration_layout_key(assembly_ids)
        if layout_key != self._table_layout_key:
            self._refresh_declaration_layout(assembly_ids, layout_key)
        else:
            self._update_empty_hint()
        navigation_changed = self._navigation_refresh_needed
        self._navigation_refresh_needed = False
        self.navigation_changed.emit(navigation_changed)

    def _table_draft_changed(self) -> None:
        """与函数布局一致，单元格输入立即更新草稿标记和预览缓存。"""
        self._invalidate_cpp_source()
        self.draft_changed.emit()
