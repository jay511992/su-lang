"""连接线按可见分支逐行绘制的回归。"""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTreeWidgetItem

from ui import themes
from ui.tree_widgets import ConnectableTreeWidget


@pytest.mark.parametrize("theme_id", (themes.LIGHT_THEME, themes.DARK_THEME))
def test_branch_stops_at_last_visible_sibling(qtbot, theme_id) -> None:
    tree = ConnectableTreeWidget()
    qtbot.addWidget(tree)
    first = QTreeWidgetItem(tree, ["分类"])
    a = QTreeWidgetItem(first, ["子项一"])
    b = QTreeWidgetItem(first, ["子项二"])
    nested = QTreeWidgetItem(a, ["孙项"])
    first.setExpanded(True)
    a.setExpanded(True)
    themes.apply_theme(tree, theme_id)
    tree.resize(250, 175)
    tree.show()

    line_color = QColor(themes.current_palette().border_light)

    def color(item, offset: int, y: int):
        return tree.viewport().grab().toImage().pixelColor(tree.visualItemRect(item).left() + offset, y)

    column = -tree.indentation() // 2 - 1
    y = tree.visualItemRect(nested).bottom() - 2
    assert color(nested, column - tree.indentation(), y) == line_color
    b.setHidden(True)
    assert color(nested, column - tree.indentation(), y) != line_color
    assert color(nested, column, y) != line_color
    a.setExpanded(False)
    assert tree.visualItemRect(nested).isEmpty()
    branch = tree.visualItemRect(a)
    qtbot.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(branch.left() + column, branch.center().y()))
    assert a.isExpanded()
    tree.close()
