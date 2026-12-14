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


def test_execute_plan_dry_run_uses_real_plan(tmp_path):
    """BuildManager.execute_plan 是连接器的生产入口：预演返回 plan 的真实命令。"""
    from compiler.build_manager import BuildManager

    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False)
    plan = manager.plan(tmp_path, configuration, "build")
    calls: list[list[str]] = []

    def runner(command, **_kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    result = manager.execute_plan(tmp_path, configuration, "build", runner=runner)

    assert result.success and not calls
    assert [list(command) for command in plan.commands] == result.commands
    assert "预演模式" in result.output


def test_execute_plan_runs_connector_backend(tmp_path):
    """非预演时计划交给 CompilerConnector 执行，runner 可作可替换后端。"""
    from compiler.build_manager import BuildManager

    configuration = BuildConfiguration(auto_toolchain=False)
    manager = BuildManager()
    plan = manager.plan(tmp_path, configuration, "build")
    calls: list[list[str]] = []

    def runner(command, **_kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=f"step {len(calls)}", stderr="")

    result = manager.execute_plan(
        tmp_path, configuration, "build",
        dry_run=False, cmake_executable="cmake-test", runner=runner,
    )

    assert result.success
    assert len(calls) == len(plan.commands)
    assert all(command[0] == "cmake-test" for command in calls)
    assert calls[-1][1:] == list(plan.commands[-1])[1:]
    assert result.output == "\n".join(f"step {index}" for index in range(1, len(calls) + 1))
