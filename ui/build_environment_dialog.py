from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from compiler.environment import detect_toolchain, environment_report, ide_tools_root, resolve_toolchain_configuration
from model.build_configuration import BuildConfiguration


class _ToolchainInstallThread(QThread):
    progress = Signal(str)
    outcome = Signal(bool, str)

    def __init__(self, destination: Path, parent=None):
        super().__init__(parent)
        self.destination = destination

    def run(self) -> None:
        try:
            from compiler.toolchain_installer import install_toolchain

            install_toolchain(self.destination, self.progress.emit)
        except Exception as error:  # noqa: BLE001 — 线程边界必须兜底，避免工作线程静默终止
            self.outcome.emit(False, str(error))
        else:
            self.outcome.emit(True, "IDE 构建与调试环境已安装")


class BuildConfigurationDialog(QDialog):
    def __init__(self, configuration: BuildConfiguration, parent=None, project_root: str | Path = ".", tab: str = "build"):
        super().__init__(parent)
        self.project_root = Path(project_root).resolve()
        self._install_thread: _ToolchainInstallThread | None = None
        self._install_result: tuple[bool, str] | None = None
        self._manual_tool_values = {
            key: getattr(configuration, key)
            for key in ("cmake_path", "compiler", "debugger", "cmake_generator", "platform")
        }
        self._last_managed_mode = configuration.auto_toolchain
        self.setWindowTitle("项目环境 · 构建 / 运行 / 调试")
        self.setObjectName("BuildEnvironmentDialog")
        self.resize(690, 630)
        self.setMinimumSize(580, 530)
        self.tabs = QTabWidget()
        self.name_edit = self._combo(BuildConfiguration.CONFIGURATIONS, configuration.name)
        self.platform_edit = self._combo(BuildConfiguration.PLATFORMS, configuration.platform)
        self.generator_edit = self._combo(BuildConfiguration.CMAKE_GENERATORS, configuration.cmake_generator)
        self.generator_edit.currentTextChanged.connect(self._generator_changed)
        self.cmake_edit = QLineEdit(configuration.cmake_path)
        self.cmake_field = self._path_field(self.cmake_edit)
        self.compiler_edit = QLineEdit(configuration.compiler)
        self.compiler_edit.setPlaceholderText("MSVC 自动选择；Ninja 可指定 C++ 编译器")
        self.compiler_field = self._path_field(self.compiler_edit)
        self.managed_toolchain_check = QCheckBox("使用 IDE 管理的工具链（推荐）")
        self.managed_toolchain_check.setChecked(configuration.auto_toolchain)
        self.hash_build_symbols_check = QCheckBox("编译和调试时转换为哈希符号")
        self.hash_build_symbols_check.setChecked(configuration.hash_build_symbols)
        self.hash_build_symbols_check.setToolTip(
            "开启后，程序集、类型、函数、参数和变量按稳定节点 ID 生成为 su_xxxxxx；"
            "关闭后构建源码使用可读名称。C++ 预览不受此选项影响。"
        )
        self._visual_studio_platform = configuration.platform if configuration.platform != "native" else "x64"
        self.build_dir_edit = QLineEdit(configuration.build_dir)
        self.build_dir_edit.setToolTip("发布产物位于项目根目录 build/32 或 build/64；Debug 缓存位于 .sulang")
        self.output_dir_edit = QLineEdit(configuration.output_dir)
        self.output_dir_edit.setToolTip("C++ 生成源码固定保存在项目目录内，便于 IDE 管理")
        self.restore_directories_button = QPushButton("恢复 IDE 默认目录")
        self.restore_directories_button.setToolTip("恢复构建、生成源码和运行/调试目录，清除自定义工作目录")
        self.restore_directories_button.clicked.connect(self.restore_default_directories)
        build_page = QWidget()
        build_form = QFormLayout(build_page)
        build_form.setSpacing(12)
        build_form.addRow(self.managed_toolchain_check)
        build_form.addRow(self.hash_build_symbols_check)
        for label, editor in (("活动配置", self.name_edit), ("目标平台", self.platform_edit),
                              ("CMake 生成器", self.generator_edit), ("CMake 程序", self.cmake_field),
                              ("C++ 编译器", self.compiler_field), ("构建目录", self.build_dir_edit),
                              ("生成源码目录", self.output_dir_edit)):
            build_form.addRow(label, editor)
        build_form.addRow(self.restore_directories_button)
        build_hint = QLabel(f"Debug 编译缓存保存在 {BuildConfiguration.IDE_DIRECTORY}；发布配置将目标产物输出到项目根目录 build/32 或 build/64。")
        build_hint.setWordWrap(True)
        build_hint.setObjectName("PanelHint")
        build_form.addRow(build_hint)
        self.tabs.addTab(build_page, "构建配置")
        self._generator_changed(self.generator_edit.currentText())

        self.executable_edit = QLineEdit(configuration.executable)
        self.executable_edit.setPlaceholderText("留空自动选择当前项目、平台和配置的构建目标")
        self.debugger_edit = QLineEdit(configuration.debugger)
        self.debugger_edit.setPlaceholderText("自动检测 GDB / lldb-mi 路径")
        self.debugger_field = self._path_field(self.debugger_edit)
        self.working_directory_edit = QLineEdit(configuration.working_directory)
        self.working_directory_edit.setPlaceholderText("留空使用下方 IDE 运行/调试目录")
        self.debug_dir_edit = QLineEdit(configuration.debug_dir)
        self.debug_dir_edit.setToolTip("IDE 在项目内自动创建此目录，运行产生的文件与项目源码分开保存")
        self.arguments_edit = QPlainTextEdit()
        self.arguments_edit.setPlainText("\n".join(configuration.arguments))
        self.arguments_edit.setPlaceholderText("每行一个参数，含空格的参数无需加引号；不经过命令解释器")
        self.arguments_edit.setMaximumHeight(140)
        run_page = QWidget()
        run_form = QFormLayout(run_page)
        run_form.setSpacing(12)
        run_form.addRow("启动程序", self._path_field(self.executable_edit))
        run_form.addRow("调试器程序", self.debugger_field)
        run_form.addRow("工作目录", self._path_field(self.working_directory_edit, directory=True))
        run_form.addRow("运行/调试目录", self.debug_dir_edit)
        run_form.addRow("程序参数", self.arguments_edit)
        debugger_hint = QLabel("启动程序留空时自动选择当前构建目标。工作目录留空时使用 IDE 运行/调试目录，默认是项目内的 "
                              f"{BuildConfiguration.DEFAULT_DEBUG_DIR}。调试器支持 GDB 或 lldb-mi。")
        debugger_hint.setWordWrap(True)
        debugger_hint.setObjectName("PanelHint")
        run_form.addRow(debugger_hint)
        self.tabs.addTab(run_page, "运行与调试")

        self.environment_edit = QPlainTextEdit()
        self.environment_edit.setPlainText("\n".join(f"{name}={value}" for name, value in configuration.environment.items()))
        self.environment_edit.setPlaceholderText("每行 NAME=VALUE。只覆盖子进程环境，不修改系统 PATH。")
        self.detection_output = QPlainTextEdit()
        self.detection_output.setReadOnly(True)
        self.detection_output.setMaximumHeight(145)
        self.detect_button = QPushButton("检测本机环境")
        self.detect_button.clicked.connect(self.detect_environment)
        self.auto_button = QPushButton("自动填充工具路径")
        self.auto_button.setToolTip("优先从 IDE 工具目录查找 CMake、C++ 编译器和 GDB / lldb-mi，再检查 PATH")
        self.auto_button.clicked.connect(self.auto_detect_tools)
        self.install_button = QPushButton("安装 IDE 构建与调试环境")
        self.install_button.setToolTip("将 CMake、Ninja、GCC 和 GDB 安装到 IDE 工具目录，完成后自动配置")
        self.install_button.clicked.connect(self.install_tools)
        environment_page = QWidget()
        environment_layout = QVBoxLayout(environment_page)
        notice = QLabel("项目级环境覆盖（随 .suproj 保存，请勿填写密码或密钥）")
        notice.setWordWrap(True)
        environment_layout.addWidget(notice)
        environment_layout.addWidget(self.environment_edit, 1)
        environment_layout.addWidget(self.detect_button)
        environment_layout.addWidget(self.auto_button)
        environment_layout.addWidget(self.install_button)
        self.tool_directory_label = QLabel(f"IDE 工具目录：{ide_tools_root()}")
        self.tool_directory_label.setWordWrap(True)
        self.tool_directory_label.setObjectName("PanelHint")
        environment_layout.addWidget(self.tool_directory_label)
        environment_layout.addWidget(self.detection_output)
        self.tabs.addTab(environment_page, "环境变量")
        self.tabs.setCurrentIndex({"build": 0, "run": 1, "environment": 2}.get(tab, 0))

        self.error_label = QLabel()
        self.error_label.setObjectName("EditorError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept_values)
        self.buttons.rejected.connect(self.reject)
        runtime = QLabel(f"IDE 运行环境：Python {sys.version.split()[0]} · 项目虚拟环境" if sys.prefix != sys.base_prefix
                         else f"IDE 运行环境：Python {sys.version.split()[0]}")
        runtime.setToolTip(sys.executable)
        runtime.setObjectName("PanelHint")
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.error_label)
        layout.addWidget(runtime)
        layout.addWidget(self.buttons)
        self.managed_toolchain_check.toggled.connect(self._toolchain_mode_changed)
        self._toolchain_mode_changed(self.managed_toolchain_check.isChecked())

    @staticmethod
    def _combo(items: tuple[str, ...], value: str) -> QComboBox:
        combo = QComboBox()
        combo.addItems(items)
        combo.setCurrentText(value)
        return combo

    def _path_field(self, editor: QLineEdit, directory: bool = False) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(editor, 1)
        button = QPushButton("浏览…")
        button.clicked.connect(lambda: self._browse(editor, directory))
        layout.addWidget(button)
        return container

    def _browse(self, editor: QLineEdit, directory: bool) -> None:
        if directory:
            selected = QFileDialog.getExistingDirectory(self, "选择工作目录", str(self.project_root))
        else:
            selected, _filter = QFileDialog.getOpenFileName(self, "选择程序", str(self.project_root))
        if selected:
            editor.setText(selected)

    def _generator_changed(self, generator: str) -> None:
        """Keep compiler input consistent with the selected CMake generator."""
        is_ninja = generator.startswith("Ninja")
        self.compiler_field.setEnabled(is_ninja and not self.managed_toolchain_check.isChecked())
        if not is_ninja:
            self.compiler_edit.clear()
            self.compiler_edit.setPlaceholderText("Visual Studio 生成器会自动选择 MSVC 工具链")
            if self.platform_edit.currentText() == "native":
                self.platform_edit.setCurrentText(self._visual_studio_platform)
        else:
            self.compiler_edit.setPlaceholderText("可选：g++ / clang++ 路径")
            if self.platform_edit.currentText() != "native":
                self._visual_studio_platform = self.platform_edit.currentText()
                self.platform_edit.setCurrentText("native")

    def _toolchain_mode_changed(self, managed: bool) -> None:
        if managed and not self._last_managed_mode:
            self._manual_tool_values = {
                "cmake_path": self.cmake_edit.text().strip(), "compiler": self.compiler_edit.text().strip(),
                "debugger": self.debugger_edit.text().strip(), "cmake_generator": self.generator_edit.currentText(),
                "platform": self.platform_edit.currentText(),
            }
        elif not managed and self._last_managed_mode:
            self._show_tool_values(self._manual_tool_values)
        self._last_managed_mode = managed
        for widget in (self.generator_edit, self.platform_edit, self.cmake_field, self.debugger_field):
            widget.setEnabled(not managed)
        self.compiler_field.setEnabled(not managed and self.generator_edit.currentText().startswith("Ninja"))

    def _show_tool_values(self, values: dict[str, str]) -> None:
        self.generator_edit.setCurrentText(values["cmake_generator"])
        self.platform_edit.setCurrentText(values["platform"])
        self.cmake_edit.setText(values["cmake_path"])
        self.compiler_edit.setText(values["compiler"])
        self.debugger_edit.setText(values["debugger"])

    def restore_default_directories(self) -> None:
        self.build_dir_edit.setText(BuildConfiguration.DEFAULT_BUILD_DIR)
        self.output_dir_edit.setText(BuildConfiguration.DEFAULT_OUTPUT_DIR)
        self.debug_dir_edit.setText(BuildConfiguration.DEFAULT_DEBUG_DIR)
        self.working_directory_edit.clear()
        self.error_label.hide()

    def values(self, *, validate: bool = True) -> BuildConfiguration:
        environment: dict[str, str] = {}
        for number, line in enumerate(self.environment_edit.toPlainText().splitlines(), 1):
            if not line.strip():
                continue
            if "=" not in line:
                raise ValueError(f"第 {number} 行环境变量缺少 = 分隔符")
            name, value = line.split("=", 1)
            name = name.strip()
            if name.casefold() in {key.casefold() for key in environment}:
                raise ValueError(f"第 {number} 行环境变量名称重复：{name}")
            environment[name] = value
        arguments = self.arguments_edit.toPlainText()
        configuration = BuildConfiguration(
            name=self.name_edit.currentText(), cmake_generator=self.generator_edit.currentText(),
            platform=self.platform_edit.currentText(), cmake_path=self.cmake_edit.text().strip(),
            compiler=self.compiler_edit.text().strip(), build_dir=self.build_dir_edit.text().strip(),
            output_dir=self.output_dir_edit.text().strip(), debug_dir=self.debug_dir_edit.text().strip(),
            environment=environment,
            auto_toolchain=self.managed_toolchain_check.isChecked(),
            hash_build_symbols=self.hash_build_symbols_check.isChecked(),
            debugger=self.debugger_edit.text().strip(),
            executable=self.executable_edit.text().strip(),
            working_directory=self.working_directory_edit.text().strip(),
            arguments=arguments.split("\n") if arguments else [],
        )
        if configuration.auto_toolchain:
            for key, value in self._manual_tool_values.items():
                setattr(configuration, key, value)
        if validate:
            configuration.resolve_directories(self.project_root)
            configuration.resolve_debug_directory(self.project_root)
        return configuration

    def _accept_values(self) -> None:
        if self._install_thread is not None:
            return
        try:
            self.values()
        except (OSError, TypeError, ValueError) as error:
            self.error_label.setText(str(error))
            self.error_label.show()
            return
        self.accept()

    def detect_environment(self) -> None:
        try:
            self.detection_output.setPlainText("\n".join(environment_report(self.values(), self.project_root)))
            self.error_label.hide()
        except (OSError, TypeError, ValueError) as error:
            self.error_label.setText(str(error))
            self.error_label.show()

    def auto_detect_tools(self) -> None:
        try:
            # Detection can repair blank tool fields before full profile
            # validation (for example when the CMake path has been cleared).
            configuration = self.values(validate=False)
            if not configuration.auto_toolchain and not configuration.cmake_path:
                detected = detect_toolchain(self.project_root, configuration)
                if detected.get("cmake_path"):
                    configuration = replace(configuration, cmake_path=detected["cmake_path"])
            resolved = resolve_toolchain_configuration(configuration, self.project_root)
            self._show_tool_values({key: getattr(resolved, key) for key in self._manual_tool_values})
            detected = detect_toolchain(self.project_root, resolved)
            if detected.get("cmake_path"):
                self.cmake_edit.setText(detected["cmake_path"])
            # Keep Visual Studio profiles free of an explicit compiler path;
            # MSVC is selected by the generator/toolchain environment.
            if (self.generator_edit.currentText().startswith("Ninja") and
                    detected.get("compiler")):
                self.compiler_edit.setText(detected["compiler"])
            if detected.get("debugger"):
                self.debugger_edit.setText(detected["debugger"])
            self.detect_environment()
        except (OSError, TypeError, ValueError, AttributeError) as error:
            self.error_label.setText(str(error))
            self.error_label.show()

    def install_tools(self) -> None:
        if self._install_thread is not None:
            return
        self.error_label.hide()
        self.tabs.setCurrentIndex(2)
        self.detection_output.setPlainText(f"正在准备 IDE 工具目录：{ide_tools_root()}")
        self.tabs.setEnabled(False)
        self.buttons.setEnabled(False)
        self.install_button.setText("正在安装，请稍候…")
        self._install_result = None
        thread = _ToolchainInstallThread(ide_tools_root(), self)
        self._install_thread = thread
        thread.progress.connect(self.detection_output.appendPlainText)
        thread.outcome.connect(self._record_install_result)
        thread.finished.connect(self._install_finished)
        thread.start()

    def _record_install_result(self, successful: bool, message: str) -> None:
        self._install_result = successful, message

    def _install_finished(self) -> None:
        thread = self._install_thread
        self._install_thread = None
        if thread is not None:
            thread.deleteLater()
        self.tabs.setEnabled(True)
        self.buttons.setEnabled(True)
        self.install_button.setText("安装 IDE 构建与调试环境")
        successful, message = self._install_result or (False, "安装任务未返回结果，请重试")
        if successful:
            self.auto_detect_tools()
            self.detection_output.appendPlainText(message)
        else:
            self.detection_output.appendPlainText(message)
            self.error_label.setText(f"环境安装失败：{message}。可点击安装按钮重试。")
            self.error_label.show()

    def done(self, result: int) -> None:
        if self._install_thread is None:
            super().done(result)

    def reject(self) -> None:
        if self._install_thread is None:
            super().reject()

    def closeEvent(self, event) -> None:
        if self._install_thread is not None:
            event.ignore()
            return
        super().closeEvent(event)
