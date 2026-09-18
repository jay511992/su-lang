from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from model.ast import Program
from model.component_events import event_display_name
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm


class _MultilinePropertyEdit(QPlainTextEdit):
    """在失去焦点时一次性提交多行属性，避免每次按键都产生历史事务。"""

    editing_finished = Signal()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        self.editing_finished.emit()


class _EventBindingCombo(QComboBox):
    """事件绑定下拉框，双击未绑定项时请求自动创建事件函数。"""

    double_clicked = Signal()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class FormPropertyEditor(QWidget):
    """在通用属性面板中编辑窗体和组件属性。"""

    property_changed = Signal(str, str, str, object)
    event_handler_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.selection: tuple[str, str] | None = None
        self._updating = False
        self._program: Program | None = None
        self._form: WindowForm | None = None
        self._component: WindowComponent | None = None
        self._dynamic_rows: dict[str, tuple[QLabel, QWidget]] = {}
        self._event_combos: dict[str, QComboBox] = {}
        self._active_event_names: list[str] = []

        self.target = QLabel()
        self.target.setObjectName("PanelHint")
        self.name_edit = QLineEdit()
        self.text_edit = QLineEdit()
        self.x_spin = self._spin(0, 10000)
        self.y_spin = self._spin(0, 10000)
        self.width_spin = self._spin(8, 10000)
        self.height_spin = self._spin(8, 10000)
        self.event_combo: QComboBox | None = None

        self.form_layout = QFormLayout()
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.addRow("名称", self.name_edit)
        self.form_layout.addRow("标题/文本", self.text_edit)
        self.form_layout.addRow("左", self.x_spin)
        self.form_layout.addRow("顶", self.y_spin)
        self.form_layout.addRow("宽", self.width_spin)
        self.form_layout.addRow("高", self.height_spin)

        self._scroll_content = QWidget()
        content_layout = QVBoxLayout(self._scroll_content)
        content_layout.setContentsMargins(0, 0, 4, 0)
        content_layout.setSpacing(8)
        content_layout.addWidget(self.target)
        content_layout.addLayout(self.form_layout)
        self._root_layout = content_layout
        self._dynamic_host = QWidget(self._scroll_content)
        self._dynamic_layout = QFormLayout(self._dynamic_host)
        self._dynamic_layout.setContentsMargins(0, 0, 0, 0)
        self._dynamic_layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        content_layout.addWidget(self._dynamic_host)
        content_layout.addStretch(1)

        self._scroll_area = QScrollArea(self)
        self._scroll_area.setObjectName("FormPropertyScrollArea")
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setWidget(self._scroll_content)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll_area)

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

        self._component_checks: dict[str, QCheckBox] = {}
        for field, label in (
            ("visible", "可见"),
            ("enabled", "启用"),
            ("tab_stop", "Tab 停留"),
            ("read_only", "只读"),
            ("password", "密码输入"),
            ("checked", "默认选中"),
        ):
            check = QCheckBox()
            check.toggled.connect(partial(self._commit_property, field))
            self._component_checks[field] = check
            self._add_dynamic_row(f"component:{field}", label, check)

        self._alignment_combo = QComboBox()
        self._alignment_combo.addItem("左对齐", "left")
        self._alignment_combo.addItem("居中", "center")
        self._alignment_combo.addItem("右对齐", "right")
        self._alignment_combo.currentIndexChanged.connect(self._commit_alignment)
        self._add_dynamic_row("component:alignment", "对齐", self._alignment_combo)

        self._items_edit = _MultilinePropertyEdit()
        self._items_edit.setObjectName("PropertyItemsEdit")
        self._items_edit.setPlaceholderText("每行一个选项")
        self._items_edit.setMaximumHeight(96)
        self._items_edit.editing_finished.connect(self._commit_items)
        self._add_dynamic_row("component:items", "选项", self._items_edit)

        self._current_index_spin = self._spin(-1, 10000)
        self._current_index_spin.editingFinished.connect(
            partial(self._commit_number_property, "current_index", self._current_index_spin)
        )
        self._add_dynamic_row("component:current_index", "当前索引", self._current_index_spin)

        self._image_edit = QLineEdit()
        self._image_edit.setPlaceholderText("图片路径，可留空")
        self._image_edit.editingFinished.connect(partial(self._commit_line_property, "image", self._image_edit))
        self._add_dynamic_row("component:image", "图片", self._image_edit)

        # 自定义组件的属性和方法通过清单动态创建，不把第三方 key 写死在属性面板。
        self._custom_property_controls: dict[str, QLineEdit] = {}
        self._custom_method_rows: dict[str, str] = {}

        event_count = max(len(definition.events) for definition in COMPONENT_DEFINITION_BY_KEY.values())
        self._event_controls: list[QComboBox] = []
        for event_index in range(event_count):
            combo = _EventBindingCombo()
            combo.currentIndexChanged.connect(partial(self._commit_event, event_index))
            combo.double_clicked.connect(partial(self._request_event_handler, event_index))
            self._event_controls.append(combo)
            self._add_dynamic_row(f"event:{event_index}", "事件", combo)

        self._set_visible_dynamic_rows(set())

    @staticmethod
    def _spin(minimum: int, maximum: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        return spin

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
                self.form_layout.setRowVisible(self.text_edit, True)
                text_label = self.form_layout.labelForField(self.text_edit)
                if isinstance(text_label, QLabel):
                    text_label.setText("标题/文本")
                self.target.setText("窗体")
                self.name_edit.setText(form.name)
                self.text_edit.setText(form.title)
                values = (0, 0, form.width, form.height)
                self.width_spin.setMinimum(form.MIN_WIDTH)
                self.height_spin.setMinimum(form.MIN_HEIGHT)
                title = "MFC 窗体"
            else:
                definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
                self.form_layout.setRowVisible(
                    self.text_edit,
                    "text" in definition.properties,
                )
                text_label = self.form_layout.labelForField(self.text_edit)
                if isinstance(text_label, QLabel):
                    text_label.setText(definition.property_display_name("text"))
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

    def _add_dynamic_row(self, key: str, label: str, widget: QWidget) -> None:
        label_widget = QLabel(label)
        self._dynamic_layout.addRow(label_widget, widget)
        self._dynamic_rows[key] = (label_widget, widget)

    def _set_visible_dynamic_rows(self, visible_keys: set[str]) -> None:
        """按当前目标显示控件池中的属性行，不销毁 Qt 对象。"""
        for key, (label, widget) in self._dynamic_rows.items():
            hidden = key not in visible_keys
            label.setHidden(hidden)
            widget.setHidden(hidden)

    def _refresh_dynamic_properties(self) -> None:
        component = self._component
        program = self._program
        visible_rows: set[str] = set()
        self._event_combos.clear()
        self._active_event_names.clear()
        self.event_combo = None
        if component is None:
            if self._form is not None:
                for field, check in self._form_checks.items():
                    check.setChecked(bool(self._form.properties.get(field, True)))
                    visible_rows.add(f"form:{field}")
            self._set_visible_dynamic_rows(visible_rows)
            return

        definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
        declared_properties = set(definition.properties)
        properties = component.properties
        for field in ("visible", "enabled", "tab_stop"):
            if field not in declared_properties:
                continue
            check = self._component_checks[field]
            self._dynamic_rows[f"component:{field}"][0].setText(
                definition.property_display_name(field)
            )
            check.setChecked(bool(properties.get(field, True)))
            visible_rows.add(f"component:{field}")
        if "alignment" in declared_properties:
            self._dynamic_rows["component:alignment"][0].setText(
                definition.property_display_name("alignment")
            )
            self._alignment_combo.setCurrentIndex(
                max(0, self._alignment_combo.findData(str(properties.get("alignment", "left"))))
            )
            visible_rows.add("component:alignment")

        if "read_only" in declared_properties:
            self._dynamic_rows["component:read_only"][0].setText(
                definition.property_display_name("read_only")
            )
            check = self._component_checks["read_only"]
            check.setChecked(bool(properties.get("read_only", False)))
            visible_rows.add("component:read_only")
        if "password" in declared_properties:
            self._dynamic_rows["component:password"][0].setText(
                definition.property_display_name("password")
            )
            check = self._component_checks["password"]
            check.setChecked(bool(properties.get("password", False)))
            visible_rows.add("component:password")
        if "checked" in declared_properties:
            self._dynamic_rows["component:checked"][0].setText(
                definition.property_display_name("checked")
            )
            check = self._component_checks["checked"]
            check.setChecked(bool(properties.get("checked", False)))
            visible_rows.add("component:checked")
        if "items" in declared_properties:
            self._dynamic_rows["component:items"][0].setText(
                definition.property_display_name("items")
            )
            self._items_edit.setPlainText(
                "\n".join(str(item) for item in properties.get("items", []) if item is not None)
            )
            visible_rows.add("component:items")
        if "current_index" in declared_properties:
            self._dynamic_rows["component:current_index"][0].setText(
                definition.property_display_name("current_index")
            )
            self._current_index_spin.setValue(int(properties.get("current_index", -1)))
            visible_rows.add("component:current_index")
        if "image" in declared_properties:
            self._dynamic_rows["component:image"][0].setText(
                definition.property_display_name("image")
            )
            self._image_edit.setText(str(properties.get("image", "")))
            visible_rows.add("component:image")

        for property_name in definition.properties:
            if property_name in {
                "text", "visible", "enabled", "tab_stop", "read_only", "password", "checked",
                "alignment", "items", "current_index", "image",
            }:
                continue
            control = self._custom_property_controls.get(property_name)
            if control is None:
                control = QLineEdit()
                control.editingFinished.connect(
                    partial(self._commit_custom_property, property_name, control)
                )
                self._custom_property_controls[property_name] = control
                self._add_dynamic_row(
                    f"custom_property:{property_name}",
                    definition.property_display_name(property_name),
                    control,
                )
            self._dynamic_rows[f"custom_property:{property_name}"][0].setText(
                definition.property_display_name(property_name)
            )
            control.setText(str(properties.get(property_name, "")))
            visible_rows.add(f"custom_property:{property_name}")
        for method_name in definition.methods:
            row_key = f"method:{method_name}"
            if method_name not in self._custom_method_rows:
                label = QLabel("可调用")
                label.setToolTip(
                    f"组件方法：{definition.method_display_name(method_name)}〔{method_name}〕"
                )
                self._custom_method_rows[method_name] = row_key
                self._add_dynamic_row(
                    row_key,
                    f"方法 · {definition.method_display_name(method_name)}",
                    label,
                )
            self._dynamic_rows[row_key][0].setText(
                f"方法 · {definition.method_display_name(method_name)}"
            )
            visible_rows.add(row_key)
        self._active_event_names.extend(definition.events)
        for event_index, event_name in enumerate(self._active_event_names):
            combo = self._event_controls[event_index]
            combo.clear()
            combo.addItem("未绑定", "")
            if program is not None:
                for assembly in program.assemblies:
                    for subroutine in assembly.subroutines:
                        combo.addItem(f"{assembly.name}.{subroutine.name}", subroutine.id)
            target = component.events.get(event_name, "")
            combo.setCurrentIndex(max(0, combo.findData(target)))
            self._event_combos[event_name] = combo
            event_label = event_display_name(event_name)
            self._dynamic_rows[f"event:{event_index}"][0].setText(f"事件 · {event_label}")
            visible_rows.add(f"event:{event_index}")
        if self._active_event_names:
            self.event_combo = self._event_controls[0]
        self._set_visible_dynamic_rows(visible_rows)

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

    def _commit_alignment(self, _index: int) -> None:
        self._emit_change("property:alignment", str(self._alignment_combo.currentData() or "left"))

    def _commit_items(self) -> None:
        self._emit_change("property:items", self._items_edit.toPlainText().splitlines())

    def _commit_number_property(self, field: str, spin: QSpinBox) -> None:
        self._emit_change(f"property:{field}", spin.value())

    def _commit_line_property(self, field: str, editor: QLineEdit) -> None:
        self._emit_change(f"property:{field}", editor.text())

    def _commit_custom_property(self, field: str, editor: QLineEdit) -> None:
        """提交支持库声明的扩展属性，保持属性值为可序列化文本。"""
        self._emit_change(f"property:{field}", editor.text())

    def _commit_event(self, event_index: int, _index: int) -> None:
        if event_index >= len(self._active_event_names):
            return
        event_name = self._active_event_names[event_index]
        combo = self._event_controls[event_index]
        self._emit_change(f"event:{event_name}", str(combo.currentData() or ""))

    def _request_event_handler(self, event_index: int) -> None:
        """双击未绑定事件时交给主窗口创建并绑定子程序。"""
        if self._component is None or event_index >= len(self._active_event_names):
            return
        event_name = self._active_event_names[event_index]
        combo = self._event_controls[event_index]
        if combo.currentData():
            return
        self.event_handler_requested.emit(self._component.id, event_name)
