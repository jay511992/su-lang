from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
from collections.abc import Iterable
from pathlib import Path

from debug.session import DebugEvent, DebugSession, DebugState
from modules.debug_output import DEBUG_OUTPUT_UTF8_PREFIX


class CdbDebuggerSession(DebugSession):
    """使用 Windows CDB 命令行协议调试 MSVC/PDB 目标。"""

    _STOP_MARKER = "__SULANG_CDB_STOP__"
    _PROMPT_PATTERN = re.compile(r"^\s*\d+:[0-9a-fA-F]+>\s*")
    _FRAME_PATTERN = re.compile(
        r"^\s*(?P<level>[0-9a-fA-F]+)\s+.*?\s(?P<func>[^\s]+)\s+"
        r"\[(?P<file>.+?)\s+@\s+(?P<line>\d+)\]\s*$"
    )

    def __init__(self, debugger: str = "cdb.exe") -> None:
        self.debugger = debugger
        self.process: subprocess.Popen[str] | None = None
        self.state = DebugState.IDLE
        self.working_directory = Path.cwd()
        self._events: queue.Queue[str] = queue.Queue()
        self._deferred_lines: list[str] = []
        self._reader: threading.Thread | None = None
        self._breakpoint_numbers: dict[tuple[str, int], str] = {}
        self._breakpoint_errors: list[tuple[str, int, str]] = []
        self._next_breakpoint = 0
        self._command_token = 0
        self._debuggee_pid = 0
        self._pending_breakpoint_number = ""
        self._reported_exit = False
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
        self.working_directory = Path(working_directory).resolve()
        executable_path = Path(executable).resolve()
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
            "g",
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
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        with self._lock:
            self.state = DebugState.RUNNING

    def _read_output(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        for line in self.process.stdout:
            text = line.rstrip("\r\n")
            pid_match = re.search(r"\(([0-9a-fA-F]+)\.[0-9a-fA-F]+\):", text)
            if pid_match:
                with self._lock:
                    if not self._debuggee_pid:
                        self._debuggee_pid = int(pid_match.group(1), 16)
            self._events.put(text)

    def poll_events(self) -> list[DebugEvent]:
        events: list[DebugEvent] = []
        pending, self._deferred_lines = self._deferred_lines, []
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
            reported_exit = self._reported_exit
            state = self.state
        if (
            process is not None
            and process.poll() is not None
            and not reported_exit
            and state != DebugState.FAILED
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
        self._async(".restart; g")

    def evaluate(self, expression: str) -> str:
        lines = self._command(f"?? {expression}")
        values = self._meaningful_command_lines(lines, expression)
        return values[-1] if values else ""

    def set_value(self, expression: str, value: str) -> None:
        self._command(f"?? {expression} = {value}")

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

    def add_breakpoint(self, source_file: str, line: int) -> str:
        number = str(self._next_breakpoint)
        self._next_breakpoint += 1
        self._command(f"bu{number} `{self._breakpoint_location(source_file, line)}`")
        self._breakpoint_numbers[(str(source_file), line)] = number
        return number

    def remove_breakpoint(self, breakpoint_number: str) -> None:
        self._command(f"bc {breakpoint_number}")

    def close(self) -> None:
        with self._lock:
            process = self.process
            self.process = None
            self.state = DebugState.EXITED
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

    def _command(self, command: str) -> list[str]:
        with self._lock:
            if self.state != DebugState.STOPPED:
                raise ValueError("CDB 命令只能在程序暂停时执行")
            self._command_token += 1
            token = self._command_token
        marker = f"__SULANG_CDB_COMMAND_{token}__"
        self._write(f"{command}; .echo {marker}")
        response: list[str] = []
        while True:
            try:
                line = self._events.get(timeout=10)
            except queue.Empty as error:
                raise TimeoutError("CDB 响应超时") from error
            if marker in line:
                return response
            response.append(line)

    def _write(self, command: str) -> None:
        if self.process is None or self.process.stdin is None:
            raise ValueError("CDB 调试会话未启动")
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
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
