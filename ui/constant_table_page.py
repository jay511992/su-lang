"""工程常量表：用结构表格直接编辑，模块常量仍走只读列表。"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from state.structure_editor import ProjectConstantEditor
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
        self.table = StructureTableView(self.model, self, self.syntax_registry)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.table.apply_editor_settings(self.editor_settings)
        self.table.setAccessibleName("工程常量表")
        self.table.set_context_add_callback(self._add_constant)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("ConstantContentScrollArea")
        self.scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self.table)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 24, 24)
        layout.addWidget(self.scroll_area)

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
        # 表格单元格提交即写入文档，页面本身不保留草稿。
        return False

    def active_table(self) -> StructureTableView:
        return self.table

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        self.editor_settings = settings.normalized()
        self.table.apply_editor_settings(self.editor_settings)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        self.syntax_registry = registry
        self.table.set_syntax_registry(registry)

    def refresh_from_document(self) -> None:
        self.model.refresh()

    def sync(self, *, validate: bool = True) -> None:
        """单元格已实时提交，无需再序列化整页。"""
        del validate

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

    def _add_constant(self) -> None:
        current = self.table.currentIndex()
        position = current.row() + 1 if current.isValid() else self.model.rowCount()
        node_id = self.model.insert_row(position)
        if node_id:
            row = next(
                (offset for offset in range(self.model.rowCount())
                 if self.model.node_id(offset) == node_id),
                -1,
            )
            if row >= 0:
                self.table.selectRow(row)
                self.table.edit(self.model.index(row, 0))

    def _emit_selection(self) -> None:
        rows = self.table.selected_rows(include_current=True)
        if rows:
            self.selection_changed.emit("constant", self.model.node_id(rows[0]))
        self.cursor_changed.emit()
