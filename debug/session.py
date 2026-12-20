from __future__ import annotations

import io
import os
import queue
import re
import subprocess
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from time import monotonic

from debug.response_queue import ResponseQueue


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
    cancellation: threading.Event | None = None

    def check_cancelled(self) -> None:
        if self.cancellation is not None and self.cancellation.is_set():
            raise ValueError("调试启动或重启已取消")

    def cancel_pending(self) -> None:
        """让正在等待响应的原生命令及时返回，进程仍由所属线程释放。"""
        if self.cancellation is not None:
            self.cancellation.set()
        events = getattr(self, "_events", None)
        if events is not None:
            events.finish()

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
        self._late_insert = ""
        self._events = ResponseQueue()
        # MI command responses and inferior output share one stream. A fast
        # console program can print and exit before the command token arrives;
        # keep asynchronous records read while waiting for that token.
        self._deferred_events = ResponseQueue()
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
        self._events = ResponseQueue()
        if Path(self.debugger).name.casefold() == "lldb-mi.exe" and isinstance(self.process.stdin, io.TextIOWrapper):
            # LLDB-MI 不会剥离 Windows 文本流自动补入的 CR，命令必须使用 LF。
            self.process.stdin.reconfigure(newline="\n")
        self._deferred_events.clear()
        self._reader = threading.Thread(target=self._read_output, args=(self.process, self._events), daemon=True)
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
                self.add_breakpoint(source_file, line)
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

    @staticmethod
    def _read_output(process: subprocess.Popen[str], events: ResponseQueue) -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                events.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            events.finish()

    def _command(self, command: str, wait: bool = True) -> list[str]:
        events = self._events
        self.check_cancelled()
        process = self.process
        if process is None or process.stdin is None:
            raise ValueError("调试会话未启动")
        self._token += 1
        token = self._token
        try:
            process.stdin.write(f"{token}{command}\n")
            process.stdin.flush()
        except (OSError, BrokenPipeError) as error:
            with self._lock:
                self.state = DebugState.FAILED
            raise ValueError("调试器进程已断开") from error
        if not wait:
            return []
        # 无关输出不能无限续期，所有响应行共用同一命令期限。
        deadline = monotonic() + 10
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("调试器响应超时")
            try:
                line = events.response(remaining)
            except queue.Empty as error:
                raise TimeoutError("调试器响应超时") from error
            if line.startswith(f"{token}^"):
                if "^error" in line:
                    raise ValueError(self._mi_field(line, "msg") or line)
                return [line]
            if command == "-break-list" and line.startswith(f"{token - 1}^done,bkpt={{"):
                self._late_insert = self._mi_field(line, "number")
                continue
            self._deferred_events.put(line)

    def _async(self, command: str) -> None:
        self._command(command, wait=False)

    def continue_execution(self) -> None:
        self._async("-exec-continue")
        with self._lock:
            self.state = DebugState.RUNNING

    def poll_events(self) -> list[DebugEvent]:
        events: list[DebugEvent] = []
        pending = list(self._deferred_events.available())
        for line in pending:
            self._parse_event_line(line, events)
        for line in self._events.available(512 - len(pending)):
            self._parse_event_line(line, events)
        with self._lock:
            process = self.process
            state = self.state
        if (process is not None and process.poll() is not None
                and state not in {DebugState.EXITED, DebugState.FAILED}
                and self._deferred_events.empty()
                and (self._events.drained or self._reader is None and self._events.empty())):
            with self._lock:
                self.state = DebugState.EXITED
            events.append(DebugEvent("exited", {"exit-code": str(process.returncode)}))
        return events

    def _parse_event_line(self, line: str, events: list[DebugEvent]) -> None:
        if line.startswith("[调试输出] "):
            # Windows GDB 也会将被调试程序的 stdout 直接写到 MI 管道。
            events.append(DebugEvent("output", {"text": line}))
        elif re.match(r"^\d*(?:\*stopped|=thread-group-exited)(?:,|$)", line):
            if re.match(r"^\d*\*stopped", line):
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
        elif re.match(r"^\d*\*running(?:,|$)", line):
            with self._lock:
                self.state = DebugState.RUNNING
            events.append(DebugEvent("running"))
        elif stream := re.match(r'^\d*([~@]")', line):
            marker = stream[1]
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
        # 命令写入不代表目标已暂停，等待 MI 的 *stopped 通知再切换状态。
        self._async("-exec-interrupt")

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

    def _breakpoint_snapshot(self) -> dict[str, str]:
        """只接受完整单位置断点表，多位置和缺行均不能证明删除成功。"""
        try:
            reply = self._command("-break-list")
        except (ValueError, OSError) as error:
            raise TimeoutError("断点命令超时，状态核对失败，请重启调试") from error
        table = re.fullmatch(
            r'\d*\^done,BreakpointTable=\{nr_rows="(\d+)",.*?body=\[(.*)\]\}', reply[-1] if reply else ""
        )
        if table:
            body = table[2]
            entries = re.findall(r'bkpt=\{(?:[^"{}]|"(?:\\.|[^"\\])*")*\}', body)
            rows = {self._mi_field(row, "number"): self._mi_field(row, "enabled") for row in entries}
            if (",".join(entries) == body and len(rows) == len(entries) == int(table[1])
                    and all(key.isdecimal() and value in {"y", "n"} for key, value in rows.items())):
                return rows
        raise TimeoutError("断点命令超时，断点表不完整，请重启调试核对")

    def add_breakpoint(self, source_file: str, line: int) -> str:
        """向运行中的调试器插入断点，返回 GDB 分配的断点编号。"""
        path = self._breakpoint_location(source_file, self.working_directory)
        try:
            response = self._command(f"-break-insert {self._quote(f'{path}:{line}')}")
        except TimeoutError:
            # 只有上一令牌迟到的编号才能证明归属，同位置可能已有其他断点。
            self._late_insert = ""
            rows = self._breakpoint_snapshot()
            number = self._late_insert
            if not number or number in self._breakpoint_numbers.values() or rows.get(number) != "y":
                raise TimeoutError("添加断点超时，无法确认新增编号，请重启调试核对") from None
            self._breakpoint_numbers[(source_file, line)] = number
            return number
        # _command 以当前令牌对应的结果行收尾，之前的异步通知可能含有其他断点编号。
        if response and re.match(r"^\d*\^done,", response[-1]):
            number = self._mi_field(response[-1], "number")
            if number:
                self._breakpoint_numbers[(source_file, line)] = number
                return number
        raise ValueError("GDB 未返回断点编号")

    def remove_breakpoint(self, breakpoint_number: str) -> None:
        """按 GDB 断点编号删除断点。"""
        try:
            self._command(f"-break-delete {breakpoint_number}")
        except TimeoutError:
            if breakpoint_number in self._breakpoint_snapshot():
                raise TimeoutError("删除断点超时，核对后断点仍存在") from None
        for location, number in list(self._breakpoint_numbers.items()):
            if number == breakpoint_number:
                del self._breakpoint_numbers[location]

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
            self._events.finish()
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
            except (OSError, subprocess.TimeoutExpired) as error:
                if process.poll() is None:
                    with self._lock:
                        self.process = process
                        self.state = DebugState.FAILED
                    raise ValueError("GDB 进程仍在运行，请重新停止调试") from error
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
        """解析 MI 字符串，兼容 LLDB 的有符号十六进制 UTF-8 字节。"""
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
            if character == "x" and (match := re.match(r"x([0-9a-fA-F]{2,8})", value[index:])):
                output.append(int(match[1], 16) & 0xFF)
                index += len(match[0])
            elif character in "01234567":
                end = index + 1
                while end < min(index + 3, len(value)) and value[end] in "01234567":
                    end += 1
                output.append(int(value[index:end], 8) & 0xFF)
                index = end
            else:
                output.extend(escapes.get(character, character).encode("utf-8"))
                index += 1
        return output.decode("utf-8", errors="replace")
