from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from time import monotonic

from compiler.build_manager import BuildManager, BuildResult
from compiler.environment import (
    detect_msvc_environment as _detect_msvc_environment,
)
from compiler.environment import (
    environment_report as _environment_report,
)
from compiler.environment import (
    ide_tools_root as _ide_tools_root,
)
from compiler.environment import (
    inspect_bundled_toolchain as _inspect_bundled_toolchain,
)
from compiler.environment import mfc_environment_report as _mfc_environment_report
from compiler.environment import (
    resolve_toolchain_configuration as _resolve_toolchain_configuration,
)
from model.ast import Program
from model.build_configuration import BuildConfiguration


@dataclass(frozen=True, slots=True)
class BuildTask:
    """记录一次构建任务的状态、耗时和结果。"""

    status: str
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

    def build(self, program: Program, root: str | Path, configuration: BuildConfiguration | None = None,
              dry_run: bool = False, operation: str = "build") -> BuildResult:
        """执行构建并记录任务状态。

        参数：
            program: 待构建的项目 AST。
            root: 项目根目录。
            configuration: 构建配置。
            dry_run: 是否仅返回构建计划。
            operation: build、rebuild 或 clean。
        返回：
            构建结果。
        """
        started = monotonic()
        self.task = BuildTask("running", started, 0.0)
        try:
            result = self.manager.build(program, root, configuration, dry_run, operation)
        except Exception:
            self.task = BuildTask("failed", started, monotonic() - started)
            raise
        self.task = BuildTask("succeeded" if result.success else "failed", started, monotonic() - started, result)
        return result

    def generate(self, program: Program, root: str | Path,
                 configuration: BuildConfiguration | None = None):
        """生成 C++ 工程并返回生成工程及文件列表。

        参数：
            program: 待生成的项目 AST。
            root: 项目根目录。
            configuration: 构建配置。
        返回：
            C++ 工程对象和生成文件路径列表。
        """
        return self.manager.generate(program, root, configuration)

    def executable_path(self, program: Program, root: str | Path,
                        configuration: BuildConfiguration | None = None) -> Path | None:
        """返回项目默认可执行文件路径，不创建文件。"""
        return self.manager.executable_path(program, root, configuration)

    def launch_executable(self, program: Program, root: str | Path,
                          configuration: BuildConfiguration | None = None) -> str:
        """解析项目启动目标，不扫描无关的可执行文件。"""
        return self.manager.launch_executable(program, root, configuration)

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
        report = _environment_report(configuration, root)
        if program is not None and program.metadata.get("ui_framework") == "mfc":
            report.extend(_mfc_environment_report(configuration, root))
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
        if program is not None and program.metadata.get("ui_framework") == "mfc":
            msvc = _detect_msvc_environment(project_root, configuration)
            if msvc["error"]:
                return False, msvc["error"]
            if require_debugger:
                return False, (
                    "MFC 项目已可使用 MSVC 编译和运行；当前调试后端是 GDB/MI，"
                    "不能可靠读取 MSVC PDB。请先使用“不调试运行”，后续接入 MSVC 调试适配器。"
                )
            return True, ""
        if not configuration.auto_toolchain:
            return True, ""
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
        if self.task and self.task.status == "running":
            self.task = BuildTask("cancelled", self.task.started_at, monotonic() - self.task.started_at)

    def export_log(self, path: str | Path) -> Path:
        if not self.task or not self.task.result:
            raise ValueError("没有可导出的构建日志")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.task.result.output or "", encoding="utf-8")
        return target
