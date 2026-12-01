from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFocusEvent, QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFontComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from model.ast import Program
from model.component_events import event_display_name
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


class FormPropertyEditor(QWidget):
    """在通用属性面板中编辑窗体和组件属性。"""

    property_changed = Signal(str, str, str, object)
    event_handler_requested = Signal(str, str)
    image_pick_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.selection: tuple[str, str] | None = None
        self._updating = False
        self._program: Program | None = None
        self._form: WindowForm | None = None
        self._component: WindowComponent | None = None
        self._dynamic_rows: dict[str, tuple[QLabel, QWidget]] = {}
        self._dynamic_row_groups: dict[str, str] = {}
        self._group_boxes: dict[str, QGroupBox] = {}
        self._group_layouts: dict[str, QFormLayout] = {}
        self._active_event_names: list[str] = []
        self._event_display_names: dict[str, str] = {}
        self._icons = SolutionIcons()

        self.target = QLabel()
        self.target.setObjectName("PanelHint")
        self.name_edit = QLineEdit()
        self.text_edit = QLineEdit()
        self.x_spin = self._spin(0, 10000)
        self.y_spin = self._spin(0, 10000)
        self.width_spin = self._spin(8, 10000)
        self.height_spin = self._spin(8, 10000)
        self.event_binding: QComboBox | None = None
        for widget in (
            self.name_edit,
            self.text_edit,
            self.x_spin,
            self.y_spin,
            self.width_spin,
            self.height_spin,
        ):
            self._fit_field_width(widget)

        self.form_layout = QFormLayout()
        self._configure_form_layout(self.form_layout)
        self.form_layout.addRow("名称", self.name_edit)

        # 坐标与尺寸按“左、顶 | 宽、高”分为两列，窄面板也能同步收缩。
        self.position_layout = QGridLayout()
        self.position_layout.setContentsMargins(0, 0, 0, 0)
        self.position_layout.setHorizontalSpacing(6)
        self.position_layout.setVerticalSpacing(4)
        for row, (first_label, first_field, second_label, second_field) in enumerate((
            ("左", self.x_spin, "宽", self.width_spin),
            ("顶", self.y_spin, "高", self.height_spin),
        )):
            self.position_layout.addWidget(QLabel(first_label), row, 0)
            self.position_layout.addWidget(first_field, row, 1)
            self.position_layout.addWidget(QLabel(second_label), row, 2)
            self.position_layout.addWidget(second_field, row, 3)
        self.position_layout.setColumnStretch(1, 1)
        self.position_layout.setColumnStretch(3, 1)

        self._scroll_content = QWidget()
        self._scroll_content.setMinimumWidth(0)
        self._scroll_content.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        content_layout = QVBoxLayout(self._scroll_content)
        content_layout.setContentsMargins(0, 0, 4, 0)
        content_layout.setSpacing(8)
        content_layout.addWidget(self.target)
        self._root_layout = content_layout
        content_layout.addStretch(1)

        basic_group = QGroupBox("基本", self._scroll_content)
        basic_group.setMinimumWidth(0)
        basic_layout = QVBoxLayout(basic_group)
        basic_layout.setContentsMargins(6, 8, 6, 6)
        basic_layout.setSpacing(6)
        basic_layout.addLayout(self.form_layout)
        basic_layout.addLayout(self.position_layout)
        basic_dynamic_layout = QFormLayout()
        self._configure_form_layout(basic_dynamic_layout)
        basic_layout.addLayout(basic_dynamic_layout)
        self._group_boxes["基本"] = basic_group
        self._group_layouts["基本"] = basic_dynamic_layout
        self._root_layout.insertWidget(self._root_layout.count() - 1, basic_group)
        for group_name in ("字体",):
            self._ensure_group(group_name)
        self._add_dynamic_row("core:text", "标题/文本", self.text_edit, "基本")

        self._scroll_area = QScrollArea(self)
        self._scroll_area.setObjectName("FormPropertyScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setWidget(self._scroll_content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 2)
        layout.addWidget(self._scroll_area)
        self._main_layout = layout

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
    def _configure_form_layout(layout: QFormLayout) -> None:
        """统一属性组布局，允许字段在窄面板中换行并收缩。"""
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(4)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    @staticmethod
    def _fit_field_width(widget: QWidget) -> None:
        """清除编辑控件的固有最小宽度，避免越过属性面板边界。"""
        widget.setMinimumWidth(0)
        policy = widget.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        widget.setSizePolicy(policy)

    def _ensure_group(self, group_name: str) -> QFormLayout:
        """按支持库声明创建属性组，固定组保持稳定顺序。"""
        group_name = group_name.strip() or "基本"
        existing = self._group_layouts.get(group_name)
        if existing is not None:
            return existing
        group = QGroupBox(group_name, self._scroll_content)
        group.setMinimumWidth(0)
        layout = QFormLayout(group)
        layout.setContentsMargins(6, 8, 6, 6)
        self._configure_form_layout(layout)
        self._group_boxes[group_name] = group
        self._group_layouts[group_name] = layout
        self._root_layout.insertWidget(self._root_layout.count() - 1, group)
        group.hide()
        return layout

    def _create_dynamic_controls(self) -> None:
        """一次性创建动态属性控件，刷新期间仅切换可见性和值。"""
        self._form_checks: dict[str, QCheckBox] = {}
        for field, label in (
            ("resizable", "允许调整大小"),
            ("minimize_button", "最小化按钮"),
            ("maximize_button", "最大化按钮"),
            ("start_centered", "启动时居中"),
        ):
            check = QCheckBox()
            check.toggled.connect(partial(self._commit_property, field))
            self._form_checks[field] = check
            self._add_dynamic_row(f"form:{field}", label, check)

        self._component_checks: dict[str, QCheckBox | QToolButton] = {}
        for field, label in (
            ("visible", "可见"),
            ("enabled", "启用"),
            ("read_only", "只读"),
            ("password", "密码输入"),
            ("checked", "默认选中"),
        ):
            check = QCheckBox()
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
        self._image_pick_button.setText("浏览…")
        self._image_pick_button.setToolTip("选择图片文件，自动复制到项目 resources 目录")
        self._image_pick_button.clicked.connect(self.image_pick_requested.emit)
        image_layout.addWidget(self._image_pick_button)
        self._image_clear_button = QToolButton()
        self._image_clear_button.setText("清除")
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
        # 用 activated 而非 currentIndexChanged：单事件组件（按钮）只有一项，
        # 用户点选当前项同样应当创建或跳转；程序化刷新不会触发 activated。
        event_combo.activated[int].connect(self._on_event_selected)
        self._fit_field_width(event_combo)
        event_combo.setEnabled(False)
        self.event_binding = event_combo
        self._main_layout.addWidget(event_combo)

        self._set_visible_dynamic_rows(set())

    @staticmethod
    def _spin(minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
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
        try:
            if component is None:
                self._dynamic_rows["core:text"][0].setText("标题/文本")
                self._place_dynamic_row("core:text", "基本")
                self.target.setText("窗体")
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
                self.target.setText(definition.display_name)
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
        self._fit_field_width(widget)
        group_name = group_name.strip() or "基本"
        self._ensure_group(group_name).addRow(label_widget, widget)
        self._dynamic_rows[key] = (label_widget, widget)
        self._dynamic_row_groups[key] = group_name

    def _place_dynamic_row(self, key: str, group_name: str) -> None:
        """将属性行移动到支持库声明的分组。"""
        group_name = group_name.strip() or "基本"
        current_group = self._dynamic_row_groups.get(key, "基本")
        if current_group == group_name:
            return
        row = self._dynamic_rows.get(key)
        old_layout = self._group_layouts.get(current_group)
        if row is None or old_layout is None:
            return
        label, widget = row
        old_layout.takeRow(widget)
        self._ensure_group(group_name).addRow(label, widget)
        self._dynamic_row_groups[key] = group_name

    @staticmethod
    def _interface_group(interface: object | None, fallback: str) -> str:
        """旧支持库未声明分组时保留兼容显示。"""
        group_name = str(getattr(interface, "group_name", "") or "").strip()
        return group_name or fallback

    def _set_visible_dynamic_rows(self, visible_keys: set[str]) -> None:
        """按当前目标显示控件池中的属性行，不销毁 Qt 对象。"""
        for key, (label, widget) in self._dynamic_rows.items():
            hidden = key not in visible_keys
            label.setHidden(hidden)
            widget.setHidden(hidden)
        for group_name, group in self._group_boxes.items():
            if group_name == "基本":
                group.show()
                continue
            group.setVisible(any(
                key in visible_keys and self._dynamic_row_groups.get(key) == group_name
                for key in self._dynamic_rows
            ))

    def _refresh_dynamic_properties(self) -> None:
        component = self._component
        program = self._program
        visible_rows: set[str] = set()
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
        previous = combo.currentData()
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
        index = combo.findData(previous) if previous else -1
        combo.setCurrentIndex(max(index, 0))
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
