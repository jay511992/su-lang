from __future__ import annotations

import codecs
import subprocess
import sys
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal


class ProcessRunner(QObject):
    """通过 Qt 进程顺序执行参数向量队列，不经过 shell。"""

    output = Signal(str)
    command_started = Signal(str)
    active_changed = Signal(bool)
    finished = Signal(bool, bool)
    diagnostic = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.finished.connect(self._process_finished)
        self.process.errorOccurred.connect(self._process_error)
        self.stop_timer = QTimer(self)
        self.stop_timer.setSingleShot(True)
        self.stop_timer.setInterval(1500)
        self.stop_timer.timeout.connect(self.process.kill)
        self.active = False
        self._cancelled = False
        self._commands: deque[list[str]] = deque()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.last_error = ""

    def start(self, commands: list[list[str]], working_directory: str | Path, environment: dict[str, str]) -> None:
        if self.active:
            raise ValueError("已有正在执行的构建或程序")
        self._validate_commands(commands)
        directory = Path(working_directory).resolve()
        if not directory.is_dir():
            raise ValueError(f"工作目录不存在：{directory}")
        # 保留 PATH、系统区域设置等基础变量；构建配置只覆盖显式传入的键。
        process_environment = QProcessEnvironment.systemEnvironment()
        for name, value in environment.items():
            process_environment.insert(name, value)
        self.process.setProcessEnvironment(process_environment)
        self.process.setWorkingDirectory(str(directory))
        self._commands = deque(list(command) for command in commands)
        self.last_error = ""
        self._cancelled = False
        self.active = True
        self.active_changed.emit(True)
        try:
            self._start_next()
        except (OSError, TypeError, ValueError, RuntimeError) as error:
            self.last_error = str(error)
            self._finish(False)
            raise ValueError(f"无法启动进程：{error}") from error

    @staticmethod
    def _validate_commands(commands: object) -> None:
        """先校验整组参数，避免改变运行状态后才触发 Qt 参数类型错误。"""
        if not isinstance(commands, list) or not commands:
            raise ValueError("运行命令不能为空")
        for command in commands:
            if not isinstance(command, list) or not command:
                raise ValueError("运行命令必须是非空字符串列表")
            if any(not isinstance(argument, str) or "\0" in argument for argument in command):
                raise ValueError("运行命令参数必须是不含空字符的字符串")
            if not command[0].strip():
                raise ValueError("运行命令的可执行文件不能为空")

    def _start_next(self) -> None:
        command = self._commands.popleft()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.command_started.emit(subprocess.list2cmdline(command))
        self.process.start(command[0], command[1:])

    def _read_output(self) -> None:
        text = self._decoder.decode(bytes(self.process.readAllStandardOutput()))
        if text:
            self.output.emit(text)

    def _process_error(self, error: QProcess.ProcessError) -> None:
        if not self.active:
            return
        self.output.emit(f"\n[进程错误] {self.process.errorString()}\n")
        self.last_error = self.process.errorString()
        self.diagnostic.emit("process_error", self.last_error)
        if error == QProcess.ProcessError.FailedToStart:
            self._finish(False)

    def _process_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if not self.active:
            return
        self._read_output()
        trailing = self._decoder.decode(b"", final=True)
        if trailing:
            self.output.emit(trailing)
        successful = exit_code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        self.output.emit(f"\n[退出] 代码 {exit_code}\n")
        if successful and not self._cancelled and self._commands:
            self._start_next()
        else:
            self._finish(successful and not self._cancelled)

    def _finish(self, successful: bool) -> None:
        if not self.active:
            return
        self.stop_timer.stop()
        self._commands.clear()
        self.active = False
        self.active_changed.emit(False)
        self.finished.emit(successful, self._cancelled)

    def stop(self) -> None:
        if not self.active:
            return
        self._cancelled = True
        self._commands.clear()
        # 进程尚未启动或已退出时 processId() 返回 0，不应尝试终止。
        process_id = self.process.processId()
        if sys.platform == "win32" and process_id:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process_id), "/T", "/F"],
                    capture_output=True,
                    timeout=0.5,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                # 终止进程树失败后仍保留 QProcess 的计时器兜底，
                # 不让 taskkill 异常或无限等待阻断停止操作。
                pass
        elif self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.terminate()
        self.stop_timer.start()

    def shutdown(self) -> None:
        if self.active:
            self.stop()
            if not self.process.waitForFinished(1500):
                self.process.kill()
                self.process.waitForFinished(1500)
        self.stop_timer.stop()
