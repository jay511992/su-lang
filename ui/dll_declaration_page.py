"""在代码区编辑工程 DLL 命令及所选命令的参数。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QItemSelectionModel, QModelIndex, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.dll_declaration_editor import DllDeclarationEditor
from state.document import ProjectDocument
from ui.declaration_empty_hint import DeclarationEmptyHint
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


class _DllTableView(StructureTableView):
    can_insert = True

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
        return super().build_context_menu(position, body=body, allow_insert=allow_insert and self.can_insert)


class DllDeclarationPage(QWidget):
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
        self._editor = DllDeclarationEditor(document)
        self.commands = self._create_table("dll_commands", "DLL命令声明", syntax_registry)
        self.parameters = self._create_table("dll_parameters", "DLL命令参数", syntax_registry)
        self._active_table = self.commands
        self.commands.model().before_edit = self.parameters.submit
        self.parameters.can_insert = False
        self.parameters.model().before_edit = lambda: self.parameters.can_insert

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        layout.addWidget(self.commands, 2)
        layout.addWidget(self.parameters, 1)
        self._empty_hint = DeclarationEmptyHint(self)
        self._empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self._empty_hint, 1)

        self.commands.set_context_add_callback(self.add_command)
        self.parameters.set_context_add_callback(lambda: self._add_row(self.parameters))
        self.commands.selectionModel().currentChanged.connect(self._show_parameters)
        self.commands.model().changed.connect(self._on_commands_changed)
        self.parameters.model().changed.connect(self.document_changed)
        self.parameters.model().rowsInserted.connect(self._update_empty_hint)
        self.parameters.model().modelReset.connect(self._update_empty_hint)
        self.apply_editor_settings(settings)
        self._ensure_current_command()
        self._update_empty_hint()

    def _create_table(self, section: str, label: str, registry: SyntaxRegistry | None) -> _DllTableView:
        model = StructureTableModel(self._editor, section, self, syntax_registry=registry)
        table = _DllTableView(model, self, registry, fit_content=False)
        table.setAccessibleName(label)
        table.focused.connect(self._set_active_table)
        table.set_context_menu_registrar(lambda editor: self._register_cell_context_menu(table, editor))
        def reveal_row(_node_id: str, row: int) -> None:
            table.edit_from_end(model.index(row, 0))

        table.set_enter_insert_target(section, reveal_row)
        model.validation_failed.connect(self.validation_failed)
        return table

    def _set_active_table(self, table: _DllTableView) -> None:
        self._active_table = table

    def active_table(self) -> StructureTableView:
        return self._active_table

    @property
    def has_pending(self) -> bool:
        return any(table.cell_delegate.pending for table in (self.commands, self.parameters))

    def sync(self, *, validate: bool = True) -> None:
        for table in (self.parameters, self.commands):
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的 DLL 声明编辑")

    def shutdown(self) -> None:
        for table in (self.parameters, self.commands):
            table.cell_delegate.cancel()

    def refresh_from_document(self) -> None:
        self.commands.refresh_from_document()
        self._ensure_current_command()
        self.parameters.refresh_from_document()
        self._update_empty_hint()

    def _ensure_current_command(self) -> None:
        index = self.commands.currentIndex()
        if not index.isValid() and self.commands.model().rowCount():
            self.commands.setCurrentIndex(self.commands.model().index(0, 0))
        else:
            self._show_parameters(index)

    def _show_parameters(self, index: QModelIndex, previous: QModelIndex | None = None) -> None:
        command_id = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if command_id != self._editor.command_id:
            if previous is not None and previous.isValid() and not self.parameters.submit():
                with QSignalBlocker(self.commands.selectionModel()):
                    self.commands.setCurrentIndex(previous)
                return
            self._editor.command_id = command_id
            self.parameters.can_insert = command_id is not None
            self.parameters.model().refresh()
            self.parameters.scrollToTop()
            self._update_empty_hint()

    def _update_empty_hint(self, *_args) -> None:
        self._empty_hint.set_empty(self.parameters.model().rowCount() == 0)

    def _on_commands_changed(self) -> None:
        self._ensure_current_command()
        self.document_changed.emit()

    def add_command(self) -> None:
        self._add_row(self.commands)

    @staticmethod
    def _add_row(table: _DllTableView) -> None:
        current = table.currentIndex()
        position = current.row() + 1 if current.isValid() else table.model().rowCount()
        table.add_row(position)

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        for table in (self.commands, self.parameters):
            table.apply_editor_settings(settings)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        for table in (self.commands, self.parameters):
            table.set_syntax_registry(registry)

    def _register_cell_context_menu(self, table: _DllTableView, editor: QWidget) -> None:
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        editor.setProperty("dll_table_section", table.model().section)
        editor.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.ContextMenu and isinstance(watched, QWidget):
            table = self.parameters if watched.property("dll_table_section") == "dll_parameters" else self.commands
            table.show_context_menu(event.globalPos())
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def contextMenuEvent(self, event) -> None:
        table = self.active_table()
        if self._empty_hint.text() and self._empty_hint.geometry().contains(event.pos()):
            table = self.parameters if self.parameters.can_insert else self.commands
        table.show_context_menu(event.globalPos())
        event.accept()
