from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from collections.abc import Callable
from typing import Any

from compiler.environment import process_environment, resolve_executable, tool_environment, resolve_toolchain_configuration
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
    """Pure Python bridge for CMake and native compiler toolchains."""

    OPERATIONS = {"build", "rebuild", "clean"}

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
                                               encoding="utf-8", errors="replace", timeout=5, env=environment)
                    lines = (completed.stdout or completed.stderr or "").strip().splitlines()
                    details = lines[0] if completed.returncode == 0 and lines else ""
                    version = re.search(r"\d+(?:\.\d+)+", details).group(0) if re.search(r"\d+(?:\.\d+)+", details) else ""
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
        configuration = resolve_toolchain_configuration(request.configuration, request.project_root)
        environment = tool_environment(request.project_root, process_environment(configuration.environment))
        cmake = resolve_executable(configuration.cmake_path, request.project_root, environment)
        if not cmake:
            diagnostics.append(ConnectorDiagnostic("error", "cmake_not_found", "未找到 CMake，请检查项目环境"))
        if configuration.compiler and not resolve_executable(configuration.compiler, request.project_root, environment):
            diagnostics.append(ConnectorDiagnostic("error", "compiler_not_found", "未找到配置的 C++ 编译器"))
        return diagnostics

    def execute(self, request: ConnectorRequest, commands: list[list[str]]) -> ConnectorResult:
        diagnostics = [] if request.validated else self.validate(request)
        if diagnostics:
            return ConnectorResult(False, commands, diagnostics=diagnostics)
        if request.dry_run:
            return ConnectorResult(True, commands, "dry-run：未执行外部编译器。")
        configuration = resolve_toolchain_configuration(request.configuration, request.project_root)
        environment = tool_environment(request.project_root, process_environment(configuration.environment))
        output: list[str] = []
        cmake = request.cmake_executable or resolve_executable(configuration.cmake_path, request.project_root, environment)
        runner = request.runner or subprocess.run
        for command in commands:
            actual = [cmake, *command[1:]]
            try:
                completed = runner(actual, cwd=request.project_root, env=environment, capture_output=True,
                                   text=True, encoding="utf-8", errors="replace",
                                   timeout=configuration.process_timeout)
            except subprocess.TimeoutExpired:
                diagnostic = ConnectorDiagnostic("error", "process_timeout",
                                                 f"命令执行超过 {configuration.process_timeout} 秒", tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            except OSError as error:
                diagnostic = ConnectorDiagnostic("error", "process_start_failed", str(error), tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
            text = (completed.stdout + "\n" + completed.stderr).strip()
            output.append(text)
            for line in text.splitlines():
                match = re.search(r"(?P<file>[^\s:]+\.(?:cpp|cc|cxx|h|hpp)):(?P<line>\d+)(?::\d+)?", line)
                if match and ("error" in line.casefold() or "warning" in line.casefold()):
                    diagnostics.append(ConnectorDiagnostic("error" if "error" in line.casefold() else "warning",
                        "compiler_location", line, tuple(actual), match.group("file"), int(match.group("line"))))
            if completed.returncode:
                diagnostic = ConnectorDiagnostic("error", "build_failed", f"命令退出码：{completed.returncode}", tuple(actual))
                return ConnectorResult(False, commands, "\n".join(output), [*diagnostics, diagnostic])
        return ConnectorResult(True, commands, "\n".join(output), diagnostics)
