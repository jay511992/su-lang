"""构建与环境配置相关方法的 Mixin。

将 MainWindow 中与 C++ 生成、构建、环境检测、构建配置相关的方法提取到独立类中，
通过多继承组合到 MainWindow。所有方法仍通过 self 访问 MainWindow 的属性与其他 Mixin 方法。
"""
from __future__ import annotations

import sys
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFileDialog

from compiler import BuildConfiguration, CProjectExporter, ExportProjectOptions
from compiler.process_executor import CancellationToken
from debug.source_map import SourceMap
from services.build_service import BuildService
from ui.build_environment_dialog import BuildConfigurationDialog

if TYPE_CHECKING:
    from ui.main_window_protocol import BuildHostProtocol


class _BuildWorker(QThread):
    """在 Qt 工作线程中执行构建服务调用，避免阻塞界面线程。"""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, service: BuildService, program, root, configuration, operation):
        """初始化构建工作线程。

        参数：
            service: 应用层构建服务。
            program: 待构建项目。
            root: 项目根目录。
            configuration: 构建配置。
            operation: build、rebuild 或 clean。
        """
        super().__init__()
        self.service = service
        # 界面线程只做一次只读序列化快照；AST 重建放到工作线程，避免大项目
        # 点击构建时 deepcopy 卡住界面第一帧。
        self._program_type = type(program)
        self._program_data = program.to_dict()
        self.root = Path(root)
        self.configuration = type(configuration).from_dict(configuration.to_dict())
        self.operation = operation
        self.cancellation = CancellationToken()
        self.stop_requested = False

    def requestInterruption(self) -> None:
        """保留 Qt 接口，同时覆盖线程尚未启动时的取消竞态。"""
        self.stop_requested = True
        self.cancellation.request()
        self.service.cancel()
        super().requestInterruption()

    def run(self) -> None:
        """在线程中执行构建并发出成功或失败信号。"""
        try:
            program = self._program_type.from_dict(self._program_data)
            result = self.service.build(program, self.root, self.configuration,
                                        dry_run=False, operation=self.operation, cancellation=self.cancellation)
        except Exception as error:  # noqa: BLE001 - 线程边界必须把未知异常转换为 Qt 信号
            self.failed.emit(str(error))
        else:
            self.completed.emit(result)


class BuildMixin:
    """C++ 生成、构建、环境检测与构建配置相关方法集合。"""

    _build_worker: _BuildWorker | None

    def _effective_build_configuration(self: BuildHostProtocol) -> BuildConfiguration:
        """返回构建服务解析后的当前项目配置。"""
        configuration = self.document.get_build_configuration()
        return self.build_service.effective_configuration(configuration, self._project_root())

    def _sync_build_controls(self: BuildHostProtocol) -> None:
        if not hasattr(self, "configuration_combo"):
            return
        self._updating_build_controls = True
        try:
            for combo, value in (
                (self.configuration_combo, self.build_configuration.name),
                (self.platform_combo, "32 位" if self.build_configuration.platform == "Win32" else "64 位"),
            ):
                if combo.findText(value) < 0:
                    combo.addItem(value)
                combo.setCurrentText(value)
        finally:
            self._updating_build_controls = False
        self.build_action.setText("编译")
        self.build_action.setToolTip(f"{self.build_action.text()}  Ctrl+Shift+B\n"
                                     f"{self.build_configuration.name} · {self.build_configuration.platform}\n"
                                     "使用工具栏独立按钮重新编译、清理和检查项目")
        self._update_debug_actions()

    def _configuration_changed(self: BuildHostProtocol, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        configuration.name = value
        self._apply_build_configuration(configuration)

    def _platform_changed(self: BuildHostProtocol, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        if value == "32 位":
            configuration.platform = "Win32"
        else:
            configuration.platform = "x64"
        self._apply_build_configuration(configuration)

    def _apply_build_configuration(self: BuildHostProtocol, configuration: BuildConfiguration) -> bool:
        if not self.has_open_project:
            return False
        try:
            if self._execution_active():
                raise ValueError("请先停止当前构建或程序，再修改环境")
            configuration.resolve_directories(self._project_root())
            changed = self.document.set_build_configuration(configuration)
            self.build_configuration = configuration
            self.refresh_project_tree()
            self._update_window_title()
            if changed:
                self.output_message(f"[配置] 当前环境：{configuration.name} · {configuration.platform}")
            return True
        except ValueError as error:
            self._sync_build_controls()
            self._report_execution_error(f"环境配置无效：{error}")
            return False


    def configure_build_environment(self: BuildHostProtocol, _checked: bool = False, *, tab: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            self._launch_debug_after_config = False
            return
        dialog = BuildConfigurationDialog(self.document.get_build_configuration(), self, self._project_root(), tab)
        try:
            dialog.auto_detect_tools()
            if dialog.exec() == dialog.DialogCode.Accepted:
                self._apply_build_configuration(dialog.values())
        except (OSError, ValueError, TypeError) as error:
            self._report_execution_error(f"环境配置无效：{error}")
        finally:
            self._launch_debug_after_config = False
            dialog.deleteLater()

    def detect_build_environment(self: BuildHostProtocol) -> None:
        self.show_output_tab("输出")
        self.output_message(f"[IDE] Python {sys.version.split()[0]} · {sys.executable}")
        for line in self.build_service.environment_report(
            self.document.get_build_configuration(), self._project_root(), self.document.program,
        ):
            self.output_message(f"[环境] {line}")

    def check_project(self: BuildHostProtocol) -> bool:
        if not self.has_open_project:
            return False
        self.show_output_tab("输出")
        try:
            # 编译前强制提交所有表格页面，确保未失焦的单元格也参与预检。
            self.sync_all_pages(force=True)
            errors = self._project_validation_errors()
            if errors:
                self._report_execution_error(
                    "文档检查未通过：",
                    diagnostics=errors,
                )
                self.statusBar().showMessage("文档检查未通过", 5000)
                return False
            self.output_message(f"[检查] {self.document.program.name}：结构、语法与函数调用检查通过。")
            self.output_message("[说明] 已检查易源码语法、参数数量和可推断类型；尚未执行或编译代码。")
            self.statusBar().showMessage("文档检查通过", 5000)
            return True
        except (KeyError, ValueError) as error:
            self._report_execution_error(f"文档检查失败：{error}")
            return False

    def export_cpp_project(self: BuildHostProtocol) -> None:
        if not self.has_open_project or self._execution_active():
            return
        try:
            # 编译前强制提交所有表格页面，确保未失焦的单元格也参与预检。
            self.sync_all_pages(force=True)
            errors = self._project_validation_errors()
            if errors:
                self._report_execution_error(
                    "导出前检查失败：",
                    diagnostics=errors,
                )
                return
            directory = QFileDialog.getExistingDirectory(self, "选择 C++ 导出目录", str(self._project_root() / "export"))
            if not directory:
                return
            result = CProjectExporter().export(self.document.program, ExportProjectOptions(Path(directory)))
            self.show_output_tab("输出")
            self.output.clear()
            self.output.appendPlainText("\n".join(result.report))
            self.output.appendPlainText(f"[完成] C++ 项目已导出：{result.output_dir}")
            self.statusBar().showMessage("C++ 项目导出完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"导出 C++ 项目失败：{error}")

    def build_cpp_project(self: BuildHostProtocol, operation: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            return
        if isinstance(operation, bool):
            operation = "build"
        self.show_output_tab("输出")
        self.output_panel.clear_execution_records()
        try:
            # 编译前强制提交所有表格页面，确保未失焦的单元格也参与预检。
            self.sync_all_pages(force=True)
            # 编译前完整校验易代码，包含函数参数数量和类型，
            # 预检失败时不启动后台 C++ 编译。
            errors = self._project_validation_errors()
            if errors:
                self._report_execution_error("C++ 构建失败：", diagnostics=errors)
                return
            configuration = self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=False):
                return
            root = self._project_root()
            label = {"build": "编译", "rebuild": "重新编译", "clean": "清理编译产物"}[operation]
            self.output.appendPlainText(f"[开始] {label}\n[配置] {configuration.name} · {configuration.platform}")
            if self.current_file is None:
                raise ValueError("请先保存项目，再执行实际构建")
            if not self._save_before_build(sync_pages=False, validate=False):
                return
            self._start_build_worker(self.document.program, root, configuration, operation,
                                     lambda result: self._finish_build(result, operation))
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"C++ 构建失败：{error}")

    def _save_before_build(
        self: BuildHostProtocol,
        *,
        sync_pages: bool = True,
        validate: bool = True,
    ) -> bool:
        """编译前提交打开页面的草稿并持久化项目。"""
        if sync_pages:
            self.sync_all_pages(validate=validate)
        if not self.document.dirty:
            return True
        if self.current_file is None or not self._save_to(
            self.current_file,
            validate=validate,
            sync_pages=False,
        ):
            self._report_execution_error("项目存在未保存代码，保存失败，已取消编译。")
            return False
        return True

    def _start_build_worker(self: BuildHostProtocol, program, root, configuration, operation, callback) -> None:
        current = getattr(self, "_build_worker", None)
        if current is not None and current.isRunning():
            self.statusBar().showMessage("已有编译任务正在执行", 3000)
            return
        worker = _BuildWorker(self.build_service, program, root, configuration, operation)
        self._build_worker = worker
        self._build_task_active = True
        self._build_started_at = monotonic()
        self.output.appendPlainText(f"[构建] 开始 {operation} · {configuration.name} · {configuration.platform}")
        self.output.appendPlainText(f"[项目] {root}")
        self.output.appendPlainText(f"[配置] {configuration.name} · {configuration.platform}")
        worker.completed.connect(callback)
        worker.failed.connect(lambda message: self._finish_build_error(message, operation))
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._on_build_worker_finished)
        self._update_debug_actions()
        self.statusBar().showMessage("正在编译…", 0)
        worker.start()

    def _shutdown_build_worker(self: BuildHostProtocol, timeout_ms: int = 1500) -> bool:
        """停止并清理构建线程，返回宿主窗口是否可安全销毁。

        作为窗口关闭与测试拆卸共用的生命周期入口：线程仍在运行时先请求中断
        并等待，超时返回 ``False`` 让调用方保留窗口，避免销毁运行中的
        ``QThread`` 触发 Qt 致命错误；线程已结束时立即释放宿主引用，不再
        依赖 ``deleteLater`` 的事件循环投递，消除测试间的线程残留与累积超时。
        """
        worker = getattr(self, "_build_worker", None)
        if worker is None:
            # 线程已回收但状态标志未复位时也要清理，否则 _execution_active()
            # 会一直认为仍有构建在执行。
            self._build_task_active = False
            return True
        if worker.isRunning():
            worker.requestInterruption()
            if not worker.wait(timeout_ms):
                return False
        self._build_worker = None
        self._build_task_active = False
        return True

    def _on_build_worker_finished(self: BuildHostProtocol) -> None:
        self._build_worker = None
        self._build_task_active = False
        self._update_debug_actions()
        if getattr(self, "_launch_after_build", False):
            self._launch_after_build = False
            QTimer.singleShot(0, self.run_project)
        elif getattr(self, "_start_debug_after_build", False):
            self._start_debug_after_build = False
            QTimer.singleShot(0, self._start_debug_session)

    def _build_diagnostic_lines(self: BuildHostProtocol, result) -> list[str]:
        """把构建结果里的结构化调用问题补成可定位的诊断行。"""
        issues = getattr(result, "diagnostics", ()) or ()
        return [self._format_validation_issue(issue) for issue in issues]

    def _finish_build(self: BuildHostProtocol, result, operation: str) -> None:
        if getattr(result, "cancelled", False):
            self._launch_after_build = False
            self._start_debug_after_build = False
            self.output.appendPlainText(result.output or "构建已取消。")
            self.statusBar().showMessage("编译已取消", 5000)
            return
        generated_project = getattr(result, "generated_project", None)
        if generated_project is not None:
            source_positions = {}
            for code_file in self.document.program.code_files:
                for statement_id, (line, _end) in self.document.get_statement_line_ranges(code_file.id).items():
                    source_positions[statement_id] = (code_file.id, line)
            self._diagnostic_source_map = SourceMap.from_generated(generated_project.files, source_positions)
            self.output_panel.errors.refresh_locations()
        diagnostics = self._build_diagnostic_lines(result)
        if diagnostics:
            # 构建器只发出语句消息，界面统一补齐“文件:行:列”，错误列表
            # 才能显示文件列并支持双击定位。
            self.output.appendPlainText("函数调用检查失败：")
            self.output.appendPlainText("\n".join(diagnostics))
        elif result.output:
            self.output.appendPlainText(result.output)
        if not result.success:
            QApplication.beep()
            if diagnostics:
                self.output_panel.errors.appendPlainText(
                    "\n".join(f"[错误] {line}" for line in diagnostics)
                )
            elif result.output:
                self.output_panel.errors.appendPlainText(result.output)
            self.show_output_tab("错误列表")
        if result.output_path:
            self.output.appendPlainText(f"[输出] {result.output_path}")
        elapsed = monotonic() - getattr(self, "_build_started_at", monotonic())
        self.output.appendPlainText(f"[构建] {'已完成' if result.success else '失败'} · {elapsed:.2f}s")
        self.statusBar().showMessage("编译完成" if result.success else "编译失败", 5000)
        self._update_debug_actions()

    def _finish_build_error(self: BuildHostProtocol, message: str, operation: str) -> None:
        self._report_execution_error(f"C++ 构建失败：{message}")
        self.output.appendPlainText(f"[构建] 任务异常 · {operation}")
        self._launch_after_build = False
        self._update_debug_actions()

    def _ensure_managed_tool_directory(self: BuildHostProtocol, configuration: BuildConfiguration, *, require_debugger: bool) -> bool:
        """确保自动托管模式下共享 IDE 工具目录可用。

        在启动 CMake/GDB 之前检查便携工具包是否存在，若缺失则直接提示并给出环境对话框入口。
        手动配置模式保留原有的 PATH/自定义工具行为。
        """
        available, message = self.build_service.inspect_toolchain(
            configuration,
            require_debugger=require_debugger,
            program=self.document.program,
            project_root=self._project_root(),
        )
        if not available:
            self._report_execution_error(
                message + "\n请打开项目环境安装或修复工具后重试。",
            )
        return available

    def _project_root(self: BuildHostProtocol) -> Path:
        if self.current_file is not None:
            return self.current_file.parent.resolve()
        return Path.cwd().resolve()

