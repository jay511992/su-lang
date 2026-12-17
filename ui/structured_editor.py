from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from difflib import SequenceMatcher

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QLayout,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QVBoxLayout,
    QWidget,
)

from model.ast import Assembly, Subroutine
from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from ui.code_editor import CodeEditor
from ui.declaration_empty_hint import DeclarationEmptyHint
from ui.editor_geometry import LINE_NUMBER_TRAILING_PADDING
from ui.subroutine_body_editor import PlainBodyEditor
from ui.table_background_selection import BackgroundTableGesture
from ui.table_editor import create_section_editor
from ui.table_models import TABLE_COLUMNS
from ui.table_view import StructureTableView
from ui.text_ranges import qt_character_offset

# 程序集/类成员、函数名/参数保持相接；局部变量属于独立声明区，
# 只在变量表前保留纵向间距。
ASSEMBLY_TABLE_SPACING = 0
ROUTINE_VARIABLE_TOP_SPACING = 4
ROUTINE_COLLAPSED_BOTTOM_SPACING = 8


class StructuredLineNumberArea(QWidget):
    """表格模式共享的行号、断点和折叠栏。"""

    def __init__(self, owner: StructuredCodeEditor):
        super().__init__(owner.content)
        self.owner = owner
        self.setObjectName("StructuredLineNumberArea")
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self._mouse_press_position = QPoint()
        self._mouse_press_global_position = QPoint()
        self._mouse_dragged = False
        self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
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

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        ordered_blocks = self.owner._ordered_routine_blocks()
        declaration_blocks = {block.tables["declaration"]: block for block in ordered_blocks}
        first_body = ordered_blocks[0].body if ordered_blocks else None
        # 共享栏和正文使用同一套调色板；不能直接读取外层内容页的颜色，
        # 否则用户切换编辑器配色后，行号栏会出现一条独立的背景色带。
        body_palette = next(
            (
                widget.viewport().palette()
                for _kind, widget, _first_line, _count in self.owner._line_number_segments
                if isinstance(widget, CodeEditor) and widget.isVisible()
            ),
            self.owner.content.palette(),
        )
        painter.fillRect(event.rect(), body_palette.base())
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
                    widget.paint_line_numbers_at(
                        painter,
                        clip,
                        width,
                        y_offset,
                        widget.viewport().palette().base().color(),
                    )
                    painter.restore()
            else:
                origin = self.table_viewport_origin(widget)
                if origin.y() <= event.rect().bottom() and origin.y() + widget.viewport().height() >= event.rect().top():
                    self._paint_table_numbers(
                        painter, event.rect(), widget, first_line, width,
                        origin, declaration_blocks.get(widget), first_body,
                    )
        painter.end()

    def _paint_table_numbers(self, painter: QPainter, clip: QRect,
                             table, first_line: int, width: int, origin: QPoint,
                             routine: RoutineBlock | None, first_body: CodeEditor | None) -> None:
        """在共享栏中绘制声明表格的行号，与正文行号右对齐。"""
        row_height = table.verticalHeader().defaultSectionSize()
        body = routine.body if routine is not None else first_body
        # 声明表与正文复用同一数字区域，确保新增宽度位于折叠图标右侧，
        # 不会把表格行号和函数折叠箭头一起向右推移。
        text_left, text_width = (
            body.line_number_text_geometry_for_width(width)
            if body is not None
            else (0, max(1, width))
        )
        painter.setPen(QColor(self.owner.editor_settings.line_number_foreground))
        first_row = max(0, (clip.top() - origin.y()) // row_height)
        last_row = min(table.model().rowCount(), (clip.bottom() - origin.y()) // row_height + 1)
        for row in range(first_row, last_row):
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

    def _route_click(self, point: QPoint) -> None:
        """处理未形成拖动的行号栏单击。"""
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
                body.breakpoint_requested.emit(body.source_line_number(row))
            return

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._mouse_press_position = event.position().toPoint()
        self._mouse_press_global_position = event.globalPosition().toPoint()
        self._mouse_dragged = False
        self._mouse_press_modifiers = event.modifiers()
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            was_dragged = self._mouse_dragged
            self._mouse_dragged = self._mouse_dragged or (
                event.position().toPoint() - self._mouse_press_position
            ).manhattanLength() >= QApplication.startDragDistance()
            if self._mouse_dragged and not was_dragged:
                self.owner._begin_background_mouse_selection_at(
                    self,
                    self._mouse_press_global_position,
                    self._mouse_press_modifiers,
                )
            if self._mouse_dragged:
                self.owner._move_background_mouse_selection(
                    event.globalPosition().toPoint()
                )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._mouse_dragged:
                self.owner._finish_background_mouse_selection(event)
            else:
                self._route_click(self._mouse_press_position)
        self._mouse_press_position = QPoint()
        self._mouse_press_global_position = QPoint()
        self._mouse_dragged = False
        self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
        super().mouseReleaseEvent(event)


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


class RoutineBlock(QWidget):
    def __init__(self, owner: StructuredCodeEditor, routine: Subroutine):
        super().__init__(owner.content)
        self.owner = owner
        subroutine_id = routine.id
        self.subroutine_id = subroutine_id
        self.commands = SubroutineEditor(owner.document, subroutine_id)
        self.setObjectName("RoutineBlock")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        owner.register_context_menu_widget(self)
        self._collapsed = False
        self.tables: dict[str, StructureTableView] = {}
        self._synchronizing_table_widths = False
        layout = QVBoxLayout(self)
        self.block_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        declarations = QWidget(self)
        owner._register_background_selection_widget(declarations)
        owner.register_context_menu_widget(declarations)
        declarations_layout = QVBoxLayout(declarations)
        self.declarations_layout = declarations_layout
        declarations_layout.setContentsMargins(36, 0, 0, 0)
        declarations_layout.setSpacing(0)
        self._variable_spacing = QSpacerItem(
            0, 0,
            QSizePolicy.Policy.Minimum,
            QSizePolicy.Policy.Fixed,
        )
        self._empty_declarations: DeclarationEmptyHint | None = None
        declarations_layout.addSpacerItem(self._variable_spacing)
        declaration = self.ensure_table("declaration")
        self._ensure_populated_tables(routine)
        declaration.set_enter_add_callback(
            lambda _target, _row, owner=owner, routine_id=subroutine_id:
            owner.add_row_for_routine(routine_id, "parameters", blank_name=True)
        )
        declaration.set_enter_insert_target(
            "parameters", self._reveal_parameter, target_position=self._parameter_count,
        )
        layout.addWidget(declarations)
        self.body = create_section_editor(
            "statements", self.commands, self, owner.syntax_registry,
            owner.editor_settings, owner,
            source_file_id=owner.source_file_id,
            read_only=owner.read_only,
        )
        self.body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.body.activated.connect(lambda: owner.body_focused(subroutine_id))
        self.body.call_clicked.connect(owner.call_clicked)
        self.body.history_requested.connect(owner.history_requested)
        self.body.breakpoint_requested.connect(
            lambda line: owner.breakpoint_requested.emit(
                subroutine_id, line - self.body.source_line_number(0) + 1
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
        owner._register_context_menu_descendants(self.body)
        self.update_visibility()

    def ensure_table(self, section: str) -> StructureTableView:
        """首次需要该声明区段时创建表格，并保持现有布局和事件规则。"""
        table = self.tables.get(section)
        if table is not None:
            return table
        owner = self.owner
        table = create_section_editor(
            section, self.commands, self.declarations_layout.parentWidget(), owner.syntax_registry,
            owner.editor_settings, owner, model_parent=self, read_only=owner.read_only,
        )
        table.setVisible(section == "declaration")
        model = table.model()
        model.before_edit = owner.try_sync_bodies
        table.focused.connect(lambda target: owner.table_focused(target, self.subroutine_id))
        table.draft_changed.connect(owner.draft_changed)
        table.position_changed.connect(lambda: self._selected(table))
        table.dimensions_changed.connect(self._synchronize_table_widths)
        model.changed.connect(self._table_changed)
        model.validation_failed.connect(owner.validation_failed)
        self.tables[section] = table
        index = {"declaration": 0, "parameters": 1, "variables": -1}[section]
        self.declarations_layout.insertWidget(index, table, 0, Qt.AlignmentFlag.AlignLeft)
        table.set_project_symbols(owner._table_project_symbols)
        owner._register_context_menu_descendants(table)
        self._synchronize_table_widths()
        return table

    def _ensure_populated_tables(self, routine: Subroutine) -> None:
        if routine.parameters:
            self.ensure_table("parameters")
        if routine.variables:
            self.ensure_table("variables")

    def _parameter_count(self) -> int:
        return len(self.commands._scope(self.owner.document.program).parameters)

    def _selected(self, table: StructureTableView) -> None:
        if not table.currentIndex().isValid():
            return
        self.owner.activate(self.subroutine_id)
        kind = {"declaration": "subroutine", "parameters": "parameter", "variables": "variable"}[table.model().section]
        self.owner.node_selected.emit(kind, table.model().node_id(table.currentIndex().row()))
        self.owner.cursor_changed.emit()

    def _reveal_parameter(self, _node_id: str, row: int) -> None:
        self.owner.set_routine_collapsed(self.subroutine_id, False)
        table = self.ensure_table("parameters")
        table.refresh_from_document()
        self.update_visibility()
        table.edit_from_end(table.model().index(row, 0))
        self.owner.ensureWidgetVisible(table, 20, 30)

    def _table_changed(self) -> None:
        self.update_visibility()
        self.owner._schedule_document_changed()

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
        parameters = self.tables.get("parameters")
        variables = self.tables.get("variables")
        parameters_visible = not self._collapsed and parameters is not None and parameters.model().rowCount() > 0
        variables_visible = not self._collapsed and variables is not None and variables.model().rowCount() > 0
        if parameters is not None:
            parameters.setVisible(parameters_visible)
        if variables is not None:
            variables.setVisible(variables_visible)
        self._variable_spacing.changeSize(
            0,
            ROUTINE_VARIABLE_TOP_SPACING if variables_visible else 0,
            QSizePolicy.Policy.Minimum,
            QSizePolicy.Policy.Fixed,
        )
        self._update_empty_declarations(parameters_visible, variables_visible)
        self.declarations_layout.invalidate()
        self.tables["declaration"].set_outer_border_sides(bottom=not parameters_visible)
        self.body.setVisible(not self._collapsed and not self.owner.declaration_only)

    def _update_empty_declarations(self, parameters_visible: bool, variables_visible: bool) -> None:
        if self.owner.read_only or self._collapsed or (parameters_visible and variables_visible):
            if self._empty_declarations is not None:
                self._empty_declarations.hide()
            return
        if self._empty_declarations is None:
            self._empty_declarations = DeclarationEmptyHint(self.declarations_layout.parentWidget())
            self._empty_declarations.setContentsMargins(0, 4, 0, 4)
            self.declarations_layout.addWidget(self._empty_declarations)
            self.owner.register_context_menu_widget(self._empty_declarations)
        missing = [
            (section, label) for section, label, visible in (
                ("parameters", "参数", parameters_visible), ("variables", "局部变量", variables_visible),
            ) if not visible
        ]
        self._empty_declarations.set_empty(True, label="、".join(label for _section, label in missing))
        self._empty_declarations.set_add_actions(*(
            (f"新建{label}", lambda target=section: self.owner.add_row_for_routine(self.subroutine_id, target))
            for section, label in missing
        ))
        self._empty_declarations.show()

    def refresh(self, routine: Subroutine) -> None:
        self._ensure_populated_tables(routine)
        for table in self.tables.values():
            table.refresh_from_document()
        self._synchronize_table_widths()
        self.body.refresh()
        self.update_visibility()

    def _synchronize_table_widths(self) -> None:
        """让函数声明、参数和局部变量表共用参数组宽度。"""
        if self._synchronizing_table_widths:
            return
        # 空参数表尚未创建时，仍为声明组保留参数列的默认宽度。
        minimum_width = sum(column.width for column in TABLE_COLUMNS["parameters"])
        minimum_width += 2 * self.tables["declaration"].frameWidth()
        width = max(minimum_width, *(table.width() for table in self.tables.values()))
        self._synchronizing_table_widths = True
        try:
            for table in self.tables.values():
                table.set_uniform_width(width)
        finally:
            self._synchronizing_table_widths = False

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
    call_clicked = Signal(object)

    def __init__(self, document: ProjectDocument, assembly_id: str, parent=None,
                 syntax_registry: SyntaxRegistry | None = None,
                 editor_settings: EditorSettings | None = None,
                 source_file_id: str = "", active_subroutine_id: str = "",
                 lazy_routines: bool = False,
                 sections: tuple[str, ...] = (
                     "assembly", "declaration", "parameters", "variables", "statements",
                 ), *, read_only: bool = False, declaration_only: bool = False):
        super().__init__(parent)
        required_sections = ("assembly", "declaration", "parameters", "variables", "statements")
        if sections != required_sections:
            raise ValueError("代码文件缺少必需的程序集、函数声明或正文区段")
        self.document = document
        self.read_only = read_only
        self.declaration_only = declaration_only
        self.syntax_registry = syntax_registry or build_syntax_registry()
        # 统一使用已解析的注册表，避免传入可选类型继续向表格工厂传播。
        syntax_registry = self.syntax_registry
        self.editor_settings = (editor_settings or EditorSettings.defaults()).normalized()
        self.assembly_id = assembly_id
        self.source_file_id = str(source_file_id)
        self.commands = AssemblyEditor(document, assembly_id)
        self.active_id = str(active_subroutine_id)
        self._lazy_routines = bool(lazy_routines)
        self._show_all_routines = False
        self.last_table: StructureTableView | None = None
        self.blocks: dict[str, RoutineBlock] = {}
        self._statement_breakpoint_offsets: dict[str, set[int]] = {}
        self._line_number_segments: list[
            tuple[str, StructureTableView | CodeEditor, int, int]
        ] = []
        self._completion_entries = tuple(
            self.syntax_registry.completion_entries(flow_source_prefix=False)
        )
        self._completion_entries_by_routine: dict[str, tuple] = {}
        self._table_project_symbols: EditorSymbolSet | None = None
        self._completion_provider: Callable[[str], tuple[EditorSymbolSet, tuple]] | None = None
        self._committing_body_layout = False
        # 连续提交声明时只通知页面一次，避免失焦路径同步刷新整页导航。
        self._document_change_timer = QTimer(self)
        self._document_change_timer.setSingleShot(True)
        self._document_change_timer.timeout.connect(self.document_changed.emit)
        self._selection_anchor: tuple[StructureTableView | PlainBodyEditor, int] | None = None
        self._mouse_selection_anchor: tuple[StructureTableView | PlainBodyEditor, int] | None = None
        self._mouse_selection_managed = False
        self._composite_selection_active = False
        self._composite_selection_range: tuple[
            tuple[StructureTableView | PlainBodyEditor, int],
            tuple[StructureTableView | PlainBodyEditor, int],
        ] | None = None
        self.setObjectName("StructuredCodeEditor")
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        # 表格模式正文在自身区域内完成布局，外层只保留纵向滚动，避免
        # 流程线或固定表格列把整个代码页撑出横向滚动条。
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if declaration_only else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.content = QWidget()
        self.content.setObjectName("StructuredCodeContent")
        # 内容页必须随滚动视口伸展；最小宽度仍由表格列宽决定，避免窄窗口下
        # 正文被压缩到表格最小宽度之外而出现横向裁切。
        self.content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.content.setMinimumWidth(0)
        self.content.setMinimumHeight(0)
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._background_selection_widgets: set[QWidget] = set()
        self._background_gesture = BackgroundTableGesture(self)
        # 同一正文行内移动光标不会改变共享行号栏的当前行边框；缓存该位置，
        # 避免每个字符输入都触发共享栏整页重绘和外层滚动定位。
        self._last_body_cursor_key: tuple[PlainBodyEditor, int] | None = None
        self._context_menu_widgets: set[QWidget] = set()
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self._background_selection_widgets.add(self)
        self.installEventFilter(self)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 10, 0, 30)
        self.content_layout.setSpacing(0)
        # 允许内容页在窗口变窄时收缩到视口宽度；子控件仍通过各自的
        # minimumSizeHint 保留必要的表格列宽，外层只负责纵向滚动。
        self.content_layout.setSizeConstraint(QLayout.SizeConstraint.SetDefaultConstraint)
        self._gutter_width = 0
        self.shared_line_number_area = StructuredLineNumberArea(self)
        self._register_background_selection_widget(self.content)
        self._register_background_selection_widget(self.viewport())
        self._register_background_selection_widget(self.shared_line_number_area)
        self.register_context_menu_widget(self)
        self.register_context_menu_widget(self.content)
        self.register_context_menu_widget(self.viewport())
        self.register_context_menu_widget(self.shared_line_number_area)
        self.shared_line_number_area.setFont(
            QFont(self.editor_settings.font_family, self.editor_settings.font_size)
        )
        assembly_header = QWidget(self.content)
        self._register_background_selection_widget(assembly_header)
        self.register_context_menu_widget(assembly_header)
        header_layout = QVBoxLayout(assembly_header)
        self.header_layout = header_layout
        header_layout.setContentsMargins(36, 0, 0, 14)
        header_layout.setSpacing(ASSEMBLY_TABLE_SPACING)
        self.tables: dict[str, StructureTableView] = {}
        header_sections = () if self.declaration_only else ("assembly", "assembly_variables")
        for section in header_sections:
            table = create_section_editor(
                section, self.commands, assembly_header, self.syntax_registry,
                self.editor_settings, self, model_parent=self,
                read_only=self.read_only,
            )
            model = table.model()
            model.before_edit = self.try_sync_bodies
            if section == "assembly_variables" and self.commands._scope(self.document.program).is_class:
                table.setAccessibleName("类成员表")
            table.draft_changed.connect(self.draft_changed)
            table.focused.connect(lambda table_ref: self.table_focused(table_ref))
            model.changed.connect(self._assembly_changed)
            model.validation_failed.connect(self.validation_failed)
            table.position_changed.connect(lambda table_ref=table: self._assembly_selected(table_ref))
            if section == "assembly_variables":
                table.set_enter_insert_target(section, self._reveal_assembly_variable)
            self.tables[section] = table
            header_layout.addWidget(table, 0, Qt.AlignmentFlag.AlignLeft)
        assembly_table = self.tables.get("assembly")
        self._empty_assembly_variables: DeclarationEmptyHint | None = None
        if assembly_table is not None:
            assembly_table.set_enter_add_callback(
                lambda _target, _row: self._add_assembly_variable()
            )
            if not self.read_only:
                label = "类成员" if self.tables["assembly_variables"].model().columns[0].title == "类成员" else "程序集变量"
                self._empty_assembly_variables = DeclarationEmptyHint(assembly_header, label=label)
                self._empty_assembly_variables.setContentsMargins(0, 4, 0, 4)
                self._empty_assembly_variables.set_empty(True)
                self._empty_assembly_variables.set_add_actions((
                    f"新建{label}", lambda: self.add_row("assembly_variables"),
                ))
                header_layout.addWidget(self._empty_assembly_variables)
        self._update_header_table_seams()
        self.content_layout.addWidget(assembly_header)
        if self.declaration_only:
            assembly_header.hide()
        # 末尾的弹性空间吸收外层视口的多余高度，避免 RoutineBlock 被拉伸后
        # 其声明表格在块内居中，导致正文首尾出现不对称的空白行。
        self._empty_routines: DeclarationEmptyHint | None = None
        if not self.read_only:
            self._empty_routines = DeclarationEmptyHint(self.content, label="子程序")
            self._empty_routines.set_add_actions(("新建子程序", self.add_subroutine))
            self.content_layout.addWidget(self._empty_routines, 1)
            self._register_background_selection_widget(self._empty_routines)
        else:
            self.content_layout.addStretch(1)
        self.setWidget(self.content)
        self._register_context_menu_descendants(self)
        self.refresh()

    def _register_background_selection_widget(self, widget: QWidget) -> None:
        """监听编辑页容器的空白点击，统一退出页面级组合选区。"""
        self._background_selection_widgets.add(widget)
        widget.installEventFilter(self)

    def register_context_menu_widget(self, widget: QWidget) -> None:
        """让表格、正文和其视口统一转发右键菜单。"""
        if widget is None:
            return
        if widget in self._context_menu_widgets:
            return
        self._context_menu_widgets.add(widget)
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        widget.installEventFilter(self)

    def _register_context_menu_descendants(self, widget: QWidget) -> None:
        """递归接管编辑页子控件，覆盖表头、滚动条和空白子区域。"""
        self.register_context_menu_widget(widget)
        for child in widget.findChildren(QWidget):
            self.register_context_menu_widget(child)

    @staticmethod
    def _event_global_position(event) -> QPoint:
        """兼容 Qt 右键事件返回的 QPoint 与 QPointF。"""
        getter = getattr(event, "globalPosition", None)
        if callable(getter):
            position = getter()
        else:
            getter = getattr(event, "globalPos", None)
            if not callable(getter):
                return QPoint()
            position = getter()
        to_point = getattr(position, "toPoint", None)
        return to_point() if callable(to_point) else QPoint(position)

    def build_context_menu_for_widget(
        self, widget: QWidget, global_position: QPoint
    ) -> QMenu | None:
        """根据右键来源构造统一菜单，不直接进入模态菜单循环。"""
        if isinstance(widget, DeclarationEmptyHint) and widget.text():
            return widget.build_context_menu()
        table = self._table_for_any_widget(widget)
        body = None
        if table is None:
            block = self._routine_block_for_any_widget(widget)
            if block is not None:
                table = block.tables.get("declaration")
                if widget is block.body or block.body.isAncestorOf(widget):
                    body = block.body
        if table is None:
            focused = self.focusWidget()
            while focused is not None and focused is not self:
                if isinstance(focused, StructureTableView):
                    table = focused
                    break
                focused = focused.parentWidget()
        if table is None:
            table = self.last_table
        if table is not None:
            local = table.viewport().mapFromGlobal(global_position)
            return table.build_context_menu(local, body=body)
        else:
            fallback = self.tables.get("assembly")
            if fallback is None:
                return None
            return fallback.build_context_menu(QPoint(-1, -1))

    @staticmethod
    def _table_for_any_widget(widget: QWidget) -> StructureTableView | None:
        """按父级链查找右键所在的具体表格。"""
        current: QWidget | None = widget
        while current is not None:
            if isinstance(current, StructureTableView):
                return current
            current = current.parentWidget()
        return None

    def _show_context_menu(self, widget: QWidget, event) -> None:
        """在整个组合编辑页显示统一表格/代码菜单。"""
        if self.read_only:
            return
        global_position = self._event_global_position(event)
        menu = self.build_context_menu_for_widget(widget, global_position)
        if menu is not None:
            menu.exec(global_position)
            menu.deleteLater()

    def _routine_block_for_any_widget(self, widget: QWidget) -> RoutineBlock | None:
        """按父级链查找右键所在的函数块。"""
        current: QWidget | None = widget
        while current is not None and current is not self:
            if isinstance(current, RoutineBlock):
                return current
            current = current.parentWidget()
        return None

    def _clear_selection_from_background(self) -> None:
        """点击编辑页空白区域时清除选区并恢复普通光标状态。"""
        self._clear_composite_selection()
        self._selection_anchor = None
        self._mouse_selection_anchor = None
        self._mouse_selection_managed = False

    def _selection_segment_for_global(self, global_position: QPoint, *, nearest: bool = True):
        """返回命中的表格或正文段；拖选可按需延伸到距离最近的内容。"""
        segments = self._selection_segments()
        if not segments:
            return None
        y = global_position.y()
        # 拖选移动事件频率很高；每个候选段只做一次全局坐标转换，
        # 避免同一事件中重复 mapToGlobal 造成不必要的 Qt 对象分配。
        distances: list[tuple[int, StructureTableView | PlainBodyEditor]] = []
        for candidate in segments:
            top = candidate.mapToGlobal(QPoint(0, 0)).y()
            bottom = top + candidate.height()
            if top <= y < bottom:
                return candidate
            if nearest:
                distances.append((min(abs(y - top), abs(y - bottom)), candidate))
        return min(distances, key=lambda item: item[0])[1] if distances else None

    @property
    def _background_mouse_selection_source(self) -> QWidget | None:
        """兼容现有选择状态查询，手势状态由公共模块保存。"""
        return self._background_gesture.source

    def _begin_background_mouse_selection(self, watched, event) -> bool:
        """从编辑器任意空白控件开始一次页面级鼠标选择。"""
        if event.button() != Qt.MouseButton.LeftButton:
            return False
        return self._begin_background_mouse_selection_at(
            watched,
            self._event_global_position(event),
            event.modifiers(),
        )

    def _begin_background_mouse_selection_at(
        self,
        watched: QWidget,
        global_position: QPoint,
        modifiers: Qt.KeyboardModifier,
    ) -> bool:
        """按全局坐标开始一次页面级鼠标选择。"""
        segment = self._selection_segment_for_global(global_position, nearest=False)
        self._clear_selection_from_background()
        if segment is None:
            # 页面底部和块间空白只清除选区；不能把初次按下截断到末行。
            # 已从正文或表格开始的拖选仍使用最近段，保留拖到边界的行为。
            self.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        # 让页面持有空白区拖选的键盘焦点，后续删除直接作用于页面选区。
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._background_gesture.begin(watched, global_position, modifiers, segment)
        point = self._selection_point_from_global(segment, global_position)
        self.selection_mouse_press(segment, global_position, modifiers)
        self.selection_mouse_pressed(segment, global_position, modifiers)
        # 数据行右侧普通点击不显示临时行选区，超过拖动阈值后才选择；
        # 其他空白入口继续保留原有的锚点反馈。
        if (
            not modifiers & Qt.KeyboardModifier.ShiftModifier
            and self._background_gesture.cursor_target is None
        ):
            self._apply_composite_selection(point, point)
        return True

    def _move_background_mouse_selection(self, global_position: QPoint) -> None:
        """更新从编辑器空白区域开始的页面级选择。"""
        if self._background_gesture.source is None:
            return
        segment = self._selection_segment_for_global(global_position)
        if segment is not None and self._background_gesture.move(global_position):
            self.selection_mouse_move(segment, global_position)

    def _finish_background_mouse_selection(self, event) -> bool:
        """完成从编辑器空白区域开始的鼠标选择。"""
        if self._background_gesture.source is None or event.button() != Qt.MouseButton.LeftButton:
            return False
        cursor_target = None
        segment = self._selection_segment_for_global(self._event_global_position(event))
        if segment is not None:
            if self._background_gesture.dragged:
                self.selection_mouse_release(
                    segment,
                    self._event_global_position(event),
                )
            else:
                # 数据行右侧单击放置输入光标，其他空白仍只清除选区。
                # 完成鼠标释放和状态清理后再打开编辑框，避免焦点事件重入。
                self._clear_selection_from_background()
                cursor_target = self._background_gesture.cursor_target
        self._background_gesture.finish()
        if cursor_target is not None:
            table, row = cursor_target
            if table.focus_row_at_end(row):
                self._selection_anchor = (table, row)
        return True

    def mouseMoveEvent(self, event) -> None:
        if (
            self._background_mouse_selection_source is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            self._move_background_mouse_selection(self._event_global_position(event))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._finish_background_mouse_selection(event):
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if self._background_gesture.dispatch_event(
            watched, event,
            position=self._event_global_position,
            begin=self._begin_background_mouse_selection,
            move=self._move_background_mouse_selection,
            finish=self._finish_background_mouse_selection,
            allow_begin=(
                watched in getattr(self, "_background_selection_widgets", ())
                and watched is not self.shared_line_number_area
            ),
        ):
            return True
        if (
            watched in getattr(self, "_context_menu_widgets", ())
            and event.type() == QEvent.Type.ContextMenu
        ):
            self._show_context_menu(watched, event)
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def contextMenuEvent(self, event) -> None:
        self._show_context_menu(self, event)
        event.accept()

    def event(self, event):
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and event.key() == Qt.Key.Key_F10
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
            and not getattr(self, "read_only", False)
            and getattr(self, "_composite_selection_active", False)
        ):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if self.has_composite_selection() and self.handle_selection_key(self, event):
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)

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

    def _selection_segments(self) -> list[StructureTableView | PlainBodyEditor]:
        """按表格页视觉顺序返回可参与连续选择的声明表和正文。"""
        segments: list[StructureTableView | PlainBodyEditor] = []
        assembly = self.tables.get("assembly")
        if assembly is not None and assembly.isVisible() and assembly.model().rowCount():
            segments.append(assembly)
        members = self.tables.get("assembly_variables")
        if members is not None and members.isVisible() and members.model().rowCount():
            segments.append(members)
        for block in self._ordered_routine_blocks():
            for section in ("declaration", "parameters", "variables"):
                table = block.tables.get(section)
                if table is not None and table.isVisible() and table.model().rowCount():
                    segments.append(table)
            if block.body.isVisible():
                segments.append(block.body)
        return segments

    @staticmethod
    def _segment_count(widget: StructureTableView | PlainBodyEditor) -> int:
        if isinstance(widget, StructureTableView):
            return widget.model().rowCount()
        return widget.document().blockCount()

    @staticmethod
    def _segment_position(
        widget: StructureTableView | PlainBodyEditor,
    ) -> int:
        if isinstance(widget, StructureTableView):
            index = widget.currentIndex()
            return index.row() if index.isValid() else 0
        return widget.textCursor().blockNumber()

    def _selection_point_from_global(
        self,
        widget: StructureTableView | PlainBodyEditor,
        global_position: QPoint,
    ) -> tuple[StructureTableView | PlainBodyEditor, int]:
        nearest = self._selection_segment_for_global(global_position)
        if nearest is not None:
            widget = nearest
        count = self._segment_count(widget)
        if not count:
            return widget, 0
        if isinstance(widget, StructureTableView):
            local = widget.viewport().mapFromGlobal(global_position)
            # 表头位于首行之前，单独保留 -1 端点，避免反向选到首行就
            # 连带表头。右侧空白也按纵坐标命中，不能因列无效落到末行。
            if local.y() < 0 and widget.horizontalHeader().isVisible():
                return widget, -1
            return widget, widget._row_at_global_position(global_position)
        local = widget.viewport().mapFromGlobal(global_position)
        cursor = widget.cursorForPosition(local)
        return widget, max(0, min(cursor.blockNumber(), count - 1))

    def _selection_order_key(
        self,
        point: tuple[StructureTableView | PlainBodyEditor, int],
    ) -> tuple[int, int]:
        widget, row = point
        segments = self._selection_segments()
        try:
            return segments.index(widget), row
        except ValueError:
            return -1, row

    def _clear_composite_selection(
        self,
        *,
        except_widget: StructureTableView | PlainBodyEditor | None = None,
    ) -> None:
        """清除组合页其他区域选区，保留用户正在操作的控件。"""
        for table in self._all_tables():
            if table is except_widget:
                continue
            table.selectionModel().clearSelection()
        for block in self.blocks.values():
            body = block.body
            if body is except_widget:
                continue
            cursor = body.textCursor()
            if cursor.hasSelection():
                cursor.clearSelection()
                body.setTextCursor(cursor)
        self._composite_selection_active = False
        self._composite_selection_range = None
        for block in self.blocks.values():
            block.body.highlight_current_line()

    def _apply_composite_selection(
        self,
        anchor: tuple[StructureTableView | PlainBodyEditor, int],
        target: tuple[StructureTableView | PlainBodyEditor, int],
    ) -> None:
        """把两个端点间的声明行和正文行映射为一个连续视觉选区。"""
        segments = self._selection_segments()
        if anchor[0] not in segments or target[0] not in segments:
            return
        start, end = sorted((anchor, target), key=self._selection_order_key)
        start_index = segments.index(start[0])
        end_index = segments.index(end[0])
        selection_range = (start, end)
        # 鼠标移动事件远多于行变化事件。同一端点重复到达时选区视觉状态
        # 没有变化，直接跳过表格重选、光标重设和全部正文重绘。
        if (
            self._composite_selection_active
            and self._composite_selection_range == selection_range
        ):
            self._selection_anchor = anchor
            return
        if (
            start_index != end_index
            and isinstance(target[0], StructureTableView)
            and not target[0].hasFocus()
        ):
            # 从正文拖到表格时，鼠标移动事件不会经过表格的按下事件，
            # 正文仍然保留焦点；把焦点交给目标表格，让表格选区成为
            # 唯一的当前操作反馈。
            target[0].setFocus(Qt.FocusReason.MouseFocusReason)
        for index, widget in enumerate(segments):
            count = self._segment_count(widget)
            if index < start_index or index > end_index or not count:
                if isinstance(widget, StructureTableView):
                    if widget.selectedIndexes():
                        widget.selectionModel().clearSelection()
                else:
                    cursor = widget.textCursor()
                    if cursor.hasSelection():
                        cursor.clearSelection()
                        with QSignalBlocker(widget):
                            widget.setTextCursor(cursor)
                continue
            first = start[1] if index == start_index else 0
            last = end[1] if index == end_index else count - 1
            first = max(0, min(first, count - 1))
            last = max(first, min(last, count - 1))
            if isinstance(widget, StructureTableView):
                rows = list(range(first, last + 1))
                header_selection = index > start_index or start[1] == -1
                if (
                    widget.selected_rows() != rows
                    or widget.horizontalHeader()._selection_active != header_selection
                ):
                    widget.select_rows(rows, header_selection=header_selection)
                continue
            first_block = widget.document().findBlockByNumber(first)
            last_block = widget.document().findBlockByNumber(last)
            cursor = QTextCursor(first_block)
            cursor.setPosition(first_block.position())
            end_position = last_block.position() + last_block.length() - 1
            expected_start = first_block.position()
            expected_end = end_position
            current = widget.textCursor()
            if (
                current.hasSelection()
                and current.selectionStart() == expected_start
                and current.selectionEnd() == expected_end
                and current.position() == expected_start
            ):
                continue
            # 先定位到选区末端，再反向锚定到起点，让 QTextCursor 的当前
            # 位置停在视觉选区起点，避免插入光标误显示在正文末行。
            cursor.setPosition(end_position)
            cursor.setPosition(first_block.position(), QTextCursor.MoveMode.KeepAnchor)
            with QSignalBlocker(widget):
                widget.setTextCursor(cursor)
        self._selection_anchor = anchor
        self._composite_selection_active = start_index != end_index or (
            self._background_gesture.dragged and isinstance(start[0], PlainBodyEditor)
        )
        self._composite_selection_range = selection_range if self._composite_selection_active else None

    def selection_mouse_press(
        self,
        widget: StructureTableView | PlainBodyEditor,
        global_position: QPoint,
        modifiers: Qt.KeyboardModifier,
    ) -> None:
        """记录跨控件鼠标选择的起点，并处理 Shift 连续扩展。"""
        self._mouse_selection_managed = False
        point = self._selection_point_from_global(widget, global_position)
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self._selection_anchor is not None:
            self._mouse_selection_anchor = self._selection_anchor
            if self._selection_anchor[0] is not point[0] or isinstance(point[0], StructureTableView):
                self._mouse_selection_managed = True
                self._apply_composite_selection(self._selection_anchor, point)
            else:
                self._clear_composite_selection(except_widget=widget)
            return
        # 普通单击表示重新放置光标，先清除包括当前控件在内的旧选区。
        # 原生表格或正文控件会在随后 mousePressEvent 中建立新的光标状态。
        self._clear_composite_selection()
        self._selection_anchor = point
        self._mouse_selection_anchor = point

    def selection_mouse_pressed(
        self,
        widget: StructureTableView | PlainBodyEditor,
        global_position: QPoint,
        modifiers: Qt.KeyboardModifier,
    ) -> None:
        """控件完成原生按下处理后，重新覆盖 Shift 跨控件选择。"""
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self._mouse_selection_anchor:
            target = self._selection_point_from_global(widget, global_position)
            if self._mouse_selection_anchor[0] is not target[0] or isinstance(target[0], StructureTableView):
                self._mouse_selection_managed = True
                self._apply_composite_selection(
                    self._mouse_selection_anchor,
                    target,
                )

    def selection_mouse_move(
        self,
        widget: StructureTableView | PlainBodyEditor,
        global_position: QPoint,
    ) -> None:
        """鼠标拖动经过当前控件时更新跨声明表和正文的连续选区。"""
        if self._mouse_selection_anchor is None:
            return
        target = self._selection_point_from_global(widget, global_position)
        if (
            self._mouse_selection_anchor[0] is target[0]
            and self._background_mouse_selection_source is None
            and not isinstance(target[0], StructureTableView)
        ):
            if self._composite_selection_active:
                # 鼠标回到起始正文后恢复原生按字符选择。
                self._clear_composite_selection(except_widget=target[0])
            return
        # 容器空白没有原生选区可更新，即使仍在同一段也必须按行扩展。
        self._mouse_selection_managed = True
        self._apply_composite_selection(
            self._mouse_selection_anchor,
            target,
        )

    def selection_mouse_release(
        self,
        widget: StructureTableView | PlainBodyEditor,
        global_position: QPoint,
    ) -> None:
        """鼠标松开后用最终位置覆盖原生控件对选区的最后一次修改。"""
        if (
            self._mouse_selection_anchor is not None
            and (self._mouse_selection_managed or self._composite_selection_active)
        ):
            self.selection_mouse_move(widget, global_position)
        self._mouse_selection_anchor = None
        self._mouse_selection_managed = False

    def select_all_content(self) -> None:
        """选择当前表格代码页中全部声明表和正文代码。"""
        segments = self._selection_segments()
        if not segments:
            return
        for table in self._all_tables():
            if not table.submit():
                return
        start = (segments[0], -1 if isinstance(segments[0], StructureTableView) else 0)
        end = (segments[-1], max(0, self._segment_count(segments[-1]) - 1))
        self._apply_composite_selection(start, end)

    def has_composite_selection(self) -> bool:
        return self._composite_selection_active

    def clear_table_selection(self) -> None:
        """清除树形导航触发的表格选中状态，保留页面定位。"""
        self._clear_composite_selection()
        self._selection_anchor = None
        self._mouse_selection_anchor = None
        self._mouse_selection_managed = False

    def handle_selection_key(
        self,
        _widget: QWidget,
        event,
    ) -> bool:
        """统一处理组合页中的全选、复制、剪切、粘贴与删除快捷键。"""
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all_content()
            return True
        if not self.has_composite_selection():
            return False
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_composite_selection()
            return True
        if self.read_only:
            return False
        if event.matches(QKeySequence.StandardKey.Cut):
            self.cut_composite_selection()
            return True
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_composite_selection()
            return True
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_composite_selection()
            return True
        if event.key() == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.delete_composite_selection()
            return True
        return False

    def _selected_source_parts(self) -> list[str]:
        """按视觉顺序导出全部声明表和正文选区。"""
        parts: list[str] = []
        selection_range = self._composite_selection_range
        for widget in self._selection_segments():
            if isinstance(widget, StructureTableView):
                rows = widget.selected_rows() if widget.selectedIndexes() else []
                if rows:
                    text = widget.model().serialize_rows(rows)
                    if text:
                        parts.append(text)
                continue
            source = widget._selected_source_text()
            if source and selection_range is not None:
                start, end = selection_range
                if widget is end[0] and widget is not start[0]:
                    source_lines = source.split("\n")
                    visible_prefix = source_lines[:end[1] + 1]
                    if end[1] + 1 < len(source_lines):
                        source = "\n".join(visible_prefix)
            if source:
                parts.append(source)
        return parts

    def copy_composite_selection(self) -> bool:
        parts = self._selected_source_parts()
        if parts:
            QApplication.clipboard().setText("\n".join(parts))
            return True
        return False

    def cut_composite_selection(self) -> None:
        if not self.copy_composite_selection():
            return
        self.delete_composite_selection()

    def should_handle_composite_paste(
        self,
        widget: StructureTableView | PlainBodyEditor,
        text: str,
    ) -> bool:
        """判断剪贴板内容是否跨越声明表和正文，需要页面级解析。"""
        if self.has_composite_selection():
            return True
        directives = {
            parts[0]
            for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if (parts := line.split(maxsplit=1))
            and parts[0] in {".子程序", ".参数", ".局部变量"}
        }
        if len(directives) > 1:
            return True
        if isinstance(widget, StructureTableView):
            expected = {
                "declaration": ".子程序",
                "parameters": ".参数",
                "variables": ".局部变量",
            }.get(widget.model().section)
            return bool(directives and directives != {expected})
        return bool(directives)

    def paste_composite_selection(
        self,
        target_widget: StructureTableView | PlainBodyEditor | None = None,
    ) -> None:
        text = QApplication.clipboard().text()
        if not text:
            return
        selection_range = self._composite_selection_range
        start = selection_range[0] if selection_range is not None else None
        if start is None and target_widget is not None:
            start = (target_widget, self._segment_position(target_widget))
        if start is None:
            start = self._selection_anchor
        if start is None:
            return
        replacing_selection = self.has_composite_selection()
        history = self.document.history.past
        previous = history[-1] if history else None
        previous_program = self.document.snapshot() if replacing_selection else None
        previous_history = (
            deepcopy(self.document.history.past),
            deepcopy(self.document.history.future),
        ) if replacing_selection else None
        if replacing_selection and not self.delete_composite_selection():
            return
        try:
            if self._paste_composite_source(start, text):
                if replacing_selection:
                    self.document.coalesce_history_after(
                        previous,
                        "替换表格与代码选区",
                    )
                self.refresh()
                self.document_changed.emit()
                return
            if replacing_selection:
                self._rollback_composite_paste(previous_program, previous_history)
        except (KeyError, ValueError) as error:
            if replacing_selection:
                self._rollback_composite_paste(previous_program, previous_history)
            self.validation_failed.emit(str(error))

    def _rollback_composite_paste(self, program, history_state) -> None:
        """组合替换粘贴失败时恢复文档和原有撤销历史。"""
        if program is None or history_state is None:
            return
        self.document.program = program
        self.document.history.past = history_state[0]
        self.document.history.future = history_state[1]
        self.document._refresh_dirty_state()
        self.refresh()

    def _routine_block_for_widget(
        self,
        widget: StructureTableView | PlainBodyEditor,
    ) -> RoutineBlock | None:
        return next((
            block
            for block in self.blocks.values()
            if widget is block.body or widget in block.tables.values()
        ), None)

    def can_handle_variable_shortcut(
        self,
        widget: StructureTableView | PlainBodyEditor,
    ) -> bool:
        """判断控件是否属于支持插入局部变量的函数编辑区域。"""
        if self.read_only:
            return False
        block = self._routine_block_for_widget(widget)
        if block is None:
            return False
        return widget is block.body or widget in block.tables.values()

    def handle_variable_shortcut(self, widget, event) -> bool:
        """统一处理正文和局部变量表的 Ctrl+L 插入事务。"""
        if (
            event.key() != Qt.Key.Key_L
            or event.modifiers() != Qt.KeyboardModifier.ControlModifier
            or not self.can_handle_variable_shortcut(widget)
        ):
            return False
        block = self._routine_block_for_widget(widget)
        if block is None:
            return False
        table = block.tables.get("variables")
        if widget is block.body:
            # 正文可能仍有草稿，先提交后再修改声明模型，避免新增变量覆盖正文修改。
            try:
                if block.body.pending:
                    block.body.sync()
            except (ValueError, KeyError) as error:
                self.validation_failed.emit(str(error))
                return True
            position = None
        elif table is not None and widget is table:
            index = table.currentIndex()
            position = index.row() + 1 if index.isValid() else table.model().rowCount()
        else:
            if not widget.submit():
                return True
            position = None
        self.add_row_for_routine(
            block.subroutine_id,
            "variables",
            position=position,
            blank_name=True,
        )
        return True

    def _parse_composite_routine_fragments(
        self,
        start: tuple[StructureTableView | PlainBodyEditor, int],
        source: str,
    ) -> list[tuple[RoutineBlock, Subroutine, bool]]:
        """把混合易源码按子程序拆分，首段归属选择起点所在函数。"""
        start_block = self._routine_block_for_widget(start[0])
        lines = [
            line
            for line in source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if line.strip() != self.document.serializer.VERSION_LINE
            and not line.strip().startswith(".程序集 ")
        ]
        chunks: list[tuple[list[str], bool]] = []
        current: list[str] = []
        explicit_header = False
        for line in lines:
            if line.strip().startswith(".子程序 "):
                if current and any(item.strip() for item in current):
                    chunks.append((current, explicit_header))
                current = [line]
                explicit_header = True
            else:
                current.append(line)
        if current and any(item.strip() for item in current):
            chunks.append((current, explicit_header))
        if not chunks:
            return []

        assembly = next(
            (item for item in self.document.program.assemblies if item.id == self.assembly_id),
            None,
        )
        if assembly is None:
            raise KeyError("找不到当前程序集")
        parsed_fragments: list[tuple[RoutineBlock, Subroutine, bool]] = []
        for chunk_index, (chunk_lines, has_header) in enumerate(chunks):
            while chunk_lines and not chunk_lines[0].strip():
                chunk_lines.pop(0)
            while chunk_lines and not chunk_lines[-1].strip():
                chunk_lines.pop()
            block = start_block if chunk_index == 0 and not has_header else None
            if not has_header:
                if block is None:
                    raise ValueError("混合易源码缺少所属子程序声明")
                declaration = self.document.serializer.serialize_table_rows(
                    "declaration",
                    [self.document.get_subroutine(block.subroutine_id)],
                )
                chunk_lines = [declaration, *chunk_lines]
            has_body = False
            for chunk_line in chunk_lines:
                stripped = chunk_line.strip()
                if not stripped:
                    continue
                directive = stripped.split(maxsplit=1)[0]
                if directive not in {".子程序", ".参数", ".局部变量"}:
                    has_body = True
                    break
            parsed = self.document.serializer.deserialize_subroutine(
                "\n".join(chunk_lines),
            )
            if has_body:
                while parsed.statements and not parsed.statements[0].text:
                    parsed.statements.pop(0)
            if block is None:
                target = next(
                    (item for item in assembly.subroutines if item.name == parsed.name),
                    None,
                )
                if target is None:
                    raise KeyError(f"找不到粘贴目标子程序：{parsed.name}")
                block = self._ensure_routine_block(target.id)
            if block is None:
                raise KeyError(f"无法打开粘贴目标子程序：{parsed.name}")
            parsed_fragments.append((block, parsed, chunk_index == 0))
        return parsed_fragments

    def _paste_composite_source(
        self,
        start: tuple[StructureTableView | PlainBodyEditor, int],
        source: str,
    ) -> bool:
        """按函数范围原子插入混合参数、变量和正文易源码。"""
        fragments = self._parse_composite_routine_fragments(start, source)
        if not fragments:
            return False
        sources: dict[str, str] = {}
        start_widget, start_row = start
        # 表头端点仅用于视觉命中，插入数据时等价于首行之前的位置。
        start_row = max(0, start_row)
        for block, parsed, is_first in fragments:
            current = self.document.get_subroutine(block.subroutine_id)
            candidate = deepcopy(current)
            if is_first and start_widget is block.tables.get("parameters"):
                parameter_position = min(start_row, len(candidate.parameters))
            elif is_first and start_widget in {
                block.tables.get("variables"), block.body,
            }:
                parameter_position = len(candidate.parameters)
            else:
                parameter_position = 0
            if is_first and start_widget is block.tables.get("variables"):
                variable_position = min(start_row, len(candidate.variables))
            elif is_first and start_widget is block.body:
                variable_position = len(candidate.variables)
            else:
                variable_position = 0
            statement_position = (
                min(start_row, len(candidate.statements))
                if is_first and start_widget is block.body
                else 0
            )
            candidate.parameters[parameter_position:parameter_position] = deepcopy(
                parsed.parameters
            )
            candidate.variables[variable_position:variable_position] = deepcopy(
                parsed.variables
            )
            candidate.statements[statement_position:statement_position] = deepcopy(
                parsed.statements
            )
            while candidate.statements and not candidate.statements[0].text:
                candidate.statements.pop(0)
            assembly_name = next(
                assembly.name
                for assembly in self.document.program.assemblies
                if any(item.id == block.subroutine_id for item in assembly.subroutines)
            )
            lines = self.document.serializer.serialize_subroutine_lines(candidate)
            if candidate.statements:
                separator = 1 + len(candidate.parameters) + len(candidate.variables)
                if separator < len(lines) and not lines[separator]:
                    del lines[separator]
            sources[block.subroutine_id] = (
                f".程序集 {assembly_name}\n\n" + "\n".join(lines) + "\n"
            )
        return self.document.write_subroutine_sources(sources)

    def delete_composite_selection(self) -> bool:
        """一次文档事务删除声明、函数和正文组成的组合选区。"""
        if self.read_only:
            return False
        selected_tables = [
            (table, table.selected_rows())
            for table in self._all_tables()
            if table.selectedIndexes()
        ]
        routine_ids_to_delete = {
            table.model().node_id(row)
            for table, rows in selected_tables
            if table.model().section == "declaration"
            for row in rows
            if 0 <= row < table.model().rowCount()
        }
        body_ranges: dict[str, tuple[int, int]] = {}
        selection_range = self._composite_selection_range
        for block in self.blocks.values():
            cursor = block.body.textCursor()
            if not cursor.hasSelection() and not (
                selection_range is not None
                and any(block.body is point[0] for point in selection_range)
            ):
                continue
            first_row = block.body.document().findBlock(
                cursor.selectionStart()
            ).blockNumber()
            last_row = block.body.document().findBlock(
                cursor.selectionEnd()
            ).blockNumber()
            if selection_range is not None:
                start, end = selection_range
                if block.body is start[0]:
                    first_row = start[1]
                if block.body is end[0]:
                    last_row = end[1]
            body_ranges[block.subroutine_id] = (first_row, last_row)
        if not selected_tables and not body_ranges:
            return False
        try:
            for table in self._all_tables():
                if not table.submit():
                    return False

            def operation(program) -> None:
                for table, rows in selected_tables:
                    section = table.model().section
                    if section in {"assembly", "declaration"}:
                        continue
                    block = self._routine_block_for_widget(table)
                    if block is not None and block.subroutine_id in routine_ids_to_delete:
                        continue
                    scope = table.model().commands._scope(program)
                    target_rows = table.model().commands._rows(scope, section)
                    node_ids = {
                        table.model().node_id(row)
                        for row in rows
                        if 0 <= row < table.model().rowCount()
                    }
                    target_rows[:] = [node for node in target_rows if node.id not in node_ids]
                for routine_id, (first_row, last_row) in body_ranges.items():
                    if routine_id in routine_ids_to_delete:
                        continue
                    found = program.find_subroutine(routine_id)
                    if found is None:
                        raise KeyError(f"找不到子程序：{routine_id}")
                    _assembly, routine = found
                    replacement = self.blocks[routine_id].body.source_after_deleting_rows(
                        first_row, last_row,
                    )
                    parsed = (
                        self.document.serializer.deserialize_statements(replacement)
                        if replacement
                        else []
                    )
                    self.document._preserve_statement_ids(routine.statements, parsed)
                    for statement in parsed:
                        statement.source_position = None
                    routine.statements = parsed
                if routine_ids_to_delete:
                    assembly = next(
                        (
                            item for item in program.assemblies
                            if item.id == self.assembly_id
                        ),
                        None,
                    )
                    if assembly is None:
                        raise KeyError("找不到当前程序集")
                    existing_ids = {item.id for item in assembly.subroutines}
                    if not routine_ids_to_delete.issubset(existing_ids):
                        raise KeyError("待删除的子程序已不存在")
                    assembly.subroutines[:] = [
                        item for item in assembly.subroutines
                        if item.id not in routine_ids_to_delete
                    ]

            changed = self.document.commit_validated("删除表格与代码选区", operation)
        except (KeyError, ValueError) as error:
            self.validation_failed.emit(str(error))
            return False
        if changed:
            self._clear_composite_selection()
            for routine_id in body_ranges.keys() - routine_ids_to_delete:
                self.blocks[routine_id].body.reload_from_document()
            self.refresh()
            self.document_changed.emit()
        return changed

    def delete_selected_routines(self, routine_ids: list[str]) -> bool:
        """删除函数声明表中真实选中的函数及其全部从属内容。"""
        requested = set(routine_ids)
        if not requested:
            return False
        try:
            for table in self._all_tables():
                if not table.submit():
                    return False

            def operation(program) -> None:
                assembly = next(
                    (
                        item for item in program.assemblies
                        if item.id == self.assembly_id
                    ),
                    None,
                )
                if assembly is None:
                    raise KeyError("找不到当前程序集")
                existing_ids = {item.id for item in assembly.subroutines}
                if not requested.issubset(existing_ids):
                    raise KeyError("待删除的子程序已不存在")
                assembly.subroutines[:] = [
                    item for item in assembly.subroutines
                    if item.id not in requested
                ]

            changed = self.document.commit_validated("删除选中子程序", operation)
        except (KeyError, ValueError) as error:
            self.validation_failed.emit(str(error))
            return False
        if changed:
            self._clear_composite_selection()
            self.refresh()
            self.document_changed.emit()
            self.active_changed.emit(self.active_id)
        return changed

    def set_completion_entries(
        self,
        entries,
        entries_by_routine: Mapping[str, Sequence] | None = None,
    ) -> None:
        """同步公共候选，并为每个子程序追加其已声明符号。"""
        self._completion_entries = tuple(entries)
        self._completion_entries_by_routine = {
            routine_id: tuple(routine_entries)
            for routine_id, routine_entries in (entries_by_routine or {}).items()
        }
        for routine_id, block in self.blocks.items():
            self._apply_completion_to_block(routine_id, block)

    def set_completion_provider(
        self,
        provider: Callable[[str], tuple[EditorSymbolSet, tuple]],
    ) -> None:
        """只为已创建的正文装配项目候选；后续函数在首次显示时生成。"""
        self._completion_provider = provider
        for routine_id, block in self.blocks.items():
            self._apply_completion_to_block(routine_id, block)

    def _apply_completion_to_block(self, routine_id: str, block: RoutineBlock) -> None:
        symbols: EditorSymbolSet | None
        if self._completion_provider is not None:
            symbols, entries = self._completion_provider(routine_id)
        else:
            symbols = None
            entries = self._completion_entries_by_routine.get(
                routine_id, self._completion_entries,
            )
        block.body._completer.defer_completion_entries(entries)
        block.body.set_project_symbols(symbols)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        """将项目语法范围同步到声明表格和全部正文编辑器。"""
        if registry is self.syntax_registry:
            return
        self.syntax_registry = registry
        for table in self._all_tables():
            table.set_syntax_registry(registry)
            table.model().syntax_registry = registry
        for block in self.blocks.values():
            block.body.set_syntax_registry(registry)

    def set_table_project_symbols(self, symbols: EditorSymbolSet) -> None:
        """为声明表共享项目符号，正文继续按子程序作用域装配。"""
        self._table_project_symbols = symbols
        for table in self._all_tables():
            table.set_project_symbols(symbols)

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
            block.body.set_selection_colors(
                self.editor_settings.table_selection_background,
                self.editor_settings.table_selection_foreground,
            )
        self._activate_content_layout()
        self.refresh_line_numbers()

    def _assembly_selected(self, table: StructureTableView) -> None:
        index = table.currentIndex()
        if index.isValid():
            self.node_selected.emit("assembly", table.model().node_id(index.row()))
            self.cursor_changed.emit()

    def _assembly_changed(self) -> None:
        self._update_header_table_seams()
        self._schedule_document_changed()

    def _update_header_table_seams(self) -> None:
        """按内容显示变量/成员表，并保持与程序集表的单线接缝。"""
        assembly = self.tables.get("assembly")
        variables = self.tables.get("assembly_variables")
        if assembly is None or variables is None:
            return
        variables_visible = variables.model().rowCount() > 0
        variables.setVisible(variables_visible)
        if self._empty_assembly_variables is not None:
            self._empty_assembly_variables.setVisible(not variables_visible)
        # 没有类成员或程序集变量时连同表头隐藏；存在数据时只由后一张
        # 表的顶边绘制接缝，与函数名和参数表的布局规则一致。
        assembly.set_outer_border_sides(bottom=not variables_visible)
        variables.set_outer_border_sides(top=True, bottom=True)

    def _add_assembly_variable(self) -> None:
        """从类名或程序集名回车新增首个/下一个变量并进入名称编辑。"""
        table = self.tables.get("assembly_variables")
        if table is None:
            return
        # 空表平时隐藏；先让 Qt 提交可见几何，再创建并编辑首行，避免
        # 隐藏控件在同一按键事件中刚显示时偶发无法创建单元格编辑器。
        if not table.isVisible():
            table.show()
            self.header_layout.invalidate()
            self.header_layout.activate()
        table.add_row(blank_name=True)
        if table.model().rowCount() == 0:
            self._update_header_table_seams()
        self.ensureWidgetVisible(table, 20, 30)

    def _reveal_assembly_variable(self, _node_id: str, row: int) -> None:
        table = self.tables["assembly_variables"]
        table.edit_from_end(table.model().index(row, 0))
        self.ensureWidgetVisible(table, 20, 30)

    def table_focused(self, table: StructureTableView, subroutine_id: str = "") -> None:
        self.last_table = table
        if subroutine_id:
            self.activate(subroutine_id)
        self.shared_line_number_area.update()
        self.cursor_changed.emit()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        """外层滚动也会改变正文命中位置，立即关闭旧名称的悬停提示。"""
        if dx or dy:
            for block in getattr(self, "blocks", {}).values():
                if block.body._completion_hover_key is not None:
                    block.body._clear_completion_hover()
        super().scrollContentsBy(dx, dy)

    def body_focused(self, subroutine_id: str) -> None:
        self.last_table = None
        self.activate(subroutine_id)
        self.shared_line_number_area.update()
        self.cursor_changed.emit()

    def set_routine_collapsed(self, subroutine_id: str, collapsed: bool) -> bool:
        """设置单个函数的收起状态，并在一次绘制前完成全部布局。"""
        block = self._ensure_routine_block(subroutine_id)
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
        block = self._ensure_routine_block(subroutine_id)
        if block is None:
            return
        if self.active_id == subroutine_id and not block.isHidden():
            # 正文编辑区会在获得焦点和光标移动时重复请求激活；
            # 当前子程序未改变时无需重建导航和补全候选，避免点击造成卡顿。
            return
        self._show_routine_block(subroutine_id)
        if self.active_id == subroutine_id:
            return
        self.active_id = subroutine_id
        self.active_changed.emit(subroutine_id)

    def focus_subroutine(
        self,
        subroutine_id: str,
        *,
        cursor_at_name_start: bool = False,
        cursor_at_name_end: bool = False,
    ) -> None:
        block = self.reveal_subroutine(subroutine_id)
        if block is None:
            return
        table = block.tables["declaration"]
        index = table.model().index(0, 0)
        if cursor_at_name_end:
            # 新建函数直接续写默认名称，不留下整行或整段文本选择。
            table.edit_from_end(index)
        elif cursor_at_name_start:
            # 从显式跳转入口进入函数名编辑位置，光标位于名称最左侧。
            table.edit_from_start(index)
        else:
            table.setCurrentIndex(index)
            table.setFocus()

    def reveal_subroutine(self, subroutine_id: str) -> RoutineBlock | None:
        """显示并滚动到函数区域，不改变表格当前项或编辑焦点。"""
        block = self._ensure_routine_block(subroutine_id)
        if block is None:
            return None
        self.activate(subroutine_id)
        self._scroll_block_to_top(block)
        return block

    def _scroll_block_to_top(self, block: RoutineBlock) -> None:
        """把函数块顶部对齐视口，让跳转后能看到函数标题而不仅是最后一行。

        新建函数块在本轮事件循环内可能还没有布局尺寸，因此立即滚动一次，
        并在下一轮事件循环按最终几何再校正一次。
        """
        self._scroll_block_to_top_now(block)
        QTimer.singleShot(0, self, lambda: self._scroll_block_to_top_now(block) if not block.body.hasFocus() else None)

    def _scroll_block_to_top_now(self, block: RoutineBlock | None) -> None:
        if block is None:
            return
        try:
            top = block.mapTo(self.content, QPoint(0, 0)).y()
        except RuntimeError:  # 控件已随页面重建销毁
            return
        bar = self.verticalScrollBar()
        bar.setValue(max(0, min(bar.maximum(), top - 8)))

    def show_all_subroutines(self) -> None:
        """显示当前代码文件的全部函数；仅在用户明确打开文件节点时创建。"""
        assembly = self.commands._scope(self.document.program)
        self._show_all_routines = True
        for routine in assembly.subroutines:
            self._ensure_routine_block(routine.id, assembly=assembly, place=False)
        self._place_cached_blocks(assembly)
        for block in self.blocks.values():
            block.show()
        self.refresh_line_numbers()

    def body_cursor_changed(self, editor: PlainBodyEditor) -> None:
        cursor_key = (editor, editor.textCursor().blockNumber())
        same_line = cursor_key == self._last_body_cursor_key
        self._last_body_cursor_key = cursor_key
        if editor.hasFocus() and not same_line:
            position = editor.viewport().mapTo(self.content, editor.cursorRect().center())
            self.ensureVisible(position.x(), position.y(), 30, 45)
            self.shared_line_number_area.update()
        self.cursor_changed.emit()

    def _ordered_routine_blocks(self) -> list[RoutineBlock]:
        """按内容布局顺序返回当前显示的子程序块。"""
        return [
            widget for widget in (
                self.content_layout.itemAt(index).widget()
                for index in range(self.content_layout.count())
            )
            if isinstance(widget, RoutineBlock) and not widget.isHidden()
        ]

    def _ensure_routine_block(
        self, subroutine_id: str, *, assembly: Assembly | None = None, place: bool = True,
    ) -> RoutineBlock | None:
        """按需创建子程序编辑块，避免打开项目时构造全部编辑器。"""
        block = self.blocks.get(subroutine_id)
        if block is not None:
            return block
        assembly = assembly if assembly is not None else self.commands._scope(self.document.program)
        routine = next(
            (node for node in assembly.subroutines if node.id == subroutine_id),
            None,
        )
        if routine is None:
            return None
        block = RoutineBlock(self, routine)
        self._register_background_selection_widget(block)
        self._apply_completion_to_block(routine.id, block)
        block.hide()
        self.blocks[routine.id] = block
        if place:
            self._place_cached_blocks(assembly)
        return block

    def _place_cached_blocks(self, assembly=None) -> None:
        """让已访问的缓存块保持模型顺序，未访问子程序不创建控件。"""
        assembly = assembly if assembly is not None else self.commands._scope(self.document.program)
        if self._empty_routines is not None:
            self._empty_routines.set_empty(not assembly.subroutines)
        position = 1
        for routine in assembly.subroutines:
            block = self.blocks.get(routine.id)
            if block is None:
                continue
            if self.content_layout.indexOf(block) != position:
                self.content_layout.insertWidget(position, block)
            position += 1

    def _show_routine_block(self, subroutine_id: str) -> None:
        """按当前文件或函数范围显示代码块，已访问块继续缓存。"""
        for routine_id, block in self.blocks.items():
            block.setVisible(
                self._show_all_routines
                or not self._lazy_routines
                or routine_id == subroutine_id
            )
        self.refresh_line_numbers()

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
            self._activate_content_layout((block,))
            self._update_line_number_layout(refresh_breakpoints=False)
        finally:
            if updates_enabled:
                self.setUpdatesEnabled(True)
            self._committing_body_layout = False
        self.viewport().update()
        self.content.update()

    def _activate_content_layout(self, blocks: Iterable[RoutineBlock] | None = None) -> None:
        """立即提交正文高度和表格间距变化，避免首尾出现旧空白。"""
        for block in self.blocks.values() if blocks is None else blocks:
            block.declarations_layout.invalidate()
            block.declarations_layout.activate()
            block.block_layout.invalidate()
            block.updateGeometry()
        self.content_layout.invalidate()
        self.content_layout.activate()
        self.content.updateGeometry()
        # QScrollArea 通过布局请求重算内容尺寸和滚动条；在当前设置或
        # 编辑操作内处理该请求，保证表格、正文和共享行号栏同步更新。
        QCoreApplication.sendPostedEvents(self, QEvent.Type.LayoutRequest)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.refresh_shared_line_numbers()

    def _collect_line_segments(
        self,
    ) -> list[tuple[str, StructureTableView | CodeEditor, int, int]]:
        """按内容布局顺序收集共享行号栏需要覆盖的表格与正文段。"""
        ordered_blocks = self._ordered_routine_blocks()
        segments: list[tuple[str, StructureTableView | CodeEditor, int, int]] = []
        # 全局变量由独立声明文件维护，普通函数代码页只显示程序集信息。
        for section in ("assembly", "assembly_variables"):
            table = self.tables.get(section)
            if table is None or self.declaration_only:
                continue
            if table.model().rowCount() > 0:
                count = table.model().rowCount()
                segments.append(("table", table, count, count))
        for block in ordered_blocks:
            for section in ("declaration", "parameters", "variables"):
                table = block.tables.get(section)
                if table is not None and table.model().rowCount() > 0:
                    count = table.model().rowCount()
                    segments.append(("table", table, count, count))
            if not self.declaration_only:
                segments.append(
                    (
                        "body",
                        block.body,
                        block.body.source_line_span(),
                        block.body.line_number_span(),
                    )
                )
        return segments

    def refresh_line_numbers(self) -> None:
        self._update_line_number_layout(refresh_breakpoints=True)

    def _update_line_number_layout(self, *, refresh_breakpoints: bool) -> None:
        """分别维护真实源码行和表格可见行，避免隐藏结构造成跳号。"""
        segments = self._collect_line_segments()
        ordered_blocks = self._ordered_routine_blocks()
        total_display_lines = sum(
            display_count for _kind, _widget, _source_count, display_count in segments
        )
        gutter_visible = any(
            block.body._show_line_numbers
            or block.body._show_breakpoint_gutter
            or block.body.flow_folding_enabled()
            for block in ordered_blocks
        )
        widths = [
            block.body.required_line_number_width_for_line(total_display_lines)
            for block in ordered_blocks
        ]
        gutter_width = max(widths, default=0) if gutter_visible else 0
        self._gutter_width = gutter_width
        self.header_layout.setContentsMargins(gutter_width, 0, 0, 14)
        first_source_line = 1
        first_display_line = 1
        self._line_number_segments = []
        for kind, widget, source_count, display_count in segments:
            self._line_number_segments.append(
                (kind, widget, first_display_line, display_count)
            )
            if isinstance(widget, StructureTableView):
                widget.set_line_number_origin(first_display_line)
            else:
                widget.set_line_number_origin(
                    first_source_line,
                    # ``required_line_number_width_for_line`` 会统一加入
                    # 正文侧缓冲；这里传入不含缓冲的基准值，避免每次刷新
                    # 行号或点击断点后重复累加栏宽。
                    max(0, gutter_width - LINE_NUMBER_TRAILING_PADDING),
                    display_first_line_number=first_display_line,
                )
                widget.set_external_line_number_area(True, gutter_width)
            first_source_line += source_count
            first_display_line += display_count
        for block in ordered_blocks:
            # 共享行号栏占据子程序块的左侧；正文自身只保留流程线槽位，
            # 避免正文再次叠加一段行号空白。
            block.update_layout_margins(gutter_width)
            block.declarations_layout.setContentsMargins(0, 0, 0, 0)
        if self.declaration_only:
            table_width = max(
                (table.width() for block in ordered_blocks for table in block.tables.values() if not table.isHidden()),
                default=0,
            )
            margins = self.content_layout.contentsMargins()
            self.content.setMinimumWidth(table_width + gutter_width + margins.left() + margins.right())
        self.refresh_shared_line_numbers()
        if refresh_breakpoints:
            self._refresh_breakpoint_markers()
        self.cursor_changed.emit()

    def set_statement_breakpoints(self, offsets: dict[str, set[int]]) -> None:
        self._statement_breakpoint_offsets = offsets
        if not offsets:
            # 空断点无需读取并重新序列化每条语句；直接清除各正文编辑器
            # 的可视标记即可，切换源码模式时该路径会被频繁调用。
            for block in self.blocks.values():
                block.body.set_breakpoint_lines(set())
            self.shared_line_number_area.update()
            return
        self._refresh_breakpoint_markers()

    def _refresh_breakpoint_markers(self) -> None:
        if not self._statement_breakpoint_offsets:
            # 普通输入没有断点时无需逐个复制函数并序列化全部正文。
            for block in self.blocks.values():
                block.body.set_breakpoint_lines(set())
            self.shared_line_number_area.update()
            return
        for block in self.blocks.values():
            lines: set[int] = set()
            local_line = 1
            try:
                statements = self.document.get_subroutine(block.subroutine_id).statements
                source = block.commands.read_body()
            except KeyError:
                block.body.set_breakpoint_lines(set())
                continue
            for statement in statements:
                count = max(1, len(self.document.serializer.statement_source(statement).split("\n")))
                for offset in self._statement_breakpoint_offsets.get(statement.id, ()):
                    if offset < count:
                        lines.add(local_line + offset)
                local_line += count
            draft_lines = remap_line_numbers(
                source, block.body.to_source_text(), lines
            )
            block.body.set_breakpoint_lines(
                {block.body.source_line_number(line - 1) for line in draft_lines}
            )
        self.shared_line_number_area.update()

    def focus_body_line(self, subroutine_id: str, block_number: int, column: int = 1) -> bool:
        """按物理文本块定位正文，先展开函数和流程，再滚动外层编辑区域。"""
        block = self._ensure_routine_block(subroutine_id)
        if block is None:
            return False
        self.set_routine_collapsed(subroutine_id, False)
        self.activate(subroutine_id)
        editor = block.body
        if not editor.reveal_block(block_number):
            return False
        self.clear_table_selection()
        # QTextDocument 的布局行会跳过隐藏行；物理序号必须使用按块查询。
        text_block = editor.document().findBlockByNumber(block_number)
        cursor = QTextCursor(text_block)
        cursor.setPosition(text_block.position() + qt_character_offset(text_block.text(), int(column)))
        editor.setTextCursor(cursor)
        editor.setFocus(Qt.FocusReason.OtherFocusReason)

        def reveal_cursor() -> None:
            if not editor.hasFocus():
                return
            editor.ensureCursorVisible()
            position = editor.viewport().mapTo(self.content, editor.cursorRect().center())
            self.ensureVisible(position.x(), position.y(), 30, 45)

        reveal_cursor()
        # 新增或展开函数时，外层滚动范围要等布局完成后才覆盖正文位置。
        QTimer.singleShot(0, editor, reveal_cursor)
        return True

    def focus_statement(self, statement_id: str, source_line: int = 0) -> None:
        """Activate the routine and focus the structured body containing a statement."""
        owner = next((routine for assembly in self.document.program.assemblies
                      for routine in assembly.subroutines
                      if any(statement.id == statement_id for statement in routine.statements)), None)
        if owner is None:
            return
        block = self._ensure_routine_block(owner.id)
        if block is None:
            return
        self.set_routine_collapsed(owner.id, False)
        self.activate(owner.id)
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
        ref = editor.source_line_map.statement_to_editor(statement_id)
        block_number = ref.physical_row if ref is not None else local_line - 1
        text_block = editor.document().findBlockByNumber(block_number)
        if text_block.isValid():
            cursor = editor.textCursor()
            cursor.setPosition(text_block.position())
            editor.setTextCursor(cursor)
            editor.ensureCursorVisible()
            editor.setFocus(Qt.FocusReason.OtherFocusReason)
        self.ensureWidgetVisible(block, 20, 30)

    def sync_bodies(self) -> None:
        for block in self.blocks.values():
            if block.body.pending:
                block.body.sync()

    def try_sync_bodies(self) -> bool:
        try:
            self.sync_bodies()
        except (ValueError, KeyError) as error:
            self.validation_failed.emit(str(error))
            return False
        return True

    def _schedule_document_changed(self) -> None:
        """把表格提交后的页面级刷新合并到下一轮 Qt 事件循环。"""
        if not self._document_change_timer.isActive():
            self._document_change_timer.start(0)

    def submit(self) -> None:
        self.submit_table_drafts()
        for block in self.blocks.values():
            if block.body.pending:
                block.body.sync()

    def submit_table_drafts(self) -> None:
        """只提交声明表格中的活动单元格，不触碰可能很大的正文草稿。"""
        for table in self.tables.values():
            if not table.submit():
                raise ValueError(table.model().last_error or "请修正未完成的单元格编辑")
        for block in self.blocks.values():
            for table in block.tables.values():
                if not table.submit():
                    raise ValueError(table.model().last_error or "请修正未完成的单元格编辑")

    def refresh(self) -> None:
        assembly = self.commands._scope(self.document.program)
        existing_ids = {node.id for node in assembly.subroutines}
        for node_id in list(self.blocks):
            if node_id not in existing_ids:
                removed_block = self.blocks.pop(node_id)
                if self.last_table in removed_block.tables.values():
                    self.last_table = None
                removed_block.body.stop_deferred_updates()
                self.content_layout.removeWidget(removed_block)
                removed_block.hide()
                removed_block.deleteLater()
        if self.active_id not in existing_ids:
            self.active_id = assembly.subroutines[0].id if assembly.subroutines else ""
        active_block = (
            self._ensure_routine_block(self.active_id, assembly=assembly, place=False)
            if self.active_id else None
        )
        if not self._lazy_routines or self._show_all_routines:
            for routine in assembly.subroutines:
                self._ensure_routine_block(routine.id, assembly=assembly, place=False)
        for routine in assembly.subroutines:
            block = self.blocks.get(routine.id)
            if block is None:
                continue
            self._apply_completion_to_block(routine.id, block)
            block.refresh(routine)
        self._place_cached_blocks(assembly)
        if active_block is not None:
            self._show_routine_block(active_block.subroutine_id)
        for table in self.tables.values():
            table.refresh_from_document()
        self._update_header_table_seams()
        self.refresh_line_numbers()

    def add_row(self, section: str, position: int | None = None) -> None:
        table = self.tables.get(section)
        if table is None and self.active_id:
            block = self._ensure_routine_block(self.active_id)
            if block is not None and section in {"parameters", "variables", "declaration"}:
                self.set_routine_collapsed(self.active_id, False)
                table = block.ensure_table(section)
        if table is None:
            raise ValueError("请先选择或新建一个子程序")
        if position is None and table.currentIndex().isValid():
            position = table.currentIndex().row() + 1
        table.add_row(position)
        self.ensureWidgetVisible(table, 20, 30)

    def add_row_for_routine(
        self,
        subroutine_id: str,
        section: str,
        *,
        position: int | None = None,
        blank_name: bool = False,
    ) -> None:
        """从函数声明行新增参数或其他函数级表格行。"""
        block = self.blocks.get(subroutine_id) or self._ensure_routine_block(subroutine_id)
        if block is None:
            raise ValueError("请先选择一个子程序")
        if section not in {"parameters", "variables", "declaration"}:
            raise ValueError(f"不支持的函数表格区域：{section}")
        self.set_routine_collapsed(subroutine_id, False)
        table = block.ensure_table(section)
        table.add_row(position, blank_name=blank_name)
        self.ensureWidgetVisible(table, 20, 30)

    def add_subroutine(self, after_subroutine_id: str = "") -> str:
        """在当前函数之后插入；没有函数光标时追加到程序集末尾。"""
        self.submit()
        anchor_id = after_subroutine_id or self.active_id
        assembly = self.commands._scope(self.document.program)
        position = next((
            index + 1
            for index, routine in enumerate(assembly.subroutines)
            if routine.id == anchor_id
        ), len(assembly.subroutines))
        node_id = self.commands.add_subroutine(position=position)
        # 新增子程序只会影响新块和内容布局；逐个刷新已有函数的表格、正文
        # 和流程缓存会把右键新建放大成整页同步，函数较多时会明显卡顿。
        # 直接按新快照创建目标块并重排已缓存块，既保留懒加载，也避免无关重建。
        assembly = self.commands._scope(self.document.program)
        self._ensure_routine_block(node_id, assembly=assembly, place=False)
        self._place_cached_blocks(assembly)
        self.focus_subroutine(node_id, cursor_at_name_end=True)
        self.document_changed.emit()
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
