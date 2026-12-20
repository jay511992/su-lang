"""右侧代码调用参数编辑器，不修改被调用函数的声明。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui.call_argument_text import quote_text_content, text_literal_content
from ui.code_editor import CodeEditor
from ui.inline_parameters import CallExpression, ParameterField, call_expression_at


@dataclass(frozen=True, slots=True)
class CallPropertyTarget:
    editor: CodeEditor
    block_number: int
    expression: CallExpression
    fields: tuple[ParameterField, ...]
    signature: str
    description: str
    source: str


def _wrapping_label(text: str, object_name: str) -> QLabel:
    """元数据按纯文本换行，长名称不撑宽属性栏。"""
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    policy = label.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    label.setSizePolicy(policy)
    label.setMinimumWidth(0)
    return label


def _display_type_name(type_name: str) -> str:
    """只显示中文类型名，隐藏末尾的英文或 C++ 类型别名。"""
    text = str(type_name or "").strip()
    if not text:
        return ""
    match = re.match(r"^(?P<base>.*?)\s*[（(](?P<alias>[^（）()]*)[）)]\s*$", text)
    if match is None:
        return text
    alias = match.group("alias").strip()
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_:\s<>,*&.\[\]-]*", alias) is None:
        return text
    return match.group("base").strip() or text


def _is_text_parameter(field: ParameterField | None) -> bool:
    """判断参数是否为普通文本型；其他类型仍按代码表达式编辑。"""
    if field is None:
        return False
    name = _display_type_name(field.type_name)
    return name == "文本型" or re.sub(r"\s+", "", name) in {
        "std::string", "conststd::string&", "std::string_view", "string", "constchar*", "char*",
    }


class _ParameterRow(QWidget):
    """参数元数据与输入控件分行布局，刷新调用时复用输入控件。"""

    def __init__(self, index: int):
        super().__init__()
        self.index = index
        self.field: ParameterField | None = None
        self._source_value: str | None = None
        self._text_mode = False
        self._pending_value: str | None = None
        self.edited = False
        self.name_label = _wrapping_label("", "CallParameterName")
        self.type_label = _wrapping_label("", "CallParameterType")
        self.type_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.editor = QLineEdit()
        self.editor.setObjectName("CallArgumentInput")
        self.editor.setMinimumWidth(0)
        self.editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.editor.customContextMenuRequested.connect(self._show_context_menu)
        self.help = _wrapping_label("", "CallParameterHelp")
        self.name_label.setBuddy(self.editor)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        header.addWidget(self.name_label, 1)
        header.addWidget(self.type_label, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addLayout(header)
        layout.addWidget(self.editor)
        layout.addWidget(self.help)

    def set_field(self, field: ParameterField) -> None:
        if self.field == field:
            return
        self.field = field
        self.name_label.setText(field.name)
        display_type = _display_type_name(field.type_name)
        self.type_label.setText(display_type)
        self.type_label.setVisible(bool(display_type))
        self.editor.setPlaceholderText("请输入表达式")
        self.editor.setAccessibleName(field.name)
        self.editor.setAccessibleDescription(field.description)
        self.editor.setToolTip(field.description)
        self.help.setText(field.description)
        self.help.setVisible(bool(field.description))

    def set_argument(self, value: str) -> None:
        """接收源码刷新；自身回写的确认不重设输入框，保留光标和未完成转义。"""
        if self._source_value == value:
            # 同一次调用的其他参数刷新时，尚未写回的输入仍保留在本行。
            if self._pending_value == value:
                self._pending_value = None
            return
        self._source_value = value
        if self._pending_value == value:
            self._pending_value = None
            return
        self._pending_value = None
        self.edited = False
        content = text_literal_content(value)
        self._set_text_mode(content is not None or (not value and _is_text_parameter(self.field)))
        display = content if content is not None else value
        if self.editor.text() != display:
            self.editor.setText(display)

    def _set_text_mode(self, enabled: bool) -> None:
        self._text_mode = enabled
        hint = ("直接填写文本，无需双引号；转义符沿用源码写法；右键可改为表达式"
                if enabled else "请输入表达式；右键可改为文本")
        self.editor.setPlaceholderText("请输入文本" if enabled else "请输入表达式")
        self.editor.setToolTip("\n".join(filter(None, (self.field.description if self.field else "", hint))))

    def code_argument(self, *, normalize_quotes: bool = False) -> str:
        """生成源码表达式，结束编辑时移除用户补写的外层引号。"""
        value = self.editor.text()
        content = text_literal_content(value) if normalize_quotes else None
        if content is not None:
            position = self.editor.cursorPosition()
            leading = len(value) - len(value.lstrip()) + 1
            with QSignalBlocker(self.editor):
                self.editor.setText(content)
                self.editor.setCursorPosition(max(0, position - leading))
            value = content
            self._set_text_mode(True)
        result = quote_text_content(value) if self._text_mode else value.strip()
        self._pending_value = result
        return result

    def _show_context_menu(self, position) -> None:
        menu = self.editor.createStandardContextMenu()
        menu.addSeparator()
        mode = menu.addAction("按表达式填写" if self._text_mode else "按文本填写")
        omitted = menu.addAction("省略此参数")
        try:
            selected = menu.exec(self.editor.mapToGlobal(position))
            if selected == mode:
                self._set_text_mode(not self._text_mode)
                self.editor.textEdited.emit(self.editor.text())
            elif selected == omitted:
                self._set_text_mode(False)
                self.editor.clear()
                self.editor.textEdited.emit("")
        finally:
            menu.deleteLater()


class CallPropertyEditor(QWidget):
    argument_changed = Signal(object, int, str)

    def __init__(self):
        super().__init__()
        self.target: CallPropertyTarget | None = None
        self._loading = False
        self._editors: list[QLineEdit] = []
        self._rows: list[_ParameterRow] = []
        self._changing_index: int | None = None
        self.heading = _wrapping_label("调用参数", "CallSectionHeading")
        self.form = QVBoxLayout()
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(16)
        self.empty_hint = _wrapping_label("此函数没有参数", "CallParameterHelp")
        self.info_heading = _wrapping_label("函数信息", "CallSectionHeading")
        self.source = _wrapping_label("", "CallSource")
        self.info = _wrapping_label("", "CallDescription")
        info_card = QFrame()
        info_card.setObjectName("CallInfoCard")
        info_layout = QVBoxLayout(info_card)
        info_layout.setContentsMargins(10, 10, 10, 10)
        info_layout.setSpacing(5)
        for index, (caption, value) in enumerate((("来源", self.source), ("说明", self.info))):
            if index:
                info_layout.addSpacing(7)
            info_layout.addWidget(_wrapping_label(caption, "CallInfoCaption"))
            info_layout.addWidget(value)

        content = QWidget()
        content.setObjectName("CallPropertyContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 4, 8)
        content_layout.setSpacing(12)
        content_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        content_layout.addWidget(self.heading)
        content_layout.addLayout(self.form)
        content_layout.addWidget(self.empty_hint)
        # 参数较少时把函数信息压到属性栏底部；参数较多时自然排在滚动内容末尾。
        content_layout.addStretch(1)
        content_layout.addSpacing(6)
        content_layout.addWidget(self.info_heading)
        content_layout.addWidget(info_card)
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("CallPropertyScrollArea")
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll_area.setWidget(content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.scroll_area)

    def show_call(self, target: CallPropertyTarget) -> None:
        self._loading = True
        try:
            old = self.target
            count = max(len(target.fields), len(target.expression.arguments))
            reuse = (
                old is not None
                and old.editor is target.editor
                and old.block_number == target.block_number
                and old.expression.start == target.expression.start
                and old.expression.name == target.expression.name
                and len(self._editors) == count
            )
            self.target = target
            if not reuse:
                while self.form.count():
                    item = self.form.takeAt(0)
                    if item is not None and (widget := item.widget()) is not None:
                        widget.hide()
                        widget.deleteLater()
                self._rows.clear()
                self._editors.clear()
                for index in range(count):
                    row = _ParameterRow(index)
                    editor = row.editor
                    editor.textEdited.connect(lambda _text, index=index, editor=editor: self._changed(index, editor))
                    editor.editingFinished.connect(
                        lambda index=index, editor=editor: self._changed(index, editor, normalize_quotes=True)
                    )
                    self.form.addWidget(row)
                    self._rows.append(row)
                    self._editors.append(editor)
                self.scroll_area.verticalScrollBar().setValue(0)

            self.heading.setText("参数")
            self.empty_hint.setVisible(count == 0)
            for index, row in enumerate(self._rows):
                field = target.fields[index] if index < len(target.fields) else ParameterField(
                    f"参数{index + 1}", "", "",
                )
                row.set_field(field)
                value = target.expression.arguments[index] if index < len(target.expression.arguments) else ""
                row.set_argument(value)
            self._set_info(target)
        finally:
            self._loading = False

    def pending_arguments(self) -> list[str]:
        """未获源码确认的参数只保留原文，不能把半个表达式写入正文。"""
        target = self.target
        if target is None:
            return []
        return [
            f"第 {target.block_number + 1} 行「{target.expression.name}」参数"
            f"「{row.name_label.text()}」输入为「{row.editor.text()}」"
            for row in self._rows
            if row._pending_value is not None and row._pending_value != row._source_value
        ]

    def _set_info(self, target: CallPropertyTarget) -> None:
        for label, text in ((self.source, target.source or "未提供来源"),
                            (self.info, target.description or "暂无说明")):
            if label.text() != text:
                label.setText(text)

    def _changed(self, index: int, editor: QLineEdit, *, normalize_quotes: bool = False) -> None:
        if self._loading or self.target is None or self._changing_index is not None:
            return
        if index >= len(self._rows) or self._rows[index].editor is not editor:
            return
        previous = (
            self.target.expression.arguments[index]
            if index < len(self.target.expression.arguments) else ""
        )
        row = self._rows[index]
        if normalize_quotes and not row.edited:
            return
        row.edited = not normalize_quotes
        code_value = row.code_argument(normalize_quotes=normalize_quotes)
        # 表达式输入中的半个引号/括号先留在输入框，不能破坏调用范围并阻断下一次回写。
        candidate = f"参数({code_value})"
        parsed = call_expression_at(candidate, 0)
        expected = (code_value.strip(),) if code_value.strip() else ()
        if parsed is None or parsed.end != len(candidate) or parsed.arguments != expected:
            return
        if code_value != previous:
            self._changing_index = index
            try:
                self.argument_changed.emit(self.target, index, code_value)
            finally:
                self._changing_index = None
