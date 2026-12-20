"""调试器清理与单次断点迭代器的回归验证。"""

import subprocess
from unittest.mock import Mock

import pytest

from compiler.cpp_generator import CppGenerator
from debug.session import DebugState, MiDebuggerSession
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


def test_managed_x64_project_resolves_llvm_before_selecting_debug_backend(tmp_path, monkeypatch):
    """x64 托管配置使用独立 LLVM/LLDB，不加载 MSVC。"""
    program = create_project("console", name="ManagedX64DebugBackend")
    executable = tmp_path / "program.exe"
    executable.write_bytes(b"pe")
    build_service = Mock()
    build_service.launch_executable.return_value = str(executable)
    generated = CppGenerator().generate(program, tmp_path / "generated", symbol_mode="hashed")
    tools = tmp_path / "tools"
    compiler = tools / "llvm/bin/x86_64-w64-mingw32-clang++.exe"
    debugger = tools / "llvm/bin/lldb-mi.exe"
    compiler.parent.mkdir(parents=True)
    debugger.parent.mkdir(parents=True, exist_ok=True)
    compiler.write_bytes(b"cl")
    debugger.write_bytes(b"cdb")
    monkeypatch.setattr("compiler.environment.ide_tools_root", lambda: tools)

    target = DebugService(build_service).prepare_target(
        program,
        tmp_path,
        BuildConfiguration(platform="x64", auto_toolchain=True),
        [],
        {},
        generated_project=generated,
    )

    assert target.backend == "mi"
    assert target.debugger == str(debugger)
    assert "llvm" in target.environment.get("PATH", target.environment.get("Path", "")).lower()
