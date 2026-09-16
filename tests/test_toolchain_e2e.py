"""使用随附工具链执行真实生成、编译、运行和 GDB/MI 冒烟。"""

import os
import subprocess
import time
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.environment import process_environment, tool_environment
from debug.session import DebugState, MiDebuggerSession
from model.ast import Assembly, CodeFile, DataType, Parameter, Program, Statement, Subroutine, Variable
from model.build_configuration import BuildConfiguration

pytestmark = [pytest.mark.integration, pytest.mark.slow]

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"
DEBUGGER = ROOT / "tools" / "mingw64" / "bin" / "gdb.exe"


def _require_bundled_toolchain() -> None:
    missing = [path for path in (COMPILER, DEBUGGER) if not path.is_file()]
    if missing:
        pytest.skip("未安装随附 MinGW/GDB 工具链")


def _program() -> Program:
    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text='打印输出（"TOOLCHAIN_OK"）')],
    )
    program = Program(
        name="toolchain_smoke",
        assemblies=[Assembly(name="main_assembly", subroutines=[routine])],
    )
    program.ensure_code_files()
    return program


def test_bundled_toolchain_builds_and_runs_generated_program(tmp_path):
    """验证生成代码可由随附编译器构建，且程序输出符合预期。"""
    _require_bundled_toolchain()
    configuration = BuildConfiguration(
        name="Debug",
        auto_toolchain=False,
        compiler=str(COMPILER),
        debugger=str(DEBUGGER),
        process_timeout=30,
    )

    result = BuildManager().build(_program(), tmp_path, configuration)

    assert result.success, result.output
    assert result.output_path is not None and result.output_path.is_file()
    environment = tool_environment(tmp_path, process_environment({}))
    completed = subprocess.run(
        [str(result.output_path)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    assert completed.returncode == 0
    assert "TOOLCHAIN_OK" in completed.stdout


def test_bundled_gdb_mi_starts_and_exits_generated_program(tmp_path):
    """验证随附 GDB 能以 MI2 启动、载入并运行生成程序。"""
    _require_bundled_toolchain()
    configuration = BuildConfiguration(
        name="Debug",
        auto_toolchain=False,
        compiler=str(COMPILER),
        debugger=str(DEBUGGER),
        process_timeout=30,
    )
    result = BuildManager().build(_program(), tmp_path, configuration)
    assert result.success, result.output
    assert result.output_path is not None
    environment = dict(os.environ)
    tool_bin = str(COMPILER.parent)
    environment["PATH"] = tool_bin + os.pathsep + environment.get("PATH", "")
    session = MiDebuggerSession(str(DEBUGGER))

    try:
        session.start(result.output_path, [], tmp_path, environment)
        assert session.state == DebugState.RUNNING
        for _attempt in range(100):
            events = session.poll_events()
            if any(event.kind == "exited" for event in events):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("GDB/MI 未在预期时间内报告程序退出")
        assert session.state == DebugState.EXITED
    finally:
        session.close()


def test_bundled_gdb_hits_breakpoint_in_nested_same_name_source(tmp_path):
    """验证不同目录同名源码保留 DWARF 身份，并能命中指定文件断点。"""
    _require_bundled_toolchain()
    startup = Subroutine(
        name="_启动子程序",
        statements=[Statement(text="辅助程序集.执行（）")],
    )
    helper = Subroutine(
        name="执行",
        statements=[Statement(text='打印输出（"BREAKPOINT_OK"）')],
    )
    main_assembly = Assembly(name="主程序集", subroutines=[startup])
    helper_assembly = Assembly(name="辅助程序集", subroutines=[helper])
    main_file = CodeFile(
        name="主文件",
        relative_path="a/main.su",
        assembly_ids=[main_assembly.id],
    )
    helper_file = CodeFile(
        name="辅助文件",
        relative_path="b/main.su",
        assembly_ids=[helper_assembly.id],
    )
    program = Program(
        name="nested_breakpoint",
        assemblies=[main_assembly, helper_assembly],
        code_files=[main_file, helper_file],
    )
    configuration = BuildConfiguration(
        name="Debug",
        auto_toolchain=False,
        compiler=str(COMPILER),
        debugger=str(DEBUGGER),
        process_timeout=30,
    )
    manager = BuildManager()

    result = manager.build(program, tmp_path, configuration)
    assert result.success, result.output
    assert result.output_path is not None
    generated_project, _written = manager.generate(program, tmp_path, configuration)
    generated = next(item for item in generated_project.files if item.source_id == helper_file.id)
    mapping = generated.source_mappings[0]
    assert generated.relative_path == "b/main.cpp"
    working_directory = configuration.resolve_working_directory(tmp_path)
    working_directory.mkdir(parents=True, exist_ok=True)
    session = MiDebuggerSession(str(DEBUGGER))

    try:
        session.start(
            result.output_path,
            [],
            working_directory,
            tool_environment(tmp_path, process_environment({})),
            [(generated.relative_path, mapping.generated_line)],
        )
        assert session._breakpoint_errors == []
        assert session._breakpoint_numbers[("b/main.cpp", mapping.generated_line)] == "1"
        stopped = None
        for _attempt in range(100):
            stopped = next(
                (event for event in session.poll_events() if event.kind in {"stopped", "exited"}),
                None,
            )
            if stopped is not None:
                break
            time.sleep(0.05)
        assert stopped is not None, "GDB/MI 未在预期时间内报告断点或退出"
        assert stopped.kind == "stopped"
        assert stopped.payload.get("reason") == "breakpoint-hit"
        assert stopped.payload.get("fullname", "").replace("\\", "/").endswith(
            "/.sulang/generated/cpp/b/main.cpp"
        )
        assert stopped.payload.get("line") == str(mapping.generated_line)
    finally:
        session.close()


def test_bundled_toolchain_compiles_nested_flow_and_cross_assembly_calls(tmp_path):
    """验证条件、循环、跳转、嵌套系统表达式和跨程序集调用的组合代码可真实编译运行。"""
    _require_bundled_toolchain()
    helper = Subroutine(
        name="计算",
        return_type=DataType("整数型"),
        parameters=[Parameter(name="输入", type=DataType("整数型"))],
        statements=[Statement(text="返回（相加（输入，1））")],
    )
    startup = Subroutine(
        name="_启动子程序",
        variables=[
            Variable(name="计数", type=DataType("整数型")),
            Variable(name="结果", type=DataType("整数型")),
        ],
        statements=[
            Statement(text="计次循环首（相加（1，2），计数）"),
            Statement(text="    如果（等于（计数，2））"),
            Statement(text="        到循环尾（）"),
            Statement(text="    否则（）"),
            Statement(text="        结果 ＝ 工具程序集.计算（计数）"),
            Statement(text="    如果结束（）"),
            Statement(text="计次循环尾（）"),
            Statement(text="变量循环首（3，1，-1，计数）"),
            Statement(text="    如果（等于（计数，2））"),
            Statement(text="        跳出循环（）"),
            Statement(text="    如果结束（）"),
            Statement(text="变量循环尾（）"),
            Statement(text="循环判断首（）"),
            Statement(text="    计数 ＝ 计数 - 1"),
            Statement(text="循环判断尾（大于（计数，0））"),
            Statement(text='打印输出（"FLOW_OK"）'),
        ],
    )
    program = Program(assemblies=[
        Assembly(name="主程序集", subroutines=[startup]),
        Assembly(name="工具程序集", subroutines=[helper]),
    ])
    program.ensure_code_files()
    configuration = BuildConfiguration(
        name="Debug",
        auto_toolchain=False,
        compiler=str(COMPILER),
        debugger=str(DEBUGGER),
        process_timeout=30,
    )

    result = BuildManager().build(program, tmp_path, configuration)

    assert result.success, result.output
    assert result.output_path is not None
    completed = subprocess.run(
        [str(result.output_path)],
        cwd=tmp_path,
        env=tool_environment(tmp_path, process_environment({})),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
    )
    assert completed.returncode == 0
    assert "FLOW_OK" in completed.stdout
