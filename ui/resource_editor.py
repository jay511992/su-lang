from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QFileDialog, QLabel, QMessageBox, QVBoxLayout, QWidget

from model.editor_settings import EditorSettings
from model.resources import ProjectResource
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from state.structure_editor import ResourceEditor
from ui.table_code_page import TableCodePage
from ui.table_editor import create_table_editor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


class ResourceEditorPage(TableCodePage):
    """资源声明表页；文件导入保留在页面动作中，表格交互统一复用结构表。"""

    def __init__(
        self,
        document: ProjectDocument,
        parent=None,
        *,
        syntax_registry: SyntaxRegistry | None = None,
        editor_settings: EditorSettings | None = None,
        defer_source_load: bool = False,
    ):
        resource_file = document.code_file_for_kind("resources")
        if resource_file is None:
            raise ValueError("找不到资源声明文件")
        super().__init__(
            document,
            resource_file.id,
            parent,
            syntax_registry=syntax_registry,
            editor_settings=editor_settings,
            defer_source_load=defer_source_load,
        )
        self.commands = ResourceEditor(document, resource_file.id)
        self.content = QWidget()
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(8, 8, 8, 8)
        self.model = StructureTableModel(
            self.commands, "resources", self.content,
            syntax_registry=self.syntax_registry,
        )
        self.table = create_table_editor(
            self.model, self.content, self.syntax_registry,
            self.editor_settings, None,
        )
        self.table.set_context_menu_registrar(self._register_context_menu_widget)
        self.table.set_context_add_callback(self.add_resource, handles_row_insertion=True)
        self.table.set_context_delete_callback(self.remove_selected_rows)
        self.table.set_path_picker_callback(self._choose_resource_path)
        self.model.changed.connect(self._table_changed)
        self.model.validation_failed.connect(self.show_error)
        self.table.position_changed.connect(self.cursor_changed)
        self.table.draft_changed.connect(self.draft_changed)
        self.table.selectionModel().currentChanged.connect(
            lambda index, _previous: self._selection_changed(index)
        )
        layout.addWidget(self.table, 1)
        hint = QLabel("资源文件保存在项目 resources 目录；MFC 构建时自动写入资源脚本。")
        hint.setObjectName("PanelHint")
        layout.addWidget(hint)
        self._install_content(self.content)
        # 资源文件没有 C++ 声明预览，保留易源码查看并隐藏无效模式按钮。
        self.cpp_source_button.hide()
        self.refresh_from_document()
        self._register_context_menu_descendants(self)

    def _table_changed(self) -> None:
        self.document_changed.emit()
        self.navigation_changed.emit(self.model.navigation_changed)

    def _selection_changed(self, index) -> None:
        if not index.isValid():
            return
        resource_id = self.model.node_id(index.row())
        self.selection_changed.emit("resource", resource_id)
        window = self.window()
        callback = getattr(window, "_on_editor_selection", None)
        if callable(callback):
            callback("resource", resource_id)

    def _refresh_table_content(self) -> None:
        self.model.refresh()
        self.table.fit_height()

    @property
    def has_pending(self) -> bool:
        return self.table.cell_delegate.pending

    def sync(self, *, validate: bool = True) -> None:
        del validate
        if not self.table.submit():
            raise ValueError(self.model.last_error or "请修正未完成的资源编辑")

    def active_table(self) -> StructureTableView:
        return self.table

    def _table_clipboard_action(self, action: str) -> None:
        getattr(self.table, action)()

    def copy_selection(self) -> None:
        """兼容主窗口及外部扩展的旧资源复制入口。"""
        self.table.copy()

    def _table_settings_targets(self) -> list[QWidget]:
        return [self.table]

    def _shutdown_table_content(self) -> None:
        self.table.cell_delegate.cancel()

    def build_context_menu(self, position: QPoint, source: QWidget | None = None):
        del source
        local = self.table.viewport().mapFromGlobal(position)
        return self.table.build_context_menu(local)

    def _serialize_for_mode(self, mode: str) -> str:
        del mode
        return self.document.read_code_file_source(self.code_file_id)

    def selected_resource_id(self) -> str:
        index = self.table.currentIndex()
        return self.model.node_id(index.row()) if index.isValid() else ""

    def clear_selection(self) -> None:
        self.table.selectionModel().clearSelection()
        self.table.setCurrentIndex(self.model.index(-1, -1))

    def select_resource(self, resource_id: str) -> None:
        for row in range(self.model.rowCount()):
            if self.model.node_id(row) == resource_id:
                index = self.model.index(row, 0)
                self.table.select_node_ids([resource_id], 0, current_node_id=resource_id)
                self.table.scrollTo(index)
                self.table.setFocus()
                return

    def edit_resource_name_at_end(self, resource_id: str) -> None:
        for row in range(self.model.rowCount()):
            if self.model.node_id(row) == resource_id:
                self.table.selectionModel().clearSelection()
                self.table.edit_from_end(self.model.index(row, 0))
                return

    @staticmethod
    def _kind_for_path(path: Path) -> str:
        return {".ico": "icon", ".bmp": "bitmap", ".cur": "cursor"}.get(
            path.suffix.casefold(), "rcdata"
        )

    def _choose_resource_path(self, index) -> None:
        """双击资源路径后选择文件并复制到项目资源目录。"""
        if self.document.path is None or not index.isValid():
            return
        # 路径列只读，但用户可能仍在编辑同一行的其他字段；先提交草稿，
        # 避免刷新资源表时丢失正在输入的内容。
        if not self.table.submit():
            return
        resource_id = self.model.node_id(index.row())
        resource = self.document.program.find_resource(resource_id)
        if resource is None:
            return
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "选择资源文件",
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
        relative_path = target.relative_to(self.document.path.parent).as_posix()
        if relative_path == resource.path:
            return
        if self.commands.update_field("resources", resource.id, "path", relative_path):
            self.refresh_from_document()
            self.document_changed.emit()

    def add_resource(self) -> None:
        if self.document.path is None:
            QMessageBox.information(self, "添加资源", "请先保存项目，再添加资源文件。")
            return
        current = self.table.currentIndex()
        insertion = current.row() + 1 if current.isValid() else len(self.document.program.resources)
        selected, _filter = QFileDialog.getOpenFileName(
            self, "添加资源文件", str(self.document.path.parent),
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
            name=target.stem, kind=self._kind_for_path(target),
            path=target.relative_to(self.document.path.parent).as_posix(),
            resource_id=str(numeric_id),
        )
        self.document.commit("添加资源", lambda program: program.resources.insert(insertion, resource))
        self.refresh_from_document()
        self.edit_resource_name_at_end(resource.id)
        self.document_changed.emit()

    def remove_selected_rows(self, node_ids: list[str]) -> None:
        ids = [node_id for node_id in node_ids if self.document.program.find_resource(node_id)]
        if not ids:
            return
        answer = QMessageBox.question(
            self, "删除资源", f"确定从项目移除选中的 {len(ids)} 项资源吗？\n资源文件将保留在磁盘上。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self.commands.delete_rows("resources", ids):
            self.refresh_from_document()
            self.document_changed.emit()

    def remove_selected(self) -> None:
        rows = self.table.selected_rows(include_current=True)
        self.remove_selected_rows([self.model.node_id(row) for row in rows])
