from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression, QRect, QSize, Qt, QStringListModel, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCompleter, QPlainTextEdit, QTextEdit, QWidget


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
        self._completion_model = QStringListModel(self)
        self._completer = QCompleter(self._completion_model, self)
        self._completer.setWidget(self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchStartsWith)
        self._completer.activated.connect(self._insert_completion)
        self.textChanged.connect(self._update_completion)

    def set_completion_words(self, words: list[str] | set[str]) -> None:
        """设置代码补全候选词列表。"""
        self._completion_model.setStringList(sorted(set(words)))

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

    def _word_under_cursor(self) -> tuple[str, int]:
        """返回光标所在位置的单词及其起始光标位置。"""
        cursor = self.textCursor()
        text = cursor.block().text()
        pos = cursor.positionInBlock()
        match = None
        for candidate in re.finditer(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*", text):
            if candidate.start() <= pos <= candidate.end():
                match = candidate
                break
        if match is None:
            return "", cursor.position()
        word = match.group(0)
        start = cursor.block().position() + match.start()
        return word, start

    def _update_completion(self) -> None:
        """根据当前光标位置的单词更新补全弹出。"""
        word, _ = self._word_under_cursor()
        if not word:
            self._completer.popup().hide()
            return
        self._completer.setCompletionPrefix(word)
        if self._completer.completionCount() == 0:
            self._completer.popup().hide()
            return
        popup = self._completer.popup()
        popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width())
        self._completer.complete(rect)

    def _insert_completion(self, text: str) -> None:
        """将选中的补全文本插入到光标位置，替换原有单词。"""
        if not text:
            return
        cursor = self.textCursor()
        word, start = self._word_under_cursor()
        if word:
            cursor.setPosition(start)
            cursor.movePosition(QTextCursor.MoveOperation.Right,
                                QTextCursor.MoveMode.KeepAnchor, len(word))
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            cursor.insertText(text)
            cursor.endEditBlock()
        else:
            cursor.insertText(text)
        self.setTextCursor(cursor)

    def word_at_cursor(self) -> str:
        """返回光标处的单词，供重命名等外部操作使用。"""
        return self._word_under_cursor()[0]

    def rename_word(self, old: str, new: str) -> int:
        """在当前源码中替换 old 为 new，返回替换次数。"""
        if not old or old == new:
            return 0
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        cursor.beginEditBlock()
        count = 0
        text = self.toPlainText()
        # 按标识符边界匹配，避免子串误替换
        pattern = re.compile(rf"(?<![\w\u4e00-\u9fff]){re.escape(old)}(?![\w\u4e00-\u9fff])")
        result = pattern.sub(lambda _m: new, text)
        if result != text:
            count = len(pattern.findall(text))
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(result)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        return count

    def keyPressEvent(self, event):
        popup = self._completer.popup()
        if popup.isVisible():
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self._completer.insertCurrentCompletion()
                return
            if event.key() == Qt.Key.Key_Escape:
                popup.hide()
                return
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                event.ignore()
                return
        if event.matches(QKeySequence.StandardKey.Undo) and self.delegate_history:
            self.history_requested.emit(False)
            return
        if event.matches(QKeySequence.StandardKey.Redo) and self.delegate_history:
            self.history_requested.emit(True)
            return
        if event.key() == Qt.Key.Key_Tab and not popup.isVisible():
            self.insertPlainText("    ")
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not popup.isVisible():
            cursor = self.textCursor()
            current_line = cursor.block().text()
            indent = current_line[: len(current_line) - len(current_line.lstrip())]
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return
        if event.key() == Qt.Key.Key_Space and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._update_completion()
            return
        super().keyPressEvent(event)

