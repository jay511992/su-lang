from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly
from model.editor_settings import EditorSettings
from model.editor_symbols import collect_editor_symbols
from modules.code_formatter import trim_nonblank_line_ends
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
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
    breakpoint_requested = Signal(str, int)

    def __init__(self, document: ProjectDocument, node_id: str,
                 syntax_registry: SyntaxRegistry | None = None,
                 editor_settings: EditorSettings | None = None):
        super().__init__()
        self.document = document
        document.program.ensure_code_files()
        found = document.program.find_subroutine(node_id)
        code_file = document.program.find_code_file(node_id) or document.code_file_for_node(node_id)
        assembly: Assembly | None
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
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.editor_settings = (editor_settings or EditorSettings.defaults()).normalized()
        self.source_editor = CodeEditor(self.syntax_registry)
        self.source_editor.set_source_mapping_context(self.code_file_id)
        self.source_editor.apply_editor_settings(self.editor_settings)
        self.source_editor.setReadOnly(True)
        self.source_editor.delegate_history = True
        self.source_editor.history_requested.connect(self.history_requested)
        self.source_editor.setAccessibleName("当前代码文件源码")
        self.cpp_source_editor = CodeEditor(self.syntax_registry)
        self.cpp_source_editor.set_source_mapping_context(self.code_file_id)
        self.cpp_source_editor.apply_editor_settings(self.editor_settings)
        self.cpp_source_editor.setReadOnly(True)
        self.cpp_source_editor.setAccessibleName("当前代码文件 C++ 源码")
        self._cpp_source_ready = False
        self.source_baseline = self._serialize_for_mode("e_source")
        self._loading_source = False
        self._completion_source_key: tuple | None = None
        self._breakpoint_lines: set[int] = set()
        self._saved_assembly = assembly.to_dict()
        self._saved_source = self.source_baseline
        # 声明区保留表格；子程序正文使用普通代码编辑器。
        self.mode = "table"
        self.setObjectName("CodePage")
        self.structured = StructuredCodeEditor(
            document,
            assembly.id,
            self,
            self.syntax_registry,
            self.editor_settings,
            source_file_id=self.code_file_id,
            active_subroutine_id=self.subroutine_id,
            lazy_routines=True,
        )
        self.object_combo = QComboBox()
        self.member_combo = QComboBox()
        for combo, name in ((self.object_combo, "程序集导航"), (self.member_combo, "子程序导航")):
            combo.setAccessibleName(name)
            combo.setMinimumWidth(100)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
        header = QWidget()
        header.setObjectName("CodeNavigation")
        navigation = QHBoxLayout(header)
        navigation.setContentsMargins(8, 4, 8, 4)
        navigation.setSpacing(6)
        self.object_label = QLabel("程序集")
        self.member_label = QLabel("子程序")
        navigation.addWidget(self.object_label)
        navigation.addWidget(self.object_combo, 1)
        navigation.addWidget(self.member_label)
        navigation.addWidget(self.member_combo, 1)
        self.table_button = self._button("表格", lambda: self.set_mode("table"))
        self.source_button = self._button("易源码", lambda: self.set_mode("e_source"))
        self.cpp_source_button = self._button("C++源码", lambda: self.set_mode("cpp_source"))
        for button in (self.table_button, self.source_button, self.cpp_source_button):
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
        self.hint = QLabel("声明表格 · 正文代码编辑器")
        self.hint.setObjectName("MutedLabel")
        actions.addWidget(self.hint)
        self.error_label = QLabel()
        self.error_label.setObjectName("EditorError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.structured)
        self.source_stack = QStackedWidget()
        self.source_stack.addWidget(self.source_editor)
        self.source_stack.addWidget(self.cpp_source_editor)
        self.stack.addWidget(self.source_stack)
        self._load_source(self.source_baseline)
        self.source_editor.textChanged.connect(self._source_draft_changed)
        self.source_editor.cursorPositionChanged.connect(self.cursor_changed)
        self.source_editor.breakpoint_requested.connect(self._breakpoint_requested)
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
        self.structured.breakpoint_requested.connect(self._body_breakpoint_requested)
        self.refresh_navigation()
        self._refresh_completion_words()
        self._update_compact_layout()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_compact_layout()

    def _update_compact_layout(self) -> None:
        """在窄编辑区隐藏冗余标签，保证导航和视图切换仍完整可用。"""
        compact = self.width() < 720
        self.object_label.setVisible(not compact)
        self.member_label.setVisible(not compact)
        self.hint.setVisible(not compact)
        minimum_width = 72 if compact else 100
        self.object_combo.setMinimumWidth(minimum_width)
        self.member_combo.setMinimumWidth(minimum_width)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        """替换项目语法范围，并刷新高亮和补全数据。"""
        if registry is self.syntax_registry:
            return
        self.syntax_registry = registry
        self.source_editor.set_syntax_registry(registry)
        self.cpp_source_editor.set_syntax_registry(registry)
        self.structured.set_syntax_registry(registry)
        self._completion_source_key = None
        self._refresh_completion_words()

    def _refresh_completion_words(self) -> None:
        """从文档收集补全候选词，并同步项目符号的分类高亮。"""
        # 导航下拉框会在光标移动、表格选中等高频路径触发刷新。只有
        # 程序符号集合实际变化时才重建补全模型，避免反复解析头文件。
        symbol_key = tuple(
            (assembly.id, assembly.name,
             tuple((item.id, item.name) for item in assembly.global_variables),
             tuple(
                 (
                     item.id,
                     item.name,
                     tuple((member.id, member.name) for member in item.members),
                 )
                 for item in assembly.type_definitions
             ),
             tuple((routine.id, routine.name,
                    tuple((item.id, item.name) for item in routine.parameters),
                    tuple((item.id, item.name) for item in routine.variables))
                   for routine in assembly.subroutines))
            for assembly in self.document.program.assemblies
        )
        completion_key = (id(self.syntax_registry), symbol_key,
                          tuple((item.id, item.enabled, item.path, tuple(item.headers))
                                for item in self.document.program.module_references))
        if completion_key == self._completion_source_key:
            return
        self._completion_source_key = completion_key
        code_file = (
            self.document.program.find_code_file(self.code_file_id)
            if self.code_file_id
            else None
        )
        assembly_ids = set(code_file.assembly_ids) if code_file is not None else {self.assembly_id}
        source_routine_ids = {
            routine.id
            for assembly in self.document.program.assemblies
            if assembly.id in assembly_ids
            for routine in assembly.subroutines
        }
        source_symbols = collect_editor_symbols(
            self.document.program,
            routine_ids=source_routine_ids,
        )
        structured_symbols = {
            routine.id: collect_editor_symbols(
                self.document.program,
                routine_ids=(routine.id,),
            )
            for assembly in self.document.program.assemblies
            if assembly.id == self.assembly_id
            for routine in assembly.subroutines
        }
        # 支持库符号：从模块引用的头文件解析
        header_functions: set[str] = set()
        header_types: set[str] = set()
        header_constants: set[str] = set()
        for reference in self.document.program.module_references:
            if not reference.enabled or not reference.headers:
                continue
            from modules.header_parser import HeaderParser
            parser = HeaderParser()
            for header in reference.headers:
                from pathlib import Path
                header_path = Path(header)
                if not header_path.is_absolute() and reference.path:
                    header_path = Path(reference.path) / header_path
                if header_path.is_file():
                    try:
                        symbols = parser.parse_file(header_path)
                        header_functions.update(
                            name
                            for symbol in symbols.functions
                            for name in (symbol.name, symbol.display_name)
                            if name
                        )
                        header_types.update(
                            name
                            for symbol in symbols.types
                            for name in (symbol.name, symbol.display_name)
                            if name
                        )
                        header_constants.update(
                            name
                            for symbol in symbols.constants
                            for name in (symbol.name, symbol.display_name)
                            if name
                        )
                    except (OSError, ValueError):
                        pass
        external_symbols = {
            "library_functions": tuple(sorted(header_functions, key=str.casefold)),
            "library_types": tuple(sorted(header_types, key=str.casefold)),
            "constants": tuple(sorted(header_constants, key=str.casefold)),
        }
        self.source_editor.set_project_symbols(replace(source_symbols, **external_symbols))
        self.structured.set_project_symbols({
            routine_id: replace(symbols, **external_symbols)
            for routine_id, symbols in structured_symbols.items()
        })
        source_entries = list(self.syntax_registry.completion_entries())
        table_entries = list(
            self.syntax_registry.completion_entries(flow_source_prefix=False)
        )
        source_project_entries = self._symbol_completion_entries(source_symbols)
        structured_entries = {
            routine_id: (
                *table_entries,
                *self._symbol_completion_entries(symbols),
            )
            for routine_id, symbols in structured_symbols.items()
        }
        self.source_editor.set_completion_entries(
            [*source_entries, *source_project_entries]
        )
        self.structured.set_completion_entries(
            table_entries,
            structured_entries,
        )

    @staticmethod
    def _symbol_completion_entries(symbols) -> list[tuple]:
        """把已声明符号转换为带作用域分类的正文候选。"""
        categories = (
            (symbols.assemblies, "程序集", "项目"),
            (symbols.user_functions, "函数", "项目函数"),
            (symbols.user_types, "类型", "项目类型"),
            (symbols.parameters, "参数", "当前函数"),
            (symbols.local_variables, "局部变量", "当前函数"),
            (symbols.global_variables, "全局变量", "当前程序集"),
            (symbols.member_variables, "成员变量", "项目类型"),
        )
        entries: list[tuple] = []
        seen: set[tuple[str, str]] = set()
        for names, category, parent in categories:
            for name in names:
                value = str(name).strip()
                key = value, category
                if not value or key in seen:
                    continue
                seen.add(key)
                entries.append(
                    (
                        value,
                        value,
                        category,
                        f"已声明的{category}",
                        (value.casefold(),),
                        True,
                        parent,
                        value,
                    )
                )
        return entries

    def _breakpoint_requested(self, line: int) -> None:
        if line > 0:
            self.breakpoint_requested.emit(self.code_file_id, line)

    def set_breakpoint_lines(self, lines: set[int] | list[int]) -> None:
        self._breakpoint_lines = {int(line) for line in lines if int(line) > 0}
        self.source_editor.set_breakpoint_lines(self._breakpoint_lines)
        ranges = self.document.get_statement_line_ranges(self.code_file_id)
        offsets = {
            statement_id: {line - start for line in self._breakpoint_lines if start <= line <= end}
            for statement_id, (start, end) in ranges.items()
        }
        self.structured.set_statement_breakpoints(offsets)

    def _refresh_source_breakpoint_markers(self) -> None:
        self.source_editor.set_breakpoint_lines([])

    def _body_breakpoint_requested(self, subroutine_id: str, local_line: int) -> None:
        if local_line < 1:
            return
        try:
            # The editor's pending body must be committed before statement IDs
            # and canonical file line ranges can be used for a breakpoint.
            self.sync()
            routine = self.document.get_subroutine(subroutine_id)
            ranges = self.document.get_statement_line_ranges(self.code_file_id)
            first_line = 1
            for statement in routine.statements:
                count = max(1, len(self.document.serializer.statement_source(statement).split("\n")))
                if first_line <= local_line < first_line + count:
                    source_range = ranges.get(statement.id)
                    if source_range is not None:
                        line = min(source_range[0] + local_line - first_line, source_range[1])
                        self.breakpoint_requested.emit(self.code_file_id, line)
                    return
                first_line += count
        except (KeyError, ValueError) as error:
            self.show_error(str(error))

    def request_current_breakpoint(self) -> None:
        """按当前视图的光标位置请求断点，并统一换算为易源码文件行号。"""
        if self.mode == "cpp_source":
            return
        editor = self.current_editor()
        if editor is None:
            return
        block_number = editor.textCursor().blockNumber()
        if self.mode == "table":
            local_line = (
                editor.source_line_number(block_number)
                - editor.source_line_number(0)
                + 1
            )
            self._body_breakpoint_requested(self.subroutine_id, local_line)
            return
        self.breakpoint_requested.emit(
            self.code_file_id,
            editor.source_line_number(block_number),
        )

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
    def editor(self) -> CodeEditor:
        return self.source_editor

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """把全局编辑器设置同步到源码和表格正文编辑器。"""
        self.editor_settings = settings.normalized()
        self.source_editor.apply_editor_settings(self.editor_settings)
        self.cpp_source_editor.apply_editor_settings(self.editor_settings)
        self.structured.apply_editor_settings(self.editor_settings)

    def _source_draft_changed(self) -> None:
        if not self._loading_source:
            self._refresh_source_breakpoint_markers()
            self.draft_changed.emit()
            self.cursor_changed.emit()

    @property
    def has_source_drafts(self) -> bool:
        # 易源码由结构化正文实时生成，只作为映射和编译结果查看。
        return False

    @property
    def has_pending(self) -> bool:
        return self.structured.pending

    @property
    def is_modified(self) -> bool:
        assembly = self.structured.commands.snapshot()
        return self.has_pending or assembly.to_dict() != self._saved_assembly

    def mark_saved(self) -> None:
        self._saved_assembly = self.structured.commands.snapshot().to_dict()
        self._saved_source = self.source_editor.toPlainText()
        self.source_baseline = self._saved_source
        self.source_editor.document().setModified(False)

    def show_error(self, message: str) -> None:
        # 同一次模型校验可能在多个残留结构行上生成完全相同的提示。
        # 错误栏按内容合并并保留出现次数，避免用户看到无法区分的重复行。
        lines = [line.strip() for line in str(message).splitlines() if line.strip()]
        counts: dict[str, int] = {}
        for line in lines:
            counts[line] = counts.get(line, 0) + 1
        normalized = "\n".join(
            line if count == 1 else f"{line}（{count} 处）"
            for line, count in counts.items()
        ) or str(message)
        self.error_label.setText(normalized)
        self.error_label.show()
        self.validation_failed.emit(normalized)

    def clear_error(self) -> None:
        self.error_label.clear()
        self.error_label.hide()

    def _on_structure_changed(self) -> None:
        self.clear_error()
        self._load_source(self._serialize_for_mode("e_source"))
        self._invalidate_cpp_source()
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
        self.source_button.setEnabled(bool(self.code_file_id))
        self._refresh_completion_words()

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
        self.structured.activate(node_id)
        self.source_stack.setCurrentWidget(self.cpp_source_editor if self.mode == "cpp_source" else self.source_editor)
        if focus:
            if self.mode == "e_source":
                self.source_editor.setFocus()
            elif self.mode == "cpp_source":
                self.cpp_source_editor.setFocus()
            else:
                self.structured.focus_subroutine(node_id)
        self.refresh_navigation()
        self.selection_changed.emit("subroutine", node_id)
        self.cursor_changed.emit()

    def set_mode(self, mode: str) -> bool:
        if mode == "source":
            mode = "e_source"
        if mode not in {"table", "e_source", "cpp_source"}:
            raise ValueError("未知的代码编辑模式")
        try:
            # 模式按钮允许重复点击。即使当前已经处于易源码或 C++ 源码页，
            # 也要重新提交表格草稿并生成只读视图，避免继续显示切换前缓存。
            self.sync()
        except (ValueError, KeyError) as error:
            self.show_error(str(error))
            self.table_button.setChecked(self.mode == "table")
            self.source_button.setChecked(self.mode == "e_source")
            self.cpp_source_button.setChecked(self.mode == "cpp_source")
            return False
        self._show_mode(mode)
        self.set_breakpoint_lines(self._breakpoint_lines)
        self.clear_error()
        return True

    def _show_mode(self, mode: str) -> None:
        self.mode = mode
        self.stack.setCurrentWidget(self.structured if mode == "table" else self.source_stack)
        self.table_button.setChecked(mode == "table")
        self.source_button.setChecked(mode == "e_source")
        self.cpp_source_button.setChecked(mode == "cpp_source")
        for button in (self.add_parameter_button, self.add_variable_button, self.more_button):
            button.setEnabled(mode == "table")
        self.hint.setText({"table": "声明表格 · 正文代码编辑器", "e_source": "易语言源码查看 · 由结构生成", "cpp_source": "C++源码查看 · 由结构生成"}[mode])
        if mode == "e_source":
            self.source_stack.setCurrentWidget(self.source_editor)
            self.source_editor.setFocus()
        elif mode == "cpp_source":
            if not self._cpp_source_ready:
                self._refresh_cpp_source()
            self.source_stack.setCurrentWidget(self.cpp_source_editor)
            self.cpp_source_editor.setFocus()
        else:
            self.structured.focus_subroutine(self.subroutine_id)
        self.refresh_navigation()
        self.cursor_changed.emit()

    def read_source(self) -> str:
        return self.source_editor.toPlainText()

    def _serialize_for_mode(self, mode: str) -> str:
        program = self.document.snapshot()
        return self.document.serializer.serialize_code_file(program, self.code_file_id)

    def _generate_cpp_source(self) -> str:
        """生成当前代码文件对应的真实 C++ 编译源码，不写入磁盘。"""
        program = self.document.snapshot()
        root = self.document.path.parent.resolve() if self.document.path else Path.cwd().resolve()
        configuration = self.document.get_build_configuration()
        output_root, _build_root = configuration.resolve_directories(root)
        generated = CppGenerator().generate_code_file(
            program,
            self.code_file_id,
            root,
            output_root,
        )
        return generated.content

    def _refresh_cpp_source(self) -> None:
        text = self._generate_cpp_source()
        self.cpp_source_editor.setPlainText(text)
        self.cpp_source_editor.document().setModified(False)
        self._cpp_source_ready = True

    def _invalidate_cpp_source(self) -> None:
        """标记 C++ 预览过期，切换到预览页时再生成。"""
        self._cpp_source_ready = False

    def write_source(self, source: str, *, validate: bool = True) -> None:
        self.structured.submit()
        self.document.write_code_file_source(self.code_file_id, source, validate=validate)
        self._load_source(self._serialize_for_mode("e_source"))
        self.refresh_from_document()
        self.document_changed.emit()

    def format_code(self) -> bool:
        """格式化当前模式正文；表格模式只处理当前子程序。"""
        if self.mode == "table":
            editor = self.current_editor()
            return bool(editor and editor.format_code())
        return False

    def sync(self, *, validate: bool = True) -> None:
        before = self.document.snapshot().to_dict()
        # 参数为公共保存接口兼容项；表格提交自身已执行字段和正文校验。
        _ = validate
        # 表格声明和正文是唯一编辑来源；两种源码页都只显示结构序列化结果。
        self.structured.submit()
        canonical = self._serialize_for_mode("e_source")
        self._load_source(canonical)
        self._invalidate_cpp_source()
        if self.document.snapshot().to_dict() != before:
            self.document_changed.emit()
        self.refresh_from_document()
        self.clear_error()

    def _load_source(self, source: str) -> None:
        self._loading_source = True
        try:
            cleaned = trim_nonblank_line_ends(source)
            if cleaned != self.source_editor.toPlainText():
                position = self.source_editor.textCursor().position()
                self.source_editor.setPlainText(cleaned)
                cursor = self.source_editor.textCursor()
                cursor.setPosition(min(position, self.source_editor.document().characterCount() - 1))
                self.source_editor.setTextCursor(cursor)
            self.source_editor.document().clearUndoRedoStacks()
            self.source_editor.document().setModified(False)
            # 保留存储层原文作为并发校验基线；若载入时清理了尾随空白，
            # 编辑器会形成一个可保存的规范化草稿。
            self.source_baseline = source
        finally:
            self._loading_source = False

    def refresh_from_document(self) -> None:
        self.structured.refresh()
        assembly = next((node for node in self.document.program.assemblies if node.id == self.assembly_id), None)
        if assembly is None:
            code_file = self.document.get_code_file(self.code_file_id)
            assembly = next((node for node in self.document.program.assemblies if node.id in code_file.assembly_ids), None)
            if assembly is not None:
                self.assembly_id = assembly.id
        if self.subroutine_id and self.document.program.find_subroutine(self.subroutine_id) is None:
            self.subroutine_id = assembly.subroutines[0].id if assembly and assembly.subroutines else ""
        self._load_source(self._serialize_for_mode("e_source"))
        self.structured.active_id = self.subroutine_id
        if self.mode in {"e_source", "cpp_source"}:
            self.source_stack.setCurrentWidget(
                self.cpp_source_editor if self.mode == "cpp_source" else self.source_editor
            )
        self.refresh_navigation()
        self._invalidate_cpp_source()
        self.set_breakpoint_lines(self._breakpoint_lines)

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
        if self.mode == "e_source":
            return self.source_editor
        if self.mode == "cpp_source":
            return self.cpp_source_editor
        block = self.structured.blocks.get(self.subroutine_id)
        return block.body if block else None

    def clipboard_action(self, action: str) -> None:
        table = self.active_table(True)
        target = table or self.current_editor()
        if target:
            getattr(target, action)()

    def rename_at_cursor(self) -> None:
        """重命名光标处的标识符，替换源码中所有出现。"""
        editor = self.current_editor()
        if editor is None or editor.isReadOnly():
            return
        old = editor.word_at_cursor()
        if not old:
            return
        new, accepted = QInputDialog.getText(self, "重命名标识符", f"将“{old}”重命名为：", text=old)
        if not accepted or not new or new == old:
            return
        count = editor.rename_word(old, new)
        if count:
            self.show_error(f"已替换 {count} 处“{old}”为“{new}”")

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
        self.source_editor.stop_deferred_updates()
        self.structured.stop_timers()
        tables = list(self.structured.tables.values()) + [table for block in self.structured.blocks.values() for table in block.tables.values()]
        for table in tables:
            table.cell_delegate.cancel()
