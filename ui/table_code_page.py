"""表格代码页公共模块：文件类型决定布局，页面交互只维护一份。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from compiler.cpp_generator import CppGenerator
from model.editor_settings import EditorSettings
from model.editor_symbols import collect_editor_symbols
from modules.code_formatter import trim_nonblank_line_ends
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from state.document import ProjectDocument
from ui.code_editor import CodeEditor

if TYPE_CHECKING:
    from ui.table_view import StructureTableView


@dataclass(frozen=True, slots=True)
class TableCodePageProfile:
    """文件类型对应的表格布局；源码解析仍由文档与序列化器负责。"""

    file_kind: str
    title: str
    table_hint: str
    sections: tuple[str, ...]


TABLE_CODE_PAGE_PROFILES = MappingProxyType({
    "code": TableCodePageProfile(
        "code", "代码", "声明表格 · 正文代码编辑器",
        ("assembly", "declaration", "parameters", "variables", "statements"),
    ),
    "globals": TableCodePageProfile(
        "globals", "全局变量", "全局变量声明表格", ("global_variables",),
    ),
    "types": TableCodePageProfile(
        "types", "数据类型", "数据类型声明表格", ("type_definitions", "members"),
    ),
    "resources": TableCodePageProfile(
        "resources", "资源", "资源文件表格", ("resources",),
    ),
})


class TableCodePage(QWidget):
    """统一页面外壳，子类只提供结构布局、提交和导航钩子。"""

    source_baseline: str

    navigate_requested = Signal(str)
    document_changed = Signal()
    # 声明页可提示主窗口跳过无变化的导航树重建。
    navigation_changed = Signal(bool)
    draft_changed = Signal()
    selection_changed = Signal(str, str)
    cursor_changed = Signal()
    validation_failed = Signal(str)
    history_requested = Signal(bool)
    breakpoint_requested = Signal(str, int)
    mode_changed = Signal()

    def __init__(
        self,
        document: ProjectDocument,
        code_file_id: str,
        parent=None,
        *,
        syntax_registry: SyntaxRegistry | None = None,
        editor_settings: EditorSettings | None = None,
        defer_source_load: bool = False,
    ):
        super().__init__(parent)
        self.document = document
        self.code_file_id = code_file_id
        self.profile = self.profile_for_kind(document.get_code_file(code_file_id).file_kind)
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.editor_settings = (editor_settings or EditorSettings.defaults()).normalized()
        self.mode = "table"
        self.last_error = ""
        self._context_menu_widgets: set[QWidget] = set()
        self._loading_source = False
        self._cpp_source_ready = False
        self._switching_mode = False
        self.source_editor = CodeEditor(self.syntax_registry)
        # C++ 预览不加载 SuLang 符号和流程线，避免大文件的额外布局开销。
        self.cpp_source_editor = CodeEditor(SyntaxRegistry(), show_flow_guides=False, language="cpp")
        for editor, name in (
            (self.source_editor, f"当前{self.profile.title}文件易源码"),
            (self.cpp_source_editor, f"当前{self.profile.title}文件 C++ 源码"),
        ):
            editor.set_source_mapping_context(code_file_id)
            editor.apply_editor_settings(self.editor_settings)
            editor.setReadOnly(True)
            editor.setAccessibleName(name)
            editor.delegate_history = True
            editor.history_requested.connect(self.history_requested)
            editor.cursorPositionChanged.connect(self.cursor_changed)
        # 表格页首次打开默认显示表格，易源码预览按需读取；大型项目中
        # 这里若立即序列化整个代码文件，会在创建第一个页面时阻塞界面。
        self._source_deferred = bool(defer_source_load)
        self.source_baseline = "" if self._source_deferred else document.read_code_file_source(code_file_id)
        if not self._source_deferred:
            self._load_source(self.source_baseline)

    @classmethod
    def create_for_file(
        cls, document: ProjectDocument, code_file_id: str, parent=None,
        *, syntax_registry: SyntaxRegistry | None = None,
        editor_settings: EditorSettings | None = None,
        defer_source_load: bool = False,
    ) -> TableCodePage:
        """统一创建入口；资源的二进制导入编辑仍由资源页负责。"""
        profile = cls.profile_for_kind(document.get_code_file(code_file_id).file_kind)
        if profile.file_kind == "code":
            from ui.code_page import CodePage

            return CodePage(
                document,
                code_file_id,
                syntax_registry,
                editor_settings,
                parent=parent,
                defer_source_load=defer_source_load,
            )
        if profile.file_kind == "resources":
            from ui.resource_editor import ResourceEditorPage

            return ResourceEditorPage(
                document,
                parent,
                syntax_registry=syntax_registry,
                editor_settings=editor_settings,
                defer_source_load=defer_source_load,
            )
        from ui.declaration_file_page import DeclarationFilePage

        return DeclarationFilePage(
            document, code_file_id, parent,
            syntax_registry=syntax_registry, editor_settings=editor_settings,
            defer_source_load=defer_source_load,
        )

    @staticmethod
    def profile_for_kind(file_kind: str) -> TableCodePageProfile:
        try:
            return TABLE_CODE_PAGE_PROFILES[file_kind]
        except KeyError as error:
            raise ValueError(f"不支持的表格代码文件类型：{file_kind}") from error

    @property
    def file_kind(self) -> str:
        return self.profile.file_kind

    @property
    def page_name(self) -> str:
        code_file = self.document.program.find_code_file(self.code_file_id)
        return code_file.name if code_file is not None else "已删除代码文件"

    def mark_saved(self) -> None:
        """保存后由具体编辑器记录快照；声明页无需额外快照。"""

    @property
    def is_modified(self) -> bool:
        """返回页面是否仍有未提交的表格编辑。"""
        return bool(self.has_pending)

    def refresh_navigation(self) -> None:
        """布局可按需刷新文件内导航；公共生命周期不依赖具体页面类。"""

    @staticmethod
    def _button(text: str, callback) -> QToolButton:
        button = QToolButton()
        button.setText(text)
        button.clicked.connect(callback)
        return button

    def _create_mode_bar(self) -> QWidget:
        """视图切换统一放到编辑区底部，顶部直接显示表格内容。"""
        bar = QWidget()
        bar.setObjectName("CodeModes")
        navigation = QHBoxLayout(bar)
        navigation.setContentsMargins(8, 4, 8, 4)
        navigation.setSpacing(6)
        self.table_button = self._button("表格", lambda: self.set_mode("table"))
        self.source_button = self._button("易源码", lambda: self.set_mode("e_source"))
        self.cpp_source_button = self._button("C++源码", lambda: self.set_mode("cpp_source"))
        for button in (self.table_button, self.source_button, self.cpp_source_button):
            button.setCheckable(True)
            navigation.addWidget(button)
        self.table_button.setChecked(True)
        navigation.addStretch(1)
        return bar

    def _install_content(self, table_content: QWidget) -> None:
        """把具体绘制器放入公共页面，并统一创建预览和底部视图切换。"""
        self.table_content = table_content
        self.source_stack = QStackedWidget()
        self.source_stack.addWidget(self.source_editor)
        self.source_stack.addWidget(self.cpp_source_editor)
        self.stack = QStackedWidget()
        self.stack.addWidget(table_content)
        self.stack.addWidget(self.source_stack)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.stack, 1)
        layout.addWidget(self._create_mode_bar())
        self._register_context_menu_widget(self)
        self._register_context_menu_widget(self.stack)
        self._register_context_menu_descendants(self.source_stack)

    @staticmethod
    def normalize_mode(mode: str) -> str:
        mode = "e_source" if mode == "source" else mode
        if mode not in {"table", "e_source", "cpp_source"}:
            raise ValueError("未知的代码编辑模式")
        return mode

    def set_mode(self, mode: str) -> bool:
        """公共切换流程；校验或生成失败时保留当前视图。"""
        mode = self.normalize_mode(mode)
        self._switching_mode = True
        try:
            self._prepare_mode(mode)
            if mode == "e_source":
                self._load_source(self._serialize_for_mode(mode))
                self._source_deferred = False
            elif mode == "cpp_source" and not self._cpp_source_ready:
                self._refresh_cpp_source()
        except (OSError, ValueError, KeyError) as error:
            self.show_error(str(error))
            self._update_mode_buttons()
            return False
        finally:
            self._switching_mode = False
        self.mode = mode
        self.stack.setCurrentWidget(self.table_content if mode == "table" else self.source_stack)
        if mode != "table":
            editor = self.current_editor()
            if editor is not None:
                self.source_stack.setCurrentWidget(editor)
                editor.setFocus()
        self._update_mode_buttons()
        self.clear_error()
        self._after_mode_changed()
        self.mode_changed.emit()
        self.cursor_changed.emit()
        return True

    def _prepare_mode(self, mode: str) -> None:
        self.sync()

    def _after_mode_changed(self) -> None:
        """由具体布局更新导航、断点和工具按钮。"""

    def show_code_file(self) -> None:
        """保持当前视图，展示完整文件；布局钩子仅处理表格内的折叠。"""
        if self.mode == "table":
            self._show_all_table_content()
        elif self.mode == "e_source":
            self._load_source(self._serialize_for_mode("e_source"))
        elif self.mode == "cpp_source" and not self._cpp_source_ready:
            self._refresh_cpp_source()
        self.selection_changed.emit("code_file", self.code_file_id)
        self.cursor_changed.emit()

    def _show_all_table_content(self) -> None:
        """有折叠区域的布局在此展开完整内容。"""

    def _update_mode_buttons(self) -> None:
        self.table_button.setChecked(self.mode == "table")
        self.source_button.setChecked(self.mode == "e_source")
        self.cpp_source_button.setChecked(self.mode == "cpp_source")

    def _serialize_for_mode(self, mode: str) -> str:
        return self.document.read_code_file_source(self.code_file_id)

    def _load_source(self, source: str) -> None:
        self._loading_source = True
        try:
            self._refresh_source_symbols()
            self._set_preview_text(self.source_editor, trim_nonblank_line_ends(source))
            self.source_baseline = source
        finally:
            self._loading_source = False

    def _refresh_source_symbols(self) -> None:
        self.source_editor.set_project_symbols(collect_editor_symbols(self.document.program))

    @staticmethod
    def _set_preview_text(editor: CodeEditor, text: str) -> None:
        """原文未变化时保留光标和滚动位置，预览不产生可撤销草稿。"""
        if text != editor.toPlainText():
            position = editor.textCursor().position()
            editor.setPlainText(text)
            cursor = editor.textCursor()
            cursor.setPosition(min(position, editor.document().characterCount() - 1))
            editor.setTextCursor(cursor)
        editor.document().clearUndoRedoStacks()
        editor.document().setModified(False)

    def _generate_cpp_source(self) -> str:
        """从统一 AST 按文件类型生成预览，不生成磁盘编译产物。"""
        program = self.document.snapshot()
        root = self.document.path.parent.resolve() if self.document.path else Path.cwd().resolve()
        output_root, _ = self.document.get_build_configuration().resolve_directories(root)
        generator = CppGenerator()
        if self.file_kind != "code":
            return generator.generate_declaration_file(program, self.code_file_id, root, output_root).content
        try:
            result = generator.generate_code_file(
                program, self.code_file_id, root, output_root, include_source_mappings=False,
            )
        except TypeError as error:
            # 兼容外部扩展替换的旧版四参数生成器。
            if "include_source_mappings" not in str(error):
                raise
            result = generator.generate_code_file(program, self.code_file_id, root, output_root)
        return result.content

    def _refresh_cpp_source(self) -> None:
        self._set_preview_text(self.cpp_source_editor, self._generate_cpp_source())
        self._cpp_source_ready = True

    def _invalidate_cpp_source(self) -> None:
        self._cpp_source_ready = False

    def refresh_from_document(self) -> None:
        """刷新具体布局并统一废弃预览；当前可见预览始终跟随文档。"""
        self._refresh_table_content()
        # 表格视图及 C++ 预览期间无需同步序列化易源码。用户切到
        # 易源码时 set_mode() 会读取最新文档，避免声明失焦时阻塞 UI。
        if self.mode == "e_source":
            self._load_source(self._serialize_for_mode("e_source"))
        else:
            self._source_deferred = True
        self._invalidate_cpp_source()
        # 模式切换中的同步只更新结构；离开 C++ 视图时无需重新生成旧预览。
        if self.mode == "cpp_source" and not self._switching_mode:
            try:
                self._refresh_cpp_source()
            except (OSError, ValueError, KeyError) as error:
                self.show_error(str(error))

    def _refresh_table_content(self) -> None:
        raise NotImplementedError

    @property
    def has_pending(self) -> bool:
        raise NotImplementedError

    def sync(self, *, validate: bool = True) -> None:
        raise NotImplementedError

    def current_editor(self) -> CodeEditor | None:
        if self.mode == "e_source":
            return self.source_editor
        if self.mode == "cpp_source":
            return self.cpp_source_editor
        return self._current_table_editor()

    def _current_table_editor(self) -> CodeEditor | None:
        return None

    def active_table(self) -> StructureTableView | None:
        raise NotImplementedError

    def clipboard_action(self, action: str) -> None:
        """先按视图分派，避免只读预览误操作上次活动的声明表。"""
        if self.mode == "table":
            self._table_clipboard_action(action)
        else:
            editor = self.current_editor()
            # 部分编辑器覆写 paste 后使用 QTextCursor，必须在公共入口保护只读预览。
            if editor is not None and (not editor.isReadOnly() or action in {"copy", "selectAll"}):
                getattr(editor, action)()

    def _table_clipboard_action(self, action: str) -> None:
        raise NotImplementedError

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        self.editor_settings = settings.normalized()
        self.source_editor.apply_editor_settings(self.editor_settings)
        self.cpp_source_editor.apply_editor_settings(self.editor_settings)
        for target in self._table_settings_targets():
            target.apply_editor_settings(self.editor_settings)

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        if registry is self.syntax_registry:
            return
        self.syntax_registry = registry
        self.source_editor.set_syntax_registry(registry)
        for target in self._table_settings_targets():
            target.set_syntax_registry(registry)
        self._syntax_registry_changed()

    def _table_settings_targets(self) -> list[QWidget]:
        raise NotImplementedError

    def _syntax_registry_changed(self) -> None:
        """具体布局按需刷新函数作用域候选或声明类型下拉。"""

    def show_error(self, message: str) -> None:
        counts: dict[str, int] = {}
        for line in str(message).splitlines():
            if line.strip():
                counts[line.strip()] = counts.get(line.strip(), 0) + 1
        normalized = "\n".join(
            line if count == 1 else f"{line}（{count} 处）" for line, count in counts.items()
        ) or str(message)
        self.last_error = normalized
        self.validation_failed.emit(normalized)

    def clear_error(self) -> None:
        self.last_error = ""

    def _register_context_menu_widget(self, widget: QWidget) -> None:
        if widget in self._context_menu_widgets:
            return
        self._context_menu_widgets.add(widget)
        # 声明布局会随 AST 重建，及时释放已销毁控件的包装对象。
        widget.destroyed.connect(lambda: self._context_menu_widgets.discard(widget))
        widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        widget.installEventFilter(self)

    def _register_context_menu_descendants(self, widget: QWidget) -> None:
        self._register_context_menu_widget(widget)
        for child in widget.findChildren(QWidget):
            self._register_context_menu_widget(child)

    @staticmethod
    def _event_global_position(event) -> QPoint:
        getter = getattr(event, "globalPosition", None)
        if callable(getter):
            position = getter()
            return position.toPoint() if hasattr(position, "toPoint") else QPoint(position)
        getter = getattr(event, "globalPos", None)
        return getter() if callable(getter) else QPoint()

    def eventFilter(self, watched, event) -> bool:
        if watched in self._context_menu_widgets and event.type() == QEvent.Type.ContextMenu:
            position = self._event_global_position(event)
            if self.mode == "table":
                menu = self.build_context_menu(position, watched)
            else:
                editor = self.current_editor()
                menu = editor.createStandardContextMenu() if editor is not None else None
            if menu is not None:
                menu.exec(position)
                menu.deleteLater()
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def build_context_menu(self, position: QPoint, source: QWidget | None = None):
        raise NotImplementedError

    def shutdown(self) -> None:
        self.blockSignals(True)
        self.source_editor.stop_deferred_updates()
        self.cpp_source_editor.stop_deferred_updates()
        self._shutdown_table_content()

    def _shutdown_table_content(self) -> None:
        raise NotImplementedError
