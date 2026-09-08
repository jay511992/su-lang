from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from model.ast import Statement, Subroutine
from state.document import ProjectDocument
from ui.code_editor import CodeEditor
from ui.structured_editor import StructuredCodeEditor
from ui.table_view import StructureTableView


class CodePage(QWidget):
    navigate_requested = Signal(str)
    document_changed = Signal()
    draft_changed = Signal()
    selection_changed = Signal(str, str)
    cursor_changed = Signal()
    validation_failed = Signal(str)
    history_requested = Signal(bool)

    def __init__(self, document: ProjectDocument, node_id: str):
        super().__init__()
        self.document = document
        document.program.ensure_code_files()
        found = document.program.find_subroutine(node_id)
        code_file = document.program.find_code_file(node_id) or document.code_file_for_node(node_id)
        if found:
            assembly = found[0]
        elif code_file is not None:
            assembly = next((node for node in document.program.assemblies if node.id in code_file.assembly_ids), None)
        else:
            assembly = next((node for node in document.program.assemblies if node.id == node_id), None)
        if assembly is None:
            raise KeyError(f"找不到代码页：{node_id}")
        if code_file is None:
            code_file = document.program.code_file_for_assembly(assembly.id)
        self.code_file_id = code_file.id if code_file is not None else ""
        self.assembly_id = assembly.id
        self.subroutine_id = found[1].id if found else (assembly.subroutines[0].id if assembly.subroutines else "")
        self.source_editors: dict[str, CodeEditor] = {}
        self.source_baselines: dict[str, str] = {}
        self._loading_source = False
        self._saved_assembly = assembly.to_dict()
        self.mode = "table"
        self.setObjectName("CodePage")
        self.structured = StructuredCodeEditor(document, assembly.id, self)
        self.object_combo = QComboBox()
        self.member_combo = QComboBox()
        for combo, name in ((self.object_combo, "程序集导航"), (self.member_combo, "子程序导航")):
            combo.setAccessibleName(name)
            combo.setMinimumWidth(100)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
        header = QWidget()
        header.setObjectName("CodeNavigation")
        navigation = QHBoxLayout(header)
        navigation.setContentsMargins(8, 4, 8, 4)
        navigation.setSpacing(6)
        navigation.addWidget(QLabel("程序集"))
        navigation.addWidget(self.object_combo, 1)
        navigation.addWidget(QLabel("子程序"))
        navigation.addWidget(self.member_combo, 1)
        self.table_button = self._button("表格", lambda: self.set_mode("table"))
        self.source_button = self._button("源码", lambda: self.set_mode("source"))
        for button in (self.table_button, self.source_button):
            button.setCheckable(True)
            navigation.addWidget(button)
        self.table_button.setChecked(True)

        tools = QWidget()
        tools.setObjectName("CodeActions")
        actions = QHBoxLayout(tools)
        actions.setContentsMargins(8, 1, 8, 1)
        actions.setSpacing(2)
        self.add_routine_button = self._button("+ 子程序", self.add_subroutine)
        self.add_parameter_button = self._button("+ 参数", lambda: self.add_row("parameters"))
        self.add_variable_button = self._button("+ 变量", lambda: self.add_row("variables"))
        for button in (self.add_routine_button, self.add_parameter_button, self.add_variable_button):
            actions.addWidget(button)
        self.more_button = self._button("更多", lambda: None)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(self.more_button)
        more_menu.addAction("添加全局变量", lambda: self.add_row("global_variables"))
        more_menu.addSeparator()
        more_menu.addAction("删除选中声明行  Ctrl+Delete", self.delete_selected_row)
        more_menu.addAction("上移选中行  Alt+↑", lambda: self.move_selected_row(-1))
        more_menu.addAction("下移选中行  Alt+↓", lambda: self.move_selected_row(1))
        more_menu.addSeparator()
        more_menu.addAction("删除当前子程序…", self.delete_subroutine)
        self.more_button.setMenu(more_menu)
        actions.addWidget(self.more_button)
        actions.addStretch(1)
        self.hint = QLabel("双击 / F2 编辑 · Tab 下一格")
        self.hint.setObjectName("MutedLabel")
        actions.addWidget(self.hint)
        self.error_label = QLabel()
        self.error_label.setObjectName("EditorError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.structured)
        self.source_stack = QStackedWidget()
        self.stack.addWidget(self.source_stack)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        layout.addWidget(tools)
        layout.addWidget(self.error_label)
        layout.addWidget(self.stack, 1)
        self.object_combo.activated.connect(self._navigate_assembly)
        self.member_combo.activated.connect(self._navigate_subroutine)
        self.structured.document_changed.connect(self._on_structure_changed)
        self.structured.draft_changed.connect(self.draft_changed)
        self.structured.validation_failed.connect(self.show_error)
        self.structured.node_selected.connect(self.selection_changed)
        self.structured.cursor_changed.connect(self.cursor_changed)
        self.structured.active_changed.connect(self._active_changed)
        self.structured.history_requested.connect(self.history_requested)
        self.refresh_navigation()
    @staticmethod
    def _button(text: str, callback) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.clicked.connect(callback)
        return button

    @property
    def page_name(self) -> str:
        code_file = self.document.program.find_code_file(self.code_file_id) if self.code_file_id else None
        if code_file is not None:
            return code_file.name
        assembly = next((node for node in self.document.program.assemblies if node.id == self.assembly_id), None)
        return assembly.name if assembly else "已删除代码文件"

    @property
    def editor(self) -> CodeEditor | None:
        return self._source_editor(self.subroutine_id) if self.subroutine_id else None

    def _source_editor(self, node_id: str) -> CodeEditor:
        if node_id not in self.source_editors:
            editor = CodeEditor()
            editor.delegate_history = True
            editor.history_requested.connect(self.history_requested)
            editor.setAccessibleName("当前子程序源码")
            source = self.document.read_subroutine_source(node_id)
            editor.setPlainText(source)
            editor.document().setModified(False)
            self.source_baselines[node_id] = source
            self.source_editors[node_id] = editor
            self.source_stack.addWidget(editor)
            editor.textChanged.connect(self._source_draft_changed)
            editor.cursorPositionChanged.connect(self.cursor_changed)
        return self.source_editors[node_id]

    def _source_draft_changed(self) -> None:
        if not self._loading_source:
            editor = self.sender()
            if self.mode == "table" and editor in self.source_editors.values():
                self.subroutine_id = next(node_id for node_id, source_editor in self.source_editors.items() if source_editor is editor)
                self._show_mode("source")
            self.draft_changed.emit()

    @property
    def has_source_drafts(self) -> bool:
        return any(editor.toPlainText() != self.source_baselines[node_id]
                   for node_id, editor in self.source_editors.items())

    @property
    def has_pending(self) -> bool:
        return self.has_source_drafts or self.structured.pending

    @property
    def is_modified(self) -> bool:
        assembly = self.structured.commands.snapshot()
        return self.has_pending or assembly.to_dict() != self._saved_assembly

    def mark_saved(self) -> None:
        self._saved_assembly = self.structured.commands.snapshot().to_dict()

    def show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()
        self.validation_failed.emit(message)

    def clear_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()

    def _on_structure_changed(self) -> None:
        self.clear_error()
        self.refresh_navigation()
        self.document_changed.emit()

    def refresh_navigation(self) -> None:
        assembly = next((node for node in self.document.program.assemblies if node.id == self.assembly_id), None)
        with QSignalBlocker(self.object_combo), QSignalBlocker(self.member_combo):
            self.object_combo.clear()
            self.member_combo.clear()
            for node in self.document.program.assemblies:
                self.object_combo.addItem(node.name, node.id)
            self.object_combo.setCurrentIndex(self.object_combo.findData(self.assembly_id))
            if assembly:
                for member in assembly.subroutines:
                    self.member_combo.addItem(member.name, member.id)
                self.member_combo.setCurrentIndex(self.member_combo.findData(self.subroutine_id))
                self.object_combo.setToolTip(assembly.name)
                self.member_combo.setToolTip(self.member_combo.currentText())
        self.source_button.setEnabled(bool(self.subroutine_id))

    def _navigate_assembly(self, index: int) -> None:
        node_id = self.object_combo.itemData(index)
        if node_id and node_id != self.assembly_id:
            self.navigate_requested.emit(node_id)
        self.refresh_navigation()

    def _navigate_subroutine(self, index: int) -> None:
        node_id = self.member_combo.itemData(index)
        if node_id:
            self.select_subroutine(node_id)

    def _active_changed(self, node_id: str) -> None:
        changed = self.subroutine_id != node_id
        self.subroutine_id = node_id
        self.refresh_navigation()
        if changed:
            self.selection_changed.emit("subroutine" if node_id else "assembly", node_id or self.assembly_id)

    def select_subroutine(self, node_id: str, focus: bool = True) -> None:
        found = self.document.program.find_subroutine(node_id)
        if found is None or found[0].id != self.assembly_id:
            raise KeyError("子程序不属于当前代码页")
        self.subroutine_id = node_id
        self.structured.active_id = node_id
        if self.mode == "source":
            editor = self._source_editor(node_id)
            self.source_stack.setCurrentWidget(editor)
            if focus:
                editor.setFocus()
        elif focus:
            self.structured.focus_subroutine(node_id)
        self.refresh_navigation()
        self.selection_changed.emit("subroutine", node_id)
        self.cursor_changed.emit()

    def set_mode(self, mode: str) -> bool:
        if mode not in {"table", "source"}:
            raise ValueError("未知的代码编辑模式")
        if mode == self.mode:
            self.table_button.setChecked(mode == "table")
            self.source_button.setChecked(mode == "source")
            return True
        try:
            self.sync()
            if mode == "source" and not self.subroutine_id:
                raise ValueError("请先新建子程序")
        except (ValueError, KeyError) as error:
            self.show_error(str(error))
            self.table_button.setChecked(self.mode == "table")
            self.source_button.setChecked(self.mode == "source")
            return False
        self._show_mode(mode)
        self.clear_error()
        return True

    def _show_mode(self, mode: str) -> None:
        self.mode = mode
        self.stack.setCurrentWidget(self.structured if mode == "table" else self.source_stack)
        self.table_button.setChecked(mode == "table")
        self.source_button.setChecked(mode == "source")
        for button in (self.add_parameter_button, self.add_variable_button, self.more_button):
            button.setEnabled(mode == "table")
        self.hint.setText("双击 / F2 编辑 · Tab 下一格" if mode == "table" else "当前子程序源码 · 切换时校验")
        if mode == "source" and self.subroutine_id:
            self.source_stack.setCurrentWidget(self.editor)
            self.editor.setFocus()
        elif mode == "table":
            self.structured.focus_subroutine(self.subroutine_id)
        self.refresh_navigation()
        self.cursor_changed.emit()

    def read_source(self) -> str:
        if not self.subroutine_id:
            return ""
        editor = self.source_editors.get(self.subroutine_id)
        if editor is not None and editor.toPlainText() != self.source_baselines[self.subroutine_id]:
            return editor.toPlainText()
        block = self.structured.blocks.get(self.subroutine_id)
        if block and block.body.pending:
            routine = Subroutine.from_dict(self.document.get_subroutine(self.subroutine_id).to_dict())
            routine.statements = [Statement(text=line) for line in block.body.toPlainText().split("\n")]
            return self.document.serializer.serialize_subroutine(routine, self.page_name)
        return self.document.read_subroutine_source(self.subroutine_id)

    def write_source(self, source: str) -> None:
        if not self.subroutine_id:
            raise ValueError("当前没有选中的子程序")
        self.sync()
        self.document.write_subroutine_source(self.subroutine_id, source)
        self.refresh_from_document()
        self.document_changed.emit()

    def sync(self) -> None:
        self.structured.submit()
        updates = {}
        for node_id, editor in self.source_editors.items():
            source = editor.toPlainText()
            baseline = self.source_baselines[node_id]
            if source == baseline:
                continue
            if self.document.read_subroutine_source(node_id) != baseline:
                raise ValueError("源码对应的结构已变化；草稿仍保留，请先核对后再同步")
            updates[node_id] = source
        changed = self.document.write_subroutine_sources(updates)
        for node_id in updates:
            self._load_source(node_id, self.document.read_subroutine_source(node_id))
        if changed:
            self.document_changed.emit()
        self.refresh_from_document()
        self.clear_error()

    def _load_source(self, node_id: str, source: str) -> None:
        editor = self.source_editors[node_id]
        self._loading_source = True
        try:
            if source != editor.toPlainText():
                position = editor.textCursor().position()
                editor.setPlainText(source)
                cursor = editor.textCursor()
                cursor.setPosition(min(position, editor.document().characterCount() - 1))
                editor.setTextCursor(cursor)
            editor.document().clearUndoRedoStacks()
            editor.document().setModified(False)
            self.source_baselines[node_id] = source
        finally:
            self._loading_source = False

    def refresh_from_document(self) -> None:
        self.structured.refresh()
        ids = set(self.structured.blocks)
        if self.subroutine_id not in ids:
            self.subroutine_id = next(iter(self.structured.blocks), "")
        for node_id in list(self.source_editors):
            editor = self.source_editors[node_id]
            if node_id not in ids:
                self.source_stack.removeWidget(editor)
                editor.deleteLater()
                del self.source_editors[node_id]
                del self.source_baselines[node_id]
            elif editor.toPlainText() == self.source_baselines[node_id]:
                source = self.document.read_subroutine_source(node_id)
                if source != self.source_baselines[node_id]:
                    self._load_source(node_id, source)
        self.structured.active_id = self.subroutine_id
        if self.mode == "source":
            if self.subroutine_id:
                self.source_stack.setCurrentWidget(self.editor)
            else:
                self._show_mode("table")
        self.refresh_navigation()

    def add_subroutine(self) -> None:
        try:
            self.sync()
            node_id = self.structured.add_subroutine()
            self.subroutine_id = node_id
            self.set_mode("table")
            self.select_subroutine(node_id)
        except (ValueError, KeyError) as error:
            self.show_error(str(error))

    def add_row(self, section: str) -> None:
        try:
            if self.set_mode("table"):
                self.structured.add_row(section)
        except (ValueError, KeyError) as error:
            self.show_error(str(error))

    def delete_subroutine(self) -> None:
        if not self.subroutine_id:
            return
        name = self.document.get_subroutine(self.subroutine_id).name
        answer = QMessageBox.question(self, "删除子程序", f"删除子程序“{name}”及其参数、变量和代码？可通过撤销恢复。",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.sync()
                self.structured.delete_subroutine(self.subroutine_id)
            except (ValueError, KeyError) as error:
                self.show_error(str(error))

    def active_table(self, fallback: bool = False) -> StructureTableView | None:
        focused = QApplication.focusWidget()
        while focused is not None and focused is not self:
            if isinstance(focused, StructureTableView):
                return focused
            focused = focused.parentWidget()
        return self.structured.last_table if fallback and self.mode == "table" else None

    def delete_selected_row(self) -> None:
        table = self.active_table(True)
        if table and table.model().section not in {"assembly", "declaration"}:
            table.delete_selected()

    def move_selected_row(self, direction: int) -> None:
        table = self.active_table(True)
        if table and table.model().section not in {"assembly", "declaration"}:
            table.move_selected(direction)

    def current_editor(self) -> CodeEditor | None:
        if self.mode == "source":
            return self.editor
        block = self.structured.blocks.get(self.subroutine_id)
        return block.body if block else None

    def clipboard_action(self, action: str) -> None:
        table = self.active_table(True)
        target = table or self.current_editor()
        if target:
            getattr(target, action)()

    def cursor_text(self) -> str:
        table = self.active_table()
        if table and table.currentIndex().isValid():
            index = table.currentIndex()
            return f"{table.accessibleName()} · 行 {index.row() + 1}，列 {index.column() + 1}"
        editor = self.current_editor()
        if editor:
            cursor = editor.textCursor()
            return f"行 {editor.display_line_number(cursor.blockNumber())}，列 {cursor.positionInBlock() + 1}"
        return "未选中子程序"

    def shutdown(self) -> None:
        self.blockSignals(True)
        self.structured.stop_timers()
        tables = list(self.structured.tables.values()) + [table for block in self.structured.blocks.values() for table in block.tables.values()]
        for table in tables:
            table.cell_delegate.cancel()
