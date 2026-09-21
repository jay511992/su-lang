from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from model.project_templates import load_templates, validate_project_name
from storage.user_settings import create_user_settings
from ui.icons import SolutionIcons

TARGET_KIND_NAMES = {
    "executable": "可执行程序",
    "static": "静态库",
    "shared": "动态库",
    "module": "模块库",
}
SUBSYSTEM_NAMES = {"console": "控制台", "windows": "Windows 窗口", "library": "库"}
TEMPLATE_ICON_NAMES = {
    "blank": "code_file",
    "console": "syntax_command",
    "window": "form",
    "static_library": "library",
    "dynamic_library": "library_function",
    "module": "assembly",
}


class ProjectTemplateDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.setMinimumSize(760, 560)
        self.resize(820, 600)
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self._default_name = True
        self.name_edit = QLineEdit()
        self.name_edit.textEdited.connect(self._name_edited)
        self.name_edit.setPlaceholderText("项目名称")
        self.settings = create_user_settings()
        remembered = str(self.settings.value("new_project/location", "") or "")
        default_location = Path(remembered).expanduser() if remembered else Path.cwd()
        self.location_edit = QLineEdit(str(default_location))
        self.location_edit.setPlaceholderText("项目保存目录")
        self.location_button = QPushButton("浏览…")
        self.location_button.clicked.connect(self._browse_location)
        self.template_list = QListWidget()
        self.template_list.setObjectName("ProjectTemplateList")
        self.template_list.setMinimumHeight(210)
        self.template_list.setIconSize(QSize(24, 24))
        self.template_list.setSpacing(3)
        self.template_list.setUniformItemSizes(True)
        self.template_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.template_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.template_list.setMinimumWidth(235)
        self.template_list.setMaximumWidth(280)
        self.error_label = QLabel()
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        self.templates = load_templates()
        icons = SolutionIcons()
        for template in self.templates:
            icon_name = TEMPLATE_ICON_NAMES.get(template.id, "program")
            item = QListWidgetItem(icons.icon(icon_name), template.name)
            item.setData(Qt.ItemDataRole.UserRole, template.id)
            item.setToolTip(template.description)
            item.setSizeHint(QSize(0, 42))
            self.template_list.addItem(item)
        self.template_list.currentItemChanged.connect(self._selection_changed)
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(10)
        form.addRow("项目名称", self.name_edit)
        location = QHBoxLayout()
        location.setContentsMargins(0, 0, 0, 0)
        location.addWidget(self.location_edit, 1)
        location.addWidget(self.location_button)
        form.addRow("保存位置", location)
        type_panel = QHBoxLayout()
        type_panel.setContentsMargins(0, 0, 0, 0)
        type_panel.setSpacing(10)
        type_title = QLabel("选择项目类型")
        type_title.setObjectName("ProjectTypeTitle")
        type_box = QVBoxLayout()
        type_box.setContentsMargins(0, 0, 0, 0)
        type_box.setSpacing(5)
        type_box.addWidget(type_title)
        type_box.addWidget(self.template_list, 1)
        type_panel.addLayout(type_box, 0)

        self.template_info = QFrame()
        self.template_info.setObjectName("ProjectTemplateInfo")
        info_layout = QVBoxLayout(self.template_info)
        info_layout.setContentsMargins(18, 16, 18, 16)
        info_layout.setSpacing(8)
        self.template_info_title = QLabel()
        self.template_info_title.setObjectName("ProjectTemplateInfoTitle")
        self.template_info_kind = QLabel()
        self.template_info_kind.setObjectName("ProjectTemplateInfoKind")
        self.template_info_description = QLabel()
        self.template_info_description.setObjectName("ProjectTemplateInfoDescription")
        self.template_info_description.setWordWrap(True)
        info_layout.addWidget(self.template_info_title)
        info_layout.addWidget(self.template_info_kind)
        info_layout.addWidget(self.template_info_description)
        info_layout.addStretch(1)
        type_panel.addWidget(self.template_info, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addLayout(type_panel, 1)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)
        self.template_list.setCurrentRow(0)

    def _selection_changed(self, current, _previous) -> None:
        template_id = current.data(Qt.ItemDataRole.UserRole) if current else "console"
        template = next(item for item in self.templates if item.id == template_id)
        self.template_info_title.setText(template.name)
        target_name = TARGET_KIND_NAMES.get(template.target_kind, template.target_kind)
        subsystem_name = SUBSYSTEM_NAMES.get(template.subsystem, template.subsystem)
        self.template_info_kind.setText(f"{target_name}  ·  {subsystem_name}")
        initial_text = {
            "blank": (
                "初始内容：创建空的全局变量.su、数据类型.su、资源.su\n\n"
                "首次新建子程序时，再创建默认源码文件和可执行入口。"
            ),
            "startup": (
                f"初始结构：{template.assembly_name}  ·  "
                f"{template.code_file_name}.su  ·  {template.routine_name or '_启动子程序'}"
            ),
            "library": (
                f"初始结构：{template.assembly_name}  ·  "
                f"{template.code_file_name}.su  ·  {template.routine_name or '示例函数'}"
            ),
        }.get(template.initial_content, "")
        self.template_info_description.setText(
            template.description + (f"\n\n{initial_text}" if initial_text else "")
        )
        if self._default_name:
            self.name_edit.setText(f"{template.name}_项目1")

    def _name_edited(self, _value: str) -> None:
        self._default_name = False

    def _browse_location(self) -> None:
        selected = QFileDialog.getExistingDirectory(self, "选择项目保存位置", self.location_edit.text() or str(Path.cwd()))
        if selected:
            self.location_edit.setText(selected)

    def values(self) -> tuple[str, str, str]:
        item = self.template_list.currentItem()
        location = Path(self.location_edit.text().strip()).expanduser()
        if not location.is_absolute():
            raise ValueError("项目保存位置必须是绝对目录")
        return (
            str(item.data(Qt.ItemDataRole.UserRole)) if item else "console",
            validate_project_name(self.name_edit.text()),
            str(location),
        )

    def accept(self) -> None:
        try:
            _template, _name, location = self.values()
        except ValueError as error:
            self.error_label.setText(str(error))
            self.name_edit.setFocus()
            return
        self.error_label.clear()
        self.settings.setValue("new_project/location", location)
        self.settings.sync()
        super().accept()
