"""底部输出和错误文本的时间、级别与可点击位置。"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timezone

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
)

from ui import themes
from ui.diagnostic_links import diagnostic_link

DIAGNOSTIC_ROW_HEIGHT = 20


def configure_output_table_header(header: QHeaderView) -> None:
    """底部表格使用错误列表的表头高度和文字边距。"""
    header.setFixedHeight(DIAGNOSTIC_ROW_HEIGHT)
    header.setStyleSheet("QHeaderView::section { padding: 0px 4px; }")
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

_TIME = re.compile(r"^\[\d{2}:\d{2}:\d{2}\]")
_LEVEL = re.compile(r"\[(?:错误|失败|警告|成功|完成|检查|开始|构建|输出|命令|程序输出|调试|配置|环境|IDE|代码)\]")


class DiagnosticHighlighter(QSyntaxHighlighter):
    """只对可见文本块着色，避免为每条日志创建富文本控件。"""

    def highlightBlock(self, text: str) -> None:
        semantic = themes.current_semantic()
        time_match = _TIME.match(text)
        if time_match:
            self._color(time_match.start(), time_match.end(), semantic.timestamp)
        for match in _LEVEL.finditer(text):
            label = match.group()
            color = (
                semantic.error if label in {"[错误]", "[失败]"} else
                semantic.warning if label == "[警告]" else
                semantic.success if label in {"[成功]", "[完成]", "[检查]"} else
                semantic.link
            )
            self._color(match.start(), match.end(), color)
        link = diagnostic_link(text, 0, entire_line=True)
        if link is not None:
            style = QTextCharFormat()
            style.setForeground(QColor(semantic.link))
            style.setFontUnderline(True)
            self.setFormat(link.start, link.end - link.start, style)

    def _color(self, start: int, end: int, color: str) -> None:
        style = QTextCharFormat()
        style.setForeground(QColor(color))
        self.setFormat(start, end - start, style)


class DiagnosticTextEdit(QPlainTextEdit):
    location_activated = Signal(str, int)
    location_position_activated = Signal(str, int, int)

    def __init__(self, *, timestamped: bool = False):
        super().__init__()
        self.timestamped = timestamped
        self._stream_open = False
        self._highlighter = DiagnosticHighlighter(self.document())
        self.setMouseTracking(True)

    def appendPlainText(self, text: str) -> None:
        lines = str(text).split("\n")
        if self.timestamped:
            stamp = datetime.now(timezone.utc).astimezone().strftime("[%H:%M:%S] ")
            text = "\n".join(f"{stamp}{line}" if line else "" for line in lines)
        super().appendPlainText(text)
        self._stream_open = False

    def clear(self) -> None:
        super().clear()
        self._stream_open = False

    def append_stream(self, text: str) -> None:
        """保留进程输出的分片和换行，每个新行只加一次时间。"""
        if not text:
            return
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        if not self._stream_open:
            if cursor.position() > 0:
                cursor.insertBlock()
            self._stream_open = True
            at_line_start = True
        else:
            at_line_start = cursor.positionInBlock() == 0
        for part in text.splitlines(keepends=True):
            if at_line_start and self.timestamped:
                cursor.insertText(datetime.now(timezone.utc).astimezone().strftime("[%H:%M:%S] "))
            cursor.insertText(part)
            at_line_start = part.endswith(("\n", "\r"))
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton or self.textCursor().hasSelection():
            return
        cursor = self.cursorForPosition(event.position().toPoint())
        link = diagnostic_link(
            cursor.block().text(), cursor.positionInBlock(), entire_line=self.objectName() == "ErrorList",
        )
        if link is not None:
            self.location_activated.emit(link.path, link.line)
            self.location_position_activated.emit(link.path, link.line, link.column)

    def mouseMoveEvent(self, event) -> None:
        cursor = self.cursorForPosition(event.position().toPoint())
        link = diagnostic_link(
            cursor.block().text(), cursor.positionInBlock(), entire_line=self.objectName() == "ErrorList",
        )
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if link else Qt.CursorShape.IBeamCursor)
        super().mouseMoveEvent(event)


class PathColumnDelegate(QStyledItemDelegate):
    """只在绘制时省略长目录，保留文件名、完整路径和跳转位置。"""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        option.textElideMode = Qt.TextElideMode.ElideMiddle


class DiagnosticListWidget(QTableWidget):
    """按类型筛选的诊断表格，布局接近 Visual Studio 错误列表。"""

    location_activated = Signal(str, int)
    location_position_activated = Signal(str, int, int)
    records_changed = Signal()

    def __init__(self):
        super().__init__(0, 4)
        self.setObjectName("ErrorList")
        self.setHorizontalHeaderLabels(("序号", "错误行", "说明", "文件"))
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().setMinimumSectionSize(DIAGNOSTIC_ROW_HEIGHT)
        self.verticalHeader().setDefaultSectionSize(DIAGNOSTIC_ROW_HEIGHT)
        header = self.horizontalHeader()
        configure_output_table_header(header)
        # 按字体预算数字列宽，避免每次追加都重新测量已有的所有单元格。
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        metrics = header.fontMetrics()
        self.setColumnWidth(0, max(metrics.horizontalAdvance("序号"), metrics.horizontalAdvance("88888") + 20) + 12)
        self.setColumnWidth(1, max(metrics.horizontalAdvance("错误行"), metrics.horizontalAdvance("8888888")) + 12)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.setItemDelegateForColumn(3, PathColumnDelegate(self))
        self._resize_file_column()
        self._counts = {"error": 0, "warning": 0, "message": 0}
        self.setMouseTracking(True)
        self._records: list[dict[str, object]] = []
        self._filters = {"error": True, "warning": True, "message": True}
        self._location_resolver: Callable[[str, int], tuple[str, int] | None] | None = None
        # 单击仅选中诊断；双击只跳转一次，避免先选文件再选函数时反复滚动项目树。
        self.itemDoubleClicked.connect(lambda item, *_args: self._activate_item(item))
        self._document = QTextDocument(self)
        self._document.setUndoRedoEnabled(False)

    def _resize_file_column(self) -> None:
        self.setColumnWidth(3, max(72, min(320, self.viewport().width() // 4)))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_file_column()

    def document(self) -> QTextDocument:
        """保留旧文本页测试和扩展调用所需的文档访问入口。"""
        return self._document

    def cursorRect(self, cursor: QTextCursor):
        """兼容旧的定位测试，将文档首行映射到首条诊断。"""
        row = min(max(0, cursor.blockNumber()), max(0, self.rowCount() - 1))
        return self.visualRect(self.model().index(row, 0))

    def appendPlainText(self, text: str) -> None:
        """将日志文本按行拆分为诊断行。"""
        scroll = self.verticalScrollBar()
        follow = scroll.value() == scroll.maximum()
        start = len(self._records)
        for line in str(text).splitlines() or [""]:
            self._append_line(line)
        if start:
            self._render_rows(self._records[start:], self.rowCount())
        else:
            self._rebuild()
        if follow:
            self.scrollToBottom()

    def set_location_resolver(self, resolver: Callable[[str, int], tuple[str, int] | None] | None) -> None:
        self._location_resolver = resolver
        self.refresh_locations()

    def refresh_locations(self) -> None:
        """在源码映射更新后重新计算已有诊断的表格位置。"""
        changed = False
        for record in self._records:
            raw = str(record.get("raw", ""))
            link = diagnostic_link(raw, 0, entire_line=True)
            if link is None:
                continue
            file_text = link.path
            line_text = str(link.line)
            location: tuple[str, int, int] | None = (link.path, link.line, link.column)
            if self._location_resolver is not None:
                mapped = self._location_resolver(link.path, link.line)
                if mapped is not None:
                    file_text, mapped_line = mapped
                    line_text = str(mapped_line)
                    location = (*mapped, link.column)
            if (record.get("line"), record.get("file"), record.get("location")) != (
                line_text, file_text, location
            ):
                record["line"] = line_text
                record["file"] = file_text
                record["location"] = location
                changed = True
        if changed:
            self._rebuild()

    def clear(self) -> None:
        self._records.clear()
        self._counts = dict.fromkeys(self._filters, 0)
        self._rebuild()

    def _append_line(self, text: str) -> None:
        link = diagnostic_link(text, 0, entire_line=True)
        kind = self._kind(text)
        line_text = str(link.line) if link is not None else ""
        message = text
        file_text = ""
        location: tuple[str, int, int] | None = None
        if link is not None:
            file_text = link.path
            message = f"{text[:link.start]}{text[link.end:].lstrip(' ：:，,')}".strip()
            location = (link.path, link.line, link.column)
            if self._location_resolver is not None:
                mapped = self._location_resolver(link.path, link.line)
                if mapped is not None:
                    file_text, mapped_line = mapped
                    line_text = str(mapped_line)
                    location = (*mapped, link.column)
        self._records.append({"kind": kind, "line": line_text, "message": message,
                              "file": file_text, "raw": text,
                              "location": location})
        self._counts[kind] += 1

    @staticmethod
    def _kind(text: str) -> str:
        lowered = text.casefold()
        if "[错误]" in text or "error" in lowered or "fatal" in lowered:
            return "error"
        if "[警告]" in text or "warning" in lowered:
            return "warning"
        return "message"

    def set_filter(self, kind: str, enabled: bool) -> None:
        if kind in self._filters:
            self._filters[kind] = bool(enabled)
            self._rebuild()

    def counts(self) -> dict[str, int]:
        return self._counts.copy()

    def _rebuild(self) -> None:
        self._render_rows(self._records, 0)

    def _render_rows(self, records: list[dict[str, object]], start: int) -> None:
        """连续追加只创建新增行。筛选和源码映射改变时重建可见记录。"""
        visible = [record for record in records if self._filters.get(str(record["kind"]), True)]
        self.setUpdatesEnabled(False)
        try:
            self.setRowCount(start + len(visible))
            for row, record in enumerate(visible, start + 1):
                kind = str(record["kind"])
                icon = {"error": "错误", "warning": "警告", "message": "消息"}[kind]
                number = QTableWidgetItem(str(row))
                number.setIcon(QApplication.style().standardIcon(
                    {"error": QStyle.StandardPixmap.SP_MessageBoxCritical,
                     "warning": QStyle.StandardPixmap.SP_MessageBoxWarning,
                     "message": QStyle.StandardPixmap.SP_MessageBoxInformation}[kind]
                ))
                values = (number, QTableWidgetItem(str(record["line"])),
                          QTableWidgetItem(str(record["message"])), QTableWidgetItem(str(record["file"])))
                for column, item in enumerate(values):
                    tooltip = str(record["file"] if column == 3 else record["raw"])
                    item.setToolTip(f"{icon} · {tooltip}" if column == 0 else tooltip)
                    self.setItem(row - 1, column, item)
                if record["location"]:
                    location_item = self.item(row - 1, 0)
                    if location_item is not None:
                        location_item.setData(Qt.ItemDataRole.UserRole, record["location"])
        finally:
            self.setUpdatesEnabled(True)
        messages = "\n".join(str(record["message"]) for record in visible)
        if not start:
            self._document.setPlainText(messages)
        elif visible:
            cursor = QTextCursor(self._document)
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText("\n" + messages)
        self.records_changed.emit()

    def _activate_item(self, item: QTableWidgetItem) -> None:
        if item is None or item.row() < 0 or item.row() >= self.rowCount():
            return
        location_item = self.item(item.row(), 0)
        if location_item is None:
            return
        location = location_item.data(Qt.ItemDataRole.UserRole)
        if location:
            path, line, *column = tuple(location)
            source_column = int(column[0]) if column else 1
            self.location_activated.emit(str(path), int(line))
            self.location_position_activated.emit(str(path), int(line), source_column)
