from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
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
    QWidget,
)

from model.project_entry import STARTUP_FORM, STARTUP_NAME, STARTUP_TYPE
from model.project_template_catalog import ProjectTemplate
from model.project_templates import load_templates, validate_project_name
from project_formats import PROJECT_SUFFIX
from services.e_project_import import (
    E_PROJECT_SUFFIXES,
    E_PROJECT_TEMPLATE_ID,
    find_e_packager,
)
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
    "window_win32": "form",
    "static_library": "library",
    "dynamic_library": "library_function",
    "module": "assembly",
    "e_project": "program",
}

E_PROJECT_TEMPLATE = ProjectTemplate(
    id=E_PROJECT_TEMPLATE_ID,
    name="从易项目创建",
    description="选择易语言 .e 工程，先用 e-packager 解包成文本代码与窗体 XML，再自动转换成 SuLang 项目。",
    target_kind="executable",
    subsystem="windows",
    initial_content="blank",
    assembly_name="",
    code_file_name="",
    routine_name="",
)


def project_target_error(location: Path, name: str) -> str | None:
    """返回目标项目目录不可直接使用的原因；可安全创建时返回 None。"""
    target = (location / name).expanduser()
    if not target.exists():
        return None
    if not target.is_dir():
        return f"目标路径已存在同名文件，请更换项目名称或保存位置：{target}"
    try:
        if not any(target.iterdir()):
            return None
    except OSError as error:
        return f"无法检查目标文件夹：{error}"
    project_file = target / f"{name}{PROJECT_SUFFIX}"
    if project_file.exists():
        return f"项目已存在，未覆盖：{project_file}"
    return f"目标文件夹已存在且不为空，请更换项目名称或保存位置：{target}"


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
        self.location_button.setAutoDefault(False)
        self.location_button.clicked.connect(self._browse_location)
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("易语言工程文件（.e / .ec）")
        self.source_button = QPushButton("选择…")
        self.source_button.setAutoDefault(False)
        self.source_button.clicked.connect(self._browse_source)
        self.source_row = QWidget()
        source_layout = QHBoxLayout(self.source_row)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.addWidget(self.source_edit, 1)
        source_layout.addWidget(self.source_button)
        self.source_label = QLabel("易项目文件")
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
        self.templates = (E_PROJECT_TEMPLATE, *load_templates())
        icons = SolutionIcons()
        for template in self.templates:
            icon_name = TEMPLATE_ICON_NAMES.get(template.id, "program")
            item = QListWidgetItem(icons.icon(icon_name), "窗口程序 (DUI)" if template.id == "window" else template.name)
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
        form.addRow(self.source_label, self.source_row)
        self.source_label.setVisible(False)
        self.source_row.setVisible(False)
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
        self.buttons = buttons
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addLayout(type_panel, 1)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)
        self.template_list.setCurrentRow(next((i for i, t in enumerate(self.templates) if t.id == "window_win32"), 0))

    def _selection_changed(self, current, _previous) -> None:
        template_id = current.data(Qt.ItemDataRole.UserRole) if current else "console"
        template = next(item for item in self.templates if item.id == template_id)
        is_import = template_id == E_PROJECT_TEMPLATE_ID
        self.source_label.setVisible(is_import)
        self.source_row.setVisible(is_import)
        self.template_info_title.setText(template.name)
        target_name = TARGET_KIND_NAMES.get(template.target_kind, template.target_kind)
        subsystem_name = SUBSYSTEM_NAMES.get(template.subsystem, template.subsystem)
        self.template_info_kind.setText(f"{target_name}  ·  {subsystem_name}")
        if is_import:
            self.template_info_description.setText(self._import_description())
            if self._default_name:
                source = Path(self.source_edit.text().strip())
                self.name_edit.setText(source.stem if source.name else "易项目导入_项目1")
            return
        if template.target_kind == "executable" and template.subsystem == "windows":
            initial_text = f"启动窗体：{STARTUP_FORM}（可在设计器中修改标题）"
        else:
            initial_text = (
                f"启动子程序：{STARTUP_NAME}（返回{STARTUP_TYPE}）\n"
                f"源码文件：{template.code_file_name or template.assembly_name or 'MainAssembly'}.su"
            )
        self.template_info_description.setText(
            template.description + (f"\n\n{initial_text}" if initial_text else "")
        )
        if self._default_name:
            prefix = "Win32窗口程序" if template.id == "window_win32" else template.name
            self.name_edit.setText(f"{prefix}_项目1")

    def _import_description(self) -> str:
        tool = find_e_packager()
        lines = [
            "转换内容：程序集与子程序、参数/局部变量、数据类型、全局变量、窗体与控件事件、图片/音频资源。",
            "DLL 命令和常量会复制到项目“导入资料”目录，暂不进入代码模型。",
        ]
        if tool is not None:
            lines.append(f"解包器：{tool}")
        else:
            lines.append("未检测到 e-packager，请安装后设置环境变量 SULANG_E_PACKAGER 再导入。")
        return "\n\n".join(lines)

    def _run_file_dialog(self, picker):
        """在文件对话框期间关闭确定键的默认行为，避免回弹的 Enter 直接关窗。"""
        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        was_default = ok_button.isDefault()
        was_auto_default = ok_button.autoDefault()
        ok_button.setDefault(False)
        ok_button.setAutoDefault(False)
        try:
            return picker()
        finally:
            def restore() -> None:
                try:
                    if not self.isVisible():
                        return
                    ok_button.setAutoDefault(was_auto_default)
                    ok_button.setDefault(was_default)
                except RuntimeError:
                    return

            QTimer.singleShot(50, restore)

    def _browse_source(self) -> None:
        selected, _filter = self._run_file_dialog(lambda: QFileDialog.getOpenFileName(
            self,
            "选择易语言工程",
            self.source_edit.text().strip() or str(Path.cwd()),
            "易语言工程 (*.e *.ec);;所有文件 (*.*)",
        ))
        if not selected:
            return
        self.source_edit.setText(selected)
        if self._default_name:
            self.name_edit.setText(Path(selected).stem)
        self.template_info_description.setText(self._import_description())

    def _name_edited(self, _value: str) -> None:
        self._default_name = False

    def _browse_location(self) -> None:
        selected = self._run_file_dialog(lambda: QFileDialog.getExistingDirectory(
            self,
            "选择项目保存位置",
            self.location_edit.text() or str(Path.cwd()),
        ))
        if selected:
            self.location_edit.setText(selected)
            self.location_edit.setFocus()

    def values(self) -> tuple[str, str, str, str]:
        item = self.template_list.currentItem()
        location = Path(self.location_edit.text().strip()).expanduser()
        if not location.is_absolute():
            raise ValueError("项目保存位置必须是绝对目录")
        return (
            str(item.data(Qt.ItemDataRole.UserRole)) if item else "console",
            validate_project_name(self.name_edit.text()),
            str(location),
            self.source_edit.text().strip(),
        )

    def accept(self) -> None:
        try:
            template_id, name, location, source = self.values()
        except ValueError as error:
            self.error_label.setText(str(error))
            self.name_edit.setFocus()
            return
        if template_id == E_PROJECT_TEMPLATE_ID:
            source_path = Path(source).expanduser()
            if not source_path.is_file():
                self.error_label.setText("请选择要导入的易语言工程文件（.e / .ec）")
                return
            if source_path.suffix.casefold() not in E_PROJECT_SUFFIXES:
                self.error_label.setText("只支持 .e 工程或 .ec 模块")
                return
            if find_e_packager() is None:
                self.error_label.setText(
                    "未检测到 e-packager 解包器，请安装后设置环境变量 SULANG_E_PACKAGER"
                )
                return
        target_error = project_target_error(Path(location), name)
        if target_error is not None:
            self.error_label.setText(target_error)
            self.name_edit.setFocus()
            return
        self.error_label.clear()
        self.settings.setValue("new_project/location", location)
        self.settings.sync()
        super().accept()
