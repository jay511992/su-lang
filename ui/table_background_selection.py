"""表格右侧空白的通用鼠标手势与行命中规则。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

from ui.table_view import StructureTableView


def right_blank_target(
    segment: StructureTableView | QWidget | None,
    global_position: QPoint,
) -> tuple[StructureTableView, int] | None:
    """仅命中数据行右侧空白；表头、表格下方和左侧均不截断到行。"""
    if not isinstance(segment, StructureTableView):
        return None
    if segment.mapFromGlobal(global_position).x() < segment.width():
        return None
    local = segment.viewport().mapFromGlobal(global_position)
    if not 0 <= local.y() < segment.viewport().height():
        return None
    row = segment.rowAt(local.y())
    return (segment, row) if row >= 0 else None


class BackgroundTableGesture:
    """跨控件追踪一次空白区按下、拖动与释放。"""

    def __init__(self, owner: QWidget):
        self.owner = owner
        self.source: QWidget | None = None
        self.press_position = QPoint()
        self.dragged = False
        self.cursor_target: tuple[StructureTableView, int] | None = None

    def begin(
        self,
        source: QWidget,
        position: QPoint,
        modifiers: Qt.KeyboardModifier,
        segment: StructureTableView | QWidget | None,
    ) -> bool:
        if segment is None:
            return False
        self.source = source
        self.press_position = QPoint(position)
        self.dragged = False
        self.cursor_target = (
            right_blank_target(segment, position)
            if modifiers == Qt.KeyboardModifier.NoModifier else None
        )
        self.owner.grabMouse()
        return True

    def move(self, position: QPoint) -> bool:
        if self.source is None:
            return False
        if (not self.dragged and (position - self.press_position).manhattanLength()
                < QApplication.startDragDistance()):
            return False
        self.dragged = True
        return True

    def finish(self) -> tuple[bool, tuple[StructureTableView, int] | None]:
        dragged, target = self.dragged, self.cursor_target
        if QWidget.mouseGrabber() is self.owner:
            self.owner.releaseMouse()
        self.source = None
        self.press_position = QPoint()
        self.dragged = False
        self.cursor_target = None
        return dragged, target

    def dispatch_event(
        self,
        watched: QWidget,
        event: QEvent,
        *,
        position: Callable[[QEvent], QPoint],
        begin: Callable[[QWidget, QEvent], bool],
        move: Callable[[QPoint], None],
        finish: Callable[[QEvent], bool],
        allow_begin: bool = True,
    ) -> bool:
        """统一分派页面空白区的按下、拖动和释放事件。"""
        if self.source is not None:
            if (event.type() == QEvent.Type.MouseMove
                    and isinstance(event, QMouseEvent)
                    and event.buttons() & Qt.MouseButton.LeftButton):
                move(position(event))
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and finish(event):
                event.accept()
                return True
        if (allow_begin and event.type() == QEvent.Type.MouseButtonPress
                and begin(watched, event)):
            event.accept()
            return True
        return False
