from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, QItemSelectionModel, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from model.resources import RESOURCE_KINDS, ProjectResource
from state.document import ProjectDocument
from storage.source_identity import visible_value


class ResourceEditorPage(QWidget):
    """以表格方式编辑独立资源源码文件，并管理二进制资源。"""

    document_changed = Signal()

    def __init__(self, document: ProjectDocument, parent=None):
        super().__init__(parent)
        self.document = document
        resource_file = document.code_file_for_kind("resources")
        self.code_file_id = resource_file.id if resource_file is not None else ""
        self.page_name = resource_file.name if resource_file is not None else "资源"
        self._refreshing = False
        self._context_menu_widgets: set[QWidget] = set()
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.installEventFilter(self)

        self.toolbar = QToolBar()
        self.toolbar.setMovable(False)
        self.add_action = self.toolbar.addAction("添加")
        self.remove_action = self.toolbar.addAction("删除")
        self.add_action.triggered.connect(self.add_resource)
        self.remove_action.triggered.connect(self.remove_selected)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["名称", "类型", "资源 ID", "文件", "备注"])
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self._register_context_menu_widget(self.table.viewport())
        self.table.cellChanged.connect(self._cell_changed)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.itemSelectionChanged.connect(self._selection_changed)

        hint = QLabel("资源文件保存在项目 resources 目录；MFC 构建时自动写入资源脚本。")
        hint.setObjectName("PanelHint")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.table, 1)
        layout.addWidget(hint)
        self.refresh_from_document()
        self._register_context_menu_descendants(self)

    def _register_context_menu_widget(self, widget: QWidget) -> None:
        """接管资源页表格外的空白区域右键。"""
        self._context_menu_widgets.add(widget)
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        widget.installEventFilter(self)

    def _register_context_menu_descendants(self, widget: QWidget) -> None:
        """递归接管资源页表格外的空白和动态子控件。"""
        self._register_context_menu_widget(widget)
        for child in widget.findChildren(QWidget):
            self._register_context_menu_widget(child)

    def eventFilter(self, watched, event) -> bool:
        if (
            watched in self._context_menu_widgets
            and event.type() == QEvent.Type.ContextMenu
        ):
            self._show_context_menu(self._event_global_position(event))
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _event_global_position(self, event):
        """兼容 Qt 右键事件在不同版本中的全局坐标接口。"""
        getter = getattr(event, "globalPosition", None)
        if callable(getter):
            position = getter()
            to_point = getattr(position, "toPoint", None)
            return to_point() if callable(to_point) else position
        getter = getattr(event, "globalPos", None)
        return getter() if callable(getter) else self.table.viewport().mapToGlobal(self.table.viewport().rect().center())

    def refresh_from_document(self) -> None:
        selected = self.selected_resource_id()
        self._refreshing = True
        try:
            with QSignalBlocker(self.table):
                self.table.setRowCount(len(self.document.program.resources))
                for row, resource in enumerate(self.document.program.resources):
                    name = QTableWidgetItem(visible_value(resource.name))
                    name.setData(Qt.ItemDataRole.UserRole, resource.id)
                    self.table.setItem(row, 0, name)
                    kind = QComboBox()
                    for key, label in RESOURCE_KINDS.items():
                        kind.addItem(label, key)
                    kind.setCurrentIndex(max(0, kind.findData(resource.kind)))
                    kind.currentIndexChanged.connect(
                        lambda _index, resource_id=resource.id, editor=kind:
                        self._update_resource(resource_id, kind=str(editor.currentData()))
                    )
                    self.table.setCellWidget(row, 1, kind)
                    self.table.setItem(row, 2, QTableWidgetItem(resource.resource_id))
                    path = QTableWidgetItem(resource.path)
                    path.setFlags(path.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    path.setToolTip(resource.path)
                    self.table.setItem(row, 3, path)
                    self.table.setItem(row, 4, QTableWidgetItem(resource.remark))
                    if resource.id == selected:
                        self.table.selectRow(row)
        finally:
            self._refreshing = False
        self._update_actions()

    def selected_resource_id(self) -> str:
        row = self.table.currentRow()
        item = self.table.item(row, 0) if row >= 0 else None
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""

    def clear_selection(self) -> None:
        """打开资源根节点时不自动选中资源行。"""
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self._update_actions()

    def select_resource(self, resource_id: str) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == resource_id:
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                return

    def edit_resource_name_at_end(self, resource_id: str) -> None:
        """定位新资源名称并在末尾输入，不建立整行选择。"""
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is None or item.data(Qt.ItemDataRole.UserRole) != resource_id:
                continue
            self.table.clearSelection()
            self.table.setCurrentCell(
                row,
                0,
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )
            self.table.scrollToItem(item)
            self.table.editItem(item)

            def move_cursor_to_end() -> None:
                editor = next((
                    child
                    for child in self.table.findChildren(QLineEdit)
                    if child.isVisible()
                ), None)
                if editor is not None:
                    editor.deselect()
                    editor.setCursorPosition(len(editor.text()))
                self.table.clearSelection()

            QTimer.singleShot(0, move_cursor_to_end)
            return

    def copy_selection(self) -> None:
        """把选中资源行复制为制表符分隔文本。"""
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        if not rows:
            return
        copied: list[str] = []
        for row in rows:
            values: list[str] = []
            for column in range(self.table.columnCount()):
                editor = self.table.cellWidget(row, column)
                item = self.table.item(row, column)
                if isinstance(editor, QComboBox):
                    values.append(editor.currentText())
                else:
                    values.append(item.text() if item is not None else "")
            copied.append("\t".join(values))
        QApplication.clipboard().setText("\n".join(copied))

    def build_context_menu(self, position) -> QMenu:
        """构建资源声明页的精简右键菜单。"""
        index = self.table.indexAt(position)
        if index.isValid() and not self.table.selectionModel().isSelected(index):
            self.table.selectRow(index.row())
        menu = QMenu(self.table)
        menu.addAction("N.新建资源\tCtrl+N", self.add_resource)
        menu.addAction("U.撤销\tCtrl+Z", self._undo)
        menu.addAction("C.复制\tCtrl+C", self.copy_selection)
        menu.addAction("T.剪切\tCtrl+X").setEnabled(False)
        menu.addAction("P.粘贴\tCtrl+V").setEnabled(False)
        menu.addAction("F.全选\tCtrl+A", self.table.selectAll)
        menu.addSeparator()
        delete_action = menu.addAction("E.删除行\tF10", self.remove_selected)
        delete_action.setEnabled(bool(self.selected_resource_id()))
        menu.addAction("I.插入新行\tIns", self.add_resource)
        edit_action = menu.addAction(
            "K.编辑当前行\tShift+Enter", self._edit_current_item
        )
        item = self.table.currentItem()
        edit_action.setEnabled(
            item is not None and bool(item.flags() & Qt.ItemFlag.ItemIsEditable)
        )
        return menu

    def _show_context_menu(self, global_position) -> None:
        if hasattr(global_position, "globalPosition"):
            position = global_position.globalPosition()
            global_position = (
                position.toPoint()
                if hasattr(position, "toPoint")
                else position
            )
        local = self.table.viewport().mapFromGlobal(global_position)
        menu = self.build_context_menu(local)
        if menu is not None:
            menu.exec(global_position)

    def _undo(self) -> None:
        callback = getattr(self.window(), "undo_current", None)
        if callable(callback):
            callback()

    def _edit_current_item(self) -> None:
        item = self.table.currentItem()
        if item is not None and item.flags() & Qt.ItemFlag.ItemIsEditable:
            self.table.editItem(item)

    @staticmethod
    def _kind_for_path(path: Path) -> str:
        return {
            ".ico": "icon",
            ".bmp": "bitmap",
            ".cur": "cursor",
        }.get(path.suffix.casefold(), "rcdata")

    def add_resource(self) -> None:
        if self.document.path is None:
            QMessageBox.information(self, "添加资源", "请先保存项目，再添加资源文件。")
            return
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "添加资源文件",
            str(self.document.path.parent),
            "资源文件 (*.ico *.bmp *.cur);;所有文件 (*.*)",
        )
        if not selected:
            return
        source = Path(selected).resolve()
        resource_dir = self.document.path.parent / "resources"
        resource_dir.mkdir(parents=True, exist_ok=True)
        target = resource_dir / source.name
        counter = 2
        while target.exists() and target.resolve() != source:
            target = resource_dir / f"{source.stem}_{counter}{source.suffix}"
            counter += 1
        if target.resolve() != source:
            shutil.copy2(source, target)
        existing_ids = {
            int(item.resource_id) for item in self.document.program.resources
            if item.resource_id.isdecimal()
        }
        numeric_id = next(value for value in range(2000, 65535) if value not in existing_ids)
        resource = ProjectResource(
            name=target.stem,
            kind=self._kind_for_path(target),
            path=target.relative_to(self.document.path.parent).as_posix(),
            resource_id=str(numeric_id),
        )
        self.document.commit("添加资源", lambda program: program.resources.append(resource))
        self.refresh_from_document()
        self.edit_resource_name_at_end(resource.id)
        self.document_changed.emit()

    def remove_selected(self) -> None:
        resource_id = self.selected_resource_id()
        resource = self.document.program.find_resource(resource_id)
        if resource is None:
            return
        answer = QMessageBox.question(
            self,
            "删除资源",
            f"确定从项目移除“{resource.name}”吗？\n资源文件将保留在磁盘上。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.document.commit(
            "删除资源",
            lambda program: setattr(program, "resources", [item for item in program.resources if item.id != resource_id]),
        )
        self.refresh_from_document()
        self.document_changed.emit()

    def _cell_changed(self, row: int, column: int) -> None:
        if self._refreshing or column not in {0, 2, 4}:
            return
        identifier = self.table.item(row, 0)
        value = self.table.item(row, column)
        if identifier is None or value is None:
            return
        resource_id = str(identifier.data(Qt.ItemDataRole.UserRole))
        field = {0: "name", 2: "resource_id", 4: "remark"}[column]
        self._update_resource(resource_id, **{field: value.text().strip()})

    def _update_resource(self, resource_id: str, **values: str) -> None:
        if self._refreshing:
            return

        def update(program) -> None:
            resource = program.find_resource(resource_id)
            if resource is None:
                raise KeyError(f"找不到资源：{resource_id}")
            for name, value in values.items():
                setattr(resource, name, value)

        if self.document.commit("修改资源", update):
            self.document_changed.emit()

    def _update_actions(self) -> None:
        self.remove_action.setEnabled(bool(self.selected_resource_id()))

    def _selection_changed(self) -> None:
        window = self.window()
        callback = getattr(window, "_on_editor_selection", None)
        if callable(callback):
            resource_id = self.selected_resource_id()
            callback("resource", resource_id) if resource_id else callback("resource_editor", self.document.program.id)
