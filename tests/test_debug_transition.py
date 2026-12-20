"""调试启停不阻塞界面，取消后禁止发布迟到的会话。"""

from subprocess import TimeoutExpired
from threading import Event, get_ident
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMessageBox

from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugState, MiDebuggerSession
from debug.source_map import SourceMap
from services.debug_service import DebugService, DebugTarget
from state.document import ProjectDocument
from ui.main_window import MainWindow


def _target(root):
    return DebugTarget("demo.exe", "gdb.exe", [], root, {}, SourceMap(), [])


@pytest.fixture
def debug_window(qtbot, monkeypatch, tmp_path):
    window = MainWindow()
    qtbot.addWidget(window, before_close_func=lambda widget: widget._close_debug_session())
    window.document = ProjectDocument.create_default()
    window.autosave_timer.stop()
    window._pending_debug_configuration = window.build_configuration
    monkeypatch.setattr(window, "_ensure_managed_tool_directory", lambda *a, **kw: True)
    monkeypatch.setattr(window.debug_service, "prepare_target", Mock(return_value=_target(tmp_path)))
    session = Mock(state=DebugState.RUNNING, _breakpoint_numbers={}, _breakpoint_errors=[])
    session.poll_events.return_value = []
    window.debug_service.session_factory = lambda _: session
    return window, session


@pytest.mark.parametrize("operation", ["start", "restart", "close"])
def test_ui_keeps_processing_while_native_command_waits(debug_window, qtbot, operation):
    window, session = debug_window
    started, release, tick = Event(), Event(), Event()
    threads = []

    def blocked(*args):
        threads.append(get_ident())
        started.set()
        assert release.wait(4)

    getattr(session, operation).side_effect = blocked
    if operation != "start":
        window.debug_session = window.debug_service.session = session
        window._process_kind = "debug"
    try:
        {"start": window._start_debug_session, "restart": window.restart_debug,
         "close": window.stop_project}[operation]()
        assert started.wait(2) and threads[0] != get_ident()
        QTimer.singleShot(0, tick.set)
        qtbot.waitUntil(tick.is_set)
        assert not window.run_action.isEnabled() and not window.restart_debug_action.isEnabled()
        assert not window.open_action.isEnabled()
        window._poll_debug_events()
        session.poll_events.assert_not_called()
    finally:
        release.set()
    qtbot.waitUntil(lambda: window.debug_service.transition is None)
    if operation == "close":
        assert window.debug_session is None and not window.debug_poll_timer.isActive()
    else:
        assert window.debug_session is session and window.debug_poll_timer.isActive()


def test_stop_before_queued_build_completion_prevents_launch(debug_window):
    window, session = debug_window
    window._start_debug_after_build = True
    window.stop_project()
    window._on_build_worker_finished()
    window._start_debug_session()
    assert window.debug_service.transition is None
    session.start.assert_not_called()


def test_stop_during_preparation_skips_process_creation(tmp_path):
    factory = Mock()
    service = DebugService(Mock(), session_factory=factory)
    started, release = Event(), Event()

    def prepare():
        started.set()
        assert release.wait(4)
        return _target(tmp_path)

    service.request_start(prepare)
    assert started.wait(2)
    service.request_stop()
    release.set()
    assert service.transition.done.wait(2)
    assert service.take_transition().cancelled.is_set()
    factory.assert_not_called()


def test_stop_after_native_start_before_publish_closes_once(debug_window, qtbot):
    window, session = debug_window
    window._start_debug_session()
    assert window.debug_service.transition.done.wait(2)
    window.stop_project()
    qtbot.waitUntil(lambda: window.debug_service.transition is None)
    session.close.assert_called_once()
    assert window.debug_session is None and window.debug_service.session is None
    assert "调试目标已启动" not in window.output.toPlainText()


def test_failed_start_is_reported_and_allows_retry(debug_window, qtbot, monkeypatch):
    window, session = debug_window
    report = Mock()
    monkeypatch.setattr(window, "_report_execution_error", report)
    session.start.side_effect = ValueError("启动失败")
    window._start_debug_session()
    qtbot.waitUntil(lambda: window.debug_service.transition is None)
    report.assert_called_once()
    session.close.assert_called_once()
    assert window.run_action.isEnabled() and window.debug_session is None


def test_close_window_waits_for_cleanup_without_second_question(debug_window, qtbot, monkeypatch):
    window, session = debug_window
    window.show()
    window.debug_session = window.debug_service.session = session
    question = Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    release = Event()
    session.close.side_effect = lambda: release.wait(4)
    try:
        assert not window.close() and window.isVisible()
        assert window._close_after_debug
    finally:
        release.set()
    qtbot.waitUntil(lambda: not window.isVisible())
    question.assert_called_once()
    session.close.assert_called_once()


@pytest.mark.parametrize("backend", [MiDebuggerSession, CdbDebuggerSession])
def test_close_timeout_retains_process_for_retry(backend):
    service = DebugService(Mock())
    session = service.session = backend()
    process = session.process = Mock(pid=0)
    process.wait.side_effect = [TimeoutExpired("debug", 1), TimeoutExpired("debug", 1), 0]
    process.poll.return_value = None
    service.request_stop()
    assert service.transition.done.wait(2)
    assert "重新停止" in service.take_transition().error
    assert service.session is session and session.process is process
    service.request_stop()
    assert service.transition.done.wait(2)
    assert not service.take_transition().error
    assert service.session is None


def test_failed_start_and_cleanup_keeps_session_for_retry(debug_window, qtbot, monkeypatch):
    window, session = debug_window
    monkeypatch.setattr(window, "_report_execution_error", Mock())
    session.start.side_effect = ValueError("启动异常")
    session.close.side_effect = [ValueError("仍在运行"), None]
    window._start_debug_session()
    qtbot.waitUntil(lambda: window.debug_service.transition is None)
    assert window.debug_session is session and window.stop_action.isEnabled()
    window.stop_project()
    qtbot.waitUntil(lambda: window.debug_service.transition is None)
    assert window.debug_session is None
    assert session.close.call_count == 2


def test_cancel_wakes_restart_command():
    service = DebugService(Mock())
    session = service.session = MiDebuggerSession()
    session.state = DebugState.STOPPED
    process = session.process = Mock(pid=0)
    started = Event()
    process.stdin.flush.side_effect = started.set
    service.request_restart()
    assert started.wait(2)
    service.request_stop()
    assert service.transition.done.wait(1)
    assert service.take_transition() is None
    assert service.transition.done.wait(1)
    assert service.take_transition().action == "停止"
    assert service.session is None
