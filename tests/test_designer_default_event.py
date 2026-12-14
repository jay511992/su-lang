"""设计器双击组件的默认事件回归。"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QWidget

from model.window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    WindowComponent,
    register_component_definition,
)
from ui.form_designer import DesignerItem


def test_double_click_button_requests_click_event(qtbot) -> None:
    """双击按钮应进入“被单击”，而不是创建“被双击”。"""
    original = COMPONENT_DEFINITION_BY_KEY["button"]
    definition = replace(original, events=("click", "double_click"))
    register_component_definition(definition, replace=True)
    try:
        parent = QWidget()
        qtbot.addWidget(parent)
        item = DesignerItem(WindowComponent(kind="button", name="按钮1"), parent)
        item.set_selected(True, active=True)
        requested: list[tuple[str, str]] = []
        item.event_requested.connect(lambda node_id, event: requested.append((node_id, event)))

        event = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(4, 4),
            QPointF(4, 4),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        item.mouseDoubleClickEvent(event)
    finally:
        register_component_definition(original, replace=True)

    assert requested == [(item.component_id, "click")]
