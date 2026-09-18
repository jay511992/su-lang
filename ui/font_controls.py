from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFontComboBox, QWidget

FONT_COMBO_VISIBLE_ROWS = 12


class LimitedFontComboBox(QFontComboBox):
    """限制字体下拉列表高度，字体较多时通过滚动条浏览。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setEditable(False)
        self.setMaxVisibleItems(FONT_COMBO_VISIBLE_ROWS)
        # 部分 Windows 样式会使用原生整列字体菜单，并忽略
        # maxVisibleItems。关闭该模式后由 Qt 标准列表负责高度和滚动，
        # 避免直接调整内部弹窗窗口造成位置、尺寸或点击区域异常。
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")
        self.view().setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )


__all__ = [
    "FONT_COMBO_VISIBLE_ROWS",
    "LimitedFontComboBox",
]
