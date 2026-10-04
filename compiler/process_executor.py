"""编译后端共享的可取消进程执行器，不依赖 Qt。"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic


class BuildCancelled(Exception):
    """任务收到取消请求，调用方负责回收暂存资源。"""


class CancellationToken:
    """每次任务独占令牌；发布开始后不再接受取消。"""

    def __init__(self, linked_event: threading.Event | None = None) -> None:
        self._event = threading.Event()
        self._linked_event = linked_event
        self._lock = threading.Lock()
        self._sealed = False

    def request(self) -> bool:
        with self._lock:
            if self._sealed:
                return False
            self._event.set()
            return True

    @property
    def requested(self) -> bool:
        if self._sealed:
            return False
        return self._event.is_set() or (self._linked_event is not None and self._linked_event.is_set())

    def check(self) -> None:
        if self.requested:
            raise BuildCancelled("构建已取消。")

    def seal(self) -> None:
        """原子划定发布边界，避免已取消的任务仍覆盖成功产物。"""
        with self._lock:
            self.check()
            self._sealed = True


def terminate_process_tree(process: subprocess.Popen[str]) -> None:
    """在工作线程终止进程树，所有等待都有上限。"""
    if os.name == "nt":
        if process.poll() is None:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, timeout=1.0, check=False,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (OSError, subprocess.SubprocessError):
                pass
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)  # type: ignore[attr-defined]  # 仅 POSIX 分支使用
        except ProcessLookupError:
            pass
    if process.poll() is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
    process.wait(timeout=2.0)


class ProcessExecutor:
    """顺序命令执行的进程边界，支持启动前和运行中取消。"""

    def run(
        self, command: list[str], *, cwd: Path, env: dict[str, str], timeout: float,
        cancellation: CancellationToken | None = None,
    ) -> subprocess.CompletedProcess[str]:
        token = cancellation or CancellationToken()
        token.check()
        # 临时文件避免大输出堵住管道，也避免后代继承管道导致 Windows
        # communicate 的读取线程在超时后仍等待 EOF；退出时自动删除。
        with TemporaryFile() as output:
            process = subprocess.Popen(
                command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT,
                text=True, start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            deadline = monotonic() + timeout
            try:
                while True:
                    token.check()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        output.seek(0)
                        raise subprocess.TimeoutExpired(command, timeout, output=output.read())
                    try:
                        process.wait(timeout=min(0.05, remaining))
                        token.check()
                        output.seek(0)
                        stdout = output.read().decode("utf-8", errors="replace")
                        return subprocess.CompletedProcess(command, process.returncode, stdout, "")
                    except subprocess.TimeoutExpired:
                        continue
            except BaseException as error:
                try:
                    terminate_process_tree(process)
                except (OSError, subprocess.SubprocessError) as cleanup_error:
                    if hasattr(error, "add_note"):
                        error.add_note(f"进程清理失败：{cleanup_error}")
                raise
