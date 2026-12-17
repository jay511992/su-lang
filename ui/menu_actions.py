"""显式创建菜单动作，统一 Qt 重载接口的返回类型和所有权。"""

from collections.abc import Callable

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu


def add_menu_action(
    menu: QMenu,
    text: str,
    callback: Callable | None = None,
    *,
    enabled: bool = True,
) -> QAction:
    """将动作生命周期交给菜单，可选连接不接收 checked 参数的回调。"""
    action = QAction(text, menu)
    action.setEnabled(enabled)
    if callback is not None:
        action.triggered.connect(lambda _checked=False: callback())
    menu.addAction(action)
    return action


def add_menu_groups(menu: QMenu, *groups: tuple[QAction, ...]) -> None:
    """按功能组加入动作，组间使用单条分隔线。"""
    for index, group in enumerate(groups):
        if index:
            menu.addSeparator()
        menu.addActions(group)
