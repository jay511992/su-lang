"""按易语言声明顺序展示 DLL 命令，每条命令紧接自己的参数。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, Signal
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.dll_declaration_editor import DllDeclarationEditor
from state.document import ProjectDocument
from ui.declaration_selection import DllSelectionController
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView
from ui.type_block_viewport import DllBlockViewport


class _DllTableView(StructureTableView):
    def move_selected(self, direction: int) -> None:
        if self.model().section != "dll_commands":
            return super().move_selected(direction)
        if self.submit() and self.selected_rows():
            self.model().move_rows(self.selected_rows(), direction)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Insert and self.model().section == "dll_commands":
            self.request_context_new()
            return
        super().keyPressEvent(event)

    def build_context_menu(self, position, *, body=None, allow_insert: bool = True):
        index = self.indexAt(position)
        rows = self.selected_rows()
        if index.isValid() and self.cell_delegate.active_editor is None:
            if index.row() in rows:
                self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
            else:
                self.select_rows([index.row()], column=index.column())
        elif not rows and (current := self.currentIndex()).isValid():
            self.select_rows([current.row()], column=current.column())
        return super().build_context_menu(position, body=body, allow_insert=allow_insert)


class _DllBlock(QWidget):
    """一个命令声明块独立绑定命令 ID，切换焦点不会改变参数归属。"""

    def __init__(self, page: DllDeclarationPage, command_id: str | None):
        super().__init__(page.content)
        self.page = page
        self.editor = DllDeclarationEditor(page.document, command_id)
        self.editor.display_index = page.display_index
        self.setObjectName("DllDeclarationBlock")
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        self.commands = self._table("dll_commands", "DLL命令声明")
        self.parameters: _DllTableView | None = None
        self.commands.set_context_add_callback(lambda: page.add_command(self), handles_row_insertion=True)
        if command_id is not None:
            self.commands.add_child_action("新建参数", self.add_parameter)
            self.commands.set_enter_add_callback(lambda _table, _row: self.add_parameter(blank_name=True))
            self.commands.set_enter_insert_target(
                "dll_parameters", self._edit_parameter,
                target_position=lambda: self.parameters.model().rowCount() if self.parameters else 0,
            )
        else:
            self.commands.set_enter_add_callback(lambda _table, _row: page.add_command(self))

    def _table(self, section: str, label: str) -> _DllTableView:
        model = StructureTableModel(self.editor, section, self, syntax_registry=self.page.registry)
        table = _DllTableView(model, self, self.page.registry)
        table.setAccessibleName(label)
        table.set_selection_controller(self.page.selection)
        table.apply_editor_settings(self.page.settings)
        table.focused.connect(self.page.set_active_table)
        table.set_context_menu_registrar(lambda widget: self.page.register_editor(table, widget))
        model.validation_failed.connect(self.page.validation_failed)
        model.changed.connect(self.page.declaration_changed)
        self.rows.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        return table

    def tables(self) -> tuple[_DllTableView, ...]:
        return (self.commands, self.parameters) if self.parameters is not None else (self.commands,)

    def refresh(self, has_parameters: bool) -> None:
        self.commands.refresh_from_document()
        self.commands.set_outer_border_sides(bottom=not has_parameters)
        if has_parameters:
            if self.parameters is None:
                table = self.parameters = self._table("dll_parameters", "DLL命令参数")
                table.set_context_add_callback(self.add_parameter)
                table.set_enter_insert_target("dll_parameters", self._edit_parameter)
                table.dimensions_changed.connect(self.align_tables)
                self.commands.dimensions_changed.connect(self.align_tables)
                table.show()
            else:
                self.parameters.refresh_from_document()
            self.align_tables()
        elif self.parameters is not None:
            self.commands.dimensions_changed.disconnect(self.align_tables)
            self.rows.removeWidget(self.parameters)
            self.parameters.hide()
            self.parameters.deleteLater()
            self.parameters = None
            self.commands.set_uniform_width(None)
        self.rows.activate()

    def align_tables(self) -> None:
        if self.parameters is not None:
            width = max(self.commands.width(), self.parameters.width())
            self.commands.set_uniform_width(width)
            self.parameters.set_uniform_width(width)

    def add_parameter(self, *, blank_name: bool = False) -> None:
        if not self.commands.submit():
            return
        if self.parameters is not None:
            if not self.parameters.submit():
                return
            current = self.parameters.currentIndex()
            position = current.row() + 1 if current.isValid() else self.parameters.model().rowCount()
            self.parameters.add_row(position, blank_name=blank_name)
            self.page.ensureWidgetVisible(self.parameters)
            return
        try:
            node = self.editor.insert_row("dll_parameters", blank_name=blank_name)
        except (ValueError, KeyError) as error:
            self.page.validation_failed.emit(str(error))
            return
        self.page.declaration_changed()
        self._edit_parameter(node, 0)

    def _edit_parameter(self, _node: str, position: int) -> None:
        if self.parameters is not None:
            self.page.edit_name(self.parameters, position)


class DllDeclarationPage(QScrollArea):
    document_changed = Signal()
    validation_failed = Signal(str)
    page_name = "DLL命令"
    mode = "table"

    def __init__(
        self, document: ProjectDocument, settings: EditorSettings, parent=None,
        *, syntax_registry: SyntaxRegistry | None = None,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.settings = settings
        self.registry = syntax_registry
        self.editor = DllDeclarationEditor(document)
        self.selection = DllSelectionController(self)
        self.blocks: dict[str | None, _DllBlock] = {}
        self._active_table: _DllTableView | None = None
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.content = QWidget()
        self.content.setObjectName("StructuredCodeContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 8, 8, 8)
        self.content_layout.setSpacing(8)
        self.content_layout.addStretch(1)
        self.setWidget(self.content)
        self.block_viewport = DllBlockViewport(self, scroll=self)
        self.refresh_from_document()

    def set_active_table(self, table: _DllTableView) -> None:
        self._active_table = table

    def active_table(self) -> _DllTableView:
        return self._active_table or next(iter(self.blocks.values())).commands

    @property
    def tables(self) -> list[_DllTableView]:
        return list(self._tables())

    def _tables(self):
        for block in self.blocks.values():
            yield from block.tables()

    @property
    def has_pending(self) -> bool:
        return any(table.cell_delegate.pending for table in self._tables())

    def sync(self, *, validate: bool = True) -> None:
        for table in tuple(self._tables()):
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的 DLL 声明编辑")

    def shutdown(self) -> None:
        self.block_viewport.timer.stop()
        for table in self._tables():
            table.cell_delegate.cancel()

    def refresh_from_document(self) -> None:
        """按稳定 ID 复用未变化的声明块，空工程只显示命令表头。"""
        self.display_index = self.editor.command_index(self.document.program)
        if self.selection.anchor or self.selection.selection_range:
            self.selection.clear()
        self.reconcile_blocks()

    def reconcile_blocks(self) -> None:
        commands = self.display_index
        previous = self.blocks.copy()
        desired = [(("dll", key, True), len(row.get("parameters") or [])) for key, row in commands.items()]
        existing = {("dll", key, True): block.tables() for key, block in previous.items()}
        wanted = self.block_viewport.wanted(desired, existing)
        if commands and not wanted:
            wanted.add(desired[-1][0])
        ordered: dict[str | None, _DllBlock] = {}
        for position, command_id in enumerate(list(commands) or [None]):
            key = ("dll", command_id, True)
            if command_id is not None and key not in wanted:
                old = previous.get(command_id)
                placeholder = self.block_viewport.placeholder(key, old.height() if old else None)
                if self.content_layout.indexOf(placeholder) != position:
                    self.content_layout.insertWidget(position, placeholder)
                continue
            self.block_viewport.remove_placeholder(key)
            block = previous.pop(command_id, None) or _DllBlock(self, command_id)
            ordered[command_id] = block
            block.editor.display_index = commands
            try:
                block.refresh(bool(command_id and commands[command_id].get("parameters")))
            finally:
                block.editor.display_index = None
            if self.content_layout.indexOf(block) != position:
                self.content_layout.insertWidget(position, block, 0, Qt.AlignmentFlag.AlignLeft)
            block.show()
        self.blocks = ordered
        for removed in previous.values():
            self.content_layout.removeWidget(removed)
            removed.hide()
            removed.deleteLater()
        if self._active_table not in self._tables():
            self._active_table = next(iter(self.blocks.values())).commands
        self.content_layout.activate()

    def declaration_changed(self) -> None:
        self.refresh_from_document()
        self.document_changed.emit()

    def add_command(self, anchor: _DllBlock | None = None) -> None:
        table = self.active_table()
        if not table.submit():
            return
        block = anchor or table.parentWidget()
        command_id = block.editor.command_id
        position = list(self.display_index).index(command_id) + 1 if command_id else 0
        node = self.editor.insert_row("dll_commands", position)
        self.selection.clear()
        self.block_viewport.forced.add(node)
        try:
            self.declaration_changed()
            self.edit_name(self.blocks[node].commands, 0)
        finally:
            self.block_viewport.forced.discard(node)

    def edit_name(self, table: _DllTableView, row: int) -> None:
        self.set_active_table(table)
        self.ensureWidgetVisible(table)
        table.edit_from_end(table.model().index(row, 0))

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        self.settings = settings
        for table in self._tables():
            table.apply_editor_settings(settings)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        self.registry = registry
        for table in self._tables():
            table.set_syntax_registry(registry)

    def register_editor(self, table: _DllTableView, editor: QWidget) -> None:
        self.set_active_table(table)
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        editor.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.ContextMenu and isinstance(watched, QWidget):
            table = watched.parentWidget()
            while table is not None and not isinstance(table, _DllTableView):
                table = table.parentWidget()
            if table is not None:
                table.show_context_menu(event.globalPos())
                event.accept()
                return True
        return super().eventFilter(watched, event)

    def contextMenuEvent(self, event) -> None:
        self.active_table().show_context_menu(event.globalPos())
        event.accept()
