"""主窗口真实源码提交与 Agent 面板后台任务的集成回归。"""

import json
from queue import Queue
from threading import Event

import pytest
from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QTextCursor

from ide_api import BuildCheckResult, ChangeSet, Diagnostic, ProjectInstruction, SourceChange
from model.ast import Assembly, Program, Subroutine
from plugins.ai_agent.activity import ActivityEvent
from plugins.ai_agent.credentials import MemoryCredentialStore
from plugins.ai_agent.engine import AgentResult
from plugins.ai_agent.panel import AgentPanel
from plugins.ai_agent.provider import ProviderCapabilities, ProviderConfig
from plugins.ai_agent.provider_registry import ProviderRegistry
from plugins.ai_agent.sessions import SessionStore
from plugins.ai_agent.settings import AgentSettings, AgentSettingsDialog
from plugins.ai_agent.transcript import ChatTranscript
from plugins.ai_agent.usage import UsageSummary
from plugins.ai_agent.web_panel import AgentWebPanel
from services.source_workspace import SourceWorkspaceService, apply_source_changes, review_source_changes
from state.document import ProjectDocument
from ui.main_window import MainWindow
from ui.plugin_host import IdePluginHost


class Host:
    def __init__(self):
        self.document = ProjectDocument(Program(assemblies=[Assembly(name="主", subroutines=[Subroutine(name="_startup")])]))
        self.key = "project"
        self.instructions = ()
        self.build_checker = None

    def project_key(self):
        return self.key

    def capture_workspace(self):
        return SourceWorkspaceService(
            self.document,
            project_instructions=self.instructions,
            build_checker=self.build_checker,
        )

    def apply_changes(self, changes):
        return apply_source_changes(self.document, changes)


def settings(tmp_path, credentials=None):
    store = AgentSettings(QSettings(str(tmp_path / "agent.ini"), QSettings.Format.IniFormat),
                          credential_store=credentials or MemoryCredentialStore())
    store.save(ProviderConfig("http://localhost:1234/v1", "test", "secret-key"))
    return store


def proposal(host):
    workspace = host.capture_workspace()
    path = next(item.path for item in workspace.list_files() if item.kind == "code")
    workspace.stage_source(path, workspace.read_source(path) + '\n打印输出 ("AI")\n')
    return workspace.changes()


def test_main_window_lazy_plugin_apply_renders_table_and_undo(qtbot, tmp_path, monkeypatch):
    isolated_settings = settings(tmp_path)
    monkeypatch.setattr("plugins.ai_agent.panel.AgentSettings", lambda: isolated_settings)
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = Host().document
    window.document.path = tmp_path / "示例.suproj"
    (tmp_path / "AGENTS.md").write_text("保留中文备注", encoding="utf-8")
    file = next(item for item in window.document.program.code_files if item.file_kind == "code")
    window.open_code_file(file.id)
    page = window.current_page()
    page.set_mode("e_source")
    assert not hasattr(window, "plugin_manager")
    window.show_agent()
    host = IdePluginHost(window)
    workspace = host.capture_workspace()
    assert workspace.project_instructions()[0].source == "AGENTS.md"
    workspace.stage_source(file.relative_path, workspace.read_source(file.relative_path)
                           + '\n打印输出 ("AI")\n\n.子程序 Agent新增函数\n')
    assert host.apply_changes(workspace.changes())
    page = window.current_page()
    assert page.mode == "table"
    routine = next(window.document.program.all_subroutines())
    assert '打印输出 ("AI")' in page.structured.blocks[routine.id].body.toPlainText()
    completer = page.structured.blocks[routine.id].body._completer
    completer.set_completion_query("Agent新增")
    assert any(completer.completionModel().index(row, 0).data() == "Agent新增函数"
               for row in range(completer.completionModel().rowCount()))
    assert page.set_mode("e_source")
    assert '打印输出 ("AI")' in page.source_editor.toPlainText()
    assert ".子程序 Agent新增函数" in page.source_editor.toPlainText()
    window.undo_current()
    assert '打印输出 ("AI")' not in window.document.read_source()


def test_panel_preview_apply_discard_and_key_is_not_in_session(qtbot, tmp_path):
    host = Host()
    config = settings(tmp_path)
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)
    panel._finish(AgentResult("已生成", proposal(host)))
    assert panel.apply_button.isEnabled()
    assert "+打印输出" in panel.diff.toPlainText()
    assert "AI" not in host.document.read_source()
    panel.apply_proposal()
    assert "AI" in host.document.read_source()
    assert not panel.apply_button.isEnabled()
    host.document.undo()
    panel._finish(AgentResult("已生成", proposal(host)))
    panel.discard_proposal()
    assert "AI" not in host.document.read_source()
    assert config.load().api_key == "secret-key"
    records = list(config.session_directory.rglob("*.json"))
    assert all("secret-key" not in path.read_text(encoding="utf-8") for path in records)
    panel.shutdown()


@pytest.mark.parametrize("mode", ["manual", "auto", "full"])
def test_approval_mode_controls_generated_change_flow(qtbot, tmp_path, mode):
    host = Host()
    config = settings(tmp_path)
    config.set_approval_mode(mode)
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)

    panel._finish(AgentResult("已生成", proposal(host)))

    if mode == "full":
        assert panel._proposal is None
        assert "AI" in host.document.read_source()
        assert "变更已应用" in panel.chat.toPlainText()
    else:
        assert panel._proposal is not None
        assert "AI" not in host.document.read_source()
        assert panel.tabs.currentIndex() == (1 if mode == "auto" else 0)
    panel.shutdown()


def test_auto_apply_stops_when_proposal_has_errors(qtbot, tmp_path):
    host = Host()
    config = settings(tmp_path)
    config.set_approval_mode("full")
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)
    changes = proposal(host)
    invalid = ChangeSet(
        changes.project_id,
        changes.revision,
        changes.changes,
        (Diagnostic("error", "模拟诊断错误"),),
    )

    panel._finish(AgentResult("已生成", invalid))

    assert panel._proposal is not None
    assert panel.tabs.currentIndex() == 1
    assert "自动应用已暂停" in panel.status.text()
    assert "AI" not in host.document.read_source()
    panel.shutdown()


@pytest.mark.parametrize(("mode", "state"), [
    ("manual", "failed"),
    ("auto", "failed"),
    ("full", "failed"),
    ("full", "stale"),
])
def test_build_check_warning_is_visible_and_stops_auto_apply(qtbot, tmp_path, mode, state):
    host = Host()
    config = settings(tmp_path)
    config.set_approval_mode(mode)
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)

    panel._finish(AgentResult("已生成", proposal(host), state))

    assert panel._proposal is not None
    assert panel.tabs.currentIndex() == (0 if mode == "manual" else 1)
    if mode == "full":
        assert "自动应用已暂停" in panel.status.text()
    assert "构建检查" in panel.review_status.text()
    assert "AI" not in host.document.read_source()
    panel.shutdown()


def test_web_review_can_select_each_changed_file(qtbot, tmp_path):
    host = Host()
    web_panel = AgentWebPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(web_panel)
    first = proposal(host)
    second = SourceChange("新文件.su", "", "", ".版本 2\n\n.程序集 新文件\n")
    changes = ChangeSet(first.project_id, first.revision, (*first.changes, second), first.diagnostics)
    web_panel.backend._finish(AgentResult("已生成", changes))

    web_panel.bridge.selectChange(1)
    state = web_panel._state()

    assert state["proposal"]["selected"] == 1
    assert "新文件.su" in state["proposal"]["diff"]
    web_panel.bridge.setPage("review")
    assert web_panel.backend.tabs.currentIndex() == 1
    web_panel.shutdown()


def test_web_state_exposes_real_usage_and_character_context(qtbot, tmp_path):
    web_panel = AgentWebPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(web_panel)
    usage = UsageSummary(2, 120, 30, 150, 80, 0.0015)

    web_panel.backend._finish(AgentResult("完成", ChangeSet("project", "revision", ()), usage=usage,
                                                context_characters=4200))
    state = web_panel._state()

    assert state["usage"]["total_tokens"] == 150
    assert state["usage"]["cached_tokens"] == 80
    assert state["usage"]["cost"] == 0.0015
    assert state["usage"]["contextCharacters"] == 4200
    web_panel.shutdown()


def test_web_panel_shutdown_before_deferred_engine_start_is_safe(qtbot, tmp_path):
    web_panel = AgentWebPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(web_panel)
    web_panel.shutdown()

    qtbot.wait(20)

    assert web_panel.view is None
    assert web_panel._closed


def test_web_panel_load_failure_uses_qt_fallback(qtbot, tmp_path):
    web_panel = AgentWebPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(web_panel)

    web_panel._on_loaded(False)

    assert web_panel._stack.currentWidget() is web_panel.backend
    assert web_panel.backend.isVisibleTo(web_panel)
    assert "兼容界面" in web_panel.backend.progress.text()
    web_panel.shutdown()


def test_web_panel_keeps_dark_loading_surface_until_page_is_ready(qtbot, tmp_path):
    web_panel = AgentWebPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(web_panel)

    web_panel._initialize_webview()

    assert web_panel.view is not None
    assert web_panel._stack.currentWidget() is web_panel.loading
    assert web_panel.view.page().backgroundColor().name() == "#161a1f"

    web_panel._on_loaded(True)

    assert web_panel._stack.currentWidget() is web_panel.view
    web_panel.shutdown()


def test_restored_review_keeps_current_conflict_details(qtbot, tmp_path):
    class ReviewHost(Host):
        def review_changes(self, changes, selected_hunks=None):
            return review_source_changes(self.document, changes, selected_hunks)

        def apply_changes(self, changes, selected_hunks=None):
            return apply_source_changes(self.document, changes, selected_hunks)

    host = ReviewHost()
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)
    pending = proposal(host)
    panel._finish(AgentResult("已生成", pending))

    manual = host.capture_workspace()
    path = pending.changes[0].path
    manual.stage_source(path, manual.read_source(path) + '\n打印输出 ("人工")\n')
    assert apply_source_changes(host.document, manual.changes())

    panel._restore_session(panel._session)

    assert "已恢复待审阅源码" in panel.review_status.text()
    assert "需要人工处理三方冲突" in panel.review_status.text()
    panel.shutdown()


def test_pending_manual_body_edit_blocks_agent_apply(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = Host().document
    file = next(item for item in window.document.program.code_files if item.file_kind == "code")
    window.open_code_file(file.id)
    host = IdePluginHost(window)
    workspace = host.capture_workspace()
    workspace.stage_source(file.relative_path, workspace.read_source(file.relative_path) + '\n打印输出 ("AI")\n')
    changes = workspace.changes()
    routine = next(window.document.program.all_subroutines())
    body = window.current_page().structured.blocks[routine.id].body
    body.insertPlainText('打印输出 ("人工")')
    with pytest.raises(ValueError, match="项目已发生变化"):
        host.apply_changes(changes)
    assert "人工" in window.document.read_source()
    assert "AI" not in window.document.read_source()


def test_background_agent_uses_tools_and_waits_for_apply(qtbot, tmp_path):
    host = Host()
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)

    class Provider:
        def __init__(self, config):
            self.step = 0

        def cancel(self):
            pass

        def complete(self, messages, tools, stop, emit):
            path = next(item.relative_path for item in host.document.program.code_files if item.file_kind == "code")
            if self.step == 0:
                name, arguments = "read_source", {"path": path}
            elif self.step == 1:
                source = json.loads(messages[-1]["content"])["source"]
                name, arguments = "write_source", {"path": path, "source": source + '\n打印输出 ("AI")\n'}
            else:
                emit("已生成")
                return {"role": "assistant", "content": "已生成"}
            self.step += 1
            return {"role": "assistant", "content": "", "tool_calls": [{"id": str(self.step), "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)}}]}

    panel.provider_factory = Provider
    panel.input.setPlainText("加入输出")
    panel.start()
    qtbot.waitUntil(lambda: panel._proposal is not None, timeout=4000)
    phases = [entry for entry in panel.chat.entries if entry["kind"] == "activity"]
    assert [entry["text"] for entry in phases] == ["任务规划", "执行", "编辑"]
    assert all(entry["state"] == "done" for entry in phases)
    assert "已读取 1 个文件" in phases[0]["detail"]
    assert "已处理 1 个文件" in phases[2]["detail"]
    assert not any("第 " in entry["detail"] for entry in phases)
    assert "AI" not in host.document.read_source()
    assert panel.files.count() == 1
    panel.apply_proposal()
    assert "AI" in host.document.read_source()
    panel.shutdown()


def test_cancel_and_project_change_drop_late_results(qtbot, tmp_path):
    host = Host()
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)
    entered = Event()
    release = Event()
    finished = Event()

    class Provider:
        def __init__(self, config):
            pass

        def cancel(self):
            release.set()

        def complete(self, messages, tools, stop, emit):
            entered.set()
            release.wait(3)
            finished.set()
            return {"role": "assistant", "content": "迟到的结果"}

    panel.provider_factory = Provider
    panel.input.setPlainText("任务")
    panel.start()
    qtbot.waitUntil(entered.is_set)
    host.key = "another-project"
    panel._poll()
    qtbot.waitUntil(finished.is_set)
    assert not panel._busy
    assert panel._proposal is None
    assert panel._history == []
    assert "迟到" not in panel.chat.toPlainText()
    panel.shutdown()


def test_project_change_cancels_running_agent_build_check(qtbot, tmp_path):
    host = Host()
    entered = Event()
    cancelled = Event()

    def check(program, cancellation):
        entered.set()
        cancellation.wait(3)
        if cancellation.is_set():
            cancelled.set()
        return BuildCheckResult(False, cancellation.is_set(), "构建已取消")

    host.build_checker = check
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)

    class Provider:
        def __init__(self, config):
            pass

        def cancel(self):
            pass

        def complete(self, messages, tools, stop, emit):
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "build", "type": "function",
                "function": {"name": "check_build", "arguments": "{}"},
            }]}

    panel.provider_factory = Provider
    panel.input.setPlainText("构建检查")
    panel.start()
    qtbot.waitUntil(entered.is_set)
    host.key = "another-project"
    panel._poll()

    qtbot.waitUntil(cancelled.is_set)
    assert not panel._busy
    assert panel._proposal is None
    assert panel._history == []
    panel.shutdown()


class SavedHost(Host):
    def session_key(self):
        return self.key


def test_sessions_preserve_draft_pending_diff_and_restore_after_restart(qtbot, tmp_path):
    host = SavedHost()
    config = settings(tmp_path)
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)
    panel._prompt = "加入输出"
    panel._append("本轮说明")
    panel._finish(AgentResult("已生成", proposal(host)))
    panel.input.setPlainText("后续草稿")
    first_id = panel._session.id
    panel.new_session()
    assert len(panel._sessions) == 2
    assert panel._proposal is None and not panel.chat.toPlainText()
    panel.input.setPlainText("第二个任务")
    panel.session_combo.setCurrentIndex(1)
    assert panel._session.id == first_id
    assert panel.input.toPlainText() == "后续草稿"
    assert "+打印输出" in panel.diff.toPlainText()
    panel.shutdown()

    restored = AgentPanel(host, settings=config)
    qtbot.addWidget(restored)
    assert restored._session.id == first_id
    assert restored.input.toPlainText() == "后续草稿"
    assert "本轮说明" in restored.chat.toPlainText()
    assert restored.apply_button.isEnabled()
    restored.apply_proposal()
    assert "AI" in host.document.read_source()
    records = list(config.session_directory.rglob("*.json"))
    assert len(records) == 2
    assert all("secret-key" not in path.read_text(encoding="utf-8") for path in records)
    restored.delete_session()
    assert len(restored._sessions) == 1
    assert restored.input.toPlainText() == "第二个任务"
    assert "AI" in host.document.read_source()
    restored.shutdown()


def test_restored_proposal_three_way_merges_non_overlapping_manual_change(qtbot, tmp_path):
    host = SavedHost()
    config = settings(tmp_path)
    panel = AgentPanel(host, settings=config)
    qtbot.addWidget(panel)
    panel._finish(AgentResult("已生成", proposal(host)))
    panel.shutdown()
    host.document.program.assemblies[0].name = "人工修改"
    restored = AgentPanel(host, settings=config)
    qtbot.addWidget(restored)
    restored.apply_proposal()
    assert "人工修改" in host.document.read_source()
    assert "AI" in host.document.read_source()
    assert restored._proposal is None
    restored.shutdown()


@pytest.mark.parametrize("action", ["start", "apply_proposal", "discard_proposal", "delete_session", "retry"])
def test_immediate_project_switch_does_not_operate_on_restored_session(qtbot, tmp_path, action):
    host = SavedHost()
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)
    panel._prompt = "任务A"
    panel._finish(AgentResult("A完成", proposal(host)))
    panel.input.setPlainText("草稿A")
    host.key = "project-b"
    panel._ensure_project()
    panel.input.setPlainText("草稿B")
    panel._save_session()
    host.key = "project"
    getattr(panel, action)()
    assert panel.input.toPlainText() == "草稿A"
    assert panel._proposal is not None
    assert "AI" not in host.document.read_source()
    assert not panel._busy
    host.key = "project-b"
    panel._poll()
    assert panel.input.toPlainText() == "草稿B"
    assert panel._proposal is None
    panel.shutdown()


def test_failed_task_retry_starts_new_snapshot_and_keeps_history(qtbot, tmp_path):
    host = Host()
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)
    attempts = []

    class Provider:
        def __init__(self, config):
            pass

        def cancel(self):
            pass

        def complete(self, messages, tools, stop, emit):
            attempts.append(messages[-1]["content"])
            if len(attempts) == 1:
                raise ValueError("模拟断网")
            emit("完成")
            return {"role": "assistant", "content": "完成"}

    panel.provider_factory = Provider
    panel.input.setPlainText("检查项目")
    panel.start()
    qtbot.waitUntil(lambda: panel.retry_button.isEnabled())
    failed_phase = next(entry for entry in panel.chat.entries if entry["kind"] == "activity")
    assert failed_phase["text"] == "任务规划"
    assert failed_phase["state"] == "error"
    assert "模拟断网" in failed_phase["detail"]
    panel.retry()
    qtbot.waitUntil(lambda: not panel._busy)
    assert len(attempts) == 2 and attempts[0] == attempts[1]
    assert panel._history[-1]["content"] == "完成"
    assert not panel.retry_button.isEnabled()
    panel.shutdown()


def test_agent_activity_events_are_aggregated_into_three_phases(qtbot, tmp_path):
    panel = AgentPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(panel)
    panel._activity_prefix = "task"
    panel._reset_phases()
    panel._begin_phase("planning")
    panel._queue = Queue()
    events = [
        ("round", "1/16"),
        ("tool", "read_source"),
        ("activity", ActivityEvent("read-1", "读取易代码 · 主.su")),
        ("activity", ActivityEvent("read-1", "读取易代码 · 主.su", "done", "已读取 12 行易代码")),
        ("tool", "read_source"),
        ("activity", ActivityEvent("read-2", "读取易代码 · 工具.su", "done", "已读取 8 行易代码")),
        ("tool", "write_source"),
        ("activity", ActivityEvent("write-1", "生成源码修改 · 主.su", "done", "源码已暂存")),
        ("tool", "replace_source"),
        ("activity", ActivityEvent("write-2", "替换源码片段 · 主.su", "done", "源码已暂存")),
        ("activity", ActivityEvent("validation-1", "检查生成结果", "done", "0 个错误，1 个警告")),
    ]
    for event in events:
        panel._queue.put(event)

    panel._poll()

    phases = [entry for entry in panel.chat.entries if entry["kind"] == "activity"]
    assert [entry["text"] for entry in phases] == ["任务规划", "执行", "编辑"]
    assert len(phases) == 3
    assert "已读取 2 个文件" in phases[0]["detail"]
    assert "已完成 1 轮分析" in phases[1]["detail"]
    assert "0 个错误，1 个警告" in phases[1]["detail"]
    assert "已处理 1 个文件" in phases[2]["detail"]
    panel.shutdown()


def test_stopping_agent_settles_current_phase_without_extra_activity(qtbot, tmp_path):
    panel = AgentPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(panel)
    panel._activity_prefix = "task"
    panel._busy = True
    panel._stop = Event()
    panel._reset_phases()
    panel._begin_phase("planning")

    panel.cancel()

    phases = [entry for entry in panel.chat.entries if entry["kind"] == "activity"]
    assert len(phases) == 1
    assert phases[0]["text"] == "任务规划"
    assert phases[0]["state"] == "stopped"
    assert "任务已停止" in phases[0]["detail"]
    panel.shutdown()


def test_read_only_agent_task_ends_without_empty_editing_phase(qtbot, tmp_path):
    host = Host()
    host.instructions = (ProjectInstruction("AGENTS.md", "保留中文备注"),)
    panel = AgentPanel(host, settings=settings(tmp_path))
    qtbot.addWidget(panel)

    class Provider:
        def __init__(self, config):
            pass

        def cancel(self):
            pass

        def complete(self, messages, tools, stop, emit):
            emit("项目检查完成")
            return {"role": "assistant", "content": "项目检查完成"}

    panel.provider_factory = Provider
    panel.input.setPlainText("只检查项目")
    panel.start()
    qtbot.waitUntil(lambda: not panel._busy)

    phases = [entry for entry in panel.chat.entries if entry["kind"] == "activity"]
    assert [entry["text"] for entry in phases] == ["任务规划", "执行"]
    assert all(entry["state"] == "done" for entry in phases)
    assert "项目指令：AGENTS.md" in phases[0]["detail"]
    assert "项目检查完成" in panel.chat.toPlainText()
    panel.shutdown()


def test_stream_batch_preserves_reading_selection_and_scroll(qtbot, tmp_path):
    panel = AgentPanel(Host(), settings=settings(tmp_path))
    qtbot.addWidget(panel)
    panel.resize(380, 640)
    panel.show()
    panel._append("\n".join(f"历史行{i}" for i in range(200)))
    cursor = panel.chat.textCursor()
    cursor.setPosition(10)
    cursor.setPosition(30, QTextCursor.MoveMode.KeepAnchor)
    panel.chat.setTextCursor(cursor)
    panel.chat.verticalScrollBar().setValue(0)
    selected = panel.chat.textCursor().selectedText()
    panel._queue = Queue()
    for _ in range(100):
        panel._queue.put(("text", "片段"))
    panel._poll()
    assert panel.chat.toPlainText().rstrip().endswith("片段" * 100)
    assert panel.chat.textCursor().selectedText() == selected
    assert panel.chat.verticalScrollBar().value() == 0
    panel.shutdown()


def test_chat_transcript_shows_activity_details_and_review_entry(qtbot):
    transcript = ChatTranscript()
    qtbot.addWidget(transcript)
    transcript.add_user("读取当前项目并增加输出")
    activity_key = transcript.activity("tool-1", "读取易代码 · 主.su", "done", "已读取 18 行易代码")
    assert "读取易代码" in transcript.toPlainText()
    assert "已读取 18 行" not in transcript.toPlainText()
    transcript._activate(QUrl("activity:" + activity_key))
    assert "已读取 18 行易代码" in transcript.toPlainText()

    requested = []
    transcript.review_requested.connect(requested.append)
    review_key = transcript.add_review("1 个文件待审阅", "校验通过 · 应用后可整批撤销")
    assert "审阅变更" in transcript.toPlainText()
    transcript._activate(QUrl("review:" + review_key))
    assert requested == [review_key]


def test_chat_transcript_renders_user_stream_and_details_as_safe_markdown(qtbot):
    transcript = ChatTranscript()
    qtbot.addWidget(transcript)
    transcript.add_user("## 修改目标\n\n- 增加 `输出` 函数\n- 保留原代码")
    transcript.append_reply("### 处理结果\n\n```易代码\n.子程序 输出\n```\n")
    activity_key = transcript.activity("diagnostics", "校验项目", "done", "- **错误**：0\n- 警告：1")
    transcript._activate(QUrl("activity:" + activity_key))

    html = transcript.document().toHtml().casefold()
    assert "修改目标" in transcript.toPlainText()
    assert "font-weight:600" in html or "font-weight: 600" in html
    assert "margin-left" in html  # 列表缩进已由 Markdown 转换为文档格式。
    assert "font-family" in html and ".子程序 输出" in transcript.toPlainText()
    assert "错误" in transcript.toPlainText()

    transcript.add_user("<script>危险内容</script> ![远程图](https://example.invalid/x.png)")
    html = transcript.document().toHtml().casefold()
    assert "<script>" not in html
    assert "example.invalid" not in html


def test_unsaved_project_sessions_migrate_when_project_is_saved(qtbot, tmp_path):
    class HostWithSave(Host):
        scope = ""

        def session_key(self):
            return self.scope

    host = HostWithSave()
    store = SessionStore(tmp_path / "sessions")
    panel = AgentPanel(host, settings=settings(tmp_path), session_store=store)
    qtbot.addWidget(panel)
    panel.input.setPlainText("未保存时的草稿")
    panel.new_session()
    panel.input.setPlainText("当前草稿")
    host.scope = "saved-project"
    panel._poll()
    restored = store.load(host.scope)
    assert {item.draft for item in restored} == {"未保存时的草稿", "当前草稿"}
    panel.shutdown()


def test_settings_override_env_in_current_process_and_persist_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("EIDE_AGENT_BASE_URL", "http://environment/v1")
    monkeypatch.setenv("EIDE_AGENT_MODEL", "environment-model")
    credentials = MemoryCredentialStore()
    config = settings(tmp_path, credentials)
    selected = ProviderConfig("http://localhost/v1", "selected", "private", False, 90, 32, 96_000)
    config.save(selected)
    assert config.load() == selected
    restarted = AgentSettings(QSettings(str(tmp_path / "agent.ini"), QSettings.Format.IniFormat),
                              credential_store=credentials).load()
    assert restarted.base_url == "http://environment/v1"
    assert restarted.model == "environment-model"
    assert (restarted.timeout, restarted.max_rounds, restarted.context_limit) == (90, 32, 96_000)
    assert restarted.api_key == "private"  # 未设置环境变量时从 Agent 设置恢复密钥。


def test_model_selection_remembers_manual_value_and_reports_environment_lock(tmp_path, monkeypatch):
    credentials = MemoryCredentialStore()
    config = settings(tmp_path, credentials)
    assert config.set_model("manual-model")
    assert config.load().model == "manual-model"
    assert config.models()[0] == "manual-model"

    monkeypatch.setenv("EIDE_AGENT_MODEL", "environment-model")
    restarted = AgentSettings(QSettings(str(tmp_path / "agent.ini"), QSettings.Format.IniFormat),
                              credential_store=credentials)
    assert restarted.model_locked
    assert not restarted.set_model("ignored-model")
    assert restarted.load().model == "environment-model"
    assert "ignored-model" not in restarted.models()


@pytest.mark.parametrize("change_endpoint", [False, True])
def test_model_discovery_background_result_and_stale_settings(qtbot, tmp_path, change_endpoint):
    dialog = AgentSettingsDialog(settings(tmp_path))
    qtbot.addWidget(dialog)
    release = Event()
    finished = Event()

    class Provider:
        def __init__(self, config):
            pass

        def list_models(self, stop):
            release.wait(2)
            finished.set()
            return ["model-a", "model-b"]

        def cancel(self):
            release.set()

    dialog.provider_factory = Provider
    dialog._discover()
    assert not dialog.discover_button.isEnabled()
    if change_endpoint:
        dialog.endpoint.setText("http://new-service/v1")
    release.set()
    qtbot.waitUntil(lambda: dialog.discover_button.isEnabled())
    assert finished.is_set()
    if change_endpoint:
        assert "重新获取" in dialog.error.text()
        assert dialog.model.count() == 0
    else:
        assert dialog.model.count() == 2
        assert dialog.model.currentText() == "test"
        assert "连接成功" in dialog.error.text()
    dialog.reject()
    assert not dialog._timer.isActive()


def test_settings_dialog_applies_protocol_capabilities(qtbot, tmp_path):
    class Adapter:
        protocol = "limited"
        display_name = "受限互联网协议"
        capabilities = ProviderCapabilities(
            tool_calls=True,
            streaming_text=True,
            streaming_tool_calls=False,
            model_discovery=False,
        )

        def create(self, _config):
            raise AssertionError("设置控件能力刷新不应创建客户端")

    config = settings(tmp_path)
    config.save(ProviderConfig("https://example.com/v1", "model", "secret", protocol="limited"))
    dialog = AgentSettingsDialog(config, provider_registry=ProviderRegistry((Adapter(),)))
    qtbot.addWidget(dialog)

    assert dialog.protocol.currentData() == "limited"
    assert not dialog.stream.isEnabled()
    assert not dialog.stream.isChecked()
    assert "流式工具调用" in dialog.stream.toolTip()
    assert not dialog.discover_button.isEnabled()
    assert "手动填写" in dialog.discover_button.toolTip()
    dialog._discover()
    assert dialog._provider is None
    assert "不支持获取模型列表" in dialog.error.text()


def test_panel_creates_selected_protocol_through_registry(qtbot, tmp_path):
    created = []

    class Adapter:
        protocol = "vendor_native"
        display_name = "厂商原生协议"
        capabilities = ProviderCapabilities()

        def create(self, config):
            created.append(config)
            return object()

    config = settings(tmp_path)
    selected = ProviderConfig("https://example.com/native/messages", "model", "secret",
                              protocol="vendor_native")
    config.save(selected)
    panel = AgentPanel(Host(), settings=config, provider_registry=ProviderRegistry((Adapter(),)))
    qtbot.addWidget(panel)

    assert panel._make_provider(config.load()) is not None
    assert created == [selected]

