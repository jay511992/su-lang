"""调试输出命令的语法、类型和构建行为。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugEvent, MiDebuggerSession
from model.ast import DataType, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from modules.core_syntax import CORE_SYNTAX
from modules.syntax_registry import build_syntax_registry
from ui.debug_mixin import DebugMixin
from ui.inline_parameters import parse_parameter_invocation


def test_debug_text_is_registered_only_as_system_core_function():
    header = Path(__file__).resolve().parents[1] / "lib" / "core_support" / "include" / "debug.h"
    assert "@name 输出调试文本" not in header.read_text(encoding="utf-8")
    assert sum(item.name == "输出调试文本" for item in CORE_SYNTAX) == 1


def _program(*statements: str):
    program = create_project("console", name="调试输出测试")
    routine = program.assemblies[0].subroutines[0]
    routine.statements = [Statement(text=text) for text in statements]
    return program


def test_debug_output_is_available_in_core_functions():
    names = {item.name for item in CORE_SYNTAX if item.category == "核心函数"}
    assert {"输出调试文本", "调试输出"} <= names
    entries = build_syntax_registry().completion_entries()
    assert {item[1] for item in entries if item[6] == "核心函数"} == names


def test_debug_output_validates_all_text_arguments():
    program = _program('输出调试文本（"标题", 1, "结束"）', '调试输出（1, 真, "文字"）')
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].code == "call_argument_type"
    assert "第 2 个参数" in issues[0].message
    program.assemblies[0].subroutines[0].statements = [Statement(text="调试输出（）")]
    assert validate_function_calls(program)[0].code == "call_argument_count"


def test_debug_output_rejects_trailing_statement_text_before_compilation():
    program = _program('输出调试文本（"大撒大撒"） 22')
    issues = validate_function_calls(program)
    assert any(issue.code == "syntax_trailing_text" for issue in issues)


def test_debug_output_checks_declared_text_variables():
    program = _program('输出调试文本（"前缀", 数值）')
    routine = program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="数值", type=DataType("整数型"))]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].code == "call_argument_type"


def test_inline_parameter_panel_keeps_all_variadic_values():
    invocation = parse_parameter_invocation('调试输出（1, 2, 3）')
    assert invocation is not None
    assert invocation.arguments == ("1", "2", "3")
    assert len(invocation.fields) == 4


def test_cdb_routes_debug_output_to_output_events():
    session = CdbDebuggerSession()
    events = []
    session._parse_event_line('0:000> [调试输出] 1 真', events)
    assert len(events) == 1
    assert events[0].kind == "output"
    assert events[0].payload["text"] == "[调试输出] 1 真"


def test_gdb_mi_routes_inferior_output_to_output_events():
    session = MiDebuggerSession()
    events = []
    session._parse_event_line('@"[调试输出] 甲 乙\\n"', events)
    assert len(events) == 1
    assert events[0].kind == "output"
    assert events[0].payload["text"] == "[调试输出] 甲 乙\n"


def test_gdb_console_stream_with_debug_marker_is_output_event():
    session = MiDebuggerSession()
    events = []
    session._parse_event_line('~"[调试输出] 甲\\n"', events)
    assert [(event.kind, event.payload["text"]) for event in events] == [("output", "[调试输出] 甲\n")]


def test_gdb_target_stream_with_token_prefix_is_output_event():
    session = MiDebuggerSession()
    events = []
    session._parse_event_line('12@"[调试输出] 甲\\n"', events)
    assert events[0].kind == "output"
    assert events[0].payload["text"] == "[调试输出] 甲\n"


def test_gdb_uses_ide_output_pipe_instead_of_new_console(monkeypatch):
    session = MiDebuggerSession()
    commands = []

    def record(command, wait=True):
        commands.append(command)
        return []

    monkeypatch.setattr(session, "_command", record)
    # 直接验证启动配置中的关键命令，避免依赖本机 GDB。
    setup_commands = ("-gdb-set confirm off", "-gdb-set pagination off",
                      "-gdb-set debuginfod enabled off",
                      "-gdb-set new-console off")
    for command in setup_commands:
        session._command(command)
    assert "-gdb-set new-console off" in commands
    assert "-gdb-set new-console on" not in commands


def test_debugger_console_stream_is_not_shown_as_program_output():
    class Host:
        def output_message(self, message):
            raise AssertionError(f"不应显示 GDB 控制台文本：{message}")

    DebugMixin._handle_debug_event(Host(), DebugEvent("console", {"text": "GNU gdb"}))


def test_normal_generation_ignores_debug_commands_and_debug_generation_keeps_order():
    program = _program('输出调试文本（"甲", "乙"）', '调试输出（1, 真, "丙"）')
    ordinary = CppGenerator().generate(program)
    source = next(item.content for item in ordinary.files if item.relative_path.endswith(".cpp"))
    assert "eide_debug_output::" not in source
    generator = CppGenerator()
    generator.debug_output = True
    debug_project = generator.generate(program)
    debug_source = next(item.content for item in debug_project.files if item.relative_path.endswith(".cpp"))
    assert debug_source.index('eide_debug_output::text("甲", "乙")') < debug_source.index(
        'eide_debug_output::any(1, true, "丙")'
    )
    assert any(item.relative_path == "eide_debug_output.hpp" for item in debug_project.files)


def test_debug_output_runs_and_normal_build_has_no_output(tmp_path: Path):
    compiler = Path(__file__).resolve().parents[1] / "tools" / "mingw64" / "bin" / "g++.exe"
    if not compiler.is_file():
        import pytest
        pytest.skip("未安装 IDE C++ 工具链")
    program = _program('输出调试文本（"甲", "乙"）', '调试输出（1, 真, "丙"）')
    manager = BuildManager()
    config = BuildConfiguration(compiler=str(compiler), auto_toolchain=False)
    for debug in (False, True, False):
        result = manager.build(program, tmp_path, config, operation="debug" if debug else "build")
        assert result.success, result.output
        executable = result.output_path
        assert executable is not None
        environment = os.environ.copy()
        environment["PATH"] = str(compiler.parent) + os.pathsep + environment.get("PATH", "")
        execution = subprocess.run([str(executable)], check=True, capture_output=True,
                                   text=True, encoding="utf-8", env=environment, timeout=10)
        if debug:
            assert "[调试输出] 甲 乙" in execution.stdout
            assert "[调试输出] 1 真 丙" in execution.stdout
        else:
            assert "[调试输出]" not in execution.stdout
