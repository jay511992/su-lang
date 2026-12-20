from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
from collections.abc import Iterable
from pathlib import Path
from time import monotonic

from debug.response_queue import ResponseQueue
from debug.session import DebugEvent, DebugSession, DebugState
from modules.debug_output import DEBUG_OUTPUT_UTF8_PREFIX


class CdbDebuggerSession(DebugSession):
    """使用 Windows CDB 命令行协议调试 MSVC/PDB 目标。"""

    _STOP_MARKER = "__SULANG_CDB_STOP__"
    # 没有正文输出的命令会把多个无换行提示符连在同一标记行。
    _PROMPT_PATTERN = re.compile(r"^\s*(?:\d+:[0-9a-fA-F]+>\s*)+")
    _FRAME_PATTERN = re.compile(
        r"^\s*(?P<level>[0-9a-fA-F]+)\s+.*?\s(?P<func>[^\s]+)\s+"
        r"\[(?P<file>.+?)\s+@\s+(?P<line>\d+)\]\s*$"
    )

    @classmethod
    def _is_output(cls, line: str) -> bool:
        return cls._strip_prompt(line).startswith((DEBUG_OUTPUT_UTF8_PREFIX, "[调试输出] "))

    def __init__(self, debugger: str = "cdb.exe") -> None:
        self.debugger = debugger
        self.process: subprocess.Popen[str] | None = None
        self.state = DebugState.IDLE
        self.working_directory = Path.cwd()
        self._events = ResponseQueue(self._is_output)
        self._deferred_lines = ResponseQueue(self._is_output)
        self._reader: threading.Thread | None = None
        self._breakpoint_numbers: dict[tuple[str, int], str] = {}
        self._breakpoint_errors: list[tuple[str, int, str]] = []
        self._next_breakpoint = 0
        self._command_token = 0
        self._debuggee_pid = 0
        self._pending_breakpoint_number = ""
        self._reported_exit = False
        self._launch: tuple[Path, list[str], Path, dict[str, str]] | None = None
        # 保护 state、process 和 _debuggee_pid 在主线程与读取线程之间的竞态。
        self._lock = threading.Lock()

    def start(
        self,
        executable: str | Path,
        arguments: list[str],
        working_directory: str | Path,
        environment: dict[str, str],
        breakpoints: Iterable[tuple[str, int]] = (),
    ) -> None:
        if self.process is not None:
            raise ValueError("调试会话已经启动")
        with self._lock:
            self.state = DebugState.STARTING
            self._reported_exit = False
            self._debuggee_pid = 0
            self._pending_breakpoint_number = ""
        self.working_directory = Path(working_directory).resolve()
        executable_path = Path(executable).resolve()
        self._launch = (executable_path, list(arguments), self.working_directory, dict(environment))
        breakpoint_list = list(breakpoints)
        self._breakpoint_numbers.clear()
        self._breakpoint_errors.clear()
        self._next_breakpoint = 0
        breakpoint_commands: list[str] = []
        for source_file, line in breakpoint_list:
            number = str(self._next_breakpoint)
            self._next_breakpoint += 1
            location = self._breakpoint_location(source_file, line)
            breakpoint_commands.append(f"bu{number} `{location}`")
            self._breakpoint_numbers[(str(source_file), line)] = number

        # 提示命令只输出独立停止标记。CDB 的交互提示符没有换行，不能把
        # 提示符或提示命令中的 `.frame` 当作协议结束符。
        prompt_command = f'.pcmd -s ".echo {self._STOP_MARKER}"'
        setup = [
            ".prompt_allow -dis -ea -reg -src -sym",
            prompt_command,
            *breakpoint_commands,
        ]
        source_directories = self._source_directories(breakpoint_list, executable_path.parent)
        command = [
            self.debugger,
            # 为控制台目标分配独立交互窗口，避免标准输入与调试命令共用管道。
            "-2",
            "-G",
            "-lines",
            "-y",
            str(executable_path.parent),
            "-srcpath",
            os.pathsep.join(str(path) for path in source_directories),
            "-c",
            "; ".join(setup),
            str(executable_path),
            *arguments,
        ]
        self.check_cancelled()
        try:
            self.process = subprocess.Popen(
                command,
                cwd=self.working_directory,
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                # 只隐藏调试器自己的控制台；目标控制台由 CDB 的 -2 单独创建。
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except OSError as error:
            self.process = None
            with self._lock:
                self.state = DebugState.FAILED
            raise ValueError(f"无法启动 CDB 调试器：{error}") from error
        self._events = ResponseQueue(self._is_output)
        self._deferred_lines.clear()
        self._reader = threading.Thread(target=self._read_output, args=(self.process, self._events), daemon=True)
        self._reader.start()
        # 保持初始暂停，先核对本次启动实际解析的断点，再允许用户代码运行。
        with self._lock:
            self.state = DebugState.STOPPED
        try:
            if breakpoint_list:
                self._verify_initial_breakpoints()
            self.continue_execution()
        except (OSError, ValueError):
            self.close()
            raise

    def _verify_initial_breakpoints(self) -> None:
        rows = self._command("bl")
        enabled = set()
        for row in rows:
            match = re.match(r"^(\d+)\s+e\s+", self._strip_prompt(row))
            if match:
                enabled.add(str(int(match[1])))
        for (source, line), number in list(self._breakpoint_numbers.items()):
            if number not in enabled:
                self.remove_breakpoint(number)
                self._breakpoint_errors.append((source, line, "CDB 未能解析该断点的可执行位置"))

    def _read_output(self, process: subprocess.Popen[str], events: ResponseQueue) -> None:
        assert process.stdout is not None
        try:
            for line in process.stdout:
                text = line.rstrip("\r\n")
                pid_match = re.search(r"\(([0-9a-fA-F]+)\.[0-9a-fA-F]+\):", text)
                if pid_match:
                    with self._lock:
                        if self.process is process and not self._debuggee_pid:
                            self._debuggee_pid = int(pid_match.group(1), 16)
                events.put(text)
        except (OSError, ValueError):
            pass
        finally:
            events.finish()

    def poll_events(self) -> list[DebugEvent]:
        events: list[DebugEvent] = []
        pending = list(self._deferred_lines.available())
        for line in pending:
            self._parse_event_line(line, events)
        for line in self._events.available(512 - len(pending)):
            self._parse_event_line(line, events)
        with self._lock:
            process = self.process
            reported_exit = self._reported_exit
            state = self.state
        if (
            process is not None
            and process.poll() is not None
            and not reported_exit
            and state != DebugState.FAILED
            and self._deferred_lines.empty()
            and (self._events.drained or self._reader is None and self._events.empty())
        ):
            with self._lock:
                self._reported_exit = True
                self.state = DebugState.EXITED
            events.append(DebugEvent("exited", {"exit-code": str(process.returncode or 0)}))
        return events

    def _parse_event_line(self, line: str, events: list[DebugEvent]) -> None:
        text = self._strip_prompt(line)
        if text.startswith(DEBUG_OUTPUT_UTF8_PREFIX):
            try:
                output = bytes.fromhex(text[len(DEBUG_OUTPUT_UTF8_PREFIX):]).decode("utf-8")
            except (ValueError, UnicodeError):
                return
            if output.startswith("[调试输出] "):
                events.append(DebugEvent("output", {"text": output.rstrip("\r\n")}))
            return
        if "[调试输出] " in text:
            events.append(DebugEvent("output", {"text": text[text.index("[调试输出] "):]}))
            return
        breakpoint_match = re.fullmatch(r"Breakpoint\s+(\d+)\s+hit", text)
        if breakpoint_match:
            with self._lock:
                self._pending_breakpoint_number = breakpoint_match.group(1)
            return
        # 启动命令回显也包含标记文本，只接受 CDB 真正执行 `.echo` 后产生的
        # 独立标记行。暂停状态下查询变量/调用栈会再次触发提示命令，此时
        # 已经处于 STOPPED，不应重复生成暂停事件。
        if text == self._STOP_MARKER:
            with self._lock:
                if self.state == DebugState.STOPPED:
                    return
                self.state = DebugState.STOPPED
            payload = {"reason": "breakpoint-or-step"}
            with self._lock:
                source = next(
                    (
                        location
                        for location, number in self._breakpoint_numbers.items()
                        if number == self._pending_breakpoint_number
                    ),
                    None,
                )
                self._pending_breakpoint_number = ""
            if source is not None:
                payload["fullname"] = source[0]
                payload["line"] = str(source[1])
            events.append(DebugEvent("stopped", payload))
            return
        if "*** ERROR:" in text or "^ No runnable debuggees" in text:
            events.append(DebugEvent("error", {"message": text.strip()}))

    def continue_execution(self) -> None:
        self._async("g")

    def pause(self) -> None:
        if self.process is None or self.state != DebugState.RUNNING:
            return
        with self._lock:
            debuggee_pid = self._debuggee_pid
        if not debuggee_pid:
            raise ValueError("CDB 尚未报告被调试进程编号，暂时无法中断")
        breakin = Path(self.debugger).resolve().with_name("breakin.exe")
        if not breakin.is_file():
            raise ValueError(f"CDB 环境缺少 breakin.exe：{breakin}")
        completed = subprocess.run(
            [str(breakin), str(debuggee_pid)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            check=False,
        )
        if completed.returncode:
            detail = (completed.stderr or completed.stdout or "未知错误").strip()
            raise ValueError(f"CDB 中断失败：{detail}")

    def step_over(self) -> None:
        self._async("p")

    def step_into(self) -> None:
        self._async("t")

    def step_out(self) -> None:
        self._async("gu")

    def restart(self) -> None:
        """CDB 不支持组合重启指令，沿用当前参数和动态断点重新创建进程。"""
        if self._launch is None:
            raise ValueError("CDB 尚无可重启的调试目标")
        locations = list(self._breakpoint_numbers)
        self.close()
        self.check_cancelled()
        self.start(*self._launch, locations)

    def evaluate(self, expression: str) -> str:
        command = f"?? {self._expression(expression)}"
        values = self._meaningful_command_lines(self._command(command), command)
        if not values:
            raise ValueError("CDB 未返回表达式结果")
        return values[-1]

    @staticmethod
    def _expression(text: str) -> str:
        text = text.strip()
        if not text or any(char in text for char in "\r\n;"):
            raise ValueError("请输入单个非空 C/C++ 表达式")
        # dv 使用 0n 前缀显示十进制，?? 的 C++ 求值器却会将其截断成 0。
        decimal = re.fullmatch(r"([+-]?)0[nN]([+-]?)([0-9]+)", text)
        if decimal and not (decimal[1] and decimal[2]):
            return (decimal[1] or decimal[2]) + (decimal[3].lstrip("0") or "0")
        return text

    def set_value(self, expression: str, value: str) -> None:
        # 右侧完整解析后再赋值，避免先写入部分表达式再报告后缀错误。
        self.evaluate(f"({self._expression(expression)}) = ({self._expression(value)})")

    def list_variables(self) -> list[tuple[str, str]]:
        lines = self._command("dv /t")
        values: list[tuple[str, str]] = []
        for line in self._meaningful_command_lines(lines, "dv /t"):
            match = re.match(r"^.+?\s+([A-Za-z_$][\w$]*)\s+=\s+(.+)$", line)
            if match:
                values.append((match.group(1), match.group(2).strip()))
        return values

    def list_frames(self) -> list[dict[str, str]]:
        lines = self._command("kvn 64")
        frames: list[dict[str, str]] = []
        for line in self._meaningful_command_lines(lines, "kvn 64"):
            match = self._FRAME_PATTERN.match(line)
            if not match:
                continue
            frames.append(
                {
                    "level": str(int(match.group("level"), 16)),
                    "func": match.group("func"),
                    "file": match.group("file"),
                    "fullname": match.group("file"),
                    "line": match.group("line"),
                }
            )
        return frames

    def _breakpoint_snapshot(self) -> dict[str, str]:
        # 起始标记隔离上一命令迟到的回显，空表也必须同时收到起止标记。
        marker = f"__SULANG_BL_BEGIN_{self._command_token + 1}__"
        try:
            lines = self._command(f".echo {marker}\nbl")
            rows = [self._strip_prompt(row) for row in lines]
            result: dict[str, str] = {}
            for row in rows[rows.index(marker) + 1:]:
                if not row or row == "bl":
                    continue
                match = re.match(r"^(\d+)\s+([ed]u?)\s+", row)
                if not match or match[1] in result:
                    raise ValueError(row)
                result[match[1]] = match[2]
            return result
        except (ValueError, OSError) as error:
            raise TimeoutError("CDB 断点命令超时，状态核对失败，请重启调试") from error

    def add_breakpoint(self, source_file: str, line: int) -> str:
        number = str(self._next_breakpoint)
        self._next_breakpoint += 1
        try:
            self._command(f"bu{number} `{self._breakpoint_location(source_file, line)}`")
            try:
                rows = self._command(f"bl {number}")
            except ValueError:
                self.remove_breakpoint(number)
                raise
            resolved = any(re.match(rf"^{number}\s+e\s+", self._strip_prompt(row)) for row in rows)
        except TimeoutError:
            state = self._breakpoint_snapshot().get(number)
            if state is None:
                raise TimeoutError("添加断点超时，核对后未找到该编号") from None
            resolved = state == "e"
        if not resolved:
            self.remove_breakpoint(number)
            raise ValueError("CDB 未能解析该断点的可执行位置")
        self._breakpoint_numbers[(str(source_file), line)] = number
        return number

    def remove_breakpoint(self, breakpoint_number: str) -> None:
        try:
            self._command(f"bc {breakpoint_number}")
        except TimeoutError:
            if breakpoint_number in self._breakpoint_snapshot():
                raise TimeoutError("删除断点超时，核对后断点仍存在") from None
        for location, number in list(self._breakpoint_numbers.items()):
            if number == breakpoint_number:
                del self._breakpoint_numbers[location]

    def close(self) -> None:
        with self._lock:
            process = self.process
            self.process = None
            self.state = DebugState.EXITED
            self._events.finish()
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.write("q\n")
                process.stdin.flush()
        except (OSError, BrokenPipeError):
            pass
        try:
            process.wait(timeout=0.8)
        except subprocess.TimeoutExpired:
            self._terminate_process_tree(process.pid)
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired as error:
                with self._lock:
                    self.process = process
                    self.state = DebugState.FAILED
                raise ValueError("CDB 进程仍在运行，请重新停止调试") from error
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

    def _async(self, command: str) -> None:
        self._write(command)
        # 下一次独立停止标记必须能重新进入暂停态。
        with self._lock:
            self.state = DebugState.RUNNING

    def _command(self, command: str) -> list[str]:
        with self._lock:
            if self.state != DebugState.STOPPED:
                raise ValueError("CDB 命令只能在程序暂停时执行")
            self._command_token += 1
            token = self._command_token
            events = self._events
        marker = f"__SULANG_CDB_COMMAND_{token}__"
        # 出错会中断同一行的后续命令，结束标记必须单独发送。
        self._write(f"{command}\n.echo {marker}")
        response: list[str] = []
        deadline = monotonic() + 10
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError("CDB 响应超时")
            try:
                line = events.response(remaining)
            except queue.Empty as error:
                raise TimeoutError("CDB 响应超时") from error
            text = self._strip_prompt(line)
            if text == marker:
                for raw in response:
                    message = self._strip_prompt(raw)
                    if re.search(r"\berror (?:at|in) '|^Unexpected token |^\*\*\* ERROR:", message, re.IGNORECASE):
                        raise ValueError(message)
                return response
            if text.startswith((DEBUG_OUTPUT_UTF8_PREFIX, "[调试输出] ")):
                self._deferred_lines.put(line)
                continue
            if text in {self._STOP_MARKER, f".echo {marker}"}:
                continue
            response.append(line)

    def _write(self, command: str) -> None:
        self.check_cancelled()
        process = self.process
        if process is None or process.stdin is None:
            raise ValueError("CDB 调试会话未启动")
        try:
            process.stdin.write(command + "\n")
            process.stdin.flush()
        except (OSError, BrokenPipeError) as error:
            with self._lock:
                self.state = DebugState.FAILED
            raise ValueError("CDB 调试器进程已断开") from error

    @classmethod
    def _strip_prompt(cls, line: str) -> str:
        return cls._PROMPT_PATTERN.sub("", line).strip()

    @classmethod
    def _meaningful_command_lines(cls, lines: list[str], command: str) -> list[str]:
        result: list[str] = []
        for raw in lines:
            line = cls._strip_prompt(raw)
            if not line or line == command or line.endswith(command):
                continue
            result.append(line)
        return result

    @staticmethod
    def _breakpoint_location(source_file: str | Path, line: int) -> str:
        path = str(Path(source_file).resolve()).replace("`", "")
        return f"{path}:{line}"

    @staticmethod
    def _source_directories(
        breakpoints: list[tuple[str, int]],
        executable_directory: Path,
    ) -> list[Path]:
        result = [executable_directory]
        for source_file, _line in breakpoints:
            parent = Path(source_file).resolve().parent
            if parent not in result:
                result.append(parent)
        return result

    @staticmethod
    def _terminate_process_tree(pid: int) -> None:
        if not pid:
            return
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
