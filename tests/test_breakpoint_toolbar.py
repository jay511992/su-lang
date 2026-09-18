from types import SimpleNamespace

import pytest

from debug.session import DebugState
from model.project_templates import create_project
from state.document import ProjectDocument
from ui.code_page import CodePage
from ui.debug_mixin import DebugMixin


@pytest.mark.ui
def test_debug_toolbar_contains_breakpoint_commands_and_updates_state(qtbot):
    """断点命令应显示在调试工具栏，并随项目断点状态更新。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "断点工具栏测试"))
    window._activate_project_document(document)

    toolbar_actions = window.debug_toolbar.actions()
    assert window.breakpoint_action in toolbar_actions
    assert window.remove_breakpoints_action in toolbar_actions
    assert window.show_breakpoints_action in toolbar_actions
    assert window.breakpoint_action.icon().cacheKey() != window.remove_breakpoints_action.icon().cacheKey()
    assert window.remove_breakpoints_action.isEnabled() is False
    assert window.show_breakpoints_action.isEnabled() is True

    code_file = document.program.code_files[0]
    first_line = next(iter(document.get_statement_line_ranges(code_file.id).values()))[0]
    window._on_breakpoint_requested(code_file.id, first_line)

    assert window.remove_breakpoints_action.isEnabled() is True
    window.remove_all_breakpoints()
    assert window.breakpoints.all() == []
    assert window.remove_breakpoints_action.isEnabled() is False
    document.dirty = False


@pytest.mark.ui
def test_table_breakpoint_command_maps_body_cursor_to_file_line(qtbot):
    """表格模式按 F9 时应把正文局部行号转换为易源码文件行号。"""
    document = ProjectDocument(create_project("console", "表格断点测试"))
    routine = next(document.program.all_subroutines())
    page = CodePage(document, routine.id)
    qtbot.addWidget(page)
    requested: list[tuple[str, int]] = []
    page.breakpoint_requested.connect(lambda file_id, line: requested.append((file_id, line)))

    page.request_current_breakpoint()

    code_file = document.program.code_files[0]
    expected_line = document.get_statement_line_ranges(code_file.id)[routine.statements[0].id][0]
    assert requested == [(code_file.id, expected_line)]


def test_runtime_breakpoint_removal_keeps_service_mapping_until_delete():
    """删除暂停会话断点时，应让调试服务取得原断点编号并执行删除。"""
    removed: list[tuple[str, int]] = []
    host = DebugMixin()
    host.debug_session = SimpleNamespace(state=DebugState.STOPPED)
    host.debug_service = SimpleNamespace(
        remove_breakpoint=lambda file_id, line: removed.append((file_id, line)),
    )
    host._gdb_breakpoint_numbers = {("file_1", 8): "3"}
    host.output_message = lambda _message: None

    host._sync_runtime_breakpoint("file_1", 8, False)

    assert removed == [("file_1", 8)]


@pytest.mark.ui
def test_debug_toolbar_shows_continue_and_step_commands_when_stopped(qtbot):
    """断点命中后应显示并启用继续、单步和跳出命令。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "调试控制测试"))
    window._activate_project_document(document)
    session = SimpleNamespace(state=DebugState.STOPPED)
    window.debug_session = session
    window.debug_service.session = session
    window._process_kind = "debug"

    toolbar_actions = window.debug_toolbar.actions()
    for action in (
        window.continue_debug_action,
        window.break_debug_action,
        window.step_over_action,
        window.step_into_action,
        window.step_out_action,
    ):
        assert action in toolbar_actions

    window._update_debug_actions()
    assert window.continue_debug_action.isEnabled() is True
    assert window.break_debug_action.isEnabled() is False
    assert window.step_over_action.isEnabled() is True
    assert window.step_into_action.isEnabled() is True
    assert window.step_out_action.isEnabled() is True
    assert window.restart_debug_action.isEnabled() is True

    def continue_execution():
        session.state = DebugState.RUNNING

    window.debug_service.continue_execution = continue_execution
    window.continue_debug()

    assert window.continue_debug_action.isEnabled() is False
    assert window.break_debug_action.isEnabled() is True
    assert window.step_over_action.isEnabled() is False

    window.debug_service.session = None
    window.debug_session = None
    window._process_kind = ""
    document.dirty = False
