from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from compiler.environment import (
    process_environment,
    resolve_executable,
    resolve_toolchain_configuration,
    tool_environment,
)
from compiler.process_executor import BuildCancelled, CancellationToken, ProcessExecutor
from model.build_configuration import BuildConfiguration


@dataclass(frozen=True, slots=True)
class ToolchainInfo:
    name: str
    executable: str
    version: str = ""
    available: bool = False
    details: str = ""


@dataclass(frozen=True, slots=True)
class ConnectorDiagnostic:
    level: str
    code: str
    message: str
    command: tuple[str, ...] = ()
    file: str = ""
    line: int | None = None


@dataclass(slots=True)
class ConnectorRequest:
    project_root: Path
    configuration: BuildConfiguration = field(default_factory=BuildConfiguration)
    operation: str = "build"
    dry_run: bool = True
    cmake_executable: str = ""
    validated: bool = False
    runner: Callable[..., Any] | None = None
    cancellation: CancellationToken | None = None


@dataclass(slots=True)
class ConnectorResult:
    success: bool
    commands: list[list[str]] = field(default_factory=list)
    output: str = ""
    diagnostics: list[ConnectorDiagnostic] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(item.level == "error" for item in self.diagnostics)

    def summary(self) -> str:
        return "\n".join(item.message for item in self.diagnostics)


class CompilerConnector:
    """连接 CMake 与原生编译器工具链的纯 Python 边界。"""

    OPERATIONS = frozenset({"build", "rebuild", "clean"})
    _LOCATION_PATTERNS = (
        re.compile(
            r"^(?P<file>.+\.(?:c|cc|cpp|cxx|h|hh|hpp|hxx)):"
            r"(?P<line>\d+)(?::\d+)?:\s*(?P<level>fatal\s+error|error|warning)\b",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?P<file>.+\.(?:c|cc|cpp|cxx|h|hh|hpp|hxx))"
            r"\((?P<line>\d+)(?:,\d+)?\)\s*:\s*(?P<level>fatal\s+error|error|warning)\b",
            re.IGNORECASE,
        ),
    )

    def detect(self, project_root: str | Path = ".", configuration: BuildConfiguration | None = None) -> list[ToolchainInfo]:
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        environment = tool_environment(root, process_environment(config.environment))
        candidates = [("CMake", config.cmake_path), ("C++ compiler", config.compiler or "c++"),
                      ("Ninja", "ninja")]
        detected: list[ToolchainInfo] = []
        for name, command in candidates:
            executable = resolve_executable(command, root, environment)
            version = ""
            details = ""
            if executable:
                try:
                    completed = subprocess.run([executable, "--version"], capture_output=True, text=True,
                                               encoding="utf-8", errors="replace", timeout=5, env=environment,
                                               check=False)
                    lines = (completed.stdout or completed.stderr or "").strip().splitlines()
                    details = lines[0] if completed.returncode == 0 and lines else ""
                    version_match = re.search(r"\d+(?:\.\d+)+", details)
                    version = version_match.group(0) if version_match else ""
                except (OSError, subprocess.SubprocessError):
                    details = "无法读取版本"
            detected.append(ToolchainInfo(name, executable, version, bool(executable), details))
        return detected

    def validate(self, request: ConnectorRequest) -> list[ConnectorDiagnostic]:
        diagnostics: list[ConnectorDiagnostic] = []
        try:
            request.configuration.validate()
            request.configuration.resolve_directories(request.project_root)
        except ValueError as error:
            diagnostics.append(ConnectorDiagnostic("error", "invalid_configuration", str(error)))
            return diagnostics
        if request.operation not in self.OPERATIONS:
            diagnostics.append(ConnectorDiagnostic("error", "invalid_operation", f"不支持的操作：{request.operation}"))
        if request.dry_run or diagnostics:
            return diagnostics
        configuration = resolve_toolchain_configuration(request.configuration, request.project_root)
        environment = tool_environment(request.project_root, process_environment(configuration.environment))
        if configuration.compiler and not resolve_executable(configuration.compiler, request.project_root, environment):
            diagnostics.append(ConnectorDiagnostic("error", "compiler_not_found", "未找到配置的 C++ 编译器"))
        return diagnostics

    def execute(self, request: ConnectorRequest, commands: list[list[str]]) -> ConnectorResult:
        diagnostics = [] if request.validated else self.validate(request)
        if diagnostics:
            return ConnectorResult(False, commands, diagnostics=diagnostics)
        command_diagnostic = self._validate_commands(commands)
        if command_diagnostic:
            return ConnectorResult(False, commands, diagnostics=[command_diagnostic])
        if request.dry_run:
            return ConnectorResult(True, commands, "预演模式：未启动任何外部进程。")
        configuration = resolve_toolchain_configuration(request.configuration, request.project_root)
        environment = tool_environment(request.project_root, process_environment(configuration.environment))
        output: list[str] = []
        cmake = request.cmake_executable or resolve_executable(
            configuration.cmake_path,
            request.project_root,
            environment,
        )
        if not cmake:
            diagnostic = ConnectorDiagnostic("error", "cmake_not_found", "未找到 CMake 可执行程序")
            return ConnectorResult(False, commands, diagnostics=[diagnostic])
        if not isinstance(cmake, str) or any(character in cmake for character in "\0\r\n"):
            diagnostic = ConnectorDiagnostic("error", "invalid_cmake", "CMake 可执行程序路径无效")
            return ConnectorResult(False, commands, diagnostics=[diagnostic])
        executor = ProcessExecutor()
        for command in commands:
            actual = [cmake, *command[1:]]
            try:
                if request.cancellation is not None:
                    request.cancellation.check()
                runner = request.runner
                completed = runner(
                    actual,
                    cwd=request.project_root,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=configuration.process_timeout,
                    check=False,
                ) if runner is not None else executor.run(
                    actual, cwd=request.project_root, env=environment,
                    timeout=configuration.process_timeout, cancellation=request.cancellation,
                )
            except BuildCancelled:
                diagnostic = ConnectorDiagnostic("info", "cancelled", "构建已取消。", tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            except subprocess.TimeoutExpired:
                diagnostic = ConnectorDiagnostic(
                    "error",
                    "process_timeout",
                    f"命令执行超过 {configuration.process_timeout} 秒",
                    tuple(actual),
                )
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            except (OSError, ValueError) as error:
                diagnostic = ConnectorDiagnostic("error", "process_start_failed", str(error), tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            except subprocess.SubprocessError as error:
                diagnostic = ConnectorDiagnostic("error", "process_failed", str(error), tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            text = "\n".join(
                part for part in (getattr(completed, "stdout", "") or "", getattr(completed, "stderr", "") or "")
                if part
            ).strip()
            if text:
                output.append(text)
            if request.cancellation is not None and request.cancellation.requested:
                diagnostic = ConnectorDiagnostic("info", "cancelled", "构建已取消。", tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            for line in text.splitlines():
                location = self._parse_location(line, actual)
                if location:
                    diagnostics.append(location)
            returncode = int(getattr(completed, "returncode", 0))
            if returncode:
                diagnostic = ConnectorDiagnostic(
                    "error",
                    "build_failed",
                    f"命令退出码：{returncode}",
                    tuple(actual),
                )
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
        return ConnectorResult(True, commands, "\n".join(output), diagnostics)

    @staticmethod
    def _validate_commands(commands: object) -> ConnectorDiagnostic | None:
        """校验来自后端的参数，避免无效值进入平台进程接口。"""
        if not isinstance(commands, list) or not commands:
            return ConnectorDiagnostic("error", "invalid_command", "命令集合必须是非空列表")
        for command in commands:
            if (
                not isinstance(command, list)
                or not command
                or any(
                    not isinstance(argument, str)
                    or "\0" in argument
                    or (index == 0 and not argument.strip())
                    for index, argument in enumerate(command)
                )
            ):
                return ConnectorDiagnostic("error", "invalid_command", "命令必须包含有效的字符串参数")
        return None

    def _parse_location(self, line: str, command: list[str]) -> ConnectorDiagnostic | None:
        """解析 GCC/Clang 与 MSVC 常见的源码位置格式。"""
        for pattern in self._LOCATION_PATTERNS:
            match = pattern.search(line)
            if not match:
                continue
            level = match.group("level").casefold()
            return ConnectorDiagnostic(
                "warning" if level == "warning" else "error",
                "compiler_location",
                line,
                tuple(command),
                match.group("file"),
                int(match.group("line")),
            )
        return None
