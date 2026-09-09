from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTabWidget,
    QVBoxLayout, QWidget,
)

from compiler.environment import environment_report
from model.build_configuration import BuildConfiguration


class BuildConfigurationDialog(QDialog):
    def __init__(self, configuration: BuildConfiguration, parent=None, project_root: str | Path = ".", tab: str = "build"):
        super().__init__(parent)
        self.project_root = Path(project_root).resolve()
        self.setWindowTitle("项目环境 · 构建 / 运行 / 调试")
        self.setObjectName("BuildEnvironmentDialog")
        self.resize(690, 630)
        self.setMinimumSize(580, 530)
        self.tabs = QTabWidget()
        self.name_edit = self._combo(BuildConfiguration.CONFIGURATIONS, configuration.name)
        self.platform_edit = self._combo(BuildConfiguration.PLATFORMS, configuration.platform)
        self.generator_edit = self._combo(BuildConfiguration.CMAKE_GENERATORS, configuration.cmake_generator)
        self.cmake_edit = QLineEdit(configuration.cmake_path)
        self.compiler_edit = QLineEdit(configuration.compiler)
        self.compiler_edit.setPlaceholderText("MSVC 自动选择；Ninja 可指定 C++ 编译器")
        self.build_dir_edit = QLineEdit(configuration.build_dir)
        self.output_dir_edit = QLineEdit(configuration.output_dir)
        self.preview_check = QCheckBox("仅构建预演（dry-run，不启动编译器）")
        self.preview_check.setChecked(configuration.dry_run)
        build_page = QWidget()
        build_form = QFormLayout(build_page)
        build_form.setSpacing(12)
        for label, editor in (("活动配置", self.name_edit), ("目标平台", self.platform_edit),
                              ("CMake 生成器", self.generator_edit), ("CMake 程序", self._path_field(self.cmake_edit)),
                              ("C++ 编译器", self._path_field(self.compiler_edit)), ("构建目录", self.build_dir_edit),
                              ("生成源码目录", self.output_dir_edit)):
            build_form.addRow(label, editor)
        build_form.addRow(self.preview_check)
        build_hint = QLabel("构建缓存按 平台/配置 隔离；目录必须位于项目内且不能互相包含。Ninja 使用 native 平台，架构由编译器环境决定。")
        build_hint.setWordWrap(True)
        build_hint.setObjectName("PanelHint")
        build_form.addRow(build_hint)
        self.tabs.addTab(build_page, "构建配置")

        self.executable_edit = QLineEdit(configuration.executable)
        self.executable_edit.setPlaceholderText("选择已构建的可执行程序；不会自动猜测目标")
        self.debugger_edit = QLineEdit(configuration.debugger)
        self.debugger_edit.setPlaceholderText("GDB/LLDB 路径；留空则不启用原生调试")
        self.working_directory_edit = QLineEdit(configuration.working_directory)
        self.working_directory_edit.setPlaceholderText("留空使用项目目录")
        self.arguments_edit = QPlainTextEdit()
        self.arguments_edit.setPlainText("\n".join(configuration.arguments))
        self.arguments_edit.setPlaceholderText("每行一个参数，含空格的参数无需加引号；不经过命令解释器")
        self.arguments_edit.setMaximumHeight(140)
        run_page = QWidget()
        run_form = QFormLayout(run_page)
        run_form.setSpacing(12)
        run_form.addRow("启动程序", self._path_field(self.executable_edit))
        run_form.addRow("调试器程序", self._path_field(self.debugger_edit))
        run_form.addRow("工作目录", self._path_field(self.working_directory_edit, directory=True))
        run_form.addRow("程序参数", self.arguments_edit)
        debugger_hint = QLabel("调试后端：尚未接入\n当前支持真实的“不调试运行”、输出捕获和停止程序。原生 C++ 断点、单步、调用堆栈和运行时变量需要后续调试适配器及源码映射，不以文档检查代替执行。")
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
        environment_page = QWidget()
        environment_layout = QVBoxLayout(environment_page)
        notice = QLabel("项目级环境覆盖（随 .suproj 保存，请勿填写密码或密钥）")
        notice.setWordWrap(True)
        environment_layout.addWidget(notice)
        environment_layout.addWidget(self.environment_edit, 1)
        environment_layout.addWidget(self.detect_button)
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

    def values(self) -> BuildConfiguration:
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
            output_dir=self.output_dir_edit.text().strip(), environment=environment,
            dry_run=self.preview_check.isChecked(), debugger=self.debugger_edit.text().strip(),
            executable=self.executable_edit.text().strip(),
            working_directory=self.working_directory_edit.text().strip(),
            arguments=arguments.split("\n") if arguments else [],
        )
        configuration.resolve_directories(self.project_root)
        return configuration

    def _accept_values(self) -> None:
        try:
            self.values()
        except ValueError as error:
            self.error_label.setText(str(error))
            self.error_label.show()
            return
        self.accept()

    def detect_environment(self) -> None:
        try:
            self.detection_output.setPlainText("\n".join(environment_report(self.values(), self.project_root)))
        except ValueError as error:
            self.error_label.setText(str(error))
            self.error_label.show()
