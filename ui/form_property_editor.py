from __future__ import annotations

from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFont, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFontComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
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
from model.component_events import event_display_name
from model.e_language_colors import e_language_property_grid_colors
from model.editor_settings import EditorSettings
from model.form_events import form_event_display_name, form_event_keys
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm
from ui.font_controls import LimitedFontComboBox
from ui.icons import SolutionIcons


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
        self.x_spin = self._spin(0, 10000)
        self.y_spin = self._spin(0, 10000)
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
        self._add_dynamic_row("core:x", "左边", self.x_spin)
        self._add_dynamic_row("core:y", "顶边", self.y_spin)
        self._add_dynamic_row("core:width", "宽度", self.width_spin)
        self._add_dynamic_row("core:height", "高度", self.height_spin)
        self._add_dynamic_row("core:text", "标题", self.text_edit)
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
        self._form_checks: dict[str, _BoolPropertyCombo] = {}
        for field, label in (
            ("resizable", "允许调整大小"),
            ("minimize_button", "最小化按钮"),
            ("maximize_button", "最大化按钮"),
            ("start_centered", "启动时居中"),
        ):
            check = _BoolPropertyCombo()
            check.toggled.connect(partial(self._commit_property, field))
            self._form_checks[field] = check
            self._add_dynamic_row(f"form:{field}", label, check)

        self._component_checks: dict[str, _BoolPropertyCombo | QToolButton] = {}
        for field, label in (
            ("visible", "可见"),
            ("enabled", "启用"),
            ("read_only", "只读"),
            ("password", "密码输入"),
            ("checked", "默认选中"),
        ):
            check = _BoolPropertyCombo()
            check.toggled.connect(partial(self._commit_property, field))
            self._component_checks[field] = check
            self._add_dynamic_row(f"component:{field}", label, check, "基本")

        self._font_style_host = QWidget()
        self._font_style_layout = QHBoxLayout(self._font_style_host)
        self._font_style_layout.setContentsMargins(0, 0, 0, 0)
        self._font_style_layout.setSpacing(3)
        for field, tooltip, icon_name in (
            ("font_bold", "加粗", "font_bold"),
            ("font_italic", "斜体", "font_italic"),
            ("font_underline", "下划线", "font_underline"),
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

        self._font_size_spin = self._spin(6, 72)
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
        self._custom_property_controls: dict[str, QWidget] = {}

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
                title = "DUI 窗体"
            else:
                definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
                self._dynamic_rows["core:text"][0].setText(
                    definition.property_display_name("text")
                )
                self._place_dynamic_row(
                    "core:text",
                    self._interface_group(definition.property_interface("text"), "基本"),
                )
                self.name_edit.setText(component.name)
                self.text_edit.setText(component.text)
                values = (component.x, component.y, component.width, component.height)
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
            return title
        finally:
            self._updating = False

    def _refresh_target_selector(self, form: WindowForm) -> None:
        """按易语言属性栏列出窗体与全部组件，并同步当前对象。"""
        self.target.blockSignals(True)
        self.target.clear()
        self.target.addItem(f"{form.name} (窗体)", ("form", form.id))
        for component in form.components:
            definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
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

        definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
        declared_properties = set(definition.properties)
        properties = component.properties
        if "text" in declared_properties:
            visible_rows.add("core:text")
        for field in ("visible", "enabled"):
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
            check.setChecked(bool(properties.get(field, True)))
            visible_rows.add(f"component:{field}")
        if "alignment" in declared_properties:
            self._dynamic_rows["component:alignment"][0].setText(
                definition.property_display_name("alignment")
            )
            self._place_dynamic_row(
                "component:alignment",
                self._interface_group(definition.property_interface("alignment"), "基本"),
            )
            alignment = str(properties.get("alignment", "left"))
            self._alignment_buttons.get(
                alignment,
                self._alignment_buttons["left"],
            ).setChecked(True)
            visible_rows.add("component:alignment")

        if "read_only" in declared_properties:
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
        if "password" in declared_properties:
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
        if "current_index" in declared_properties:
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
            for field in ("font_bold", "font_italic", "font_underline")
            if field in declared_properties
        )
        if style_fields:
            style_interface = definition.property_interface(style_fields[0])
            self._place_dynamic_row(
                "component:font_styles",
                self._interface_group(style_interface, "基本"),
            )
            for field in ("font_bold", "font_italic", "font_underline"):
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
            button.set_color(properties.get(field, fallback))
            visible_rows.add(f"component:{field}")

        for property_name in definition.properties:
            if property_name in {
                "text", "visible", "enabled", "read_only", "password", "checked",
                "alignment", "items", "current_index", "image", "font_family", "font_size",
                "font_bold", "font_italic", "font_underline", "text_color", "background_color",
            }:
                continue
            control = self._custom_property_controls.get(property_name)
            if control is None:
                interface = definition.property_interface(property_name)
                if interface is not None and interface.type_name == "颜色型":
                    color_control = _ColorPropertyButton()
                    color_control.color_changed.connect(
                        partial(self._commit_color_property, property_name)
                    )
                    control = color_control
                elif interface is not None and interface.type_name == "字体型":
                    font_control = LimitedFontComboBox()
                    font_control.currentFontChanged.connect(
                        partial(self._commit_custom_font_property, property_name)
                    )
                    control = font_control
                else:
                    text_control = QLineEdit()
                    text_control.editingFinished.connect(
                        partial(self._commit_custom_property, property_name, text_control)
                    )
                    control = text_control
                self._custom_property_controls[property_name] = control
                self._add_dynamic_row(
                    f"custom_property:{property_name}",
                    definition.property_display_name(property_name),
                    control,
                    self._interface_group(interface, "基本"),
                )
            interface = definition.property_interface(property_name)
            self._place_dynamic_row(
                f"custom_property:{property_name}",
                self._interface_group(interface, "基本"),
            )
            self._dynamic_rows[f"custom_property:{property_name}"][0].setText(
                definition.property_display_name(property_name)
            )
            if isinstance(control, _ColorPropertyButton):
                control.set_color(properties.get(property_name, "#000000"))
            elif isinstance(control, QFontComboBox):
                control.setCurrentFont(QFont(str(properties.get(property_name, "Segoe UI"))))
            elif isinstance(control, QLineEdit):
                control.setText(str(properties.get(property_name, "")))
            visible_rows.add(f"custom_property:{property_name}")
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
        self._emit_change(field, spin.value())

    def _commit_property(self, field: str, value: bool) -> None:
        self._emit_change(f"property:{field}", value)

    def _commit_alignment(self, alignment: str, checked: bool) -> None:
        if checked:
            self._emit_change("property:alignment", alignment)

    def _commit_items(self) -> None:
        self._emit_change("property:items", self._items_edit.toPlainText().splitlines())

    def _commit_number_property(self, field: str, spin: QSpinBox) -> None:
        self._emit_change(f"property:{field}", spin.value())

    def _commit_line_property(self, field: str, editor: QLineEdit) -> None:
        self._emit_change(f"property:{field}", editor.text())

    def _clear_image_property(self) -> None:
        """清空图片框的图片属性，设计器预览立刻回到占位文本。"""
        if self._updating:
            return
        self._image_edit.clear()
        self._commit_line_property("image", self._image_edit)

    def _commit_font_family(self, font: QFont) -> None:
        """提交支持库字体名称，项目中继续保存稳定字符串。"""
        self._emit_change("property:font_family", font.family())

    def _commit_color_property(self, field: str, value: str) -> None:
        """提交颜色选择器产生的标准十六进制颜色。"""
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
