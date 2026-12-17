"""工程常量表：用结构表格直接编辑，模块常量仍走只读列表。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from state.structure_editor import ProjectConstantEditor
from ui.declaration_empty_hint import DeclarationEmptyHint
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


class ConstantTablePage(QWidget):
    """工程常量表编辑页；单元格提交后立即写入项目文档。"""

    navigate_requested = Signal(str)
    document_changed = Signal()
    navigation_changed = Signal(bool)
    draft_changed = Signal()
    selection_changed = Signal(str, str)
    cursor_changed = Signal()
    validation_failed = Signal(str)
    history_requested = Signal(bool)
    breakpoint_requested = Signal(str, int)
    mode_changed = Signal()

    def __init__(
        self,
        document: ProjectDocument,
        parent=None,
        *,
        syntax_registry: SyntaxRegistry | None = None,
        editor_settings: EditorSettings | None = None,
    ):
        super().__init__(parent)
        self.document = document
        self.syntax_registry = syntax_registry or SyntaxRegistry()
        self.editor_settings = (editor_settings or EditorSettings.defaults()).normalized()
        self.mode = "table"
        self.commands = ProjectConstantEditor(document, document.program.id)
        self.model = StructureTableModel(
            self.commands,
            "constants",
            self,
            syntax_registry=self.syntax_registry,
        )
        self.table = StructureTableView(self.model, self, self.syntax_registry, fit_content=False)
        self.table.apply_editor_settings(self.editor_settings)
        self.table.setAccessibleName("工程常量表")
        self.table.set_context_add_callback(self.add_constant)
        self.table.set_enter_insert_target("constants", self._reveal_inserted_row)
        self.table.set_context_menu_registrar(self._register_cell_context_menu)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.table, 1)
        empty_hint = DeclarationEmptyHint(self)
        empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        empty_hint.watch_model(self.model)
        layout.addWidget(empty_hint, 1)

        self.model.changed.connect(self._on_model_changed)
        self.model.validation_failed.connect(self.validation_failed)
        self.model.dataChanged.connect(lambda *_args: self.cursor_changed.emit())
        selection = self.table.selectionModel()
        if selection is not None:
            selection.selectionChanged.connect(self._emit_selection)
            selection.currentChanged.connect(lambda *_args: self._emit_selection())

    @property
    def page_name(self) -> str:
        return "常量表"

    @property
    def is_modified(self) -> bool:
        return False

    @property
    def has_pending(self) -> bool:
        return self.table.cell_delegate.pending

    def active_table(self) -> StructureTableView:
        return self.table

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        self.editor_settings = settings.normalized()
        self.table.apply_editor_settings(self.editor_settings)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        self.syntax_registry = registry
        self.table.set_syntax_registry(registry)

    def refresh_from_document(self) -> None:
        self.table.refresh_from_document()

    def sync(self, *, validate: bool = True) -> None:
        """将未失焦的常量编辑提交到项目文档。"""
        if not self.table.submit():
            raise ValueError(self.model.last_error or "请修正未完成的常量编辑")

    def mark_saved(self) -> None:
        """常量直接存于项目文档，没有页面级草稿快照。"""

    def refresh_navigation(self) -> None:
        """常量表没有文件内导航。"""

    def show_code_file(self) -> None:
        self.selection_changed.emit("constants_root", self.document.program.id)

    def shutdown(self) -> None:
        self.table.submit()

    def _on_model_changed(self) -> None:
        self.document_changed.emit()

    def _register_cell_context_menu(self, editor: QWidget) -> None:
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        editor.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.ContextMenu and isinstance(watched, QWidget):
            self.table.show_context_menu(event.globalPos())
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def contextMenuEvent(self, event) -> None:
        self.table.show_context_menu(event.globalPos())
        event.accept()

    def _reveal_inserted_row(self, _node_id: str, row: int) -> None:
        self.table.edit_from_end(self.model.index(row, 0))

    def add_constant(self) -> None:
        if not self.table.submit():
            return
        current = self.table.currentIndex()
        position = current.row() + 1 if current.isValid() else self.model.rowCount()
        node_id = self.model.insert_row(position)
        if node_id and self.model.node_id(position) == node_id:
            self.table.edit_from_end(self.model.index(position, 0))

    def _emit_selection(self) -> None:
        rows = self.table.selected_rows(include_current=True)
        if rows:
            self.selection_changed.emit("constant", self.model.node_id(rows[0]))
        self.cursor_changed.emit()
