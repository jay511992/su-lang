from __future__ import annotations

from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

from ui import themes


def _index_in_parent(item: QTreeWidgetItem) -> int:
    parent = item.parent()
    if parent is not None:
        return parent.indexOfChild(item)
    tree = item.treeWidget()
    return tree.indexOfTopLevelItem(item)


def _has_next_sibling(item: QTreeWidgetItem) -> bool:
    parent = item.parent()
    if parent is not None:
        return parent.indexOfChild(item) < parent.childCount() - 1
    tree = item.treeWidget()
    return tree.indexOfTopLevelItem(item) < tree.topLevelItemCount() - 1


def _depth(item: QTreeWidgetItem) -> int:
    depth = 0
    parent = item.parent()
    while parent is not None:
        depth += 1
        parent = parent.parent()
    return depth


class ConnectableTreeWidget(QTreeWidget):
    """带层级连接线的树控件；连线颜色跟随主题边框色。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setIndentation(16)

    def _visible_items(self) -> list[QTreeWidgetItem]:
        items: list[QTreeWidgetItem] = []

        def walk(item: QTreeWidgetItem) -> None:
            items.append(item)
            if item.isExpanded():
                for i in range(item.childCount()):
                    child = item.child(i)
                    if child is not None:
                        walk(child)

        for i in range(self.topLevelItemCount()):
            root = self.topLevelItem(i)
            if root is not None:
                walk(root)
        return items

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        items = self._visible_items()
        if not items:
            return

        indent = self.indentation() or 16
        pen = QPen(QColor(themes.current_palette().border_light))
        pen.setWidth(1)
        painter = QPainter(self.viewport())
        painter.setPen(pen)

        for item in items:
            rect = self.visualItemRect(item)
            cy = rect.center().y()
            depth = _depth(item)

            # 父层竖线位置到本项文字之间的横线。
            if depth > 0:
                vx = (depth - 1) * indent + indent // 2
                painter.drawLine(vx, cy, rect.left() + 2, cy)

            # 仍有后续兄弟的祖先，其层级竖线向下贯穿到当前项。
            chain: list[QTreeWidgetItem] = []
            parent = item.parent()
            while parent is not None:
                chain.append(parent)
                parent = parent.parent()
            for ancestor in reversed(chain):
                if not _has_next_sibling(ancestor):
                    continue
                ancestor_rect = self.visualItemRect(ancestor)
                ax = _depth(ancestor) * indent + indent // 2
                painter.drawLine(ax, ancestor_rect.top(), ax, rect.bottom())

        painter.end()
