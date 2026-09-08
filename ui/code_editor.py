from __future__ import annotations

from PySide6.QtCore import QRegularExpression, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat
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

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.line_number_area = LineNumberArea(self)
        self.setObjectName("CodeEditor")
        self.setFont(QFont("Consolas", 10))
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("在此输入易语言源码…")
        self.highlighter = CodeHighlighter(self.document())
        self.blockCountChanged.connect(self.update_line_number_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.update_line_number_width(0)
        self.highlight_current_line()

    def line_number_width(self):
        digits = len(str(max(1, self.blockCount())))
        return max(36, 16 + self.fontMetrics().horizontalAdvance("9") * digits)

    def update_line_number_width(self, _new_block_count):
        self.setViewportMargins(self.line_number_width(), 0, 0, 0)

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
                painter.setPen(QColor("#858585"))
                painter.drawText(
                    0,
                    top,
                    self.line_number_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(block_number + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def highlight_current_line(self):
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(QColor("#2a2d2e"))
        selection.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        self.setExtraSelections([selection])

    def keyPressEvent(self, event):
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

