"""构建与环境配置相关方法的 Mixin。

将 MainWindow 中与 C++ 生成、构建、环境检测、构建配置相关的方法提取到独立类中，
通过多继承组合到 MainWindow。所有方法仍通过 self 访问 MainWindow 的属性与其他 Mixin 方法。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QFileDialog, QMessageBox

from compiler import BuildConfiguration, CProjectExporter, ExportProjectOptions
from ui import main_window as _mw


class BuildMixin:
    """C++ 生成、构建、环境检测与构建配置相关方法集合。"""

    def _effective_build_configuration(self) -> BuildConfiguration:
        configuration = self.document.get_build_configuration()
        try:
            return _mw.resolve_toolchain_configuration(configuration, self._project_root())
        except (OSError, ValueError):
            return configuration

    def _sync_build_controls(self) -> None:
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
        with QSignalBlocker(self.preview_action):
            self.preview_action.setChecked(self.build_configuration.dry_run)
        self.build_action.setText("编译（预演）" if self.build_configuration.dry_run else "编译")
        self.build_action.setToolTip(f"{self.build_action.text()}  Ctrl+Shift+B\n"
                                     f"{self.build_configuration.name} · {self.build_configuration.platform}\n"
                                     "使用工具栏独立按钮重新构建、清理、检查项目和切换预演")
        self._update_debug_actions()

    def _configuration_changed(self, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        configuration.name = value
        self._apply_build_configuration(configuration)

    def _platform_changed(self, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        if value == "32 位":
            configuration.platform = "Win32"
        else:
            configuration.platform = "native" if configuration.cmake_generator.startswith("Ninja") else "x64"
        self._apply_build_configuration(configuration)

    def _apply_build_configuration(self, configuration: BuildConfiguration) -> bool:
        if not self.has_open_project:
            return False
        try:
            if self._execution_active():
                raise ValueError("请先停止当前构建或程序，再修改环境")
            configuration.resolve_directories(self._project_root())
            changed = self.document.set_build_configuration(configuration)
            self.refresh_project_tree()
            self._update_window_title()
            if changed:
                self.output_message(f"[配置] 当前环境：{configuration.name} · {configuration.platform}")
            return True
        except ValueError as error:
            self._sync_build_controls()
            QMessageBox.warning(self, "环境配置无效", str(error))
            return False

    def _preview_changed(self, checked: bool) -> None:
        configuration = self.document.get_build_configuration()
        configuration.dry_run = checked
        self._apply_build_configuration(configuration)

    def configure_build_environment(self, _checked: bool = False, *, tab: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            self._launch_debug_after_config = False
            return
        dialog = _mw.BuildConfigurationDialog(self.document.get_build_configuration(), self, self._project_root(), tab)
        try:
            dialog.auto_detect_tools()
            if dialog.exec() == dialog.DialogCode.Accepted:
                self._apply_build_configuration(dialog.values())
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "环境配置无效", str(error))
        finally:
            self._launch_debug_after_config = False
            dialog.deleteLater()

    def detect_build_environment(self) -> None:
        self.show_output_tab("输出")
        self.output_message(f"[IDE] Python {sys.version.split()[0]} · {sys.executable}")
        for line in _mw.environment_report(self.document.get_build_configuration(), self._project_root()):
            self.output_message(f"[环境] {line}")

    def check_project(self) -> bool:
        if not self.has_open_project:
            return False
        self.show_output_tab("输出")
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            if errors:
                for issue in errors:
                    self.output_message(f"[错误] {issue.message}")
                self.statusBar().showMessage("文档检查未通过", 5000)
                return False
            self.output_message(f"[检查] {self.document.program.name}：声明检查通过。")
            self.output_message("[说明] 仅检查文档结构；尚未执行或编译代码。")
            self.statusBar().showMessage("文档检查通过", 5000)
            return True
        except (KeyError, ValueError) as error:
            self._report_execution_error(f"文档检查失败：{error}")
            return False

    def generate_cpp_project(self) -> None:
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("转换报告")
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            self.output_panel.conversion_report.clear()
            if errors:
                self.output_panel.conversion_report.appendPlainText("转换前校验失败：")
                for issue in errors:
                    self.output_panel.conversion_report.appendPlainText(f"[错误] {issue.code}: {issue.message}")
                self.statusBar().showMessage("C++ 转换未执行", 5000)
                return
            project, generated = self.build_manager.generate(self.document.program, self._project_root(), self.build_configuration)
            self.output_panel.conversion_report.appendPlainText(f"项目：{project.name}")
            for diagnostic in project.diagnostics:
                self.output_panel.conversion_report.appendPlainText(f"[警告] {diagnostic}")
            for target in generated:
                self.output_panel.conversion_report.appendPlainText(f"[生成] {target}")
            self.output_panel.conversion_report.appendPlainText("[完成] C++ 工程已生成，可使用 CMake 构建。")
            self.refresh_project_tree()
            self.statusBar().showMessage("C++ 工程生成完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self.output_panel.conversion_report.appendPlainText(f"[错误] {error}")
            self._report_execution_error(f"生成 C++ 工程失败：{error}", tab="转换报告")

    def export_cpp_project(self) -> None:
        if not self.has_open_project or self._execution_active():
            return
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            if errors:
                self._report_execution_error("导出前检查失败：\n" + "\n".join(issue.message for issue in errors), tab="转换报告")
                return
            directory = QFileDialog.getExistingDirectory(self, "选择 C++ 导出目录", str(self._project_root() / "export"))
            if not directory:
                return
            result = CProjectExporter().export(self.document.program, ExportProjectOptions(Path(directory)))
            self.show_output_tab("转换报告")
            self.output_panel.conversion_report.clear()
            self.output_panel.conversion_report.appendPlainText("\n".join(result.report))
            self.output_panel.conversion_report.appendPlainText(f"[完成] C++ 项目已导出：{result.output_dir}")
            self.statusBar().showMessage("C++ 项目导出完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"导出 C++ 项目失败：{error}", tab="转换报告")

    def build_cpp_project(self, operation: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            return
        if isinstance(operation, bool):
            operation = "build"
        self.show_output_tab("构建")
        try:
            self.sync_all_pages()
            errors = [issue.message for issue in self.document.validate() if issue.level == "error"]
            if errors:
                raise ValueError("\n".join(errors))
            configuration = self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=False):
                return
            root = self._project_root()
            plan = self.build_manager.plan(root, configuration, operation)
            self.output_panel.build_log.clear()
            self.output_panel.build_log.appendPlainText(f"[配置] {configuration.name} · {configuration.platform} · {configuration.cmake_generator}")
            if configuration.dry_run:
                result = self.build_manager.build(self.document.program, root, configuration, dry_run=True, operation=operation)
                for command in result.commands:
                    self.output_panel.build_log.appendPlainText("[预演命令] " + subprocess.list2cmdline(command))
                self.output_panel.build_log.appendPlainText(result.output)
                self.statusBar().showMessage("C++ 构建预演完成，未执行编译器", 5000)
                return
            if self.current_file is None:
                raise ValueError("请先保存项目，再执行实际构建")
            cmake = _mw.resolve_executable(configuration.cmake_path, root, plan.environment)
            if not cmake:
                raise ValueError("未找到 CMake，请检查项目环境")
            if operation == "clean" and not (plan.build_dir / "CMakeCache.txt").is_file():
                raise ValueError("当前配置尚未生成构建缓存，无需清理")
            if configuration.compiler and not _mw.resolve_executable(configuration.compiler, root, plan.environment):
                raise ValueError("未找到配置的 C++ 编译器")
            label = {"build": "构建", "rebuild": "重新构建", "clean": "清理构建产物"}[operation]
            self.output_panel.build_log.appendPlainText(f"[开始] {label}\n[工具] {cmake}\n[目录] {plan.build_dir}")
            if operation != "clean":
                self.build_manager.generate(self.document.program, root, configuration)
            self._process_kind = "build"
            self.process_runner.start([[cmake, *command[1:]] for command in plan.commands], root, plan.environment)
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"C++ 构建失败：{error}", tab="构建")

    def _ensure_managed_tool_directory(self, configuration: BuildConfiguration, *, require_debugger: bool) -> bool:
        """确保自动托管模式下共享 IDE 工具目录可用。

        在启动 CMake/GDB 之前检查便携工具包是否存在，若缺失则直接提示并给出环境对话框入口。
        手动配置模式保留原有的 PATH/自定义工具行为。
        """
        if not configuration.auto_toolchain:
            return True
        tools_root = _mw.ide_tools_root().resolve()
        bundle = _mw.inspect_bundled_toolchain(tools_root)
        if not bundle["exists"]:
            message = (f"未找到 IDE 公共构建/调试环境目录：{tools_root}\n"
                       "请在“项目环境 → 环境变量”中安装或指定该目录后重试。")
            self._report_execution_error(message, tab="输出" if require_debugger else "构建")
            return False
        required = ["cmake_path", "compiler", "ninja_path"]
        if require_debugger:
            required.append("debugger")
        missing = [name for name in required if name in bundle["missing"]]
        if missing:
            labels = {"cmake_path": "CMake", "compiler": "C++ 编译器", "ninja_path": "Ninja", "debugger": "GDB/lldb-mi"}
            names = "、".join(labels.get(item, item) for item in missing)
            self._report_execution_error(
                f"IDE 公共工具目录缺少：{names}\n目录：{tools_root}\n"
                "请打开项目环境安装或修复工具后重试。",
                tab="输出" if require_debugger else "构建",
            )
            return False
        return True

    def _project_root(self) -> Path:
        if self.current_file is not None:
            return self.current_file.parent.resolve()
        return Path.cwd().resolve()
