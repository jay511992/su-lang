from __future__ import annotations

from difflib import SequenceMatcher
from math import ceil

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QLayout, QScrollArea, QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from ui.code_editor import CodeEditor
from ui.editor_geometry import FLOW_END_STEM_LENGTH
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView

DECLARATION_TABLE_SPACING = 6
ROUTINE_COLLAPSED_BOTTOM_SPACING = 8


class StructuredLineNumberArea(QWidget):
    """表格模式共享的行号、断点和折叠栏。"""

    def __init__(self, owner: StructuredCodeEditor):
        super().__init__(owner.content)
        self.owner = owner
        self.setObjectName("StructuredLineNumberArea")
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.hide()

    def refresh(self) -> None:
        """让共享栏覆盖内容区左侧的统一行号槽位。"""
        width = self.owner._gutter_width
        left = self.owner.content_layout.contentsMargins().left()
        # 共享栏是内容页的直接子控件，正文则位于子程序块内部；让共享栏
        # 主动跟随正文字体和配色，行号的字号、基线和正文保持一致。
        blocks = self.owner._ordered_routine_blocks()
        if blocks:
            body = blocks[0].body
            self.setFont(body.font())
            self.setPalette(body.palette())
        self.setGeometry(QRect(left, 0, width, self.owner.content.height()))
        self.setVisible(width > 0)
        self.raise_()
        self.update()

    def body_viewport_origin(self, body: CodeEditor) -> QPoint:
        """返回正文 viewport 左上角在共享栏中的可靠坐标。"""
        # QWidget.mapTo() 对非直接父子控件的行为依赖平台；Windows 原生
        # 后端会把结果保留在窗口坐标中，导致 y 偏移远超共享栏高度。
        # 使用全局坐标往返可正确处理两者共同祖先及外层滚动偏移。
        return self.mapFromGlobal(body.viewport().mapToGlobal(QPoint(0, 0)))

    def table_viewport_origin(self, table: StructureTableView) -> QPoint:
        """返回表格数据区左上角在共享栏中的坐标。"""
        return self.mapFromGlobal(table.viewport().mapToGlobal(QPoint(0, 0)))

    def routine_for_declaration_table(
        self,
        table: StructureTableView,
    ) -> RoutineBlock | None:
        """返回声明表格所属函数，非函数声明表返回空。"""
        if table.model().section != "declaration":
            return None
        return next(
            (
                block
                for block in self.owner._ordered_routine_blocks()
                if block.tables.get("declaration") is table
            ),
            None,
        )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), self.owner.content.palette().base())
        width = self.owner._gutter_width
        if width <= 0:
            painter.end()
            return
        for _kind, widget, first_line, _count in self.owner._line_number_segments:
            # 整个函数收起后逻辑行仍参与后续编号，但隐藏的参数、变量和
            # 正文不应继续绘制到共享行号栏。
            if not widget.isVisible():
                continue
            if isinstance(widget, CodeEditor):
                top_left = self.body_viewport_origin(widget)
                y_offset = top_left.y()
                clip = event.rect().intersected(
                    QRect(0, y_offset, width, widget.viewport().height())
                )
                if clip.isValid():
                    # ``paint_line_numbers_at`` 使用正文的字体度量计算基线，
                    # 共享 painter 也必须切换到同一个字体。
                    painter.save()
                    painter.setFont(widget.font())
                    widget.paint_line_numbers_at(painter, clip, width, y_offset)
                    painter.restore()
            else:
                self._paint_table_numbers(painter, event.rect(), widget, first_line, width)
        painter.end()

    def _paint_table_numbers(self, painter: QPainter, clip: QRect,
                             table, first_line: int, width: int) -> None:
        """在共享栏中绘制声明表格的行号，与正文行号右对齐。"""
        origin = self.table_viewport_origin(table)
        row_height = table.verticalHeader().defaultSectionSize()
        routine = self.routine_for_declaration_table(table)
        bodies = self.owner._ordered_routine_blocks()
        body = routine.body if routine is not None else (bodies[0].body if bodies else None)
        # 声明表与正文复用同一数字区域，确保新增宽度位于折叠图标右侧，
        # 不会把表格行号和函数折叠箭头一起向右推移。
        text_left, text_width = (
            body.line_number_text_geometry_for_width(width)
            if body is not None
            else (0, max(1, width))
        )
        painter.setPen(QColor("#858585"))
        for row in range(table.model().rowCount()):
            top = origin.y() + row * row_height
            if top + row_height < clip.top() or top > clip.bottom():
                continue
            number = str(first_line + row)
            painter.drawText(
                QRect(text_left, top, text_width, row_height),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                number,
            )
        if routine is not None and table.model().rowCount() > 0:
            # 函数级折叠与代码块使用同一个左栏槽位和同款箭头，声明行
            # 始终可见，因此收起后也能在原位置直接展开。
            middle = origin.y() + row_height // 2
            if clip.top() <= middle <= clip.bottom():
                routine.body._paint_fold_marker(
                    painter,
                    routine.body.fold_marker_right(width),
                    middle,
                    routine.collapsed,
                )

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        point = event.position().toPoint()
        for block in self.owner._ordered_routine_blocks():
            declaration = block.tables["declaration"]
            declaration_origin = self.table_viewport_origin(declaration)
            row_height = declaration.verticalHeader().defaultSectionSize()
            if (
                declaration.isVisible()
                and declaration_origin.y() <= point.y() < declaration_origin.y() + row_height
                and point.x() >= block.body.fold_marker_hit_start(self.width())
            ):
                self.owner.set_routine_collapsed(block.subroutine_id, not block.collapsed)
                event.accept()
                return
            body = block.body
            if not body.isVisible():
                continue
            top_left = self.body_viewport_origin(body)
            local_y = point.y() - top_left.y()
            if local_y < 0 or local_y >= body.viewport().height():
                continue
            row = body.block_number_at_y(local_y)
            if row < 0:
                continue
            if body.flow_folding_enabled() and point.x() >= body.fold_marker_hit_start(self.width()):
                body.toggle_flow_fold(row)
            elif body._show_breakpoint_gutter:
                body.breakpoint_requested.emit(body.display_line_number(row))
            event.accept()
            return
        event.accept()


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


class PlainBodyEditor(CodeEditor):
    """子程序正文的普通代码编辑框，声明区仍由表格控件负责。"""

    activated = Signal()
    draft_changed = Signal()
    committed = Signal()
    validation_failed = Signal(str)

    def __init__(
        self,
        commands: SubroutineEditor,
        syntax_registry: SyntaxRegistry | None = None,
        *,
        embedded: bool = False,
        source_file_id: str = "",
    ):
        # 正文仍使用普通文本编辑交互，但保留轻量代码块连接线和折叠标记。
        super().__init__(syntax_registry, show_flow_guides=True)
        self.commands = commands
        self._source_context_file_id = str(source_file_id)
        self._embedded_in_structured_editor = bool(embedded)
        self.set_completion_entries((syntax_registry or build_syntax_registry()).completion_entries())
        self.delegate_history = True
        self.setObjectName("PlainBodyEditor")
        self.setAccessibleName("子程序代码正文")
        self._fitting_embedded_content = False
        # 表格模式正文按全部可见代码行增高，内部不产生滚动；超出窗口的
        # 整个代码页统一由外层滚动，行号、声明表格和正文保持同一位置。
        if self._embedded_in_structured_editor:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # 文档边距四边统一，用于流程线槽位会同时给正文首尾留出多余空白。
            # 嵌入正文改为通过 viewport 左边距保留流程线槽位，边距归零消除首尾空隙。
            self.document().setDocumentMargin(0)
            # 自动换行会在控件显示或外层滚动条出现后再次排版；只监听控件
            # resize 会漏掉这次变化，留下几像素的隐藏内部滚动范围。
            self.document().documentLayout().documentSizeChanged.connect(
                self.fit_embedded_content
            )
        self._baseline = commands.read_body()
        self.setPlainText(self._baseline)
        self.refresh_source_statement_mapping()
        self.document().setModified(False)
        self.blockCountChanged.connect(self.fit_embedded_content)
        self.flow_layout_changed.connect(self.fit_embedded_content)
        self.textChanged.connect(self._on_text_changed)

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        super().apply_editor_settings(settings)
        if self._embedded_in_structured_editor:
            self.document().setDocumentMargin(0)
        self.fit_embedded_content()

    def _visible_document_height(self) -> float:
        """返回 Qt 实际排版后的可见文本块总高度。"""
        height = 0.0
        block = self.document().firstBlock()
        while block.isValid():
            if block.isVisible():
                height += self.blockBoundingRect(block).height()
            block = block.next()
        return max(float(self.fontMetrics().lineSpacing()), height)

    def _flow_exit_overhang(self) -> int:
        """为末尾“如果结束”的出口箭头预留表格正文高度。"""
        block = self.document().lastBlock()
        while block.isValid() and not block.text().strip():
            block = block.previous()
        if not block.isValid() or block.blockNumber() >= len(self._flow_layout.rows):
            return 0
        row = self._flow_layout.rows[block.blockNumber()]
        return FLOW_END_STEM_LENGTH + 4 if row.role == "tail" and row.command == "如果结束" else 0

    def fit_embedded_content(self, *_args) -> None:
        """让表格正文完整容纳所有可见代码行，不保留内部滚动范围。"""
        if not self._embedded_in_structured_editor or self._fitting_embedded_content:
            return
        self._fitting_embedded_content = True
        try:
            margins = self.contentsMargins()
            target_height = ceil(
                self._visible_document_height()
                + self._flow_exit_overhang()
                + margins.top() + margins.bottom() + 2
            )
            if self.height() != target_height:
                self.setFixedHeight(target_height)
            if self.verticalScrollBar().value():
                self.verticalScrollBar().setValue(0)
        finally:
            self._fitting_embedded_content = False

    def setPlainText(self, text: str) -> None:
        super().setPlainText(text)
        self.fit_embedded_content()

    def refresh_source_statement_mapping(self) -> None:
        """按正文序列化顺序建立语句 ID 到物理行的映射。"""
        statement_ids: dict[int, str] = {}
        row = 0
        for statement in self.commands.snapshot().statements:
            source = self.commands.document.serializer.statement_source(statement)
            statement_ids[row] = statement.id
            row += max(1, len(source.split("\n")))
        self.set_source_mapping_context(
            self._source_context_file_id or self.commands.node_id,
            statement_ids=statement_ids,
        )

    def resizeEvent(self, event) -> None:
        width_changed = event.oldSize().width() != event.size().width()
        super().resizeEvent(event)
        if width_changed:
            self.fit_embedded_content()

    def wheelEvent(self, event) -> None:
        if self._embedded_in_structured_editor:
            # 表格正文完整展开，滚轮必须继续传给外层代码页，不能因 Qt
            # 排版过程中的临时滚动范围而在正文内部上下移动。
            self.verticalScrollBar().setValue(0)
            event.ignore()
            return
        super().wheelEvent(event)

    @property
    def pending(self) -> bool:
        return self.toPlainText() != self._baseline

    def _on_text_changed(self) -> None:
        self.draft_changed.emit()

    def sync(self) -> bool:
        # 编辑时允许先输入行尾空格；提交时再清理未形成代码内容的空格。
        trimmed = self.trim_trailing_whitespace()
        if not self.pending:
            if trimmed:
                self.document().clearUndoRedoStacks()
                self.document().setModified(False)
            return False
        if self.commands.read_body() != self._baseline:
            raise ValueError("代码正文已被其他操作修改，当前草稿仍保留；请先复制草稿再重新载入")
        draft = self.toPlainText()
        if self._embedded_in_structured_editor:
            # 表格正文允许用户直接编辑结构化命令名；提交回源码时补回
            # 易语言流程命令前导点，普通独立源码编辑器保持原文不变。
            draft = self.commands.document.serializer.normalize_table_flow_source(draft)
        changed = self.commands.replace_body(draft)
        if draft != self.toPlainText():
            self.setPlainText(draft)
        self._baseline = draft
        self.refresh_source_statement_mapping()
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        if changed:
            self.committed.emit()
        return changed

    def refresh(self) -> None:
        if self.pending:
            return
        text = self.commands.read_body()
        if text == self._baseline:
            return
        position = self.textCursor().position()
        self.setPlainText(text)
        cursor = self.textCursor()
        cursor.setPosition(min(position, self.document().characterCount() - 1))
        self.setTextCursor(cursor)
        self.document().setModified(False)
        # ``setPlainText`` 会清理非空行尾随空白，基线必须跟随实际文本。
        self._baseline = self.toPlainText()
        self.refresh_source_statement_mapping()

    def stop_deferred_updates(self) -> None:
        super().stop_deferred_updates()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.activated.emit()


class RoutineBlock(QWidget):
    def __init__(self, owner: StructuredCodeEditor, subroutine_id: str, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(owner.content)
        self.owner = owner
        self.subroutine_id = subroutine_id
        self.commands = SubroutineEditor(owner.document, subroutine_id)
        self.setObjectName("RoutineBlock")
        self._collapsed = False
        self.tables: dict[str, StructureTableView] = {}
        layout = QVBoxLayout(self)
        self.block_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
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
            table.apply_editor_settings(owner.editor_settings)
            table.focused.connect(lambda table_ref, node_id=subroutine_id: owner.table_focused(table_ref, node_id))
            table.draft_changed.connect(owner.draft_changed)
            table.position_changed.connect(lambda table_ref=table: self._selected(table_ref))
            model.changed.connect(self._table_changed)
            model.validation_failed.connect(owner.validation_failed)
            self.tables[section] = table
            declarations_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(declarations)
        self.body = PlainBodyEditor(
            self.commands,
            syntax_registry,
            embedded=True,
            source_file_id=owner.source_file_id,
        )
        self.body.apply_editor_settings(owner.editor_settings)
        self.body.activated.connect(lambda: owner.body_focused(subroutine_id))
        self.body.history_requested.connect(owner.history_requested)
        self.body.breakpoint_requested.connect(
            lambda line: owner.breakpoint_requested.emit(
                subroutine_id, line - self.body.display_line_number(0) + 1
            )
        )
        self.body.cursorPositionChanged.connect(lambda: owner.body_cursor_changed(self.body))
        self.body.blockCountChanged.connect(owner.refresh_line_numbers)
        self.body.updateRequest.connect(lambda *_args: owner.shared_line_number_area.update())
        self.body.flow_layout_changed.connect(lambda: owner._commit_body_layout(self))
        self.body.flow_layout_changed.connect(owner.shared_line_number_area.update)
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

    @property
    def collapsed(self) -> bool:
        """返回当前函数是否只显示声明行。"""
        return self._collapsed

    def _apply_collapsed_state(self, collapsed: bool) -> None:
        """仅更新函数可见状态，外层负责原子提交布局。"""
        self._collapsed = bool(collapsed)
        self.update_visibility()

    def update_layout_margins(self, gutter_width: int) -> None:
        """同步共享行号栏宽度，并为已收起函数保留底部间距。"""
        bottom = ROUTINE_COLLAPSED_BOTTOM_SPACING if self._collapsed else 0
        self.block_layout.setContentsMargins(max(0, gutter_width), 0, 0, bottom)

    def update_visibility(self) -> None:
        # 收起后只剩函数声明表；在函数块内部保留底部空白，使下一函数
        # 不会紧贴当前声明，同时继续作为同一次原子布局提交的一部分。
        self.update_layout_margins(self.owner._gutter_width)
        for section in ("parameters", "variables"):
            self.tables[section].setVisible(
                not self._collapsed and self.tables[section].model().rowCount() > 0
            )
        self.body.setVisible(not self._collapsed)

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

    def __init__(self, document: ProjectDocument, assembly_id: str, parent=None,
                 syntax_registry: SyntaxRegistry | None = None,
                 editor_settings: EditorSettings | None = None,
                 source_file_id: str = ""):
        super().__init__(parent)
        self.document = document
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.editor_settings = (editor_settings or EditorSettings.defaults()).normalized()
        self.assembly_id = assembly_id
        self.source_file_id = str(source_file_id)
        self.commands = AssemblyEditor(document, assembly_id)
        self.active_id = ""
        self.last_table: StructureTableView | None = None
        self.blocks: dict[str, RoutineBlock] = {}
        self._statement_breakpoint_offsets: dict[str, set[int]] = {}
        self._line_number_segments: list[
            tuple[str, StructureTableView | CodeEditor, int, int]
        ] = []
        self._completion_entries = tuple(self.syntax_registry.completion_entries())
        self._project_symbols_by_routine: dict[str, EditorSymbolSet] = {}
        self._committing_body_layout = False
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
        self.content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._gutter_width = 0
        self.shared_line_number_area = StructuredLineNumberArea(self)
        self.shared_line_number_area.setFont(
            QFont(self.editor_settings.font_family, self.editor_settings.font_size)
        )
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
            table.apply_editor_settings(self.editor_settings)
            table.draft_changed.connect(self.draft_changed)
            table.focused.connect(lambda table_ref: self.table_focused(table_ref))
            model.changed.connect(self._assembly_changed)
            model.validation_failed.connect(self.validation_failed)
            table.position_changed.connect(lambda table_ref=table: self._assembly_selected(table_ref))
            self.tables[section] = table
            header_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        self.content_layout.addWidget(assembly_header)
        # 末尾的弹性空间吸收外层视口的多余高度，避免 RoutineBlock 被拉伸后
        # 其声明表格在块内居中，导致正文首尾出现不对称的空白行。
        self.content_layout.addStretch(1)
        self.setWidget(self.content)
        self.refresh()

    @property
    def pending(self) -> bool:
        return any(block.body.pending for block in self.blocks.values()) or any(
            table.cell_delegate.pending for table in self._all_tables()
        )

    def _all_tables(self) -> list[StructureTableView]:
        """返回程序集与全部子程序的结构化声明表格。"""
        return list(self.tables.values()) + [
            table
            for block in self.blocks.values()
            for table in block.tables.values()
        ]

    def set_completion_entries(self, entries) -> None:
        """把统一候选项同步到所有子程序正文编辑框。"""
        self._completion_entries = tuple(entries)
        for block in self.blocks.values():
            block.body.set_completion_entries(entries)

    def set_project_symbols(self, symbols_by_routine: dict[str, EditorSymbolSet]) -> None:
        """按子程序作用域同步参数、局部变量和其余项目符号。"""
        self._project_symbols_by_routine = dict(symbols_by_routine)
        for routine_id, block in self.blocks.items():
            block.body.set_project_symbols(self._project_symbols_by_routine.get(routine_id))

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """把全局编辑器设置同步到正文、行号和所有声明表格。"""
        self.editor_settings = settings.normalized()
        self.shared_line_number_area.setFont(
            QFont(self.editor_settings.font_family, self.editor_settings.font_size)
        )
        for table in self._all_tables():
            table.apply_editor_settings(self.editor_settings)
        for block in self.blocks.values():
            block.body.apply_editor_settings(self.editor_settings)
        self.refresh_line_numbers()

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

    def set_routine_collapsed(self, subroutine_id: str, collapsed: bool) -> bool:
        """设置单个函数的收起状态，并在一次绘制前完成全部布局。"""
        block = self.blocks.get(subroutine_id)
        if block is None or block.collapsed == bool(collapsed):
            return False
        updates_enabled = self.updatesEnabled()
        if updates_enabled:
            self.setUpdatesEnabled(False)
        try:
            block._apply_collapsed_state(collapsed)
            self._commit_body_layout(block)
        finally:
            if updates_enabled:
                self.setUpdatesEnabled(True)
        self.viewport().update()
        self.content.update()
        return True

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

    def body_cursor_changed(self, editor: PlainBodyEditor) -> None:
        if editor.hasFocus():
            position = editor.viewport().mapTo(self.content, editor.cursorRect().center())
            self.ensureVisible(position.x(), position.y(), 30, 45)
            self.shared_line_number_area.update()
        self.cursor_changed.emit()

    def _ordered_routine_blocks(self) -> list[RoutineBlock]:
        """按内容布局顺序返回所有子程序块。"""
        return [
            widget for widget in (
                self.content_layout.itemAt(index).widget()
                for index in range(self.content_layout.count())
            )
            if isinstance(widget, RoutineBlock)
        ]

    def refresh_shared_line_numbers(self) -> None:
        """刷新共享行号栏的覆盖位置和绘制内容。"""
        self.shared_line_number_area.refresh()

    def _commit_body_layout(self, block: RoutineBlock) -> None:
        """在绘制前一次性提交折叠引起的正文与外层布局变化。"""
        if self._committing_body_layout:
            return
        self._committing_body_layout = True
        updates_enabled = self.updatesEnabled()
        if updates_enabled:
            # 折叠会同时改变正文、函数块、后续函数位置和外层滚动范围。
            # 暂停绘制直到这些几何信息全部稳定，避免中间空白帧闪现。
            self.setUpdatesEnabled(False)
        try:
            block.block_layout.invalidate()
            block.block_layout.activate()
            block.updateGeometry()
            self.content_layout.invalidate()
            self.content_layout.activate()
            self.content.updateGeometry()
            # QScrollArea 通过布局请求重算内容尺寸和滚动条；在当前点击
            # 调用内处理该请求，避免把最终状态推迟到下一次界面刷新。
            QCoreApplication.sendPostedEvents(self, QEvent.Type.LayoutRequest)
            self.refresh_shared_line_numbers()
        finally:
            if updates_enabled:
                self.setUpdatesEnabled(True)
            self._committing_body_layout = False
        self.viewport().update()
        self.content.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refresh_shared_line_numbers()

    def _collect_line_segments(self) -> list[tuple[str, StructureTableView | CodeEditor, int]]:
        """按内容布局顺序收集共享行号栏需要覆盖的表格与正文段。"""
        ordered_blocks = self._ordered_routine_blocks()
        segments: list[tuple[str, StructureTableView | CodeEditor, int]] = []
        for section in ("assembly", "global_variables"):
            table = self.tables[section]
            if table.model().rowCount() > 0:
                segments.append(("table", table, table.model().rowCount()))
        for block in ordered_blocks:
            for section in ("declaration", "parameters", "variables"):
                table = block.tables[section]
                if table.model().rowCount() > 0:
                    segments.append(("table", table, table.model().rowCount()))
            segments.append(("body", block.body, block.body.blockCount()))
        return segments

    def refresh_line_numbers(self) -> None:
        segments = self._collect_line_segments()
        ordered_blocks = self._ordered_routine_blocks()
        total_lines = sum(count for _kind, _widget, count in segments)
        gutter_visible = any(
            block.body._show_line_numbers
            or block.body._show_breakpoint_gutter
            or block.body.flow_folding_enabled()
            for block in ordered_blocks
        )
        widths = [
            block.body.required_line_number_width(
                max(0, total_lines - block.body.display_line_number(0))
            )
            for block in ordered_blocks
        ]
        gutter_width = max(widths, default=0) if gutter_visible else 0
        self._gutter_width = gutter_width
        self.header_layout.setContentsMargins(gutter_width, 0, 0, 14)
        first_line = 1
        self._line_number_segments = []
        for kind, widget, count in segments:
            self._line_number_segments.append((kind, widget, first_line, count))
            if isinstance(widget, StructureTableView):
                widget.set_line_number_origin(first_line)
            else:
                widget.set_line_number_origin(first_line, gutter_width)
                widget.set_external_line_number_area(True, gutter_width)
            first_line += count
        for block in ordered_blocks:
            # 共享行号栏占据子程序块的左侧；正文自身只保留流程线槽位，
            # 避免正文再次叠加一段行号空白。
            block.update_layout_margins(gutter_width)
            block.declarations_layout.setContentsMargins(0, 0, 0, 0)
        self.refresh_shared_line_numbers()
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
        self.shared_line_number_area.update()

    def focus_statement(self, statement_id: str, source_line: int = 0) -> None:
        """Activate the routine and focus the structured body containing a statement."""
        owner = next((routine for assembly in self.document.program.assemblies
                      for routine in assembly.subroutines
                      if any(statement.id == statement_id for statement in routine.statements)), None)
        if owner is None or owner.id not in self.blocks:
            return
        self.set_routine_collapsed(owner.id, False)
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
            block.body.set_completion_entries(self._completion_entries)
            block.body.set_project_symbols(self._project_symbols_by_routine.get(routine.id))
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
            self.set_routine_collapsed(self.active_id, False)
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
