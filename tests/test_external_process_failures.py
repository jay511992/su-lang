"""编译、运行与调试外部进程失败场景测试。"""

import subprocess

import pytest

from compiler.build_manager import BuildManager
from debug.session import DebugState, MiDebuggerSession
from debug.source_map import SourceMap
from services.debug_service import DebugService, DebugTarget
from ui.process_runner import ProcessRunner


def test_compile_timeout_returns_failure_and_cleans_workspace(tmp_path, monkeypatch):
    """验证编译超时会清理临时工作区并返回可读错误。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(["g++"], 1)),
    )

    result = manager._run_compile(
        type("Config", (), {"environment": {}, "process_timeout": 1})(),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [["g++", "main.cpp"]],
        [],
        tmp_path / "build" / "app.exe",
        compile_root / "app.exe",
        [],
    )

    assert result.success is False
    assert "超过 1 秒" in result.output
    assert not compile_root.exists()


def test_compile_start_failure_returns_failure_and_cleans_workspace(tmp_path, monkeypatch):
    """验证编译器无法启动时不会保留临时文件。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("missing compiler")),
    )

    result = manager._run_compile(
        type("Config", (), {"environment": {}, "process_timeout": 1})(),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [["g++", "main.cpp"]],
        [],
        tmp_path / "build" / "app.exe",
        compile_root / "app.exe",
        [],
    )

    assert result.success is False
    assert "无法启动 C++ 编译器" in result.output
    assert not compile_root.exists()


def test_process_runner_failed_to_start_resets_active_state(qtbot, tmp_path):
    """验证普通运行进程启动失败后恢复空闲状态。"""
    runner = ProcessRunner()
    finished = []
    runner.finished.connect(lambda success, cancelled: finished.append((success, cancelled)))

    runner.start([[str(tmp_path / "missing-program.exe")]], tmp_path, {})
    qtbot.waitUntil(lambda: bool(finished), timeout=3000)

    assert finished == [(False, False)]
    assert runner.active is False
    assert runner.last_error


def test_mi_debugger_start_failure_sets_failed_state(tmp_path, monkeypatch):
    """验证调试器无法启动时会转换异常并标记失败。"""
    session = MiDebuggerSession("missing-gdb")
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("not found")),
    )

    with pytest.raises(ValueError, match="无法启动调试器"):
        session.start("app.exe", [], tmp_path, {})

    assert session.process is None
    assert session.state == DebugState.FAILED


def test_mi_command_timeout_raises_clear_error(monkeypatch):
    """验证 MI 命令超时返回明确错误。"""

    class Input:
        def write(self, _value):
            return None

        def flush(self):
            return None

    session = MiDebuggerSession()
    session.process = type("Process", (), {"stdin": Input()})()
    monkeypatch.setattr(session._events, "get", lambda **_kwargs: (_ for _ in ()).throw(Exception()))
    # 队列空异常必须走生产代码的超时转换路径。
    monkeypatch.setattr(session._events, "get", lambda **_kwargs: (_ for _ in ()).throw(__import__("queue").Empty()))

    with pytest.raises(TimeoutError, match="调试器响应超时"):
        session._command("-exec-run")


def test_debug_service_closes_session_after_start_failure(tmp_path):
    """验证调试初始化失败后关闭会话，避免遗留后台进程。"""

    class FailingSession:
        def __init__(self, _debugger):
            self.closed = False

        def start(self, *_args):
            raise TimeoutError("startup timeout")

        def close(self):
            self.closed = True

    created = []

    def factory(debugger):
        session = FailingSession(debugger)
        created.append(session)
        return session

    service = DebugService(object(), session_factory=factory)
    target = DebugTarget("app.exe", "gdb.exe", [], tmp_path, {}, SourceMap(), [])

    with pytest.raises(TimeoutError, match="startup timeout"):
        service.start(target)

    assert service.session is None
    assert created[0].closed is True
