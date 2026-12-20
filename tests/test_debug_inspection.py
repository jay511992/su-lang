"""暂停帧查询不得占用界面线程或串入下一次会话。"""

from threading import Event, get_ident
from unittest.mock import Mock

import pytest

from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugEvent, DebugState, MiDebuggerSession
from debug.source_map import SourceMap, SourceMapEntry
from services.debug_service import DebugService
from state.document import ProjectDocument
from ui.main_window import MainWindow


@pytest.fixture
def paused_window(qtbot, tmp_path):
    window = MainWindow()
    qtbot.addWidget(window, before_close_func=lambda widget: widget._close_debug_session())
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    window.document.save(tmp_path / "demo.suproj")
    window.current_file = window.document.path
    session = window.debug_session = window.debug_service.session = Mock(state=DebugState.STOPPED)
    session.poll_events.return_value = []
    window.debug_service._output_root = tmp_path
    file_id = window.document.program.code_files[0].id
    ranges = window.document.get_statement_line_ranges(file_id)
    window.debug_service.source_map = SourceMap([
        SourceMapEntry("test.cpp", 20 + i, file_id, line, node)
        for i, (node, (line, _)) in enumerate(ranges.items())
    ])
    return window, session, [(file_id, line) for line, _ in ranges.values()]


def test_breakpoint_waits_for_confirmation_without_blocking(paused_window, qtbot):
    window, session, keys = paused_window
    started, release = Event(), Event()
    threads = []

    def add(path, line):
        threads.append(get_ident())
        started.set()
        assert release.wait(3)
        return "0"

    session.add_breakpoint.side_effect = add
    try:
        window._on_breakpoint_requested(*keys[0])
        assert started.wait(2) and threads[0] != get_ident()
        assert not window.document.get_debug_breakpoints()
        assert window.stop_action.isEnabled() and not window.continue_debug_action.isEnabled()
        window._poll_debug_events()
        session.poll_events.assert_not_called()
    finally:
        release.set()
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    session.add_breakpoint.assert_called_once_with("test.cpp", 20)
    assert window.debug_service.breakpoint_numbers == {keys[0]: "0"}
    assert window.breakpoints.get(*keys[0])
    window._on_breakpoint_requested(*keys[0])
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    session.remove_breakpoint.assert_called_once_with("0")
    assert not window.document.get_debug_breakpoints()
    assert not window.debug_service.breakpoint_numbers


def test_failed_add_or_stopped_session_does_not_publish_breakpoint(paused_window, qtbot):
    window, session, keys = paused_window
    session.add_breakpoint.side_effect = [ValueError("无可执行代码"), "1"]
    window._on_breakpoint_requested(*keys[0])
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    assert not window.document.get_debug_breakpoints() and not window.document.history.past
    window._on_breakpoint_requested(*keys[0])
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._close_debug_session()
    assert not window.debug_service.breakpoint_numbers
    assert not window.breakpoints.all()


def test_partial_breakpoint_removal_preserves_failed_entry(paused_window, qtbot):
    window, session, keys = paused_window
    session.add_breakpoint.side_effect = ["1", "2"]
    for key in keys[:2]:
        window._on_breakpoint_requested(*key)
        qtbot.waitUntil(window.debug_service._inspection.done.is_set)
        window._poll_debug_events()
    session.remove_breakpoint.side_effect = [None, TimeoutError("超时")]
    window.remove_all_breakpoints()
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    assert window.debug_service.breakpoint_numbers == {keys[1]: "2"}
    assert window.breakpoints.get(*keys[1]) and not window.breakpoints.get(*keys[0])
    assert window.document.get_debug_breakpoints() == window.breakpoints.to_list()
    assert "未完成" in window.statusBar().currentMessage()


@pytest.mark.parametrize("write", [False, True])
def test_expression_commands_do_not_block_ui_or_replace_stack(qtbot, monkeypatch, write):
    from PySide6.QtCore import QTimer

    window = MainWindow()
    qtbot.addWidget(window)
    session = Mock(state=DebugState.STOPPED)
    window.debug_session = window.debug_service.session = session
    session.poll_events.return_value = []
    session.list_variables.return_value = [("x", "42")]
    window.output_panel.call_stack.setRowCount(1)
    monkeypatch.setattr("ui.debug_mixin.QInputDialog.getText", Mock(side_effect=[(" x ", True), ("42", True)]))
    started, release, tick = Event(), Event(), Event()
    threads, rows = [], []

    def command(*args):
        threads.append(get_ident())
        started.set()
        assert release.wait(3)
        return "42"

    session.evaluate.side_effect = session.set_value.side_effect = command
    monkeypatch.setattr(window.output_panel, "set_variable_rows", lambda data: rows.append((get_ident(), data)))
    try:
        if write:
            window.set_debug_value()
        else:
            window.evaluate_debug_expression()
        request = window.debug_service._inspection
        assert started.wait(2) and threads[0] != get_ident()
        QTimer.singleShot(0, tick.set)
        qtbot.waitUntil(tick.is_set)
        assert window.stop_action.isEnabled() and not window.continue_debug_action.isEnabled()
        with pytest.raises(ValueError, match="暂停帧"):
            window.debug_service.inspect_expression("y")
        window._poll_debug_events()
        session.poll_events.assert_not_called()
    finally:
        release.set()
    qtbot.waitUntil(request.done.is_set)
    window._poll_debug_events()
    assert rows == [(get_ident(), [("x", "42", "局部变量" if write else "当前暂停帧")])]
    assert window.output_panel.call_stack.rowCount() == 1
    assert window.continue_debug_action.isEnabled()
    if write:
        session.set_value.assert_called_once_with("x", "42")
        session.list_variables.assert_called_once()
    else:
        session.evaluate.assert_called_once_with("x")
        session.list_variables.assert_not_called()
    window._close_debug_session()


def test_pause_waits_for_actual_stop_event_without_blocking(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    session = window.debug_session = window.debug_service.session = MiDebuggerSession()
    session.state = DebugState.RUNNING
    process = session.process = Mock(pid=0)
    process.poll.return_value = None
    started, release = Event(), Event()

    def flush():
        started.set()
        assert release.wait(3)

    process.stdin.flush.side_effect = flush
    try:
        window.break_debug()
        assert started.wait(2)
        assert not window.break_debug_action.isEnabled()
    finally:
        release.set()
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    assert session.state == DebugState.RUNNING
    assert not window.continue_debug_action.isEnabled()
    session._events.put('*stopped,reason="signal-received"')
    window._poll_debug_events()
    assert session.state == DebugState.STOPPED and window.debug_service.inspecting
    window._close_debug_session()


def test_failed_assignment_does_not_report_success(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    session = Mock(state=DebugState.STOPPED)
    window.debug_session = window.debug_service.session = session
    session.poll_events.return_value = []
    session.set_value.side_effect = TimeoutError("响应超时")
    report = Mock()
    monkeypatch.setattr(window, "_report_execution_error", report)
    monkeypatch.setattr(window, "output_message", Mock())
    window.debug_service.inspect_expression("x", "17")
    qtbot.waitUntil(window.debug_service._inspection.done.is_set)
    window._poll_debug_events()
    report.assert_called_once_with("修改失败：响应超时")
    window.output_message.assert_not_called()
    session.list_variables.assert_not_called()
    window._close_debug_session()


def test_stop_during_write_does_not_refresh_closed_session():
    service = DebugService(Mock())
    session = service.session = Mock(state=DebugState.STOPPED)
    started, release = Event(), Event()

    def write(*args):
        started.set()
        assert release.wait(3)

    session.set_value.side_effect = write
    service.inspect_expression("x", "37")
    request = service._inspection
    assert started.wait(2)
    service.stop()
    service.session = Mock(state=DebugState.STOPPED)
    release.set()
    assert request.done.wait(2)
    session.list_variables.assert_not_called()
    assert service.take_inspection() is None


@pytest.mark.parametrize("backend", [CdbDebuggerSession, MiDebuggerSession])
@pytest.mark.parametrize("close", [True, False])
def test_native_query_wakes_on_close_or_output_eof(backend, close):
    service = DebugService(Mock())
    session = service.session = backend()
    session.state = DebugState.STOPPED
    process = session.process = Mock(pid=0)
    process.stdout = []
    started = Event()
    process.stdin.flush.side_effect = started.set
    service.inspect_expression("x")
    request = service._inspection
    assert started.wait(2)
    if close:
        process.stdout = None
        service.stop()
    else:
        session._read_output(process, session._events)
    assert request.done.wait(1)
    assert "输出已关闭" in request.command_error
    if not close:
        assert service.take_inspection() is request
        process.stdout = None
        service.stop()


@pytest.mark.parametrize("backend", [CdbDebuggerSession, MiDebuggerSession])
def test_exit_waits_for_last_output_batch(backend):
    session = backend()
    session.process = Mock(returncode=0)
    session.process.poll.return_value = 0
    session.state = DebugState.RUNNING
    for i in range(513):
        session._events.put(f"[调试输出] {i}")
    first = session.poll_events()
    assert len(first) == 512 and all(event.kind == "output" for event in first)
    session._events.finish()
    last = session.poll_events()
    assert [event.kind for event in last] == ["output", "exited"]
    assert last[0].payload["text"] == "[调试输出] 512"
    assert not session.poll_events()


def test_cdb_expression_error_drains_marker_and_preserves_output(monkeypatch):
    session = CdbDebuggerSession()
    session.state = DebugState.STOPPED
    monkeypatch.setattr(session, "_write", Mock())
    for line in ["[调试输出] 保留", "Syntax error at '<EOL>'", "0:000> __SULANG_CDB_COMMAND_1__",
                 "0:000> int 0n42", "0:000> __SULANG_CDB_COMMAND_2__"]:
        session._events.put(line)
    with pytest.raises(ValueError, match="Syntax error"):
        session.evaluate("x +")
    assert session.evaluate("x") == "int 0n42"
    assert session.poll_events() == [DebugEvent("output", {"text": "[调试输出] 保留"})]


def test_stopped_queries_return_to_ui_without_blocking(qtbot, monkeypatch):
    window = MainWindow()
    qtbot.addWidget(window)
    session = Mock(state=DebugState.STOPPED)
    window.debug_session = window.debug_service.session = session
    session.poll_events.return_value = []
    started, release = Event(), Event()
    threads = []

    def variables():
        threads.append(get_ident())
        started.set()
        assert release.wait(3)
        return [("x", "42")]

    session.list_variables.side_effect = variables
    session.list_frames.return_value = [{"func": "main", "level": "0"}]
    calls = []
    monkeypatch.setattr(window.output_panel, "set_variable_rows", lambda rows: calls.append((get_ident(), rows)))
    try:
        window._handle_debug_event(DebugEvent("stopped", {}))
        assert started.wait(2) and threads[0] != get_ident()
        window._poll_debug_events()
        session.poll_events.assert_not_called()
        with pytest.raises(ValueError, match="暂停帧"):
            window.debug_service.step_into()
    finally:
        release.set()
    qtbot.waitUntil(lambda: window.debug_service._inspection.done.is_set())
    window._poll_debug_events()
    assert calls[-1] == (get_ident(), [("x", "42", "局部变量")])
    assert window.output_panel.call_stack.rowCount() == 1
    window._close_debug_session()


def test_stop_drops_old_result_and_cancels_remaining_query():
    service = DebugService(Mock())
    old = service.session = Mock(state=DebugState.STOPPED)
    release = Event()
    old.list_variables.side_effect = lambda: release.wait(3) and []
    service.inspect_stop()
    request = service._inspection
    service.stop()
    service.session = Mock(state=DebugState.STOPPED)
    release.set()
    assert request.done.wait(2)
    old.list_frames.assert_not_called()
    assert service.take_inspection() is None


def test_cdb_command_echo_cannot_finish_query(monkeypatch):
    session = CdbDebuggerSession()
    session.state = DebugState.STOPPED
    monkeypatch.setattr(session, "_write", Mock())
    session._events.put("0:000> dv /t; .echo __SULANG_CDB_COMMAND_1__")
    session._events.put("int x = 0n42")
    session._events.put("__SULANG_CDB_COMMAND_1__")
    assert session.list_variables() == [("x", "0n42")]


def test_cdb_unrelated_output_does_not_extend_deadline(monkeypatch):
    session = CdbDebuggerSession()
    session.state = DebugState.STOPPED
    monkeypatch.setattr(session, "_write", Mock())
    monkeypatch.setattr("debug.cdb_session.monotonic", Mock(side_effect=[0, 1, 11]))
    session._events.put("无关输出")
    session._events.put("__SULANG_CDB_COMMAND_1__")
    with pytest.raises(TimeoutError):
        session.list_frames()


@pytest.mark.parametrize("backend", [MiDebuggerSession, CdbDebuggerSession])
def test_output_flood_preserves_protocol_and_latest_lines(backend):
    session = backend()
    session.process = Mock()
    session.process.poll.return_value = None
    session.state = DebugState.STOPPED
    for i in range(15000):
        session._events.put(f"[调试输出] {i}")
        if i == 120:
            session._events.put("1^done" if backend is MiDebuggerSession else "__SULANG_CDB_COMMAND_1__")
    session._events.put("[调试输出] " + "甲" * 1100000)
    session._command("test")
    session._events.finish()
    events = []
    while not session._events.drained:
        batch = session.poll_events()
        assert len(batch) <= 512
        events.extend(batch)
    assert "省略" in events[0].payload["text"]
    assert len(events) == 4097
    assert events[-1].payload["text"] == "[调试输出] 14999"


@pytest.mark.parametrize("reply", ['nr_rows="0",body=[]', 'nr_rows="1",body=[]'])
def test_mi_delete_timeout_requires_complete_table(monkeypatch, reply):
    session = MiDebuggerSession()
    session._breakpoint_numbers[("a", 2)] = "3"
    monkeypatch.setattr(session, "_command", Mock(side_effect=[TimeoutError, [f"2^done,BreakpointTable={{{reply}}}"]]))
    if reply.startswith('nr_rows="1"'):
        with pytest.raises(TimeoutError):
            session.remove_breakpoint("3")
        assert session._breakpoint_numbers
    else:
        session.remove_breakpoint("3")
        assert not session._breakpoint_numbers


def test_mi_late_insertion_requires_own_token_and_active_number(monkeypatch):
    session = MiDebuggerSession()
    session.process = Mock()
    session._events.put('1^done,bkpt={number="7"}')
    session._events.put('2^done,BreakpointTable={nr_rows="1",body=[bkpt={number="7",enabled="y"}]}')
    monkeypatch.setattr("debug.session.monotonic", Mock(side_effect=[1, 12, 13, 14, 15]))
    assert session.add_breakpoint("a", 2) == "7"
    assert session.process.stdin.write.call_count == 2


def test_long_output_batches_stop_at_state_changes():
    from ui.debug_mixin import _batch_outputs

    stopped = DebugEvent("stopped")
    first, middle, last = _batch_outputs([
        DebugEvent("output", {"text": "甲" * 5000}),
        DebugEvent("output", {"text": "[调试输出] 下一行"}),
        stopped,
        DebugEvent("output", {"text": "已恢复"}),
    ])
    assert "省略 904 个字符" in first.payload["text"]
    assert first.payload["text"].endswith("\n[调试输出] 下一行")
    assert middle is stopped and last.payload["text"] == "[程序输出] 已恢复"


def test_unknown_mi_insertion_does_not_claim_other_breakpoint(monkeypatch):
    session = MiDebuggerSession()
    reply = '2^done,BreakpointTable={nr_rows="1",body=[bkpt={number="7",enabled="y"}]}'
    monkeypatch.setattr(session, "_command", Mock(side_effect=[TimeoutError, [reply]]))
    with pytest.raises(TimeoutError):
        session.add_breakpoint("a", 2)
    assert not session._breakpoint_numbers


def test_cdb_missing_query_boundary_cannot_confirm_deletion(monkeypatch):
    session = CdbDebuggerSession()
    session._breakpoint_numbers[("a", 2)] = "7"
    monkeypatch.setattr(session, "_command", Mock(side_effect=[TimeoutError, []]))
    with pytest.raises(TimeoutError):
        session.remove_breakpoint("7")
    assert session._breakpoint_numbers == {("a", 2): "7"}


def test_mi_output_cannot_change_session_state():
    session = MiDebuggerSession()
    session._events.put('12@"*stopped,=thread-group-exited"')
    session._events.put('*running,thread-id="all"')
    assert [event.kind for event in session.poll_events()] == ["output", "running"]
    assert session.state == DebugState.RUNNING
