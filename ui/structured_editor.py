from __future__ import annotations

from difflib import SequenceMatcher
from math import ceil

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from ui.code_editor import CodeEditor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


DECLARATION_TABLE_SPACING = 6


def remap_line_numbers(original: str, current: str, lines: set[int]) -> set[int]:
    """Project stored line markers onto a draft without changing project state."""
    if original == current:
        return set(lines)
    before = [value.strip() for value in original.split("\n")]
    after = [value.strip() for value in current.split("\n")]
    mapped: set[int] = set()
    for kind, old_start, old_end, new_start, new_end in SequenceMatcher(
            None, before, after, autojunk=False).get_opcodes():
        if kind not in {"equal", "replace"}:
            continue
        for line in lines:
            if old_start <= line - 1 < old_end:
                destination = new_start + line - old_start
                if destination <= new_end:
                    mapped.add(destination)
    return mapped


class InlineBodyEditor(CodeEditor):
    activated = Signal()
    draft_changed = Signal()
    committed = Signal()
    validation_failed = Signal(str)

    def __init__(self, commands: SubroutineEditor):
        super().__init__()
        self.commands = commands
        self.delegate_history = True
        self.setObjectName("InlineBodyEditor")
        self.setAccessibleName("子程序代码正文")
        self.setPlaceholderText("")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._baseline = self._document_text()
        self.setPlainText(self._baseline)
        self.document().setModified(False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.try_sync)
        self.textChanged.connect(self._on_text_changed)
        self.fit_content()

    def _document_text(self) -> str:
        return self.commands.read_body()

    @property
    def pending(self) -> bool:
        return self.toPlainText() != self._baseline

    def fit_content(self) -> None:
        block = self.document().firstBlock()
        height = self.document().documentMargin()
        while block.isValid():
            height += self.blockBoundingRect(block).height()
            block = block.next()
        margins = self.contentsMargins()
        self.setFixedHeight(ceil(height) + margins.top() + margins.bottom() + 2)
        longest = max((self.fontMetrics().horizontalAdvance(line.expandtabs(4))
                       for line in self.toPlainText().split("\n")), default=0)
        self.setMinimumWidth(max(580, longest + self.line_number_width() + 30))

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_content()

    def _on_text_changed(self) -> None:
        self.fit_content()
        self.timer.start()
        self.draft_changed.emit()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.activated.emit()
        self.highlight_current_line()
        self.line_number_area.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.highlight_current_line()
        self.line_number_area.update()

    def highlight_current_line(self):
        if self.hasFocus() and self.toPlainText():
            super().highlight_current_line()
        else:
            self.setExtraSelections([])

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor("#1e1e1e"))
        width = self.line_number_area.width()
        painter.setPen(QColor("#39393c"))
        painter.drawLine(width - 5, event.rect().top(), width - 5, event.rect().bottom())
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        while block.isValid() and top <= event.rect().bottom():
            painter.setPen(QColor("#707074"))
            if self.display_line_number(block_number) in self._breakpoint_lines:
                painter.setBrush(QColor("#e51400"))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.drawEllipse(5, top + 4, 10, 10)
                painter.setPen(QColor("#707074"))
            painter.drawText(0, top, width - 10, self.fontMetrics().height(), Qt.AlignmentFlag.AlignRight, str(self.display_line_number(block.blockNumber())))
            top += round(self.blockBoundingRect(block).height())
            block = block.next()
            block_number += 1

    def sync(self) -> bool:
        self.timer.stop()
        if not self.pending:
            return False
        if self._document_text() != self._baseline:
            raise ValueError("代码正文已被其他操作修改，当前草稿仍保留；请先复制草稿再重新载入")
        changed = self.commands.replace_body(self.toPlainText())
        self._baseline = self.toPlainText()
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        if changed:
            self.committed.emit()
        return changed

    def try_sync(self) -> bool:
        try:
            self.sync()
        except (ValueError, KeyError) as error:
            self.validation_failed.emit(str(error))
            return False
        return True

    def refresh(self) -> None:
        if self.pending:
            return
        text = self._document_text()
        if text == self._baseline:
            return
        position = self.textCursor().position()
        with QSignalBlocker(self):
            self.setPlainText(text)
            cursor = self.textCursor()
            cursor.setPosition(min(position, self.document().characterCount() - 1))
            self.setTextCursor(cursor)
            self.document().setModified(False)
        self._baseline = text
        self.fit_content()


class RoutineBlock(QWidget):
    def __init__(self, owner: "StructuredCodeEditor", subroutine_id: str):
        super().__init__(owner.content)
        self.owner = owner
        self.subroutine_id = subroutine_id
        self.commands = SubroutineEditor(owner.document, subroutine_id)
        self.setObjectName("RoutineBlock")
        self.tables: dict[str, StructureTableView] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 8)
        layout.setSpacing(0)
        declarations = QWidget(self)
        declarations_layout = QVBoxLayout(declarations)
        self.declarations_layout = declarations_layout
        declarations_layout.setContentsMargins(36, 0, 0, 0)
        declarations_layout.setSpacing(DECLARATION_TABLE_SPACING)
        for section in ("declaration", "parameters", "variables"):
            model = StructureTableModel(self.commands, section, self)
            model.before_edit = owner.try_sync_bodies
            table = StructureTableView(model, declarations)
            table.focused.connect(lambda table_ref, node_id=subroutine_id: owner.table_focused(table_ref, node_id))
            table.draft_changed.connect(owner.draft_changed)
            table.position_changed.connect(lambda table_ref=table: self._selected(table_ref))
            model.changed.connect(self._table_changed)
            model.validation_failed.connect(owner.validation_failed)
            self.tables[section] = table
            declarations_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(declarations)
        self.body = InlineBodyEditor(self.commands)
        self.body.activated.connect(lambda: owner.body_focused(subroutine_id))
        self.body.history_requested.connect(owner.history_requested)
        self.body.breakpoint_requested.connect(
            lambda line: owner.breakpoint_requested.emit(
                subroutine_id, line - self.body.display_line_number(0) + 1
            )
        )
        self.body.cursorPositionChanged.connect(lambda: owner.body_cursor_changed(self.body))
        self.body.blockCountChanged.connect(owner.refresh_line_numbers)
        self.body.draft_changed.connect(owner._refresh_breakpoint_markers)
        self.body.draft_changed.connect(owner.draft_changed)
        self.body.committed.connect(owner.document_changed)
        self.body.validation_failed.connect(owner.validation_failed)
        layout.addWidget(self.body)
        self.update_visibility()

    def _selected(self, table: StructureTableView) -> None:
        if not table.currentIndex().isValid():
            return
        self.owner.activate(self.subroutine_id)
        kind = {"declaration": "subroutine", "parameters": "parameter", "variables": "variable"}[table.model().section]
        self.owner.node_selected.emit(kind, table.model().node_id(table.currentIndex().row()))
        self.owner.cursor_changed.emit()

    def _table_changed(self) -> None:
        self.update_visibility()
        self.owner.document_changed.emit()

    def update_visibility(self) -> None:
        for section in ("parameters", "variables"):
            self.tables[section].setVisible(self.tables[section].model().rowCount() > 0)

    def refresh(self) -> None:
        for table in self.tables.values():
            table.refresh_from_document()
        self.body.refresh()
        self.update_visibility()

    def submit(self) -> None:
        for table in self.tables.values():
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的单元格编辑")
        self.body.sync()


class StructuredCodeEditor(QScrollArea):
    document_changed = Signal()
    draft_changed = Signal()
    validation_failed = Signal(str)
    active_changed = Signal(str)
    node_selected = Signal(str, str)
    cursor_changed = Signal()
    history_requested = Signal(bool)
    breakpoint_requested = Signal(str, int)

    def __init__(self, document: ProjectDocument, assembly_id: str, parent=None):
        super().__init__(parent)
        self.document = document
        self.assembly_id = assembly_id
        self.commands = AssemblyEditor(document, assembly_id)
        self.active_id = ""
        self.last_table = None
        self.blocks: dict[str, RoutineBlock] = {}
        self._statement_breakpoint_offsets: dict[str, set[int]] = {}
        self.setObjectName("StructuredCodeEditor")
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.content = QWidget()
        self.content.setObjectName("StructuredCodeContent")
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 10, 24, 30)
        self.content_layout.setSpacing(0)
        assembly_header = QWidget(self.content)
        header_layout = QVBoxLayout(assembly_header)
        self.header_layout = header_layout
        header_layout.setContentsMargins(36, 0, 0, 14)
        header_layout.setSpacing(DECLARATION_TABLE_SPACING)
        self.tables: dict[str, StructureTableView] = {}
        for section in ("assembly", "global_variables"):
            model = StructureTableModel(self.commands, section, self)
            model.before_edit = self.try_sync_bodies
            table = StructureTableView(model, assembly_header)
            table.draft_changed.connect(self.draft_changed)
            table.focused.connect(lambda table_ref: self.table_focused(table_ref))
            model.changed.connect(self._assembly_changed)
            model.validation_failed.connect(self.validation_failed)
            table.position_changed.connect(lambda table_ref=table: self._assembly_selected(table_ref))
            self.tables[section] = table
            header_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        self.content_layout.addWidget(assembly_header)
        self.content_layout.addStretch(1)
        self.setWidget(self.content)
        self.refresh()

    @property
    def pending(self) -> bool:
        tables = list(self.tables.values()) + [table for block in self.blocks.values() for table in block.tables.values()]
        return any(block.body.pending for block in self.blocks.values()) or any(table.cell_delegate.pending for table in tables)

    def _assembly_selected(self, table: StructureTableView) -> None:
        index = table.currentIndex()
        if index.isValid():
            kind = "assembly" if table.model().section == "assembly" else "global_variable"
            self.node_selected.emit(kind, table.model().node_id(index.row()))
            self.cursor_changed.emit()

    def _assembly_changed(self) -> None:
        self.tables["global_variables"].setVisible(self.tables["global_variables"].model().rowCount() > 0)
        self.document_changed.emit()

    def table_focused(self, table: StructureTableView, subroutine_id: str = "") -> None:
        self.last_table = table
        if subroutine_id:
            self.activate(subroutine_id)
        self.cursor_changed.emit()

    def body_focused(self, subroutine_id: str) -> None:
        self.last_table = None
        self.activate(subroutine_id)
        self.cursor_changed.emit()

    def activate(self, subroutine_id: str) -> None:
        if subroutine_id not in self.blocks:
            return
        self.active_id = subroutine_id
        self.active_changed.emit(subroutine_id)

    def focus_subroutine(self, subroutine_id: str) -> None:
        if subroutine_id not in self.blocks:
            return
        self.activate(subroutine_id)
        table = self.blocks[subroutine_id].tables["declaration"]
        table.setCurrentIndex(table.model().index(0, 0))
        table.setFocus()
        self.ensureWidgetVisible(table, 20, 30)

    def body_cursor_changed(self, editor: InlineBodyEditor) -> None:
        if editor.hasFocus():
            position = editor.viewport().mapTo(self.content, editor.cursorRect().center())
            self.ensureVisible(position.x(), position.y(), 30, 45)
        self.cursor_changed.emit()

    def refresh_line_numbers(self) -> None:
        ordered_blocks = [self.content_layout.itemAt(index).widget() for index in range(self.content_layout.count())]
        ordered_blocks = [block for block in ordered_blocks if isinstance(block, RoutineBlock)]
        total_lines = sum(block.body.blockCount() for block in ordered_blocks)
        gutter_width = max([36, *[
            16 + block.body.fontMetrics().horizontalAdvance(str(total_lines)) for block in ordered_blocks
        ]])
        self.header_layout.setContentsMargins(gutter_width, 0, 0, 14)
        first_line = 1
        for block in ordered_blocks:
            block.body.set_line_number_origin(first_line, gutter_width)
            block.declarations_layout.setContentsMargins(gutter_width, 0, 0, 0)
            first_line += block.body.blockCount()
        self._refresh_breakpoint_markers()
        self.cursor_changed.emit()

    def set_statement_breakpoints(self, offsets: dict[str, set[int]]) -> None:
        self._statement_breakpoint_offsets = offsets
        self._refresh_breakpoint_markers()

    def _refresh_breakpoint_markers(self) -> None:
        for block in self.blocks.values():
            lines: set[int] = set()
            local_line = 1
            try:
                statements = self.document.get_subroutine(block.subroutine_id).statements
            except KeyError:
                statements = []
            for statement in statements:
                count = max(1, len(self.document.serializer.statement_source(statement).split("\n")))
                for offset in self._statement_breakpoint_offsets.get(statement.id, ()):
                    if offset < count:
                        lines.add(local_line + offset)
                local_line += count
            draft_lines = remap_line_numbers(block.commands.read_body(), block.body.toPlainText(), lines)
            block.body.set_breakpoint_lines({block.body.display_line_number(line - 1) for line in draft_lines})

    def sync_bodies(self) -> None:
        for block in self.blocks.values():
            block.body.sync()

    def try_sync_bodies(self) -> bool:
        try:
            self.sync_bodies()
        except (ValueError, KeyError) as error:
            self.validation_failed.emit(str(error))
            return False
        return True

    def submit(self) -> None:
        for table in self.tables.values():
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的单元格编辑")
        for block in self.blocks.values():
            block.submit()

    def refresh(self) -> None:
        assembly = self.commands.snapshot()
        existing_ids = {node.id for node in assembly.subroutines}
        for node_id in list(self.blocks):
            if node_id not in existing_ids:
                block = self.blocks.pop(node_id)
                if self.last_table in block.tables.values():
                    self.last_table = None
                block.body.timer.stop()
                self.content_layout.removeWidget(block)
                block.hide()
                block.deleteLater()
        for position, routine in enumerate(assembly.subroutines, 1):
            if routine.id not in self.blocks:
                self.blocks[routine.id] = RoutineBlock(self, routine.id)
            block = self.blocks[routine.id]
            if self.content_layout.indexOf(block) != position:
                self.content_layout.insertWidget(position, block)
            block.refresh()
        for table in self.tables.values():
            table.refresh_from_document()
        self.tables["global_variables"].setVisible(bool(assembly.global_variables))
        if self.active_id not in self.blocks:
            self.active_id = next(iter(self.blocks), "")
        self.refresh_line_numbers()

    def add_row(self, section: str) -> None:
        self.submit()
        table = self.tables.get(section)
        if table is None and self.active_id in self.blocks:
            table = self.blocks[self.active_id].tables.get(section)
        if table is None:
            raise ValueError("请先选择或新建一个子程序")
        table.add_row()
        self.ensureWidgetVisible(table, 20, 30)

    def add_subroutine(self) -> str:
        self.submit()
        node_id = self.commands.add_subroutine()
        self.refresh()
        self.document_changed.emit()
        self.focus_subroutine(node_id)
        return node_id

    def delete_subroutine(self, subroutine_id: str) -> None:
        self.submit()
        if self.commands.delete_subroutine(subroutine_id):
            self.refresh()
            self.document_changed.emit()
            self.active_changed.emit(self.active_id)

    def stop_timers(self) -> None:
        for block in self.blocks.values():
            block.body.timer.stop()
