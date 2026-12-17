from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class DebugState(str, Enum):
    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPED = "stopped"
    EXITED = "exited"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class DebugEvent:
    kind: str
    payload: dict[str, str] = field(default_factory=dict)


class DebugSession:
    """Debugger protocol boundary used by UI; implementations must not own AST state."""

    state: DebugState = DebugState.IDLE

    def start(self, executable: str | Path, arguments: list[str], working_directory: str | Path,
              environment: dict[str, str], breakpoints: Iterable[tuple[str, int]] = ()) -> None:
        raise NotImplementedError

    def continue_execution(self) -> None:
        raise NotImplementedError

    def pause(self) -> None:
        raise NotImplementedError

    def step_over(self) -> None:
        raise NotImplementedError

    def step_into(self) -> None:
        raise NotImplementedError

    def step_out(self) -> None:
        raise NotImplementedError

    def restart(self) -> None:
        raise NotImplementedError

    def evaluate(self, expression: str) -> str:
        raise NotImplementedError

    def set_value(self, expression: str, value: str) -> None:
        raise NotImplementedError

    def list_variables(self) -> list[tuple[str, str]]:
        raise NotImplementedError

    def list_frames(self) -> list[dict[str, str]]:
        raise NotImplementedError

    def add_breakpoint(self, source_file: str, line: int) -> str:
        raise NotImplementedError

    def remove_breakpoint(self, breakpoint_number: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def poll_events(self) -> list[DebugEvent]:
        return []


class MiDebuggerSession(DebugSession):
    """Minimal GDB/LLDB MI session with real break/step/evaluate/set-value commands."""

    def __init__(self, debugger: str = "gdb"):
        self.debugger = debugger
        self.process: subprocess.Popen[str] | None = None
        self.state = DebugState.IDLE
        self._token = 0
        self._events: queue.Queue[str] = queue.Queue()
        # MI command responses and inferior output share one stream. A fast
        # console program can print and exit before the command token arrives;
        # keep asynchronous records read while waiting for that token.
        self._deferred_events: list[str] = []
        self._reader: threading.Thread | None = None
        self._breakpoint_numbers: dict[tuple[str, int], str] = {}
        self._breakpoint_errors: list[tuple[str, int, str]] = []
        self.working_directory: Path = Path.cwd()
        # 保护 state 和 process 在主线程与读取线程之间的竞态。
        self._lock = threading.Lock()

    def start(self, executable, arguments, working_directory, environment, breakpoints=()) -> None:
        if self.process is not None:
            raise ValueError("调试会话已经启动")
        with self._lock:
            self.state = DebugState.STARTING
        self.working_directory = Path(working_directory).resolve()
        # 断点来源可能是生成器；后续需要扫描目录并逐项下发，必须先物化，
        # 避免前一次遍历耗尽迭代器后实际没有安装任何断点。
        breakpoint_list = list(breakpoints)
        try:
            self.process = subprocess.Popen([self.debugger, "--interpreter=mi2"], cwd=Path(working_directory), env=environment,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            text=True, encoding="utf-8", errors="replace", bufsize=1)
        except OSError as error:
            self.process = None
            with self._lock:
                self.state = DebugState.FAILED
            raise ValueError(f"无法启动调试器：{error}") from error
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        # 尽早关闭交互确认、分页和在线符号拉取，避免 GDB 在启动阶段阻塞。
        setup_commands = ("-gdb-set confirm off", "-gdb-set pagination off",
                          "-gdb-set debuginfod enabled off",
                          # 关闭独立控制台，让被调试程序 stdout 进入 MI 管道，
                          # 由 IDE 底部输出框统一接收显示。
                          "-gdb-set new-console off")
        for setup in setup_commands:
            try:
                self._command(setup)
            except (ValueError, TimeoutError):
                pass
        executable_path = self._debugger_path(executable, working_directory)
        self._startup_command(f"-file-exec-and-symbols {self._quote(executable_path)}")
        self._breakpoint_numbers.clear()
        self._breakpoint_errors.clear()
        # 绝对源码路径由外部调用方直接传入时，补充其目录供 GDB 查找。IDE
        # 自身传入的是 DWARF 中登记的 ASCII 相对路径，无需按进程目录展开。
        source_directories: list[str] = []
        for source_file, _line in breakpoint_list:
            source_path = Path(source_file)
            if source_path.is_absolute():
                parent = str(source_path.parent)
                if parent not in source_directories:
                    source_directories.append(parent)
        if source_directories:
            try:
                self._command(f"-environment-directory {self._quote(os.pathsep.join(source_directories))}")
            except (ValueError, TimeoutError):
                pass
        for source_file, line in breakpoint_list:
            try:
                path = self._breakpoint_location(source_file, self.working_directory)
                response = self._command(f"-break-insert {self._quote(f'{path}:{line}')}")
                for line_text in response:
                    number = self._mi_field(line_text, "number")
                    if number:
                        self._breakpoint_numbers[(source_file, line)] = number
                        break
                if (source_file, line) not in self._breakpoint_numbers:
                    self._breakpoint_errors.append((str(source_file), line, "GDB 未返回断点编号"))
            except (ValueError, TimeoutError) as error:
                self._breakpoint_errors.append((str(source_file), line, str(error)))
        self._startup_command("-exec-arguments " + " ".join(self._quote(item) for item in arguments))
        # Keep MI textual records in UTF-8 so Chinese program output is not
        # converted through the active Windows ANSI code page.
        try:
            self._command("-gdb-set charset UTF-8")
            self._command("-gdb-set target-charset UTF-8")
        except (ValueError, TimeoutError):
            pass
        self._startup_command("-exec-run")
        with self._lock:
            self.state = DebugState.RUNNING

    def _startup_command(self, command: str) -> list[str]:
        """启动阶段失败时立即关闭已创建的调试器进程，避免遗留子进程。"""
        try:
            return self._command(command)
        except (OSError, ValueError, TimeoutError):
            self.close()
            raise

    def _read_output(self) -> None:
        assert self.process and self.process.stdout
        for line in self.process.stdout:
            self._events.put(line.rstrip("\r\n"))

    def _command(self, command: str, wait: bool = True) -> list[str]:
        if self.process is None or self.process.stdin is None:
            raise ValueError("调试会话未启动")
        self._token += 1
        token = self._token
        try:
            self.process.stdin.write(f"{token}{command}\n")
            self.process.stdin.flush()
        except (OSError, BrokenPipeError) as error:
            with self._lock:
                self.state = DebugState.FAILED
            raise ValueError("调试器进程已断开") from error
        if not wait:
            return []
        response: list[str] = []
        while True:
            try:
                line = self._events.get(timeout=10)
            except queue.Empty as error:
                raise TimeoutError("调试器响应超时") from error
            response.append(line)
            if line.startswith(f"{token}^"):
                if "^error" in line:
                    raise ValueError(self._mi_field(line, "msg") or line)
                return response
            self._deferred_events.append(line)

    def _async(self, command: str) -> None:
        self._command(command, wait=False)

    def continue_execution(self) -> None:
        self._async("-exec-continue")
        with self._lock:
            self.state = DebugState.RUNNING

    def poll_events(self) -> list[DebugEvent]:
        events: list[DebugEvent] = []
        pending = self._deferred_events
        self._deferred_events = []
        for line in pending:
            self._parse_event_line(line, events)
        while True:
            try:
                line = self._events.get_nowait()
            except queue.Empty:
                break
            self._parse_event_line(line, events)
        with self._lock:
            process = self.process
            state = self.state
        if process is not None and process.poll() is not None and state not in {DebugState.EXITED, DebugState.FAILED}:
            with self._lock:
                self.state = DebugState.EXITED
            events.append(DebugEvent("exited", {"exit-code": str(process.returncode)}))
        return events

    def _parse_event_line(self, line: str, events: list[DebugEvent]) -> None:
        if line.startswith("[调试输出] "):
            # Windows GDB 也会将被调试程序的 stdout 直接写到 MI 管道。
            events.append(DebugEvent("output", {"text": line}))
        elif "*stopped" in line or "=thread-group-exited" in line:
            if "*stopped" in line:
                payload = {}
                for key in ("reason", "thread-id", "frame", "fullname", "line", "func", "signal-name"):
                    value = self._mi_field(line, key)
                    if value:
                        payload[key] = value
                reason = payload.get("reason", "")
                if reason.startswith("exited") or reason == "exited-normally":
                    with self._lock:
                        if self.state != DebugState.EXITED:
                            self.state = DebugState.EXITED
                            events.append(DebugEvent("exited", payload))
                else:
                    with self._lock:
                        self.state = DebugState.STOPPED
                    events.append(DebugEvent("stopped", payload))
            else:
                with self._lock:
                    if self.state == DebugState.EXITED:
                        return
                    self.state = DebugState.EXITED
                payload = {}
                exit_code = self._mi_field(line, "exit-code")
                if exit_code:
                    payload["exit-code"] = exit_code
                events.append(DebugEvent("exited", payload))
        elif "*running" in line:
            with self._lock:
                self.state = DebugState.RUNNING
            events.append(DebugEvent("running"))
        elif '~"' in line or '@"' in line:
            marker = '@"' if '@"' in line else '~"'
            text = self._mi_stream_text(line, marker)
            if marker == '@"' or "[调试输出] " in text:
                events.append(DebugEvent("output", {"text": text}))
            else:
                events.append(DebugEvent("console", {"text": text}))
        elif "^error" in line and not line.startswith(("*", "=", "~", "@")):
            msg = self._mi_field(line, "msg")
            if msg:
                events.append(DebugEvent("error", {"message": msg}))

    def pause(self) -> None:
        self._async("-exec-interrupt")
        with self._lock:
            self.state = DebugState.STOPPED

    def step_over(self) -> None:
        self._async("-exec-next")
        with self._lock:
            self.state = DebugState.RUNNING

    def step_into(self) -> None:
        self._async("-exec-step")
        with self._lock:
            self.state = DebugState.RUNNING

    def step_out(self) -> None:
        self._async("-exec-finish")
        with self._lock:
            self.state = DebugState.RUNNING

    def evaluate(self, expression: str) -> str:
        response = self._command(f"-data-evaluate-expression {self._quote(expression)}")
        return self._mi_field(next((line for line in response if "^done" in line), ""), "value")

    def set_value(self, expression: str, value: str) -> None:
        self._command(f"-gdb-set var {expression}={value}")

    def list_variables(self) -> list[tuple[str, str]]:
        response = self._command("-stack-list-variables --all-values")
        values: list[tuple[str, str]] = []
        for line in response:
            for match in re.finditer(r'name="((?:\\.|[^"\\])*)",value="((?:\\.|[^"\\])*)"', line):
                name = self._decode_mi_string(match.group(1))
                value = self._decode_mi_string(match.group(2))
                values.append((name, value))
        return values

    def add_breakpoint(self, source_file: str, line: int) -> str:
        """向运行中的调试器插入断点，返回 GDB 分配的断点编号。"""
        path = self._breakpoint_location(source_file, self.working_directory)
        response = self._command(f"-break-insert {self._quote(f'{path}:{line}')}")
        for line_text in response:
            number = self._mi_field(line_text, "number")
            if number:
                return number
        return ""

    def remove_breakpoint(self, breakpoint_number: str) -> None:
        """按 GDB 断点编号删除断点。"""
        self._command(f"-break-delete {breakpoint_number}")

    def enable_breakpoint(self, breakpoint_number: str) -> None:
        """启用指定编号的断点。"""
        self._command(f"-break-enable {breakpoint_number}")

    def disable_breakpoint(self, breakpoint_number: str) -> None:
        """禁用指定编号的断点。"""
        self._command(f"-break-disable {breakpoint_number}")

    def list_frames(self) -> list[dict[str, str]]:
        """获取当前线程的调用栈，返回帧列表（level/func/file/line）。"""
        response = self._command("-stack-list-frames")
        frames: list[dict[str, str]] = []
        for line_text in response:
            for match in re.finditer(r'frame=\{(.*?)\}', line_text):
                frame_text = match.group(1)
                frame: dict[str, str] = {}
                for key in ("level", "func", "file", "fullname", "line"):
                    value = self._mi_field(frame_text, key)
                    if value:
                        frame[key] = value
                if frame:
                    frames.append(frame)
        return frames

    def select_frame(self, level: int) -> None:
        """选择调用栈中指定层级的帧。"""
        self._command(f"-stack-select-frame {level}")

    def list_threads(self) -> list[dict[str, str]]:
        """获取所有线程列表，返回线程信息（id/frame）。"""
        response = self._command("-thread-list-ids")
        threads: list[dict[str, str]] = []
        for line_text in response:
            for match in re.finditer(r'id="(\d+)"', line_text):
                thread_id = match.group(1)
                threads.append({"id": thread_id})
        return threads

    def restart(self) -> None:
        """重新运行程序，保留已设置的断点。"""
        with self._lock:
            running = self.state == DebugState.RUNNING
        if running:
            self._async("-exec-interrupt")
        self._command("-exec-run")
        with self._lock:
            self.state = DebugState.RUNNING

    def close(self) -> None:
        with self._lock:
            if self.process is None:
                self.state = DebugState.EXITED
                return
            process = self.process
            self.process = None
        try:
            if process.stdin:
                process.stdin.write("-gdb-exit\n")
                process.stdin.flush()
        except (OSError, BrokenPipeError):
            pass
        try:
            if os.name == "nt" and process.pid:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               capture_output=True, check=False, timeout=0.5)
            else:
                process.terminate()
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            try:
                process.kill()
                process.wait(timeout=0.5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        for stream in (process.stdin, process.stdout, process.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        # 等待读取线程退出，避免 close 后 reader 仍访问已关闭的 stdout。
        reader = self._reader
        if reader is not None and reader.is_alive():
            reader.join(timeout=0.5)
        with self._lock:
            self.state = DebugState.EXITED

    @staticmethod
    def terminate_process_tree(pid: int, timeout: float = 0.8) -> None:
        """Best-effort, non-blocking cleanup for a stale debugger tree."""
        if not pid:
            return
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                               capture_output=True, check=False, timeout=timeout)
            else:
                os.kill(pid, 15)
        except (OSError, subprocess.SubprocessError):
            pass

    @staticmethod
    def _quote(value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    @staticmethod
    def _relative_ascii_path(
        value: str | Path,
        working_directory: str | Path,
        *,
        normalize_fallback: bool = False,
    ) -> str:
        """将路径转换为调试器可接受的 ASCII 相对路径。

        参数：
            value: 待转换的文件路径。
            working_directory: 调试器工作目录。
            normalize_fallback: 无法相对化时是否统一使用正斜杠。
        返回：
            ASCII 相对路径，或保留语义的原始路径。
        """
        path = Path(value)
        cwd = Path(working_directory).resolve()
        try:
            relative = os.path.relpath(path.resolve(), cwd)
            if relative.isascii():
                return relative.replace("\\", "/")
        except (OSError, ValueError):
            pass
        fallback = str(value)
        return fallback.replace("\\", "/") if normalize_fallback else fallback

    @staticmethod
    def _debugger_path(value: str | Path, working_directory: str | Path) -> str:
        """为 MinGW GDB 的 MI 命令返回可用的调试目标路径。"""
        return MiDebuggerSession._relative_ascii_path(value, working_directory)

    @staticmethod
    def _breakpoint_path(value: str | Path, working_directory: str | Path) -> str:
        """返回 DWARF 可识别的源码身份，并统一使用正斜杠。"""
        del working_directory
        return str(value).replace("\\", "/")

    @staticmethod
    def _breakpoint_location(value: str | Path, working_directory: str | Path = ".") -> str:
        """返回保留相对目录的 GDB 源文件身份，避免同名文件断点冲突。"""
        return MiDebuggerSession._breakpoint_path(value, working_directory)

    @staticmethod
    def _mi_field(line: str, name: str) -> str:
        match = re.search(rf'{name}="((?:\\.|[^"\\])*)"', line)
        if not match:
            return ""
        return MiDebuggerSession._decode_mi_string(match.group(1))

    @staticmethod
    def _mi_stream_text(line: str, marker: str | None = None) -> str:
        """解析 GDB MI 的 console/target 流记录，兼容 token 前缀。"""
        marker = marker or ('@"' if '@"' in line else '~"')
        start = line.find(marker)
        if start < 0:
            return ""
        value = line[start + 2:].removesuffix('"')
        return MiDebuggerSession._decode_mi_string(value)

    @staticmethod
    def _decode_mi_string(value: str) -> str:
        """Decode MI C strings without corrupting literal or octal UTF-8 text."""
        output = bytearray()
        index = 0
        escapes = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "a": "\a",
                   '"': '"', "\\": "\\"}
        while index < len(value):
            character = value[index]
            if character != "\\" or index + 1 == len(value):
                output.extend(character.encode("utf-8"))
                index += 1
                continue
            index += 1
            character = value[index]
            if character in "01234567":
                end = index + 1
                while end < min(index + 3, len(value)) and value[end] in "01234567":
                    end += 1
                output.append(int(value[index:end], 8) & 0xFF)
                index = end
            else:
                output.extend(escapes.get(character, character).encode("utf-8"))
                index += 1
        return output.decode("utf-8", errors="replace")
