from __future__ import annotations

import csv
import io

from PySide6.QtCore import QEvent, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QApplication, QAbstractItemDelegate, QAbstractItemView, QComboBox,
    QHeaderView, QLineEdit, QMenu, QStyledItemDelegate, QTableView,
)

from ui.table_models import StructureTableModel


class CellDelegate(QStyledItemDelegate):
    draft_changed = Signal()
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active_editor = None
        self._submitting = False

    @property
    def pending(self) -> bool:
        editor = self.active_editor
        if editor is None:
            return False
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        return value != editor.property("original_value")

    def createEditor(self, parent, option, index):
        if index.model().columns[index.column()].kind == "type":
            editor = QComboBox(parent)
            editor.setEditable(True)
            editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            editor.addItems(index.model().available_types(index.column()))
        else:
            editor = QLineEdit(parent)
            editor.setFrame(False)
        self.active_editor = editor
        editor.setProperty("commit_ok", True)
        editor.setProperty("original_value", str(index.data(Qt.ItemDataRole.EditRole) or ""))
        if isinstance(editor, QComboBox):
            editor.currentTextChanged.connect(self.draft_changed)
        else:
            editor.textChanged.connect(self.draft_changed)
        return editor

    def setEditorData(self, editor, index):
        value = str(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setProperty("original_value", value)
        if isinstance(editor, QComboBox):
            editor.setCurrentText(value)
        else:
            editor.setText(value)
            editor.selectAll()

    def setModelData(self, editor, model, index):
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        accepted = model.setData(index, value)
        editor.setProperty("commit_ok", accepted)
        if accepted:
            editor.setProperty("original_value", value)

    def destroyEditor(self, editor, index):
        if self.active_editor is editor:
            self.active_editor = None
        super().destroyEditor(editor, index)
        self.draft_changed.emit()

    def submit(self) -> bool:
        editor = self.active_editor
        if editor is None or self._submitting:
            return True
        self._submitting = True
        try:
            self.commitData.emit(editor)
            if not editor.property("commit_ok"):
                editor.setFocus()
                return False
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
            return True
        finally:
            self._submitting = False

    def cancel(self) -> None:
        if self.active_editor is not None:
            self.closeEditor.emit(self.active_editor, QAbstractItemDelegate.EndEditHint.RevertModelCache)

    def eventFilter(self, watched, event):
        if watched is self.active_editor:
            if event.type() == QEvent.Type.KeyPress:
                key = event.key()
                if key in {Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
                    self.commitData.emit(watched)
                    if watched.property("commit_ok"):
                        hint = QAbstractItemDelegate.EndEditHint.NoHint
                        if key == Qt.Key.Key_Tab:
                            hint = QAbstractItemDelegate.EndEditHint.EditNextItem
                        elif key == Qt.Key.Key_Backtab:
                            hint = QAbstractItemDelegate.EndEditHint.EditPreviousItem
                        self.closeEditor.emit(watched, hint)
                    return True
            if event.type() == QEvent.Type.FocusOut:
                if QApplication.activePopupWidget() is not None:
                    return False
                self.submit()
                return False
        return super().eventFilter(watched, event)


class StructureTableView(QTableView):
    focused = Signal(object)
    position_changed = Signal()
    draft_changed = Signal()

    def __init__(self, model: StructureTableModel, parent=None):
        super().__init__(parent)
        self.setModel(model)
        self.setObjectName("StructureTable")
        self.setAccessibleName({"assembly": "程序集声明表", "global_variables": "全局变量表", "declaration": "子程序声明表", "parameters": "参数表", "variables": "局部变量表", "statements": "代码行表"}[model.section])
        self.cell_delegate = CellDelegate(self)
        self.setItemDelegate(self.cell_delegate)
        self.cell_delegate.draft_changed.connect(self.draft_changed)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.AnyKeyPressed)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(True)
        self.verticalHeader().setDefaultSectionSize(24)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().hide()
        self.horizontalHeader().setMinimumSectionSize(36)
        self.horizontalHeader().setStretchLastSection(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for position, column in enumerate(model.columns):
            self.setColumnWidth(position, column.width)
            if column.kind in {"bool", "flow"}:
                self.horizontalHeader().setSectionResizeMode(position, QHeaderView.ResizeMode.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.selectionModel().currentChanged.connect(lambda *_: self.position_changed.emit())
        model.modelReset.connect(self.fit_height)
        self.horizontalHeader().sectionResized.connect(lambda *_: self.fit_height())
        self.fit_height()

    def fit_height(self) -> None:
        rows = max(1, self.model().rowCount())
        self.horizontalHeader().setFixedHeight(24)
        self.setFixedHeight(24 + rows * self.verticalHeader().defaultSectionSize() + 2 * self.frameWidth())
        self.setFixedWidth(sum(self.columnWidth(column) for column in range(self.model().columnCount())) + 2 * self.frameWidth())

    def refresh_from_document(self) -> None:
        if self.cell_delegate.active_editor is not None:
            return
        index = self.currentIndex()
        node_id = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        column = index.column()
        with QSignalBlocker(self.selectionModel()):
            self.model().refresh()
            if node_id is not None:
                for row in range(self.model().rowCount()):
                    if self.model().node_id(row) == node_id:
                        self.setCurrentIndex(self.model().index(row, column))
                        break

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(self)

    def submit(self) -> bool:
        return self.cell_delegate.submit()

    def first_editable_column(self) -> int:
        return 1 if self.model().section == "statements" else 0

    def add_row(self, position: int | None = None) -> None:
        if not self.submit():
            return
        offset = self.model().rowCount() if position is None else position
        if self.model().insert_row(offset):
            index = self.model().index(offset, self.first_editable_column())
            self.setCurrentIndex(index)
            self.setFocus()
            self.edit(index)

    def delete_selected(self) -> None:
        if self.submit():
            rows = [index.row() for index in self.selectedIndexes()]
            if rows:
                first = min(rows)
                self.model().delete_rows(rows)
                if self.model().rowCount():
                    self.setCurrentIndex(self.model().index(min(first, self.model().rowCount() - 1), self.first_editable_column()))

    def move_selected(self, direction: int) -> None:
        if self.submit() and self.currentIndex().isValid():
            row = self.currentIndex().row()
            column = self.currentIndex().column()
            if self.model().move_row(row, direction):
                self.setCurrentIndex(self.model().index(row + direction, column))

    def copy(self) -> None:
        editor = self.cell_delegate.active_editor
        if editor is not None:
            (editor.lineEdit() if isinstance(editor, QComboBox) else editor).copy()
            return
        indexes = [index for index in self.selectedIndexes() if self.model().columns[index.column()].kind not in {"flow", "reserved"}]
        if not indexes:
            return
        first_row, last_row = min(index.row() for index in indexes), max(index.row() for index in indexes)
        first_column, last_column = min(index.column() for index in indexes), max(index.column() for index in indexes)
        selected = {(index.row(), index.column()) for index in indexes}
        matrix = []
        for row in range(first_row, last_row + 1):
            values = []
            for column in range(first_column, last_column + 1):
                value = self.model().index(row, column).data(Qt.ItemDataRole.EditRole)
                values.append(("1" if value else "0") if isinstance(value, bool) else str(value or ""))
                if (row, column) not in selected:
                    values[-1] = ""
            matrix.append(values)
        if self.model().section == "statements":
            text = "\n".join(values[0] for values in matrix)
        else:
            stream = io.StringIO(newline="")
            csv.writer(stream, delimiter="\t", lineterminator="\n").writerows(matrix)
            text = stream.getvalue().removesuffix("\n")
        QApplication.clipboard().setText(text)

    def cut(self) -> None:
        editor = self.cell_delegate.active_editor
        if editor is not None:
            (editor.lineEdit() if isinstance(editor, QComboBox) else editor).cut()
            return
        self.copy()
        if self.model().section not in {"assembly", "declaration"}:
            self.delete_selected()

    def paste(self) -> None:
        editor = self.cell_delegate.active_editor
        text = QApplication.clipboard().text()
        if editor is not None and "\n" not in text and "\t" not in text:
            (editor.lineEdit() if isinstance(editor, QComboBox) else editor).paste()
            return
        if not text or not self.submit():
            return
        if self.model().section == "statements":
            matrix = [[line] for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        else:
            try:
                matrix = list(csv.reader(io.StringIO(text), delimiter="\t", strict=True))
            except csv.Error as error:
                self.model().fail(ValueError(f"粘贴格式不正确：{error}"))
                return
        current = self.currentIndex()
        row, column = (current.row(), current.column()) if current.isValid() else (0, self.first_editable_column())
        if self.model().paste_cells(row, column, matrix):
            self.setCurrentIndex(self.model().index(row, column))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif event.matches(QKeySequence.StandardKey.Cut):
            self.cut()
        elif event.key() == Qt.Key.Key_Delete and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.delete_selected()
        elif event.key() in {Qt.Key.Key_Up, Qt.Key.Key_Down} and event.modifiers() == Qt.KeyboardModifier.AltModifier:
            self.move_selected(-1 if event.key() == Qt.Key.Key_Up else 1)
        elif event.key() in {Qt.Key.Key_Insert, Qt.Key.Key_Return, Qt.Key.Key_Enter} and self.model().section not in {"assembly", "declaration"}:
            offset = self.currentIndex().row() + 1 if self.currentIndex().isValid() else 0
            self.add_row(offset)
        else:
            super().keyPressEvent(event)

    def _context_menu(self, position) -> None:
        index = self.indexAt(position)
        if index.isValid() and not self.selectionModel().isSelected(index):
            self.setCurrentIndex(index)
        menu = QMenu(self)
        menu.addAction("复制\tCtrl+C", self.copy)
        menu.addAction("粘贴\tCtrl+V", self.paste)
        if self.model().section not in {"assembly", "declaration"}:
            menu.addSeparator()
            menu.addAction("在下方插入行\tInsert", lambda: self.add_row(self.currentIndex().row() + 1))
            menu.addAction("删除选中行\tCtrl+Delete", self.delete_selected)
            menu.addAction("上移\tAlt+↑", lambda: self.move_selected(-1))
            menu.addAction("下移\tAlt+↓", lambda: self.move_selected(1))
        menu.exec(self.viewport().mapToGlobal(position))
