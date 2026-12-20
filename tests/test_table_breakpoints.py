"""表格模式断点从界面到调试服务的定向回归。"""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, Qt

from compiler.build_manager import BuildManager
from debug.breakpoints import Breakpoint
from debug.source_map import SourceMap, SourceMapEntry
from model.ast import Statement, Subroutine
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from services.build_service import BuildService
from services.debug_service import DebugLocation, DebugService
from state.document import ProjectDocument
from ui.main_window import MainWindow


@pytest.fixture
def breakpoint_window(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.subroutines = [
        Subroutine(name="函数一", statements=[Statement(text="输出调试文本 (1)")]),
        Subroutine(name="函数二", statements=[Statement(text="输出调试文本 (1)")]),
    ]
    window.document = document
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.resize(1000, 700)
    window.show()
    qtbot.waitExposed(window)
    yield window
    for index in range(window.code_tabs.count()):
        page = window.code_tabs.widget(index)
        if hasattr(page, "shutdown"):
            page.shutdown()


def test_shared_table_gutter_click_binds_target_statement(breakpoint_window, qtbot):
    """共享行号栏点击必须绑定目标函数的语句，而不是相同文本的首项。"""
    window = breakpoint_window
    page = window.current_page()
    routine = window.document.program.assemblies[0].subroutines[1]
    block = page.structured.blocks[routine.id]
    area = page.structured.shared_line_number_area
    page.structured.ensureWidgetVisible(block.body)
    qtbot.wait(1)

    origin = area.body_viewport_origin(block.body)
    text_block = block.body.firstVisibleBlock()
    top = block.body.blockBoundingGeometry(text_block).translated(block.body.contentOffset()).top()
    point = QPoint(
        max(1, block.body.breakpoint_gutter_width() // 2),
        round(origin.y() + top + block.body.blockBoundingRect(text_block).height() / 2),
    )
    qtbot.mouseClick(area, Qt.MouseButton.LeftButton, pos=point)

    breakpoints = window.breakpoints.all()
    assert len(breakpoints) == 1
    assert breakpoints[0].statement_id == routine.statements[0].id
    assert block.body._breakpoint_lines


def test_inserting_body_line_shifts_next_function_mapping_without_rebuilding(breakpoint_window, qtbot, monkeypatch):
    window = breakpoint_window
    page = window.current_page()
    first, second = window.document.program.assemblies[0].subroutines
    earlier = page.structured.blocks[first.id].body
    later = page.structured.blocks[second.id].body
    statement_id = second.statements[0].id
    original_map = later.source_line_map
    original = original_map.statement_to_editor(statement_id)
    assert original is not None
    rebuild = Mock(wraps=later._rebuild_source_line_map)
    monkeypatch.setattr(later, "_rebuild_source_line_map", rebuild)

    earlier.setFocus()
    qtbot.keyClick(earlier, Qt.Key.Key_Return)

    shifted = later.source_line_map
    reference = shifted.statement_to_editor(statement_id)
    assert reference is not None
    assert reference.source_line == original.source_line + 1
    assert reference.physical_row == original.physical_row
    assert shifted.source_to_editor(page.code_file_id, reference.source_line) == reference
    assert shifted.editor_to_source(reference.physical_row) == reference
    assert original_map.statement_to_editor(statement_id) == original
    rebuild.assert_not_called()


def test_call_stack_uses_current_table_display_line(breakpoint_window):
    """调用栈位置应使用表格可见行号，而不是 `.su` 序列化物理行。"""
    window = breakpoint_window
    page = window.current_page()
    routine = window.document.program.assemblies[0].subroutines[1]
    statement = routine.statements[0]
    source_line = window.document.get_statement_line_ranges(page.code_file_id)[statement.id][0]
    block = page.structured.blocks[routine.id]
    ref = block.body.source_line_map.statement_to_editor(statement.id)
    assert ref is not None
    expected = block.body.display_line_number(ref.physical_row)

    source_name, display_line = window._debug_display_location(DebugLocation(
        page.code_file_id,
        source_line,
        "generated.cpp",
        20,
        statement.id,
    ))

    assert source_name == window.document.program.find_code_file(page.code_file_id).relative_path
    assert display_line == expected
    assert display_line != source_line


def test_source_map_prefers_statement_identity_for_table_breakpoint():
    source_map = SourceMap([
        SourceMapEntry("generated.cpp", 20, "file", 7, "first"),
        SourceMapEntry("generated.cpp", 30, "file", 12, "second"),
    ])

    assert source_map.generated_for_breakpoint("file", 7, "second") == [
        source_map.entries[1],
    ]
    assert source_map.generated_for_breakpoint("file", 7, "missing") == [
        source_map.entries[0],
    ]
    assert source_map.generated_for_breakpoint("file", 7) == [source_map.entries[0]]


def test_breakpoint_normalization_only_reads_referenced_files(monkeypatch):
    document = ProjectDocument(create_project("console", name="SplitSources"))
    code = next(item for item in document.program.code_files if item.file_kind == "code")
    node, (line, _) = next(iter(document.get_statement_line_ranges(code.id).items()))
    ranges = Mock(wraps=document.serializer.statement_line_ranges)
    monkeypatch.setattr(document.serializer, "statement_line_ranges", ranges)
    document.set_debug_breakpoints([{"file_id": code.id, "line": line, "statement_id": node}])
    assert [call.args[1] for call in ranges.call_args_list] == [code.id]


def test_declaration_files_do_not_override_code_file_statement_locations():
    """拆分声明文件复用程序集时，不得覆盖可执行代码的断点来源。"""
    program = create_project("console", name="SplitSources")
    document = ProjectDocument(program)
    code_file = next(item for item in program.code_files if item.file_kind == "code")
    globals_file = next(item for item in program.code_files if item.file_kind == "globals")
    types_file = next(item for item in program.code_files if item.file_kind == "types")

    code_ranges = document.get_statement_line_ranges(code_file.id)
    assert code_ranges
    assert document.get_statement_line_ranges(globals_file.id) == {}
    assert document.get_statement_line_ranges(types_file.id) == {}

    source_positions = {
        statement_id: (code_file.id, start)
        for statement_id, (start, _end) in code_ranges.items()
    }
    generated_project = BuildManager().generator.generate(program)
    source_map = SourceMap.from_generated(generated_project.files, source_positions)
    statement_id, (line, _end) = next(iter(code_ranges.items()))
    assert source_map.generated_for_breakpoint(code_file.id, line, statement_id)


def test_debug_target_uses_statement_id_and_reports_unmapped_breakpoint(
    tmp_path: Path,
    monkeypatch,
):
    build_service = Mock()
    build_service.launch_executable.return_value = str(tmp_path / "demo.exe")
    service = DebugService(build_service)
    source_map = SourceMap([
        SourceMapEntry("generated.cpp", 42, "file", 18, "target-statement"),
    ])
    breakpoints = [
        Breakpoint("file", 999, "target-statement"),
        Breakpoint("file", 1000, "missing-statement"),
    ]
    monkeypatch.setattr(
        "services.debug_service.resolve_executable",
        lambda *_args, **_kwargs: "gdb.exe",
    )

    target = service.prepare_target(
        ProjectDocument.create_default().program,
        tmp_path,
        BuildConfiguration(auto_toolchain=False),
        breakpoints,
        {},
        source_map=source_map,
    )

    assert target.breakpoints == [("generated.cpp", 42)]
    assert service.breakpoint_errors == [
        ("file", 1000, "未找到对应的可执行代码"),
    ]
    session = Mock()
    session._breakpoint_numbers = {("generated.cpp", 42): "7"}
    service.session_factory = lambda _: session
    service.start(target)
    assert service.breakpoint_numbers == {("file", 999): "7"}
    service.remove_breakpoint("file", 999)
    session.remove_breakpoint.assert_called_once_with("7")
    service.stop()


def test_runtime_breakpoint_uses_statement_identity(tmp_path: Path):
    session = Mock()
    session.add_breakpoint.return_value = "7"
    service = DebugService(Mock())
    service.session = session
    service.source_map = SourceMap([
        SourceMapEntry("generated.cpp", 42, "file", 18, "target-statement"),
    ])
    service._output_root = tmp_path

    number = service.add_breakpoint("file", 999, "target-statement")

    assert number == "7"
    session.add_breakpoint.assert_called_once_with("generated.cpp", 42)
    assert service.breakpoint_numbers == {("file", 999): "7"}

    with pytest.raises(ValueError, match="未找到对应的可执行代码"):
        service.add_breakpoint("file", 999, "missing-statement")


def test_table_breakpoint_with_moved_line_reaches_real_lldb(tmp_path: Path, llvm_tools):
    """表格行移动后仍按语句 ID 安装断点，并由随附 LLDB 实际命中。"""
    configuration, _ = llvm_tools
    configuration.working_directory = "."
    program = create_project("console", name="TableBreakpoint")
    routine = program.assemblies[0].subroutines[0]
    routine.statements = [
        Statement(text='输出调试文本 ("第一行")'),
        Statement(text='输出调试文本 ("目标行")'),
    ]
    code_file = program.code_files[0]
    statement = routine.statements[1]
    ranges = ProjectDocument(program).get_statement_line_ranges(code_file.id)
    source_positions = {
        statement_id: (code_file.id, start)
        for statement_id, (start, _end) in ranges.items()
    }
    manager = BuildManager()
    result = manager.build(program, tmp_path, configuration, operation="debug")
    assert result.success, result.output
    assert result.generated_project is not None

    service = DebugService(BuildService(manager))
    target = service.prepare_target(
        program,
        tmp_path,
        configuration,
        [Breakpoint(code_file.id, 999, statement.id)],
        source_positions,
        generated_project=result.generated_project,
        debug_build=True,
    )
    assert len(target.breakpoints) == 1

    service.start(target)
    try:
        assert service.loaded_breakpoint_count == 1
        deadline = time.monotonic() + 10
        stopped = False
        observations = []
        while time.monotonic() < deadline:
            events = service.poll_events()
            observations.extend(events)
            if any(event.kind == "stopped" and event.payload.get("reason") in {"breakpoint-hit", "breakpoint-or-step"}
                   and Path(event.payload.get("fullname", "")).name == Path(target.breakpoints[0][0]).name
                   and event.payload.get("line") == str(target.breakpoints[0][1])
                   for event in events):
                stopped = True
                break
            if any(event.kind == "exited" for event in events):
                break
            time.sleep(0.02)
        assert stopped, (target.breakpoints, observations)
    finally:
        service.stop()
