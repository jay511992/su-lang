from __future__ import annotations

from PySide6.QtCore import QRegularExpression, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget


KEYWORDS = [
    "如果",
    "否则",
    "循环",
    "结束如果",
    "结束循环",
    "返回",
    "调用",
    "调试输出",
    "信息框",
    "程序集",
    "子程序",
    "参数",
    "局部变量",
    "全局变量",
]


class CodeHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.keyword_format = QTextCharFormat()
        self.keyword_format.setForeground(QColor("#c586c0"))
        self.keyword_format.setFontWeight(QFont.Weight.Bold)
        self.type_format = QTextCharFormat()
        self.type_format.setForeground(QColor("#4ec9b0"))
        self.comment_format = QTextCharFormat()
        self.comment_format.setForeground(QColor("#6a9955"))
        self.string_format = QTextCharFormat()
        self.string_format.setForeground(QColor("#ce9178"))
        self.number_format = QTextCharFormat()
        self.number_format.setForeground(QColor("#b5cea8"))

    def highlightBlock(self, text: str):
        for keyword in KEYWORDS:
            expression = QRegularExpression(
                rf"(?<![\u4e00-\u9fff\w]){keyword}(?![\u4e00-\u9fff\w])"
            )
            match = expression.match(text)
            while match.hasMatch():
                self.setFormat(match.capturedStart(), match.capturedLength(), self.keyword_format)
                match = expression.match(text, match.capturedEnd())
        for data_type in ("整数型", "小数型", "文本型", "逻辑型", "无返回值", "通用型"):
            start = 0
            while True:
                start = text.find(data_type, start)
                if start < 0:
                    break
                self.setFormat(start, len(data_type), self.type_format)
                start += len(data_type)
        comment_index = text.find("//")
        if comment_index >= 0:
            self.setFormat(comment_index, len(text) - comment_index, self.comment_format)
        for delimiter in ('"', "“"):
            start = text.find(delimiter)
            if start >= 0:
                closing = '"' if delimiter == '"' else "”"
                end = text.find(closing, start + 1)
                if end > start:
                    self.setFormat(start, end - start + 1, self.string_format)
        expression = QRegularExpression(r"\b\d+(?:\.\d+)?\b")
        match = expression.match(text)
        while match.hasMatch():
            self.setFormat(match.capturedStart(), match.capturedLength(), self.number_format)
            match = expression.match(text, match.capturedEnd())


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor.breakpoint_requested.emit(self.editor.block_at_y(event.position().y()))
        super().mousePressEvent(event)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    history_requested = Signal(bool)
    breakpoint_requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.delegate_history = False
        self._first_line_number = 1
        self._minimum_line_number_width = 36
        self._breakpoint_lines: set[int] = set()
        self.line_number_area = LineNumberArea(self)
        self.setObjectName("CodeEditor")
        self.setFont(QFont("Consolas", 10))
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("在此输入 SuLang / C++ 风格源码…")
        self.highlighter = CodeHighlighter(self.document())
        self.blockCountChanged.connect(self.update_line_number_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.update_line_number_width(0)
        self.highlight_current_line()

    def display_line_number(self, block_number: int) -> int:
        return self._first_line_number + block_number

    def set_line_number_origin(self, first_line_number: int, minimum_width: int = 36) -> None:
        if first_line_number < 1:
            raise ValueError("起始行号必须大于零")
        if (first_line_number, minimum_width) == (self._first_line_number, self._minimum_line_number_width):
            return
        self._first_line_number = first_line_number
        self._minimum_line_number_width = minimum_width
        self.update_line_number_width(0)
        self.line_number_area.update()

    def line_number_width(self):
        last_line = str(self.display_line_number(self.blockCount() - 1))
        return max(self._minimum_line_number_width, 16 + self.fontMetrics().horizontalAdvance(last_line))

    def update_line_number_width(self, _new_block_count):
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)
        content_rect = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(content_rect.left(), content_rect.top(), self.line_number_width(), content_rect.height())
        )

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        content_rect = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(content_rect.left(), content_rect.top(), self.line_number_width(), content_rect.height())
        )

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor("#252526"))
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                if block_number + 1 in self._breakpoint_lines:
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(5, top + 4, 10, 10)
                painter.setPen(QColor("#858585"))
                painter.drawText(
                    0,
                    top,
                    self.line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(self.display_line_number(block_number)),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def block_at_y(self, y: float) -> int:
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            height = self.blockBoundingRect(block).height()
            if top <= y < top + height:
                return self.display_line_number(block.blockNumber())
            top += height
            block = block.next()
        return self.display_line_number(max(0, self.blockCount() - 1))

    def set_breakpoint_lines(self, lines: set[int] | list[int]) -> None:
        self._breakpoint_lines = {int(line) for line in lines if int(line) > 0}
        self.line_number_area.update()

    def highlight_current_line(self):
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(QColor("#2a2d2e"))
        selection.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        self.setExtraSelections([selection])

    def keyPressEvent(self, event):
        if self.delegate_history and event.matches(QKeySequence.StandardKey.Undo):
            self.history_requested.emit(False)
            return
        if self.delegate_history and event.matches(QKeySequence.StandardKey.Redo):
            self.history_requested.emit(True)
            return
        if event.key() == Qt.Key.Key_Tab:
            self.insertPlainText("    ")
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cursor = self.textCursor()
            current_line = cursor.block().text()
            indent = current_line[: len(current_line) - len(current_line.lstrip())]
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return
        super().keyPressEvent(event)

