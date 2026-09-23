"""进程队列的参数拒绝、失败恢复和后续重用。"""

import os
import subprocess
import sys
from unittest.mock import Mock

import pytest

from ui.process_runner import ProcessRunner


@pytest.mark.parametrize("commands", [
    [], [[]], [[" "]], [[123]], [[sys.executable, 123]],
    [[sys.executable, "bad\0argument"]], ["python"], "python",
])
def test_invalid_commands_leave_runner_idle(qapp, tmp_path, commands):
    runner = ProcessRunner()
    changes = []
    runner.active_changed.connect(changes.append)

    with pytest.raises(ValueError):
        runner.start(commands, tmp_path, {})

    assert not runner.active
    assert not changes
    assert not runner._commands


def test_queue_stops_on_failure_and_can_run_again(qtbot, tmp_path):
    runner = ProcessRunner()
    started = []
    output = []
    runner.command_started.connect(started.append)
    runner.output.connect(output.append)
    commands = [
        [sys.executable, "-c", "print('first'); raise SystemExit(2)"],
        [sys.executable, "-c", "print('must-not-run')"],
    ]
    try:
        with qtbot.waitSignal(runner.finished, timeout=5000) as failed:
            runner.start(commands, tmp_path, dict(os.environ))
        assert failed.args == [False, False]
        assert len(started) == 1
        assert "must-not-run" not in "".join(output)

        with qtbot.waitSignal(runner.finished, timeout=5000) as succeeded:
            runner.start([[sys.executable, "-c", "print('reused')"]], tmp_path, dict(os.environ))
        assert succeeded.args == [True, False]
        assert "reused" in "".join(output)
        assert not runner.active
    finally:
        runner.shutdown()


def test_queue_runs_commands_in_order(qtbot, tmp_path):
    runner = ProcessRunner()
    started = []
    output = []
    runner.command_started.connect(started.append)
    runner.output.connect(output.append)
    commands = [[sys.executable, "-c", f"print('queue-{index}')"] for index in range(3)]
    try:
        with qtbot.waitSignal(runner.finished, timeout=5000) as finished:
            runner.start(commands, tmp_path, dict(os.environ))
        assert finished.args == [True, False]
        text = "".join(output)
        assert text.index("queue-0") < text.index("queue-1") < text.index("queue-2")
        assert len(started) == 3
        assert not runner.active
    finally:
        runner.shutdown()


def test_missing_executable_finishes_once(qtbot, tmp_path):
    runner = ProcessRunner()
    results = []
    runner.finished.connect(lambda *args: results.append(args))
    try:
        with qtbot.waitSignal(runner.finished, timeout=5000):
            runner.start([[str(tmp_path / "missing.exe")]], tmp_path, {})
        assert results == [(False, False)]
        assert runner.last_error
        assert not runner.active
    finally:
        runner.shutdown()


@pytest.mark.parametrize("failure", [OSError("工具缺失"), subprocess.TimeoutExpired("taskkill", 0.5)])
def test_stop_retains_kill_timer_when_taskkill_fails(qapp, monkeypatch, failure):
    runner = ProcessRunner()
    runner.process = Mock()
    runner.process.processId.return_value = 123
    runner.active = True
    runner._commands.append(["未开始的后续命令"])
    monkeypatch.setattr("ui.process_runner.sys.platform", "win32")
    taskkill = Mock(side_effect=failure)
    monkeypatch.setattr("ui.process_runner.subprocess.run", taskkill)
    try:
        runner.stop()
        assert runner._cancelled
        assert not runner._commands
        assert runner.stop_timer.isActive()
        assert taskkill.call_args.kwargs["timeout"] == 0.5
    finally:
        runner.stop_timer.stop()
        runner.active = False
