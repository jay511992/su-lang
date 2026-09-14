from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPaintEvent
from PySide6.QtWidgets import (
    QComboBox,
    QListView,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionComboBox,
    QStylePainter,
)


class ToolbarComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        view = QListView(self)
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setItemDelegate(QStyledItemDelegate(view))
        self.setView(view)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        option.state &= ~(QStyle.StateFlag.State_Sunken | QStyle.StateFlag.State_On)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)

    def showPopup(self) -> None:
        view = self.view()
        view.setFont(self.font())
        view.ensurePolished()
        view.doItemsLayout()
        width = max(self.width(), view.sizeHintForColumn(self.modelColumn()) + 2 * view.frameWidth())
        if self.count() > self.maxVisibleItems():
            width += view.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent, None, view)
        view.setMinimumWidth(width)
        super().showPopup()
        popup = view.window()
        if not popup.isVisible():
            return
        origin = self.mapToGlobal(QPoint(0, self.height()))
        available = self.screen().availableGeometry()
        if origin.y() + popup.height() <= available.bottom() + 1:
            left = max(available.left(), min(origin.x(), available.right() - popup.width() + 1))
            popup.move(left, origin.y())
