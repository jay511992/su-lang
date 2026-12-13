from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from ui import themes


class BreakpointPanel(QTableWidget):
    """Project breakpoints shared by the source and structured code views."""

    breakpoint_activated = Signal(str, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # OutputPanel hosts this widget, so load its shared table setup lazily.
        from ui.panels import configure_table

        configure_table(self, ["状态", "文件", "行号", "子程序", "代码"])
        self.setObjectName("BreakpointPanel")
        self.setAccessibleName("断点列表")
        self.setToolTip("显示项目全部断点；行号为完整源码文件中的位置。双击或按 Enter 定位对应代码。")
        line_header = self.horizontalHeaderItem(2)
        if line_header is not None:
            line_header.setToolTip("完整源码文件的行号，包含声明；双击断点可跳转。")
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setWordWrap(False)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.setColumnWidth(1, 220)
        self.setColumnWidth(3, 140)
        self.sortItems(1, Qt.SortOrder.AscendingOrder)
        self.setSortingEnabled(True)
        self.itemDoubleClicked.connect(self._activate_item)

    def set_breakpoints(self, rows: list[dict]) -> None:
        current = self.item(self.currentRow(), 0)
        current_data = current.data(Qt.ItemDataRole.UserRole) if current is not None else None
        current_id = current_data.get("id") if current_data else None
        sorting_enabled = self.isSortingEnabled()
        updates_enabled = self.updatesEnabled()
        with QSignalBlocker(self), QSignalBlocker(self.selectionModel()):
            self.setUpdatesEnabled(False)
            self.setSortingEnabled(False)
            try:
                self.clearContents()
                self.setRowCount(len(rows))
                for row, breakpoint in enumerate(rows):
                    enabled = bool(breakpoint.get("enabled", True))
                    line = int(breakpoint["line"])
                    file_path = str(breakpoint.get("file_path") or "未知文件")
                    routine_name = str(breakpoint.get("routine_name") or "")
                    code = str(breakpoint.get("code") or "")
                    location = {"id": breakpoint["id"], "file_id": breakpoint["file_id"], "line": line}
                    values = ["已启用" if enabled else "已禁用", file_path, line, routine_name, " ".join(code.splitlines())]
                    for column, value in enumerate(values):
                        item = QTableWidgetItem()
                        item.setData(Qt.ItemDataRole.DisplayRole, value)
                        item.setData(Qt.ItemDataRole.UserRole, location)
                        item.setToolTip(code if column == 4 else str(value))
                        semantic = themes.current_semantic()
                        if column == 0:
                            item.setForeground(QColor(semantic.error if enabled else semantic.muted))
                        elif not enabled:
                            item.setForeground(QColor(semantic.muted))
                        if column == 2:
                            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        self.setItem(row, column, item)
                self.setSortingEnabled(sorting_enabled)
                self.clearSelection()
                self.setCurrentItem(None)
                if current_id is not None:
                    for row in range(self.rowCount()):
                        current_item = self.item(row, 0)
                        if current_item is not None and current_item.data(Qt.ItemDataRole.UserRole)["id"] == current_id:
                            self.setCurrentCell(row, 0)
                            self.selectRow(row)
                            break
            finally:
                self.setSortingEnabled(sorting_enabled)
                self.setUpdatesEnabled(updates_enabled)

    def _activate_item(self, item: QTableWidgetItem, _column: int = 0) -> None:
        location = item.data(Qt.ItemDataRole.UserRole)
        if location and location["file_id"] and location["line"] > 0:
            self.breakpoint_activated.emit(str(location["file_id"]), int(location["line"]))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            item = self.currentItem()
            if item is not None:
                self._activate_item(item)
            event.accept()
            return
        super().keyPressEvent(event)
