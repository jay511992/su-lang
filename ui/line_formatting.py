"""只在离开已修改行时提交格式化，避免按键过程中改写用户输入。"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QTextBlock
from PySide6.QtWidgets import QPlainTextEdit


class ChangedLineFormatter(QObject):
    """用文本块和进入行时的快照跟踪修改，不扫描整篇文档。"""

    def __init__(self, editor: QPlainTextEdit, format_line: Callable[[QTextBlock], None]) -> None:
        super().__init__(editor)
        self._editor = editor
        self._format_line = format_line
        self._suspended = 0
        self._applying = False
        self._pending: list[tuple[QTextBlock, str | None]] = []
        self._block = editor.textCursor().block()
        self._baseline: str | None = self._block.text()
        self._changed_destination: QTextBlock | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        # 回车、粘贴和输入法提交完成后再格式化，避免在 Qt 文档信号中嵌套编辑。
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.flush)
        editor.document().contentsChange.connect(self._contents_changed)
        editor.cursorPositionChanged.connect(self._cursor_changed)

    def _contents_changed(self, position: int, removed: int, added: int) -> None:
        """记录回车、跨行粘贴或合并行中新光标行也被修改的情况。"""
        if self._suspended or self._applying or not (removed or added):
            return
        current = self._editor.textCursor().block()
        if (current != self._block and current.isValid()
                and position <= current.position() + current.length() - 1
                and position + added >= current.position()):
            self._changed_destination = current

    def _cursor_changed(self) -> None:
        if self._suspended or self._applying:
            return
        current = self._editor.textCursor().block()
        if current == self._block:
            return
        self._queue_current()
        self._block = current
        self._baseline = None if current == self._changed_destination else current.text()
        self._changed_destination = None
        # 同一事件周期内返回原行时继续编辑，保留原快照直到真正离开。
        for index, (block, baseline) in enumerate(self._pending):
            if block == current:
                self._baseline = baseline
                self._pending.pop(index)
                break
        if self._pending:
            self._timer.start()

    def _queue_current(self) -> None:
        if self._block.isValid() and self._block.text() != self._baseline:
            self._pending.append((self._block, self._baseline))

    def flush(self, *, include_current: bool = False) -> None:
        """编辑器失焦时也提交当前行，其余时候仅处理已离开的行。"""
        if self._suspended or self._applying:
            return
        self._timer.stop()
        if include_current:
            self._queue_current()
        pending, self._pending = self._pending, []
        self._applying = True
        try:
            for block, baseline in pending:
                if block.isValid() and block.text() != baseline:
                    self._format_line(block)
        finally:
            self._applying = False
            if include_current:
                self.stop()

    def stop(self) -> None:
        """取消待执行任务，并把当前文本作为新的编辑基线。"""
        self._timer.stop()
        self._pending.clear()
        self._block = self._editor.textCursor().block()
        self._baseline = self._block.text()
        self._changed_destination = None

    @contextmanager
    def suspended(self) -> Iterator[None]:
        """载入、显式格式化和撤销重做不触发自动格式化，也不遗留脏状态。"""
        self._suspended += 1
        self._timer.stop()
        try:
            yield
        finally:
            self._suspended -= 1
            if not self._suspended:
                self.stop()
