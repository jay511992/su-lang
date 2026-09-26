"""右侧代码调用参数编辑器，不修改被调用函数的声明。"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFormLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ui.code_editor import CodeEditor
from ui.inline_parameters import CallExpression, ParameterField


@dataclass(frozen=True, slots=True)
class CallPropertyTarget:
    editor: CodeEditor
    block_number: int
    expression: CallExpression
    fields: tuple[ParameterField, ...]
    signature: str
    description: str
    source: str


class CallPropertyEditor(QWidget):
    argument_changed = Signal(object, int, str)

    def __init__(self):
        super().__init__()
        self.target: CallPropertyTarget | None = None
        self._loading = False
        self._editors: list[QLineEdit] = []
        self.heading = QLabel("调用参数")
        self.form = QFormLayout()
        self.form.setContentsMargins(0, 0, 0, 0)
        self.info_heading = QLabel("函数信息")
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.heading)
        layout.addLayout(self.form)
        layout.addSpacing(12)
        layout.addWidget(self.info_heading)
        layout.addWidget(self.info)
        layout.addStretch(1)

    def show_call(self, target: CallPropertyTarget) -> None:
        self._loading = True
        try:
            old = self.target
            if (
                old is not None
                and old.editor is target.editor
                and old.block_number == target.block_number
                and old.expression.start == target.expression.start
                and len(self._editors) == max(len(target.fields), len(target.expression.arguments))
            ):
                self.target = target
                for index, editor in enumerate(self._editors):
                    value = target.expression.arguments[index] if index < len(target.expression.arguments) else ""
                    if editor.text() != value:
                        editor.setText(value)
                self._set_info(target)
                return
            self.target = target
            while self.form.rowCount():
                self.form.removeRow(0)
            self._editors.clear()
            self.heading.setText(f"{target.expression.name} · 调用参数")
            count = max(len(target.fields), len(target.expression.arguments))
            for index in range(count):
                field = target.fields[index] if index < len(target.fields) else ParameterField(
                    f"参数{index + 1}", "", "",
                )
                editor = QLineEdit(self)
                editor.setText(target.expression.arguments[index] if index < len(target.expression.arguments) else "")
                editor.setPlaceholderText(field.type_name or "请输入表达式")
                editor.setToolTip(field.description)
                editor.textEdited.connect(lambda _text, index=index, editor=editor: self._changed(index, editor))
                label = f"{field.name}  {field.type_name}".strip()
                self.form.addRow(label, editor)
                self._editors.append(editor)
            self._set_info(target)
        finally:
            self._loading = False

    def _set_info(self, target: CallPropertyTarget) -> None:
        self.info.setText(
            f"签名：{target.signature or target.expression.name}\n"
            f"来源：{target.source}\n"
            f"说明：{target.description or '暂无说明'}"
        )

    def _changed(self, index: int, editor: QLineEdit) -> None:
        if self._loading or self.target is None:
            return
        previous = (
            self.target.expression.arguments[index]
            if index < len(self.target.expression.arguments) else ""
        )
        if editor.text().strip() != previous:
            self.argument_changed.emit(self.target, index, editor.text().strip())
