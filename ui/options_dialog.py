from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from model.editor_settings import EditorSettings
from model.editor_styles import (
    EditorStyle,
    builtin_editor_styles,
    load_editor_style,
    save_editor_style,
    style_for_settings,
)
from ui import themes
from ui.font_controls import LimitedFontComboBox

_FLOW_STYLE_LABELS = {
    "solid": "实线",
    "dash": "虚线",
    "dot": "点线",
    "dash_dot": "点划线",
}

_SYNTAX_COLOR_ITEMS = (
    ("文本", "text_color"),
    ("关键字", "keyword_color"),
    ("流程", "flow_command_color"),
    ("函数", "user_function_color"),
    ("运算符", "operator_color"),
    ("内置类型", "builtin_type_color"),
    ("数据类型", "user_type_color"),
    ("常量", "constant_color"),
    ("参数", "parameter_color"),
    ("局部量", "local_variable_color"),
    ("全局量", "global_variable_color"),
    ("成员", "member_variable_color"),
    ("组件", "component_color"),
    ("程序集", "assembly_color"),
    ("字符串", "string_color"),
    ("数字", "number_color"),
    ("注释", "comment_color"),
)

_STYLE_COLOR_ITEMS = (
    ("背景", "editor_background"),
    ("文字", "editor_foreground"),
    ("行号底", "line_number_background"),
    ("行号", "line_number_foreground"),
    ("当前行", "current_line_background"),
    ("选区", "selection_background"),
    ("选区字", "selection_foreground"),
    ("表格背景", "table_background"),
    ("表格文字", "table_foreground"),
    ("网格线", "table_grid"),
    ("表头背景", "table_header_background"),
    ("表头文字", "table_header_foreground"),
    ("表格选区", "table_selection_background"),
    ("表格选字", "table_selection_foreground"),
)


class _ColorButton(QPushButton):
    """显示并选择一个 RGB 颜色。"""

    color_changed = Signal(str)

    def __init__(self, color: str, title: str, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self._title = title
        self.clicked.connect(self._choose_color)
        self.setFixedSize(24, 24)
        self.set_color(color)

    def color(self) -> str:
        return self._color.name()

    def set_color(self, color: str) -> None:
        value = QColor(color)
        if not value.isValid():
            return
        self._color = value
        self.setText("")
        self.setToolTip(f"{self._title}：{value.name().upper()}")
        self.setStyleSheet(
            f"QPushButton {{ background: {value.name()}; border: 1px solid #747474; "
            "border-radius: 2px; padding: 0; }}"
        )
        self.color_changed.emit(value.name())

    def _choose_color(self) -> None:
        selected = QColorDialog.getColor(self._color, self, self._title)
        if selected.isValid():
            self.set_color(selected.name())


class _NumericComboBox(QComboBox):
    """数字下拉框，同时兼容旧版 QSpinBox 的 value/setValue 调用。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # 限制弹出列表高度，避免字号和行间距选项遮挡整个设置窗口。
        self.setMaxVisibleItems(8)

    def value(self):
        return self.currentData()

    def setValue(self, value) -> None:
        index = self.findData(value)
        if index < 0:
            index = min(
                range(self.count()),
                key=lambda row: abs(float(self.itemData(row)) - float(value)),
            )
        self.setCurrentIndex(index)


class _FlowLayout(QLayout):
    """横向排列颜色项，宽度不足时自动换行。"""

    def __init__(self, parent=None, *, h_spacing: int = 12, v_spacing: int = 5):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize(0, 0)
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line_height = area.x(), area.y(), 0
        for item in self._items:
            size = item.sizeHint()
            next_x = x + size.width() if line_height == 0 else x + self._h_spacing + size.width()
            if line_height > 0 and next_x > area.right() + 1:
                x = area.x()
                y += line_height + self._v_spacing
                next_x = x + size.width()
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(x, y, size.width(), size.height()))
            x = next_x
            line_height = max(line_height, size.height())
        return y + line_height - rect.y() + margins.bottom()


class _FlowPreview(QWidget):
    """实时预览连接线的颜色、线型、宽度和箭头。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._style = "dot"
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
        painter.fillRect(event.rect(), QColor(themes.current_palette().editor_background))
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
                 apply_callback: Callable[[EditorSettings], None] | None = None,
                 theme_id: str | None = None,
                 theme_callback: Callable[[str], None] | None = None):
        super().__init__(parent)
        self._initial_settings = settings.normalized()
        self._apply_callback = apply_callback
        self._theme_callback = theme_callback
        self._theme_id = theme_id or themes.load_theme_id()
        self._build_ui()
        self.set_settings(self._initial_settings)

    def _build_ui(self) -> None:
        self.setWindowTitle("选项")
        self.setObjectName("EditorOptionsDialog")
        self.resize(900, 680)
        self.setMinimumSize(760, 540)

        heading = QLabel("环境和编辑器设置")
        heading.setObjectName("OptionsHeading")
        description = QLabel("这些设置适用于所有项目，并在重新启动 IDE 后继续保留。")
        description.setObjectName("PanelHint")

        self.categories = QListWidget()
        self.categories.setObjectName("OptionsCategories")
        self.categories.setFixedWidth(150)
        for label in ("常规", "字体和颜色", "智能编辑", "代码块连接线"):
            QListWidgetItem(label, self.categories)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._general_page())
        self.pages.addWidget(self._font_page())
        self.pages.addWidget(self._smart_edit_page())
        self.pages.addWidget(self._flow_page())
        self.categories.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.categories.setCurrentRow(0)

        # 设置项较多时允许页面内部滚动，并按当前屏幕限制对话框高度，
        # 避免字体和颜色页在小屏幕上超出可视区域。
        self.pages_scroll = QScrollArea()
        self.pages_scroll.setWidgetResizable(True)
        self.pages_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.pages_scroll.setWidget(self.pages)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self.categories)
        body.addWidget(self.pages_scroll, 1)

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
        available = self.screen().availableGeometry() if self.screen() is not None else None
        if available is not None:
            self.resize(min(self.width(), available.width() - 40), min(self.height(), available.height() - 40))
            self.setMaximumHeight(max(480, available.height() - 20))

    def _page(self, title: str, hint: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 4, 8, 4)
        label = QLabel(title)
        label.setObjectName("OptionsPageTitle")
        help_label = QLabel(hint)
        help_label.setObjectName("PanelHint")
        help_label.setWordWrap(True)
        layout.addWidget(label)
        layout.addWidget(help_label)
        layout.addSpacing(4)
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
        page, layout = self._page("常规", "控制界面主题、编辑器边栏、换行和当前行反馈。")
        theme_group, theme_form = self._group("界面主题")
        self.theme_combo = QComboBox()
        for candidate in themes.theme_ids():
            self.theme_combo.addItem(themes.theme_display_name(candidate), candidate)
        index = self.theme_combo.findData(self._theme_id)
        self.theme_combo.setCurrentIndex(max(0, index))
        self.theme_combo.setToolTip("切换后即时生效；编辑器配色未自定义时会跟随主题默认值。")
        self.theme_combo.currentIndexChanged.connect(self._apply_theme_selection)
        hint = QLabel("主题即时生效并保存；编辑器配色未自定义时会自动换成该主题默认配色。")
        hint.setObjectName("PanelHint")
        hint.setWordWrap(True)
        theme_form.addRow("颜色主题：", self.theme_combo)
        theme_form.addRow(hint)
        layout.addWidget(theme_group)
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

    def _apply_theme_selection(self) -> None:
        """主题下拉切换即时应用；编辑器配色跟随与否由主窗口判断。"""
        theme_id = str(self.theme_combo.currentData() or "")
        if not theme_id or theme_id == self._theme_id:
            return
        self._theme_id = theme_id
        if self._theme_callback is not None:
            self._theme_callback(theme_id)

    def _font_page(self) -> QWidget:
        page, layout = self._page(
            "字体和颜色",
            "代码字体和每类语法颜色同时用于源码模式与表格模式中的代码正文。",
        )
        style_group = QGroupBox("编辑器样式")
        style_form = QGridLayout(style_group)
        style_form.setContentsMargins(10, 7, 10, 7)
        style_form.setHorizontalSpacing(10)
        style_form.setVerticalSpacing(7)
        self.style_combo = QComboBox()
        self._styles = {style.style_id: style for style in builtin_editor_styles()}
        for style in builtin_editor_styles():
            self.style_combo.addItem(style.name, style.style_id)
        self.style_file = ""
        self.style_file_button = QPushButton("导入 JSON / 易语言 CLR…")
        self.style_file_button.setToolTip("导入 SuLang JSON 或易语言 .clr 完整配色")
        self.style_file_button.clicked.connect(self._load_style_file)
        self.style_export_button = QPushButton("导出当前配色…")
        self.style_export_button.setToolTip("导出为 SuLang JSON 或易语言 .clr")
        self.style_export_button.clicked.connect(self._export_style)
        style_label = QLabel("预设样式：")
        style_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        style_form.addWidget(style_label, 0, 0)
        style_form.addWidget(self.style_combo, 0, 1, 1, 3)
        style_file_label = QLabel("配色文件：")
        style_file_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        style_form.addWidget(style_file_label, 1, 0)
        style_form.addWidget(self.style_file_button, 1, 1, 1, 2)
        style_form.addWidget(self.style_export_button, 1, 3)
        self.font_restore_button = QPushButton("恢复默认")
        self.font_restore_button.setToolTip("恢复编辑器样式、字体和颜色默认值")
        self.font_restore_button.clicked.connect(self._restore_font_defaults)
        style_form.addWidget(self.font_restore_button, 0, 4)
        style_form.setColumnStretch(1, 1)
        self.style_combo.currentIndexChanged.connect(self._select_style)
        layout.addWidget(style_group)

        colors_group = QGroupBox("编辑器颜色")
        colors_layout = QVBoxLayout(colors_group)
        colors_hint = QLabel("点击色块修改颜色，窗口变宽时自动排列。")
        colors_hint.setObjectName("PanelHint")
        colors_layout.addWidget(colors_hint)

        style_grid = _FlowLayout()
        self._style_colors = {}
        self.style_color_buttons = {}
        for label, field_name in _STYLE_COLOR_ITEMS:
            item_widget = QWidget()
            item_layout = QHBoxLayout(item_widget)
            item_layout.setContentsMargins(0, 0, 0, 0)
            item_layout.setSpacing(6)
            item_label = QLabel(f"{label}：")
            item_label.setMinimumWidth(0)
            item_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            button = _ColorButton(
                getattr(EditorSettings.defaults(), field_name),
                f"选择{label}颜色",
            )
            self._style_colors[field_name] = button
            self.style_color_buttons[field_name] = button
            button.color_changed.connect(
                lambda color, name=field_name: self._style_color_changed(name, color)
            )
            item_layout.addWidget(item_label)
            item_layout.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            item_layout.addStretch(1)
            style_grid.addWidget(item_widget)
        colors_layout.addLayout(style_grid)
        layout.addWidget(colors_group)

        group = QGroupBox("文本编辑器字体")
        form = QGridLayout(group)
        form.setContentsMargins(10, 8, 10, 8)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(7)
        self.font_family = LimitedFontComboBox()
        # 字体列表自身的长名称不能抬高整页最小宽度，窄窗口下允许压缩。
        self.font_family.setMinimumWidth(130)
        self.font_family.setMaximumWidth(260)
        self.font_size = _NumericComboBox()
        for size in range(9, 26):
            self.font_size.addItem(f"{size} pt", size)
        self.line_spacing = _NumericComboBox()
        for spacing in (0.80, 0.90, 1.00, 1.10, 1.15, 1.20, 1.30, 1.40, 1.50, 1.75, 2.00):
            self.line_spacing.addItem(f"{spacing:.2f} 倍", spacing)
        self.tab_width = QSpinBox()
        self.tab_width.setRange(2, 8)
        self.tab_width.setSuffix(" 个空格")
        self.tab_width.setToolTip("控制代码中真实制表符的显示宽度；流程结构缩进仍固定为四空格")
        self.cursor_color = _ColorButton("#00e5ff", "选择编辑器光标颜色")
        self.cursor_width = QSpinBox()
        self.cursor_width.setRange(1, 4)
        self.cursor_width.setSuffix(" px")
        # Tab 宽度和光标外观属于编辑器内部行为，不在此页暴露，避免
        # 字体设置区域过度拥挤；属性仍保留以兼容旧版调用和配置读取。
        # 字体、字号、行间距固定放在第一排，避免与颜色阵列交叉占用高度。
        font_items = (("字体", self.font_family), ("字号", self.font_size), ("行间距", self.line_spacing))
        for index, (label, widget) in enumerate(font_items):
            row, column = divmod(index, 3)
            label_widget = QLabel(f"{label}：")
            label_widget.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            form.addWidget(label_widget, row, column * 2)
            form.addWidget(widget, row, column * 2 + 1)
            form.setColumnStretch(column * 2 + 1, 1)
        layout.addWidget(group)

        color_group = QGroupBox("语法颜色")
        color_layout = QVBoxLayout(color_group)
        color_hint = QLabel("点击色块修改语法颜色，窗口变宽时自动排列。")
        color_hint.setObjectName("PanelHint")
        color_layout.addWidget(color_hint)

        # 语法项使用流式布局，按当前可用宽度自动换行，避免固定列数。
        syntax_grid = _FlowLayout()
        self.syntax_color_buttons = {}
        for label, field_name in _SYNTAX_COLOR_ITEMS:
            item_widget = QWidget()
            item_layout = QHBoxLayout(item_widget)
            item_layout.setContentsMargins(0, 0, 0, 0)
            item_layout.setSpacing(6)
            item_label = QLabel(f"{label}：")
            item_label.setMinimumWidth(0)
            item_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item_button = _ColorButton(
                getattr(EditorSettings.defaults(), field_name),
                f"选择{label}颜色",
            )
            item_button.color_changed.connect(
                lambda color, name=field_name: self._change_named_syntax_color(name, color)
            )
            self.syntax_color_buttons[field_name] = item_button
            item_layout.addWidget(item_label)
            item_layout.addWidget(item_button, 0, Qt.AlignmentFlag.AlignLeft)
            item_layout.addStretch(1)
            syntax_grid.addWidget(item_widget)
        color_layout.addLayout(syntax_grid)

        # 保留旧的列表和单项按钮作为兼容接口，测试及外部扩展仍可按字段操作；
        # 实际界面隐藏它们，用户直接使用上面的三列阵列。
        legacy_controls = QWidget()
        legacy_controls.hide()
        legacy_layout = QHBoxLayout(legacy_controls)
        legacy_layout.setContentsMargins(0, 0, 0, 0)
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
        legacy_layout.addWidget(self.syntax_color_items)
        legacy_layout.addLayout(color_controls)
        color_layout.addWidget(legacy_controls)
        layout.addWidget(color_group)

        self._syntax_colors = {
            field_name: getattr(EditorSettings.defaults(), field_name)
            for _label, field_name in _SYNTAX_COLOR_ITEMS
        }
        self.font_preview = QTextEdit()
        self.font_preview.setObjectName("EditorFontPreview")
        self.font_preview.setReadOnly(True)
        self.font_preview.setMinimumHeight(90)
        self.font_preview.setMaximumHeight(110)
        self.font_family.currentFontChanged.connect(lambda _font: self._update_font_preview())
        self.font_size.currentIndexChanged.connect(lambda _index: self._update_font_preview())
        self.syntax_color_items.currentItemChanged.connect(
            lambda current, _previous: self._select_syntax_color(current)
        )
        self.syntax_color.color_changed.connect(self._change_syntax_color)
        self.syntax_color_items.setCurrentRow(0)
        layout.addWidget(QLabel("预览"))
        layout.addWidget(self.font_preview)
        return page

    def _restore_font_defaults(self) -> None:
        """恢复编辑器样式、字体和颜色默认值。"""
        current = self.settings()
        defaults = EditorSettings.defaults()
        values = current.to_dict()
        for field_name in (
            "font_family", "font_size", "line_spacing", "style_id", "style_name", "style_file",
            "e_language_palette", "editor_background", "editor_foreground", "line_number_background",
            "line_number_foreground", "current_line_background", "selection_background",
            "selection_foreground", "table_background", "table_foreground", "table_grid",
            "table_header_background", "table_header_foreground", "table_selection_background",
            "table_selection_foreground", "text_color", "keyword_color", "flow_command_color",
            "system_function_color", "user_function_color", "builtin_type_color", "user_type_color",
            "library_function_color", "library_type_color", "operator_color", "constant_color",
            "parameter_color", "local_variable_color", "global_variable_color", "member_variable_color",
            "component_color",
            "assembly_color", "string_color", "number_color", "comment_color",
        ):
            values[field_name] = getattr(defaults, field_name)
        self.set_settings(EditorSettings.from_mapping(values))

    def _select_style(self, _index: int) -> None:
        style = self._styles.get(str(self.style_combo.currentData()))
        if style is None:
            return
        self.style_file = ""
        self._apply_style_to_controls(style)

    def _apply_style_to_controls(self, style: EditorStyle) -> None:
        """同步完整预设，包括编辑器、表格、语法色和 CLR 原始色表。"""
        applied = style.to_settings(self.settings())
        self.e_language_palette = applied.e_language_palette
        for _label, field_name in _STYLE_COLOR_ITEMS:
            self._style_colors[field_name].set_color(getattr(applied, field_name))
        for _label, field_name in _SYNTAX_COLOR_ITEMS:
            self._syntax_colors[field_name] = getattr(applied, field_name)
            self.syntax_color_buttons[field_name].set_color(getattr(applied, field_name))
        for field_name in ("library_type_color", "library_function_color", "system_function_color"):
            self._syntax_colors[field_name] = getattr(applied, field_name)
        self.cursor_color.set_color(applied.cursor_color)
        self._select_syntax_color(self.syntax_color_items.currentItem())
        self._update_font_preview()

    def _load_style_file(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "导入代码配色",
            "",
            "所有支持的配色 (*.json *.clr);;SuLang JSON 配色 (*.json);;易语言配色 (*.clr);;所有文件 (*.*)",
        )
        if not path:
            return
        try:
            style = load_editor_style(path)
        except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            QMessageBox.warning(self, "配色文件无效", str(error))
            return
        self._styles[style.style_id] = style
        index = self.style_combo.findData(style.style_id)
        if index < 0:
            self.style_combo.addItem(style.name, style.style_id)
            index = self.style_combo.count() - 1
        self.style_combo.setCurrentIndex(index)
        self._apply_style_to_controls(style)
        self.style_file = path

    def _export_style(self) -> None:
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "导出当前代码配色",
            f"{self.style_combo.currentText() or 'sulang'}.json",
            "SuLang JSON 配色 (*.json);;易语言配色 (*.clr)",
        )
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix(".clr" if "易语言" in selected_filter else ".json")
        try:
            save_editor_style(target, style_for_settings(self.settings()))
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "导出配色失败", str(error))
            return
        QMessageBox.information(self, "配色已导出", f"已保存到：\n{target}")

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
        button = self.syntax_color_buttons.get(field_name)
        if button is not None and button.color() != color:
            button.set_color(color)
        self._update_font_preview()

    def _change_named_syntax_color(self, field_name: str, color: str) -> None:
        """更新阵列中的语法颜色，并同步旧版字段映射。"""
        self._syntax_colors[field_name] = color
        self._update_font_preview()

    def _style_color_changed(self, field_name: str, color: str) -> None:
        """样式颜色改变时同步编辑器预览背景。"""
        if field_name == "editor_background":
            self._update_font_preview()

    def _update_font_preview(self) -> None:
        preview_font = QFont(
            self.font_family.currentFont().family(), int(self.font_size.currentData())
        )
        self.font_preview.setFont(preview_font)
        self.font_preview.setStyleSheet(
            f"QTextEdit {{ background: {self._style_colors['editor_background'].color()}; "
            f"color: {self._syntax_colors['text_color']}; "
            f"border: 1px solid {themes.current_palette().border_light}; padding: 6px; }}"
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
            cursor.insertText(text, text_format)
        # 预览使用与正文相同的块布局参数，让行间距修改可以即时确认。
        spacing = float(self.line_spacing.currentData() or 1.0)
        block_format = cursor.blockFormat()
        proportional = getattr(QTextBlockFormat.LineHeightTypes, "ProportionalHeight", 1)
        proportional = getattr(proportional, "value", proportional)
        block_format.setLineHeight(spacing * 100.0, proportional)
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.mergeBlockFormat(block_format)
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
            "font_size": int(self.font_size.currentData()),
            "line_spacing": float(self.line_spacing.currentData()),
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
            "style_id": str(self.style_combo.currentData() or "custom"),
            "style_name": self.style_combo.currentText(),
            "style_file": self.style_file,
            "e_language_palette": self.e_language_palette,
        }
        values.update({name: button.color() for name, button in self._style_colors.items()})
        values.update(self._syntax_colors)
        # 三类函数在界面上使用同一个配置项，旧字段由模型继续保留兼容。
        values["function_color"] = values["user_function_color"]
        values["system_function_color"] = values["function_color"]
        values["library_function_color"] = values["function_color"]
        return EditorSettings(**values).normalized()

    def set_settings(self, settings: EditorSettings) -> None:
        settings = settings.normalized()
        self.e_language_palette = settings.e_language_palette
        function_color = settings.function_color
        if function_color == EditorSettings.defaults().function_color:
            function_color = next(
                (
                    color for color in (
                        settings.user_function_color,
                        settings.library_function_color,
                        settings.system_function_color,
                    )
                    if color != EditorSettings.defaults().function_color
                ),
                function_color,
            )
        self.font_family.setCurrentFont(QFont(settings.font_family))
        font_index = self.font_size.findData(settings.font_size)
        self.font_size.setCurrentIndex(max(0, font_index))
        spacing_index = self.line_spacing.findData(settings.line_spacing)
        if spacing_index < 0:
            spacing_index = min(
                range(self.line_spacing.count()),
                key=lambda index: abs(float(self.line_spacing.itemData(index)) - settings.line_spacing),
            )
        self.line_spacing.setCurrentIndex(spacing_index)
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
        for _label, field_name in _STYLE_COLOR_ITEMS:
            self._style_colors[field_name].set_color(getattr(settings, field_name))
        style_index = self.style_combo.findData(settings.style_id)
        if style_index < 0:
            self.style_combo.addItem(settings.style_name or "自定义", settings.style_id or "custom")
            style_index = self.style_combo.count() - 1
        self.style_combo.setCurrentIndex(style_index)
        # 设置下拉项可能触发预设样式同步；最后恢复自定义文件路径，避免
        # 打开选项窗口后路径被预设项回调清空。
        self.style_file = settings.style_file
        for _label, field_name in _SYNTAX_COLOR_ITEMS:
            value = function_color if field_name == "user_function_color" else getattr(settings, field_name)
            self._syntax_colors[field_name] = value
            self.syntax_color_buttons[field_name].set_color(value)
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
