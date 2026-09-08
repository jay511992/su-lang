from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QVBoxLayout

from model.ast import ModuleReference


class ModuleReferenceDialog(QDialog):
    def __init__(self, reference: ModuleReference, parent=None):
        super().__init__(parent)
        self.setWindowTitle("配置模块引用")
        self.setMinimumWidth(460)
        self.name_edit = QLineEdit(reference.name)
        self.kind_edit = QComboBox()
        self.kind_edit.addItems(["project", "static_library", "dynamic_library", "include_directory", "source_directory", "package"])
        self.kind_edit.setCurrentText(reference.kind)
        self.path_edit = QLineEdit(reference.path)
        self.includes_edit = QLineEdit(";".join(reference.include_dirs))
        self.library_dirs_edit = QLineEdit(";".join(reference.library_dirs))
        self.libraries_edit = QLineEdit(";".join(reference.libraries))
        self.definitions_edit = QLineEdit(";".join(reference.compile_definitions))
        form = QFormLayout()
        form.addRow("名称", self.name_edit)
        form.addRow("类型", self.kind_edit)
        form.addRow("路径", self.path_edit)
        form.addRow("头文件目录", self.includes_edit)
        form.addRow("库目录", self.library_dirs_edit)
        form.addRow("链接库", self.libraries_edit)
        form.addRow("编译定义", self.definitions_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def values(self) -> dict[str, object]:
        split = lambda text: [item.strip() for item in text.split(";") if item.strip()]
        return {
            "name": self.name_edit.text().strip(),
            "kind": self.kind_edit.currentText(),
            "path": self.path_edit.text().strip(),
            "include_dirs": split(self.includes_edit.text()),
            "library_dirs": split(self.library_dirs_edit.text()),
            "libraries": split(self.libraries_edit.text()),
            "compile_definitions": split(self.definitions_edit.text()),
        }
