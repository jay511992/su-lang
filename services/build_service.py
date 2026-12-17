from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from threading import Lock
from time import monotonic

from compiler.build_manager import BuildManager, BuildResult
from compiler.environment import (
    detect_msvc_environment as _detect_msvc_environment,
)
from compiler.environment import dui_environment_report as _dui_environment_report
from compiler.environment import (
    environment_report as _environment_report,
)
from compiler.environment import (
    ide_tools_root as _ide_tools_root,
)
from compiler.environment import (
    inspect_bundled_toolchain as _inspect_bundled_toolchain,
)
from compiler.environment import (
    resolve_toolchain_configuration as _resolve_toolchain_configuration,
)
from compiler.process_executor import CancellationToken
from model import project_metadata
from model.ast import Program
from model.build_configuration import BuildConfiguration
from modules.call_validation import CallValidationIssue


class BuildStatus(str, Enum):
    """任务的公开状态，终态只在执行线程清理完成后写入。"""

    RUNNING = "running"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"
    FAILED = "failed"
    SUCCEEDED = "succeeded"


@dataclass(frozen=True, slots=True)
class BuildTask:
    """记录一次构建任务的状态、耗时和结果。"""

    status: BuildStatus
    started_at: float
    elapsed: float
    result: BuildResult | None = None


class BuildService:
    """为界面和其他调用方提供统一的构建用例入口。"""

    def __init__(self, manager: BuildManager | None = None):
        """初始化构建服务。

        参数：
            manager: 可选的底层构建管理器，便于替换后端和单元测试。
        """
        self.manager = manager or BuildManager()
        self.task: BuildTask | None = None
        self._lock = Lock()
        self._cancellation: CancellationToken | None = None

    def build(self, program: Program, root: str | Path, configuration: BuildConfiguration | None = None,
              dry_run: bool = False, operation: str = "build", *,
              cancellation: CancellationToken | None = None) -> BuildResult:
        """执行构建并记录任务状态。

        参数：
            program: 待构建的项目 AST。
            root: 项目根目录。
            configuration: 构建配置。
            dry_run: 是否仅返回构建计划。
            operation: build、rebuild、clean，或宿主内部使用的 debug/check。
        返回：
            构建结果。
        """
        started = monotonic()
        token = cancellation or CancellationToken()
        with self._lock:
            if self._cancellation is not None:
                raise ValueError("已有构建任务正在执行")
            self._cancellation = token
            self.task = BuildTask(BuildStatus.RUNNING, started, 0.0)
        try:
            result = self.manager.build(program, root, configuration, dry_run, operation, cancellation=token)
        except BaseException:
            with self._lock:
                self.task = BuildTask(BuildStatus.FAILED, started, monotonic() - started)
                self._cancellation = None
            raise
        else:
            status = BuildStatus.CANCELLED if result.cancelled else (
                BuildStatus.SUCCEEDED if result.success else BuildStatus.FAILED
            )
            with self._lock:
                self.task = BuildTask(status, started, monotonic() - started, result)
                self._cancellation = None
        return result

    def generate(self, program: Program, root: str | Path,
                 configuration: BuildConfiguration | None = None, *, debug_output: bool = False):
        """生成 C++ 工程并返回生成工程及文件列表。

        参数：
            program: 待生成的项目 AST。
            root: 项目根目录。
            configuration: 构建配置。
        返回：
            C++ 工程对象和生成文件路径列表。
        """
        return self.manager.generate(program, root, configuration, debug_output=debug_output)

    def validate_calls(self, program: Program, root: Path) -> tuple[CallValidationIssue, ...]:
        return self.manager.validate_calls(program, root)

    def check(
        self,
        program: Program,
        root: str | Path,
        configuration: BuildConfiguration | None = None,
        *,
        cancellation: CancellationToken | None = None,
    ) -> BuildResult:
        """在隔离目录编译检查候选程序，不发布或运行生成产物。"""
        return self.build(
            program,
            root,
            configuration,
            operation="check",
            cancellation=cancellation,
        )

    def executable_path(self, program: Program, root: str | Path,
                        configuration: BuildConfiguration | None = None) -> Path | None:
        """返回项目默认可执行文件路径，不创建文件。"""
        return self.manager.executable_path(program, root, configuration)

    def launch_executable(self, program: Program, root: str | Path,
                          configuration: BuildConfiguration | None = None, *, debug_build: bool = False) -> str:
        """解析项目启动目标，不扫描无关的可执行文件。"""
        return self.manager.launch_executable(program, root, configuration, debug_build=debug_build)

    def effective_configuration(self, configuration: BuildConfiguration, root: str | Path) -> BuildConfiguration:
        """解析项目实际使用的工具链配置。

        参数：
            configuration: 项目保存的构建配置。
            root: 项目根目录。
        返回：
            解析工具链后的构建配置；无法自动解析时保留原配置。
        """
        try:
            return _resolve_toolchain_configuration(configuration, root)
        except (OSError, TypeError, ValueError):
            return configuration

    def environment_report(self, configuration: BuildConfiguration, root: str | Path,
                           program: Program | None = None) -> list[str]:
        """生成项目构建环境诊断报告。"""
        effective = _resolve_toolchain_configuration(configuration, root)
        report = _environment_report(effective, root)
        if (
            program is not None and project_metadata.ui_framework(program.metadata) == "dui"
        ) or Path(effective.compiler).name.casefold() == "cl.exe":
            report.extend(_dui_environment_report(effective, root))
        return report

    def inspect_toolchain(self, configuration: BuildConfiguration, *, require_debugger: bool = False,
                          program: Program | None = None, project_root: str | Path = ".") -> tuple[bool, str]:
        """检查自动托管工具链是否包含构建或调试所需工具。

        参数：
            configuration: 待检查的构建配置。
            require_debugger: 是否同时检查调试器。
        返回：
            `(是否可用, 诊断信息)`。
        """
        effective = _resolve_toolchain_configuration(configuration, project_root)
        if (
            effective.auto_toolchain
            and os.name == "nt"
            and effective.platform in {"Win32", "x64"}
            and Path(effective.compiler).name.casefold() != "cl.exe"
        ):
            # 内置 MSVC 缺失时给出 MSVC/CDB 诊断，不把已移除的 MinGW
            # 目录误报成当前托管工具链的必需依赖。
            msvc = _detect_msvc_environment(project_root, effective)
            if msvc["error"]:
                return False, msvc["error"]
            if require_debugger and not msvc.get("debugger", ""):
                return False, "MSVC 调试需要 CDB；IDE 的 tools/msvc/debuggers 中未找到对应位数的 cdb.exe。"
            return True, ""
        if (
            program is not None and project_metadata.ui_framework(program.metadata) == "dui"
        ) or Path(effective.compiler).name.casefold() == "cl.exe":
            msvc = _detect_msvc_environment(project_root, effective)
            if msvc["error"]:
                return False, msvc["error"]
            if require_debugger and not msvc.get("debugger", ""):
                return False, "MSVC 调试需要 CDB；IDE 的 tools/msvc/debuggers 中未找到 cdb.exe。"
            return True, ""
        if not effective.auto_toolchain:
            return True, ""
        if effective.platform != "x64":
            return False, (
                f"普通 C++ 项目选择了 {effective.platform}，但 IDE 当前随附的 MinGW 仅支持 x64。"
                "当前也未找到可用的 IDE x86 MSVC；请选择 x64，或配置对应架构的编译器和调试器。"
            )
        tools_root = _ide_tools_root().resolve()
        bundle = _inspect_bundled_toolchain(tools_root)
        if not bundle["exists"]:
            return False, f"未找到 IDE 公共构建/调试环境目录：{tools_root}"
        required = ["compiler"] + (["debugger"] if require_debugger else [])
        missing = [name for name in required if name in bundle["missing"]]
        if missing:
            labels = {"compiler": "C++ 编译器", "debugger": "GDB/lldb-mi"}
            return False, f"IDE 公共工具目录缺少：{'、'.join(labels.get(item, item) for item in missing)}\n目录：{tools_root}"
        return True, ""

    def cancel(self) -> None:
        """立即返回；耗时的进程树终止由执行线程处理。"""
        with self._lock:
            if self.task and self._cancellation and self._cancellation.request():
                self.task = BuildTask(BuildStatus.CANCELLING, self.task.started_at,
                                      monotonic() - self.task.started_at)

    def export_log(self, path: str | Path) -> Path:
        if not self.task or not self.task.result:
            raise ValueError("没有可导出的构建日志")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.task.result.output or "", encoding="utf-8")
        return target
