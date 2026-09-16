"""表格模式的逐行代码编辑器。

表格正文使用模型保存每一行代码，委托负责绘制行号、断点、折叠标记、
流程线和语法高亮。每段正文共用一个原生文本编辑层，支持跨行选择、
输入和撤销，不为每一行创建独立控件。
"""

from __future__ import annotations

import re
from math import ceil

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QMargins,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QKeySequence,
    QPainter,
    QPalette,
    QPolygonF,
    QTextCursor,
    QTextLayout,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListView,
    QMenu,
    QSizePolicy,
    QStyledItemDelegate,
    QWidget,
)

from modules.code_formatter import format_code, trim_nonblank_line_ends
from modules.flow_commands import FlowPaintType, is_flow_only_table_command
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.code_editor import FLOW_GUIDE_GUTTER_WIDTH
from ui.editor_geometry import (
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_END_STEM_LENGTH,
    FLOW_LANE_OFFSET,
    connector_geometry,
    flow_lane_x_for_level,
    fold_marker_segments,
    gutter_metrics,
)
from ui.editor_painting import paint_flow_connector
from ui.flow_guides import (
    FlowGuideLayout,
    build_flow_guides,
    flow_lane_visual_level,
)
from ui.inline_parameters import (
    InlineParameterPanel,
    ParameterInvocation,
    collect_parameter_invocations,
    format_parameter_invocation,
    parse_parameter_invocation,
)
from ui.source_line_map import SourceLineMap, is_flow_only_text
from ui.structured_text import StructuredTextEditor


def _apply_code_palette(widget: QWidget) -> None:
    """为表格正文及其临时编辑器应用统一的深色编辑调色板。"""
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Base, QColor("#1e1e1e"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#d4d4d4"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#094771"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#727272"))
    widget.setPalette(palette)


class StructuredBodyModel(QAbstractListModel):
    """保存完整正文，并只向视图暴露未折叠的行。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[str] = [""]
        self._hidden_rows: set[int] = set()
        self._visible_rows: list[int] = [0]
        self._view_rows: dict[int, int] = {0: 0}

    @property
    def rows(self) -> list[str]:
        return list(self._rows)

    def rowCount(self, parent=None):
        parent = parent or QModelIndex()
        return 0 if parent.isValid() else len(self._visible_rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._visible_rows):
            return None
        row = self._visible_rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return self._rows[row]
        if role == Qt.ItemDataRole.UserRole:
            return row
        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsEditable)

    def set_text(self, text: str) -> None:
        rows = text.split("\n")
        if rows == self._rows:
            return
        if len(rows) == len(self._rows):
            changed = [row for row in self._visible_rows if rows[row] != self._rows[row]]
            self._rows = rows
            if changed:
                visible = [self.view_row(row) for row in changed]
                visible = [row for row in visible if row >= 0]
                if visible:
                    self.dataChanged.emit(self.index(min(visible), 0),
                                          self.index(max(visible), 0),
                                          [Qt.ItemDataRole.DisplayRole])
            return
        self.beginResetModel()
        self._rows = rows
        self._hidden_rows = set()
        self._rebuild_visible()
        self.endResetModel()

    def set_hidden_rows(self, rows: set[int]) -> None:
        hidden = {row for row in rows if 0 <= row < len(self._rows)}
        if hidden == self._hidden_rows:
            return
        self.beginResetModel()
        self._hidden_rows = hidden
        self._rebuild_visible()
        self.endResetModel()

    def _rebuild_visible(self) -> None:
        self._visible_rows = [row for row in range(len(self._rows)) if row not in self._hidden_rows]
        if not self._visible_rows:
            self._visible_rows = [0]
        self._view_rows = {
            physical_row: view_row
            for view_row, physical_row in enumerate(self._visible_rows)
        }

    def physical_row(self, view_row: int) -> int:
        if 0 <= view_row < len(self._visible_rows):
            return self._visible_rows[view_row]
        return -1

    def view_row(self, physical_row: int) -> int:
        return self._view_rows.get(physical_row, -1)

    def set_row(self, physical_row: int, text: str) -> bool:
        if not 0 <= physical_row < len(self._rows) or self._rows[physical_row] == text:
            return False
        self._rows[physical_row] = text
        view_row = self.view_row(physical_row)
        if view_row >= 0:
            index = self.index(view_row, 0)
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.DisplayRole])
        return True

    def text(self) -> str:
        return "\n".join(self._rows)


class _BodyGutter(QWidget):
    """兼容旧接口的透明行号点击区域，实际内容由 Delegate 绘制。"""

    def __init__(self, editor, *, flow=False, parameter=False):
        super().__init__(editor)
        self.editor = editor
        self.flow = flow
        self.parameter = parameter
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        if flow:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def sizeHint(self):
        width = self.editor.flow_guide_width() if self.flow else self.editor.line_number_width()
        return QSize(width, 0)

    def mousePressEvent(self, event):
        if self.parameter and event.button() == Qt.MouseButton.LeftButton:
            row = self.editor.block_number_at_y(event.position().y())
            if self.editor.has_parameter_marker(row) and self.editor.toggle_parameter_panel(row):
                event.accept()
                return
        if not self.flow and not self.parameter and event.button() == Qt.MouseButton.LeftButton:
            self.editor._handle_gutter_click(event.position().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        # 行号、断点和图标只由委托绘制一次，覆盖层只接收点击。
        # 这里重复填充背景会掩盖委托的坐标错误并造成图标残影。
        pass


class _StructuredBodyView(QListView):
    """表格正文视图，接管正文快捷键、右键菜单和鼠标编辑位置。"""

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self._forward_mouse = False
        self._selection_anchor: int | None = None

    def paintEvent(self, event):
        """绘制列表项目后补画跨项目的如果结束出口线。"""
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        self._paint_end_if_stems(painter)
        painter.end()

    def _paint_end_if_stems(self, painter: QPainter) -> None:
        """在视图层补画出口线，绕过委托按项目设置的裁剪区域。"""
        rows = self.editor._flow_layout.rows
        if not rows:
            return
        dark = self.editor.palette().base().color().lightness() < 128
        pen = painter.pen()
        pen.setColor(QColor("#ffb000" if dark else "#c77a00"))
        pen.setWidth(self.editor._flow_line_width)
        pen.setStyle({
            "dash": Qt.PenStyle.DashLine,
            "dot": Qt.PenStyle.DotLine,
            "dash_dot": Qt.PenStyle.DashDotLine,
        }.get(self.editor._flow_line_style, Qt.PenStyle.SolidLine))
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        # 结束路径从“否则”上一行中间起步，先向右对齐到“如果”横线
        # 终点，再沿旁侧轨道连接到结束标记。
        for guide in self.editor._flow_layout.conditionals.values():
            tail_row = guide.end
            for branch_row, _command in guide.branches:
                if branch_row <= 0 or tail_row <= branch_row:
                    continue
                branch = rows[branch_row]
                if branch.lane < 0:
                    continue
                previous_view = self.editor.model.view_row(branch_row - 1)
                tail_view = self.editor.model.view_row(tail_row)
                if previous_view < 0 or tail_view < 0:
                    continue
                previous_rect = self.visualRect(self.editor.model.index(previous_view, 0))
                tail_rect = self.visualRect(self.editor.model.index(tail_view, 0))
                if not previous_rect.isValid() or not tail_rect.isValid():
                    continue
                lane_start = self.editor.line_number_width() + 10
                lane_x = flow_lane_x_for_level(
                    lane_start + FLOW_LANE_OFFSET,
                    flow_lane_visual_level(branch, branch.lane),
                )
                stem_x = lane_x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_LENGTH) / 2)
                start_y = previous_rect.top() + self.editor._line_height // 2
                end_y = tail_rect.top() + self.editor._line_height // 2
                painter.drawLine(stem_x, start_y, lane_x + FLOW_CONNECTOR_LENGTH, start_y)
                painter.drawLine(stem_x, start_y, stem_x, end_y)
        for physical_row, row in enumerate(rows):
            if row.paint_type != FlowPaintType.CONDITIONAL_TAIL:
                continue
            view_row = self.editor.model.view_row(physical_row)
            if view_row < 0:
                continue
            index = self.editor.model.index(view_row, 0)
            tail_rect = self.visualRect(index)
            if not tail_rect.isValid() or tail_rect.height() <= 0:
                continue
            middle = tail_rect.top() + self.editor._line_height // 2
            # 结束箭头最后一个可见像素限制在结束标记行内。
            stem_bottom = max(middle + 1, tail_rect.bottom() - 1)
            # 出口线以“如果结束”当前行作为边界，不跟随尾部空白行
            # 无限延伸；固定长度由 FLOW_END_STEM_LENGTH 控制。
            lane_start = self.editor.line_number_width() + 10
            lane_x = flow_lane_x_for_level(
                lane_start + FLOW_LANE_OFFSET,
                flow_lane_visual_level(row, row.lane),
            )
            code_end = self.editor.code_left() + row.visual_level * FLOW_LANE_OFFSET - 2
            geometry = connector_geometry(
                lane_x,
                middle,
                tip=code_end,
                # 结束节点只绘制向下出口，不绘制横向箭头，避免两种
                # 箭头几何叠加后出现异常斜线。
                arrow=False,
                show_arrows=self.editor._flow_show_arrows,
                down_stem_to=stem_bottom,
            )
            if geometry.stem is not None:
                painter.drawLine(*geometry.stem)
            if geometry.down_arrow:
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(pen.color())
                painter.drawPolygon(QPolygonF([QPointF(*point) for point in geometry.down_arrow]))
                painter.restore()

    def edit(self, index, trigger=None, event=None):
        if index.isValid():
            self.editor._begin_text_edit(int(index.data(Qt.ItemDataRole.UserRole)), at_end=True)
            return True if trigger is not None else None
        return False if trigger is not None else None

    def _forward_mouse_event(self, event):
        """根据列表坐标更新共享文本编辑器的光标和选区。

        事件转发给 QPlainTextEdit 的 viewport 不会建立 Qt 原生鼠标抓取，
        拖动时因此无法形成选区。直接使用编辑器的光标映射 API，可以保留
        原生 QTextCursor 的跨行选择、删除和复制行为。
        """
        target = self.editor._text_editor
        local = target.viewport().mapFrom(self.viewport(), event.position().toPoint())
        cursor = target.cursor_for_visual_position(local)
        current = target.textCursor()
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            self._selection_anchor = cursor.position()
            target.setTextCursor(cursor)
        elif self._forward_mouse and self._selection_anchor is not None:
            current.setPosition(self._selection_anchor)
            current.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            target.setTextCursor(current)
        event.accept()

    def mousePressEvent(self, event):
        point = event.position().toPoint()
        if event.button() == Qt.MouseButton.LeftButton and point.x() >= self.editor.code_left():
            self.editor._begin_text_edit()
            self._forward_mouse = True
            self._forward_mouse_event(event)
        else:
            self._forward_mouse = False
            self._selection_anchor = None
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._forward_mouse and event.buttons() & Qt.MouseButton.LeftButton:
            self._forward_mouse_event(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._forward_mouse:
            self._forward_mouse_event(event)
            self._forward_mouse = False
            self._selection_anchor = None
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.position().x() >= self.editor.code_left():
            self.editor._begin_text_edit()
            self._forward_mouse_event(event)
        else:
            super().mouseDoubleClickEvent(event)

    def focusOutEvent(self, event):
        self._forward_mouse = False
        self._selection_anchor = None
        super().focusOutEvent(event)

    def contextMenuEvent(self, event):
        self.editor.show_context_menu(event.pos())
        event.accept()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.editor.copy()
            return
        if event.matches(QKeySequence.StandardKey.Cut):
            self.editor.cut()
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.editor.paste()
            return
        if event.matches(QKeySequence.StandardKey.Undo):
            self.editor.undo()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self.editor.redo()
            return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.editor.selectAll()
            return
        if event.key() == Qt.Key.Key_Insert:
            self.editor.insert_row_after_current()
            return
        self.editor._begin_text_edit()
        # 直接调用共享编辑器的处理函数，避免 sendEvent 在事件未接受时
        # 沿父控件链回到当前视图，形成按键事件递归。
        self.editor._text_editor.keyPressEvent(event)


class StructuredBodyDelegate(QStyledItemDelegate):
    """绘制行装饰与未激活的正文，文本编辑由共用文档处理。"""

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor

    def sizeHint(self, option, index):
        return QSize(max(1, option.rect.width()), self.editor._line_height)

    def _text_layout(self, text: str, physical_row: int) -> QTextLayout:
        layout = QTextLayout(text, self.editor.font())
        block = self.editor.document().findBlockByNumber(physical_row)
        if block.isValid() and block.layout() is not None:
            layout.setFormats(block.layout().formats())
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(1000000)
        layout.endLayout()
        return layout

    def _body_visual_shift(self, text: str, physical_row: int) -> float:
        """把流程正文移到所属判断命令的起始列。

        文档中的缩进仍然保留，只有表格委托的绘制位置做视觉调整，
        直属普通代码与流程头共享一列，内嵌流程头再右移一个完整流程槽，
        同时不破坏编辑、保存和流程解析所依赖的源码缩进。
        """
        if physical_row >= len(self.editor._flow_layout.rows):
            return 0.0
        row = self.editor._flow_layout.rows[physical_row]
        if row.role not in {"body", "start", "branch", "tail"} or not row.lane_indents:
            return 0.0
        leading = len(text) - len(text.lstrip())
        actual_indent = len(text[:leading].expandtabs(4))
        target_offset = self._flow_visual_indent(physical_row, row)
        space_width = QFontMetricsF(self.editor.font()).horizontalAdvance(" ")
        # 固定流程槽可能宽于当前字体的四个空格，允许负位移以把内嵌
        # 命令向右补齐；源码缩进和保存内容均不改变。
        return actual_indent * space_width - target_offset

    @staticmethod
    def _show_flow_command_text(row) -> bool:
        """表格模式仅显示条件头，分支和结束节点由流程线表达。"""
        return not is_flow_only_table_command(row.command)

    def _show_row_text(self, physical_row: int, row) -> bool:
        """根据统一源码行映射决定正文文字是否可见。"""
        text = self.editor.model.rows[physical_row] if 0 <= physical_row < len(self.editor.model.rows) else ""
        if is_flow_only_text(text):
            return False
        ref = self.editor.source_line_for_block(physical_row)
        if ref is not None:
            return ref.display_mode.value != "flow_only"
        # 编辑后的流程布局尚未完成重建时，以当前源码文本作为即时回退，
        # 避免旧布局让结构节点文字短暂出现在流程线上。
        return self._show_flow_command_text(row)

    def _flow_visual_indent(self, physical_row: int, row) -> float:
        """返回表格正文中流程行的视觉缩进像素。"""
        del physical_row  # 保留参数以兼容委托内部调用。
        return float(row.visual_level * FLOW_LANE_OFFSET)

    def paint(self, painter, option, index):
        physical_row = int(index.data(Qt.ItemDataRole.UserRole) or 0)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        rect = option.rect
        painter.save()
        painter.fillRect(rect, QColor("#1e1e1e"))
        if physical_row == self.editor.current_row and self.editor.hasFocus():
            painter.fillRect(rect, QColor("#2a2d2e"))
        if self.editor.display_line_number(physical_row) in self.editor._breakpoint_lines:
            painter.fillRect(rect, QColor("#6b3030"))

        self._paint_flow(painter, rect, physical_row, text)
        painter.setPen(QColor("#707074"))
        if self.editor.display_line_number(physical_row) in self.editor._breakpoint_lines:
            metrics = self.editor.gutter_metrics()
            diameter = metrics.breakpoint_diameter
            left = rect.left() + (self.editor.breakpoint_gutter_width() - diameter) // 2
            middle = rect.top() + self.editor._line_height // 2
            painter.setBrush(QColor("#e51400"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(left, middle - diameter // 2, diameter, diameter)
        painter.setPen(QColor("#707074"))
        number_left, number_width = self.editor.line_number_text_geometry()
        painter.drawText(
            rect.left() + number_left,
            rect.top(),
            number_width,
            self.editor._line_height,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            str(self.editor.display_line_number(physical_row)),
        )
        if physical_row in self.editor._flow_layout.fold_ranges:
            self.editor._paint_fold_marker(
                painter,
                rect.left() + self.editor.fold_marker_right(),
                rect.top() + self.editor._line_height // 2,
                physical_row in self.editor._collapsed_flow_starts,
            )
        if self.editor.has_parameter_marker(physical_row):
            self._paint_parameter_marker(painter, rect, physical_row)

        code_left = rect.left() + self.editor.code_left()
        # 行号和流程线绘制会改变 painter 的当前画笔，正文必须显式
        # 恢复主题文本色，否则未高亮的普通代码会变成灰色行号色。
        painter.setPen(self.editor.view.palette().color(QPalette.ColorRole.Text))
        if self.editor._active_editor is None:
            row = self.editor._flow_layout.rows[physical_row]
            if self._show_row_text(physical_row, row):
                layout = self._text_layout(text, physical_row)
                shift = self._body_visual_shift(text, physical_row)
                layout.draw(
                    painter,
                    QPoint(round(code_left - shift), rect.top() + self.editor._text_top),
                )
        painter.restore()

    def _paint_parameter_marker(self, painter, rect, physical_row):
        # 参数标记位于正文前装饰带的左端，给流程线保留独立的绘制轨道。
        right = rect.left() + self.editor.line_number_width() + 7
        middle = rect.top() + self.editor._line_height // 2
        pen = painter.pen()
        pen.setColor(QColor("#8c8c8c"))
        pen.setWidth(1)
        painter.setPen(pen)
        if physical_row == self.editor._parameter_panel_row:
            painter.drawLine(right - 7, middle - 2, right - 3, middle + 2)
            painter.drawLine(right - 3, middle + 2, right + 1, middle - 2)
        else:
            painter.drawLine(right - 7, middle - 3, right - 3, middle)
            painter.drawLine(right - 3, middle, right - 7, middle + 3)

    def _paint_flow(self, painter, rect, physical_row, text):
        if physical_row >= len(self.editor._flow_layout.rows):
            return
        row = self.editor._flow_layout.rows[physical_row]
        if row.role == "body" and not row.active_lanes and not row.ends:
            return
        # 轨道由流程头的缩进决定，跨空行和尾部时不改变横坐标。
        left = rect.left() + self.editor.line_number_width()
        code_left = rect.left() + self.editor.code_left()
        leading = len(text) - len(text.lstrip())
        space_width = QFontMetricsF(self.editor.font()).horizontalAdvance(" ")
        target_offset = self._flow_visual_indent(physical_row, row)
        actual_indent = len(text[:leading].expandtabs(4))
        # 连接线收口到视觉文本起点；若仍使用源码缩进列，正文左移后
        # 横线会跨过一整层空白，看起来像缩进异常变宽。
        # 横向入口和尾部出口使用与普通源码相同的长度及文字留白。
        code_end = code_left + target_offset - 2
        # 正文视觉上左移到所属判断命令列后，连接线也要在同一列收口，
        # 否则箭头会仍然停在源码缩进位置，造成命令和正文错位。
        # 流程连接线仍按源码首字符边界收口；正文视觉左移只影响文字，
        # 不能让嵌套轨道在空行或尾部被裁短。
        lane_start = left + 10
        middle = rect.top() + self.editor._line_height // 2
        end_if_stem_to = rect.bottom()
        if row.paint_type == FlowPaintType.CONDITIONAL_TAIL:
            next_row = physical_row + 1
            # 出口线只穿过连续空白行；遇到下一条真实代码立即收止，
            # 用户按回车增加空白行时，流程线会跟随空白区域延伸。
            if next_row >= len(self.editor.model.rows) or not self.editor.model.rows[next_row].strip():
                end_if_stem_to = max(
                    end_if_stem_to,
                    middle + FLOW_END_STEM_LENGTH,
                )
        painter.save()
        # 空行没有文字，允许各层竖线穿过；有文字时仅裁剪到首字符之前，
        # 不能把被裁剪的轨道挪到边界，否则会形成假的合流线。
        # 裁剪边界按源码首字符保留所有嵌套轨道；横线终点则单独使用
        # 视觉起始列，避免紧凑缩进时把更深层竖线一并裁掉。
        clip_right = (max(code_end, code_left + actual_indent * space_width - 4)
                      if text.strip() else rect.right())
        clip_height = max(rect.height(), end_if_stem_to - rect.top() + 1)
        painter.setClipRect(QRect(left, rect.top(), max(1, clip_right - left + 1), clip_height),
                            Qt.ClipOperation.IntersectClip)
        pen = painter.pen()
        dark = self.editor.palette().base().color().lightness() < 128
        pen.setColor(QColor("#ffb000" if dark else "#c77a00"))
        pen.setWidth(self.editor._flow_line_width)
        pen.setStyle({
            "dash": Qt.PenStyle.DashLine,
            "dot": Qt.PenStyle.DotLine,
            "dash_dot": Qt.PenStyle.DashDotLine,
        }.get(self.editor._flow_line_style, Qt.PenStyle.SolidLine))
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        def lane_x(lane):
            return flow_lane_x_for_level(
                lane_start + FLOW_LANE_OFFSET,
                flow_lane_visual_level(row, lane),
            )

        def draw_connector(x, *, arrow, down_stem_to=None, draw_shaft=True, stem_x=None):
            """绘制统一长度的横线、可选右向箭头及结束节点下行线。"""
            # 连接线的箭头尖端固定在文字前 2px，横线长度由目标列决定；
            # 目标过近时仍至少保留一个完整连接段，避免箭头被压扁。
            geometry = connector_geometry(
                x,
                middle,
                tip=code_end,
                arrow=arrow,
                show_arrows=self.editor._flow_show_arrows,
                down_stem_to=down_stem_to,
                stem_x=stem_x,
            )
            paint_flow_connector(painter, geometry, pen.color(), draw_shaft=draw_shaft)

        collapsed = physical_row in self.editor._collapsed_flow_starts
        segments = set()
        # active_lanes 是处理完当前命令后仍打开的层，尾部的入线必须
        # 从 ends 补回。头部从中线向下，尾部从上边界到中线，不能贯穿整行。
        for level in set(row.active_lanes) | set(row.ends):
            if collapsed and level == row.lane:
                continue
            # 否则之后主轨道已切换为结束出口线，跳过旧活动轨道，
            # 避免假分支正文中出现左右两条竖线。
            if level in row.closing_lanes_before or (
                row.role == "branch" and level == row.lane
            ):
                continue
            if row.paint_type == FlowPaintType.CONDITIONAL_TAIL and level == row.lane:
                continue
            # 流程头的主竖线从行顶开始，完整穿过横向入口线。
            top = middle if row.role == "start" and level == row.lane else rect.top()
            bottom = (
                middle
                if level in row.ends or (row.role == "branch" and level == row.lane)
                else rect.bottom()
            )
            segments.add((lane_x(level), top, bottom))
        for x, top, bottom in segments:
            painter.drawLine(x, top, x, bottom)
        if row.role == "start":
            x = lane_x(row.lane)
            draw_connector(x, arrow=False)
        elif row.role == "branch" or row.role == "tail":
            x = lane_x(row.lane)
            draw_connector(
                x,
                arrow=row.paint_type != FlowPaintType.CONDITIONAL_TAIL,
                draw_shaft=row.paint_type != FlowPaintType.CONDITIONAL_TAIL,
                stem_x=lane_x(row.lane) + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_LENGTH) / 2),
                down_stem_to=(
                    end_if_stem_to
                    if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                    else None
                ),
            )
        for lane in row.entries:
            x = lane_x(lane)
            draw_connector(x, arrow=True)
        for lane in row.ends:
            if row.role == "tail" and lane == row.lane:
                continue
            x = lane_x(lane)
            if row.role == "body" and physical_row < len(self.editor._flow_layout.rows) - 1:
                # 没有显式“如果结束”时，条件正文结束后沿主轨道向下
                # 连接后续普通代码，路径形态与流程图一致。
                painter.drawLine(x, middle, x, rect.bottom() - 2)
                self._down_arrow(painter, x, rect.bottom() - 2)
            else:
                draw_connector(x, arrow=True)
        # 条件路径元数据由布局层提供；基础轨道绘制仍负责稳定的可见
        # 连线，避免在折叠头部把隐藏区间重复画回视口。
        self._paint_conditional(painter, rect, row, physical_row, lane_x, code_end, middle)
        painter.restore()

    def _paint_conditional(self, painter, rect, row, physical_row, lane_x, code_end, middle):
        """绘制条件失败跳转、成立分支出口和公共汇合箭头。"""
        if any(stroke.owner in self.editor._collapsed_flow_starts for stroke in row.conditional_strokes):
            return
        for stroke in row.conditional_strokes:
            # 失败路径沿主轨道，成立分支出口使用右侧辅助轨道，
            # 形成“进入否则”和“越过否则后汇合”两条平行路径。
            x = lane_x(stroke.level) + (
                0 if stroke.route == "false"
                else max(4, self.editor.fontMetrics().horizontalAdvance(" "))
            )
            top = middle if stroke.top == "middle" else rect.top()
            bottom = middle if stroke.bottom == "middle" else rect.bottom()
            painter.drawLine(x, top, x, bottom)
            if stroke.arrow == "right" or stroke.arrow == "merge":
                geometry = connector_geometry(x, middle, tip=code_end, arrow=True)
                paint_flow_connector(painter, geometry, painter.pen().color())


    @staticmethod
    def _down_arrow(painter, x, y):
        painter.drawLine(x - 3, y - 5, x, y)
        painter.drawLine(x + 3, y - 5, x, y)


class InlineBodyEditor(QWidget):
    """表格模式正文控件，兼容原 InlineBodyEditor 的公共编辑接口。"""

    activated = Signal()
    draft_changed = Signal()
    committed = Signal()
    validation_failed = Signal(str)
    history_requested = Signal(bool)
    breakpoint_requested = Signal(int)
    flow_layout_changed = Signal()
    textChanged = Signal()
    blockCountChanged = Signal(int)
    cursorPositionChanged = Signal()

    def __init__(self, commands, syntax_registry: SyntaxRegistry | None = None):
        super().__init__()
        self.commands = commands
        self.syntax_registry = syntax_registry or build_syntax_registry()
        _apply_code_palette(self)
        self._completion_entries = tuple(self.syntax_registry.completion_entries())
        self._first_line_number = 1
        self._minimum_line_number_width = 36
        # 流程线样式与普通代码编辑器保持一致，默认细点线匹配参考图。
        self._flow_line_style = "dot"
        self._flow_line_width = 1
        self._flow_show_arrows = True
        self._breakpoint_lines: set[int] = set()
        self._flow_layout = FlowGuideLayout()
        self._source_line_map = SourceLineMap()
        self._flow_text = ""
        self._pending_flow_text: str | None = None
        self._collapsed_flow_starts: set[int] = set()
        self._hidden_flow_rows: set[int] = set()
        self._parameter_invocations: dict[int, ParameterInvocation] = {}
        self._parameter_panel_row = -1
        self._baseline = self._document_text()
        self._cursor = QTextCursor()
        self._active_editor: StructuredTextEditor | None = None
        self._loading = False
        self.model = StructuredBodyModel(self)
        self.view = _StructuredBodyView(self, self)
        self.view.setObjectName("StructuredBodyView")
        self.view.setStyleSheet(
            "QListView#StructuredBodyView { background: #1e1e1e; color: #d4d4d4; "
            "border: 0; outline: none; padding: 0; }"
            "QListView#StructuredBodyView::item { padding: 0; border: 0; }"
            "QListView#StructuredBodyView::item:selected { background: transparent; }"
        )
        self.view.setModel(self.model)
        self.delegate = StructuredBodyDelegate(self, self.view)
        self.view.setItemDelegate(self.delegate)
        self.view.setUniformItemSizes(True)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
                                  | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.view.setFrameShape(QListView.Shape.NoFrame)
        self.view.setSpacing(0)
        self.view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.selectionModel().currentChanged.connect(self._on_current_changed)
        self.model.dataChanged.connect(lambda *_: self.view.viewport().update())
        self._text_editor = StructuredTextEditor(self, self.view.viewport())
        _apply_code_palette(self._text_editor)
        self._text_editor.setFont(self.font())
        self._text_editor.set_completion_entries(self._completion_entries)
        self._document = self._text_editor.document()
        self.highlighter = self._text_editor.highlighter
        self._text_editor.textChanged.connect(self._text_edited)
        self._text_editor.cursorPositionChanged.connect(self._text_cursor_changed)
        self._parameter_panel = InlineParameterPanel(self)
        self._parameter_panel.applied.connect(self._apply_parameter_values)
        self._parameter_panel.closed.connect(self._parameter_panel_closed)
        self._flow_timer = QTimer(self)
        self._flow_timer.setSingleShot(True)
        self._flow_timer.setInterval(45)
        self._flow_timer.timeout.connect(self._apply_flow_guides)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.try_sync)
        self._line_height = max(1, self.fontMetrics().lineSpacing())
        self._text_top = 0
        self._indent_width = max(12, 4 * self.fontMetrics().horizontalAdvance(" "))
        self.setObjectName("InlineBodyEditor")
        self.setAccessibleName("子程序代码正文")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusProxy(self.view)
        self.line_number_area = _BodyGutter(self)
        self.flow_guide_area = _BodyGutter(self, flow=True)
        self.parameter_marker_area = _BodyGutter(self, parameter=True)
        self._set_text(self._baseline, reset_folds=True)
        self._refresh_flow_guides(immediate=True)
        self._document.setModified(False)
        self.fit_content()

    def apply_editor_settings(self, settings) -> None:
        """同步全局字体及流程线设置到表格正文绘制层。"""
        self.setFont(QFont(settings.font_family, settings.font_size))
        self._flow_line_style = str(getattr(settings, "flow_line_style", "dot"))
        self._flow_line_width = int(getattr(settings, "flow_line_width", 1))
        self._flow_show_arrows = bool(getattr(settings, "flow_show_arrows", True))
        self._text_editor.setFont(self.font())
        self._line_height = max(1, self.fontMetrics().lineSpacing())
        self._indent_width = max(12, 4 * self.fontMetrics().horizontalAdvance(" "))
        self.fit_content()
        self.view.viewport().update()

    def _document_text(self):
        return self.commands.read_body()

    @property
    def pending(self):
        return self.toPlainText() != self._baseline

    def document(self):
        return self._document

    def viewport(self):
        return self.view.viewport()

    def verticalScrollBar(self):
        return self.view.verticalScrollBar()

    def verticalScrollBarPolicy(self):
        return self.view.verticalScrollBarPolicy()

    def horizontalScrollBar(self):
        return self.view.horizontalScrollBar()

    def horizontalScrollBarPolicy(self):
        return self.view.horizontalScrollBarPolicy()

    def viewportMargins(self):
        # 兼容旧调用者；真正的 QListView viewport 不使用该边距，代码正文
        # 由 Delegate 统一计算起点，因此流程线不会把每行文字整体推右。
        return QMargins(self.line_number_width() + self.flow_guide_width(), 0, 0, 0)

    def _set_text(self, text: str, *, reset_folds=False):
        text = trim_nonblank_line_ends(text)
        if reset_folds:
            self._collapsed_flow_starts.clear()
            self._hidden_flow_rows.clear()
        self._loading = True
        try:
            self._text_editor.setPlainText(text)
            with QSignalBlocker(self.view.selectionModel()):
                self.model.set_text(text)
                if reset_folds:
                    self.model.set_hidden_rows(set())
        finally:
            self._loading = False
        self._cursor = self._text_editor.textCursor()
        self._flow_text = ""
        self._parameter_panel.hide()
        self._parameter_panel_row = -1
        self.fit_content()

    def setPlainText(self, text: str):
        self._set_text(text, reset_folds=True)
        self._refresh_flow_guides(immediate=True)
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())

    def toPlainText(self):
        return self._document.toPlainText()

    def blockCount(self):
        return self._document.blockCount()

    def textCursor(self):
        return QTextCursor(self._text_editor.textCursor())

    def setTextCursor(self, cursor):
        if cursor is None or cursor.document() is not self._document:
            return
        self._text_editor.setTextCursor(cursor)
        self._cursor = QTextCursor(cursor)
        self._set_current_row(self._cursor.blockNumber())
        self.cursorPositionChanged.emit()
        self.view.viewport().update()

    def cursorRect(self):
        view_row = self.model.view_row(self.current_row)
        rect = self.view.visualRect(self.model.index(max(0, view_row), 0)) if view_row >= 0 else QRect()
        return QRect(self.code_left(), rect.top(), 1, self._line_height)

    def ensureCursorVisible(self):
        view_row = self.model.view_row(self.current_row)
        if view_row >= 0:
            self.view.scrollTo(self.model.index(view_row, 0), QAbstractItemView.ScrollHint.EnsureVisible)

    def setFocus(self, reason=Qt.FocusReason.OtherFocusReason):
        if self._active_editor is not None:
            return self._text_editor.setFocus(reason)
        return self.view.setFocus(reason)

    def hasFocus(self):
        return self.view.hasFocus() or self._text_editor.hasFocus() or super().hasFocus()

    @property
    def current_row(self):
        return self._cursor.blockNumber() if self._cursor.isNull() is False else 0

    def _set_current_row(self, row: int):
        view_row = self.model.view_row(row)
        if view_row >= 0:
            self.view.setCurrentIndex(self.model.index(view_row, 0))

    def _on_current_changed(self, current, previous):
        if current.isValid():
            row = int(current.data(Qt.ItemDataRole.UserRole) or 0)
            block = self._document.findBlockByNumber(row)
            if block.isValid():
                self._cursor.setPosition(block.position())
        self.cursorPositionChanged.emit()
        self.activated.emit()
        self.view.viewport().update()

    def _begin_text_edit(self, row: int | None = None, *, at_end: bool = False) -> None:
        """显示覆盖正文编辑器，并让它接管完整文本的鼠标和键盘操作。"""
        already_active = self._active_editor is self._text_editor
        if row is not None:
            self._set_current_row(row)
            cursor = self._text_editor.textCursor()
            block = self._document.findBlockByNumber(row)
            if block.isValid():
                cursor.setPosition(block.position())
                if at_end:
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self._text_editor.setTextCursor(cursor)
        self._active_editor = self._text_editor
        self._position_text_editor()
        if not already_active:
            self._text_editor.show()
            self._text_editor.raise_()
        self._text_editor.setFocus(Qt.FocusReason.MouseFocusReason)
        self.view.viewport().update()

    def _end_text_edit(self) -> None:
        """隐藏共享编辑层，保留文档中的草稿和光标位置。"""
        if self._active_editor is None:
            return
        self._cursor = QTextCursor(self._text_editor.textCursor())
        self._active_editor = None
        self._text_editor.clearFocus()
        self._text_editor.hide()
        self.view.viewport().update()

    def _position_text_editor(self) -> None:
        if not hasattr(self, "_text_editor"):
            return
        viewport = self.view.viewport()
        self._text_editor.setGeometry(
            QRect(self.code_left(), 0, max(1, viewport.width() - self.code_left()), viewport.height())
        )

    def _text_edited(self) -> None:
        if self._loading:
            return
        text = self._document.toPlainText()
        self.model.set_text(text)
        self._cursor = QTextCursor(self._text_editor.textCursor())
        self.fit_content()
        self._refresh_flow_guides()
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())
        self._schedule_sync()

    def _text_cursor_changed(self) -> None:
        self._cursor = QTextCursor(self._text_editor.textCursor())
        # 切换 QListView 当前项会触发 selectionModel 的回调；在跨行选区
        # 更新期间阻断该回调，避免 Qt 重新定位编辑器光标并折叠选区。
        with QSignalBlocker(self.view.selectionModel()):
            self._set_current_row(self._cursor.blockNumber())
        self.cursorPositionChanged.emit()
        self.view.viewport().update()

    def start_current_row_edit(self):
        index = self.view.currentIndex()
        if index.isValid():
            self._begin_text_edit(int(index.data(Qt.ItemDataRole.UserRole)), at_end=True)

    def _reopen_row_editor(self, row: int, column: int) -> None:
        """回车拆行后重新进入目标行，并恢复光标列。"""
        if not 0 <= row < len(self.model.rows):
            return
        self._begin_text_edit(row)
        cursor = self._text_editor.textCursor()
        block = self._document.findBlockByNumber(row)
        if block.isValid():
            cursor.setPosition(block.position() + min(max(0, column), len(block.text())))
            self._text_editor.setTextCursor(cursor)

    def insert_row_after_current(self):
        if self._active_editor is not None:
            self._end_text_edit()
        row = self.current_row
        rows = self.model.rows
        if not rows:
            self.setPlainText("")
            return
        rows[row:row + 1] = [rows[row], ""]
        self._set_text("\n".join(rows), reset_folds=False)
        self._refresh_flow_guides(immediate=True)
        self._set_current_row(row + 1)
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())
        self._schedule_sync()

    def show_context_menu(self, point: QPoint):
        index = self.view.indexAt(point)
        if index.isValid():
            self._set_current_row(int(index.data(Qt.ItemDataRole.UserRole) or 0))
            # 正文区域右键直接进入行编辑，使用 QPlainTextEdit 原生菜单，
            # 这样选区、剪贴板和撤销状态都与源码模式保持一致。
            if point.x() >= self.code_left() and self._active_editor is None:
                self.view.edit(index)
            editor = self._active_editor
            if (point.x() >= self.code_left() and editor is not None
                    and editor.geometry().contains(point)):
                local = editor.viewport().mapFrom(self.view.viewport(), point)
                editor.setTextCursor(editor.cursor_for_visual_position(local))
                menu = editor.createStandardContextMenu()
                menu.addSeparator()
                menu.addAction("在下方插入行", self.insert_row_after_current)
                menu.exec(editor.viewport().mapToGlobal(local))
                return
        menu = QMenu(self)
        menu.addAction("撤销", self.undo).setShortcut(QKeySequence.StandardKey.Undo)
        menu.addAction("重做", self.redo).setShortcut(QKeySequence.StandardKey.Redo)
        menu.addSeparator()
        menu.addAction("剪切", self.cut).setShortcut(QKeySequence.StandardKey.Cut)
        menu.addAction("复制", self.copy).setShortcut(QKeySequence.StandardKey.Copy)
        menu.addAction("粘贴", self.paste).setShortcut(QKeySequence.StandardKey.Paste)
        menu.addAction("全选", self.selectAll).setShortcut(QKeySequence.StandardKey.SelectAll)
        menu.addSeparator()
        menu.addAction("在下方插入行", self.insert_row_after_current)
        menu.exec(self.view.viewport().mapToGlobal(point))

    def code_left(self):
        # 参数标记后从固定轨道起点绘制完整横线，并保留与普通源码
        # 相同的文字留白，避免箭头侵入首字符。
        return self.line_number_width() + 10 + FLOW_LANE_OFFSET

    def display_line_number(self, block_number: int):
        return self._first_line_number + block_number

    def set_line_number_origin(self, first_line_number: int, minimum_width: int = 36):
        self._first_line_number = first_line_number
        self._minimum_line_number_width = minimum_width
        self._update_geometry()

    def line_number_width(self):
        last_line = str(self.display_line_number(max(0, self.blockCount() - 1)))
        number_width = self.fontMetrics().horizontalAdvance(last_line) + 2 * self.gutter_item_padding()
        return max(
            self._minimum_line_number_width,
            self.breakpoint_gutter_width() + number_width + self.fold_marker_gutter_width(),
        )

    def flow_guide_width(self):
        # 兼容旧布局查询；实际流程线绘制在 Delegate 的代码区域内。
        if self._flow_layout.depth:
            return FLOW_GUIDE_GUTTER_WIDTH
        return 18 if self._parameter_invocations else 0

    @staticmethod
    def flow_guide_gutter_width():
        return FLOW_GUIDE_GUTTER_WIDTH

    def gutter_metrics(self):
        """返回当前字体对应的行号栏图标和槽位尺寸。"""
        return gutter_metrics(self.fontMetrics().height())

    def gutter_item_padding(self):
        """返回三个栏位项目统一使用的横向间距。"""
        return self.gutter_metrics().item_padding

    def breakpoint_gutter_width(self):
        """返回随字体缩放的断点槽位宽度。"""
        return self.gutter_metrics().slot_width

    def fold_marker_gutter_width(self):
        """返回随字体缩放的折叠槽位宽度。"""
        return self.gutter_metrics().slot_width

    def flow_folding_enabled(self):
        return True

    def line_number_text_geometry(self):
        padding = self.gutter_item_padding()
        return self.breakpoint_gutter_width() + padding, max(
            1,
            self.line_number_width()
            - self.breakpoint_gutter_width()
            - self.fold_marker_gutter_width()
            - 2 * padding
        )

    def fold_marker_right(self):
        """返回折叠箭头右端坐标，使其在独立槽位内水平居中。"""
        metrics = self.gutter_metrics()
        marker_left = self.line_number_width() - self.fold_marker_gutter_width()
        marker_x = marker_left + (self.fold_marker_gutter_width() - metrics.fold_marker_size) // 2
        return max(0, marker_x + metrics.fold_marker_size)

    def fold_marker_hit_start(self):
        """返回折叠点击区左边界，右侧留白继续响应点击。"""
        return max(
            0,
            self.line_number_width() - self.fold_marker_gutter_width(),
        )

    def _update_geometry(self):
        self._line_height = max(1, self.fontMetrics().lineSpacing())
        self._text_top = max(0, (self._line_height - self.fontMetrics().height()) // 2)
        self._indent_width = max(12, 4 * self.fontMetrics().horizontalAdvance(" "))
        self.view.setMinimumHeight(max(1, self._line_height))
        self.line_number_area.setGeometry(0, 0, self.line_number_width(), self.height())
        # 流程线由 Delegate 在列表项中绘制。保留这个兼容控件及其可见状态，
        # 但不给它覆盖正文的宽度，避免与 Delegate 重复绘制并压住首字符。
        self.flow_guide_area.setGeometry(self.line_number_width() + 1, 0, 1, self.height())
        self.flow_guide_area.setVisible(bool(self._flow_layout.depth))
        # 参数标记点击区与委托绘制的图标保持同一坐标；控件本身不绘制
        # 内容，点击范围止于流程轨道之前。
        self.parameter_marker_area.setGeometry(self.line_number_width(), 0, 10, self.height())
        self.parameter_marker_area.setVisible(any(self.has_parameter_marker(row) for row in self._parameter_invocations))
        self.view.setGeometry(self.rect())
        self._position_text_editor()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_geometry()

    def fit_content(self):
        document_margin = self._document.documentMargin()
        margins = self.contentsMargins()
        target_height = ceil(
            self.visible_block_count() * self._line_height
            + document_margin * 2
            + margins.top() + margins.bottom() + 2
        )
        if self.height() != target_height:
            self.setFixedHeight(target_height)
        self._update_geometry()

    def visible_block_count(self):
        return max(1, self.model.rowCount())

    def _refresh_flow_guides(self, immediate=False):
        text = self.toPlainText()
        if text == self._flow_text and not immediate:
            return
        if immediate:
            self._flow_timer.stop()
            self._apply_flow_guides(text)
        else:
            self._pending_flow_text = text
            self._flow_timer.start()

    def _apply_flow_guides(self, text=None):
        text = self.toPlainText() if text is None else text
        self._flow_text = text
        lines = text.split("\n")
        self._flow_layout = build_flow_guides(lines)
        self._rebuild_source_line_map()
        self._parameter_invocations = collect_parameter_invocations(lines)
        self._collapsed_flow_starts.intersection_update(self._flow_layout.fold_ranges)
        self._apply_flow_fold_visibility(emit_layout_change=False)
        self._update_geometry()
        self.flow_guide_area.setVisible(bool(self._flow_layout.depth))
        self.view.viewport().update()
        self.flow_layout_changed.emit()

    def toggle_flow_fold(self, start_row: int):
        if start_row not in self._flow_layout.fold_ranges:
            return False
        if start_row in self._collapsed_flow_starts:
            self._collapsed_flow_starts.remove(start_row)
        else:
            self._collapsed_flow_starts.add(start_row)
            block = self._document.findBlockByNumber(start_row)
            if block.isValid():
                self.setTextCursor(QTextCursor(block))
        self._apply_flow_fold_visibility()
        return True

    def _apply_flow_fold_visibility(self, *, emit_layout_change=True):
        hidden: set[int] = set()
        for start in self._collapsed_flow_starts:
            hidden.update(range(start + 1, self._flow_layout.fold_ranges.get(start, start) + 1))
        self._hidden_flow_rows = hidden
        self._rebuild_source_line_map()
        self.model.set_hidden_rows(hidden)
        block = self._document.firstBlock()
        while block.isValid():
            visible = block.blockNumber() not in hidden
            block.setVisible(visible)
            block.setLineCount(1 if visible else 0)
            block = block.next()
        self.fit_content()
        self.view.viewport().update()
        if emit_layout_change:
            self.flow_layout_changed.emit()

    def _rebuild_source_line_map(self) -> None:
        """重建表格正文的源码行双向映射。"""
        self._source_line_map = SourceLineMap.from_flow_layout(
            self.toPlainText().split("\n"),
            self._flow_layout,
            file_id=str(getattr(self.commands, "node_id", "")),
            first_source_line=self._first_line_number,
            embedded=True,
            hidden_rows=self._hidden_flow_rows,
        )

    def source_line_for_block(self, block_number: int):
        """返回表格正文物理行对应的源码状态。"""
        return self._source_line_map.editor_to_source(block_number)

    def _handle_gutter_click(self, point: QPoint):
        index = self.view.indexAt(QPoint(self.view.width() // 2, point.y()))
        if not index.isValid():
            return
        row = int(index.data(Qt.ItemDataRole.UserRole) or 0)
        if point.x() >= self.fold_marker_hit_start():
            self.toggle_flow_fold(row)
            return
        self.breakpoint_requested.emit(self.display_line_number(row))

    def _paint_fold_marker(self, painter, right, middle, collapsed):
        metrics = self.gutter_metrics()
        pen = painter.pen()
        pen.setColor(QColor("#8c8c8c"))
        pen.setWidth(metrics.pen_width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for segment in fold_marker_segments(
            right,
            middle,
            collapsed=collapsed,
            size=metrics.fold_marker_size,
        ):
            painter.drawLine(*segment)

    def block_number_at_y(self, y):
        index = self.view.indexAt(QPoint(self.view.width() // 2, int(y)))
        return int(index.data(Qt.ItemDataRole.UserRole)) if index.isValid() else -1

    def block_at_y(self, y):
        row = self.block_number_at_y(y)
        return self.display_line_number(max(0, row))

    def set_breakpoint_lines(self, lines):
        self._breakpoint_lines = {int(line) for line in lines if int(line) > 0}
        self.view.viewport().update()

    def replace_row(self, row: int, text: str):
        rows = self.model.rows
        if not 0 <= row < len(rows):
            return
        replacement = text.split("\n")
        rows[row:row + 1] = replacement
        self._set_text("\n".join(rows), reset_folds=False)
        block = self._document.findBlockByNumber(row + len(replacement) - 1)
        if block.isValid():
            self._cursor.setPosition(block.position() + len(replacement[-1]))
            self._set_current_row(block.blockNumber())
        self._refresh_flow_guides(immediate=True)
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())
        self._schedule_sync()

    def _active_editor_changed(self, editor):
        if editor is not self._active_editor:
            return
        self._text_cursor_changed()
        self.draft_changed.emit()

    def _active_editor_cursor_changed(self, editor):
        """兼容旧信号接口，统一同步共享编辑器的完整文档光标。"""
        if editor is not self._active_editor:
            return
        self._text_cursor_changed()

    def insertPlainText(self, text: str):
        if self._active_editor is not None:
            self._active_editor.insertPlainText(text)
            return
        cursor = QTextCursor(self._cursor)
        cursor.insertText(text)
        position = cursor.position()
        self._set_text(cursor.document().toPlainText(), reset_folds=False)
        self._cursor.setPosition(min(position, self._document.characterCount() - 1))
        self._refresh_flow_guides(immediate=True)
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())
        self._schedule_sync()

    def format_code(self) -> bool:
        """格式化表格模式当前子程序正文并保持光标位置。"""
        source = self.toPlainText()
        formatted = format_code(source)
        if formatted == source:
            return False
        cursor_position = self.textCursor().position()
        self._set_text(formatted, reset_folds=False)
        cursor = self._text_editor.textCursor()
        cursor.setPosition(min(cursor_position, self._document.characterCount() - 1))
        self._text_editor.setTextCursor(cursor)
        self._cursor = QTextCursor(cursor)
        self._refresh_flow_guides(immediate=True)
        self.textChanged.emit()
        self.blockCountChanged.emit(self.blockCount())
        self._schedule_sync()
        return True

    def _schedule_sync(self):
        self.draft_changed.emit()
        self.timer.start()

    def has_parameter_marker(self, row: int) -> bool:
        """流程命令使用折叠标记，参数表入口只在普通函数行显示。"""
        invocation = self._parameter_invocations.get(row)
        return invocation is not None and invocation.syntax.category != "流程控制"

    def _parameter_panel_closed(self):
        self._parameter_panel_row = -1
        self.view.viewport().update()

    def toggle_parameter_panel(self, row: int):
        invocation = self._parameter_invocations.get(row)
        if invocation is None:
            return False
        if self._parameter_panel.isVisible() and self._parameter_panel_row == row:
            self._parameter_panel.hide()
            self._parameter_panel_row = -1
            self.view.viewport().update()
            return True
        view_row = self.model.view_row(row)
        if view_row < 0:
            return False
        item_rect = self.view.visualRect(self.model.index(view_row, 0))
        anchor = self.mapToGlobal(QPoint(self.line_number_width() + 22, item_rect.bottom()))
        self._parameter_panel_row = row
        self._parameter_panel.open_for(invocation, row, anchor)
        self.view.viewport().update()
        return True

    def _apply_parameter_values(self, payload, values):
        row, _invocation = payload
        current = parse_parameter_invocation(self.model.rows[row]) if 0 <= row < self.blockCount() else None
        if current is None:
            return
        self.replace_row(row, format_parameter_invocation(current, values))
        self._parameter_panel_row = -1
        self._parameter_panel.hide()

    def _word_under_cursor(self):
        block = self._cursor.block()
        text = block.text()
        pos = self._cursor.positionInBlock()
        match = next((candidate for candidate in re.finditer(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*", text)
                      if candidate.start() <= pos <= candidate.end()), None)
        if match is None:
            return "", self._cursor.position()
        return match.group(0), block.position() + match.start()

    def word_at_cursor(self):
        return self._word_under_cursor()[0]

    def rename_word(self, old, new):
        if not old or old == new:
            return 0
        text = self.toPlainText()
        pattern = re.compile(rf"(?<![\w\u4e00-\u9fff]){re.escape(old)}(?![\w\u4e00-\u9fff])")
        count = len(pattern.findall(text))
        if count:
            self.setPlainText(pattern.sub(new, text))
        return count

    def copy(self):
        if self._active_editor is not None:
            self._active_editor.copy()
            return
        QApplication.clipboard().setText(self.toPlainText())

    def cut(self):
        if self._active_editor is not None:
            self._active_editor.cut()
            return
        self.copy()
        rows = self.model.rows
        if rows:
            self.replace_row(self.current_row, "")

    def paste(self):
        if self._active_editor is not None:
            self._active_editor.paste()
            return
        self.insertPlainText(QApplication.clipboard().text())

    def selectAll(self):
        if self._active_editor is not None:
            self._active_editor.selectAll()
            return
        self.view.selectAll()

    def undo(self):
        if self._active_editor is not None:
            self._active_editor.undo()
            return
        self.history_requested.emit(False)

    def redo(self):
        if self._active_editor is not None:
            self._active_editor.redo()
            return
        self.history_requested.emit(True)

    def sync(self):
        self.timer.stop()
        if not self.pending:
            return False
        if self._document_text() != self._baseline:
            raise ValueError("代码正文已被其他操作修改，当前草稿仍保留；请先复制草稿再重新载入")
        changed = self.commands.replace_body(self.toPlainText())
        self._baseline = self.toPlainText()
        self._document.clearUndoRedoStacks()
        self._document.setModified(False)
        if changed:
            self.committed.emit()
        return changed

    def try_sync(self):
        try:
            return self.sync()
        except (ValueError, KeyError) as error:
            self.validation_failed.emit(str(error))
            return False

    def refresh(self):
        if self.pending:
            return
        text = self._document_text()
        if text == self._baseline:
            return
        self._set_text(text, reset_folds=True)
        # 基线记录编辑器实际载入的规范文本；非空行尾随空白会在
        # ``_set_text`` 中清理，避免刷新后立即被判定为未保存草稿。
        self._baseline = self.toPlainText()
        self._refresh_flow_guides(immediate=True)
        self.fit_content()

    def set_completion_entries(self, entries):
        self._completion_entries = tuple(entries)

    def stop_deferred_updates(self):
        self._flow_timer.stop()
        self.timer.stop()
        self._end_text_edit()
