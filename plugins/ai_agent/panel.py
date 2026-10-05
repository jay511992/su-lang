"""Agent 会话与源码审阅面板；工作线程通过消息队列与 Qt 主线程隔离。"""

from __future__ import annotations

from difflib import unified_diff
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic, time
from uuid import uuid4

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ide_api import ChangeReview, ChangeSet, Diagnostic, ProjectInstructionWorkspace, WorkspaceHost
from plugins.ai_agent.activity import (
    PHASE_EDITING,
    PHASE_EXECUTION,
    PHASE_PLANNING,
    PHASE_TITLES,
    ActivityEvent,
    PhaseStats,
    tool_phase,
)
from plugins.ai_agent.engine import AgentEngine, AgentResult
from plugins.ai_agent.provider import CancelledError, ChatProvider, ProviderConfig
from plugins.ai_agent.provider_registry import DEFAULT_PROVIDER_REGISTRY, ProviderRegistry
from plugins.ai_agent.sessions import (
    MAX_SESSIONS,
    MAX_TRANSCRIPT_CHARS,
    AgentSession,
    SessionStore,
    retain_sessions,
    session_matches,
)
from plugins.ai_agent.settings import AgentSettings, AgentSettingsDialog
from plugins.ai_agent.theme import PANEL_QSS
from plugins.ai_agent.transcript import ChatTranscript
from plugins.ai_agent.usage import UsageSummary
from plugins.ai_agent.widgets import AgentWelcome, ElidedLabel
from services.source_merge import source_hunks
from ui.icons import SolutionIcons


class DiffHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        color = "#93bde8" if text.startswith(("@@", "---", "+++")) else (
            "#a8d6a1" if text.startswith("+") else "#eeaaaa" if text.startswith("-") else ""
        )
        if color:
            style = QTextCharFormat()
            style.setForeground(QColor(color))
            self.setFormat(0, len(text), style)


class AgentPanel(QWidget):
    def __init__(self, host: WorkspaceHost, parent=None, *, settings: AgentSettings | None = None,
                 session_store: SessionStore | None = None,
                 provider_registry: ProviderRegistry = DEFAULT_PROVIDER_REGISTRY,
                 external_registry=None):
        super().__init__(parent)
        self.setObjectName("AgentPanel")
        self.setMinimumWidth(340)
        self._icons = SolutionIcons()
        self.setStyleSheet(PANEL_QSS)
        self.host = host
        self.settings = settings or AgentSettings()
        self._project = host.project_key()
        self._history: list[dict] = []
        self._proposal: ChangeSet | None = None
        self._review: ChangeReview | None = None
        self._selected_hunks: set[str] = set()
        self._queue: Queue | None = None
        self._stop: Event | None = None
        self._provider: ChatProvider | None = None
        self._busy = False
        self._prompt = ""
        self._reply_text = ""
        self._closed = False
        self.session_store = session_store or SessionStore(
            self.settings.session_directory, self.settings.session_retention,
        )
        self._scope = self._session_scope()
        self._sessions: list[AgentSession] = []
        self._project_sessions: dict[str, list[AgentSession]] = {}
        self._session = AgentSession()
        self._retryable = False
        self._started_at = 0.0
        self._round = ""
        self._activity_prefix = ""
        self._round_key = ""
        self._active_activity = ""
        self._phase_stats = PhaseStats()
        self._phase_keys: dict[str, str] = {}
        self._current_phase = ""
        self._pending_tool = ""
        self._tool_events: dict[str, str] = {}
        self._settled_events: set[str] = set()
        self._review_key = ""
        self._elapsed = -1
        self._status = "就绪"
        self._loading_session = False
        self._session_query = ""
        self._usage = UsageSummary()
        self._context_characters = 0
        self.provider_registry = provider_registry
        self.external_registry = external_registry
        self.provider_factory = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        header_card = QFrame()
        header_card.setObjectName("AgentHeader")
        header = QHBoxLayout(header_card)
        header.setContentsMargins(8, 5, 6, 5)
        header.setSpacing(7)
        brand = QLabel()
        brand.setPixmap(self._icons.icon("agent").pixmap(QSize(22, 22)))
        brand.setObjectName("AgentBrand")
        header.addWidget(brand)
        title = QLabel("AI Agent")
        title.setObjectName("AgentTitle")
        header.addWidget(title)
        self.status_dot = QLabel("●")
        self.status_dot.setObjectName("AgentStatusDot")
        self.status_text = ElidedLabel("就绪")
        self.status_text.setObjectName("AgentStatusText")
        status_box = QHBoxLayout()
        status_box.setContentsMargins(0, 0, 0, 0)
        status_box.setSpacing(4)
        status_box.addWidget(self.status_dot)
        status_box.addWidget(self.status_text)
        header.addLayout(status_box, 1)
        header.addStretch()
        self.new_button = QPushButton("新会话")
        self.new_button.setIcon(self._icons.icon("new_session"))
        self.new_button.setIconSize(QSize(15, 15))
        self.new_button.setMinimumWidth(28)
        self.new_button.setText("")
        self.new_button.setAccessibleName("新会话")
        self.new_button.setToolTip("创建新的 Agent 会话")
        self.settings_button = QPushButton("模型设置")
        self.settings_button.setIcon(self._icons.icon("settings"))
        self.settings_button.setIconSize(QSize(15, 15))
        self.settings_button.setMinimumWidth(28)
        self.settings_button.setText("")
        self.settings_button.setAccessibleName("模型设置")
        self.settings_button.setToolTip("配置模型地址、模型和任务参数")
        self.new_button.clicked.connect(self.new_session)
        self.settings_button.clicked.connect(self.configure)
        header.addWidget(self.new_button)
        header.addWidget(self.settings_button)
        layout.addWidget(header_card)
        self.status_meta = QLabel("等待输入任务")
        self.status_meta.setObjectName("AgentStatusMeta")
        self.status_meta.hide()

        session_row = QHBoxLayout()
        session_row.setContentsMargins(0, 0, 0, 0)
        session_row.setSpacing(4)
        self.session_combo = QComboBox()
        self.session_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.session_combo.setMinimumContentsLength(12)
        self.session_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.session_combo.setToolTip("切换 Agent 会话")
        self.delete_button = QPushButton("删除")
        self.delete_button.setIcon(self._icons.icon("trash"))
        self.delete_button.setIconSize(QSize(14, 14))
        self.delete_button.setMinimumWidth(28)
        self.delete_button.setText("")
        self.delete_button.setAccessibleName("删除当前会话")
        self.delete_button.setToolTip("删除当前会话及未应用变更，不修改项目源码")
        self.delete_button.clicked.connect(self.delete_session)
        self.session_combo.currentIndexChanged.connect(self._switch_session)
        self.session_search = QLineEdit()
        self.session_search.setPlaceholderText("搜索会话…")
        self.session_search.setClearButtonEnabled(True)
        self.session_search.addAction(self._icons.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.session_search.textChanged.connect(self.set_session_query)
        self.pin_button = QPushButton()
        self.pin_button.setIcon(self._icons.icon("lock"))
        self.pin_button.setAccessibleName("固定当前会话")
        self.pin_button.setToolTip("固定当前会话，使保留策略不会清理它")
        self.pin_button.clicked.connect(self.toggle_session_pin)
        self.export_button = QPushButton()
        self.export_button.setIcon(self._icons.icon("save"))
        self.export_button.setAccessibleName("导出当前会话")
        self.export_button.setToolTip("导出脱敏 Markdown")
        self.export_button.clicked.connect(self.export_session)
        session_row.addWidget(self.session_combo, 1)
        session_row.addWidget(self.pin_button)
        session_row.addWidget(self.export_button)
        session_row.addWidget(self.delete_button)
        layout.addLayout(session_row)
        layout.addWidget(self.session_search)
        # 仅在会话保存或项目切换出现异常时显示；正常状态不占用侧栏空间。
        self.progress = QLabel()
        self.progress.setObjectName("MutedLabel")
        self.progress.setWordWrap(True)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.chat_stack = QStackedWidget()
        self.chat = ChatTranscript()
        self.chat.review_requested.connect(self._open_review)
        self.welcome = AgentWelcome()
        self.welcome.prompt_selected.connect(self._use_suggestion)
        self.chat_stack.addWidget(self.welcome)
        self.chat_stack.addWidget(self.chat)
        self.chat.content_changed.connect(self._sync_chat_page)
        self.tabs.addTab(self.chat_stack, "对话")
        review = QWidget()
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(8, 8, 8, 8)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        self.files = QListWidget()
        self.files.setMaximumHeight(130)
        self.diff = QPlainTextEdit()
        self.diff.setObjectName("AgentDiff")
        self.diff.setReadOnly(True)
        self.diff.setPlaceholderText("任务生成源码变更后，在这里查看差异。")
        self.diff.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._highlighter = DiffHighlighter(self.diff.document())
        split.addWidget(self.files)
        split.addWidget(self.diff)
        review_layout.addWidget(split)
        self.files.currentRowChanged.connect(self._show_diff)
        self.files.itemChanged.connect(self._file_selection_changed)
        self.review_status = QLabel("暂无待应用变更")
        self.review_status.setObjectName("AgentReviewSummary")
        self.review_status.setWordWrap(True)
        review_layout.addWidget(self.review_status)
        actions = QHBoxLayout()
        self.apply_button = QPushButton("应用变更")
        self.apply_button.setObjectName("AgentApply")
        self.apply_button.setIcon(self._icons.icon("check"))
        self.apply_button.setIconSize(QSize(14, 14))
        self.discard_button = QPushButton("放弃变更")
        self.discard_button.setIcon(self._icons.icon("clear"))
        self.discard_button.setIconSize(QSize(14, 14))
        self.apply_button.clicked.connect(self.apply_proposal)
        self.discard_button.clicked.connect(self.discard_proposal)
        actions.addWidget(self.apply_button)
        actions.addWidget(self.discard_button)
        review_layout.addLayout(actions)
        self.tabs.addTab(review, "审阅变更 (0)")
        layout.addWidget(self.tabs, 1)
        # 保留 status 属性供旧宿主读取，详细活动仍由对话流展示。
        self.status = QLabel()
        self.status.setObjectName("AgentActivityHint")
        self.status.hide()
        composer = QFrame()
        composer.setObjectName("AgentComposer")
        composer_layout = QVBoxLayout(composer)
        composer_layout.setContentsMargins(7, 6, 7, 6)
        composer_layout.setSpacing(4)
        composer_title = QHBoxLayout()
        composer_label = QLabel("任务编写器")
        composer_label.setObjectName("AgentComposerTitle")
        composer_title.addWidget(composer_label)
        composer_title.addStretch()
        self.composer_model_hint = ElidedLabel("未配置模型")
        self.composer_model_hint.setObjectName("AgentInputHint")
        self.composer_model_hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        composer_title.addWidget(self.composer_model_hint, 1)
        composer_layout.addLayout(composer_title)
        self.input = QPlainTextEdit()
        self.input.setObjectName("AgentInput")
        self.input.setPlaceholderText("描述你希望完成的功能，Agent 会先分析再生成易代码…")
        self.input.setMaximumHeight(100)
        self.input.setMinimumHeight(58)
        self.input.setFixedHeight(62)
        composer_layout.addWidget(self.input)
        input_hint = QHBoxLayout()
        input_hint.setContentsMargins(0, 0, 0, 0)
        input_hint.setSpacing(4)
        self.input_hint = QLabel("Ctrl+Enter 发送 · 生成后审阅")
        self.input_hint.setObjectName("AgentInputHint")
        self.input_hint.setWordWrap(True)
        input_hint.addWidget(self.input_hint)
        input_hint.addStretch()
        self.send_button = QPushButton("运行任务")
        self.send_button.setObjectName("AgentSend")
        self.send_button.setIcon(self._icons.icon("send"))
        self.send_button.setIconSize(QSize(15, 15))
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("AgentStop")
        self.stop_button.setIcon(self._icons.icon("stop"))
        self.stop_button.setIconSize(QSize(14, 14))
        self.retry_button = QPushButton("重试")
        self.retry_button.setIcon(self._icons.icon("restart"))
        self.retry_button.setIconSize(QSize(14, 14))
        self.retry_button.clicked.connect(self.retry)
        self.send_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(self.cancel)
        input_hint.addWidget(self.retry_button)
        input_hint.addWidget(self.stop_button)
        input_hint.addWidget(self.send_button)
        composer_layout.addLayout(input_hint)
        layout.addWidget(composer)
        self._shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.input)
        self._shortcut.activated.connect(self.start)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self._poll)
        self.timer.start()
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(700)
        self.save_timer.timeout.connect(self._save_session)
        self.input.textChanged.connect(self._schedule_save)
        self.input.textChanged.connect(self._update_input_hint)
        self.input.textChanged.connect(self._resize_input)
        self._load_sessions()
        self._refresh_model_hint()
        self._update_controls()

    def _sync_chat_page(self) -> None:
        self.chat_stack.setCurrentWidget(self.chat if self.chat.entries else self.welcome)

    def _use_suggestion(self, prompt: str) -> None:
        if not self.input.toPlainText().strip():
            self.input.setPlainText(prompt)
        self.input.setFocus()

    def _update_input_hint(self) -> None:
        count = len(self.input.toPlainText())
        suffix = f" · {count}/20000" if count else ""
        self.input_hint.setText("Ctrl+Enter 发送 · 生成后审阅" + suffix)

    def _resize_input(self) -> None:
        """短输入保持紧凑，换行任务最多展开到四行，避免抢占聊天区。"""
        lines = min(4, max(2, self.input.toPlainText().count("\n") + 1))
        self.input.setFixedHeight(22 * lines + 18)

    def configure(self) -> None:
        dialog = AgentSettingsDialog(self.settings, self, provider_registry=self.provider_registry)
        dialog.exec()
        self.session_store.retention = self.settings.session_retention
        self.session_store.prune(self._scope)
        keep = {item.id for item in retain_sessions(self._sessions, self.settings.session_retention)}
        self._sessions[:] = [item for item in self._sessions if item.id in keep]
        self._refresh_sessions()
        self._refresh_model_hint()

    def _refresh_model_hint(self) -> None:
        """把当前模型显示在编写器标题右侧，便于窄侧栏中确认连接目标。"""
        config = self.settings.load()
        self.composer_model_hint.setText(config.model or "未配置模型")

    def _set_status(self, text: str) -> None:
        self._status = text
        self.status.setText(text)
        if hasattr(self, "status_text"):
            self.status_text.setText(text)
            if self._busy:
                self.status_dot.setText("●")
                self.status_dot.setStyleSheet("color: #f2cc60; font-size: 13px;")
                self.status_meta.setText("任务执行中")
            elif self._proposal is not None:
                self.status_dot.setText("●")
                self.status_dot.setStyleSheet("color: #d29922; font-size: 13px;")
                self.status_meta.setText("等待审阅")
            elif text in {"已停止", "变更已放弃"} or text.startswith("任务失败"):
                self.status_dot.setText("●")
                self.status_dot.setStyleSheet("color: #f2a6a6; font-size: 13px;")
                self.status_meta.setText("需要处理")
            else:
                self.status_dot.setText("●")
                self.status_dot.setStyleSheet("color: #7ee787; font-size: 13px;")
                self.status_meta.setText("工作区已连接")

    def _append(self, text: str) -> None:
        self._reply_text += text
        self.chat.append_reply(text)
        self._schedule_save()

    def _activity(self, key: str, title: str, state: str = "info", detail: str = "") -> str:
        api_key = self.settings.load().api_key
        if api_key:
            title, detail = title.replace(api_key, "[密钥已隐藏]"), detail.replace(api_key, "[密钥已隐藏]")
        key = self.chat.activity(key, title, state, detail)
        self._active_activity = key if state == "running" else ""
        self._set_status(title)
        self._schedule_save()
        return key

    def _reset_phases(self) -> None:
        self._phase_stats = PhaseStats()
        self._phase_keys.clear()
        self._current_phase = ""
        self._pending_tool = ""
        self._tool_events.clear()
        self._settled_events.clear()

    def _phase_detail(self, phase: str, *, elapsed: int | None = None) -> str:
        return self._phase_stats.detail(phase, elapsed=elapsed)

    def _set_phase(self, phase: str, state: str = "running", *, elapsed: int | None = None) -> None:
        key = self._phase_keys.setdefault(phase, f"{self._activity_prefix}-{phase}")
        title = PHASE_TITLES[phase]
        detail = self._phase_detail(phase, elapsed=elapsed)
        api_key = self.settings.load().api_key
        if api_key:
            detail = detail.replace(api_key, "[密钥已隐藏]")
        self.chat.activity(key, title, state, detail)
        if phase == self._current_phase:
            self._active_activity = key if state == "running" else ""
            self._set_status(title)
        self._schedule_save()

    def _finish_phase(self, phase: str) -> None:
        if phase in self._phase_keys:
            self._set_phase(phase, "done")

    def _begin_phase(self, phase: str) -> None:
        order = {PHASE_PLANNING: 0, PHASE_EXECUTION: 1, PHASE_EDITING: 2}
        current_order = order.get(self._current_phase, -1)
        target_order = order[phase]
        if target_order < current_order:
            self._set_phase(phase, "done")
            return
        if target_order > current_order:
            if self._current_phase:
                self._finish_phase(self._current_phase)
            if phase == PHASE_EDITING and PHASE_EXECUTION not in self._phase_keys:
                self._set_phase(PHASE_EXECUTION, "done")
            self._current_phase = phase
        self._set_phase(phase)

    def _record_activity_event(self, event: ActivityEvent) -> None:
        if event.key.startswith("validation-"):
            phase = PHASE_EXECUTION
            if event.state != "running" and event.key not in self._settled_events:
                self._phase_stats.record_validation(event.state, event.detail)
                self._settled_events.add(event.key)
        else:
            if event.key not in self._tool_events and self._pending_tool:
                self._tool_events[event.key] = self._pending_tool
            name = self._tool_events.get(event.key, self._pending_tool)
            phase = tool_phase(name)
            if event.state != "running" and event.key not in self._settled_events:
                self._phase_stats.record_tool(name, event.title, event.state, event.detail)
                self._settled_events.add(event.key)
                self._pending_tool = ""
        self._begin_phase(phase)

    def _settle_phases(self, state: str, detail: str = "") -> None:
        if not self._current_phase:
            return
        if detail:
            self._phase_stats.errors.setdefault(self._current_phase, []).append(detail[:1200])
        self._set_phase(self._current_phase, state)
        self._active_activity = ""

    def _open_review(self, key: str) -> None:
        if not self._ensure_project() and self._proposal is not None and key == self._review_key:
            self.tabs.setCurrentIndex(1)

    def _session_scope(self) -> str:
        getter = getattr(self.host, "session_key", None)
        return str(getter()) if getter is not None else ""

    def _schedule_save(self) -> None:
        if not self._loading_session and not self._closed:
            self.save_timer.start()

    def _save_session(self) -> None:
        if self._loading_session:
            return
        self.save_timer.stop()
        session = self._session
        session.history = list(self._history[-24:])
        session.transcript = self.chat.toPlainText()[-MAX_TRANSCRIPT_CHARS:]
        session.entries = self.chat.snapshot()
        session.draft = self.input.toPlainText()
        session.last_prompt = self._prompt
        session.proposal = self._proposal
        session.selected_hunks = sorted(self._selected_hunks)
        session.usage = self._usage.to_dict()
        session.context_characters = self._context_characters
        session.status = "上次任务中断，可重试" if self._busy else self._status
        session.retryable = self._retryable or self._busy
        session.updated = time()
        if session.title == "新会话" and self._prompt:
            session.title = " ".join(self._prompt.split())[:40]
        try:
            self.session_store.save(self._scope, session)
        except (OSError, ValueError) as error:
            self.progress.setText(f"会话保存在内存，磁盘保存失败：{error}")
            self.progress.show()
        keep = {item.id for item in retain_sessions(self._sessions, self.session_store.retention)}
        self._sessions[:] = [item for item in self._sessions if item.id in keep]
        self._refresh_sessions()

    def _refresh_sessions(self) -> None:
        with QSignalBlocker(self.session_combo):
            self.session_combo.clear()
            for session in self._sessions:
                if not session_matches(session, self._session_query):
                    continue
                marker = " · 待应用" if session.proposal is not None else ""
                pinned = "★ " if session.pinned else ""
                self.session_combo.addItem(pinned + session.title + marker, session.id)
            self.session_combo.setCurrentIndex(self.session_combo.findData(self._session.id))
        self.pin_button.setIcon(self._icons.icon("unlock" if self._session.pinned else "lock"))
        self.pin_button.setToolTip("取消固定当前会话" if self._session.pinned else "固定当前会话，使保留策略不会清理它")

    def _load_sessions(self) -> None:
        group = self._scope or self._project
        self._sessions = self._project_sessions.get(group) or self.session_store.load(self._scope) or [AgentSession()]
        self._project_sessions[group] = self._sessions
        self._restore_session(self._sessions[0])

    def _restore_session(self, session: AgentSession) -> None:
        self._loading_session = True
        try:
            self._session = session
            self._history = list(session.history)
            self._prompt = session.last_prompt
            self._retryable = session.retryable
            self._usage = UsageSummary.from_mapping(session.usage)
            self._context_characters = session.context_characters
            self.chat.restore(session.entries, session.transcript)
            self._reply_text = ""
            self._active_activity = self._round_key = ""
            self._reset_phases()
            self._review_key = next((e["key"] for e in reversed(self.chat.entries)
                                     if e["kind"] == "review" and e["state"] == "pending"), "")
            self.input.setPlainText(session.draft)
            self._clear_proposal()
            if session.proposal is not None:
                self._show_proposal(session.proposal)
                if session.selected_hunks is not None:
                    valid = {item.id for change in session.proposal.changes
                             for item in source_hunks(change.path, change.before, change.after)}
                    self._selected_hunks = set(session.selected_hunks) & valid
                    self._sync_file_checks()
                    self._refresh_review()
                self.review_status.setText(
                    "已恢复待审阅源码；应用时会再次检查当前项目。\n" + self.review_status.text(),
                )
            else:
                self.tabs.setCurrentIndex(0)
            self._set_status(session.status)
            self.progress.clear()
            self.progress.hide()
            self._refresh_sessions()
            self._update_controls()
        finally:
            self._loading_session = False

    def _switch_session(self, index: int) -> None:
        if self._loading_session or index < 0:
            return
        if self._ensure_project():
            return
        session_id = self.session_combo.itemData(index)
        target = next((item for item in self._sessions if item.id == session_id), None)
        if target is None:
            return
        if target.id == self._session.id:
            return
        self.cancel()
        self._save_session()
        self._restore_session(target)

    def _update_controls(self) -> None:
        pending = self._proposal is not None and bool(self._proposal.changes)
        review = self._review
        errors = review is not None and (
            bool(review.conflicts) or any(item.level == "error" for item in review.diagnostics)
        )
        self.send_button.setEnabled(not self._busy and not pending)
        self.settings_button.setEnabled(not self._busy)
        self.stop_button.setEnabled(self._busy)
        self.stop_button.setVisible(self._busy)
        self.send_button.setVisible(not self._busy)
        self.discard_button.setEnabled(pending and not self._busy)
        self.apply_button.setEnabled(
            pending and not self._busy and not errors and bool(review and review.changed_files),
        )
        self.retry_button.setEnabled(self._retryable and not self._busy and not pending)
        self.retry_button.setVisible(self._retryable)

    def _make_provider(self, config: ProviderConfig) -> ChatProvider:
        """测试可注入客户端；正式路径统一由协议注册表创建。"""
        if self.provider_factory is not None:
            return self.provider_factory(config)
        return self.provider_registry.create_agent(config)

    def start(self) -> None:
        if self._closed or self._ensure_project() or self._busy or self._proposal is not None:
            return
        prompt = self.input.toPlainText().strip()
        if not prompt:
            return
        if len(prompt) > 20_000:
            self._activity("", "任务描述过长，请缩小到 20000 字符以内", "error")
            return
        try:
            config = self.settings.load()
            workspace = self.host.capture_workspace()
            provider = self._make_provider(config)
        except (ValueError, KeyError, OSError) as error:
            self._activity("", "无法启动任务", "error", str(error))
            return
        self._prompt = prompt
        self.chat.add_user(prompt)
        self._activity_prefix = uuid4().hex
        self._reset_phases()
        self.input.clear()
        self.tabs.setCurrentIndex(0)
        self._busy = True
        self._retryable = False
        self._started_at = monotonic()
        self._elapsed = -1
        self._round = ""
        self.timer.setInterval(60)
        self._stop = stop = Event()
        self._provider = provider
        queue: Queue = Queue()
        self._queue = queue
        history = list(self._history)
        self._reply_text = ""
        instructions = (
            workspace.project_instructions()
            if isinstance(workspace, ProjectInstructionWorkspace) else ()
        )
        self._phase_stats.record_instruction_sources(tuple(item.source for item in instructions))
        self._begin_phase(PHASE_PLANNING)
        self._set_status("正在分析任务…")
        self._update_controls()
        self._save_session()

        def run() -> None:
            # 线程闭包仅使用快照、网络客户端和队列，不访问任何 Qt 对象。
            try:
                result = AgentEngine(
                    provider,
                    max_rounds=config.max_rounds,
                    context_limit=config.context_limit,
                    external_registry=self.external_registry,
                ).run(
                    prompt, workspace, history, stop, lambda kind, text: queue.put((kind, text)))
                if not stop.is_set():
                    queue.put(("result", result))
            except CancelledError:
                queue.put(("cancelled", ""))
            except Exception as error:  # noqa: BLE001 - 插件线程边界统一转成可显示错误
                message = str(error).replace(config.api_key, "[密钥已隐藏]") if config.api_key else str(error)
                queue.put(("error", message))

        Thread(target=run, name="eide-agent", daemon=True).start()

    def _ensure_project(self) -> bool:
        key = self.host.project_key()
        if key != self._project:
            self.cancel()
            self._save_session()
            self._project = key
            self._scope = self._session_scope()
            self._load_sessions()
            return True
        elif self._scope != self._session_scope():
            self._save_session()
            self._scope = self._session_scope()
            self._project_sessions[self._scope or self._project] = self._sessions
            for session in self._sessions:
                try:
                    self.session_store.save(self._scope, session)
                except (OSError, ValueError):
                    self.progress.setText("新项目路径下的会话暂未保存，当前记录仍保留在内存")
                    self.progress.show()
        return False

    def _poll(self) -> None:
        if self._closed:
            return
        self._ensure_project()
        if self._busy:
            elapsed = int(monotonic() - self._started_at)
            if elapsed != self._elapsed and self._current_phase:
                self._set_phase(self._current_phase, elapsed=elapsed)
                self.status_meta.setText(f"已用时 {elapsed} 秒")
                self._elapsed = elapsed
        queue = self._queue
        if queue is None:
            return
        fragments = []
        for _ in range(240):
            try:
                kind, payload = queue.get_nowait()
            except Empty:
                break
            if kind == "text":
                if self._current_phase == PHASE_PLANNING:
                    self._begin_phase(PHASE_EXECUTION)
                fragments.append(payload)
                continue
            if fragments:
                self._append("".join(fragments))
                fragments.clear()
            if kind == "activity":
                self._record_activity_event(payload)
            elif kind == "plan":
                items = payload.get("plan", []) if isinstance(payload, dict) else []
                explanation = payload.get("explanation", "") if isinstance(payload, dict) else ""
                self._phase_stats.record_plan(items, explanation)
                self._set_phase(PHASE_PLANNING, "running" if any(
                    item.get("status") != "completed" for item in items
                ) else "done")
            elif kind == "tool":
                self._pending_tool = payload
            elif kind == "status":
                self._phase_stats.record_status(payload)
                if "校验发现问题" in payload:
                    self._begin_phase(PHASE_EXECUTION)
                    self._set_status("正在检查并修正…")
            elif kind == "round":
                self._round = payload
                self._reply_text = ""
                self._phase_stats.record_round(payload)
                if self._current_phase == PHASE_PLANNING and self._phase_stats.tool_counts:
                    self._begin_phase(PHASE_EXECUTION)
                elif self._current_phase:
                    self._set_phase(self._current_phase)
            elif kind == "result":
                self._busy = False
                self._queue = None
                self.timer.setInterval(500)
                self._finish(payload)
                break
            elif kind in {"error", "cancelled"}:
                self._busy = False
                self._queue = None
                self._retryable = True
                self.timer.setInterval(500)
                message = f"任务失败：{payload}" if kind == "error" else "任务已停止"
                self._set_status(message)
                self._settle_phases("error" if kind == "error" else "stopped", message)
                self._active_activity = self._round_key = ""
                self._update_controls()
                self._save_session()
                break
        if fragments:
            self._append("".join(fragments))

    def _finish(self, result: AgentResult) -> None:
        self._usage = self._usage.add(result.usage)
        self._context_characters = result.context_characters
        if self._current_phase:
            if result.changes.changes:
                self._begin_phase(PHASE_EDITING)
            elif self._current_phase == PHASE_PLANNING:
                self._begin_phase(PHASE_EXECUTION)
            self._finish_phase(self._current_phase)
        else:
            self.chat.settle_running("done", "本轮执行结束")
        self._active_activity = self._round_key = ""
        if result.message and result.message != self._reply_text:
            self._append(result.message)
        self.chat.finish_reply()
        self._history.extend([{"role": "user", "content": self._prompt},
                              {"role": "assistant", "content": result.message}])
        self._history = self._history[-12:]
        self._retryable = False
        self._show_proposal(result.changes)
        if result.changes.changes:
            build_warning = {
                "failed": "构建检查未通过",
                "stale": "构建检查后源码又有修改",
            }.get(result.build_check_state, "")
            if build_warning:
                self.review_status.setText(
                    self.review_status.text() + f"\n{build_warning}，请人工审阅",
                )
            self._review_key = self.chat.add_review(
                f"{len(result.changes.changes)} 个文件待审阅", self.review_status.text())
            approval_mode = self.settings.approval_mode
            if approval_mode == "auto":
                self.tabs.setCurrentIndex(1)
            elif approval_mode == "full":
                errors = any(item.level == "error" for item in result.changes.diagnostics)
                build_blocked = result.build_check_state in {"failed", "stale"}
                if errors or build_blocked:
                    self.tabs.setCurrentIndex(1)
                    if build_blocked:
                        self._set_status(f"自动应用已暂停：{build_warning}，请人工审阅")
                    else:
                        self._set_status("自动应用已暂停：源码诊断存在错误，请人工审阅")
                else:
                    self.apply_proposal()
                    if self._proposal is not None:
                        self.tabs.setCurrentIndex(1)
        else:
            self._set_status("任务完成，未产生源码变更")
        self._save_session()

    def _show_proposal(self, proposal: ChangeSet) -> None:
        with QSignalBlocker(self.files):
            self.files.clear()
        self._review = None
        self._selected_hunks = {
            hunk.id
            for change in proposal.changes
            for hunk in source_hunks(change.path, change.before, change.after)
        }
        if proposal.changes:
            self._proposal = proposal
            with QSignalBlocker(self.files):
                self.files.addItems([("新增 · " if not item.file_id else "修改 · ") + item.path
                                     for item in proposal.changes])
                for index in range(self.files.count()):
                    item = self.files.item(index)
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
            self.tabs.setTabText(1, f"审阅变更 ({len(proposal.changes)})")
            self.files.setCurrentRow(0)
            errors = [item.message for item in proposal.diagnostics if item.level == "error"]
            warnings = [item.message for item in proposal.diagnostics if item.level != "error"]
            self.review_status.setText("\n".join(errors or [
                f"校验通过 · {len(proposal.changes)} 个文件，应用后可整批撤销", *warnings[:5],
            ]))
            self._set_status("请审阅源码差异，再应用或放弃变更")
            self._refresh_review()
        else:
            self._selected_hunks.clear()
            self._set_status("任务完成，未产生源码变更")
        self._update_controls()

    def _file_hunk_ids(self, index: int) -> set[str]:
        if self._proposal is None or not 0 <= index < len(self._proposal.changes):
            return set()
        change = self._proposal.changes[index]
        return {item.id for item in source_hunks(change.path, change.before, change.after)}

    def _sync_file_checks(self) -> None:
        with QSignalBlocker(self.files):
            for index in range(self.files.count()):
                ids = self._file_hunk_ids(index)
                selected = len(ids & self._selected_hunks)
                state = Qt.CheckState.Unchecked if selected == 0 else (
                    Qt.CheckState.Checked if selected == len(ids) else Qt.CheckState.PartiallyChecked
                )
                self.files.item(index).setCheckState(state)

    def _file_selection_changed(self, item) -> None:
        index = self.files.row(item)
        ids = self._file_hunk_ids(index)
        if item.checkState() == Qt.CheckState.Unchecked:
            self._selected_hunks.difference_update(ids)
        else:
            self._selected_hunks.update(ids)
        self._refresh_review()
        self._show_diff(index)
        self._schedule_save()

    def set_hunk_selected(self, hunk_id: str, selected: bool) -> None:
        valid = {item.id for change in self._proposal.changes for item in source_hunks(
            change.path, change.before, change.after,
        )} if self._proposal is not None else set()
        if hunk_id not in valid:
            return
        if selected:
            self._selected_hunks.add(hunk_id)
        else:
            self._selected_hunks.discard(hunk_id)
        self._sync_file_checks()
        self._refresh_review()
        self._show_diff(self.files.currentRow())
        self._schedule_save()

    def _refresh_review(self) -> None:
        """按当前勾选的变更块重建完整项目，避免仅凭局部 diff 判断可用性。"""
        if self._proposal is None:
            self._review = None
            return
        reviewer = getattr(self.host, "review_changes", None)
        if reviewer is None:
            self._review = ChangeReview(
                tuple(hunk for change in self._proposal.changes
                      for hunk in source_hunks(change.path, change.before, change.after)),
                diagnostics=self._proposal.diagnostics,
                selected_hunks=tuple(self._selected_hunks),
                changed_files=tuple(change.path for change in self._proposal.changes),
            )
            return
        try:
            self._review = reviewer(self._proposal, tuple(sorted(self._selected_hunks)))
        except (ValueError, KeyError, OSError) as error:
            self._review = ChangeReview(
                diagnostics=(Diagnostic("error", str(error), "review"),),
            )
        if self._review.conflicts:
            details = "\n".join(f"{item.path}：{item.message}" for item in self._review.conflicts[:8])
            self.review_status.setText("需要人工处理三方冲突：\n" + details)
        elif any(item.level == "error" for item in self._review.diagnostics):
            self.review_status.setText("所选变更无法构成有效项目：\n" + "\n".join(
                item.message for item in self._review.diagnostics if item.level == "error"
            )[:3000])
        else:
            count = len(self._review.changed_files)
            self.review_status.setText(f"校验通过 · 将应用 {count} 个文件，确认后只产生一条撤销记录")
        self._update_controls()

    def _show_diff(self, row: int) -> None:
        if self._proposal is None or not 0 <= row < len(self._proposal.changes):
            self.diff.clear()
            return
        change = self._proposal.changes[row]
        conflict = next((item for item in (self._review.conflicts if self._review else ())
                         if item.path == change.path), None)
        if conflict is not None:
            self.diff.setPlainText(
                f"===== 基线：{change.path} =====\n{conflict.base}\n"
                f"===== 人工当前版本 =====\n{conflict.current}\n"
                f"===== Agent 版本 =====\n{conflict.agent}",
            )
            return
        text = "\n".join(unified_diff(change.before.splitlines(), change.after.splitlines(), lineterm="",
                                       fromfile=change.path + "（修改前）", tofile=change.path + "（修改后）"))
        hunks = source_hunks(change.path, change.before, change.after)
        selection = "\n".join(
            f"[{'x' if item.id in self._selected_hunks else ' '}] 变更块 {index + 1} · "
            f"原 {item.before_start} 行 / 新 {item.after_start} 行"
            for index, item in enumerate(hunks)
        )
        if selection:
            text = selection + "\n\n" + text
        self.diff.setPlainText(text)

    def apply_proposal(self) -> None:
        if self._ensure_project() or self._proposal is None or self._busy:
            return
        self._refresh_review()
        selected = tuple(sorted(self._selected_hunks))
        try:
            if getattr(self.host, "review_changes", None) is not None:
                self.host.apply_changes(self._proposal, selected)
            else:
                self.host.apply_changes(self._proposal)
        except (ValueError, KeyError, OSError) as error:
            self.review_status.setText(str(error))
            self._activity("", "应用失败，项目中的现有代码保留", "error", str(error))
            self._save_session()
            return
        self._history.append({"role": "user", "content": "上一批源码变更已应用到项目。"})
        self._activity(self._review_key, "变更已应用", "done", "表格已刷新；可使用 IDE 撤销，保存项目后写入磁盘")
        self._clear_proposal()
        self._set_status("已应用并刷新表格；保存项目后写入磁盘")
        self._save_session()

    def discard_proposal(self) -> None:
        if self._ensure_project():
            return
        if self._proposal is not None:
            self._history.append({"role": "user", "content": "上一批源码变更已放弃，项目未应用这些变更。"})
            self._activity(self._review_key, "变更已放弃", "stopped", "项目源码未修改")
        self._clear_proposal()
        self._set_status("变更已放弃")
        self._save_session()

    def _clear_proposal(self) -> None:
        self._proposal = None
        self._review = None
        self._selected_hunks.clear()
        self.files.clear()
        self.diff.clear()
        self.tabs.setTabText(1, "审阅变更 (0)")
        self.review_status.setText("暂无待应用变更")
        self._update_controls()

    def cancel(self) -> None:
        if self._stop is not None:
            self._stop.set()
        if self._provider is not None:
            self._provider.cancel()
        self._queue = None
        if self._busy:
            self._settle_phases("stopped", "任务已停止，暂存变更未应用，可调整任务后重试")
            self._active_activity = self._round_key = ""
            self._set_status("已停止")
            self._retryable = True
        self._busy = False
        self.timer.setInterval(500)
        self._update_controls()
        self._schedule_save()

    def retry(self) -> None:
        if self._ensure_project() or self._busy or self._proposal is not None or not self._prompt:
            return
        if not self.input.toPlainText().strip():
            self.input.setPlainText(self._prompt)
        self.start()

    def set_session_query(self, query: str) -> None:
        self._session_query = query
        self._refresh_sessions()

    def toggle_session_pin(self) -> None:
        if self._ensure_project():
            return
        self._session.pinned = not self._session.pinned
        self._session.updated = time()
        self._save_session()

    def export_session(self) -> None:
        if self._ensure_project():
            return
        suggested = "".join(
            character if character not in '<>:"/\\|?*' else "_"
            for character in self._session.title
        ).strip() or "Agent会话"
        selected, _filter = QFileDialog.getSaveFileName(
            self, "导出 Agent 会话", suggested + ".md", "Markdown 文档 (*.md)",
        )
        if not selected:
            return
        try:
            target = self.session_store.export_markdown(
                self._session, Path(selected), (self.settings.load().api_key,),
            )
        except OSError as error:
            self._activity("", "会话导出失败", "error", str(error))
            return
        self._set_status(f"会话已导出：{target.name}")

    def new_session(self) -> None:
        self._ensure_project()
        if len(self._sessions) >= MAX_SESSIONS:
            self._activity("", f"每个项目最多保留 {MAX_SESSIONS} 个会话，请先删除不需要的记录")
            return
        self.cancel()
        self._save_session()
        session = AgentSession()
        self._sessions.insert(0, session)
        self._restore_session(session)
        self._save_session()

    def delete_session(self) -> None:
        if self._ensure_project():
            return
        self.cancel()
        self.save_timer.stop()
        try:
            self.session_store.delete(self._scope, self._session.id)
        except OSError as error:
            self._activity("", "无法删除会话", "error", str(error))
            return
        self._sessions.remove(self._session)
        if not self._sessions:
            self._sessions.append(AgentSession())
        self._restore_session(self._sessions[0])

    def shutdown(self) -> None:
        self.cancel()
        self._save_session()
        self._closed = True
        self.timer.stop()
        self.save_timer.stop()
