from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from project_formats import SOURCE_SUFFIX


class NewCodeFileDialog(QDialog):
    """Collect a source filename for a project-relative source directory."""

    _RESERVED_NAMES = frozenset({
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    })

    def __init__(self, directory: str | Path, parent=None):
        super().__init__(parent)
        self.directory = Path(directory).resolve()
        self.setWindowTitle("新建代码文件")
        self.setMinimumWidth(460)

        self.name_edit = QLineEdit("代码文件.su")
        self.name_edit.setPlaceholderText("例如：网络服务.su")
        self.name_edit.selectAll()
        self.name_edit.textChanged.connect(self._update_preview)
        self.path_label = QLabel()
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setObjectName("EditorError")
        self.error_label.setWordWrap(True)

        form = QFormLayout()
        form.setSpacing(10)
        form.addRow("文件名", self.name_edit)
        form.addRow("保存目录", QLabel(str(self.directory)))
        form.addRow("完整路径", self.path_label)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self._accept_name)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)
        self._update_preview(self.name_edit.text())

    @property
    def target_path(self) -> Path:
        return self.directory / self.normalized_name()

    def normalized_name(self) -> str:
        value = self.name_edit.text().strip()
        # Keep the manifest and on-disk path canonical regardless of how the
        # user capitalizes the extension (``foo.SU`` must become ``foo.su``).
        if value.casefold().endswith(SOURCE_SUFFIX):
            value = value[: -len(SOURCE_SUFFIX)]
        elif value.casefold().endswith(".e"):
            value = value[:-2]
        return value + SOURCE_SUFFIX

    def _validate_name(self, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("文件名不能为空")
        if any(char in name for char in '<>:"/\\|?*'):
            raise ValueError("这里只能输入文件名，不能包含路径")
        if name in {".", ".."}:
            raise ValueError("文件名无效")
        lower_name = name.casefold()
        if lower_name.endswith(SOURCE_SUFFIX):
            name = name[: -len(SOURCE_SUFFIX)] + SOURCE_SUFFIX
        elif lower_name.endswith(".e"):
            name = name[:-2] + SOURCE_SUFFIX
        else:
            name += SOURCE_SUFFIX
        stem = Path(name).stem
        if not stem or stem.upper() in self._RESERVED_NAMES:
            raise ValueError("文件名使用了 Windows 保留名称")
        if name.endswith((".", " ")):
            raise ValueError("文件名不能以空格或句点结尾")
        if any(ord(char) < 32 for char in name):
            raise ValueError("文件名包含不可用字符")
        return name

    def _update_preview(self, _value: str) -> None:
        try:
            name = self._validate_name(self.name_edit.text())
            target = self.directory / name
            self.path_label.setText(str(target))
            if target.exists():
                self.error_label.setText("文件已存在，创建操作将被阻止，不会覆盖原文件。")
                self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            else:
                self.error_label.clear()
                self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        except ValueError as error:
            self.path_label.setText("—")
            self.error_label.setText(str(error))
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)

    def _accept_name(self) -> None:
        try:
            self.name_edit.setText(self._validate_name(self.name_edit.text()))
            if self.target_path.exists():
                raise ValueError(f"代码文件已存在，不能覆盖：{self.target_path}")
        except ValueError as error:
            self.error_label.setText(str(error))
            return
        self.accept()
