"""CMake 编译连接器的校验、执行和诊断解析测试。"""

import subprocess
from types import SimpleNamespace

import pytest

import compiler.connector as connector_module
from compiler.connector import CompilerConnector, ConnectorRequest
from model.build_configuration import BuildConfiguration


def _request(tmp_path, **changes):
    """创建不依赖本机自动工具链的连接器请求。"""
    values = {
        "project_root": tmp_path,
        "configuration": BuildConfiguration(auto_toolchain=False, compiler=""),
        "dry_run": False,
    }
    values.update(changes)
    return ConnectorRequest(**values)


def test_dry_run_does_not_resolve_or_start_process(tmp_path, monkeypatch):
    """验证预演只返回命令，不探测工具或启动外部进程。"""
    calls = []
    request = _request(
        tmp_path,
        dry_run=True,
        runner=lambda *_args, **_kwargs: calls.append("run"),
    )
    monkeypatch.setattr(
        connector_module,
        "resolve_executable",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应探测工具")),
    )

    result = CompilerConnector().execute(request, [["cmake", "--build", "build"]])

    assert result.success is True
    assert result.commands == [["cmake", "--build", "build"]]
    assert "预演模式" in result.output
    assert calls == []


def test_default_auto_toolchain_dry_run_does_not_detect_tools(tmp_path, monkeypatch):
    """验证默认自动工具链的预演也完全不依赖本机工具状态。"""
    monkeypatch.setattr(
        connector_module,
        "resolve_toolchain_configuration",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不应解析工具链")),
    )

    result = CompilerConnector().execute(
        ConnectorRequest(project_root=tmp_path),
        [["cmake", "--build", "build"]],
    )

    assert result.success is True
    assert "预演模式" in result.output


def test_execute_reports_missing_cmake_before_starting_runner(tmp_path, monkeypatch):
    """验证 CMake 缺失时返回明确诊断，不把空命令交给进程接口。"""
    calls = []
    request = _request(tmp_path, runner=lambda *_args, **_kwargs: calls.append("run"))
    monkeypatch.setattr(connector_module, "resolve_executable", lambda *_args, **_kwargs: "")

    result = CompilerConnector().execute(request, [["cmake", "--build", "build"]])

    assert result.success is False
    assert [item.code for item in result.diagnostics] == ["cmake_not_found"]
    assert calls == []


@pytest.mark.parametrize("commands", [[], [[]], [["cmake", "bad\0argument"]]])
def test_execute_rejects_invalid_command_arguments(tmp_path, commands):
    """验证空命令和含空字符参数在启动进程前被拒绝。"""
    result = CompilerConnector().execute(
        _request(tmp_path, cmake_executable="cmake", validated=True),
        commands,
    )

    assert result.success is False
    assert result.diagnostics[0].code == "invalid_command"


def test_execute_passes_environment_timeout_and_resolved_command(tmp_path):
    """验证请求参数完整传递给运行器并按顺序执行多条命令。"""
    calls = []

    def runner(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdout="ok", stderr="", returncode=0)

    config = BuildConfiguration(
        auto_toolchain=False,
        compiler="",
        environment={"SULANG_TEST": "1"},
        process_timeout=17,
    )
    commands = [["cmake", "-S", "."], ["cmake", "--build", "build"]]
    result = CompilerConnector().execute(
        _request(
            tmp_path,
            configuration=config,
            cmake_executable="C:/tools/cmake.exe",
            runner=runner,
            validated=True,
        ),
        commands,
    )

    assert result.success is True
    assert [call[0] for call in calls] == [
        ["C:/tools/cmake.exe", "-S", "."],
        ["C:/tools/cmake.exe", "--build", "build"],
    ]
    assert all(call[1]["cwd"] == tmp_path for call in calls)
    assert all(call[1]["env"]["SULANG_TEST"] == "1" for call in calls)
    assert all(call[1]["timeout"] == 17 for call in calls)


def test_execute_parses_gcc_and_msvc_locations_with_spaces(tmp_path):
    """验证 GCC 与 MSVC 的 Windows 路径、空格和行列号均能保留。"""
    stderr = (
        "C:\\work dir\\main.cpp:12:7: warning: first warning\n"
        "C:\\work dir\\other.cpp(21,5): error C2143: syntax error"
    )
    request = _request(
        tmp_path,
        cmake_executable="cmake",
        validated=True,
        runner=lambda *_args, **_kwargs: SimpleNamespace(stdout=None, stderr=stderr, returncode=1),
    )

    result = CompilerConnector().execute(request, [["cmake", "--build", "build"]])

    locations = [item for item in result.diagnostics if item.code == "compiler_location"]
    assert [(item.level, item.file, item.line) for item in locations] == [
        ("warning", "C:\\work dir\\main.cpp", 12),
        ("error", "C:\\work dir\\other.cpp", 21),
    ]
    assert result.diagnostics[-1].code == "build_failed"
    assert result.output == stderr


def test_execute_timeout_keeps_output_from_completed_commands(tmp_path):
    """验证后续命令超时时保留此前输出并返回实际命令。"""
    calls = 0

    def runner(command, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise subprocess.TimeoutExpired(command, 5)
        return SimpleNamespace(stdout="configured", stderr="", returncode=0)

    result = CompilerConnector().execute(
        _request(tmp_path, cmake_executable="cmake", validated=True, runner=runner),
        [["cmake", "-S", "."], ["cmake", "--build", "build"]],
    )

    assert result.success is False
    assert result.output == "configured"
    assert result.diagnostics[-1].code == "process_timeout"
    assert result.diagnostics[-1].command == ("cmake", "--build", "build")


def test_execute_converts_subprocess_error_to_diagnostic(tmp_path):
    """验证运行器的其他子进程异常不会泄漏到界面线程。"""
    request = _request(
        tmp_path,
        cmake_executable="cmake",
        validated=True,
        runner=lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.SubprocessError("pipe failed")),
    )

    result = CompilerConnector().execute(request, [["cmake", "--build", "build"]])

    assert result.success is False
    assert result.diagnostics[-1].code == "process_failed"
    assert "pipe failed" in result.summary()


def test_detect_reports_version_and_unreadable_tool(tmp_path, monkeypatch):
    """验证工具探测提取版本，并将启动异常转换为状态详情。"""
    monkeypatch.setattr(connector_module, "resolve_toolchain_configuration", lambda config, _root: config)
    monkeypatch.setattr(connector_module, "process_environment", lambda environment: environment)
    monkeypatch.setattr(connector_module, "tool_environment", lambda _root, environment: environment)
    monkeypatch.setattr(connector_module, "resolve_executable", lambda command, *_args: f"C:/bin/{command}.exe")

    def run(command, **_kwargs):
        if "c++" in command[0]:
            raise OSError("access denied")
        return SimpleNamespace(stdout=f"{command[0]} version 3.28.1\n", stderr="", returncode=0)

    monkeypatch.setattr(connector_module.subprocess, "run", run)

    detected = CompilerConnector().detect(tmp_path, BuildConfiguration(auto_toolchain=False, compiler=""))

    assert detected[0].version == "3.28.1"
    assert detected[0].available is True
    assert detected[1].details == "无法读取版本"
    assert detected[2].version == "3.28.1"
