from __future__ import annotations

from difflib import SequenceMatcher
from math import ceil

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QTextCursor
from PySide6.QtWidgets import QScrollArea, QVBoxLayout, QWidget

from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from ui.code_editor import CodeEditor
from ui.inline_parameters import (
    InlineParameterPanel,
    format_parameter_invocation,
    parse_parameter_invocation,
)
from ui.structured_body import InlineBodyEditor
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


class LegacyInlineBodyEditor(CodeEditor):
    activated = Signal()
    draft_changed = Signal()
    committed = Signal()
    validation_failed = Signal(str)

    def __init__(self, commands: SubroutineEditor, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(syntax_registry, show_flow_guides=True)
        self.commands = commands
        # 行内正文编辑器也必须使用完整语法注册表；此前只有源码页注入
        # 候选，导致表格模式输入命令时没有下拉提示。
        self.set_completion_entries((syntax_registry or build_syntax_registry()).completion_entries())
        self.delegate_history = True
        self.setObjectName("InlineBodyEditor")
        self.setAccessibleName("子程序代码正文")
        self._parameter_panel = InlineParameterPanel(self)
        self._parameter_panel.applied.connect(self._apply_parameter_values)
        self.setPlaceholderText("")
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._baseline = self._document_text()
        self._longest_line_width = 0
        self._longest_line_number = -1
        self._width_scan_required = True
        self.setPlainText(self._baseline)
        self._refresh_flow_guides(immediate=True)
        self.document().setModified(False)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.try_sync)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(45)
        self._fit_timer.timeout.connect(self.fit_content)
        self.textChanged.connect(self._on_text_changed)
        # 行数变化会直接改变编辑框高度，立即刷新避免换行后短暂裁剪正文。
        self.blockCountChanged.connect(self._fit_on_block_count_changed)
        self.flow_layout_changed.connect(self._fit_after_flow_layout_changed)
        self.fit_content()

    def _document_text(self) -> str:
        return self.commands.read_body()

    @property
    def pending(self) -> bool:
        return self.toPlainText() != self._baseline

    def fit_content(self) -> None:
        # QPlainTextDocumentLayout 的 documentSize().height() 是块数量，
        # 不是像素值；使用编辑器行高计算正文所需的实际像素高度。
        document_margin = self.document().documentMargin()
        height = self.visible_block_count() * self.fontMetrics().lineSpacing() + document_margin * 2
        margins = self.contentsMargins()
        target_height = ceil(height) + margins.top() + margins.bottom() + 2
        if self.height() != target_height:
            self.setFixedHeight(target_height)
        if self._width_scan_required:
            self._recalculate_longest_line()
        target_width = max(0, self._longest_line_width + self.line_number_width() + 30)
        if self.minimumWidth() != target_width:
            self.setMinimumWidth(target_width)

    def _recalculate_longest_line(self) -> None:
        """完整扫描正文，更新最长行缓存；仅在缓存失效时调用。"""
        longest_width = 0
        longest_number = -1
        block = self.document().firstBlock()
        while block.isValid():
            width = self.fontMetrics().horizontalAdvance(block.text().expandtabs(4))
            if width >= longest_width:
                longest_width = width
                longest_number = block.blockNumber()
            block = block.next()
        self._longest_line_width = longest_width
        self._longest_line_number = longest_number
        self._width_scan_required = False

    def _update_longest_line_cache(self) -> None:
        """根据当前光标所在行增量更新宽度，必要时标记完整重算。"""
        if self._width_scan_required:
            return
        block = self.textCursor().block()
        block_number = block.blockNumber()
        width = self.fontMetrics().horizontalAdvance(block.text().expandtabs(4))
        if block_number == self._longest_line_number and width < self._longest_line_width:
            self._width_scan_required = True
        elif width >= self._longest_line_width:
            self._longest_line_width = width
            self._longest_line_number = block_number

    def _fit_on_block_count_changed(self, _count: int) -> None:
        """换行或删除整行后立即重新计算编辑框高度。"""
        self._width_scan_required = True
        self._fit_timer.stop()
        self.fit_content()

    def setPlainText(self, text: str) -> None:
        """程序化载入正文后同步刷新尺寸，避免等待延迟定时器。"""
        self._width_scan_required = True
        self._parameter_panel.hide()
        self._parameter_panel_row = -1
        super().setPlainText(text)
        if hasattr(self, "_fit_timer"):
            self._fit_timer.stop()
            self.fit_content()

    def _schedule_fit_content(self) -> None:
        self._fit_timer.start()

    def _fit_after_flow_layout_changed(self) -> None:
        """折叠状态变化后立即收紧编辑框，避免短暂保留旧高度。"""
        self._fit_timer.stop()
        self.fit_content()

    def toggle_parameter_panel(self, row: int) -> bool:
        """切换指定代码行的函数参数填写面板。"""
        invocation = self._parameter_invocations.get(row)
        if invocation is None:
            return False
        if self._parameter_panel.isVisible() and self._parameter_panel_row == row:
            self._parameter_panel.hide()
            self._parameter_panel_row = -1
            self.parameter_marker_area.update()
            return True
        block = self.document().findBlockByNumber(row)
        if not block.isValid():
            return False
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        anchor = self.mapToGlobal(QPoint(
            self.line_number_width() + self.flow_guide_width() + 8,
            max(0, top + self.fontMetrics().lineSpacing()),
        ))
        self._parameter_panel_row = row
        self._parameter_panel.open_for(invocation, row, anchor)
        self.parameter_marker_area.update()
        return True

    def _apply_parameter_values(self, payload, values) -> None:
        row, _invocation = payload
        block = self.document().findBlockByNumber(row)
        if not block.isValid():
            return
        current = parse_parameter_invocation(block.text())
        if current is None:
            return
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self._completion_input = True
        try:
            cursor.insertText(format_parameter_invocation(current, values))
        finally:
            self._completion_input = False
        self.setTextCursor(cursor)
        self._parameter_panel_row = -1
        self.parameter_marker_area.update()
        self._refresh_flow_guides(immediate=True)

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_content()

    def _on_text_changed(self) -> None:
        self._update_longest_line_cache()
        self._schedule_fit_content()
        self.timer.start()
        self.draft_changed.emit()

    def stop_deferred_updates(self) -> None:
        super().stop_deferred_updates()
        self._fit_timer.stop()
        self.timer.stop()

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
            self._refresh_extra_selections(include_current=False)

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor("#1e1e1e"))
        width = self.line_number_area.width()
        painter.setPen(QColor("#39393c"))
        painter.drawLine(width - 1, event.rect().top(), width - 1, event.rect().bottom())
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible():
                painter.setPen(QColor("#707074"))
                if self.display_line_number(block_number) in self._breakpoint_lines:
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(5, top + 4, 10, 10)
                    painter.setPen(QColor("#707074"))
                text_left, text_width = self.line_number_text_geometry()
                painter.drawText(text_left, top, text_width, self.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight,
                                 str(self.display_line_number(block.blockNumber())))
                if block_number in self._flow_layout.fold_ranges:
                    self._paint_fold_marker(
                        painter,
                        width - 4,
                        top + self.fontMetrics().height() // 2,
                        block_number in self._collapsed_flow_starts,
                    )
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
        self._refresh_flow_guides(immediate=True)
        self.fit_content()


class RoutineBlock(QWidget):
    def __init__(self, owner: StructuredCodeEditor, subroutine_id: str, syntax_registry: SyntaxRegistry | None = None):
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
            table = StructureTableView(model, declarations, syntax_registry)
            table.focused.connect(lambda table_ref, node_id=subroutine_id: owner.table_focused(table_ref, node_id))
            table.draft_changed.connect(owner.draft_changed)
            table.position_changed.connect(lambda table_ref=table: self._selected(table_ref))
            model.changed.connect(self._table_changed)
            model.validation_failed.connect(owner.validation_failed)
            self.tables[section] = table
            declarations_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(declarations)
        self.body = InlineBodyEditor(self.commands, syntax_registry)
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

    def __init__(self, document: ProjectDocument, assembly_id: str, parent=None, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(parent)
        self.document = document
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.assembly_id = assembly_id
        self.commands = AssemblyEditor(document, assembly_id)
        self.active_id = ""
        self.last_table = None
        self.blocks: dict[str, RoutineBlock] = {}
        self._statement_breakpoint_offsets: dict[str, set[int]] = {}
        self.setObjectName("StructuredCodeEditor")
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        # 表格模式正文在自身区域内完成布局，外层只保留纵向滚动，避免
        # 流程线或固定表格列把整个代码页撑出横向滚动条。
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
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
            table = StructureTableView(model, assembly_header, self.syntax_registry)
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
        if self.active_id == subroutine_id:
            # 正文编辑区会在获得焦点和光标移动时重复请求激活；
            # 当前子程序未改变时无需重建导航和补全候选，避免点击造成卡顿。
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
            24 + block.body.fontMetrics().horizontalAdvance(str(total_lines))
            + CodeEditor.fold_marker_gutter_width()
            for block in ordered_blocks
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

    def focus_statement(self, statement_id: str, source_line: int = 0) -> None:
        """Activate the routine and focus the structured body containing a statement."""
        owner = next((routine for assembly in self.document.program.assemblies
                      for routine in assembly.subroutines
                      if any(statement.id == statement_id for statement in routine.statements)), None)
        if owner is None or owner.id not in self.blocks:
            return
        self.activate(owner.id)
        block = self.blocks[owner.id]
        local_line = 1
        try:
            code_file = self.document.code_file_for_node(self.assembly_id)
            ranges = self.document.get_statement_line_ranges(code_file.id) if code_file is not None else {}
            if source_line:
                routine_line_start = min((ranges.get(statement.id, (source_line, source_line))[0]
                                          for statement in owner.statements), default=source_line)
                local_line = max(1, source_line - routine_line_start + 1)
        except (AttributeError, KeyError, ValueError):
            pass
        editor = block.body
        text_block = editor.document().findBlockByLineNumber(local_line - 1)
        if text_block.isValid():
            cursor = editor.textCursor()
            cursor.setPosition(text_block.position())
            editor.setTextCursor(cursor)
            editor.ensureCursorVisible()
            editor.setFocus(Qt.FocusReason.OtherFocusReason)
        self.ensureWidgetVisible(block, 20, 30)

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
                self.blocks[routine.id] = RoutineBlock(self, routine.id, self.syntax_registry)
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
            block.body.stop_deferred_updates()
