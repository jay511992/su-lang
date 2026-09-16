from __future__ import annotations

from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QLabel, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from model.ast import Program
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm


class FormPropertyEditor(QWidget):
    """在通用属性面板中编辑窗体和组件属性。"""

    property_changed = Signal(str, str, str, object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.selection: tuple[str, str] | None = None
        self._updating = False
        self._program: Program | None = None
        self._component: WindowComponent | None = None

        self.target = QLabel()
        self.target.setObjectName("PanelHint")
        self.name_edit = QLineEdit()
        self.text_edit = QLineEdit()
        self.x_spin = self._spin(0, 10000)
        self.y_spin = self._spin(0, 10000)
        self.width_spin = self._spin(8, 10000)
        self.height_spin = self._spin(8, 10000)
        self.event_combo = QComboBox()

        form_layout = QFormLayout()
        form_layout.setContentsMargins(0, 0, 0, 0)
        form_layout.addRow("名称", self.name_edit)
        form_layout.addRow("标题/文本", self.text_edit)
        form_layout.addRow("左", self.x_spin)
        form_layout.addRow("顶", self.y_spin)
        form_layout.addRow("宽", self.width_spin)
        form_layout.addRow("高", self.height_spin)
        form_layout.addRow("默认事件", self.event_combo)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.target)
        layout.addLayout(form_layout)
        layout.addStretch(1)

        self.name_edit.editingFinished.connect(partial(self._commit_text, "name", self.name_edit))
        self.text_edit.editingFinished.connect(partial(self._commit_text, "text", self.text_edit))
        for field, spin in (
            ("x", self.x_spin),
            ("y", self.y_spin),
            ("width", self.width_spin),
            ("height", self.height_spin),
        ):
            spin.editingFinished.connect(partial(self._commit_number, field, spin))
        self.event_combo.currentIndexChanged.connect(self._commit_event)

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
        self._component = component
        self._updating = True
        try:
            if component is None:
                self.target.setText("窗体")
                self.name_edit.setText(form.name)
                self.text_edit.setText(form.title)
                values = (0, 0, form.width, form.height)
                self.width_spin.setMinimum(form.MIN_WIDTH)
                self.height_spin.setMinimum(form.MIN_HEIGHT)
                title = "MFC 窗体"
            else:
                definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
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
            self._refresh_event_targets()
            return title
        finally:
            self._updating = False

    def focus_name(self) -> None:
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _refresh_event_targets(self) -> None:
        self.event_combo.clear()
        self.event_combo.addItem("未绑定", "")
        component = self._component
        program = self._program
        if component is None or program is None:
            self.event_combo.setEnabled(False)
            return
        definition = COMPONENT_DEFINITION_BY_KEY[component.kind]
        if not definition.events:
            self.event_combo.setEnabled(False)
            return
        for assembly in program.assemblies:
            for subroutine in assembly.subroutines:
                self.event_combo.addItem(f"{assembly.name}.{subroutine.name}", subroutine.id)
        target = component.events.get(definition.events[0], "")
        self.event_combo.setCurrentIndex(max(0, self.event_combo.findData(target)))
        self.event_combo.setEnabled(True)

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

    def _commit_event(self, _index: int) -> None:
        self._emit_change("default_event", str(self.event_combo.currentData() or ""))
