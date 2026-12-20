"""编译后端共享的可取消进程执行器，不依赖 Qt。"""

from __future__ import annotations

import locale
import os
import signal
import subprocess
import threading
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import Any


class BuildCancelled(Exception):
    """任务收到取消请求，调用方负责回收暂存资源。"""


def _windows_code_page(kind: str) -> str:
    """读取 Windows 当前 ANSI/OEM 代码页，用于解码本地化编译器输出。"""
    if os.name != "nt":
        return ""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        code_page = (
            kernel32.GetACP() if kind == "acp" else kernel32.GetOEMCP()
        )
    except (AttributeError, OSError, ValueError):
        return ""
    return f"cp{int(code_page)}" if code_page else ""


@lru_cache(maxsize=1)
def _output_encodings() -> tuple[str, ...]:
    """按可能性排列子进程输出编码，优先 UTF-8，再回退到系统代码页。"""
    candidates = [
        "utf-8-sig",
        locale.getpreferredencoding(False),
        _windows_code_page("acp"),
        _windows_code_page("oem"),
        "gb18030",
        "utf-8",
    ]
    encodings: list[str] = []
    seen: set[str] = set()
    for encoding in candidates:
        normalized = encoding.strip() if encoding else ""
        if not normalized:
            continue
        key = normalized.casefold()
        if key in seen:
            continue
        seen.add(key)
        encodings.append(normalized)
    return tuple(encodings)


def decode_process_output(data: bytes | str | None) -> str:
    """解码编译器/构建工具输出，避免中文 Windows 下 GBK 错误信息乱码。

    编译器通常按当前 ANSI 代码页（简体中文为 cp936）向重定向文件写入
    错误信息，而 IDE 之前一律按 UTF-8 解码，导致中文变成替换字符。这里
    先尝试 UTF-8，再按系统区域设置和 Windows 代码页严格解码，最后才用
    替换字符兜底，保证英文/UTF-8 输出不受影响。
    """
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    raw = bytes(data)
    if not raw:
        return ""
    for encoding in _output_encodings():
        try:
            return raw.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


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


def terminate_process_tree(process: subprocess.Popen[Any]) -> None:
    """在工作线程终止进程树，所有等待都有上限；只使用进程句柄，与输出流类型无关。"""
    if os.name == "nt":
        if process.poll() is None:
            # taskkill /T 需要枚举后代；高负载下首次调用可能未覆盖刚派生的子进程。
            # 重试一次并确认直接子进程退出，最后仍交由 kill/wait 兜底。
            for _attempt in range(2):
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        capture_output=True, timeout=1.0, check=False,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                try:
                    process.wait(timeout=0.15)
                except subprocess.TimeoutExpired:
                    pass
                if process.poll() is not None:
                    break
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
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            deadline = monotonic() + timeout
            try:
                while True:
                    token.check()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        output.seek(0)
                        raise subprocess.TimeoutExpired(
                            command, timeout, output=decode_process_output(output.read()),
                        )
                    try:
                        process.wait(timeout=min(0.01, remaining))
                        token.check()
                        output.seek(0)
                        stdout = decode_process_output(output.read())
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

    def run_batch(
        self,
        commands: list[list[str]],
        *,
        cwd: Path,
        env: dict[str, str],
        timeout: float,
        cancellation: CancellationToken | None = None,
        max_workers: int | None = None,
    ) -> list[tuple[list[str], subprocess.CompletedProcess[str] | Exception]]:
        """并行执行多条独立命令，收集每个命令的结果或异常。

        使用 ``ThreadPoolExecutor`` 并行调度；在 Windows 上每个任务启动一个
        Python 线程再 ``subprocess.Popen``，避开 GIL 对实际 clang++ 进程的
        影响。所有命令共用工作目录和环境。

        Args:
            commands: 待执行的命令列表，每条为一个 argv 数组。
            cwd: 命令的工作目录。
            env: 命令的环境变量。
            timeout: 单条命令的超时（秒）。
            cancellation: 取消令牌；任何线程检测到请求后，剩余任务直接抛出
                ``BuildCancelled``，已启动的进程仍会被 ``terminate_process_tree``
                清理。
            max_workers: 并行线程数；None 时取 ``os.cpu_count()`` 与命令数的较小值。

        Returns:
            与 ``commands`` 同序的结果列表，每项为 ``(command, result_or_exception)``。
            成功时 result 为 ``CompletedProcess``，失败时为 ``Exception`` 子类。
        """
        if not commands:
            return []
        token = cancellation or CancellationToken()
        token.check()
        workers = max_workers or min(len(commands), os.cpu_count() or 2)
        _Result = tuple[list[str], subprocess.CompletedProcess[str] | Exception]
        results: list[_Result | None] = [None] * len(commands)

        # 延迟导入避免模块初始化时的额外开销。
        from concurrent.futures import ThreadPoolExecutor, as_completed

        def _run_one(index: int, command: list[str]) -> tuple[int, subprocess.CompletedProcess[str] | Exception]:
            try:
                return index, self.run(command, cwd=cwd, env=env, timeout=timeout, cancellation=token)
            except BuildCancelled:
                # 取消令牌必须穿透线程池直接中断外层；不包装成返回值。
                raise
            except Exception as exc:  # noqa: BLE001 — 并行执行中统一捕获普通异常
                return index, exc

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_run_one, i, cmd): i for i, cmd in enumerate(commands)}
            for future in as_completed(futures):
                token.check()
                _index, outcome = future.result()
                results[_index] = (commands[_index], outcome)

        # 保证顺序输出，未填充的位置说明对应任务因取消被跳过。
        final: list[_Result] = []
        for i, slot in enumerate(results):
            if slot is None:
                final.append((commands[i], BuildCancelled("并行批次被取消。")))
            else:
                final.append(slot)
        return final
