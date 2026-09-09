from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QHBoxLayout, QVBoxLayout,
)
from pathlib import Path

from model.project_templates import PROJECT_TEMPLATES, validate_project_name


class ProjectTemplateDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新建项目")
        self.setMinimumSize(720, 560)
        self.resize(760, 600)
        self.name_edit = QLineEdit("未命名项目")
        self.name_edit.setPlaceholderText("项目名称")
        self.location_edit = QLineEdit(str(Path.cwd()))
        self.location_edit.setPlaceholderText("项目保存目录")
        self.location_button = QPushButton("浏览…")
        self.location_button.clicked.connect(self._browse_location)
        self.template_list = QListWidget()
        self.template_list.setObjectName("ProjectTemplateList")
        self.template_list.setMinimumHeight(210)
        self.template_list.setIconSize(QSize(24, 24))
        self.template_list.setSpacing(3)
        self.template_list.setUniformItemSizes(True)
        self.description = QLabel()
        self.description.setObjectName("PanelHint")
        self.description.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setObjectName("ErrorLabel")
        self.error_label.setWordWrap(True)
        for template in PROJECT_TEMPLATES:
            item = QListWidgetItem(f"{template.name}  ·  {template.description}")
            item.setData(Qt.ItemDataRole.UserRole, template.id)
            item.setToolTip(template.description)
            item.setSizeHint(QSize(0, 42))
            self.template_list.addItem(item)
        self.template_list.currentItemChanged.connect(self._selection_changed)
        self.template_list.setCurrentRow(0)
        form = QFormLayout()
        form.addRow("项目名称", self.name_edit)
        location = QHBoxLayout()
        location.setContentsMargins(0, 0, 0, 0)
        location.addWidget(self.location_edit, 1)
        location.addWidget(self.location_button)
        form.addRow("保存位置", location)
        form.addRow("项目类型", self.template_list)
        form.addRow("说明", self.description)
        form.addRow("", self.error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _selection_changed(self, current, _previous) -> None:
        template_id = current.data(Qt.ItemDataRole.UserRole) if current else "console"
        template = next(item for item in PROJECT_TEMPLATES if item.id == template_id)
        self.description.setText(template.description)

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
            self.values()
        except ValueError as error:
            self.error_label.setText(str(error))
            self.name_edit.setFocus()
            return
        self.error_label.clear()
        super().accept()
