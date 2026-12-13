"""带连接线树控件的层级与兄弟关系辅助逻辑测试。"""

from __future__ import annotations

from PySide6.QtWidgets import QTreeWidgetItem

from ui import themes
from ui.tree_widgets import ConnectableTreeWidget, _depth, _has_next_sibling


def _build_tree() -> ConnectableTreeWidget:
    tree = ConnectableTreeWidget()
    first = QTreeWidgetItem(["第一个分类"])
    second = QTreeWidgetItem(["第二个分类"])
    tree.addTopLevelItem(first)
    tree.addTopLevelItem(second)
    first.addChild(QTreeWidgetItem(["子项一"]))
    first.addChild(QTreeWidgetItem(["子项二"]))
    first.setExpanded(True)
    return tree


def test_depth_and_sibling_relations(qapp) -> None:
    tree = _build_tree()
    first = tree.topLevelItem(0)
    second = tree.topLevelItem(1)
    child = first.child(0)

    assert _depth(first) == 0
    assert _depth(child) == 1
    assert _has_next_sibling(first) is True
    assert _has_next_sibling(second) is False
    assert _has_next_sibling(child) is True
    assert _has_next_sibling(first.child(1)) is False


def test_visible_items_count(qapp) -> None:
    tree = _build_tree()
    visible = tree._visible_items()
    # 两个分类 + 第一个分类展开后的两个子项。
    assert len(visible) == 4


def test_paint_under_both_themes(qapp) -> None:
    for theme_id in (themes.LIGHT_THEME, themes.DARK_THEME):
        tree = _build_tree()
        themes.apply_theme(tree, theme_id)
        tree.resize(200, 200)
        tree.show()
        qapp.processEvents()
        tree.grab()
