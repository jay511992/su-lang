"""调试器清理与单次断点迭代器的回归验证。"""

import subprocess
from unittest.mock import Mock

import pytest

from debug.session import DebugState, MiDebuggerSession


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
