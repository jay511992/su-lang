from __future__ import annotations

import codecs
from pathlib import Path
import subprocess
import sys

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal


class ProcessRunner(QObject):
    """Execute an argument-vector command queue without blocking the UI or invoking a shell."""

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
        self._commands: list[list[str]] = []
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.last_error = ""

    def start(self, commands: list[list[str]], working_directory: str | Path, environment: dict[str, str]) -> None:
        if self.active:
            raise ValueError("已有正在执行的构建或程序")
        if not commands or any(not command or not command[0] for command in commands):
            raise ValueError("运行命令不能为空")
        directory = Path(working_directory).resolve()
        if not directory.is_dir():
            raise ValueError(f"工作目录不存在：{directory}")
        process_environment = QProcessEnvironment()
        for name, value in environment.items():
            process_environment.insert(name, value)
        self.process.setProcessEnvironment(process_environment)
        self.process.setWorkingDirectory(str(directory))
        self._commands = [list(command) for command in commands]
        self.last_error = ""
        self._cancelled = False
        self.active = True
        self.active_changed.emit(True)
        self._start_next()

    def _start_next(self) -> None:
        command = self._commands.pop(0)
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
        if sys.platform == "win32" and self.process.processId():
            subprocess.run(
                ["taskkill", "/PID", str(self.process.processId()), "/T", "/F"],
                capture_output=True,
                check=False,
            )
        else:
            self.process.terminate()
        self.stop_timer.start()

    def shutdown(self) -> None:
        if self.active:
            self.stop()
            if not self.process.waitForFinished(1500):
                self.process.kill()
                self.process.waitForFinished(1500)
        self.stop_timer.stop()
