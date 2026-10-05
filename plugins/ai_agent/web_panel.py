"""基于本地 WebEngine 的 Agent 展示层。

网页只负责布局、Markdown 及交互事件；任务线程、会话、差异应用仍由
``AgentPanel`` 承担，避免在浏览器脚本中复制项目修改逻辑。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import QColor
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QStackedLayout, QWidget

from ide_api import WorkspaceHost
from plugins.ai_agent.panel import AgentPanel
from plugins.ai_agent.sessions import SessionStore, session_matches
from plugins.ai_agent.settings import AgentSettings
from services.source_merge import source_hunks

logger = logging.getLogger(__name__)


class AgentWebBridge(QObject):
    """浏览器到 Qt 的最小命令接口。"""

    def __init__(self, panel: AgentWebPanel):
        super().__init__(panel)
        self.panel = panel

    @Slot(str)
    def submit(self, text: str) -> None:
        backend = self.panel.backend
        if backend._busy or backend._proposal is not None or not text.strip():
            return
        backend.input.setPlainText(text)
        backend.start()

    @Slot(str)
    def updateDraft(self, text: str) -> None:
        self.panel.backend.input.setPlainText(text)

    @Slot()
    def newSession(self) -> None:
        self.panel.backend.new_session()

    @Slot()
    def deleteSession(self) -> None:
        self.panel.backend.delete_session()

    @Slot()
    def toggleSessionPin(self) -> None:
        self.panel.backend.toggle_session_pin()

    @Slot()
    def exportSession(self) -> None:
        self.panel.backend.export_session()

    @Slot(str)
    def searchSessions(self, query: str) -> None:
        self.panel.backend.set_session_query(query)

    @Slot(str)
    def switchSession(self, session_id: str) -> None:
        backend = self.panel.backend
        index = backend.session_combo.findData(session_id)
        if index >= 0:
            backend.session_combo.setCurrentIndex(index)

    @Slot()
    def stop(self) -> None:
        self.panel.backend.cancel()

    @Slot()
    def retry(self) -> None:
        self.panel.backend.retry()

    @Slot()
    def applyProposal(self) -> None:
        self.panel.backend.apply_proposal()

    @Slot()
    def discardProposal(self) -> None:
        self.panel.backend.discard_proposal()

    @Slot()
    def configure(self) -> None:
        if not self.panel.backend._busy:
            self.panel.backend.configure()

    @Slot(str)
    def setApprovalMode(self, mode: str) -> None:
        if not self.panel.backend._busy:
            self.panel.backend.settings.set_approval_mode(mode)

    @Slot(str)
    def setModel(self, model: str) -> None:
        if not self.panel.backend._busy:
            self.panel.backend.settings.set_model(model)
            self.panel._last_state = ""

    @Slot()
    def openReview(self) -> None:
        self.panel.backend.tabs.setCurrentIndex(1)

    @Slot(str)
    def setPage(self, page: str) -> None:
        self.panel.backend.tabs.setCurrentIndex(1 if page == "review" else 0)

    @Slot(int)
    def selectChange(self, index: int) -> None:
        backend = self.panel.backend
        if 0 <= index < backend.files.count():
            backend.files.setCurrentRow(index)

    @Slot(str, bool)
    def setHunkSelected(self, hunk_id: str, selected: bool) -> None:
        self.panel.backend.set_hunk_selected(hunk_id, selected)

    @Slot(int, bool)
    def setFileSelected(self, index: int, selected: bool) -> None:
        backend = self.panel.backend
        if 0 <= index < backend.files.count():
            backend.files.item(index).setCheckState(
                Qt.CheckState.Checked if selected else Qt.CheckState.Unchecked,
            )


class AgentWebPage(QWebEnginePage):
    """把本地页面脚本错误转到 Qt 日志，便于排查发布版资源问题。"""

    def javaScriptConsoleMessage(self, level, message, line_number, source_id):
        level_name = getattr(level, "name", str(level))
        if "Error" in level_name:
            logger.error("AI Agent 页面脚本错误：%s（%s:%s）", message, source_id, line_number)
        elif "Warning" in level_name:
            logger.warning("AI Agent 页面脚本警告：%s（%s:%s）", message, source_id, line_number)


class AgentWebPanel(QWidget):
    """使用本地 HTML 替换传统 Qt 控件，但复用原 Agent 业务内核。"""

    def __init__(self, host: WorkspaceHost, parent=None, *, settings: AgentSettings | None = None,
                 session_store: SessionStore | None = None, external_registry=None):
        super().__init__(parent)
        self.setObjectName("AgentWebPanel")
        self.setMinimumWidth(340)
        self.backend = AgentPanel(
            host, self, settings=settings, session_store=session_store,
            external_registry=external_registry,
        )
        self.backend.hide()

        self.view: QWebEngineView | None = None
        self.channel: QWebChannel | None = None
        self.bridge = AgentWebBridge(self)
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self.loading = QLabel("正在加载 Agent…")
        self.loading.setObjectName("AgentWebLoading")
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.loading.setStyleSheet(
            "QLabel#AgentWebLoading { background: #161a1f; color: #7d8996; font-size: 11px; }",
        )
        self._stack.addWidget(self.loading)
        # WebEngine 或静态资源加载失败时复用完整 Qt 面板，功能仍然可用。
        self._stack.addWidget(self.backend)
        self._loaded = False
        self._closed = False
        self._last_state = ""
        self._timer = QTimer(self)
        self._timer.setInterval(160)
        # 使用 lambda 避免 Qt WebEngine 的元对象查找把普通 Python 方法当作 WebChannel slot。
        self._timer.timeout.connect(lambda: self._sync_state())
        self._timer.start()
        # 连续跨过两个事件循环：先恢复主窗口绘制轻量占位，再启动 Chromium，
        # 避免 WebEngine 初始化和停靠区重排落在同一帧。
        QTimer.singleShot(0, self._schedule_webview)

    def _schedule_webview(self) -> None:
        if not self._closed:
            QTimer.singleShot(0, self._initialize_webview)

    def _initialize_webview(self) -> None:
        if self._closed or self.view is not None:
            return
        page = Path(__file__).with_name("web") / "agent.html"
        if not page.is_file():
            self._show_fallback("网页资源缺失，已切换到兼容界面")
            return
        self.view = QWebEngineView(self)
        self.view.setObjectName("AgentWebView")
        self.view.setPage(AgentWebPage(self.view))
        self.view.page().setBackgroundColor(QColor("#161a1f"))
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        # 页面本身和同目录 CSS/JS 都是本地资源；关闭远程访问即可避免模型页面意外联网。
        self.view.settings().setAttribute(self.view.settings().WebAttribute.LocalContentCanAccessFileUrls, True)
        self.view.settings().setAttribute(self.view.settings().WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(self.view.page())
        self.channel.registerObject("bridge", self.bridge)
        self.view.page().setWebChannel(self.channel)
        self.view.loadFinished.connect(self._on_loaded)
        self._stack.addWidget(self.view)
        self.view.load(QUrl.fromLocalFile(str(page.resolve())))

    def _on_loaded(self, success: bool) -> None:
        if self._closed:
            return
        self._loaded = success
        if success:
            # Chromium 首帧准备好后再替换同色占位，避免停靠面板出现空白闪烁。
            if self.view is not None:
                self._stack.setCurrentWidget(self.view)
            self._sync_state()
        else:
            self._show_fallback("网页界面加载失败，已切换到兼容界面")

    def _show_fallback(self, message: str) -> None:
        """切换到传统 Qt 面板，并给出可恢复的本地错误提示。"""
        self._loaded = False
        self.backend.progress.setText(message)
        self.backend.progress.show()
        self.backend.show()
        self._stack.setCurrentWidget(self.backend)

    def _state(self) -> dict:
        backend = self.backend
        proposal = backend._proposal
        config = backend.settings.load()
        entries = [dict(entry) for entry in backend.chat.entries]
        sessions = [{
            "id": session.id,
            "title": session.title,
            "pending": session.proposal is not None,
            "pinned": session.pinned,
        } for session in backend._sessions if session_matches(session, backend._session_query)]
        changes = []
        if proposal is not None:
            for index, item in enumerate(proposal.changes):
                hunks = [
                    {
                        "id": hunk.id,
                        "label": f"变更块 {number + 1} · 原 {hunk.before_start} 行 / 新 {hunk.after_start} 行",
                        "selected": hunk.id in backend._selected_hunks,
                    }
                    for number, hunk in enumerate(source_hunks(item.path, item.before, item.after))
                ]
                changes.append({
                    "path": item.path,
                    "kind": "新增" if not item.file_id else "修改",
                    "selected": bool(hunks) and all(hunk["selected"] for hunk in hunks),
                    "partial": any(hunk["selected"] for hunk in hunks)
                    and not all(hunk["selected"] for hunk in hunks),
                    "hunks": hunks,
                    "index": index,
                })
        return {
            "status": backend._status,
            "busy": backend._busy,
            "retryable": backend._retryable,
            "model": config.model or "未配置模型",
            "modelValue": config.model,
            "models": backend.settings.models(),
            "modelLocked": backend.settings.model_locked,
            "approvalMode": backend.settings.approval_mode,
            "activePage": "review" if backend.tabs.currentIndex() == 1 else "chat",
            "draft": backend.input.toPlainText(),
            "entries": entries,
            "sessions": sessions,
            "currentSession": backend._session.id,
            "sessionPinned": backend._session.pinned,
            "sessionQuery": backend._session_query,
            "usage": {
                **backend._usage.to_dict(),
                "contextCharacters": backend._context_characters,
                "contextLimit": config.context_limit,
            },
            "proposal": {
                "count": len(changes),
                "changes": changes,
                "summary": backend.review_status.text(),
                "diff": backend.diff.toPlainText(),
                "canApply": backend.apply_button.isEnabled(),
                "selected": backend.files.currentRow(),
                "conflicts": len(backend._review.conflicts) if backend._review else 0,
            },
        }

    def _sync_state(self) -> None:
        if self._closed or not self._loaded or self.view is None:
            return
        # 转义非 ASCII 字符，避免模型文本中的 Unicode 行分隔符破坏注入的 JS 表达式。
        payload = json.dumps(self._state(), ensure_ascii=True, separators=(",", ":"))
        if payload == self._last_state:
            return
        self._last_state = payload
        self.view.page().runJavaScript(f"window.agentWebUI && window.agentWebUI.updateState({payload});")

    def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        self.backend.shutdown()
        if self.view is not None:
            self.view.setUrl(QUrl("about:blank"))
            self.view.deleteLater()
            self.view = None
        self.channel = None
