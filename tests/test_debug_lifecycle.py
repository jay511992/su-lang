"""调试器清理与单次断点迭代器的回归验证。"""

import os
import subprocess
from unittest.mock import Mock

import pytest

from compiler.cpp_generator import CppGenerator
from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugEvent, DebugState, MiDebuggerSession
from debug.source_map import SourceMap, SourceMapEntry
from model.ast import DataType, Parameter, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from services.debug_service import DebugService


def test_mi_command_deadline_includes_unrelated_output(monkeypatch):
    session = MiDebuggerSession()
    session.process = Mock()
    session._events.put("~输出")
    session._events.put("1^done")
    monkeypatch.setattr("debug.session.monotonic", Mock(side_effect=[1, 2, 12]))
    with pytest.raises(TimeoutError):
        session._command("-stack-list-frames")
    assert list(session._deferred_events) == ["~输出"]


@pytest.mark.parametrize("failure", [subprocess.TimeoutExpired("taskkill", 0.5), OSError("无法停止进程树")])
def test_close_finishes_cleanup_after_tree_termination_fails(monkeypatch, failure):
    session = MiDebuggerSession()
    process = Mock()
    process.pid = 123
    # 第一次等待超时，应继续尝试强制停止并重新等待。
    process.wait.side_effect = [subprocess.TimeoutExpired("gdb", 0.5), 0]
    session.process = process
    session.state = DebugState.STOPPED
    monkeypatch.setattr("debug.session.os.name", "nt")
    monkeypatch.setattr("debug.session.subprocess.run", Mock(side_effect=failure))

    session.close()

    assert session.process is None
    assert session.state == DebugState.EXITED
    assert process.wait.call_count == 2
    process.kill.assert_called_once()
    for stream in (process.stdin, process.stdout, process.stderr):
        stream.close.assert_called_once()
    session.close()
    process.kill.assert_called_once()


def test_mi_breakpoint_number_ignores_interleaved_notifications():
    session = MiDebuggerSession()
    session.process = Mock()
    session._events.put('=breakpoint-modified,bkpt={number="9"}')
    session._events.put('1^done,bkpt={number="3"}')
    assert session.add_breakpoint("a.cpp", 12) == "3"
    assert session._breakpoint_numbers == {("a.cpp", 12): "3"}
    session._events.put('2^done')
    session.remove_breakpoint("3")
    assert not session._breakpoint_numbers
    session._events.put('=breakpoint-created,bkpt={number="8"}')
    session._events.put('3^done')
    with pytest.raises(ValueError, match="未返回断点编号"):
        session.add_breakpoint("a.cpp", 13)
    assert not session._breakpoint_numbers


def test_start_installs_breakpoints_from_one_shot_iterator(tmp_path, monkeypatch):
    session = MiDebuggerSession()
    process = Mock()
    breakpoints = [(str(tmp_path / "first.cpp"), 3), (str(tmp_path / "second.cpp"), 7)]
    commands = []

    def command(value, wait=True):
        commands.append(value)
        return ['1^done,bkpt={number="1"}'] if value.startswith("-break-insert") else []

    monkeypatch.setattr("debug.session.subprocess.Popen", Mock(return_value=process))
    monkeypatch.setattr("debug.session.threading.Thread", Mock())
    monkeypatch.setattr(session, "_command", command)
    session.start(tmp_path / "demo.exe", [], tmp_path, {}, iter(breakpoints))

    assert set(session._breakpoint_numbers) == set(breakpoints)
    assert len([value for value in commands if value.startswith("-break-insert")]) == 2
    assert any(value.startswith("-environment-directory") for value in commands)
    assert session.state == DebugState.RUNNING


def test_cdb_start_separates_interactive_target_console_from_debugger_pipes(tmp_path, monkeypatch):
    """真实启动入口必须分离目标控制台，同时保留断点和调试器协议管道。"""
    session = CdbDebuggerSession()
    process = Mock()
    popen = Mock(return_value=process)
    monkeypatch.setattr("debug.cdb_session.subprocess.Popen", popen)
    monkeypatch.setattr("debug.cdb_session.threading.Thread", Mock())
    monkeypatch.setattr(session, "_command", Mock(return_value=[" 0 e 00000001"]))
    source = str(tmp_path / "generated.cpp")

    session.start(tmp_path / "program.exe", ["--test"], tmp_path, {}, [(source, 12)])

    command = popen.call_args.args[0]
    options = popen.call_args.kwargs
    assert command[1] == "-2"
    assert "bu0" in command[command.index("-c") + 1]
    assert command[-1] == "--test"
    assert options["stdin"] == subprocess.PIPE
    assert options["stdout"] == subprocess.PIPE
    if os.name == "nt":
        assert options["creationflags"] == subprocess.CREATE_NO_WINDOW
    assert session.state == DebugState.RUNNING


def test_debug_symbol_map_restores_source_declaration_names():
    """哈希构建的变量和调用栈符号应还原为易声明名称。"""
    program = create_project("console", name="DebugSymbols")
    routine = program.assemblies[0].subroutines[0]
    routine.name = "读取配置"
    routine.parameters = [Parameter(name="文件路径", type=DataType("文本型"))]
    routine.variables = [Variable(name="文件号", type=DataType("整数型"))]
    routine.statements = [Statement(text="返回 (0)")]
    project = CppGenerator().generate(program, symbol_mode="hashed")
    service = DebugService(Mock())
    service.symbols = dict(project.symbols)

    routine_symbol = next(
        generated
        for generated, item in project.symbols.items()
        if item.source_name == "读取配置" and item.kind == "子程序"
    )
    parameter_symbol = next(
        generated
        for generated, item in project.symbols.items()
        if item.source_name == "文件路径" and item.kind == "参数"
    )
    variable_symbol = next(
        generated
        for generated, item in project.symbols.items()
        if item.source_name == "文件号" and item.kind == "局部变量"
    )
    assembly_symbol = next(
        generated
        for generated, item in project.symbols.items()
        if item.source_name == program.assemblies[0].name and item.kind == "程序集"
    )

    assert service.display_symbol(f"{assembly_symbol}::{routine_symbol}()") == (
        f"{program.assemblies[0].name}::读取配置()"
    )
    assert service.symbol(parameter_symbol).source_name == "文件路径"
    assert service.symbol(parameter_symbol).kind == "参数"
    assert service.symbol(variable_symbol).source_name == "文件号"
    assert service.symbol(variable_symbol).kind == "局部变量"
    assert service.display_frame_function("main") == "程序入口"


def test_call_stack_location_requires_exact_generated_line():
    """调用栈不得把 main 或函数尾部误映射到上一条易语句。"""
    service = DebugService(Mock())
    service.source_map = SourceMap([
        SourceMapEntry("generated.cpp", 20, "file", 7, "statement"),
    ])

    assert service.map_location("generated.cpp", 20, exact=True) is not None
    assert service.map_location("generated.cpp", 40, exact=True) is None
    assert service.map_location("generated.cpp", 40) is not None


def test_plain_msvc_project_uses_cdb_backend(tmp_path, monkeypatch):
    """普通控制台项目选择 cl.exe 后应和 DUI 一样使用 CDB/PDB。"""
    program = create_project("console", name="MsvcDebugBackend")
    executable = tmp_path / "program.exe"
    executable.write_bytes(b"pe")
    build_service = Mock()
    build_service.launch_executable.return_value = str(executable)
    generated = CppGenerator().generate(program, tmp_path / "generated", symbol_mode="hashed")
    monkeypatch.setattr(
        "services.debug_service.detect_msvc_environment",
        lambda *_args, **_kwargs: {
            "compiler": "cl.exe",
            "debugger": "cdb.exe",
            "environment": {"PATH": "x86"},
            "vcvarsall": "",
            "error": "",
        },
    )

    target = DebugService(build_service).prepare_target(
        program,
        tmp_path,
        BuildConfiguration(platform="Win32", compiler="cl.exe", debugger="cdb.exe", auto_toolchain=False),
        [],
        {},
        generated_project=generated,
    )

    assert target.backend == "cdb"
    assert target.debugger == "cdb.exe"
    assert target.environment["PATH"] == "x86"


def test_managed_x64_project_resolves_msvc_before_selecting_debug_backend(tmp_path, monkeypatch):
    """x64 托管配置未保存编译器路径时也必须选择 MSVC/CDB。"""
    program = create_project("console", name="ManagedX64DebugBackend")
    executable = tmp_path / "program.exe"
    executable.write_bytes(b"pe")
    build_service = Mock()
    build_service.launch_executable.return_value = str(executable)
    generated = CppGenerator().generate(program, tmp_path / "generated", symbol_mode="hashed")
    tools = tmp_path / "tools"
    compiler = tools / "msvc" / "compiler" / "bin" / "HostX64" / "x64" / "cl.exe"
    debugger = tools / "msvc" / "debuggers" / "x64" / "cdb.exe"
    compiler.parent.mkdir(parents=True)
    debugger.parent.mkdir(parents=True)
    compiler.write_bytes(b"cl")
    debugger.write_bytes(b"cdb")
    monkeypatch.setattr("compiler.environment.ide_tools_root", lambda: tools)
    monkeypatch.setattr(
        "services.debug_service.detect_msvc_environment",
        lambda *_args, **_kwargs: {
            "compiler": str(compiler),
            "debugger": str(debugger),
            "environment": {"PATH": "x64"},
            "vcvarsall": "",
            "error": "",
        },
    )

    target = DebugService(build_service).prepare_target(
        program,
        tmp_path,
        BuildConfiguration(platform="x64", auto_toolchain=True),
        [],
        {},
        generated_project=generated,
    )

    assert target.backend == "cdb"
    assert target.debugger == str(debugger)
    assert target.environment["PATH"] == "x64"


def test_cdb_stop_event_uses_independent_marker_and_breakpoint_location():
    """CDB 应在独立停止标记出现时暂停，并带回已命中断点的位置。"""
    session = CdbDebuggerSession()
    events = []
    session.state = DebugState.RUNNING
    session._breakpoint_numbers[("C:\\work\\generated.cpp", 24)] = "0"

    session._parse_event_line("Breakpoint 0 hit", events)
    session._parse_event_line("__SULANG_CDB_STOP__", events)

    assert session.state == DebugState.STOPPED
    assert len(events) == 1
    assert events[0].kind == "stopped"
    assert events[0].payload["fullname"] == "C:\\work\\generated.cpp"
    assert events[0].payload["line"] == "24"


def test_cdb_native_stop_without_source_still_pauses():
    """手动中断落在系统代码时也要进入暂停状态。"""
    session = CdbDebuggerSession()
    events = []
    session.state = DebugState.RUNNING

    session._parse_event_line("__SULANG_CDB_STOP__", events)

    assert session.state == DebugState.STOPPED
    assert events == [DebugEvent("stopped", {"reason": "breakpoint-or-step"})]


def test_cdb_ignores_marker_text_in_command_echo_and_stopped_queries():
    """命令回显和暂停期查询不能制造重复暂停事件。"""
    session = CdbDebuggerSession()
    events = []

    session._parse_event_line(
        'cdb: Reading initial command ".echo __SULANG_CDB_STOP__"',
        events,
    )
    assert events == []
    assert session.state == DebugState.IDLE

    session.state = DebugState.STOPPED
    session._parse_event_line("__SULANG_CDB_STOP__", events)
    assert events == []
