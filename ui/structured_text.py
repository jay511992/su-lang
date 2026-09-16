"""表格正文的原生文本编辑层，列表负责行装饰，此层负责完整文本操作。"""

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPalette, QTextCursor, QTextLine
from PySide6.QtWidgets import QFrame, QPlainTextEdit

from ui.code_editor import CodeEditor
from ui.source_line_map import is_flow_only_text


class StructuredTextEditor(CodeEditor):
    """每段正文共用一个文档，保留 Qt 的跨行选区、输入法和撤销栈。"""

    def __init__(self, owner, parent):
        self.owner = owner
        super().__init__(owner.syntax_registry, show_flow_guides=False, parent=parent)
        # 保留旧对象名，外部样式和插件可以继续识别表格正文编辑层。
        self.setObjectName("StructuredInlineRowEditor")
        self.setFrameStyle(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            "QPlainTextEdit#StructuredInlineRowEditor {"
            " background: transparent; color: #d4d4d4; border: 0; padding: 0;"
            " selection-background-color: #094771; selection-color: #ffffff; }"
            "QPlainTextEdit#StructuredInlineRowEditor::viewport {"
            " background: transparent; }"
        )
        # 样式表设置透明背景后重新应用调色板，确保 Qt 样式仍保留
        # 统一的文本和选区颜色。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        self.setPalette(palette)
        self.setContentsMargins(0, 0, 0, 0)
        self.document().setDocumentMargin(0)
        # 编辑层覆盖在列表委托之上；必须透明，否则点击进入编辑后会用
        # 不透明背景遮住进入缩进区的流程线。
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # 保留统一的深色调色板；透明样式和属性负责让底层委托流程线可见。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        self.setPalette(palette)
        self.setPlaceholderText("")
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 文本层只负责绘制和原生键盘编辑；鼠标由外层列表统一映射，
        # 这样拖动时不会因覆盖层抢走鼠标抓取而丢失跨行选区。
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def update_line_number_area(self, _rect, _dy):
        # 行号、断点和流程线由列表绘制，无需更新原生编辑器的侧栏。
        pass

    def _flow_only_text_fallback(self, text: str) -> bool:
        """兼容旧表格正文覆盖层，在布局刷新前继续隐藏结构命令文本。"""
        return is_flow_only_text(text)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.owner._active_editor is not self:
            return
        # 当前行和选区的背景由 Qt 在正文层绘制。流程正文的源码缩进
        # 只用于解析和编辑，视觉上仍需与判断命令列对齐；先覆盖原始
        # 位置，再按委托相同的偏移重绘，避免进入行编辑后出现错位。
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        self._paint_aligned_body_text(painter, event.rect())
        # 上一步会擦除源码位置到视觉位置之间的原生绘制区域，因此需要
        # 在最终文字坐标再次补绘光标，进入内嵌行编辑时不会跳回源码列。
        self._paint_visual_cursor(painter, event.rect())
        painter.end()

        # 之后复用同一委托补绘缩进空白里的流程线，避免背景擦掉内层
        # 轨道；行号区仍由列表负责。
        view = self.owner.view
        offset = self.viewport().mapFrom(view.viewport(), QPoint(0, 0))
        top = max(0, event.rect().top() - offset.y())
        first = view.indexAt(QPoint(0, top))
        if not first.isValid():
            return
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        for row in range(first.row(), self.owner.model.rowCount()):
            index = self.owner.model.index(row, 0)
            rect = view.visualRect(index).translated(offset)
            if rect.top() > event.rect().bottom():
                break
            physical_row = self.owner.model.physical_row(row)
            self.owner.delegate._paint_flow(painter, rect, physical_row, index.data())
        painter.end()

    def _editor_flow_background(self, block) -> QColor:
        """返回重绘流程正文时要恢复的表格行背景。"""
        line = self.owner.display_line_number(block.blockNumber())
        if line in self.owner._breakpoint_lines:
            return QColor("#6b3030")
        if block.blockNumber() == self.owner.current_row and self.owner.hasFocus():
            return QColor("#2a2d2e")
        return self.owner.view.palette().color(QPalette.ColorRole.Base)

    def _visual_cursor_rect(self) -> QRect | None:
        """返回兼容正文编辑层中与最终文字一致的光标位置。"""
        rect = super()._visual_cursor_rect()
        if rect is None:
            return None
        cursor = self.textCursor()
        block = cursor.block()
        if block.isValid():
            shift = self.owner.delegate._body_visual_shift(
                block.text(), block.blockNumber()
            )
            if abs(shift) > 0.5:
                rect.translate(-round(shift), 0)
        return rect

    def cursor_for_visual_position(self, point: QPoint) -> QTextCursor:
        """把视觉文字坐标映射回保留真实缩进的源码光标。"""
        probe = self.cursorForPosition(point)
        block = probe.block()
        if not block.isValid():
            return probe
        shift = self.owner.delegate._body_visual_shift(
            block.text(), block.blockNumber()
        )
        if abs(shift) <= 0.5:
            return probe
        layout = block.layout()
        line = layout.lineForTextPosition(max(0, probe.positionInBlock()))
        if not line.isValid():
            line = layout.lineAt(0)
        if not line.isValid():
            return probe
        # 使用 QTextLine 的真实字形边界反算位置，不能用字体平均宽度
        # 二次调用 cursorForPosition；中文与全角括号会因此偏一到两位。
        source_x = point.x() + shift - self.contentOffset().x()
        offset = line.xToCursor(
            source_x,
            QTextLine.CursorPosition.CursorBetweenCharacters,
        )
        offset = max(
            line.textStart(),
            min(line.textStart() + line.textLength(), offset),
        )
        mapped = QTextCursor(block)
        mapped.setPosition(block.position() + offset)
        return mapped

    def _paint_aligned_body_text(self, painter: QPainter, rect: QRect) -> None:
        """编辑层中的流程正文沿用表格委托的视觉对齐。"""
        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        palette = self.owner.view.palette()
        while block.isValid() and top <= rect.bottom():
            height = max(0, round(self.blockBoundingRect(block).height()))
            number = block.blockNumber()
            if height and rect.top() <= top + height and block.text().strip():
                text = block.text()
                row = self.owner._flow_layout.rows[number] if number < len(self.owner._flow_layout.rows) else None
                ref = self.owner.source_line_for_block(number)
                if (ref is not None and ref.display_mode.value == "flow_only") or (
                    row is not None and not self.owner.delegate._show_flow_command_text(row)
                ) or is_flow_only_text(text):
                    # 原生编辑器先绘制了源码文本；结构节点行需要整行擦除，
                    # 再由下层委托补画流程线，避免“否则/如果结束”残留。
                    painter.fillRect(
                        QRect(0, top, self.viewport().width(), height),
                        self._editor_flow_background(block),
                    )
                    top += height
                    block = block.next()
                    continue
                shift = self.owner.delegate._body_visual_shift(text, number)
                if abs(shift) > 0.5:
                    leading_len = len(text) - len(text.lstrip())
                    text_cursor = QTextCursor(block)
                    text_cursor.setPosition(block.position() + leading_len)
                    start = self.cursorRect(text_cursor).left()
                    text_width = QFontMetricsF(self.font()).horizontalAdvance(text[leading_len:])
                    visual_start = start - shift
                    clear_left = min(start, visual_start)
                    clear_right = max(start + text_width + 2, visual_start + text_width + 2)
                    painter.fillRect(
                        QRect(
                            round(clear_left),
                            top,
                            max(0, round(clear_right) - round(clear_left)),
                            height,
                        ),
                        self._editor_flow_background(block),
                    )
                    layout = block.layout()
                    line = layout.lineForTextPosition(leading_len)
                    if not line.isValid():
                        line = layout.lineAt(0)
                    if line.isValid():
                        draw_x = visual_start - line.cursorToX(leading_len)[0]
                        painter.setPen(palette.color(QPalette.ColorRole.Text))
                        layout.draw(
                            painter,
                            QPointF(round(draw_x), top),
                            self._selection_format_ranges(block),
                        )
            top += height
            block = block.next()

    def update_line_number_width(self, _count):
        self.setViewportMargins(0, 0, 0, 0)
        self._position_gutters()

    def _position_gutters(self):
        for name in ("line_number_area", "flow_guide_area", "parameter_marker_area"):
            area = getattr(self, name, None)
            if area is not None:
                area.hide()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.owner.activated.emit()

    def showEvent(self, event):
        # Qt 在透明窗口部件首次显示时可能重建样式调色板，重新应用
        # 编辑器颜色，避免点击进入编辑后文字颜色变黑。
        palette = self.palette()
        palette.setColor(palette.ColorRole.Base, QColor("#1e1e1e"))
        palette.setColor(palette.ColorRole.Text, QColor("#d4d4d4"))
        palette.setColor(palette.ColorRole.Highlight, QColor("#094771"))
        palette.setColor(palette.ColorRole.HighlightedText, QColor("#ffffff"))
        self.setPalette(palette)
        super().showEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Insert and not event.modifiers():
            self.owner.insert_row_after_current()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        menu.addSeparator()
        menu.addAction("在下方插入行", self.owner.insert_row_after_current)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def wheelEvent(self, event):
        # 正文高度随文本增长，纵向滚动交给外层子程序页面。
        event.ignore()
