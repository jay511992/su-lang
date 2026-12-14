"""调试输出命令的语法、类型和构建行为。"""

from __future__ import annotations

import os
import re
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from compiler.debug_output_runtime import RUNTIME_HEADER
from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugEvent, MiDebuggerSession
from model.ast import DataType, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from modules.core_syntax import CORE_SYNTAX
from modules.debug_output import DEBUG_OUTPUT_UTF8_PREFIX
from modules.syntax_registry import build_syntax_registry
from ui.debug_mixin import DebugMixin
from ui.inline_parameters import parse_parameter_invocation
from ui.panels import OutputPanel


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


def test_debug_output_accepts_scalar_arguments_and_rejects_arrays():
    program = _program('输出调试文本（"标题", 1, "结束"）', '调试输出（1, 真, "文字"）')
    assert not validate_function_calls(program)
    routine = program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="列表", type=DataType("文本型"), is_array=True)]
    routine.statements = [Statement(text="输出调试文本（列表）")]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].code == "call_argument_type"
    assert "不支持数组" in issues[0].message
    routine.statements = [Statement(text="调试输出（）")]
    assert validate_function_calls(program)[0].code == "call_argument_count"


def test_debug_output_rejects_trailing_statement_text_before_compilation():
    program = _program('输出调试文本（"大撒大撒"） 22')
    issues = validate_function_calls(program)
    assert any(issue.code == "syntax_trailing_text" for issue in issues)


def test_debug_output_checks_declared_text_variables():
    program = _program('输出调试文本（"前缀", 数值）')
    routine = program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="数值", type=DataType("整数型"))]
    assert not validate_function_calls(program)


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


def test_cdb_decodes_utf8_debug_frames_without_duplicate_output():
    """独立控制台不接收调试文本，CDB ASCII 帧仍须完整还原中文和格式。"""
    session = CdbDebuggerSession()
    events = []
    output = '[调试输出] "中文内容"   |   真   |   123'
    frame = DEBUG_OUTPUT_UTF8_PREFIX + (output + "\n").encode("utf-8").hex()

    session._parse_event_line("0:000> " + frame, events)

    assert events == [DebugEvent("output", {"text": output})]


@pytest.mark.parametrize("payload", ["invalid-hex", "f", "ff", "616263"])
def test_cdb_ignores_invalid_debug_frames(payload):
    """损坏帧或非调试内容不能中断轮询，也不能伪装成正常输出。"""
    events = []
    CdbDebuggerSession()._parse_event_line(DEBUG_OUTPUT_UTF8_PREFIX + payload, events)
    assert events == []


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


def test_gdb_routes_raw_inferior_stdout_to_output_events():
    session = MiDebuggerSession()
    events = []
    session._parse_event_line("[调试输出] 甲 乙", events)
    session._parse_event_line("[调试输出] 1 真 丙", events)
    assert [(event.kind, event.payload["text"]) for event in events] == [
        ("output", "[调试输出] 甲 乙"),
        ("output", "[调试输出] 1 真 丙"),
    ]


def test_gdb_uses_ide_output_pipe_instead_of_new_console(monkeypatch, tmp_path):
    session = MiDebuggerSession()
    commands = []

    def record(command, wait=True):
        commands.append(command)
        return []

    monkeypatch.setattr(session, "_command", record)
    monkeypatch.setattr("debug.session.subprocess.Popen", Mock())
    monkeypatch.setattr("debug.session.threading.Thread", Mock())
    # 通过真实启动入口验证命令，避免测试自行拼装命令而漏掉生产代码回归。
    session.start(tmp_path / "demo.exe", [], tmp_path, {})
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


@pytest.mark.parametrize(("suffix", "generated_suffix"), [
    (" //dsadsa", " //dsadsa"),
    (";", ""),
    ("; // 尾备注", " // 尾备注"),
    (" ' 尾备注", " // 尾备注"),
    (" ‘ 中文尾备注", " // 中文尾备注"),
    (" /* 块备注 */;", " /* 块备注 */"),
    (" /* 块备注 */ // 尾备注", " /* 块备注 */ // 尾备注"),
])
def test_debug_command_suffix_keeps_runtime_translation(suffix, generated_suffix):
    """可选分号及行尾备注不能让调试命令退化为未声明的 C++ 函数。"""
    program = _program(f'输出调试文本 ("文本"){suffix}')
    ordinary_source = next(
        item.content for item in CppGenerator().generate(program).files
        if item.relative_path.endswith(".cpp")
    )
    assert "eide_debug_output::" not in ordinary_source
    assert "输出调试文本" not in ordinary_source

    generator = CppGenerator()
    generator.debug_output = True
    project = generator.generate(program)
    source = next(item.content for item in project.files if item.relative_path.endswith(".cpp"))
    assert '#include "eide_debug_output.hpp"' in source
    assert f'eide_debug_output::text("文本");{generated_suffix}' in source
    assert "输出调试文本" not in source


def test_debug_output_runs_and_normal_build_has_no_output(tmp_path: Path, qtbot):
    compiler = Path(__file__).resolve().parents[1] / "tools" / "mingw64" / "bin" / "g++.exe"
    debugger = compiler.with_name("gdb.exe")
    if not compiler.is_file():
        pytest.skip("未安装 IDE C++ 工具链")
    program = _program(
        '输出调试文本（"甲", "乙"）', '调试输出（1, 真, "丙"）',
        '调试输出("文本"，123)', '调试输出("123", -12, 3.5)',
    )
    expected_lines = [
        '[调试输出] "甲"   |   "乙"',
        '[调试输出] 1   |   真   |   "丙"',
        '[调试输出] "文本"   |   123',
        '[调试输出] "123"   |   -12   |   3.5',
    ]
    manager = BuildManager()
    config = BuildConfiguration(compiler=str(compiler), auto_toolchain=False)
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.output.clear()
    host = SimpleNamespace(output=panel.output, show_output_tab=panel.show_tab)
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
            assert execution.stdout.splitlines() == expected_lines
            if debugger.is_file():
                session = MiDebuggerSession(str(debugger))
                exited = False
                try:
                    session.start(executable, [], tmp_path, environment)
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        events = session.poll_events()
                        for event in events:
                            if event.kind == "output":
                                DebugMixin._handle_debug_event(host, event)
                        if any(event.kind == "exited" for event in events):
                            exited = True
                            break
                        time.sleep(0.02)
                finally:
                    session.close()
                assert exited, "调试程序未在规定时间内正常退出"
                lines = [re.sub(r"^\[\d{2}:\d{2}:\d{2}\] ", "", line)
                         for line in panel.output.toPlainText().splitlines()]
                assert lines == expected_lines
                assert panel.tabs.tabText(panel.tabs.currentIndex()) == "输出"
        else:
            assert "[调试输出]" not in execution.stdout


def test_runtime_formats_text_by_type_and_separates_arguments(tmp_path: Path):
    """实际编译运行适配器，覆盖文本变量、泛型文本、数字和特殊字符。"""
    compiler = Path(__file__).resolve().parents[1] / "tools" / "mingw64" / "bin" / "g++.exe"
    if not compiler.is_file():
        pytest.skip("未安装 IDE C++ 工具链")
    (tmp_path / "eide_debug_output.hpp").write_text(RUNTIME_HEADER, encoding="utf-8")
    source = tmp_path / "debug_format.cpp"
    source.write_text(r'''#include "eide_debug_output.hpp"
int main() {
    eide_debug_output::text("", std::string("文本 | 内容"), std::string_view("123"));
    eide_debug_output::any(std::string("文本"), 123, -12, 3.5, false);
    eide_debug_output::any(std::any(std::string("泛型文本")), std::any(123),
                           std::any("文本常量"), std::any(std::string_view("视图")));
    eide_debug_output::any("单个文本");
    eide_debug_output::any(123);
    eide_debug_output::any("含\"引号\"\n换行\t制表\\路径", static_cast<unsigned char>(7));
}
''', encoding="utf-8")
    environment = os.environ.copy()
    environment["PATH"] = str(compiler.parent) + os.pathsep + environment.get("PATH", "")
    executable = tmp_path / "debug_format.exe"
    build = subprocess.run(
        [str(compiler), "-std=c++20", "-finput-charset=UTF-8", "-fexec-charset=UTF-8", str(source), "-o", str(executable)],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", env=environment, timeout=45,
    )
    assert build.returncode == 0, build.stderr
    execution = subprocess.run(
        [str(executable)], check=True, capture_output=True, text=True,
        encoding="utf-8", env=environment, timeout=10,
    )
    assert execution.stdout.splitlines() == [
        '[调试输出] ""   |   "文本 | 内容"   |   "123"',
        '[调试输出] "文本"   |   123   |   -12   |   3.5   |   假',
        '[调试输出] "泛型文本"   |   123   |   "文本常量"   |   "视图"',
        '[调试输出] "单个文本"',
        '[调试输出] 123',
        r'[调试输出] "含\"引号\"\n换行\t制表\\路径"   |   7',
    ]
