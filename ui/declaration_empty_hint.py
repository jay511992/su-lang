"""可编辑声明列表共用的空状态提示。"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QAbstractItemModel, Qt
from PySide6.QtWidgets import QLabel, QMenu

from ui.menu_actions import add_menu_action


class DeclarationEmptyHint(QLabel):
    def __init__(self, parent=None, *, label: str = "") -> None:
        super().__init__(parent)
        self.setObjectName("DeclarationEmptyHint")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message = f"{label} · 右键添加" if label else "右键添加"
        self._add_actions: tuple[tuple[str, Callable[[], object]], ...] = ()

    def set_empty(self, empty: bool, *, label: str = "") -> None:
        """保留布局中的弹性空间，有数据时清除提示文字。"""
        message = f"{label} · 右键添加" if label else self._message
        text = message if empty else ""
        if text != self.text():
            self.setText(text)

    def set_add_actions(self, *actions: tuple[str, Callable[[], object]]) -> None:
        self._add_actions = actions

    def build_context_menu(self) -> QMenu | None:
        if not self.text() or not self._add_actions:
            return None
        menu = QMenu(self)
        for label, callback in self._add_actions:
            add_menu_action(menu, label).triggered.connect(lambda _checked=False, invoke=callback: invoke())
        return menu

    def watch_model(self, model: QAbstractItemModel) -> None:
        """首次显示、插入、删除和撤销重做使用相同的行数判断。"""
        def update_hint(*_args) -> None:
            self.set_empty(model.rowCount() == 0)

        model.rowsInserted.connect(update_hint)
        model.rowsRemoved.connect(update_hint)
        model.modelReset.connect(update_hint)
        update_hint()
