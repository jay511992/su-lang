from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from model.editor_settings import EditorSettings

_FLOW_STYLE_LABELS = {
    "solid": "实线",
    "dash": "虚线",
    "dot": "点线",
    "dash_dot": "点划线",
}

_SYNTAX_COLOR_ITEMS = (
    ("纯文本", "text_color"),
    ("关键字和声明", "keyword_color"),
    ("流程控制命令", "flow_command_color"),
    ("系统函数和运算", "system_function_color"),
    ("用户函数 / 子程序", "user_function_color"),
    ("内置数据类型", "builtin_type_color"),
    ("用户数据类型", "user_type_color"),
    ("支持库函数", "library_function_color"),
    ("支持库数据类型", "library_type_color"),
    ("支持库常量", "constant_color"),
    ("参数", "parameter_color"),
    ("局部变量", "local_variable_color"),
    ("全局变量", "global_variable_color"),
    ("数据类型成员", "member_variable_color"),
    ("程序集名称", "assembly_color"),
    ("字符串", "string_color"),
    ("数字", "number_color"),
    ("注释", "comment_color"),
)


class _ColorButton(QPushButton):
    """显示并选择一个 RGB 颜色。"""

    color_changed = Signal(str)

    def __init__(self, color: str, title: str, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self._title = title
        self.clicked.connect(self._choose_color)
        self.setMinimumWidth(115)
        self.set_color(color)

    def color(self) -> str:
        return self._color.name()

    def set_color(self, color: str) -> None:
        value = QColor(color)
        if not value.isValid():
            return
        self._color = value
        light_text = value.lightness() < 140
        text_color = "#ffffff" if light_text else "#111111"
        self.setText(value.name().upper())
        self.setStyleSheet(
            f"QPushButton {{ background: {value.name()}; color: {text_color}; "
            "border: 1px solid #747474; padding: 5px 10px; }}"
        )
        self.color_changed.emit(value.name())

    def _choose_color(self) -> None:
        selected = QColorDialog.getColor(self._color, self, self._title)
        if selected.isValid():
            self.set_color(selected.name())


class _FlowPreview(QWidget):
    """实时预览连接线的颜色、线型、宽度和箭头。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._style = "solid"
        self._width = 1
        self._color = "#ffb000"
        self._arrows = True
        self.setMinimumHeight(105)

    def set_values(self, style: str, width: int, color: str, arrows: bool) -> None:
        self._style = style
        self._width = width
        self._color = color
        self._arrows = arrows
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor("#1e1e1e"))
        pen = painter.pen()
        pen.setColor(QColor(self._color))
        pen.setWidth(self._width)
        pen.setStyle({
            "dash": Qt.PenStyle.DashLine,
            "dot": Qt.PenStyle.DotLine,
            "dash_dot": Qt.PenStyle.DashDotLine,
        }.get(self._style, Qt.PenStyle.SolidLine))
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        left = 42
        right = min(self.width() - 28, 180)
        for y in (22, 52, 82):
            painter.drawLine(left, y, right, y)
        painter.drawLine(left, 22, left, 82)
        if self._arrows:
            for y in (52, 82):
                painter.drawLine(right - 5, y - 4, right, y)
                painter.drawLine(right - 5, y + 4, right, y)
        painter.end()


class EditorOptionsDialog(QDialog):
    """类似 Visual Studio“工具 → 选项”的编辑器设置对话框。"""

    settings_applied = Signal(object)

    def __init__(self, settings: EditorSettings, parent=None,
                 apply_callback: Callable[[EditorSettings], None] | None = None):
        super().__init__(parent)
        self._initial_settings = settings.normalized()
        self._apply_callback = apply_callback
        self._build_ui()
        self.set_settings(self._initial_settings)

    def _build_ui(self) -> None:
        self.setWindowTitle("选项")
        self.setObjectName("EditorOptionsDialog")
        self.resize(900, 720)
        self.setMinimumSize(780, 650)

        heading = QLabel("环境和编辑器设置")
        heading.setObjectName("OptionsHeading")
        description = QLabel("这些设置适用于所有项目，并在重新启动 IDE 后继续保留。")
        description.setObjectName("PanelHint")

        self.categories = QListWidget()
        self.categories.setObjectName("OptionsCategories")
        self.categories.setFixedWidth(185)
        for label in ("常规", "字体和颜色", "智能编辑", "代码块连接线"):
            QListWidgetItem(label, self.categories)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._general_page())
        self.pages.addWidget(self._font_page())
        self.pages.addWidget(self._smart_edit_page())
        self.pages.addWidget(self._flow_page())
        self.categories.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.categories.setCurrentRow(0)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self.categories)
        body.addWidget(self.pages, 1)

        self.restore_button = QPushButton("恢复默认值")
        self.restore_button.clicked.connect(lambda: self.set_settings(EditorSettings.defaults()))
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply_settings)
        self.buttons.accepted.connect(self._accept_settings)
        self.buttons.rejected.connect(self.reject)
        footer = QHBoxLayout()
        footer.addWidget(self.restore_button)
        footer.addStretch(1)
        footer.addWidget(self.buttons)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(heading)
        layout.addWidget(description)
        layout.addSpacing(4)
        layout.addLayout(body, 1)
        layout.addLayout(footer)

    def _page(self, title: str, hint: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 8, 12, 8)
        label = QLabel(title)
        label.setObjectName("OptionsPageTitle")
        help_label = QLabel(hint)
        help_label.setObjectName("PanelHint")
        help_label.setWordWrap(True)
        layout.addWidget(label)
        layout.addWidget(help_label)
        layout.addSpacing(8)
        return page, layout

    @staticmethod
    def _group(title: str) -> tuple[QGroupBox, QFormLayout]:
        group = QGroupBox(title)
        form = QFormLayout(group)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(10)
        return group, form

    def _general_page(self) -> QWidget:
        page, layout = self._page("常规", "控制编辑器边栏、换行和当前行反馈。")
        group, form = self._group("显示")
        self.show_line_numbers = QCheckBox("显示行号")
        self.show_breakpoint_gutter = QCheckBox("显示断点标记栏")
        self.highlight_current_line = QCheckBox("突出显示当前行")
        self.word_wrap = QCheckBox("自动换行")
        self.show_whitespace = QCheckBox("显示空格和制表符")
        for widget in (
            self.show_line_numbers,
            self.show_breakpoint_gutter,
            self.highlight_current_line,
            self.word_wrap,
            self.show_whitespace,
        ):
            form.addRow(widget)
        layout.addWidget(group)
        layout.addStretch(1)
        return page

    def _font_page(self) -> QWidget:
        page, layout = self._page(
            "字体和颜色",
            "代码字体和每类语法颜色同时用于源码模式与表格模式中的代码正文。",
        )
        group, form = self._group("文本编辑器字体")
        self.font_family = QFontComboBox()
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 36)
        self.font_size.setSuffix(" pt")
        self.tab_width = QSpinBox()
        self.tab_width.setRange(2, 8)
        self.tab_width.setSuffix(" 个空格")
        self.tab_width.setToolTip("控制代码中真实制表符的显示宽度；流程结构缩进仍固定为四空格")
        self.cursor_color = _ColorButton("#00e5ff", "选择编辑器光标颜色")
        self.cursor_width = QSpinBox()
        self.cursor_width.setRange(1, 4)
        self.cursor_width.setSuffix(" px")
        form.addRow("字体", self.font_family)
        form.addRow("字号", self.font_size)
        form.addRow("Tab 宽度", self.tab_width)
        form.addRow("光标颜色", self.cursor_color)
        form.addRow("光标宽度", self.cursor_width)
        layout.addWidget(group)

        color_group = QGroupBox("语法颜色")
        color_layout = QHBoxLayout(color_group)
        self.syntax_color_items = QListWidget()
        self.syntax_color_items.setObjectName("SyntaxColorItems")
        self.syntax_color_items.setMinimumHeight(150)
        self.syntax_color_items.setMinimumWidth(220)
        for label, field_name in _SYNTAX_COLOR_ITEMS:
            item = QListWidgetItem(label, self.syntax_color_items)
            item.setData(Qt.ItemDataRole.UserRole, field_name)
        color_controls = QVBoxLayout()
        color_controls.addWidget(QLabel("项前景色"))
        self.syntax_color = _ColorButton("#d4d4d4", "选择语法项颜色")
        color_controls.addWidget(self.syntax_color)
        color_controls.addStretch(1)
        color_layout.addWidget(self.syntax_color_items, 1)
        color_layout.addLayout(color_controls)
        layout.addWidget(color_group)

        self._syntax_colors = {
            field_name: getattr(EditorSettings.defaults(), field_name)
            for _label, field_name in _SYNTAX_COLOR_ITEMS
        }
        self.font_preview = QTextEdit()
        self.font_preview.setObjectName("EditorFontPreview")
        self.font_preview.setReadOnly(True)
        self.font_preview.setMinimumHeight(132)
        self.font_family.currentFontChanged.connect(lambda _font: self._update_font_preview())
        self.font_size.valueChanged.connect(lambda _size: self._update_font_preview())
        self.syntax_color_items.currentItemChanged.connect(
            lambda current, _previous: self._select_syntax_color(current)
        )
        self.syntax_color.color_changed.connect(self._change_syntax_color)
        self.syntax_color_items.setCurrentRow(0)
        layout.addWidget(QLabel("预览"))
        layout.addWidget(self.font_preview)
        return page

    def _select_syntax_color(self, item: QListWidgetItem | None) -> None:
        if item is None:
            return
        field_name = str(item.data(Qt.ItemDataRole.UserRole))
        self.syntax_color.set_color(self._syntax_colors[field_name])

    def _change_syntax_color(self, color: str) -> None:
        item = self.syntax_color_items.currentItem()
        if item is None:
            return
        field_name = str(item.data(Qt.ItemDataRole.UserRole))
        self._syntax_colors[field_name] = color
        self._update_font_preview()

    def _update_font_preview(self) -> None:
        self.font_preview.setFont(QFont(self.font_family.currentFont().family(), self.font_size.value()))
        self.font_preview.setStyleSheet(
            f"QTextEdit {{ background: #1e1e1e; color: {self._syntax_colors['text_color']}; "
            "border: 1px solid #454549; padding: 6px; }}"
        )
        preview_parts = (
            ("程序集", "keyword_color"),
            (" 示例程序\n", "assembly_color"),
            ("如果", "flow_command_color"),
            ("（", "text_color"),
            ("次数", "parameter_color"),
            (" > ", "text_color"),
            ("10", "number_color"),
            ("）\n    ", "text_color"),
            ("文本型", "builtin_type_color"),
            (" ", "text_color"),
            ("消息", "local_variable_color"),
            (" = ", "text_color"),
            ("“完成”", "string_color"),
            ("\n    ", "text_color"),
            ("打印结果", "user_function_color"),
            ("（", "text_color"),
            ("消息", "local_variable_color"),
            ("） ", "text_color"),
            ("// 调用用户函数", "comment_color"),
        )
        self.font_preview.clear()
        cursor = self.font_preview.textCursor()
        for text, field_name in preview_parts:
            text_format = QTextCharFormat()
            text_format.setForeground(QColor(self._syntax_colors[field_name]))
            if field_name in {"keyword_color", "flow_command_color"}:
                text_format.setFontWeight(QFont.Weight.Bold)
            cursor.insertText(text, text_format)
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.font_preview.setTextCursor(cursor)

    def _smart_edit_page(self) -> QWidget:
        page, layout = self._page("智能编辑", "控制回车缩进、候选提示和保存时的空白整理。")
        group, form = self._group("输入辅助")
        self.auto_indent = QCheckBox("回车时自动计算当前代码块缩进")
        self.trim_trailing = QCheckBox("保存时删除未使用的行尾空格")
        self.auto_completion = QCheckBox("输入时自动显示候选列表")
        self.completion_min_chars = QSpinBox()
        self.completion_min_chars.setRange(1, 8)
        self.completion_min_chars.setSuffix(" 个字符")
        self.auto_completion.toggled.connect(self.completion_min_chars.setEnabled)
        form.addRow(self.auto_indent)
        form.addRow(self.trim_trailing)
        form.addRow(self.auto_completion)
        form.addRow("候选触发长度", self.completion_min_chars)
        shortcut = QLabel("提示：关闭自动候选后仍可使用 Ctrl+Space 手动打开候选列表。")
        shortcut.setObjectName("PanelHint")
        shortcut.setWordWrap(True)
        layout.addWidget(group)
        layout.addWidget(shortcut)
        layout.addStretch(1)
        return page

    def _flow_page(self) -> QWidget:
        page, layout = self._page("代码块连接线", "设置如果、否则和循环等流程块的连接线外观。")
        group, form = self._group("连接线")
        self.show_flow_guides = QCheckBox("显示代码块连接线")
        self.show_fold_markers = QCheckBox("显示代码折叠标记")
        self.flow_show_arrows = QCheckBox("在分支和结束位置显示箭头")
        self.flow_style = QComboBox()
        for value, label in _FLOW_STYLE_LABELS.items():
            self.flow_style.addItem(label, value)
        self.flow_width = QSpinBox()
        self.flow_width.setRange(1, 3)
        self.flow_width.setSuffix(" px")
        self.flow_color = _ColorButton("#ffb000", "选择连接线颜色")
        self.show_flow_guides.toggled.connect(self._update_flow_controls)
        self.flow_style.currentIndexChanged.connect(lambda _index: self._update_flow_preview())
        self.flow_width.valueChanged.connect(lambda _width: self._update_flow_preview())
        self.flow_color.color_changed.connect(lambda _color: self._update_flow_preview())
        self.flow_show_arrows.toggled.connect(lambda _enabled: self._update_flow_preview())
        form.addRow(self.show_flow_guides)
        form.addRow(self.show_fold_markers)
        form.addRow(self.flow_show_arrows)
        form.addRow("线条类型", self.flow_style)
        form.addRow("线条宽度", self.flow_width)
        form.addRow("线条颜色", self.flow_color)
        layout.addWidget(group)
        self.flow_preview = _FlowPreview()
        layout.addWidget(QLabel("连接线预览"))
        layout.addWidget(self.flow_preview)
        layout.addStretch(1)
        return page

    def _update_flow_preview(self) -> None:
        self.flow_preview.set_values(
            str(self.flow_style.currentData()),
            self.flow_width.value(),
            self.flow_color.color(),
            self.flow_show_arrows.isChecked(),
        )

    def _update_flow_controls(self, enabled: bool) -> None:
        """隐藏连接线时禁用其从属外观选项。"""
        for widget in (
            self.show_fold_markers,
            self.flow_show_arrows,
            self.flow_style,
            self.flow_width,
            self.flow_color,
        ):
            widget.setEnabled(enabled)
        self.flow_preview.setEnabled(enabled)

    def settings(self) -> EditorSettings:
        values = {
            "font_family": self.font_family.currentFont().family(),
            "font_size": self.font_size.value(),
            "tab_width": self.tab_width.value(),
            "word_wrap": self.word_wrap.isChecked(),
            "show_line_numbers": self.show_line_numbers.isChecked(),
            "show_breakpoint_gutter": self.show_breakpoint_gutter.isChecked(),
            "highlight_current_line": self.highlight_current_line.isChecked(),
            "show_whitespace": self.show_whitespace.isChecked(),
            "auto_indent": self.auto_indent.isChecked(),
            "trim_trailing_whitespace_on_save": self.trim_trailing.isChecked(),
            "auto_completion": self.auto_completion.isChecked(),
            "completion_min_chars": self.completion_min_chars.value(),
            "show_flow_guides": self.show_flow_guides.isChecked(),
            "show_fold_markers": self.show_fold_markers.isChecked(),
            "flow_line_style": str(self.flow_style.currentData()),
            "flow_line_width": self.flow_width.value(),
            "flow_line_color": self.flow_color.color(),
            "flow_show_arrows": self.flow_show_arrows.isChecked(),
            "cursor_color": self.cursor_color.color(),
            "cursor_width": self.cursor_width.value(),
        }
        values.update(self._syntax_colors)
        return EditorSettings(**values).normalized()

    def set_settings(self, settings: EditorSettings) -> None:
        settings = settings.normalized()
        self.font_family.setCurrentFont(QFont(settings.font_family))
        self.font_size.setValue(settings.font_size)
        self.tab_width.setValue(settings.tab_width)
        self.word_wrap.setChecked(settings.word_wrap)
        self.show_line_numbers.setChecked(settings.show_line_numbers)
        self.show_breakpoint_gutter.setChecked(settings.show_breakpoint_gutter)
        self.highlight_current_line.setChecked(settings.highlight_current_line)
        self.show_whitespace.setChecked(settings.show_whitespace)
        self.auto_indent.setChecked(settings.auto_indent)
        self.trim_trailing.setChecked(settings.trim_trailing_whitespace_on_save)
        self.auto_completion.setChecked(settings.auto_completion)
        self.completion_min_chars.setValue(settings.completion_min_chars)
        self.show_flow_guides.setChecked(settings.show_flow_guides)
        self.show_fold_markers.setChecked(settings.show_fold_markers)
        self.flow_show_arrows.setChecked(settings.flow_show_arrows)
        self.flow_style.setCurrentIndex(max(0, self.flow_style.findData(settings.flow_line_style)))
        self.flow_width.setValue(settings.flow_line_width)
        self.flow_color.set_color(settings.flow_line_color)
        self.cursor_color.set_color(settings.cursor_color)
        self.cursor_width.setValue(settings.cursor_width)
        for _label, field_name in _SYNTAX_COLOR_ITEMS:
            self._syntax_colors[field_name] = getattr(settings, field_name)
        self._select_syntax_color(self.syntax_color_items.currentItem())
        self._update_font_preview()
        self._update_flow_preview()
        self._update_flow_controls(settings.show_flow_guides)

    def apply_settings(self) -> EditorSettings:
        settings = self.settings()
        if self._apply_callback is not None:
            self._apply_callback(settings)
        self.settings_applied.emit(settings)
        return settings

    def _accept_settings(self) -> None:
        self.apply_settings()
        self.accept()
