"""验证编译器连接器的多命令执行和失败边界。"""

from pathlib import Path
from types import SimpleNamespace

from compiler.connector import CompilerConnector, ConnectorRequest
from model.build_configuration import BuildConfiguration


def _request(tmp_path: Path, runner) -> ConnectorRequest:
    return ConnectorRequest(
        project_root=tmp_path,
        configuration=BuildConfiguration(auto_toolchain=False),
        dry_run=False,
        cmake_executable="cmake-test",
        validated=True,
        runner=runner,
    )


def test_execute_runs_all_commands_before_returning(tmp_path):
    """成功时不能在第一条命令后提前返回。"""
    calls: list[list[str]] = []

    def runner(command, **_kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=f"done {len(calls)}", stderr="")

    result = CompilerConnector().execute(
        _request(tmp_path, runner),
        [["cmake-test", "--configure"], ["cmake-test", "--build"]],
    )

    assert result.success
    assert calls == [["cmake-test", "--configure"], ["cmake-test", "--build"]]
    assert result.output == "done 1\ndone 2"


def test_execute_stops_after_failed_command(tmp_path):
    """失败时保留已收集输出，且不启动后续命令。"""
    calls: list[list[str]] = []

    def runner(command, **_kwargs):
        calls.append(command)
        code = 1 if len(calls) == 2 else 0
        return SimpleNamespace(returncode=code, stdout=f"step {len(calls)}", stderr="")

    result = CompilerConnector().execute(
        _request(tmp_path, runner),
        [["cmake-test", "--configure"], ["cmake-test", "--build"], ["cmake-test", "--install"]],
    )

    assert not result.success
    assert calls == [["cmake-test", "--configure"], ["cmake-test", "--build"]]
    assert any(item.code == "build_failed" for item in result.diagnostics)
