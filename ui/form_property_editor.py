from __future__ import annotations

import base64
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFont, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFontComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from model.ast import Program
from model.component_cursor import (
    CURSOR_CHOICES,
    CURSOR_PROPERTY,
    CUSTOM_CURSOR_INDEX,
    cursor_preview_image,
    decode_cursor_data,
    encode_system_cursor,
    system_cursor_index,
)
from model.component_events import event_display_name
from model.component_font import FONT_TYPE_NAME
from model.e_language_colors import e_language_property_grid_colors
from model.editor_settings import EditorSettings
from model.form_events import form_event_display_name, form_event_keys
from model.window_form import (
    COMPONENT_COLORREF_PROPERTIES,
    COMPONENT_GEOMETRY_PROPERTIES,
    CONTAINER_COMPONENT_KINDS,
    RANGE_COMPONENT_KINDS,
    WindowComponent,
    WindowForm,
    component_alignment,
    component_color_text,
    component_definition,
    component_tab_order,
)
from ui.font_controls import LimitedFontComboBox
from ui.icons import SolutionIcons

_PROPERTY_OPTIONS = {
    "orientation": ("横向", "纵向"),
    "draw_mode": ("分块", "连续"),
    "border_style": ("无边框", "凹入式", "凸出式", "浅凹入式", "镜框式", "单线边框式"),
    "tick_style": ("无", "上/左", "下/右", "双向"),
    "line_effect": ("通常", "凹入", "凸出"),
    "line_style": ("无", "直线", "划线", "点线", "点划线", "双点划线"),
    "first_day_of_week": ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"),
    "scrollbars": ("无", "横向滚动条", "纵向滚动条", "横向及纵向滚动条"),
    "input_mode": (
        "通常方式", "只读方式", "密码输入", "整数文本输入", "小数文本输入", "输入字节",
        "输入短整数", "输入整数", "输入长整数", "输入小数", "输入双精度小数", "输入日期时间",
    ),
    "convert_mode": ("无", "大写转小写", "小写转大写"),
    "spin_mode": ("无调节器", "自动调节器", "手动调节器"),
}


class _MultilinePropertyEdit(QPlainTextEdit):
    """在失去焦点时一次性提交多行属性，避免每次按键都产生历史事务。"""

    editing_finished = Signal()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.editing_finished.emit()


class _ColorPropertyButton(QPushButton):
    """通过系统颜色选择器编辑支持库声明的颜色型属性。"""

    color_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._color = "#000000"
        self.clicked.connect(self._choose_color)
        self.set_color(self._color)

    @property
    def color(self) -> str:
        return self._color

    def set_color(self, value: object) -> None:
        color = QColor(str(value))
        if not color.isValid():
            color = QColor("#000000")
        self._color = color.name(QColor.NameFormat.HexRgb)
        foreground = "#ffffff" if color.lightness() < 128 else "#202124"
        self.setText(self._color.upper())
        self.setStyleSheet(
            f"QPushButton {{ background: {self._color}; color: {foreground}; "
            "border: 1px solid #7a7a7a; padding: 3px 8px; text-align: left; }"
        )

    def _choose_color(self) -> None:
        color = QColorDialog.getColor(QColor(self._color), self, "选择颜色")
        if not color.isValid():
            return
        value = color.name(QColor.NameFormat.HexRgb)
        if value == self._color:
            return
        self.set_color(value)
        self.color_changed.emit(value)


def _mix_color(foreground: str, background: str, ratio: float) -> str:
    """按声明前景与背景生成可读的状态色，不引入独立主题色。"""
    first, second = QColor(foreground), QColor(background)
    red = round(first.red() * ratio + second.red() * (1.0 - ratio))
    green = round(first.green() * ratio + second.green() * (1.0 - ratio))
    blue = round(first.blue() * ratio + second.blue() * (1.0 - ratio))
    return QColor(red, green, blue).name(QColor.NameFormat.HexRgb)


class _BoolPropertyCombo(QComboBox):
    """易语言属性表式“真/假”编辑器，兼容原复选框的最小调用接口。"""

    toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.addItem("真", True)
        self.addItem("假", False)
        self.setCurrentIndex(1)
        self.currentIndexChanged.connect(self._emit_toggled)

    def setChecked(self, checked: bool) -> None:
        self.setCurrentIndex(0 if checked else 1)

    def isChecked(self) -> bool:
        return bool(self.currentData())

    def text(self) -> str:
        return self.currentText()

    def _emit_toggled(self, _index: int) -> None:
        self.toggled.emit(self.isChecked())


class FormPropertyEditor(QWidget):
    """在通用属性面板中编辑窗体和组件属性。"""

    property_changed = Signal(str, str, str, object)
    event_handler_requested = Signal(str, str)
    image_pick_requested = Signal()
    target_selected = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.selection: tuple[str, str] | None = None
        self._updating = False
        self._program: Program | None = None
        self._form: WindowForm | None = None
        self._component: WindowComponent | None = None
        self._dynamic_rows: dict[str, tuple[QLabel, QWidget]] = {}
        self._dynamic_row_groups: dict[str, str] = {}
        self._row_indices: dict[str, int] = {}
        self._active_event_names: list[str] = []
        self._event_display_names: dict[str, str] = {}
        self._icons = SolutionIcons()
        self._editor_settings = e_language_property_grid_colors(EditorSettings.defaults())

        self.target = QComboBox()
        self.target.setObjectName("PropertyTargetSelector")
        self.target.setToolTip("选择当前窗体或界面组件")
        self.target.activated[int].connect(self._on_target_selected)
        self._fit_field_width(self.target)
        self._configure_combo(self.target, embedded=False, header=True)
        self.name_edit = QLineEdit()
        self.text_edit = QLineEdit()
        self.x_spin = self._spin(-10000, 10000)
        self.y_spin = self._spin(-10000, 10000)
        self.width_spin = self._spin(8, 10000)
        self.height_spin = self._spin(8, 10000)
        self.event_binding: QComboBox | None = None

        self.property_table = QTableWidget(0, 2)
        self.property_table.setObjectName("ClassicPropertyGrid")
        self.property_table.horizontalHeader().hide()
        self.property_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.property_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.property_table.setColumnWidth(0, 88)
        self.property_table.verticalHeader().hide()
        self.property_table.verticalHeader().setDefaultSectionSize(23)
        self.property_table.setShowGrid(True)
        self.property_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.property_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.property_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.property_table.currentCellChanged.connect(self._update_row_colors)
        self.property_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(self.target)
        layout.addWidget(self.property_table, 1)
        self._main_layout = layout

        self._add_dynamic_row("core:name", "名称", self.name_edit)
        self._component_remark_edit = QLineEdit()
        self._component_remark_edit.editingFinished.connect(
            partial(self._commit_line_property, "remark", self._component_remark_edit)
        )
        self._add_dynamic_row("component:remark", "备注", self._component_remark_edit)
        self._add_dynamic_row("core:x", "左边", self.x_spin)
        self._add_dynamic_row("core:y", "顶边", self.y_spin)
        self._add_dynamic_row("core:width", "宽度", self.width_spin)
        self._add_dynamic_row("core:height", "高度", self.height_spin)
        self._create_dynamic_controls()

        self.name_edit.editingFinished.connect(partial(self._commit_text, "name", self.name_edit))
        self.text_edit.editingFinished.connect(partial(self._commit_text, "text", self.text_edit))
        for field, spin in (
            ("x", self.x_spin),
            ("y", self.y_spin),
            ("width", self.width_spin),
            ("height", self.height_spin),
        ):
            spin.editingFinished.connect(partial(self._commit_number, field, spin))

    @staticmethod
    def _fit_field_width(widget: QWidget) -> None:
        """清除编辑控件的固有最小宽度，避免越过属性面板边界。"""
        widget.setMinimumWidth(0)
        policy = widget.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        widget.setSizePolicy(policy)

    def _configure_combo(self, combo: QComboBox, *, embedded: bool, header: bool = False) -> None:
        """弹出列表直接读取易语言属性表颜色，而不是代码声明表或固定白色。"""
        settings = self._editor_settings
        background = settings.table_header_background if header else settings.table_background
        foreground = settings.table_header_foreground if header else settings.table_foreground
        selection_bg = settings.table_selection_background
        selection_fg = settings.table_selection_foreground
        hover = _mix_color(selection_bg, background, 0.38)
        placeholder = settings.disabled_foreground
        disabled = settings.disabled_foreground
        for widget in (combo, combo.view()):
            palette = widget.palette()
            for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
                palette.setColor(role, QColor(foreground))
            for role in (QPalette.ColorRole.Base, QPalette.ColorRole.Window, QPalette.ColorRole.Button):
                palette.setColor(role, QColor(background))
            palette.setColor(QPalette.ColorRole.Highlight, QColor(selection_bg))
            palette.setColor(QPalette.ColorRole.HighlightedText, QColor(selection_fg))
            palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(placeholder))
            for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
                palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText,
                             QColor(settings.selection_disabled_foreground))
            widget.setPalette(palette)
        combo.view().setMouseTracking(True)
        arrow_name = "chevron_down.svg" if QColor(background).lightness() < 128 else "chevron_down_light.svg"
        arrow = (Path(__file__).parent / "assets" / arrow_name).as_posix()
        border = "0" if embedded else f"1px solid {settings.table_grid}"
        padding = "1px 3px" if embedded else "3px 6px"
        combo.setStyleSheet(
            f"QComboBox {{ background: {background}; color: {foreground}; border: {border}; "
            f"border-radius: 0; padding: {padding}; selection-background-color: {selection_bg}; "
            f"selection-color: {selection_fg}; combobox-popup: 0; }}"
            f"QComboBox:disabled {{ background: {background}; color: {disabled}; }}"
            f"QComboBox::drop-down {{ background: {background}; border: 0; width: 20px; }}"
            f"QComboBox::drop-down:hover {{ background: {hover}; }}"
            f"QComboBox::down-arrow {{ image: url(\"{arrow}\"); width: 8px; height: 5px; }}"
            f"QComboBox QAbstractItemView {{ background: {background}; color: {foreground}; outline: 0; "
            f"border: 1px solid {settings.table_grid}; selection-background-color: {selection_bg}; "
            f"selection-color: {selection_fg}; }}"
            f"QComboBox QAbstractItemView::item {{ min-height: 20px; padding: 2px 6px; "
            f"background: {background}; color: {foreground}; }}"
            f"QComboBox QAbstractItemView::item:hover:!selected {{ background: {hover}; color: {foreground}; }}"
            f"QComboBox QAbstractItemView::item:selected {{ background: {selection_bg}; color: {selection_fg}; }}"
            f"QComboBox QAbstractItemView::item:selected:disabled {{ color: {settings.selection_disabled_foreground}; }}"
        )
        # Qt 样式表抛光会重建部分调色板状态，禁用色必须在最后再次写入。
        for widget in (combo, combo.view()):
            palette = widget.palette()
            for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
                palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled))
            palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.HighlightedText,
                             QColor(settings.selection_disabled_foreground))
            widget.setPalette(palette)

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """使用易语言属性表标题、属性项、光标行和线条配色。"""
        self._editor_settings = e_language_property_grid_colors(settings)
        style = self._editor_settings
        self.property_table.setStyleSheet(
            f"QTableWidget#ClassicPropertyGrid {{ background: {style.table_background}; "
            f"color: {style.table_foreground}; border: 1px solid {style.table_grid}; "
            f"gridline-color: {style.table_grid}; selection-background-color: {style.table_selection_background}; "
            f"selection-color: {style.table_selection_foreground}; }}"
            "QTableWidget#ClassicPropertyGrid::item { border: 0; padding: 0; }"
            f"QTableWidget#ClassicPropertyGrid QLabel {{ background: {style.table_header_background}; "
            f"color: {style.table_header_foreground}; padding-left: 4px; }}"
            "QTableWidget#ClassicPropertyGrid QLineEdit, "
            "QTableWidget#ClassicPropertyGrid QPlainTextEdit, "
            "QTableWidget#ClassicPropertyGrid QSpinBox, "
            "QTableWidget#ClassicPropertyGrid QComboBox, "
            "QTableWidget#ClassicPropertyGrid QFontComboBox { "
            f"background: {style.table_background}; color: {style.table_foreground}; border: 0; "
            f"border-radius: 0; padding: 1px 3px; selection-background-color: {style.table_selection_background}; "
            f"selection-color: {style.table_selection_foreground}; }}"
            "QTableWidget#ClassicPropertyGrid QLineEdit:disabled, "
            "QTableWidget#ClassicPropertyGrid QPlainTextEdit:disabled, "
            "QTableWidget#ClassicPropertyGrid QSpinBox:disabled { "
            f"color: {style.disabled_foreground}; }}"
            f"QTableWidget#ClassicPropertyGrid QAbstractButton {{ background: {style.table_background}; "
            f"color: {style.table_foreground}; }}"
        )
        for label, widget in self._dynamic_rows.values():
            if isinstance(widget, QComboBox):
                self._configure_combo(widget, embedded=True)
        self._configure_combo(self.target, embedded=False, header=True)
        if self.event_binding is not None:
            self._configure_combo(self.event_binding, embedded=False)
        self._update_row_colors()

    def _update_row_colors(self, *_args: object) -> None:
        """当前行名称使用“属性表光标行标题”，不可用项使用变灰前景。"""
        style = self._editor_settings
        current_row = self.property_table.currentRow()
        for key, (label, widget) in self._dynamic_rows.items():
            current = self._row_indices.get(key) == current_row
            background = style.table_selection_background if current else style.table_header_background
            foreground = style.table_selection_foreground if current else style.table_header_foreground
            if not widget.isEnabled():
                foreground = style.selection_disabled_foreground if current else style.disabled_foreground
            label.setStyleSheet(
                f"QLabel {{ background: {background}; color: {foreground}; padding-left: 4px; }}"
            )

    def _create_dynamic_controls(self) -> None:
        """一次性创建动态属性控件，刷新期间仅切换可见性和值。"""
        self._component_tag_edit = QLineEdit()
        self._component_tag_edit.editingFinished.connect(
            partial(self._commit_line_property, "tag", self._component_tag_edit)
        )
        self._add_dynamic_row("component:tag", "标记", self._component_tag_edit)
        self._component_checks: dict[str, _BoolPropertyCombo | QToolButton] = {}
        for field, label in (("visible", "可视"), ("disabled", "禁止")):
            self._add_component_check(field, label)
        self._cursor_combo = QComboBox()
        self._cursor_combo.addItems([
            label if not index else f"{index}. {label}" for index, label in enumerate(CURSOR_CHOICES)
        ])
        self._cursor_combo.activated[int].connect(self._change_cursor_property)
        self._add_dynamic_row(f"component:{CURSOR_PROPERTY}", "鼠标指针", self._cursor_combo)
        self._add_component_check("tab_stop", "可停留焦点")
        self._tab_order_spin = self._spin(0, 2147483647)
        self._tab_order_spin.editingFinished.connect(partial(self._commit_number_property, "tab_order", self._tab_order_spin))
        self._add_dynamic_row("component:tab_order", "停留顺序", self._tab_order_spin)

        self._add_dynamic_row("core:text", "标题", self.text_edit)
        for field, label in (
            ("enabled", "启用"), ("read_only", "只读"),
            ("password", "密码输入"), ("checked", "默认选中"),
        ):
            self._add_component_check(field, label)

        self._form_checks: dict[str, _BoolPropertyCombo] = {}
        for field, label in (
            ("resizable", "允许调整大小"), ("minimize_button", "最小化按钮"),
            ("maximize_button", "最大化按钮"), ("start_centered", "启动时居中"),
        ):
            check = _BoolPropertyCombo()
            check.toggled.connect(partial(self._commit_property, field))
            self._form_checks[field] = check
            self._add_dynamic_row(f"form:{field}", label, check)

        self._font_style_host = QWidget()
        self._font_style_layout = QHBoxLayout(self._font_style_host)
        self._font_style_layout.setContentsMargins(0, 0, 0, 0)
        self._font_style_layout.setSpacing(3)
        for field, tooltip, icon_name in (
            ("font_bold", "加粗", "font_bold"),
            ("font_italic", "斜体", "font_italic"),
            ("font_underline", "下划线", "font_underline"),
            ("font_strike_out", "删除线", "font_strike_out"),
        ):
            button = self._icon_toggle_button(icon_name, tooltip)
            button.toggled.connect(partial(self._commit_property, field))
            self._component_checks[field] = button
            self._font_style_layout.addWidget(button)
        self._font_style_layout.addStretch(1)
        self._add_dynamic_row("component:font_styles", "样式", self._font_style_host, "字体")

        self._alignment_host = QWidget()
        alignment_layout = QHBoxLayout(self._alignment_host)
        alignment_layout.setContentsMargins(0, 0, 0, 0)
        alignment_layout.setSpacing(3)
        self._alignment_group = QButtonGroup(self)
        self._alignment_group.setExclusive(True)
        self._alignment_buttons: dict[str, QToolButton] = {}
        for value, tooltip, icon_name in (
            ("left", "左对齐", "align_left"),
            ("center", "居中", "align_hcenter"),
            ("right", "右对齐", "align_right"),
        ):
            button = self._icon_toggle_button(icon_name, tooltip)
            button.toggled.connect(partial(self._commit_alignment, value))
            self._alignment_group.addButton(button)
            self._alignment_buttons[value] = button
            alignment_layout.addWidget(button)
        alignment_layout.addStretch(1)
        self._add_dynamic_row("component:alignment", "对齐", self._alignment_host, "字体")

        self._items_edit = _MultilinePropertyEdit()
        self._items_edit.setObjectName("PropertyItemsEdit")
        self._items_edit.setPlaceholderText("每行一个选项")
        self._items_edit.setMaximumHeight(96)
        self._items_edit.editing_finished.connect(self._commit_items)
        self._add_dynamic_row("component:items", "选项", self._items_edit, "基本")

        self._current_index_spin = self._spin(-1, 10000)
        self._current_index_spin.editingFinished.connect(
            partial(self._commit_number_property, "current_index", self._current_index_spin)
        )
        self._add_dynamic_row("component:current_index", "当前索引", self._current_index_spin, "基本")

        self._image_edit = QLineEdit()
        self._image_edit.setPlaceholderText("图片路径，可留空；也可点“浏览…”选择")
        self._image_edit.editingFinished.connect(
            partial(self._commit_line_property, "image", self._image_edit)
        )
        image_host = QWidget()
        image_layout = QHBoxLayout(image_host)
        image_layout.setContentsMargins(0, 0, 0, 0)
        image_layout.setSpacing(3)
        image_layout.addWidget(self._image_edit, 1)
        self._image_pick_button = QToolButton()
        self._image_pick_button.setText("…")
        self._image_pick_button.setFixedWidth(26)
        self._image_pick_button.setToolTip("选择图片文件，自动复制到项目 resources 目录")
        self._image_pick_button.clicked.connect(self.image_pick_requested.emit)
        image_layout.addWidget(self._image_pick_button)
        self._image_clear_button = QToolButton()
        self._image_clear_button.setText("×")
        self._image_clear_button.setFixedWidth(26)
        self._image_clear_button.setToolTip("清除图片框图片，回到占位文本")
        self._image_clear_button.clicked.connect(self._clear_image_property)
        image_layout.addWidget(self._image_clear_button)
        self._add_dynamic_row("component:image", "图片", image_host, "基本")

        self._font_family_combo = LimitedFontComboBox()
        self._font_family_combo.currentFontChanged.connect(self._commit_font_family)
        self._add_dynamic_row("component:font_family", "字体", self._font_family_combo, "字体")

        self._font_size_spin = self._spin(1, 1638)
        self._font_size_spin.setSuffix(" pt")
        self._font_size_spin.editingFinished.connect(
            partial(self._commit_number_property, "font_size", self._font_size_spin)
        )
        self._add_dynamic_row("component:font_size", "字号", self._font_size_spin, "字体")

        self._text_color_button = _ColorPropertyButton()
        self._text_color_button.color_changed.connect(
            partial(self._commit_color_property, "text_color")
        )
        self._add_dynamic_row("component:text_color", "文字颜色", self._text_color_button, "字体")

        self._background_color_button = _ColorPropertyButton()
        self._background_color_button.color_changed.connect(
            partial(self._commit_color_property, "background_color")
        )
        self._add_dynamic_row(
            "component:background_color",
            "背景颜色",
            self._background_color_button,
            "字体",
        )

        # 自定义组件的属性和方法通过清单动态创建，不把第三方 key 写死在属性面板。
        self._custom_property_controls: dict[tuple[str, str], QWidget] = {}

        # 事件：底部常驻一个下拉框，无标签、无分组框；选中即创建（或复用）处理函数并跳转。
        event_combo = QComboBox()
        event_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        event_combo.setMinimumContentsLength(12)
        event_combo.setToolTip("选择事件后自动创建并打开对应的处理子程序")
        event_combo.setPlaceholderText("在此处选择加入事件处理子程序")
        # 用 activated 而非 currentIndexChanged：单事件组件（按钮）只有一项，
        # 用户点选当前项同样应当创建或跳转；程序化刷新不会触发 activated。
        event_combo.activated[int].connect(self._on_event_selected)
        self._fit_field_width(event_combo)
        self._configure_combo(event_combo, embedded=False)
        event_combo.setEnabled(False)
        self.event_binding = event_combo
        self._main_layout.addWidget(event_combo)

        self._set_visible_dynamic_rows(set())
        self.apply_editor_settings(EditorSettings.defaults())

    def _add_component_check(self, field: str, label: str) -> None:
        check = _BoolPropertyCombo()
        check.toggled.connect(partial(self._commit_property, field))
        self._component_checks[field] = check
        self._add_dynamic_row(f"component:{field}", label, check)

    @staticmethod
    def _spin(minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return spin

    def _icon_toggle_button(self, icon_name: str, tooltip: str) -> QToolButton:
        """创建仅显示图标的属性切换按钮。"""
        button = QToolButton()
        button.setCheckable(True)
        button.setAutoRaise(False)
        button.setIcon(self._icons.icon(icon_name))
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setFixedSize(28, 26)
        return button

    def show_node(self, program: Program, kind: str, node_id: str) -> str:
        """载入属性目标并返回属性面板标题。"""
        form, component = self._resolve_node(program, kind, node_id)
        self.selection = (kind, node_id)
        self._program = program
        self._form = form
        self._component = component
        self._updating = True
        self._refresh_target_selector(form)
        try:
            if component is None:
                self._dynamic_rows["core:text"][0].setText("标题")
                self._place_dynamic_row("core:text", "基本")
                self.name_edit.setText(form.name)
                self.text_edit.setText(form.title)
                values = (0, 0, form.width, form.height)
                self.width_spin.setMinimum(form.MIN_WIDTH)
                self.height_spin.setMinimum(form.MIN_HEIGHT)
                title = "Win32 窗体" if program.metadata.get("ui_framework") == "win32" else "DUI 窗体"
            else:
                definition = component_definition(component.kind)
                self._dynamic_rows["core:text"][0].setText(
                    definition.property_display_name("text")
                )
                self._place_dynamic_row(
                    "core:text",
                    self._interface_group(definition.property_interface("text"), "基本"),
                )
                self.name_edit.setText(component.name)
                self.text_edit.setText(component.text)
                x, y = self._component_parent_origin()
                values = (component.x - x, component.y - y, component.width, component.height)
                self.width_spin.setMinimum(8)
                self.height_spin.setMinimum(8)
                title = "窗体组件"
            for spin, value in zip(
                (self.x_spin, self.y_spin, self.width_spin, self.height_spin),
                values,
                strict=True,
            ):
                spin.setValue(value)
            self.x_spin.setEnabled(component is not None)
            self.y_spin.setEnabled(component is not None)
            self._refresh_dynamic_properties()
            self._draft_baseline = self._draft_fields()
            return title
        finally:
            self._updating = False

    def _draft_fields(self) -> dict[str, tuple[QWidget, str]]:
        controls: list[tuple[str, QWidget]] = [
            ("name", self.name_edit), ("text", self.text_edit),
            ("x", self.x_spin), ("y", self.y_spin),
            ("width", self.width_spin), ("height", self.height_spin),
            ("property:remark", self._component_remark_edit), ("property:tag", self._component_tag_edit),
            ("property:tab_order", self._tab_order_spin), ("property:items", self._items_edit),
            ("property:current_index", self._current_index_spin), ("property:image", self._image_edit),
            ("property:font_size", self._font_size_spin),
        ]
        controls.extend((f"property:{key}", widget) for (key, _), widget in self._custom_property_controls.items())
        fields = {}
        for field, widget in controls:
            if not widget.isEnabled() or not widget.isVisibleTo(self):
                continue
            if isinstance(widget, (QLineEdit, QSpinBox)):
                fields[field] = (widget, widget.text())
            elif isinstance(widget, QPlainTextEdit):
                fields[field] = (widget, widget.toPlainText())
        return fields

    def pending_properties(self) -> list[tuple[str, object, bool]]:
        """只读显示文本，避免读取草稿时触发失焦提交或数字纠正。"""
        if self.selection is None or self._updating:
            return []
        changes: list[tuple[str, object, bool]] = []
        for field, (widget, raw) in self._draft_fields().items():
            if self._draft_baseline.get(field) == (widget, raw):
                continue
            value: object = raw
            if isinstance(widget, QSpinBox) and widget.hasAcceptableInput():
                value = widget.valueFromText(raw)
                if field in {"x", "y"}:
                    value += self._component_parent_origin()[int(field == "y")]
            elif field == "property:items":
                value = raw.splitlines()
            changes.append((field, value, not isinstance(widget, QSpinBox) or isinstance(value, int)))
        return changes

    def _refresh_target_selector(self, form: WindowForm) -> None:
        """按易语言属性栏列出窗体与全部组件，并同步当前对象。"""
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem(f"{form.name} (窗体)", ("form", form.id))
        for component in form.components:
            definition = component_definition(component.kind)
            self.target.addItem(
                f"{component.name} ({definition.display_name})",
                ("form_component", component.id),
            )
        index = next((
            item_index
            for item_index in range(self.target.count())
            if tuple(self.target.itemData(item_index)) == self.selection
        ), 0)
        self.target.setCurrentIndex(index)
        self.target.blockSignals(False)

    def _on_target_selected(self, index: int) -> None:
        if self._updating or index < 0:
            return
        selection = self.target.itemData(index)
        if (
            isinstance(selection, (tuple, list))
            and len(selection) == 2
            and selection != self.selection
        ):
            self.target_selected.emit(str(selection[0]), str(selection[1]))

    def focus_name(self) -> None:
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _add_dynamic_row(
        self,
        key: str,
        label: str,
        widget: QWidget,
        group_name: str = "基本",
    ) -> None:
        label_widget = QLabel(label)
        label_widget.setMinimumWidth(0)
        label_widget.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        label_widget.setToolTip(label)
        self._fit_field_width(widget)
        if isinstance(widget, QComboBox):
            self._configure_combo(widget, embedded=True)
        group_name = group_name.strip() or "基本"
        row = self.property_table.rowCount()
        self.property_table.insertRow(row)
        for column in range(2):
            item = QTableWidgetItem()
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.property_table.setItem(row, column, item)
        self.property_table.setCellWidget(row, 0, label_widget)
        self.property_table.setCellWidget(row, 1, widget)
        self._dynamic_rows[key] = (label_widget, widget)
        self._dynamic_row_groups[key] = group_name
        self._row_indices[key] = row

    def _place_dynamic_row(self, key: str, group_name: str) -> None:
        """记录支持库分组；视觉布局保持易语言式连续双列表格。"""
        if key in self._dynamic_rows:
            self._dynamic_row_groups[key] = group_name.strip() or "基本"

    @staticmethod
    def _interface_group(interface: object | None, fallback: str) -> str:
        """旧支持库未声明分组时保留兼容显示。"""
        group_name = str(getattr(interface, "group_name", "") or "").strip()
        return group_name or fallback

    def _set_visible_dynamic_rows(self, visible_keys: set[str]) -> None:
        """按当前目标隐藏或显示表格行，不销毁属性编辑控件。"""
        for key, (label, widget) in self._dynamic_rows.items():
            hidden = key not in visible_keys
            label.setHidden(hidden)
            widget.setHidden(hidden)
            row = self._row_indices[key]
            self.property_table.setRowHidden(row, hidden)
            if not hidden:
                height = 68 if key == "component:items" else 28 if key in {
                    "component:font_styles", "component:alignment", "component:image",
                } else 23
                self.property_table.setRowHeight(row, height)
        self._update_row_colors()

    def _refresh_dynamic_properties(self) -> None:
        component = self._component
        program = self._program
        visible_rows: set[str] = {"core:name", "core:x", "core:y", "core:width", "core:height"}
        self._active_event_names.clear()
        self._event_display_names.clear()
        if self.event_binding is not None:
            self.event_binding.blockSignals(True)
            self.event_binding.clear()
            self.event_binding.setEnabled(False)
            self.event_binding.blockSignals(False)
        if component is None:
            if self._form is not None:
                visible_rows.add("core:text")
                for field, check in self._form_checks.items():
                    check.setChecked(bool(self._form.properties.get(field, True)))
                    visible_rows.add(f"form:{field}")
                self._fill_form_events(program)
            self._set_visible_dynamic_rows(visible_rows)
            return

        definition = component_definition(component.kind)
        declared_properties = set(definition.properties)
        properties = component.properties
        if "text" in declared_properties:
            self._dynamic_rows["core:text"][0].setText(definition.property_display_name("text"))
            visible_rows.add("core:text")
        for field, editor in (("remark", self._component_remark_edit), ("tag", self._component_tag_edit)):
            if field in declared_properties:
                editor.setText(str(properties.get(field, "")))
                visible_rows.add(f"component:{field}")
        for field in ("visible", "enabled", "disabled", "tab_stop"):
            if field == "enabled" and "disabled" in declared_properties:
                continue
            if field not in declared_properties:
                continue
            check = self._component_checks[field]
            self._dynamic_rows[f"component:{field}"][0].setText(
                definition.property_display_name(field)
            )
            self._place_dynamic_row(
                f"component:{field}",
                self._interface_group(definition.property_interface(field), "基本"),
            )
            value = properties.get(field, dict(definition.property_defaults).get(field, True))
            check.setChecked(not bool(properties.get("enabled", True)) if field == "disabled" and not definition.win32 else bool(value))
            visible_rows.add(f"component:{field}")
        if CURSOR_PROPERTY in declared_properties:
            self._sync_cursor_choice(properties.get(CURSOR_PROPERTY))
            visible_rows.add(f"component:{CURSOR_PROPERTY}")
        if "tab_order" in declared_properties:
            self._tab_order_spin.setValue(component_tab_order(properties.get("tab_order")))
            visible_rows.add("component:tab_order")
        if "alignment" in declared_properties:
            self._dynamic_rows["component:alignment"][0].setText(
                definition.property_display_name("alignment")
            )
            self._place_dynamic_row(
                "component:alignment",
                self._interface_group(definition.property_interface("alignment"), "基本"),
            )
            alignment = component_alignment(properties.get("alignment"))
            self._alignment_buttons.get(
                alignment,
                self._alignment_buttons["left"],
            ).setChecked(True)
            visible_rows.add("component:alignment")

        if "read_only" in declared_properties and "input_mode" not in declared_properties:
            self._dynamic_rows["component:read_only"][0].setText(
                definition.property_display_name("read_only")
            )
            self._place_dynamic_row(
                "component:read_only",
                self._interface_group(definition.property_interface("read_only"), "基本"),
            )
            check = self._component_checks["read_only"]
            check.setChecked(bool(properties.get("read_only", False)))
            visible_rows.add("component:read_only")
        if "password" in declared_properties and "input_mode" not in declared_properties:
            self._dynamic_rows["component:password"][0].setText(
                definition.property_display_name("password")
            )
            self._place_dynamic_row(
                "component:password",
                self._interface_group(definition.property_interface("password"), "基本"),
            )
            check = self._component_checks["password"]
            check.setChecked(bool(properties.get("password", False)))
            visible_rows.add("component:password")
        if "checked" in declared_properties:
            self._dynamic_rows["component:checked"][0].setText(
                definition.property_display_name("checked")
            )
            self._place_dynamic_row(
                "component:checked",
                self._interface_group(definition.property_interface("checked"), "基本"),
            )
            check = self._component_checks["checked"]
            check.setChecked(bool(properties.get("checked", False)))
            visible_rows.add("component:checked")
        if "items" in declared_properties:
            self._dynamic_rows["component:items"][0].setText(
                definition.property_display_name("items")
            )
            self._place_dynamic_row(
                "component:items",
                self._interface_group(definition.property_interface("items"), "基本"),
            )
            self._items_edit.setPlainText(
                "\n".join(str(item) for item in properties.get("items", []) if item is not None)
            )
            visible_rows.add("component:items")
        if "current_index" in declared_properties and not (component.kind == "listbox" and properties.get("multi_select")):
            self._dynamic_rows["component:current_index"][0].setText(
                definition.property_display_name("current_index")
            )
            self._place_dynamic_row(
                "component:current_index",
                self._interface_group(definition.property_interface("current_index"), "基本"),
            )
            self._current_index_spin.setValue(int(properties.get("current_index", -1)))
            visible_rows.add("component:current_index")
        if "image" in declared_properties:
            self._dynamic_rows["component:image"][0].setText(
                definition.property_display_name("image")
            )
            self._place_dynamic_row(
                "component:image",
                self._interface_group(definition.property_interface("image"), "基本"),
            )
            self._image_edit.setText(str(properties.get("image", "")))
            visible_rows.add("component:image")
        if "font_family" in declared_properties:
            self._dynamic_rows["component:font_family"][0].setText(
                definition.property_display_name("font_family")
            )
            self._place_dynamic_row(
                "component:font_family",
                self._interface_group(definition.property_interface("font_family"), "基本"),
            )
            self._font_family_combo.setCurrentFont(
                QFont(str(properties.get("font_family", "Microsoft YaHei UI")))
            )
            visible_rows.add("component:font_family")
        if "font_size" in declared_properties:
            self._dynamic_rows["component:font_size"][0].setText(
                definition.property_display_name("font_size")
            )
            self._place_dynamic_row(
                "component:font_size",
                self._interface_group(definition.property_interface("font_size"), "基本"),
            )
            self._font_size_spin.setValue(int(properties.get("font_size", 9)))
            visible_rows.add("component:font_size")
        style_fields = tuple(
            field
            for field in ("font_bold", "font_italic", "font_underline", "font_strike_out")
            if field in declared_properties
        )
        if style_fields:
            style_interface = definition.property_interface(style_fields[0])
            self._place_dynamic_row(
                "component:font_styles",
                self._interface_group(style_interface, "基本"),
            )
            for field in ("font_bold", "font_italic", "font_underline", "font_strike_out"):
                button = self._component_checks[field]
                button.setVisible(field in style_fields)
                if field in style_fields:
                    button.setChecked(bool(properties.get(field, False)))
                    button.setToolTip(definition.property_display_name(field))
                    button.setAccessibleName(definition.property_display_name(field))
            visible_rows.add("component:font_styles")
        for field, button, fallback in (
            ("text_color", self._text_color_button, "#202124"),
            ("background_color", self._background_color_button, "#ffffff"),
        ):
            if field not in declared_properties:
                continue
            self._dynamic_rows[f"component:{field}"][0].setText(
                definition.property_display_name(field)
            )
            self._place_dynamic_row(
                f"component:{field}",
                self._interface_group(definition.property_interface(field), "基本"),
            )
            button.set_color(component_color_text(properties.get(field, fallback)))
            visible_rows.add(f"component:{field}")

        for property_name in definition.properties:
            if property_name in COMPONENT_GEOMETRY_PROPERTIES or property_name in {
                CURSOR_PROPERTY, "name", "remark", "tag", "tab_stop", "tab_order",
                "text", "visible", "enabled", "disabled", "read_only", "password", "checked",
                "alignment", "items", "current_index", "image", "font_family", "font_size",
                "font_bold", "font_italic", "font_underline", "font_strike_out", "text_color", "background_color",
            }:
                continue
            interface = definition.property_interface(property_name)
            if interface is not None and interface.runtime_only:
                continue
            if property_name == "font" and interface is not None and interface.type_name == FONT_TYPE_NAME:
                continue
            type_name = interface.type_name if interface is not None else ""
            options = _PROPERTY_OPTIONS.get(property_name, ()) if (
                type_name == "整数型" and (component.kind in RANGE_COMPONENT_KINDS
                    or component.kind in {"spin", "shape", "calendar", "edit"})
            ) else ()
            color_picker = (component.kind == "color_picker" and property_name == "color") or property_name in COMPONENT_COLORREF_PROPERTIES.get(component.kind, ())
            editor_kind = (
                "选项" if options else "多行文本" if property_name == "rows"
                else "COLORREF" if color_picker else type_name
            )
            control_key = property_name, editor_kind
            if component.kind == "slider" and property_name in {"selection_start", "selection_length"}:
                control_key = property_name, "滑块条整数型"
                row_key = f"custom_property:{property_name}:滑块条整数型"
            row_key = f"custom_property:{property_name}:{editor_kind}"
            control = self._custom_property_controls.get(control_key)
            if control is None:
                if options:
                    selector = QComboBox()
                    selector.addItems(list(options))
                    selector.activated[int].connect(partial(self._commit_selected_property, property_name))
                    control = selector
                elif editor_kind == "多行文本":
                    lines = _MultilinePropertyEdit()
                    lines.setMaximumHeight(96)
                    lines.setPlaceholderText("每行一条记录，列之间用 | 分隔")
                    lines.editing_finished.connect(
                        lambda field=property_name, widget=lines: self._emit_change(
                            "property:" + field, widget.toPlainText()
                        )
                    )
                    control = lines
                elif color_picker:
                    color_control = _ColorPropertyButton()
                    color_control.color_changed.connect(partial(self._commit_colorref_property, property_name))
                    control = color_control
                elif type_name == "颜色型":
                    color_control = _ColorPropertyButton()
                    color_control.color_changed.connect(
                        partial(self._commit_color_property, property_name)
                    )
                    control = color_control
                elif type_name == "字体型":
                    font_control = LimitedFontComboBox()
                    font_control.currentFontChanged.connect(
                        partial(self._commit_custom_font_property, property_name)
                    )
                    control = font_control
                elif type_name == "整数型":
                    minimum = 1 if property_name == "tick_frequency" else -2147483648
                    if property_name == "selection_length":
                        minimum = 0 if component.kind == "slider" else -1
                    elif property_name == "selection_start" and component.kind != "slider":
                        minimum = -1
                    spin = self._spin(20, 1000) if property_name == "scale" and component.kind == "grid" else self._spin(minimum, 2147483647)
                    if property_name in {"spin_minimum", "spin_maximum"}:
                        spin.setRange(-32767, 32767)
                    spin.editingFinished.connect(partial(self._commit_number_property, property_name, spin))
                    control = spin
                elif type_name == "逻辑型":
                    toggle = _BoolPropertyCombo()
                    toggle.toggled.connect(partial(self._commit_property, property_name))
                    control = toggle
                else:
                    text_control = QLineEdit()
                    text_control.editingFinished.connect(
                        partial(self._commit_custom_property, property_name, text_control)
                    )
                    control = text_control
                self._custom_property_controls[control_key] = control
                self._add_dynamic_row(
                    row_key,
                    definition.property_display_name(property_name),
                    control,
                    self._interface_group(interface, "基本"),
                )
            self._place_dynamic_row(
                row_key,
                self._interface_group(interface, "基本"),
            )
            self._dynamic_rows[row_key][0].setText(
                definition.property_display_name(property_name)
            )
            if isinstance(control, _ColorPropertyButton):
                default_color = properties.get("background_color", "#ffffff") if (
                    component.kind == "shape" and property_name == "fill_color"
                ) else "#000000"
                value = properties.get(property_name, default_color)
                if color_picker and isinstance(value, int):
                    if value == -16777216:
                        value = "transparent"
                    else:
                        value = f"#{value & 255:02x}{value >> 8 & 255:02x}{value >> 16 & 255:02x}"
                control.set_color(value)
            elif isinstance(control, QFontComboBox):
                control.setCurrentFont(QFont(str(properties.get(property_name, "Segoe UI"))))
            elif isinstance(control, QSpinBox):
                try:
                    value = int(properties.get(property_name, 0))
                except (TypeError, ValueError, OverflowError):
                    value = 0
                control.setValue(max(control.minimum(), min(control.maximum(), value)))
            elif isinstance(control, _BoolPropertyCombo):
                control.setChecked(bool(properties.get(property_name, False)))
            elif isinstance(control, QComboBox):
                legacy_mode = 1 if properties.get("read_only") else 2 if properties.get("password") else 0
                value = properties.get(property_name, legacy_mode if property_name == "input_mode" else 0)
                try:
                    index = max(0, min(control.count() - 1, int(value)))
                except (TypeError, ValueError, OverflowError):
                    index = 0
                control.setCurrentIndex(index)
            elif isinstance(control, _MultilinePropertyEdit):
                control.setPlainText(str(properties.get(property_name, "") or ""))
            elif isinstance(control, QLineEdit):
                control.setText(str(properties.get(property_name, "")))
            visible_rows.add(row_key)
        self._active_event_names.extend(definition.events)
        for event_name in definition.events:
            self._event_display_names[event_name] = event_display_name(event_name)
        if self._active_event_names:
            self._sync_event_combo(program, component.events)
        self._set_visible_dynamic_rows(visible_rows)

    def _fill_form_events(self, program: Program | None) -> None:
        """窗体选中时按官方表列出全部窗口事件，无绑定时同样显示。"""
        form = self._form
        if form is None:
            return
        for event_key in form_event_keys():
            self._active_event_names.append(event_key)
            self._event_display_names[event_key] = form_event_display_name(event_key)
        self._sync_event_combo(program, form.events)

    def _sync_event_combo(self, program: Program | None, events: dict[str, str]) -> None:
        """重建事件下拉；已绑定的事件项加勾并显示处理函数名。"""
        combo = self.event_binding
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        for event_name in self._active_event_names:
            label = self._event_display_names.get(event_name) or event_name
            target = str(events.get(event_name, "")).strip()
            routine = program.find_subroutine(target) if program is not None and target else None
            if routine is None:
                # 未绑定的项用全角空格占位，让勾选列对齐。
                combo.addItem(f"　{label}", event_name)
            else:
                combo.addItem(f"✔ {label}（{routine[1].name}）", event_name)
        combo.setEnabled(True)
        combo.setCurrentIndex(-1)
        combo.blockSignals(False)

    @staticmethod
    def _resolve_node(
        program: Program,
        kind: str,
        node_id: str,
    ) -> tuple[WindowForm, WindowComponent | None]:
        if kind == "form":
            form = program.find_form(node_id)
            if form is not None:
                return form, None
        elif kind == "form_component":
            for form in program.forms:
                component = form.find_component(node_id)
                if component is not None:
                    return form, component
        raise KeyError(f"找不到窗体属性对象：{node_id}")

    def _emit_change(self, field: str, value: object) -> None:
        if self._updating or self.selection is None:
            return
        kind, node_id = self.selection
        self.property_changed.emit(kind, node_id, field, value)

    def _commit_text(self, field: str, editor: QLineEdit) -> None:
        self._emit_change(field, editor.text())

    def _commit_number(self, field: str, spin: QSpinBox) -> None:
        value = spin.value()
        if field in {"x", "y"}:
            value += self._component_parent_origin()[int(field == "y")]
        self._emit_change(field, value)

    def _component_parent_origin(self) -> tuple[int, int]:
        if self._form is None or self._component is None or not self._component.parent_id:
            return 0, 0
        parent = self._form.find_component(self._component.parent_id)
        return (parent.x, parent.y) if parent is not None and parent.kind in CONTAINER_COMPONENT_KINDS else (0, 0)

    def _commit_property(self, field: str, value: bool) -> None:
        definition = component_definition(self._component.kind) if self._component else None
        if field == "disabled" and not (definition and definition.win32):
            field, value = "enabled", not value
        self._emit_change(f"property:{field}", value)

    def _commit_alignment(self, alignment: str, checked: bool) -> None:
        if checked:
            component = self._component
            definition = component_definition(component.kind) if component is not None else None
            interface = definition.property_interface("alignment") if definition is not None else None
            value = ("left", "center", "right").index(alignment) if interface and interface.type_name == "整数型" else alignment
            self._emit_change("property:alignment", value)

    def _commit_items(self) -> None:
        self._emit_change("property:items", self._items_edit.toPlainText().splitlines())

    def _commit_colorref_property(self, field: str, value: str) -> None:
        color = QColor(value)
        if color.isValid():
            result = -16777216 if color.alpha() == 0 else color.red() | (color.green() << 8) | (color.blue() << 16)
            self._emit_change(f"property:{field}", result)

    def _commit_number_property(self, field: str, spin: QSpinBox) -> None:
        self._emit_change(f"property:{field}", spin.value())

    def _commit_selected_property(self, field: str, index: int) -> None:
        self._emit_change(f"property:{field}", index)

    def _commit_line_property(self, field: str, editor: QLineEdit) -> None:
        self._emit_change(f"property:{field}", editor.text())

    def _clear_image_property(self) -> None:
        """清空图片框的图片属性，设计器预览立刻回到占位文本。"""
        if self._updating:
            return
        self._image_edit.clear()
        self._commit_line_property("image", self._image_edit)

    def _sync_cursor_choice(self, value: object) -> None:
        index = system_cursor_index(decode_cursor_data(value))
        self._cursor_combo.setCurrentIndex(CUSTOM_CURSOR_INDEX if index is None else index)

    def _change_cursor_property(self, index: int) -> None:
        if self._updating or self._component is None:
            return
        if index != CUSTOM_CURSOR_INDEX:
            self._emit_change(f"property:{CURSOR_PROPERTY}", encode_system_cursor(index))
            return
        data = self._pick_cursor_property()
        if data is None:
            self._sync_cursor_choice(self._component.properties.get(CURSOR_PROPERTY))
            return
        self._emit_change(f"property:{CURSOR_PROPERTY}", base64.b64encode(data).decode("ascii"))

    def _pick_cursor_property(self) -> bytes | None:
        path, _ = QFileDialog.getOpenFileName(self, "选择鼠标指针", "", "光标资源 (*.cur *.ico *.bin)")
        if not path:
            return None
        try:
            data = Path(path).read_bytes()
        except OSError as error:
            QMessageBox.warning(self, "无法读取鼠标指针", str(error))
            return None
        image = cursor_preview_image(data)
        if image is None or not QPixmap().loadFromData(image[0]):
            QMessageBox.warning(self, "无效的鼠标指针", "无法读取此文件中的光标图片和热点。")
            return None
        return data

    def _commit_font_family(self, font: QFont) -> None:
        """提交支持库字体名称，项目中继续保存稳定字符串。"""
        self._emit_change("property:font_family", font.family())

    def _commit_color_property(self, field: str, value: str) -> None:
        """提交颜色选择器产生的标准十六进制颜色。"""
        if self._component is not None and (
            (self._component.kind == "grid" and field == "background_color")
            or (self._component.kind == "edit" and field == "text_color")
        ):
            self._commit_colorref_property(field, value)
            return
        self._emit_change(f"property:{field}", value)

    def _commit_custom_font_property(self, field: str, font: QFont) -> None:
        """提交第三方支持库声明的字体型属性。"""
        self._emit_change(f"property:{field}", font.family())

    def _commit_custom_property(self, field: str, editor: QLineEdit) -> None:
        """提交支持库声明的扩展属性，保持属性值为可序列化文本。"""
        self._emit_change(f"property:{field}", editor.text())

    def _on_event_selected(self, index: int) -> None:
        """下拉选中事件后创建未绑定函数，或定位已经绑定的函数（组件或窗体）。"""
        combo = self.event_binding
        if self._updating or self.selection is None or combo is None or index < 0:
            return
        event_name = combo.itemData(index)
        if not isinstance(event_name, str) or not event_name:
            return
        node_id = self.selection[1]
        self.event_handler_requested.emit(node_id, event_name)
