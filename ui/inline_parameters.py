"""代码行参数展开与调用参数解析。"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from modules.code_punctuation import normalize_code_spacing
from modules.core_syntax import CoreSyntax, syntax_by_name
from modules.debug_output import DEBUG_OUTPUT_COMMANDS
from ui import themes


@dataclass(frozen=True, slots=True)
class ParameterField:
    """单个可填写参数的展示信息。"""

    name: str
    type_name: str
    description: str


@dataclass(frozen=True, slots=True)
class ParameterInvocation:
    """一行代码中可展开的函数调用。"""

    command: str
    syntax: CoreSyntax
    prefix: str
    opener: str
    closer: str
    arguments: tuple[str, ...]

    @property
    def fields(self) -> tuple[ParameterField, ...]:
        if self.command in DEBUG_OUTPUT_COMMANDS:
            field = ParameterField(*self.syntax.parameters[0])
            return tuple(field for _ in range(max(1, len(self.arguments) + 1)))
        return tuple(ParameterField(*item) for item in self.syntax.parameters)


@dataclass(frozen=True, slots=True)
class CallExpression:
    """正文某一行中的函数调用位置，参数编辑只替换该范围。"""

    name: str
    start: int
    end: int
    arguments: tuple[str, ...]
    name_end: int = 0


_ANY_CALL = re.compile(r"(?<![\w\u4e00-\u9fff])(?P<name>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?P<opener>[（(])")


def call_expression_at(line: str, column: int) -> CallExpression | None:
    """定位点击处的完整调用；嵌套调用优先选择最内层。"""
    selected = None
    matches = [match for match in _ANY_CALL.finditer(line) if not _inside_quoted_text(line, match.start())]
    for match in matches:
        opener = match.group("opener")
        closer = "）" if opener == "（" else ")"
        close = _matching_close(line, match.end() - 1, opener, closer)
        if close < 0 or not match.start() <= column <= close:
            continue
        expression = CallExpression(
            match.group("name"), match.start(), close + 1,
            tuple(_split_arguments(line[match.end():close])), match.end("name"),
        )
        if selected is None or expression.end - expression.start < selected.end - selected.start:
            selected = expression
    return selected


def _inside_quoted_text(text: str, position: int) -> bool:
    """忽略字符串中的伪函数调用，兼容常见单双引号与转义。"""
    quote = ""
    escaped = False
    for char in text[:position]:
        if not quote:
            if char in {'"', "'", "“"}:
                quote = char
            continue
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == quote or (quote == "“" and char == "”"):
            quote = ""
    return bool(quote)


_CALL_HEAD = re.compile(r"^(?P<prefix>\s*\.?\s*[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\s*(?P<opener>[（(])")


def parse_parameter_invocation(line: str) -> ParameterInvocation | None:
    """解析带参数描述的中文或英文函数调用。"""
    match = _CALL_HEAD.match(line)
    if match is None:
        return None
    command = match.group("prefix").strip().lstrip(".").strip()
    syntax = syntax_by_name(command)
    if syntax is None or not syntax.parameters:
        return None
    opener = match.group("opener")
    closer = "）" if opener == "（" else ")"
    opening_position = match.end() - 1
    closing_position = _matching_close(line, opening_position, opener, closer)
    if closing_position < 0:
        return None
    arguments = tuple(_split_arguments(line[opening_position + 1:closing_position]))
    return ParameterInvocation(
        command=command,
        syntax=syntax,
        prefix=line[:match.end("prefix")].rstrip(),
        opener=opener,
        closer=closer,
        arguments=arguments,
    )


def collect_parameter_invocations(lines: list[str]) -> dict[int, ParameterInvocation]:
    """按行缓存可展开调用，避免每次绘制都重新解析。"""
    return {index: invocation for index, line in enumerate(lines)
            if (invocation := parse_parameter_invocation(line)) is not None}


def format_parameter_invocation(invocation: ParameterInvocation, arguments: list[str] | tuple[str, ...]) -> str:
    """使用英文括号和逗号生成一行代码。"""
    values = [normalize_code_spacing(str(value).strip()) for value in arguments]
    return normalize_code_spacing(f"{invocation.prefix}({','.join(values)})")


def _matching_close(text: str, opening_position: int, opener: str, closer: str) -> int:
    depth = 0
    quote = ""
    escaped = False
    for index in range(opening_position, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote or (quote == "“" and char == "”"):
                quote = ""
            continue
        if char in {"\"", "'", "“"}:
            quote = char
        elif char == opener:
            depth += 1
        elif char == closer:
            depth -= 1
            if depth == 0:
                return index
    return -1


def _split_arguments(text: str) -> list[str]:
    values: list[str] = []
    start = 0
    depth = 0
    quote = ""
    escaped = False
    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote or (quote == "“" and char == "”"):
                quote = ""
            continue
        if char in {"\"", "'", "“"}:
            quote = char
        elif char in "（([{":
            depth += 1
        elif char in "）)]}":
            depth = max(0, depth - 1)
        elif char in ",，" and depth == 0:
            values.append(text[start:index].strip())
            start = index + 1
    values.append(text[start:].strip())
    if len(values) == 1 and not values[0]:
        return []
    return values


class InlineParameterPanel(QFrame):
    """函数参数填写弹窗，不参与正文文档布局。"""

    applied = Signal(object, object)
    closed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self._invocation: ParameterInvocation | None = None
        self._row = -1
        self._editors: list[QLineEdit] = []
        self.setObjectName("InlineParameterPanel")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._apply_theme()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(10, 8, 10, 8)
        self._layout.setSpacing(6)
        self._title = QLabel(self)
        self._apply_title_color()
        self._layout.addWidget(self._title)
        self._form = QFormLayout()
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setHorizontalSpacing(10)
        self._form.setVerticalSpacing(5)
        self._layout.addLayout(self._form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        collapse = QPushButton("收起", self)
        collapse.clicked.connect(self.hide)
        apply_button = QPushButton("应用", self)
        apply_button.setDefault(True)
        apply_button.clicked.connect(self._apply)
        buttons.addWidget(collapse)
        buttons.addWidget(apply_button)
        self._layout.addLayout(buttons)

    def _apply_theme(self) -> None:
        palette = themes.current_palette()
        self.setStyleSheet(
            f"QFrame#InlineParameterPanel {{ background: {palette.panel_bg}; color: {palette.text}; "
            f"border: 1px solid {palette.border_light}; border-radius: 3px; }}"
            f"QLabel {{ color: {palette.text}; }}"
            f"QLabel[paramType='true'] {{ color: {palette.text_muted}; font-size: 11px; }}"
            f"QLineEdit {{ background: {palette.input_bg}; color: {palette.text}; "
            f"border: 1px solid {palette.input_border}; padding: 3px 5px; min-width: 230px; }}"
            "QPushButton { padding: 3px 12px; }"
        )

    def _apply_title_color(self) -> None:
        self._title.setStyleSheet(
            f"font-weight: 600; color: {themes.current_palette().startup_accent};"
        )

    @property
    def row(self) -> int:
        return self._row

    def hideEvent(self, event):
        super().hideEvent(event)
        # 点击外部、按 Escape 和点击收起按钮均同步清除展开图标状态。
        self.closed.emit()

    def open_for(self, invocation: ParameterInvocation, row: int, anchor: QPoint) -> None:
        self._invocation = invocation
        self._row = row
        self._clear_form()
        self._title.setText(f"{invocation.command} 参数")
        values = list(invocation.arguments)
        for index, field in enumerate(invocation.fields):
            label = QLabel(
                f"{field.name} {index + 1}" if invocation.command in DEBUG_OUTPUT_COMMANDS else field.name,
                self,
            )
            label.setToolTip(field.description)
            type_label = QLabel(field.type_name, self)
            type_label.setProperty("paramType", True)
            type_label.setToolTip(field.description)
            label_box_widget = QWidget(self)
            label_box = QVBoxLayout(label_box_widget)
            label_box.setContentsMargins(0, 0, 0, 0)
            label_box.setSpacing(0)
            label_box.addWidget(label)
            label_box.addWidget(type_label)
            editor = QLineEdit(self)
            editor.setPlaceholderText(field.description or "可省略")
            editor.setText(values[index] if index < len(values) else "")
            self._form.addRow(label_box_widget, editor)
            self._editors.append(editor)
        self.adjustSize()
        screen = QApplication.screenAt(anchor)
        if screen is not None:
            bounds = screen.availableGeometry()
            x = min(anchor.x(), bounds.right() - self.width())
            y = min(anchor.y(), bounds.bottom() - self.height())
            self.move(max(bounds.left(), x), max(bounds.top(), y))
        else:
            self.move(anchor)
        self._apply_theme()
        self._apply_title_color()
        self.show()
        self.raise_()
        if self._editors:
            self._editors[0].setFocus()
            self._editors[0].selectAll()

    def _clear_form(self) -> None:
        while self._form.rowCount():
            self._form.removeRow(0)
        self._editors.clear()

    def _apply(self) -> None:
        if self._invocation is None:
            return
        values = tuple(editor.text().strip() for editor in self._editors)
        invocation = self._invocation
        if invocation.command in DEBUG_OUTPUT_COMMANDS:
            values = tuple(value for value in values if value)
        row = self._row
        self.hide()
        self.applied.emit((row, invocation), values)
