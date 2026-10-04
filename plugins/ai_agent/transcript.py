"""对话流：消息、可展开活动、审阅入口共用文档，局部更新保留阅读位置。"""

from __future__ import annotations

import re
from contextlib import contextmanager
from html import escape
from uuid import uuid4

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QTextCursor,
    QTextDocument,
    QTextDocumentFragment,
    QTextFrame,
    QTextFrameFormat,
)
from PySide6.QtWidgets import QTextBrowser

from plugins.ai_agent.activity import normalize_entries

_INLINE_IMAGE = re.compile(r"!\[([^\]\r\n]*)\]\([^\r\n)]*\)")
_REFERENCE_IMAGE = re.compile(r"!\[([^\]\r\n]*)\]\[[^\]\r\n]*\]")


class ChatTranscript(QTextBrowser):
    review_requested = Signal(str)
    content_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AgentTranscript")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setUndoRedoEnabled(False)
        self.setPlaceholderText("描述你想完成的功能。执行过程和结果会显示在这里。")
        self.document().setDocumentMargin(4)
        self.setStyleSheet(
            "QTextBrowser { background: #1b1f24; color: #d9dfe7; border: 0; padding: 3px 2px; }"
            "QScrollBar:vertical { background: #1b1f24; width: 9px; margin: 0; }"
            "QScrollBar::handle:vertical { background: #3b4652; min-height: 28px; border-radius: 4px; }"
            "QScrollBar::handle:vertical:hover { background: #526171; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.document().setDefaultStyleSheet(
            "p { margin-top: 2px; margin-bottom: 4px; }"
            "h1 { font-size: 17px; margin-top: 5px; margin-bottom: 4px; }"
            "h2 { font-size: 15px; margin-top: 5px; margin-bottom: 3px; }"
            "h3 { font-size: 13px; margin-top: 4px; margin-bottom: 3px; }"
            "ul, ol { margin-top: 2px; margin-bottom: 4px; margin-left: 10px; }"
            "li { margin-top: 1px; margin-bottom: 1px; }"
            "pre { background-color: #12161b; color: #d7e3ed; margin: 5px 0; padding: 7px 8px; border: 1px solid #303a46; }"
            "code { color: #a7d9ed; background-color: #252d36; font-family: Consolas, 'Microsoft YaHei UI'; }"
            "pre code { background-color: transparent; color: #d7e3ed; }"
            "pre, code { white-space: pre-wrap; }"
            "blockquote { color: #aeb8c6; margin: 4px 0 4px 8px; padding-left: 7px; border-left: 3px solid #55758e; }"
            "table { border-collapse: collapse; margin: 4px 0; }"
            "th { background-color: #303740; font-weight: 600; }"
            "th, td { border: 1px solid #4b545f; padding: 3px 5px; }"
            "hr { border: 0; border-top: 1px solid #39434e; margin: 6px 0; }"
            "a { color: #85c7f4; text-decoration: none; }"
        )
        self.entries: list[dict] = []
        self._frames: dict[str, QTextFrame] = {}
        self._expanded: set[str] = set()
        self._assistant = ""
        self.anchorClicked.connect(self._activate)

    def loadResource(self, resource_type: int, name):
        # 模型文本中的图片/样式不能触发网络请求或读取本地文件。
        return None

    @contextmanager
    def _keep_position(self):
        scroll = self.verticalScrollBar()
        previous = scroll.value()
        follow = previous >= scroll.maximum() - 4 and not self.textCursor().hasSelection()
        current = self.textCursor()
        selection = (current.selectionStart(), current.selectionEnd()) if current.hasSelection() else None
        try:
            yield
        finally:
            if selection is not None:
                maximum = max(0, self.document().characterCount() - 1)
                restored = QTextCursor(self.document())
                restored.setPosition(min(selection[0], maximum))
                restored.setPosition(min(selection[1], maximum), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(restored)
            scroll.setValue(scroll.maximum() if follow else previous)

    def _add(self, kind: str, text: str, *, key: str = "", state: str = "info", detail: str = "") -> str:
        self.finish_reply()
        key = key or uuid4().hex
        record = {"key": key, "kind": kind, "text": text, "state": state, "detail": detail}
        with self._keep_position():
            cursor = QTextCursor(self.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            style = QTextFrameFormat()
            style.setPadding(7)
            style.setTopMargin(2)
            style.setBottomMargin(2)
            style.setBorder(1 if kind in {"user", "review"} else 0)
            style.setBorderBrush(QColor("#414953"))
            style.setBackground(QColor("#26384b" if kind == "user" else "#29352e" if kind == "review" else "#1b1f24"))
            self._frames[key] = cursor.insertFrame(style)
            self.entries.append(record)
            self._render(record)
            self.content_changed.emit()
        return key

    @staticmethod
    def _insert_markdown(cursor: QTextCursor, text: str) -> None:
        """使用 Qt Markdown 子集渲染，同时禁止原始 HTML。"""
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        # 模型有时会连续输出很多空行，保留 Markdown 分段语义并压缩无意义空白。
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = _INLINE_IMAGE.sub(lambda match: f"[图片：{match.group(1) or '未命名'}]", text)
        text = _REFERENCE_IMAGE.sub(lambda match: f"[图片：{match.group(1) or '未命名'}]", text)
        cursor.insertFragment(QTextDocumentFragment.fromMarkdown(
            text, QTextDocument.MarkdownFeature.MarkdownNoHTML))

    def _render(self, record: dict) -> None:
        key = record["key"]
        frame = self._frames[key]
        cursor = frame.firstCursorPosition()
        cursor.setPosition(frame.lastPosition(), QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        kind, state = record["kind"], record["state"]
        if kind in {"user", "assistant"}:
            role = "你" if kind == "user" else "Agent"
            role_color = "#9fc7eb" if kind == "user" else "#8bd5a3"
            cursor.insertHtml(f'<p style="color: {role_color}; font-weight: 600; margin-bottom: 2px">{role}</p>')
            cursor.insertBlock()
            self._insert_markdown(cursor, record["text"])
            return
        color = {"running": "#8cc7ee", "done": "#98cba6", "error": "#f0a6a0",
                 "stopped": "#d5bd87", "pending": "#9ccbee"}.get(state, "#a6b0bd")
        icon = {"running": "◌", "done": "✓", "error": "!", "stopped": "■", "pending": "◇"}.get(state, "·")
        title = escape(record["text"])
        expanded = key in self._expanded
        toggle = f' <a href="activity:{key}">{"收起" if expanded else "详情"}</a>' if record["detail"] else ""
        cursor.insertHtml(f'<p style="color: {color}">{icon} &nbsp;{title}{toggle}</p>')
        if expanded:
            cursor.insertBlock()
            self._insert_markdown(cursor, record["detail"])
        if kind == "review" and state == "pending":
            cursor.insertHtml(f'<p><a href="review:{key}">审阅变更 →</a></p>')

    def add_user(self, text: str) -> None:
        self._add("user", text)

    def append_reply(self, text: str) -> None:
        if not text:
            return
        if not self._assistant:
            self._assistant = self._add("assistant", "")
        record = self.entries[-1]
        record["text"] += text
        with self._keep_position():
            # 每次批量流式更新都重绘当前消息，使未结束的列表、代码块等立即呈现为 Markdown。
            self._render(record)

    def finish_reply(self) -> None:
        if self._assistant:
            with self._keep_position():
                self._render(self.entries[-1])
            self._assistant = ""

    def activity(self, key: str, title: str, state: str = "info", detail: str = "") -> str:
        record = next((entry for entry in self.entries if key and entry["key"] == key), None)
        if record is None:
            return self._add("activity", title, key=key, state=state, detail=detail)
        record.update(text=title, state=state, detail=detail)
        with self._keep_position():
            self._render(record)
        return key

    def add_review(self, title: str, detail: str) -> str:
        return self._add("review", title, state="pending", detail=detail)

    def settle_running(self, state: str = "stopped", detail: str = "任务已停止，未应用变更") -> None:
        self.finish_reply()
        for entry in self.entries:
            if entry["state"] == "running":
                self.activity(entry["key"], entry["text"], state, detail)

    def _activate(self, url: QUrl) -> None:
        key = url.path()
        record = next((entry for entry in self.entries if entry["key"] == key), None)
        if record is None:
            return
        if url.scheme() == "review" and record["kind"] == "review" and record["state"] == "pending":
            self.review_requested.emit(key)
        elif url.scheme() == "activity":
            self._expanded.symmetric_difference_update({key})
            with self._keep_position():
                self._render(record)

    def restore(self, entries: list[dict], legacy_text: str = "") -> None:
        self.clear()
        self.entries.clear()
        self._frames.clear()
        self._expanded.clear()
        self._assistant = ""
        for record in normalize_entries(entries):
            if record["state"] == "running":
                record.update(state="stopped", detail="上次任务中断，可重试")
            self._add(record["kind"], record["text"], key=record["key"], state=record["state"], detail=record["detail"])
        if not self.entries and legacy_text:
            self._add("assistant", legacy_text)
        self.content_changed.emit()

    def snapshot(self) -> list[dict]:
        return normalize_entries(self.entries)
