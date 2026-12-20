"""构建取消的进程、状态与发布边界回归。"""

import os
import subprocess
import sys
import time
from threading import Event, Thread, Timer

import pytest

from compiler.build_manager import BuildManager, BuildResult
from compiler.process_executor import BuildCancelled, CancellationToken, ProcessExecutor
from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.build_service import BuildService, BuildStatus, BuildTask


def test_cancel_before_process_start(tmp_path):
    token = CancellationToken()
    token.request()
    marker = tmp_path / "started"
    with pytest.raises(BuildCancelled):
        ProcessExecutor().run(
            [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
            cwd=tmp_path, env=dict(os.environ), timeout=5, cancellation=token,
        )
    assert not marker.exists()


def test_linked_agent_stop_interrupts_running_process(tmp_path):
    stop = Event()
    token = CancellationToken(stop)
    timer = Timer(0.2, stop.set)
    timer.start()
    try:
        with pytest.raises(BuildCancelled):
            ProcessExecutor().run(
                [sys.executable, "-c", "import time; time.sleep(20)"],
                cwd=tmp_path,
                env=dict(os.environ),
                timeout=5,
                cancellation=token,
            )
    finally:
        timer.cancel()
        timer.join()


def test_linked_stop_after_publication_boundary_is_ignored():
    stop = Event()
    token = CancellationToken(stop)
    token.seal()
    stop.set()
    assert not token.requested
    token.check()


@pytest.mark.parametrize("cancel", [True, False])
def test_running_process_is_stopped_and_executor_reusable(tmp_path, cancel):
    token = CancellationToken()
    timer = Timer(0.3, token.request)
    if cancel:
        timer.start()
    executor = ProcessExecutor()
    try:
        with pytest.raises(BuildCancelled if cancel else subprocess.TimeoutExpired):
            executor.run([sys.executable, "-c", "import time; print('ready', flush=True); time.sleep(20)"],
                         cwd=tmp_path, env=dict(os.environ), timeout=0.6, cancellation=token)
    finally:
        timer.cancel()
        if cancel:
            timer.join()
    completed = executor.run([sys.executable, "-c", "print('next')"], cwd=tmp_path,
                             env=dict(os.environ), timeout=5)
    assert completed.returncode == 0
    assert completed.stdout.strip() == "next"


def test_cancel_between_commands_preserves_previous_output(tmp_path):
    token = CancellationToken()
    calls = []

    class Executor:
        def run(self, command, **kwargs):
            calls.append(command)
            token.request()
            return subprocess.CompletedProcess(command, 0, "first command output")

    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    output = tmp_path / "target.exe"
    output.write_bytes(b"previous success")
    result = BuildManager(executor=Executor())._run_compile(
        BuildConfiguration(), tmp_path, tmp_path, compile_root,
        [["first"], ["second"]], [], output, compile_root / output.name, [],
        cancellation=token,
    )
    assert result.cancelled and not result.success
    assert "first command output" in result.output
    assert calls == [["first"]]
    assert output.read_bytes() == b"previous success"
    assert not compile_root.exists()


def test_service_status_cancel_and_reuse(tmp_path):
    entered = Event()
    release = Event()

    class Manager:
        def build(self, *args, cancellation, **kwargs):
            entered.set()
            assert release.wait(5)
            return BuildResult(not cancellation.requested, False, cancelled=cancellation.requested)

    service = BuildService(Manager())
    worker = Thread(target=service.build, args=(Program.create_default(), tmp_path))
    worker.start()
    try:
        assert entered.wait(5)
        with pytest.raises(ValueError, match="已有构建"):
            service.build(Program.create_default(), tmp_path)
        service.cancel()
        assert service.task.status == BuildStatus.CANCELLING
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert service.task.status == BuildStatus.CANCELLED
    service.build(Program.create_default(), tmp_path)
    service.cancel()
    assert service.task.status == BuildStatus.SUCCEEDED


def test_main_window_execution_state_includes_agent_build_check():
    from types import SimpleNamespace

    from ui.debug_mixin import DebugMixin

    class Window(DebugMixin):
        pass

    window = Window()
    window.process_runner = SimpleNamespace(active=False)
    window.debug_service = SimpleNamespace(transition=None)
    window.debug_session = None
    window._build_task_active = False
    window.build_service = SimpleNamespace(task=BuildTask(BuildStatus.RUNNING, 0.0, 0.0))
    assert window._execution_active()

    window.build_service.task = BuildTask(BuildStatus.SUCCEEDED, 0.0, 0.0)
    assert not window._execution_active()


def test_publication_boundary_rejects_late_cancel():
    token = CancellationToken()
    token.seal()
    assert not token.request()
    token.check()


def test_cancel_terminates_compiler_descendant(tmp_path):
    """真实启动父子进程，取消后子进程不能继续写心跳。"""
    marker = tmp_path / "heartbeat"
    child_code = (
        "import time\nfrom pathlib import Path\n"
        f"p = Path({str(marker)!r})\n"
        "while True:\n p.write_text(str(time.time()))\n time.sleep(0.05)\n"
    )
    parent_code = (
        "import subprocess,sys,time\n"
        f"p = subprocess.Popen([sys.executable, '-c', {child_code!r}])\n"
        "p.wait()\n"
    )
    token = CancellationToken()
    errors = []

    def run():
        try:
            ProcessExecutor().run([sys.executable, "-c", parent_code], cwd=tmp_path,
                                  env=dict(os.environ), timeout=5, cancellation=token)
        except BuildCancelled:
            errors.append("cancelled")

    worker = Thread(target=run)
    worker.start()
    try:
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert marker.exists()
    finally:
        token.request()
        worker.join(5)
    assert not worker.is_alive()
    assert errors == ["cancelled"]
    # taskkill /T 与最后一次心跳写入可能重叠：允许有限收敛窗口（上限 1s），
    # 但要求连续两个心跳周期不再更新，且之后仍保持稳定。
    # 这样验证的是"进程树确已终止"，而非"取消瞬间没有排队的最后一次写入"。
    deadline = time.monotonic() + 1.0
    stable_periods = 0
    timestamp = marker.stat().st_mtime_ns
    while time.monotonic() < deadline:
        time.sleep(0.05)
        current = marker.stat().st_mtime_ns
        stable_periods = stable_periods + 1 if current == timestamp else 0
        timestamp = current
        if stable_periods >= 2:
            break
    else:
        pytest.fail("取消后心跳仍在持续写入，进程树未被终止")
    time.sleep(0.2)
    assert marker.stat().st_mtime_ns == timestamp


def test_qt_worker_cancel_before_start(qtbot, tmp_path):
    from ui.build_mixin import _BuildWorker

    worker = _BuildWorker(BuildService(), Program.create_default(), tmp_path,
                          BuildConfiguration(auto_toolchain=False), "build")
    worker.requestInterruption()
    try:
        with qtbot.waitSignal(worker.completed, timeout=5000) as signal:
            worker.start()
        assert signal.args[0].cancelled
    finally:
        assert worker.wait(5000)


def test_cancelled_debug_build_does_not_launch():
    from types import SimpleNamespace

    from ui.debug_mixin import DebugMixin

    messages = []
    cleared = []
    window = SimpleNamespace(_launch_after_build=True, _start_debug_after_build=True,
                             _clear_pending_debug=lambda: cleared.append(True), output_message=messages.append)
    DebugMixin._finish_debug_build(window, BuildResult(False, False, cancelled=True))
    assert not window._launch_after_build and not window._start_debug_after_build
    assert cleared and "取消" in messages[0]


def test_timeout_preserves_diagnostics_and_previous_artifact(tmp_path):
    class Executor:
        def run(self, command, **kwargs):
            raise subprocess.TimeoutExpired(command, 1, output="编译器最后一条诊断".encode())

    workspace = tmp_path / ".compile"
    workspace.mkdir()
    output = tmp_path / "target.exe"
    output.write_bytes(b"old")
    result = BuildManager(executor=Executor())._run_compile(
        BuildConfiguration(), tmp_path, tmp_path, workspace, [["compiler"]], [],
        output, workspace / output.name, [],
    )
    assert not result.success and not result.cancelled
    assert "编译器最后一条诊断" in result.output
    assert output.read_bytes() == b"old"
    assert not workspace.exists()


def test_failed_workspace_preparation_cleans_partial_files(tmp_path):
    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False)
    _source, build_dir = configuration.resolve_directories(tmp_path)
    with pytest.raises(FileNotFoundError):
        manager._prepare_compile_workspace(Program.create_default(), configuration, tmp_path,
                                           build_dir, [], [tmp_path / "missing.cpp"])
    assert not list(tmp_path.rglob(".compile"))


def test_late_stop_after_publication_still_prevents_debug_launch():
    from types import SimpleNamespace

    from ui.debug_mixin import DebugMixin

    messages = []
    window = SimpleNamespace(_launch_after_build=True, _start_debug_after_build=True,
                             _build_worker=SimpleNamespace(stop_requested=True),
                             _clear_pending_debug=lambda: None, output_message=messages.append)
    DebugMixin._finish_debug_build(window, BuildResult(True, False))
    assert not window._launch_after_build and not window._start_debug_after_build
    assert "停止自动启动" in messages[0]


def test_shutdown_build_worker_without_active_task():
    """无线程时 shutdown 是幂等的，并复位构建状态标志。"""
    from types import SimpleNamespace

    from ui.build_mixin import BuildMixin

    window = SimpleNamespace(_build_worker=None, _build_task_active=True)
    assert BuildMixin._shutdown_build_worker(window)
    assert window._build_worker is None and not window._build_task_active


def test_shutdown_build_worker_timeout_keeps_window():
    """清理超时不得释放运行中的 QThread 宿主引用。"""
    from types import SimpleNamespace

    from ui.build_mixin import BuildMixin

    interrupted = []

    def wait(_timeout):
        return False

    worker = SimpleNamespace(isRunning=lambda: True, requestInterruption=lambda: interrupted.append(True),
                             wait=wait)
    window = SimpleNamespace(_build_worker=worker, _build_task_active=True)
    assert not BuildMixin._shutdown_build_worker(window, timeout_ms=10)
    assert interrupted and window._build_worker is worker and window._build_task_active


def test_shutdown_build_worker_waits_and_releases(qtbot, tmp_path):
    """真实 QThread 结束后，shutdown 等待并释放引用，不依赖事件循环投递 deleteLater。"""
    from types import SimpleNamespace

    from ui.build_mixin import BuildMixin, _BuildWorker

    window = SimpleNamespace(_build_worker=None, _build_task_active=False)
    worker = _BuildWorker(BuildService(), Program.create_default(), tmp_path,
                          BuildConfiguration(auto_toolchain=False), "build")
    worker.requestInterruption()
    window._build_worker = worker
    window._build_task_active = True
    with qtbot.waitSignal(worker.finished, timeout=5000):
        worker.start()
    assert BuildMixin._shutdown_build_worker(window)
    assert window._build_worker is None and not window._build_task_active
    assert not worker.isRunning()
