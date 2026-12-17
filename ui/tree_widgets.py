from __future__ import annotations

from PySide6.QtCore import QModelIndex, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QTreeWidgetItemIterator

from ui import themes
from ui.icons import SolutionIcons

_ICON_ROLE = Qt.ItemDataRole.UserRole + 10


class ConnectableTreeWidget(QTreeWidget):
    """在 Qt 的分支绘制阶段为当前行绘制连接线。"""

    def __init__(self, parent=None, *, icons: SolutionIcons | None = None) -> None:
        super().__init__(parent)
        self.setIndentation(16)
        self.setIconSize(QSize(16, 16))
        self.icons = icons if icons is not None else SolutionIcons()
        self._last_rows: dict[QModelIndex, int] = {}

    def set_node_icon(self, item: QTreeWidgetItem, name: str, muted: bool = False) -> None:
        item.setData(0, _ICON_ROLE, (name, muted))
        item.setIcon(0, self.icons.icon(name, muted))

    def refresh_node_icons(self) -> None:
        iterator = QTreeWidgetItemIterator(self)
        while (item := iterator.value()) is not None:
            icon = item.data(0, _ICON_ROLE)
            if icon:
                item.setIcon(0, self.icons.icon(*icon))
            iterator += 1
        self.viewport().update()

    def paintEvent(self, event) -> None:
        self._last_rows.clear()
        super().paintEvent(event)

    def _has_visible_sibling_below(self, index: QModelIndex) -> bool:
        parent = index.parent()
        return index.row() < self._last_visible_row(parent)

    def _last_visible_row(self, parent: QModelIndex) -> int:
        # 同一帧的兄弟节点共享末行位置，筛选隐藏项只检查一次。
        if parent not in self._last_rows:
            row = self.model().rowCount(parent) - 1
            while row >= 0 and self.isRowHidden(row, parent):
                row -= 1
            self._last_rows[parent] = row
        return self._last_rows[parent]

    def drawBranches(self, painter: QPainter, rect, index: QModelIndex) -> None:
        if rect.isEmpty():
            return
        indent = self.indentation()
        if indent <= 0:
            return

        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        direction = -1 if rtl else 1
        edge = rect.left() if rtl else rect.right()
        center_x = edge - direction * (indent // 2)
        center_y = rect.center().y()
        palette = themes.current_palette()
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(QPen(QColor(palette.border_light), 1))

        item = self.itemFromIndex(index)
        policy = item.childIndicatorPolicy()
        has_children = (
            policy == QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
            or (policy == QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless
                and self._last_visible_row(index) >= 0)
        )

        gap = 5 if has_children else 0
        if index.parent().isValid() or self.indexAbove(index).isValid():
            painter.drawLine(center_x, rect.top(), center_x, center_y - gap)
        if self._has_visible_sibling_below(index):
            painter.drawLine(center_x, center_y + gap, center_x, rect.bottom())
        if index.parent().isValid() or has_children:
            painter.drawLine(center_x + direction * gap, center_y, edge, center_y)

        ancestor = index.parent()
        ancestor_x = center_x - direction * indent
        while ancestor.isValid() and rect.left() <= ancestor_x <= rect.right():
            if self._has_visible_sibling_below(ancestor):
                painter.drawLine(ancestor_x, rect.top(), ancestor_x, rect.bottom())
            ancestor_x -= direction * indent
            ancestor = ancestor.parent()

        if has_children:
            painter.setPen(QPen(QColor(palette.text_muted), 1))
            if item.isExpanded():
                painter.drawLine(center_x - 3, center_y - 1, center_x, center_y + 2)
                painter.drawLine(center_x, center_y + 2, center_x + 3, center_y - 1)
            else:
                painter.drawLine(center_x - direction * 2, center_y - 3, center_x + direction, center_y)
                painter.drawLine(center_x + direction, center_y, center_x - direction * 2, center_y + 3)
        painter.restore()
