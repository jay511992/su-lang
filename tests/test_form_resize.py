"""窗体拖动缩放的回归用例。

设计区的窗体外框原来被 ``setFixedSize`` 钉死，只能通过属性面板的宽/高改尺寸。
这里锁定三件事：拖动换算后的客户区尺寸、缩小时组件被钳回客户区、松手只产生
一条撤销记录。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from model.project_templates import create_project
from model.window_form import WindowComponent, WindowForm
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.form_designer import FormDesignerPage, FormWindowFrame


def _editor() -> tuple[ProjectDocument, FormEditor]:
    document = ProjectDocument(create_project("window", "窗体缩放"))
    return document, FormEditor(document, document.program.forms[0].id)


def _mouse(kind: QEvent.Type, global_pos: QPointF, button: Qt.MouseButton) -> QMouseEvent:
    return QMouseEvent(
        kind,
        QPointF(4, 4),
        global_pos,
        button,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def test_resize_form_shrinks_and_clamps_components() -> None:
    _, editor = _editor()
    editor.form.components.append(
        WindowComponent(
            id="far", kind="label", name="贴边的标签", text="内容",
            x=900, y=600, width=200, height=120,
        )
    )
    assert editor.resize_form(320, 240)
    form = editor.form
    assert (form.width, form.height) == (320, 240)
    component = form.find_component("far")
    assert component is not None
    assert component.x <= 320 - component.width
    assert component.y <= 240 - component.height
    assert component.width <= 320
    assert component.height <= 240


def test_resize_form_respects_minimum_size() -> None:
    _, editor = _editor()
    assert editor.resize_form(100, 80)
    assert (editor.form.width, editor.form.height) == (
        WindowForm.MIN_WIDTH, WindowForm.MIN_HEIGHT,
    )


def test_frame_resize_size_follows_drag_direction() -> None:
    size = FormWindowFrame.resized_form_size
    assert size("rb", 800, 600, 40, 20) == (840, 620)
    assert size("lt", 800, 600, -40, -20) == (840, 620)
    assert size("r", 800, 600, -100, 0) == (700, 600)
    assert size("l", 800, 600, -100, 0) == (900, 600)
    assert size("t", 800, 600, 0, -200) == (800, 800)
    assert size("b", 800, 600, 0, -200) == (800, 400)


def test_frame_resize_size_clamps_to_window_minimum() -> None:
    size = FormWindowFrame.resized_form_size
    assert size("rb", 300, 200, -200, -150) == (WindowForm.MIN_WIDTH, WindowForm.MIN_HEIGHT)


def test_dragging_left_edge_keeps_right_edge_in_place(qtbot) -> None:
    """左边框拖动时右边缘必须固定，否则窗体会被画板居中重排成半速跟随。"""
    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.resize(1200, 800)
    page.show()
    qtbot.wait(30)
    frame = page.window_frame
    start_width = editor.form.width
    start_right = frame.x() + frame.width()

    grip = frame._resize_grips["l"]
    grip.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, QPointF(500, 400), Qt.MouseButton.LeftButton))
    grip.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, QPointF(460, 400), Qt.MouseButton.NoButton))
    qtbot.wait(5)
    assert frame.x() + frame.width() == start_right
    assert frame.width() == start_width + 40 + 2

    grip.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, QPointF(460, 400), Qt.MouseButton.LeftButton))
    qtbot.wait(30)
    assert editor.form.width == start_width + 40


def test_dragging_corner_resizes_form_with_single_history_entry(qtbot) -> None:
    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.resize(1200, 800)
    page.show()
    qtbot.wait(30)
    frame = page.window_frame
    history_before = len(document.history.past)
    start_width = editor.form.width

    grip = frame._resize_grips["rb"]
    press = QPointF(500, 400)
    grip.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, press, Qt.MouseButton.LeftButton))
    for offset in (20, 40, 60):
        grip.mouseMoveEvent(
            _mouse(
                QEvent.Type.MouseMove,
                QPointF(500 + offset, 400 + offset // 2),
                Qt.MouseButton.NoButton,
            )
        )
        qtbot.wait(5)
    grip.mouseReleaseEvent(
        _mouse(QEvent.Type.MouseButtonRelease, QPointF(560, 430), Qt.MouseButton.LeftButton)
    )
    qtbot.wait(30)

    assert editor.form.width == start_width + 60
    assert editor.form.height > 400
    assert len(document.history.past) == history_before + 1
    assert frame.width() == editor.form.width + 2
