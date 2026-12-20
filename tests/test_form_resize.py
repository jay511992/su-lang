"""窗体拖动缩放的回归用例。

设计区的窗体外框原来被 ``setFixedSize`` 钉死，只能通过属性面板的宽/高改尺寸。
这里锁定三件事：拖动换算后的客户区尺寸、缩小时组件被钳回客户区、松手只产生
一条撤销记录。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from model.project_templates import create_project
from model.window_form import WindowComponent, WindowForm
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.form_designer import COMPONENT_MIME, FormDesignerPage, FormWindowFrame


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


def test_rubber_band_placement_matches_component_at_canvas_edge(qtbot):
    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.show()
    canvas = page.canvas
    canvas.begin_component_placement("button", 80, 24)
    start = QPoint(canvas.width() - 91, canvas.height() - 58)
    end = QPoint(canvas.width() - 2, canvas.height() - 3)
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
    canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(end), QPointF(canvas.mapToGlobal(end)),
                                     Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    preview = canvas._placement_band.geometry()
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    component = editor.form.components[-1]
    assert QRect(component.x, component.y, component.width, component.height) == preview
    assert canvas.items[component.id].geometry() == preview
    assert canvas.rect().contains(preview)


def test_drag_placement_previews_sizes_below_default_before_commit(qtbot):
    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.show()
    canvas = page.canvas
    canvas.begin_component_placement("button", 80, 32)
    origin = QPoint(144, 96)
    initial_count = len(editor.form.components)
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=origin)
    assert canvas._placement_band.isVisible()
    assert not canvas._placement_band.findChildren(QWidget)
    assert canvas._placement_band.geometry().size().toTuple() == (80, 32)
    for end, expected in (
        (QPoint(168, 112), QRect(144, 96, 24, 16)),
        (QPoint(104, 72), QRect(104, 72, 40, 24)),
    ):
        move = QMouseEvent(
            QEvent.Type.MouseMove, QPointF(end), QPointF(canvas.mapToGlobal(end)),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(canvas, move)
        assert canvas._placement_band.isVisible()
        assert canvas._placement_band.geometry() == expected
        assert len(editor.form.components) == initial_count

    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
    assert not canvas._placement_band.isVisible()
    assert len(editor.form.components) == initial_count + 1
    assert canvas.items[editor.form.components[-1].id].geometry() == expected


def test_toolbox_display_modes_preserve_component_and_placement(qtbot):
    from PySide6.QtWidgets import QLabel, QListView, QStyleOptionViewItem, QToolButton

    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.resize(1000, 700)
    page.show()
    toolbox = page.toolbox
    components = [(toolbox.item(i).data(Qt.ItemDataRole.UserRole), toolbox.item(i).text())
                  for i in range(toolbox.count())]
    assert len(components) == len(set(components))
    row = next(i for i, (key, _) in enumerate(components) if key == "button")
    item = toolbox.item(row)
    qtbot.mouseClick(toolbox.viewport(), Qt.MouseButton.LeftButton, pos=toolbox.visualItemRect(item).center())
    assert page.canvas.pending_component_kind == "button"
    toggle = page.findChild(QToolButton, "FormToolboxMode")
    assert page.toolbox_panel.findChildren(QToolButton) == [toggle]
    assert not page.toolbox_panel.findChildren(QLabel)
    option = QStyleOptionViewItem()
    toolbox.itemDelegate().initStyleOption(option, toolbox.indexFromItem(item))
    assert option.text == "按钮"
    assert toggle.toolTip() == "切换到图标模式"
    qtbot.mouseClick(toggle, Qt.MouseButton.LeftButton)
    assert toggle.toolTip() == "切换到列表模式"
    assert toolbox.viewMode() == QListView.ViewMode.IconMode
    assert toolbox.currentItem() is item and page.canvas.pending_component_kind == "button"
    toolbox.itemDelegate().initStyleOption(option, toolbox.indexFromItem(item))
    assert not option.text and not option.icon.isNull()
    assert item.toolTip().startswith("按钮")
    qtbot.waitUntil(lambda: toolbox.visualItemRect(toolbox.item(0)).top() == toolbox.visualItemRect(toolbox.item(1)).top())
    page.reload_components()
    assert toolbox.currentItem().data(Qt.ItemDataRole.UserRole) == "button"
    assert toolbox.display_mode == "icon" and toolbox.gridSize().height() == 38
    assert [(toolbox.item(i).data(Qt.ItemDataRole.UserRole), toolbox.item(i).text())
            for i in range(toolbox.count())] == components
    qtbot.mouseClick(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(110, 90))
    assert editor.form.components[-1].kind == "button"
    assert not page.canvas.pending_component_kind
    qtbot.mouseClick(toggle, Qt.MouseButton.LeftButton)
    assert toggle.toolTip() == "切换到图标模式" and toolbox.viewMode() == QListView.ViewMode.ListMode
    assert toolbox.visualItemRect(toolbox.item(0)).top() < toolbox.visualItemRect(toolbox.item(1)).top()


def test_toolbox_drop_matches_preview_and_existing_drag_keeps_snap(qtbot, monkeypatch):
    document, editor = _editor()
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.show()
    canvas = page.canvas
    mime = QMimeData()
    mime.setData(COMPONENT_MIME, b"button")
    point = QPoint(131, 83)
    args = Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    canvas.dragEnterEvent(QDragEnterEvent(point, *args))
    assert canvas._placement_band.isVisible()
    initial_preview = canvas._placement_band.geometry()
    point += QPoint(24, 16)
    event = QDragMoveEvent(point, *args)
    canvas.dragMoveEvent(event)
    preview = canvas._placement_band.geometry()
    assert event.isAccepted() and event.answerRect().size().toTuple() == (1, 1)
    assert preview == initial_preview.translated(24, 16)
    canvas.dropEvent(QDropEvent(QPointF(point), *args))
    component = editor.form.components[-1]
    item = canvas.items[component.id]
    assert item.geometry() == preview
    from unittest.mock import Mock

    apply_preview = Mock()
    refresh_page = Mock()
    monkeypatch.setattr("ui.form_designer._apply_component_preview", apply_preview)
    monkeypatch.setattr(page, "refresh_from_document", refresh_page)

    start = QPointF(item.mapToGlobal(QPoint(12, 12)))
    finish = start + QPointF(13, 11)
    item.mousePressEvent(_mouse(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton))
    item.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, finish, Qt.MouseButton.NoButton))
    assert item.geometry() == preview
    moved = canvas._placement_band.geometry()
    item.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, finish, Qt.MouseButton.LeftButton))
    assert moved == preview.translated(16, 8)
    assert canvas.items[component.id].geometry() == moved
    assert canvas._placement_band.isHidden()

    start = QPointF(item.mapToGlobal(QPoint(item.width() - 1, item.height() - 1)))
    item.begin_external_resize("rb", _mouse(QEvent.Type.MouseButtonPress, start, Qt.MouseButton.LeftButton))
    finish = start + QPointF(21, 12)
    item.mouseMoveEvent(_mouse(QEvent.Type.MouseMove, finish, Qt.MouseButton.NoButton))
    resized = canvas._placement_band.geometry()
    assert resized.width() > moved.width()
    assert resized.height() > moved.height()
    assert item.geometry() == moved
    item.mouseReleaseEvent(_mouse(QEvent.Type.MouseButtonRelease, finish, Qt.MouseButton.LeftButton))
    assert canvas.items[component.id].geometry() == resized
    assert canvas._placement_band.isHidden()
    apply_preview.assert_not_called()
    refresh_page.assert_not_called()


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
