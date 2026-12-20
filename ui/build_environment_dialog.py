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

from compiler.environment import (
    detect_toolchain,
    environment_report,
    ide_tools_root,
    managed_platform_error,
    resolve_toolchain_configuration,
)
from model.build_configuration import BuildConfiguration


class _ToolchainInstallThread(QThread):
    progress = Signal(str)
    outcome = Signal(bool, str)

    def __init__(self, destination: Path, parent=None):
        super().__init__(parent)
        self.destination = destination

    def run(self) -> None:
        try:
            required = ("x86_64-w64-mingw32-clang++.exe", "i686-w64-mingw32-clang++.exe", "lldb-mi.exe")
            missing = [name for name in required if not (self.destination / "llvm/bin" / name).is_file()]
            if missing:
                raise ValueError("请将完整 LLVM-MinGW UCRT 工具包解压到 tools/llvm，缺少：" + "、".join(missing))
        except Exception as error:  # noqa: BLE001 — 线程边界必须兜底
            self.outcome.emit(False, str(error))
        else:
            self.outcome.emit(True, "LLVM-MinGW / LLDB 环境检查通过")


class BuildConfigurationDialog(QDialog):
    """项目级构建、运行和环境设置；旧版 CMake 字段仅在模型中兼容保留。"""

    def __init__(
        self,
        configuration: BuildConfiguration,
        parent=None,
        project_root: str | Path = ".",
        tab: str = "build",
    ):
        super().__init__(parent)
        self.project_root = Path(project_root).resolve()
        self._base_configuration = configuration
        self._install_thread: _ToolchainInstallThread | None = None
        self._install_result: tuple[bool, str] | None = None
        self.setWindowTitle("项目环境 · 构建 / 运行 / 调试")
        self.setObjectName("BuildEnvironmentDialog")
        self.resize(660, 570)
        self.setMinimumSize(560, 500)

        self.tabs = QTabWidget()
        self.name_edit = self._combo(BuildConfiguration.CONFIGURATIONS, configuration.name)
        self.platform_edit = self._combo(tuple(p for p in BuildConfiguration.PLATFORMS if p != "native"), configuration.platform)
        self._filled_paths: dict[QLineEdit, str] = {}
        self.platform_edit.currentTextChanged.connect(self._platform_changed)
        self.managed_toolchain_check = QCheckBox("使用 IDE 管理的 LLVM-MinGW / LLDB")
        self.managed_toolchain_check.setChecked(configuration.auto_toolchain)
        self.compiler_edit = QLineEdit(configuration.compiler)
        self.compiler_edit.setPlaceholderText("选择目标架构的 clang++.exe 完整路径")
        self.compiler_field = self._path_field(self.compiler_edit)

        build_page = QWidget()
        build_form = QFormLayout(build_page)
        build_form.setSpacing(12)
        build_form.addRow(self.managed_toolchain_check)
        build_form.addRow("活动配置", self.name_edit)
        build_form.addRow("目标平台", self.platform_edit)
        build_form.addRow("自定义 C++ 编译器", self.compiler_field)
        build_hint = QLabel(
            "托管模式使用 LLVM-MinGW 与 LLDB。Win32 生成 32 位程序，x64 生成 64 位程序。"
        )
        build_hint.setWordWrap(True)
        build_hint.setObjectName("PanelHint")
        build_form.addRow(build_hint)
        self.tabs.addTab(build_page, "构建")

        self.executable_edit = QLineEdit(configuration.executable)
        self.executable_edit.setPlaceholderText("留空使用当前项目构建目标")
        self.debugger_edit = QLineEdit(configuration.debugger)
        self.debugger_edit.setPlaceholderText("选择与目标平台匹配的 lldb-mi.exe")
        self.debugger_field = self._path_field(self.debugger_edit)
        self.working_directory_edit = QLineEdit(configuration.working_directory)
        self.working_directory_edit.setPlaceholderText("留空使用 IDE 运行目录")
        self.arguments_edit = QPlainTextEdit()
        self.arguments_edit.setPlainText("\n".join(configuration.arguments))
        self.arguments_edit.setPlaceholderText("每行一个参数；参数不会经过命令解释器")
        self.arguments_edit.setMaximumHeight(150)

        run_page = QWidget()
        run_form = QFormLayout(run_page)
        run_form.setSpacing(12)
        run_form.addRow("启动程序", self._path_field(self.executable_edit))
        run_form.addRow("自定义调试器", self.debugger_field)
        run_form.addRow("工作目录", self._path_field(self.working_directory_edit, directory=True))
        run_form.addRow("程序参数", self.arguments_edit)
        run_hint = QLabel("启动程序、调试器和工作目录留空时均使用 IDE 自动解析结果。")
        run_hint.setWordWrap(True)
        run_hint.setObjectName("PanelHint")
        run_form.addRow(run_hint)
        self.tabs.addTab(run_page, "运行与调试")

        self.environment_edit = QPlainTextEdit()
        self.environment_edit.setPlainText(
            "\n".join(f"{name}={value}" for name, value in configuration.environment.items())
        )
        self.environment_edit.setPlaceholderText("每行 NAME=VALUE；只覆盖子进程环境")
        self.detection_output = QPlainTextEdit()
        self.detection_output.setReadOnly(True)
        self.detection_output.setPlaceholderText("点击“检测本机环境”查看编译器、调试器和输出目录")
        self.detection_output.setMinimumHeight(140)
        self.detect_button = QPushButton("检测本机环境")
        self.detect_button.clicked.connect(self.detect_environment)
        self.auto_button = QPushButton("自动填充工具路径")
        self.auto_button.clicked.connect(self.auto_detect_tools)
        self.install_button = QPushButton("检查 LLVM 工具包")
        self.install_button.clicked.connect(self.install_tools)

        environment_page = QWidget()
        environment_layout = QVBoxLayout(environment_page)
        notice = QLabel("项目级环境变量会随 .suproj 保存，请勿填写密码或密钥。")
        notice.setWordWrap(True)
        environment_layout.addWidget(notice)
        environment_layout.addWidget(self.environment_edit, 1)
        actions = QHBoxLayout()
        for button in (self.detect_button, self.auto_button, self.install_button):
            actions.addWidget(button)
        environment_layout.addLayout(actions)
        self.install_button.setToolTip(f"检查 {ide_tools_root() / 'llvm'}")
        environment_layout.addWidget(self.detection_output, 2)
        self.tabs.addTab(environment_page, "环境")
        self.tabs.setCurrentIndex({"build": 0, "run": 1, "environment": 2}.get(tab, 0))

        self.error_label = QLabel()
        self.error_label.setObjectName("EditorError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.buttons.accepted.connect(self._accept_values)
        self.buttons.rejected.connect(self.reject)
        runtime = QLabel(
            f"IDE 运行环境：Python {sys.version.split()[0]} · 项目虚拟环境"
            if sys.prefix != sys.base_prefix
            else f"IDE 运行环境：Python {sys.version.split()[0]}"
        )
        runtime.setToolTip(sys.executable)
        runtime.setObjectName("PanelHint")
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.error_label)
        layout.addWidget(runtime)
        layout.addWidget(self.buttons)
        # 改动目标平台或路径后，旧检测结果会误导用户判断当前工具链。
        for control in (self.platform_edit, self.name_edit):
            control.currentTextChanged.connect(self.detection_output.clear)
        for editor in (self.compiler_edit, self.debugger_edit, self.working_directory_edit):
            editor.textChanged.connect(self.detection_output.clear)
        self.environment_edit.textChanged.connect(self.detection_output.clear)
        self.managed_toolchain_check.toggled.connect(self._toolchain_mode_changed)
        self._toolchain_mode_changed(configuration.auto_toolchain)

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

    def _platform_changed(self, _platform: str) -> None:
        # 只清除本次自动填入且未经改写的路径，不覆盖手动输入或项目保存的路径。
        for editor, value in self._filled_paths.items():
            if editor.text() == value:
                editor.clear()
        self._filled_paths.clear()

    def _toolchain_mode_changed(self, managed: bool) -> None:
        self.detection_output.clear()
        self.auto_button.setEnabled(not managed)
        self.auto_button.setToolTip("手动模式可自动填充工具路径" if managed else "按目标平台查找 LLVM 和 LLDB")
        self.compiler_field.setEnabled(not managed)
        self.debugger_field.setEnabled(not managed)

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
        managed = self.managed_toolchain_check.isChecked()
        configuration = replace(
            self._base_configuration,
            name=self.name_edit.currentText(),
            platform=self.platform_edit.currentText(),
            # 托管模式只保存选择，不把当前 IDE 安装绝对路径写进项目。
            compiler="" if managed else self.compiler_edit.text().strip(),
            debugger="" if managed else self.debugger_edit.text().strip(),
            executable=self.executable_edit.text().strip(),
            working_directory=self.working_directory_edit.text().strip(),
            arguments=arguments.split("\n") if arguments else [],
            environment=environment,
            auto_toolchain=managed,
        )
        if validate:
            if issue := managed_platform_error(configuration):
                raise ValueError(issue)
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
            self.detection_output.setPlainText(
                "\n".join(environment_report(self.values(), self.project_root))
            )
            self.error_label.hide()
        except (OSError, TypeError, ValueError) as error:
            self.error_label.setText(str(error))
            self.error_label.show()

    def auto_detect_tools(self) -> None:
        try:
            configuration = resolve_toolchain_configuration(self.values(validate=False), self.project_root)
            detected = detect_toolchain(self.project_root, configuration)
            for name, editor in (("compiler", self.compiler_edit), ("debugger", self.debugger_edit)):
                if detected.get(name) and not editor.text().strip():
                    editor.setText(detected[name])
                    self._filled_paths[editor] = detected[name]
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
        self.install_button.setText("正在收集，请稍候…")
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
        self.install_button.setText("检查 LLVM 工具包")
        successful, message = self._install_result or (False, "安装任务未返回结果，请重试")
        if successful:
            self.detect_environment()
            self.detection_output.appendPlainText(message)
        else:
            self.detection_output.appendPlainText(message)
            self.error_label.setText(f"环境收集失败：{message}。请检查本机开发环境后重试。")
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
