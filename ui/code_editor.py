from __future__ import annotations

import re
from collections.abc import Sequence
from difflib import SequenceMatcher

from PySide6.QtCore import (
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QRegularExpression,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QInputMethodEvent,
    QKeySequence,
    QPainter,
    QPalette,
    QSyntaxHighlighter,
    QTextBlock,
    QTextCharFormat,
    QTextCursor,
    QTextLine,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QToolTip,
    QWidget,
)

from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
from modules.code_context import in_protected_code
from modules.code_formatter import (
    FormatOptions,
    format_code,
    newline_indent,
    normalize_line_indent,
    trim_nonblank_line_ends,
)
from modules.code_punctuation import empty_call_completion, normalize_code_input
from modules.core_syntax import canonical_flow_command, flow_command_source_name, syntax_by_name
from modules.flow_commands import FlowPaintType, flow_command_key, flow_pair_tail
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.completion import (
    COMPLETION_DETAIL_DELAY_MS,
    COMPLETION_TOOLTIP_STYLE,
    HASH_REFERENCE_CATEGORIES,
    SmartCompleter,
    avoid_duplicate_call_parentheses,
    configure_line_edit_completion,
    constant_completion_context,
)
from ui.editor_geometry import (
    CURRENT_LINE_BORDER_WIDTH,
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    FLOW_TEXT_GAP,
    LINE_NUMBER_TRAILING_PADDING,
    collapsed_flow_arrow_geometry,
    connector_geometry,
    flow_lane_x_for_level,
    fold_marker_segments,
    gutter_metrics,
)
from ui.editor_hover import completion_hover_target
from ui.editor_painting import paint_flow_arrows, paint_flow_connector
from ui.flow_guides import (
    FlowGuideLayout,
    FlowGuideRow,
    build_flow_guides,
    flow_lane_visual_level,
    refresh_flow_guide_rows,
)
from ui.line_formatting import ChangedLineFormatter
from ui.source_line_map import (
    SourceLineMap,
)
from ui.text_input import normalize_paste_text, protected_indent_characters
from ui.text_metrics import mixed_text_height
from ui.text_ranges import identifier_at

KEYWORDS = [
    "调用",
    "信息框",
    "程序集",
    "子程序",
    "参数",
    "局部变量",
    "全局变量",
]

# C++ 预览只需要语言自身的固定词法规则。这里不能复用 SuLang 支持库
# 注册表，否则每一行生成代码都会重复匹配数百个中文函数和常量名称。
CPP_KEYWORDS = (
    "alignas", "alignof", "asm", "auto", "break", "case", "catch", "class",
    "concept", "const", "consteval", "constexpr", "constinit", "const_cast",
    "continue", "co_await", "co_return", "co_yield", "decltype", "default",
    "delete", "do", "dynamic_cast", "else", "enum", "explicit", "export",
    "extern", "false", "for", "friend", "goto", "if", "inline", "mutable",
    "namespace", "new", "noexcept", "nullptr", "operator", "override", "private",
    "protected", "public", "register", "reinterpret_cast", "requires", "return",
    "sizeof", "static", "static_assert", "static_cast", "struct", "switch",
    "template", "this", "thread_local", "throw", "true", "try", "typedef",
    "typeid", "typename", "union", "using", "virtual", "volatile", "while",
)
CPP_BUILTIN_TYPES = (
    "bool", "char", "char8_t", "char16_t", "char32_t", "double", "float", "int",
    "long", "short", "signed", "unsigned", "void", "wchar_t", "size_t", "ptrdiff_t",
)

FLOW_GUIDE_GUTTER_WIDTH = 36
_EDITOR_CURSOR_COLOR = "#00e5ff"
_SELECTION_STYLE_MARKER = "/* su-lang-selection-colors */"
# 当前行只作轻量边界提示，使用低透明度避免压过文字、流程线和选区。
_CURRENT_LINE_BORDER_ALPHA = 112

__all__ = ["CodeEditor", "CodeHighlighter", "SmartCompleter", "configure_line_edit_completion"]


class _SpacedPlainTextDocumentLayout(QPlainTextDocumentLayout):
    """让纯文本编辑器真正支持行间距倍率。

    Qt 的块级比例行高对 ``QPlainTextDocumentLayout`` 不参与排版，单独
    写入块格式只能改变文档属性，屏幕上的行距仍保持不变。
    这里在布局层调整每个文本块的几何高度，并把新增间距均分到文字上下；
    正文、光标、选区和鼠标命中共享同一套 Qt 坐标。
    """

    def __init__(self, document=None):
        super().__init__(document)
        self._line_spacing = 1.0
        self._row_height = 0.0
        self.set_row_font(self.document().defaultFont())

    def set_row_font(self, font: QFont) -> None:
        """按中英文混排字体度量统一行高，不随当前行的文字内容变化。"""
        self._row_height = mixed_text_height(font)

    def set_line_spacing(self, spacing: float) -> None:
        spacing = max(0.8, min(2.0, float(spacing)))
        if abs(self._line_spacing - spacing) < 0.001:
            return
        self._line_spacing = spacing
        document = self.document()
        if document is not None:
            document.markContentsDirty(0, max(1, document.characterCount()))
            self.documentChanged(0, max(1, document.characterCount()), 0)

    @property
    def line_spacing(self) -> float:
        """返回当前布局使用的行间距倍率。"""
        return self._line_spacing

    def blockBoundingRect(self, block: QTextBlock) -> QRectF:
        rect = super().blockBoundingRect(block)
        if rect.height() <= 0 or not block.isVisible():
            return rect
        layout = block.layout()
        if layout is None or not layout.lineCount():
            return rect
        # 原生块高度包含文字的纵向偏移和文档底部边距，先扣除文字
        # 最下沿，避免重复查询布局时把居中偏移再次计入行高。
        bottom_padding = max(0.0, rect.height() - layout.boundingRect().bottom())
        row_height = self._row_height * self._line_spacing
        top = 0.0
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            offset = max(0.0, (row_height - line.height()) / 2)
            position = QPointF(line.x(), top + offset)
            if line.position() != position:
                line.setPosition(position)
            top += row_height
        # 在 QTextLine 中居中，原生文字、选区、光标和点击命中共享坐标。
        rect.setHeight(top + bottom_padding)
        return rect


class CodeHighlighter(QSyntaxHighlighter):
    """按语言模式高亮源码；SuLang 符号来自 IDE 统一注册表。"""

    def __init__(
        self,
        document,
        syntax_registry: SyntaxRegistry | None = None,
        *,
        language: str = "sulang",
    ):
        super().__init__(document)
        if language not in {"sulang", "cpp"}:
            raise ValueError(f"不支持的高亮语言：{language}")
        self.language = language
        # 即使编辑器由独立面板直接创建，也必须具备系统语法高亮；主窗口
        # 传入的注册表会额外包含支持库符号。
        self.syntax_registry = (
            syntax_registry
            if syntax_registry is not None
            else (SyntaxRegistry() if language == "cpp" else build_syntax_registry())
        )
        self.project_symbols = EditorSymbolSet()
        self.keyword_format = QTextCharFormat()
        self.flow_command_format = QTextCharFormat()
        self.system_function_format = QTextCharFormat()
        self.operator_format = QTextCharFormat()
        self.builtin_type_format = QTextCharFormat()
        self.user_function_format = QTextCharFormat()
        self.user_type_format = QTextCharFormat()
        self.library_function_format = QTextCharFormat()
        self.library_type_format = QTextCharFormat()
        self.constant_format = QTextCharFormat()
        self.parameter_format = QTextCharFormat()
        self.local_variable_format = QTextCharFormat()
        self.global_variable_format = QTextCharFormat()
        self.member_variable_format = QTextCharFormat()
        self.assembly_format = QTextCharFormat()
        self.comment_format = QTextCharFormat()
        self.string_format = QTextCharFormat()
        self.number_format = QTextCharFormat()
        self._patterns: list[tuple[QRegularExpression, dict[str, QTextCharFormat]]] = []
        self._number_pattern = QRegularExpression(r"\b\d+(?:\.\d+)?\b")
        self._string_pattern = QRegularExpression(r'"(?:\\.|[^"\\])*"|“[^”]*”')
        self.apply_editor_settings(EditorSettings.defaults())
        self._rebuild_patterns()

    @staticmethod
    def _set_color(text_format: QTextCharFormat, color: str) -> None:
        text_format.setForeground(QColor(color))

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """应用全部语法颜色并立即重绘现有文档。"""
        settings = settings.normalized()
        function_color = settings.function_color
        if function_color == EditorSettings.defaults().function_color:
            function_color = next(
                (
                    color for color in (
                        settings.user_function_color,
                        settings.library_function_color,
                        settings.system_function_color,
                    )
                    if color != EditorSettings.defaults().function_color
                ),
                function_color,
            )
        formats = (
            (self.keyword_format, settings.keyword_color),
            (self.flow_command_format, settings.flow_command_color),
            (self.system_function_format, function_color),
            (self.operator_format, settings.operator_color),
            (self.user_function_format, function_color),
            (self.builtin_type_format, settings.builtin_type_color),
            (self.user_type_format, settings.user_type_color),
            (self.library_function_format, function_color),
            # 用户类型和支持库类型统一使用“数据类型”颜色。
            (self.library_type_format, settings.user_type_color),
            (self.constant_format, settings.constant_color),
            (self.parameter_format, settings.parameter_color),
            (self.local_variable_format, settings.local_variable_color),
            (self.global_variable_format, settings.global_variable_color),
            (self.member_variable_format, settings.member_variable_color),
            (self.assembly_format, settings.assembly_color),
            (self.string_format, settings.string_color),
            (self.number_format, settings.number_color),
            (self.comment_format, settings.comment_color),
        )
        for text_format, color in formats:
            self._set_color(text_format, color)
        self._rebuild_patterns()
        self.rehighlight()

    def _rebuild_patterns(self) -> None:
        """缓存每类语法的合并正则，避免每个代码行重复编译正则。"""
        self._project_patterns_stale = False
        categories: tuple[tuple[Sequence[str], QTextCharFormat], ...]
        if self.language == "cpp":
            categories = (
                (CPP_KEYWORDS, self.keyword_format),
                (CPP_BUILTIN_TYPES, self.builtin_type_format),
            )
        else:
            categories = (
                (KEYWORDS, self.keyword_format),
                (self.syntax_registry.names("system_keyword"), self.keyword_format),
                (self.project_symbols.assemblies, self.assembly_format),
                (self.project_symbols.global_variables, self.global_variable_format),
                (self.project_symbols.member_variables, self.member_variable_format),
                (self.project_symbols.local_variables, self.local_variable_format),
                (self.project_symbols.parameters, self.parameter_format),
                (self.project_symbols.user_types, self.user_type_format),
                (self.project_symbols.user_functions, self.user_function_format),
                (self.project_symbols.library_functions, self.library_function_format),
                (self.project_symbols.library_types, self.library_type_format),
                (
                    self.syntax_registry.names(
                        "system_command", source_prefix="system:流程控制"
                    ),
                    self.flow_command_format,
                ),
                (
                    self.syntax_registry.names(
                        "system_command", exclude_source_prefix="system:流程控制"
                    ),
                    self.system_function_format,
                ),
                (self.syntax_registry.names("builtin_type"), self.builtin_type_format),
                (self.syntax_registry.names("library_function"), self.library_function_format),
                (self.syntax_registry.names("library_type"), self.library_type_format),
            )
            categories += (((), self.operator_format),)
        self._patterns.clear()
        for names, text_format in categories:
            unique_names = sorted({str(name) for name in names if name}, key=len, reverse=True)
            if not unique_names:
                continue
            expression = QRegularExpression(
                rf"(?<![\p{{L}}\p{{N}}_])"
                rf"({'|'.join(re.escape(name) for name in unique_names)})"
                rf"(?![\p{{L}}\p{{N}}_])"
            )
            if expression.isValid():
                self._patterns.append((expression, {name: text_format for name in unique_names}))
        if self.language == "sulang":
            # QRegularExpression 使用 PCRE2 语法，不支持 Python 的 ``\uXXXX``
            # 转义；使用 Unicode 字符类别也能覆盖中文和其他字母数字。
            operator_expression = QRegularExpression(
                r"(?<![\p{L}\p{N}_])([+*/%=<>!&|^~?:-]+)(?![\p{L}\p{N}_])"
            )
            if operator_expression.isValid():
                self._patterns.append((operator_expression, {"__operator__": self.operator_format}))
        constant_names = sorted(
            {
                str(name)
                for name in (
                    *self.project_symbols.constants,
                    *self.syntax_registry.names("library_constant"),
                )
                if name
            },
            key=len,
            reverse=True,
        ) if self.language == "sulang" else []
        if constant_names:
            # 井号属于常量引用语法本身。只有完整的“#常量名称”使用常量
            # 配色，裸名称仍按普通标识符显示，避免误导用户可以省略井号。
            expression = QRegularExpression(
                rf"(?<![\p{{L}}\p{{N}}_#])"
                rf"(#{'|#'.join(re.escape(name) for name in constant_names)})"
                rf"(?![\p{{L}}\p{{N}}_])"
            )
            if expression.isValid():
                self._patterns.append((
                    expression,
                    {f"#{name}": self.constant_format for name in constant_names},
                ))
        resource_names = sorted(
            {str(name) for name in self.project_symbols.resources if name},
            key=len,
            reverse=True,
        ) if self.language == "sulang" else []
        if resource_names:
            expression = QRegularExpression(
                rf"(?<![\p{{L}}\p{{N}}_#])"
                rf"(#{'|#'.join(re.escape(name) for name in resource_names)})"
                rf"(?![\p{{L}}\p{{N}}_])"
            )
            if expression.isValid():
                self._patterns.append((
                    expression,
                    {f"#{name}": self.constant_format for name in resource_names},
                ))

    def set_syntax_registry(self, registry: SyntaxRegistry | None) -> None:
        registry = registry or (
            SyntaxRegistry() if self.language == "cpp" else build_syntax_registry()
        )
        if registry is self.syntax_registry:
            return
        self.syntax_registry = registry
        self._rebuild_patterns()
        self.rehighlight()

    def set_project_symbols(self, symbols: EditorSymbolSet | None) -> None:
        """替换当前编辑器可见的项目符号分类。"""
        symbols = symbols or EditorSymbolSet()
        if symbols == self.project_symbols:
            return
        # 符号增删只影响包含这些名称的文本块，不能每次新建函数都重画全文。
        # 分类迁移（例如参数变为全局变量）同样需要重新着色。
        changed_names: set[str] = set()
        for category in EditorSymbolSet.__dataclass_fields__:
            changed_names.update(
                set(getattr(symbols, category)) ^ set(getattr(self.project_symbols, category))
            )
        self.project_symbols = symbols
        self._project_patterns_stale = True
        if not changed_names:
            return
        affected = QRegularExpression("|".join(re.escape(name) for name in changed_names))
        block = self.document().firstBlock()
        while block.isValid():
            if affected.match(block.text()).hasMatch():
                self.rehighlightBlock(block)
            block = block.next()

    def highlightBlock(self, text: str):
        # 未引用新符号的正文无需马上编译正则，首次实际着色时再更新。
        if self._project_patterns_stale:
            self._rebuild_patterns()
        for expression, formats in self._patterns:
            match = expression.match(text)
            while match.hasMatch():
                name = match.captured(1)
                self.setFormat(
                    match.capturedStart(1),
                    match.capturedLength(1),
                    formats.get(name, formats.get("__operator__")),
                )
                match = expression.match(text, match.capturedEnd())
        match = self._number_pattern.match(text)
        while match.hasMatch():
            self.setFormat(match.capturedStart(), match.capturedLength(), self.number_format)
            match = self._number_pattern.match(text, match.capturedEnd())
        match = self._string_pattern.match(text)
        while match.hasMatch():
            self.setFormat(match.capturedStart(), match.capturedLength(), self.string_format)
            match = self._string_pattern.match(text, match.capturedEnd())
        comment_index = text.find("//")
        if comment_index >= 0:
            self.setFormat(comment_index, len(text) - comment_index, self.comment_format)


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def mousePressEvent(self, event):
        self.editor._clear_completion_hover()
        if event.button() == Qt.MouseButton.LeftButton:
            block_number = self.editor.block_number_at_y(event.position().y())
            if block_number < 0:
                event.accept()
                return
            marker_start = self.editor.fold_marker_hit_start(self.width())
            if self.editor.flow_folding_enabled() and event.position().x() >= marker_start:
                self.editor.toggle_flow_fold(block_number)
                event.accept()
                return
            # 折叠图标左侧的行号区域用于设置断点。
            if self.editor._show_breakpoint_gutter:
                self.editor.breakpoint_requested.emit(self.editor.source_line_number(block_number))
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    history_requested = Signal(bool)
    breakpoint_requested = Signal(int)
    flow_layout_changed = Signal()
    call_clicked = Signal(object)

    def __init__(self, syntax_registry: SyntaxRegistry | None = None, *, show_flow_guides: bool = False,
                 parent=None, create_line_number_area: bool = True, language: str = "sulang"):
        super().__init__(parent)
        # 在文档布局接收变更前使子类缓存失效；布局可能同步发出 textChanged。
        self.document().contentsChange.connect(self._document_contents_changed)
        # QPlainTextDocumentLayout 原生忽略块的比例行高；使用可调布局后，
        # 普通正文和表格嵌入正文都会按同一个设置计算实际行高。
        # 保留 Python 布局实例，避免通过临时包装器更新行高时丢失生命周期。
        self._spaced_layout = _SpacedPlainTextDocumentLayout(self.document())
        self.document().setDocumentLayout(self._spaced_layout)
        self._language = language
        self._supports_flow_guides = bool(show_flow_guides)
        self._show_flow_guides = bool(show_flow_guides)
        self._editor_settings = EditorSettings.defaults()
        self._show_line_numbers = True
        self._show_breakpoint_gutter = True
        self._highlight_current_line = True
        self._show_fold_markers = True
        self._auto_indent = True
        self._trim_trailing_whitespace_on_save = True
        self._auto_completion = True
        self._completion_min_chars = 1
        self._flow_line_style = "dot"
        self._flow_line_width = 1
        self._flow_line_color = "#ffb000"
        self._flow_show_arrows = True
        self._cursor_color = _EDITOR_CURSOR_COLOR
        self._cursor_paint_width = 2
        self._editor_background = "#1e1e1e"
        self._editor_foreground = "#d4d4d4"
        self._line_number_background = "#252526"
        self._line_number_foreground = "#858585"
        self._current_line_background = "#2a2d2e"
        self._selection_background = "#094771"
        self._selection_foreground = "#ffffff"
        # 单独保存本控件追加的选区样式块，重复应用设置时先替换旧块，
        # 避免 QSS 无限制增长并覆盖后续控件级样式。
        self._selection_style_block = ""
        # 断点选区与光标位置无关；缓存行号集合，避免每次光标移动都重建
        # QTextEdit.ExtraSelection 和触发整篇文档重绘。
        self._extra_selection_key: tuple[frozenset[int], int, int] | None = None
        self._cached_gutter_metrics = gutter_metrics(self.fontMetrics().height())
        self._cached_space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        self.delegate_history = False
        self._first_line_number = 1
        self._first_display_line_number = 1
        self._minimum_line_number_width = 36
        self._breakpoint_lines: set[int] = set()
        self._flow_layout = FlowGuideLayout()
        self._flow_tail_heads: dict[int, int] = {}
        self._source_line_map = SourceLineMap()
        self._source_file_id = ""
        self._source_statement_ids: dict[int, str] = {}
        self._flow_text = ""
        self._last_flow_row = -1
        self._collapsed_flow_starts: set[int] = set()
        self._fold_hidden_flow_rows: set[int] = set()
        self._structural_hidden_flow_rows: set[int] = set()
        self._hidden_flow_rows: set[int] = set()
        self._pending_flow_text: str | None = None
        self._pending_flow_rows: tuple[int, int] | None = None
        self._force_full_flow_refresh = False
        self._flow_timer = QTimer(self)
        self._flow_timer.setSingleShot(True)
        self._flow_timer.setInterval(45)
        self._flow_timer.timeout.connect(self._apply_flow_guides)
        self._cursor_visible = True
        # 记录上一次光标所在行，光标移动时只重绘新旧行区域。
        self._last_cursor_line_rect: QRect | None = None
        self._cursor_blink_timer = QTimer(self)
        flash_time = QGuiApplication.styleHints().cursorFlashTime()
        self._cursor_blink_timer.setInterval(max(250, flash_time // 2 if flash_time else 500))
        self._cursor_blink_timer.timeout.connect(self._toggle_cursor_visibility)
        self._completion_hover_timer = QTimer(self)
        self._completion_hover_timer.setSingleShot(True)
        self._completion_hover_timer.setInterval(COMPLETION_DETAIL_DELAY_MS)
        self._completion_hover_timer.timeout.connect(
            self._show_pending_completion_detail
        )
        self._completion_hover_key: tuple[int, int, int, str] | None = None
        self._completion_hover_detail = ""
        self._external_line_number_area = False
        self._external_line_number_width = 0
        # 嵌入结构化编辑页的正文由页面级共享栏绘制行号；这种模式不创建
        # 隐藏的独立 QWidget，避免一个编辑页存在多套行号组件。
        self.line_number_area = LineNumberArea(self) if create_line_number_area else None
        self.setObjectName("CodeEditor")
        # 只收窄并压暗提示外沿，不覆盖系统提示背景和正文控件样式。
        self.setStyleSheet(COMPLETION_TOOLTIP_STYLE)
        initial_font = QFont("Consolas", 10)
        self._spaced_layout.set_row_font(initial_font)
        self.setFont(initial_font)
        self._cached_gutter_metrics = gutter_metrics(self.fontMetrics().height())
        self._cached_space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        # 正文存在视觉重绘时，Qt 原生光标仍按源码缩进绘制，会被重绘覆盖。
        # 隐藏原生光标后在最终画面坐标中补绘，确保点击、输入和光标位置一致。
        self.setCursorWidth(0)
        # 给正文左侧保留流程装饰的窄空白；上下文坐标继续由 Qt 文档边距
        # 管理，流程线、文本和鼠标命中保持同一坐标系。
        self.document().setDocumentMargin(FLOW_LANE_OFFSET + 2 if show_flow_guides else 8)
        self.setTabStopDistance(4 * QFontMetricsF(self.font()).horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        #self.setPlaceholderText("C++ 源码预览" if language == "cpp" else "在此输入 SuLang 源码…")
        self.highlighter = CodeHighlighter(
            self.document(),
            syntax_registry,
            language=language,
        )
        self.blockCountChanged.connect(self.update_line_number_width)
        if self.line_number_area is not None:
            self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.cursorPositionChanged.connect(self._reset_cursor_blink)
        self.cursorPositionChanged.connect(self._hide_completion_on_cursor_move)
        self.update_line_number_width(0)
        self.highlight_current_line()
        self._completer = SmartCompleter(self)
        self._completer.setWidget(self)
        self._completer.activated[QModelIndex].connect(self._insert_completion_item)
        self._completion_model = self._completer.source_model
        # 普通源码编辑器也必须具备基础语法候选；代码页后续同步项目符号
        # 时会通过 set_completion_entries() 增量替换为完整候选集合。
        self.set_completion_entries(self.syntax_registry.completion_entries())
        self._completion_input = False
        self.textChanged.connect(self._refresh_flow_guides)
        # 文档内容变化后断点行号可能发生偏移，需要重建行选区；
        # 光标移动本身不触发该路径。
        self.textChanged.connect(self._refresh_extra_selections)
        self.textChanged.connect(self._update_completion)
        self.textChanged.connect(self._clear_completion_hover)
        self._line_formatter = ChangedLineFormatter(self, self._format_changed_line)

    @property
    def editor_settings(self) -> EditorSettings:
        return self._editor_settings

    def _document_contents_changed(self, position: int, removed: int, added: int) -> None:
        """为依赖文本块的子类提供布局刷新前的缓存失效入口。"""

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """一次性应用编辑器设置，并刷新相关布局和绘制。"""
        settings = settings.normalized()
        self._editor_settings = settings
        self._show_line_numbers = settings.show_line_numbers
        self._show_breakpoint_gutter = settings.show_breakpoint_gutter
        self._highlight_current_line = settings.highlight_current_line
        self._show_fold_markers = settings.show_fold_markers
        self._auto_indent = settings.auto_indent
        self._trim_trailing_whitespace_on_save = settings.trim_trailing_whitespace_on_save
        self._auto_completion = settings.auto_completion
        self._completion_min_chars = settings.completion_min_chars
        self._flow_line_style = settings.flow_line_style
        self._flow_line_width = settings.flow_line_width
        self._flow_line_color = settings.flow_line_color
        self._flow_show_arrows = settings.flow_show_arrows
        self._cursor_color = settings.cursor_color
        self._cursor_paint_width = settings.cursor_width
        self._editor_background = settings.editor_background
        self._editor_foreground = settings.editor_foreground
        self._line_number_background = settings.line_number_background
        self._line_number_foreground = settings.line_number_foreground
        self._current_line_background = settings.current_line_background
        self._selection_background = settings.selection_background
        self._selection_foreground = settings.selection_foreground
        self._show_flow_guides = self._supports_flow_guides and settings.show_flow_guides

        font = QFont(settings.font_family, settings.font_size)
        self._spaced_layout.set_row_font(font)
        self.setFont(font)
        self._cached_gutter_metrics = gutter_metrics(self.fontMetrics().height())
        self._cached_space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(settings.editor_background))
        palette.setColor(QPalette.ColorRole.Text, QColor(settings.editor_foreground))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(settings.selection_background))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(settings.selection_foreground))
        self.setPalette(palette)
        self.viewport().setPalette(palette)
        self.viewport().setAutoFillBackground(True)
        # 样式表会覆盖 QPalette.Base；用控件级规则保证自定义编辑器背景
        # 在普通源码、表格正文和嵌入正文中都能实际显示。
        self._apply_selection_style(
            settings.selection_background,
            settings.selection_foreground,
            background_color=settings.editor_background,
            foreground_color=settings.editor_foreground,
        )
        self._apply_line_spacing(settings.line_spacing)
        self.highlighter.apply_editor_settings(settings)
        self.setTabStopDistance(settings.tab_width * QFontMetricsF(self.font()).horizontalAdvance(" "))
        wrap_mode = (
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if settings.word_wrap
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.setLineWrapMode(wrap_mode)
        text_options = self.document().defaultTextOption()
        flags = text_options.flags()
        if settings.show_whitespace:
            flags |= QTextOption.Flag.ShowTabsAndSpaces
        else:
            flags &= ~QTextOption.Flag.ShowTabsAndSpaces
        text_options.setFlags(flags)
        self.document().setDefaultTextOption(text_options)
        self.document().setDocumentMargin(FLOW_LANE_OFFSET + 2 if self._show_flow_guides else 8)
        if not self._show_flow_guides:
            self._collapsed_flow_starts.clear()
            self._apply_flow_fold_visibility(emit_layout_change=False)
        else:
            # 设置切换后即使正文没有改变，也要重新构建并显示连接线。
            if not self._flow_layout.rows:
                lines = self.toPlainText().split("\n")
                self._flow_layout = build_flow_guides(lines)
                self._flow_tail_heads = {end: start for start, end in self._flow_layout.fold_ranges.items()}
                self._last_flow_row = max(
                    (index for index, line in enumerate(lines) if line.strip()),
                    default=-1,
                )
            self._refresh_flow_guides(immediate=True)
        self.update_line_number_width(0)
        self.highlight_current_line()
        if self.line_number_area is not None:
            # 独立源码编辑器的行号栏显式跟随系统字体，避免子控件仍保留
            # 创建时的默认字体，造成行号与正文的字号、字形不一致。
            self.line_number_area.setFont(self.font())
            self.line_number_area.update()
        self.viewport().update()

    def _apply_line_spacing(self, spacing: float) -> None:
        """按比例设置文档行高，保持共享行号栏与正文使用同一基线。"""
        layout = self.document().documentLayout()
        set_line_spacing = getattr(layout, "set_line_spacing", None)
        if callable(set_line_spacing):
            set_line_spacing(spacing)
        self.document().markContentsDirty(0, max(1, self.document().characterCount()))

    def set_syntax_registry(self, registry: SyntaxRegistry | None) -> None:
        self.highlighter.set_syntax_registry(registry)

    def set_project_symbols(self, symbols: EditorSymbolSet | None) -> None:
        # Qt 重新高亮也会发出编辑框的 textChanged；符号着色不是正文编辑，
        # 不应触发草稿、补全、全页脏状态检查。保留文档与布局信号供 Qt 重绘。
        with QSignalBlocker(self):
            self.highlighter.set_project_symbols(symbols)

    @property
    def syntax_registry(self) -> SyntaxRegistry:
        return self.highlighter.syntax_registry

    def setPlainText(self, text: str) -> None:
        """批量载入文本并清理非空行尾，保持程序化载入的同步语义。"""
        self._collapsed_flow_starts.clear()
        self._fold_hidden_flow_rows.clear()
        self._structural_hidden_flow_rows.clear()
        self._hidden_flow_rows.clear()
        self._extra_selection_key = None
        self._last_cursor_line_rect = None
        with self._line_formatter.suspended():
            super().setPlainText(trim_nonblank_line_ends(text))
        # setPlainText 会重建全部 QTextBlock；重新通知自定义布局，否则新块
        # 会回到默认行高，表现为切换设置后只有旧内容有效。
        self._apply_line_spacing(self._editor_settings.line_spacing)
        if self._readonly_preview_without_flow_guides():
            self._flow_text = self.toPlainText()
            self._pending_flow_text = None
            self._pending_flow_rows = None
            self._flow_layout = FlowGuideLayout()
            self._flow_tail_heads = {}
            return
        # 即使关闭流程线，自动缩进和删除边界仍依赖同一份布局；批量载入
        # 后立即同步一次，后续按键只读取缓存，不在热路径重复解析全文。
        self._refresh_flow_guides(immediate=True)

    def _readonly_preview_without_flow_guides(self) -> bool:
        """判断是否为无需流程布局的只读源码预览。"""
        return self.isReadOnly() and not self._supports_flow_guides

    def format_code(self) -> bool:
        """格式化当前编辑器文本并保留一次可撤销操作。"""
        source = self.toPlainText()
        formatted = format_code(source)
        if formatted == source:
            return False
        with self._line_formatter.suspended():
            cursor_position = self.textCursor().position()
            cursor = self.textCursor()
            cursor.beginEditBlock()
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(formatted)
            cursor.endEditBlock()
            cursor.setPosition(min(cursor_position, self.document().characterCount() - 1))
            self.setTextCursor(cursor)
        return True

    def _format_changed_line(self, block: QTextBlock) -> None:
        """只替换离行后的空格与标点差异，保留选区、行身份和表格逻辑缩进。"""
        if self.isReadOnly() or self._language != "sulang" or not block.isValid():
            return
        self._flush_pending_flow_layout()
        if self._is_embedded_or_comment(block):
            return
        row_number = block.blockNumber()
        if (row_number < len(self._flow_layout.rows)
                and self._flow_layout.rows[row_number].in_block_comment):
            return
        source = block.text()
        if not source.strip():
            return
        formatted = format_code(source, FormatOptions(strip_command_leading_whitespace=False))
        if formatted == source:
            return
        # Qt 文档位置按 UTF-16 计数，不能把含表情等字符的 Python 下标直接传入。
        offsets = [0]
        for character in source:
            offsets.append(offsets[-1] + (2 if ord(character) > 0xFFFF else 1))
        changes = SequenceMatcher(None, source, formatted).get_opcodes()
        current = self.textCursor()
        edit = QTextCursor(block)
        edit.beginEditBlock()
        try:
            for kind, start, end, new_start, new_end in reversed(changes):
                if kind == "equal":
                    continue
                edit.setPosition(block.position() + offsets[start])
                edit.setPosition(block.position() + offsets[end], QTextCursor.MoveMode.KeepAnchor)
                edit.insertText(formatted[new_start:new_end])
        finally:
            edit.endEditBlock()
        self.setTextCursor(current)
        self._flush_pending_flow_layout(first_row=row_number, last_row=row_number)

    def undo(self) -> None:
        """撤销后重置离行基线，避免自动格式化立即覆盖撤销结果。"""
        with self._line_formatter.suspended():
            super().undo()

    def redo(self) -> None:
        """重做沿用原事务内容，不额外生成格式化撤销记录。"""
        with self._line_formatter.suspended():
            super().redo()

    def _normalize_line_at_cursor(self, *, keep_trailing_whitespace: bool = False,
                                  complete_flow_dot: bool = False) -> None:
        """按当前流程块规范行首空白，按需保留编辑中的行尾空格。

        ``complete_flow_dot`` 仅在用户按回车且关闭自动缩进时开启，为缺少
        前导点号的流程头/分支/尾部补点；补全、点击和失焦等场景不补点，
        避免改写正文表格编辑器显式省略点号的流程命令。
        """
        cursor = self.textCursor()
        block = cursor.block()
        if not block.isValid():
            return
        # 源码模式中的 C/C++ 嵌入块和注释拥有自己的缩进语义，不能被
        # SuLang 流程块规则改写。
        if self._is_embedded_or_comment(block):
            return
        row = self._flow_row_for_block(block.blockNumber())
        text = block.text()
        leading_length = len(text) - len(text.lstrip())
        actual_indent = len(text[:leading_length].expandtabs(4))
        # 空行和流程命令行使用结构化缩进；已有正文保留用户的额外缩进，
        # 这样嵌套代码的源码层级不会因点击或输入而被改写。
        dot_inserted = 0
        if not text.strip():
            indent = row.minimum_indent if (row.depth or row.role in {"start", "branch", "tail"}) else 0
            normalized = normalize_line_indent(text, indent)
        elif row.role == "body" and row.depth:
            indent = max(actual_indent, row.minimum_indent)
            if indent == actual_indent:
                body = text[leading_length:]
                normalized = text[:leading_length] + (
                    body if keep_trailing_whitespace else body.rstrip()
                )
            else:
                normalized = normalize_line_indent(text, indent)
        else:
            indent = row.minimum_indent if row.role in {"start", "branch", "tail"} else 0
            normalized = normalize_line_indent(text, indent)
            # 仅在回车且关闭自动缩进时补全流程命令的前导点号，避免普通
            # 交互（补全、点击、失焦）改写显式省略点号的流程命令。
            if (complete_flow_dot and row.role in {"start", "branch", "tail"}
                    and normalized.strip() and not normalized.lstrip().startswith(".")):
                leading = len(normalized) - len(normalized.lstrip())
                normalized = normalized[:leading] + "." + normalized.lstrip()
                dot_inserted = 1
        if normalized == block.text():
            return
        blank_line = not text.strip()
        old_column = cursor.position() - block.position()
        leading = leading_length
        edit = QTextCursor(block)
        edit.beginEditBlock()
        edit.setPosition(block.position())
        edit.setPosition(block.position() + len(block.text()), QTextCursor.MoveMode.KeepAnchor)
        edit.insertText(normalized)
        edit.endEditBlock()
        # 空行必须直接落在目标缩进末端；非空行保留光标相对正文的列位置。
        normalized_leading = len(normalized) - len(normalized.lstrip())
        body_column = max(0, old_column - leading)
        new_column = normalized_leading if blank_line or old_column <= leading else normalized_leading + body_column + dot_inserted
        edit.setPosition(block.position() + min(new_column, len(normalized)))
        self.setTextCursor(edit)

    def _line_indent_boundary(self, block) -> int:
        """返回当前行正文起点，光标不得落在此前的缩进占位符中。"""
        if not block.isValid():
            return 0
        text = block.text()
        leading = len(text) - len(text.lstrip())
        return block.position() + leading

    def _clamp_cursor_to_indent(self) -> None:
        """限制光标和选区端点，不允许越过当前行的缩进位置。"""
        cursor = self.textCursor()
        anchor = cursor.anchor()
        position = cursor.position()

        def clamp(value: int) -> int:
            block = self.document().findBlock(value)
            if not block.isValid():
                return value
            boundary = self._line_indent_boundary(block)
            # 行尾换行符不属于行首缩进，只有正文之前的字符需要保护。
            return max(value, boundary) if value < boundary else value

        clamped_anchor = clamp(anchor)
        clamped_position = clamp(position)
        if (clamped_anchor, clamped_position) == (anchor, position):
            return
        cursor.setPosition(clamped_anchor)
        cursor.setPosition(clamped_position, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def _trim_current_line_end(self) -> None:
        """删除当前非空行尾空白，保留行首缩进和光标位置。"""
        cursor = self.textCursor()
        if cursor.hasSelection():
            return
        block = cursor.block()
        if not block.isValid():
            return
        text = block.text()
        # 空行中的空格属于流程自动缩进占位符，不能按行尾空白删除。
        if not text.strip():
            return
        trimmed = text.rstrip()
        if trimmed == text:
            return
        old_column = cursor.positionInBlock()
        edit = QTextCursor(block)
        edit.setPosition(block.position() + len(trimmed))
        edit.setPosition(block.position() + len(text), QTextCursor.MoveMode.KeepAnchor)
        edit.removeSelectedText()
        edit.setPosition(block.position() + min(old_column, len(trimmed)))
        self.setTextCursor(edit)

    def _trim_line_ends(self, first_row: int, last_row: int) -> None:
        """清理编辑影响范围内的非空行尾空白，空行只保留其缩进。"""
        if first_row < 0 or last_row < first_row:
            return
        first = self.document().findBlockByNumber(first_row)
        last = self.document().findBlockByNumber(last_row)
        if not first.isValid() or not last.isValid():
            return
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        # 普通字符输入大多数没有尾随空白；没有修改时不要创建 QTextCursor
        # 编辑事务，也不要向文档发送多余的 contentsChange。
        replacements = []
        for block in blocks:
            text = block.text()
            if text.strip() and text.rstrip() != text:
                replacements.append((block, text.rstrip()))
        if not replacements:
            return
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        # 从后往前删除，前面行的文档位置不会因长度变化而失效。
        for block, trimmed in reversed(replacements):
            text = block.text()
            edit.setPosition(block.position() + len(trimmed))
            edit.setPosition(block.position() + len(text), QTextCursor.MoveMode.KeepAnchor)
            edit.removeSelectedText()
        edit.endEditBlock()

    def trim_trailing_whitespace(self) -> bool:
        """保存或提交前清理全部非空行尾空白。"""
        if not self._trim_trailing_whitespace_on_save:
            return False
        source = self.toPlainText()
        self._trim_line_ends(0, self.blockCount() - 1)
        return self.toPlainText() != source

    def _normalize_line_range(self, first_row: int, last_row: int) -> None:
        """规范编辑影响范围内的行首和行尾空白。

        多行粘贴时，来源文本的公共缩进属于粘贴内容本身，不能直接叠加
        到当前流程块的结构缩进；统一移除公共前导空白后，再为每行加上
        当前行的最小结构缩进。这样插入后的视觉文字、源码列和光标列
        保持同一套坐标。
        """
        if first_row < 0 or last_row < first_row:
            return
        first = self.document().findBlockByNumber(first_row)
        last = self.document().findBlockByNumber(last_row)
        if not first.isValid() or not last.isValid():
            return
        blocks = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        current = self.textCursor()

        def endpoint(value: int) -> tuple[int, int]:
            endpoint_block = self.document().findBlock(value)
            return endpoint_block.blockNumber(), value - endpoint_block.position()

        anchor_location = endpoint(current.anchor())
        position_location = endpoint(current.position())
        replacements: list[tuple[int, str, str, int, int]] = []
        for block in blocks:
            if self._is_embedded_or_comment(block):
                continue
            row = self._flow_row_for_block(block.blockNumber())
            text = block.text()
            leading_length = len(text) - len(text.lstrip())
            actual_indent = len(text[:leading_length].expandtabs(4))
            if not text.strip():
                indent = row.minimum_indent if (row.depth or row.role in {"start", "branch", "tail"}) else 0
                normalized = " " * indent
            elif row.role == "body" and row.depth:
                normalized = text[:leading_length] + text[leading_length:].rstrip()
                if actual_indent < row.minimum_indent:
                    normalized = normalize_line_indent(text, row.minimum_indent).rstrip()
            else:
                indent = row.minimum_indent if row.role in {"start", "branch", "tail"} else 0
                normalized = normalize_line_indent(text, indent).rstrip()
            if normalized == text:
                continue
            normalized_leading = len(normalized) - len(normalized.lstrip())
            replacements.append((block.blockNumber(), text, normalized,
                                 leading_length, normalized_leading))

        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        # 从后往前替换，避免前面行长度变化影响尚未处理的文档位置。
        for row_number, text, normalized, _old_leading, _new_leading in reversed(replacements):
            block = self.document().findBlockByNumber(row_number)
            edit.setPosition(block.position())
            edit.setPosition(block.position() + len(text), QTextCursor.MoveMode.KeepAnchor)
            edit.insertText(normalized)
        edit.endEditBlock()

        replacement_map = {
            row_number: (text, normalized, old_leading, new_leading)
            for row_number, text, normalized, old_leading, new_leading in replacements
        }

        def restore(location: tuple[int, int]) -> int:
            row_number, column = location
            block = self.document().findBlockByNumber(row_number)
            if not block.isValid():
                return max(0, self.document().characterCount() - 1)
            replacement = replacement_map.get(row_number)
            if replacement is None:
                return block.position() + min(column, len(block.text()))
            old_text, normalized, old_leading, new_leading = replacement
            if not old_text.strip() or column <= old_leading:
                new_column = new_leading
            else:
                body_column = column - old_leading
                new_column = new_leading + min(body_column, len(normalized) - new_leading)
            return block.position() + new_column

        restored = QTextCursor(self.document())
        restored.setPosition(restore(anchor_location))
        restored.setPosition(restore(position_location), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(restored)

    def _post_edit_cursor_sync(self, event=None, *, first_row: int | None = None,
                               last_row: int | None = None,
                               preserve_whitespace: bool = False,
                               normalize_range: bool = False) -> None:
        """编辑后同步流程布局、缩进边界和视觉光标。"""
        # textChanged 已保存最新文本；先统一提交一次布局，后续规范化直接
        # 读取当前缓存。普通字符、退格、Delete 和回车因此通常只解析一次全文。
        self._flush_pending_flow_layout(first_row=first_row, last_row=last_row)
        # 正在输入空格时始终保留它。用户需要先输入分隔空格，再继续
        # 输入表达式；只有回车、切换行、失焦或保存时才清理真正残留的尾部空白。
        is_space_input = preserve_whitespace or bool(
            event and event.text() in {" ", "\t"}
            and event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        )
        if not is_space_input:
            current_block = self.textCursor().block()
            # 回车已经由专用逻辑生成了目标缩进；空白新行不能再次按顶层
            # 规则归零（例如注释行后的续行需要保留注释缩进）。
            skip_current_blank = bool(
                event and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and current_block.isValid() and not current_block.text().strip()
            )
            current_row = current_block.blockNumber() if current_block.isValid() else 0
            range_start = current_row if first_row is None else min(first_row, current_row)
            range_end = current_row if last_row is None else max(last_row, current_row)
            if skip_current_blank and range_end == current_row:
                range_end = current_row - 1
            if normalize_range:
                self._normalize_line_range(range_start, range_end)
            elif not skip_current_blank:
                self._normalize_line_at_cursor()
            current_row = self.textCursor().block().blockNumber()
            if event and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                first_row = current_row - 1 if first_row is None else first_row
            self._trim_line_ends(
                current_row if first_row is None else min(first_row, current_row),
                current_row if last_row is None else max(last_row, current_row),
            )
        self._clamp_cursor_to_indent()
        # 规范化可能再次改写空白，仅在确有新文本时补一次布局同步。
        self._flush_pending_flow_layout(first_row=first_row, last_row=last_row)
        # 光标信号已经为本次编辑请求过重绘；这里只需重置闪烁计时，
        # 避免同一按键再次刷新整个流程视口。
        self._restart_cursor_blink_timer()

    def _rehighlight_completion_range(
        self,
        first_block: int | None = None,
        last_block: int | None = None,
    ) -> None:
        """候选插入后立即重绘受影响文本块。

        补全确认会在 ``_completion_input`` 状态内合并多次文档修改，
        Qt 的语法高亮调度可能等到下一轮事件循环才执行。这里仅重绘
        候选所在块及相邻少量块，避免为了一个候选扫描整篇源码。
        """
        document = self.document()
        block_count = document.blockCount()
        if block_count <= 0:
            return
        current = self.textCursor().blockNumber()
        first = current if first_block is None else int(first_block)
        last = current if last_block is None else int(last_block)
        first = max(0, min(first, last, block_count - 1) - 1)
        last = min(block_count - 1, max(first, last) + 2)
        block = document.findBlockByNumber(first)
        while block.isValid() and block.blockNumber() <= last:
            self.highlighter.rehighlightBlock(block)
            block = block.next()

    def _prepare_cursor_for_edit(self, *, keep_trailing_whitespace: bool = False,
                                 complete_flow_dot: bool = False) -> None:
        """输入字符前整理当前行，可保留刚输入的代码分隔空格。"""
        if self.isReadOnly() or self.textCursor().hasSelection():
            return
        self._normalize_line_at_cursor(
            keep_trailing_whitespace=keep_trailing_whitespace,
            complete_flow_dot=complete_flow_dot,
        )
        if not keep_trailing_whitespace:
            self._trim_current_line_end()
        self._clamp_cursor_to_indent()

    def _cursor_row_span(self) -> tuple[int, int]:
        """返回当前光标或选区涉及的首尾行号。"""
        cursor = self.textCursor()
        start = self.document().findBlock(cursor.selectionStart())
        end = self.document().findBlock(cursor.selectionEnd())
        if not start.isValid() or not end.isValid():
            row = cursor.block().blockNumber()
            return row, row
        return start.blockNumber(), end.blockNumber()

    def insertPlainText(self, text: str) -> None:
        """统一处理外部文本插入，保证插入后光标和行尾状态同步。"""
        if not text or getattr(self, "_syncing_edit", False):
            super().insertPlainText(text)
            return
        preserve_whitespace = not text.strip() and "\n" not in text
        cursor = self.textCursor()
        block = cursor.block()
        append_after_space = bool(
            "\n" not in text
            and not cursor.hasSelection()
            and block.isValid()
            and cursor.positionInBlock() == len(block.text())
            and block.text().endswith((" ", "\t"))
        )
        self._prepare_cursor_for_edit(
            keep_trailing_whitespace=preserve_whitespace or append_after_space
        )
        cursor = self.textCursor()
        text = normalize_code_input(
            text,
            self.toPlainText()[:cursor.selectionStart()],
        )
        before_start, before_end = self._cursor_row_span()
        self._syncing_edit = True
        try:
            super().insertPlainText(text)
        finally:
            self._syncing_edit = False
        after_start, after_end = self._cursor_row_span()
        self._post_edit_cursor_sync(first_row=min(before_start, after_start),
                                    last_row=max(before_end, after_end),
                                    preserve_whitespace=preserve_whitespace,
                                    normalize_range="\n" in text)

    def _is_embedded_or_comment(self, block) -> bool:
        """判断当前行是否处于 C/C++ 嵌入段或注释行。"""
        stripped = block.text().lstrip()
        if stripped.startswith(("//", "/*", "*", "'")):
            return True
        block_number = block.blockNumber()
        if 0 <= block_number < len(self._flow_layout.rows):
            return self._flow_layout.rows[block_number].in_embedded_code
        # 仅在布局尚未覆盖该行的异常场景回退扫描；正常按键路径始终命中
        # 上面的逐行缓存，避免在大文件尾部形成 O(n) 的额外开销。
        embedded = False
        current = self.document().firstBlock()
        while current.isValid() and current.blockNumber() <= block.blockNumber():
            value = current.text().strip()
            if value in {"#嵌入C开始", ".嵌入C++ 开始"}:
                embedded = True
            if embedded and current == block:
                return True
            if value in {"#嵌入C结束", ".嵌入C++ 结束"}:
                embedded = False
            current = current.next()
        return False

    def mousePressEvent(self, event):
        self._clear_completion_hover()
        previous_row = self.textCursor().blockNumber()
        super().mousePressEvent(event)
        self._remap_aligned_mouse_cursor(event, preserve_anchor=bool(
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        if (event.button() == Qt.MouseButton.LeftButton
                and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                and not self.isReadOnly()):
            current_row = self.textCursor().blockNumber()
            if previous_row != current_row:
                self._trim_line_ends(previous_row, previous_row)
            self._normalize_line_at_cursor()
            self._trim_current_line_end()
            self._clamp_cursor_to_indent()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._remap_aligned_mouse_cursor(event, preserve_anchor=True)
        self._show_completion_detail_at(event)

    def leaveEvent(self, event):
        self._clear_completion_hover()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._clear_completion_hover()
        super().hideEvent(event)

    def _show_completion_detail_at(self, event) -> None:
        """停留在同一符号半秒后显示详情，移动时不重复绘制。"""
        if event.buttons() or self._completer.popup().isVisible():
            self._clear_completion_hover()
            return
        target = completion_hover_target(self, event.position().toPoint())
        if target is None:
            self._clear_completion_hover()
            return
        row, start, length, word = target
        key = (row, start, length, word.casefold())
        if self._completion_hover_key == key:
            # 仅复用同一名称的计时；同行的括号、空白和其他名称独立命中。
            return
        detail = self._completer.detail_html_for_name(word)
        if not detail.strip():
            self._clear_completion_hover()
            return
        self._completion_hover_timer.stop()
        QToolTip.hideText()
        self._completion_hover_key = key
        self._completion_hover_detail = detail
        self._completion_hover_timer.start()

    def _show_pending_completion_detail(self) -> None:
        """显示当前仍有效的正文符号详情。"""
        if not self._completion_hover_key or not self._completion_hover_detail:
            return
        position = QCursor.pos()
        target = completion_hover_target(self, self.viewport().mapFromGlobal(position))
        key = (*target[:3], target[3].casefold()) if target is not None else None
        if (
            key != self._completion_hover_key
            or not self.isVisible()
            or self._completer.popup().isVisible()
            or QApplication.widgetAt(position) is not self.viewport()
            or QApplication.mouseButtons()
        ):
            self._clear_completion_hover()
            return
        QToolTip.showText(
            position + QPoint(6, 10),
            self._completion_hover_detail,
            self.viewport(),
        )

    def _clear_completion_hover(self) -> None:
        """取消正文悬停计时并清除当前目标。"""
        self._completion_hover_timer.stop()
        self._completion_hover_key = None
        self._completion_hover_detail = ""
        QToolTip.hideText()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        """滚动后取消旧悬停，等待鼠标在新行重新停留。"""
        if (dx or dy) and hasattr(self, "_completion_hover_timer"):
            self._clear_completion_hover()
            self._last_cursor_line_rect = None
        super().scrollContentsBy(dx, dy)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._remap_aligned_mouse_cursor(event, preserve_anchor=True)
            if not self.textCursor().hasSelection():
                self.call_clicked.emit(self)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._reset_cursor_blink()
        # 同一结构化代码页包含多个函数正文，只有真正获得焦点的编辑框
        # 才能显示当前行背景；获得焦点时立即重建高亮状态。
        self._refresh_extra_selections()

    def set_selection_colors(self, background: str, foreground: str) -> None:
        """单独同步选区颜色，供结构化页面统一表格和正文高亮。"""
        self._selection_background = str(background)
        self._selection_foreground = str(foreground)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Highlight, QColor(self._selection_background))
        palette.setColor(
            QPalette.ColorRole.HighlightedText,
            QColor(self._selection_foreground),
        )
        self.setPalette(palette)
        self.viewport().setPalette(palette)
        self._apply_selection_style(
            self._selection_background,
            self._selection_foreground,
            background_color=self._editor_background,
            foreground_color=self._editor_foreground,
        )
        self.viewport().update()

    def _apply_selection_style(
        self,
        background: str,
        foreground: str,
        *,
        background_color: str | None = None,
        foreground_color: str | None = None,
    ) -> None:
        """替换本控件的选区样式块，保留其他控件级 QSS。"""
        if self._selection_style_block:
            stylesheet = self.styleSheet().replace(self._selection_style_block, "")
        else:
            stylesheet = self.styleSheet()
        block = (
            f"{_SELECTION_STYLE_MARKER} QPlainTextEdit {{"
            + (
                f" background-color: {background_color};"
                if background_color is not None
                else ""
            )
            + (
                f" color: {foreground_color};"
                if foreground_color is not None
                else ""
            )
            + f" selection-background-color: {background};"
            + f" selection-color: {foreground}; }}"
        )
        self._selection_style_block = block
        self.setStyleSheet(stylesheet.rstrip() + " " + block)

    def _aligned_body_shift(self, block, row: FlowGuideRow) -> float:
        """返回流程行视觉左移量，供绘制和鼠标命中共用。

        普通正文与所属流程头同列；内嵌流程头向右移动一个完整流程槽，
        尾部和分支跟随对应头部，源码缩进本身保持不变。
        """
        if row.role not in {"body", "start", "branch", "tail"} or not row.lane_indents:
            return 0.0
        text = block.text()
        leading_len = len(text) - len(text.lstrip())
        actual_indent = len(text[:leading_len].expandtabs(4))
        target_offset = self._flow_visual_indent(block.blockNumber(), row)
        # 位移允许为负：当当前字体下四个源码空格不足一个固定流程槽时，
        # 内嵌命令需要向右补齐，才能让下一层轨道落在外层文字起点。
        return actual_indent * self._cached_space_width - target_offset

    def _flow_visual_indent(self, block_number: int, row: FlowGuideRow) -> float:
        """返回布局阶段缓存的视觉缩进像素。"""
        del block_number  # 保留参数以兼容编辑器内部扩展调用。
        return float(row.visual_level * FLOW_LANE_OFFSET)

    def _remap_aligned_mouse_cursor(self, event, *, preserve_anchor: bool = False) -> None:
        """把视觉左移后的正文点击位置映射回源码光标位置。"""
        if (self.isReadOnly()
                or (event.button() != Qt.MouseButton.LeftButton
                    and not event.buttons() & Qt.MouseButton.LeftButton)):
            return
        point = event.position().toPoint()
        probe = self.cursorForPosition(point)
        block = probe.block()
        if not block.isValid() or block.blockNumber() >= len(self._flow_layout.rows):
            return
        row = self._flow_layout.rows[block.blockNumber()]
        shift = self._aligned_body_shift(block, row)
        # 结构化正文的行号栏在控件外部，流程命令本身仍需向右让出
        # 装饰槽；点击这些行时要先扣除同样的视觉偏移再反算源码位置。
        flow_offset = (
            FLOW_LANE_OFFSET
            if self._external_line_number_area and row.lane_indents
            else 0
        )
        if abs(shift) <= 0.5 and not flow_offset:
            return
        # ``cursorForPosition`` 只按命中文字命中，宽字符或点击在字符边缘时
        # 容易把光标放到相邻字符。使用同一 QTextLayout 的插入边界计算，
        # 让中文、英文和混合文本都按实际字形位置取最近的字符间隙。
        layout = block.layout()
        line = layout.lineForTextPosition(max(0, probe.positionInBlock()))
        if not line.isValid():
            line = layout.lineAt(0)
        if not line.isValid():
            return
        # 光标命中使用 viewport 坐标，而 QTextLine 的 x 坐标以布局原点为基准。
        # contentOffset() 已经包含文档边距和滚动量，因此先还原到源码布局位置，
        # 再加回视觉重绘移走的缩进宽度。
        source_x = point.x() - flow_offset + shift - self.contentOffset().x()
        offset = line.xToCursor(source_x, QTextLine.CursorPosition.CursorBetweenCharacters)
        offset = max(line.textStart(), min(line.textStart() + line.textLength(), offset))
        mapped = QTextCursor(block)
        mapped.setPosition(block.position() + offset)
        if preserve_anchor:
            current = self.textCursor()
            anchor = current.anchor()
            endpoint = mapped.position()
            mapped.setPosition(anchor)
            mapped.setPosition(endpoint, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(mapped)

    def _visual_cursor_rect(self) -> QRect | None:
        """返回光标在最终视觉文本中的位置。"""
        cursor = self.textCursor()
        if cursor.hasSelection() or not cursor.block().isValid():
            return None
        rect = self.cursorRect(cursor)
        block_number = cursor.block().blockNumber()
        if block_number < len(self._flow_layout.rows):
            row = self._flow_layout.rows[block_number]
            if self._external_line_number_area and row.lane_indents:
                rect.translate(FLOW_LANE_OFFSET, 0)
            shift = self._aligned_body_shift(cursor.block(), row)
            if abs(shift) > 0.5:
                rect.translate(-round(shift), 0)
        return rect

    def _reset_cursor_blink(self) -> None:
        """光标移动或输入后立即显示光标，并重新开始闪烁周期。"""
        self._cursor_visible = True
        if self.hasFocus() and not self.isReadOnly():
            self._cursor_blink_timer.start()
        else:
            self._cursor_blink_timer.stop()
        self._update_cursor_and_flow_guides()

    def _restart_cursor_blink_timer(self) -> None:
        """只重置闪烁计时，不重复请求一次完整视口重绘。"""
        self._cursor_visible = True
        if self.hasFocus() and not self.isReadOnly():
            self._cursor_blink_timer.start()
        else:
            self._cursor_blink_timer.stop()

    def _update_cursor_and_flow_guides(self) -> None:
        """只刷新自绘光标和当前行边框涉及的区域。"""
        viewport = self.viewport()
        block = self.textCursor().block()
        current = self._current_line_update_rect(block)
        previous = self._last_cursor_line_rect
        dirty = current
        if previous is not None and previous.isValid():
            dirty = previous.united(current) if current.isValid() else previous
        if dirty.isValid():
            dirty = dirty.adjusted(0, -2, 0, 2).intersected(viewport.rect())
            viewport.update(dirty)
            if self.line_number_area is not None:
                self.line_number_area.update(
                    0, dirty.top(), self.line_number_area.width(), dirty.height()
                )
        else:
            viewport.update()
        self._last_cursor_line_rect = current if current.isValid() else None

    def _current_line_update_rect(self, block: QTextBlock | None = None) -> QRect:
        """返回当前行边框和自绘光标共同需要刷新的矩形。"""
        block = block or self.textCursor().block()
        if not block.isValid() or not block.isVisible():
            return QRect()
        top = self._block_text_top(block)
        return QRect(
            0, top, self.viewport().width(), self._block_text_height(block)
        ).intersected(self.viewport().rect())

    def _toggle_cursor_visibility(self) -> None:
        """切换自绘光标可见状态。"""
        if not self.hasFocus() or self.isReadOnly() or self.textCursor().hasSelection():
            self._cursor_visible = True
            self._cursor_blink_timer.stop()
            return
        self._cursor_visible = not self._cursor_visible
        self._update_cursor_and_flow_guides()

    def set_completion_words(self, words: list[str] | set[str]) -> None:
        """设置代码补全候选词列表。"""
        self._completer.set_completion_entries(
            (str(word), str(word), "项目符号", "", (str(word).casefold(),), True, "项目符号")
            for word in sorted(set(words), key=str.casefold)
        )

    def set_completion_entries(self, entries) -> None:
        """设置带类别、别名和说明的智能提示候选。"""
        self._completer.set_completion_entries(entries)

    def display_line_number(self, block_number: int) -> int:
        """返回左侧栏显示编号；普通源码模式与真实源码行一致。"""
        return self._first_display_line_number + block_number

    def source_line_number(self, block_number: int) -> int:
        """返回文本块对应的真实源码行，用于断点和双向映射。"""
        return self._first_line_number + block_number

    def line_number_span(self) -> int:
        """返回当前编辑器在共享可见编号中占用的行数。"""
        return self.blockCount()

    def source_line_span(self) -> int:
        """返回当前编辑器实际源码占用的物理行数。"""
        return self.blockCount()

    @property
    def source_line_map(self) -> SourceLineMap:
        """返回当前文本快照对应的源码双向映射。"""
        return self._source_line_map

    def set_source_mapping_context(
        self,
        file_id: str = "",
        *,
        statement_ids: dict[int, str] | None = None,
    ) -> None:
        """设置源码文件和稳定语句 ID 上下文，并立即重建行映射。"""
        self._source_file_id = str(file_id)
        self._source_statement_ids = dict(statement_ids or {})
        self._rebuild_source_line_map()

    def source_line_for_block(self, block_number: int):
        """将编辑器物理行映射为源码行状态。"""
        return self._source_line_map.editor_to_source(block_number)

    def block_for_source_line(self, source_line: int):
        """将源码行映射为对应的 QTextBlock；隐藏行仍可定位。"""
        ref = self._source_line_map.source_to_editor(self._source_file_id, source_line)
        if ref is None:
            return None
        block = self.document().findBlockByNumber(ref.physical_row)
        return block if block.isValid() else None

    def _rebuild_source_line_map(self) -> None:
        """根据最新流程布局重建源码行到编辑器行的映射。"""
        lines = self._source_mapping_lines()
        layout = self._flow_layout
        self._source_line_map = SourceLineMap.from_flow_layout(
            lines,
            layout,
            file_id=self._source_file_id,
            first_source_line=self._first_line_number,
            embedded=self._source_mapping_embedded(),
            hidden_rows=self._hidden_flow_rows,
            statement_ids=self._source_statement_ids,
        )

    def _source_mapping_lines(self) -> list[str]:
        """返回行映射使用的源码文本；子类可提供逻辑缩进投影。"""
        return self.toPlainText().split("\n")

    def _source_mapping_embedded(self) -> bool:
        """返回源码映射是否启用表格结构策略；基础编辑器始终关闭。"""
        return False

    def _structural_hidden_commands(self) -> frozenset[str]:
        """返回需要实际隐藏的流程命令；由表格代码框按需提供。"""
        return frozenset()

    def _flow_only_text_fallback(
        self,
        text: str,
        block_number: int | None = None,
    ) -> bool:
        """布局延迟时是否按源码文本隐藏结构行。"""
        del text, block_number
        return False

    def _hold_flow_layout_during_edit(
        self,
        lines: list[str],
        changed_rows: tuple[int, int] | None,
    ) -> bool:
        """允许子类在短暂编辑期间沿用旧流程布局。"""
        del lines, changed_rows
        return False

    def _begin_structural_flow_head_edit(self) -> bool:
        """开始编辑结构流程头；普通源码编辑器无需额外状态。"""
        return False

    def _structural_flow_head_delete_crosses_line(self, event) -> bool:
        """返回当前删除是否会越过正在编辑的结构流程头。"""
        del event
        return False

    def _cursor_on_protected_flow_command(self) -> bool:
        """返回光标是否位于受保护的表格结构命令。"""
        return False

    def _delete_blank_flow_line_enabled(self) -> bool:
        """返回是否启用块内纯缩进空行退格删除。"""
        return False

    def set_line_number_origin(
        self,
        first_line_number: int,
        minimum_width: int = 36,
        *,
        display_first_line_number: int | None = None,
    ) -> None:
        if first_line_number < 1:
            raise ValueError("起始行号必须大于零")
        display_first = (
            first_line_number
            if display_first_line_number is None
            else int(display_first_line_number)
        )
        if display_first < 1:
            raise ValueError("显示起始行号必须大于零")
        if (first_line_number, display_first, minimum_width) == (
            self._first_line_number,
            self._first_display_line_number,
            self._minimum_line_number_width,
        ):
            return
        self._first_line_number = first_line_number
        self._first_display_line_number = display_first
        self._minimum_line_number_width = minimum_width
        self._rebuild_source_line_map()
        self.update_line_number_width(0)
        if self.line_number_area is not None:
            self.line_number_area.update()

    def line_number_width(self):
        return self.required_line_number_width(self.blockCount() - 1)

    def required_line_number_width(self, last_block_number: int) -> int:
        """返回给定末行编号所需的边栏宽度，供组合编辑器统一对齐。"""
        return self.required_line_number_width_for_line(
            self.display_line_number(max(0, last_block_number))
        )

    def required_line_number_width_for_line(self, last_line_number: int) -> int:
        """返回给定最终显示行号所需的边栏宽度。"""
        if not self._show_line_numbers and not self._show_breakpoint_gutter and not self.flow_folding_enabled():
            return 0
        if not self._show_line_numbers and not self._show_breakpoint_gutter and self.flow_folding_enabled():
            return self.fold_marker_gutter_width()
        last_line = str(max(1, int(last_line_number)))
        fold_width = self.fold_marker_gutter_width() if self.flow_folding_enabled() else 0
        # 流程线绘制在正文缩进空白中，行号栏只容纳断点、数字和折叠标记。
        breakpoint_width = self.breakpoint_gutter_width()
        number_width = (
            self.fontMetrics().horizontalAdvance(last_line) + 2 * self.gutter_item_padding()
            if self._show_line_numbers
            else 0
        )
        # 断点、行号和折叠标记分别占独立横向槽位，每个项目两侧保留
        # 相同间距；图标和槽宽随字号同步缩放。
        content_width = (
            breakpoint_width
            + number_width
            + fold_width
            + LINE_NUMBER_TRAILING_PADDING
        )
        minimum_width = (
            self._minimum_line_number_width + LINE_NUMBER_TRAILING_PADDING
            if self._show_line_numbers
            else breakpoint_width + fold_width + LINE_NUMBER_TRAILING_PADDING
        )
        return max(minimum_width, content_width)

    def flow_guide_width(self) -> int:
        # 有无代码块都保留同一槽位，输入第一个条件时正文起点也不移动。
        return FLOW_GUIDE_GUTTER_WIDTH if self._show_flow_guides else 0

    def fold_marker_gutter_width(self) -> int:
        """行号栏右侧为折叠标记预留的点击宽度。"""
        return self.gutter_metrics().slot_width if self.flow_folding_enabled() else 0

    def gutter_metrics(self):
        """返回当前字体对应的行号栏图标和槽位尺寸。"""
        return self._cached_gutter_metrics

    def gutter_item_padding(self) -> int:
        """返回断点、行号和折叠项目使用的统一横向间距。"""
        return self.gutter_metrics().item_padding

    def breakpoint_gutter_width(self) -> int:
        """返回随字体缩放的断点槽位宽度。"""
        return self.gutter_metrics().slot_width if self._show_breakpoint_gutter else 0

    def fold_marker_right(self, area_width: int) -> int:
        """返回折叠箭头右端坐标，使其在独立槽位内水平居中。"""
        metrics = self.gutter_metrics()
        marker_left = (
            int(area_width)
            - LINE_NUMBER_TRAILING_PADDING
            - self.fold_marker_gutter_width()
        )
        marker_x = marker_left + (self.fold_marker_gutter_width() - metrics.fold_marker_size) // 2
        return max(0, marker_x + metrics.fold_marker_size)

    def fold_marker_hit_start(self, area_width: int) -> int:
        """返回折叠标记独立点击槽的左边界。"""
        return max(
            0,
            int(area_width)
            - LINE_NUMBER_TRAILING_PADDING
            - self.fold_marker_gutter_width(),
        )

    @staticmethod
    def flow_guide_gutter_width() -> int:
        """返回代码块连接线的固定槽位宽度。"""
        return FLOW_GUIDE_GUTTER_WIDTH

    def flow_folding_enabled(self) -> bool:
        """返回当前编辑器是否启用了流程折叠栏。"""
        return self._show_flow_guides and self._show_fold_markers

    def line_number_text_geometry(self) -> tuple[int, int]:
        """返回行号数字区域，避开断点圆点和折叠标记。"""
        area_width = self.line_number_area.width() if self.line_number_area is not None else 0
        return self.line_number_text_geometry_for_width(area_width)

    def line_number_text_geometry_for_width(self, area_width: int) -> tuple[int, int]:
        """按指定行号栏宽度返回数字区域，供结构化编辑器共享栏复用。"""
        padding = self.gutter_item_padding()
        left = self.breakpoint_gutter_width() + padding
        right = (
            self.fold_marker_gutter_width()
            + padding
            + LINE_NUMBER_TRAILING_PADDING
        )
        width = max(1, int(area_width) - right - left)
        return left, width

    def set_external_line_number_area(self, enabled: bool, width: int = 0) -> None:
        """切换为由外部组件绘制行号、断点和折叠标记的模式。"""
        enabled = bool(enabled)
        width = max(0, int(width))
        if self._external_line_number_area == enabled and self._external_line_number_width == width:
            return
        self._external_line_number_area = enabled
        self._external_line_number_width = width if enabled else 0
        if self.line_number_area is not None:
            if enabled:
                self.line_number_area.hide()
            else:
                self.line_number_area.show()
        self.update_line_number_width(0)
        self.viewport().update()

    def _refresh_flow_guides(self, immediate: bool = False) -> None:
        text = self.toPlainText()
        if self._readonly_preview_without_flow_guides():
            self._flow_text = text
            self._pending_flow_text = None
            self._pending_flow_rows = None
            return
        if text != self._flow_text and self._collapsed_flow_starts:
            # 文本行发生变化后，旧行号已经不能可靠对应原折叠块；
            # 自动展开，避免折叠状态错套到另一段代码。
            self._collapsed_flow_starts.clear()
            self._force_full_flow_refresh = True
        if text == self._flow_text and self._pending_flow_text is None:
            return
        self._pending_flow_text = text
        if not immediate:
            # 用户编辑会在同一次按键结束时主动提交布局，不必同时启动
            # 45ms 定时器；程序化修改仍保留延迟合并机制。
            if self._completion_input or getattr(self, "_syncing_edit", False):
                return
            self._flow_timer.start()
            return
        self._flow_timer.stop()
        self._apply_flow_guides()

    def _flush_pending_flow_layout(
        self,
        *,
        first_row: int | None = None,
        last_row: int | None = None,
    ) -> None:
        """提交 textChanged 已捕获的最新文本，避免再次提取整篇源码。"""
        if self._pending_flow_text is None:
            return
        self._flow_timer.stop()
        if first_row is not None and last_row is not None:
            pending = self._pending_flow_rows
            if pending is None:
                self._pending_flow_rows = (first_row, last_row)
            else:
                self._pending_flow_rows = (
                    min(pending[0], first_row), max(pending[1], last_row)
                )
        self._apply_flow_guides()

    def _apply_flow_guides(self) -> None:
        text = self._pending_flow_text
        if text is None:
            return
        self._pending_flow_text = None
        if text == self._flow_text and not self._force_full_flow_refresh:
            self._pending_flow_rows = None
            return
        lines = text.split("\n")
        changed_rows = self._pending_flow_rows
        self._pending_flow_rows = None
        # 流程头编辑期间只更新文本快照，暂时沿用编辑前的结构布局。
        # 这样逐字退格不会让隐藏的“否则/如果结束”在校验前闪现。
        if self._hold_flow_layout_during_edit(lines, changed_rows):
            self._flow_text = text
            self._force_full_flow_refresh = False
            self._rebuild_source_line_map()
            return
        reused_layout = (
            not self._force_full_flow_refresh
            and changed_rows is not None
            and refresh_flow_guide_rows(
                lines, self._flow_layout, changed_rows[0], changed_rows[1]
            )
        )
        self._force_full_flow_refresh = False
        if not reused_layout:
            self._flow_layout = build_flow_guides(lines)
            self._flow_tail_heads = {end: start for start, end in self._flow_layout.fold_ranges.items()}
        self._flow_text = text
        if reused_layout:
            return
        if not self._show_flow_guides:
            return
        self._collapsed_flow_starts.intersection_update(self._flow_layout.fold_ranges)
        self._last_flow_row = max((index for index, line in enumerate(lines) if line.strip()), default=-1)
        self._apply_flow_fold_visibility(emit_layout_change=False)
        self.update_line_number_width(0)
        if self.line_number_area is not None:
            self.line_number_area.update()
        self.flow_layout_changed.emit()

    def _apply_visible_flow_text_layout_positions(self, rect: QRect) -> None:
        """在 Qt 原生绘制前设置可见正文位移，避免扫描整篇文档。"""
        block = self._first_painted_block(rect.top())
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        while block.isValid() and top <= rect.bottom():
            number = block.blockNumber()
            offset = 0.0
            if self._show_flow_guides and number < len(self._flow_layout.rows):
                row = self._flow_layout.rows[number]
                shift = self._aligned_body_shift(block, row)
                flow_offset = (
                    FLOW_LANE_OFFSET
                    if self._external_line_number_area and row.lane_indents
                    else 0
                )
                offset = flow_offset - shift
            layout = block.layout()
            position = layout.position()
            if abs(position.x() - offset) > 0.5:
                layout.setPosition(QPointF(offset, position.y()))
            top += max(0, round(self.blockBoundingRect(block).height()))
            block = block.next()

    def toggle_flow_fold(self, start_row: int) -> bool:
        """切换指定流程头的折叠状态，返回该行是否可折叠。"""
        if start_row not in self._flow_layout.fold_ranges:
            return False
        if start_row in self._collapsed_flow_starts:
            self._collapsed_flow_starts.remove(start_row)
        else:
            self._collapsed_flow_starts.add(start_row)
            start_block = self.document().findBlockByNumber(start_row)
            if start_block.isValid():
                self.setTextCursor(QTextCursor(start_block))
        self._apply_flow_fold_visibility()
        return True

    def reveal_block(self, block_number: int) -> bool:
        """展开包含目标物理文本块的流程，永久隐藏的结构行仍保持隐藏。"""
        block = self.document().findBlockByNumber(block_number)
        if not block.isValid():
            return False
        containing = {
            start for start in self._collapsed_flow_starts
            if start < block_number <= self._flow_layout.fold_ranges.get(start, start)
        }
        if containing:
            self._collapsed_flow_starts.difference_update(containing)
            self._apply_flow_fold_visibility()
        return block.isVisible()

    def _apply_flow_fold_visibility(self, *, emit_layout_change: bool = True) -> None:
        """根据全部折叠范围一次性更新文本块，正确处理嵌套折叠。"""
        fold_hidden_rows: set[int] = set()
        for start_row in self._collapsed_flow_starts:
            end_row = self._flow_layout.fold_ranges.get(start_row, start_row)
            fold_hidden_rows.update(range(start_row + 1, end_row + 1))
        hidden_commands = self._structural_hidden_commands()
        structural_hidden_rows = {
            index
            for index, row in enumerate(self._flow_layout.rows)
            if (
                row.command in hidden_commands
                and row.role in {"branch", "tail"}
                and row.lane >= 0
            )
        }
        self._fold_hidden_flow_rows = fold_hidden_rows
        self._structural_hidden_flow_rows = structural_hidden_rows
        hidden_rows = fold_hidden_rows | structural_hidden_rows
        self._hidden_flow_rows = hidden_rows
        self._rebuild_source_line_map()

        visibility_changed = False
        block = self.document().firstBlock()
        while block.isValid():
            visible = block.blockNumber() not in hidden_rows
            if block.isVisible() != visible:
                block.setVisible(visible)
                block.setLineCount(1 if visible else 0)
                visibility_changed = True
            block = block.next()
        if visibility_changed:
            self.document().markContentsDirty(0, self.document().characterCount())
        cursor = self.textCursor()
        if cursor.blockNumber() in hidden_rows:
            replacement = cursor.block().next()
            while replacement.isValid() and replacement.blockNumber() in hidden_rows:
                replacement = replacement.next()
            if not replacement.isValid():
                replacement = cursor.block().previous()
                while replacement.isValid() and replacement.blockNumber() in hidden_rows:
                    replacement = replacement.previous()
            if replacement.isValid():
                self.setTextCursor(QTextCursor(replacement))
        self.viewport().update()
        if self.line_number_area is not None:
            self.line_number_area.update()
        if emit_layout_change:
            self.flow_layout_changed.emit()

    def visible_block_count(self) -> int:
        """返回折叠后实际显示的文本行数。"""
        return max(1, self.blockCount() - len(self._hidden_flow_rows))

    def stop_deferred_updates(self) -> None:
        """停止编辑器销毁前的延迟布局任务。"""
        self._line_formatter.stop()
        self._flow_timer.stop()
        self._cursor_blink_timer.stop()
        self._clear_completion_hover()
        self._pending_flow_text = None
        self._pending_flow_rows = None
        self._force_full_flow_refresh = False

    def update_line_number_width(self, _new_block_count):
        line_width = self.line_number_width()
        # 结构化编辑器的共享行号栏位于正文控件之外，正文内部只给流程线
        # 绘制留白；普通源码编辑器继续把自己的行号栏计入边距。
        if self._external_line_number_area:
            # 行号栏已经由父级布局占位，正文视口不再额外向右缩进；
            # 流程线和文字的窄间距由绘制层统一保留，避免代码整体右移。
            desired_margin = 0
        else:
            desired_margin = line_width
        margins = self.viewportMargins()
        if margins.left() != desired_margin:
            # 更新共享行号栏时只改变左侧栏位，保留其余方向的布局边距。
            self.setViewportMargins(
                desired_margin,
                margins.top(),
                margins.right(),
                margins.bottom(),
            )
        self._position_gutters()

    def _position_gutters(self):
        content_rect = self.contentsRect()
        if self.line_number_area is not None:
            self.line_number_area.setGeometry(
                QRect(content_rect.left(), content_rect.top(), self.line_number_width(), content_rect.height())
            )

    def update_line_number_area(self, rect, dy):
        # Qt 退出阶段偶尔会在信号参数已经失效时再次触发 updateRequest；
        # 行号栏不应阻止编辑器正常销毁。
        if self.line_number_area is None or not isinstance(rect, QRect):
            return
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_gutters()

    def paintEvent(self, event):
        """先绘制原生文本，再补绘视觉正文、光标和流程线。"""
        self._apply_visible_flow_text_layout_positions(event.rect())
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        # 流程几何遍历使用完整视口，包含向相邻行投影的隐藏节点。
        # QWidget 的系统刷新区域仍然有效，扩大逻辑裁剪不能保证整屏
        # 写入；闪烁验收需检查真实 paint region，见流程线绘制维护文档。
        flow_rect = (
            self.viewport().visibleRegion().boundingRect().united(event.rect())
            if self._show_flow_guides and self._flow_layout.depth
            else event.rect()
        )
        painter.setClipRect(flow_rect)
        # 原生正文先完成背景和文字绘制，再叠加当前行上下边框，避免边框
        # 被 QPlainTextEdit 的视口背景覆盖。
        self._paint_current_line_background(painter, event.rect())
        # 先绘制光标，再绘制流程线。行首光标可能与命令头左侧
        # L 形连接线的端点重叠，流程线必须位于上层，避免随光标
        # 闪烁出现断点。
        self._paint_visual_cursor(painter, flow_rect)
        if self._show_flow_guides and self._flow_layout.depth:
            self._paint_flow_guides(painter, flow_rect)
        painter.end()

    def _paint_current_line_background(self, painter: QPainter, rect: QRect) -> None:
        """绘制当前行上下边框，不填充整行背景。"""
        if (
            not self._current_line_highlight_enabled()
            or not self.hasFocus()
        ):
            return
        block = self.textCursor().block()
        if not block.isValid() or not block.isVisible():
            return
        if self._is_hidden_embedded_flow_row(block.blockNumber()):
            return
        top = self._block_text_top(block)
        bottom = top + self._block_text_height(block)
        border_width = CURRENT_LINE_BORDER_WIDTH
        # 上下线位于文字布局矩形外侧，避免覆盖行首/行尾文字的实际像素。
        # 外移后的边框仍可能落在局部刷新区域之外，因此命中判断要把
        # 边框宽度纳入，保证光标切换时外侧横线能够及时擦除和重绘。
        if (
            bottom + border_width <= rect.top()
            or top - border_width >= rect.bottom()
        ):
            return
        self._draw_current_line_border(
            painter,
            QRect(0, top, self.viewport().width(), max(1, bottom - top)),
            rect,
            # 行号栏负责整个编辑页最左侧边框，正文只负责最右侧边框；
            # 交界处不重复绘制竖线，避免出现中间的多余边框。
            draw_left=False,
            draw_right=True,
        )

    def _draw_current_line_border(
        self,
        painter: QPainter,
        row: QRect,
        clip: QRect,
        *,
        draw_left: bool = True,
        draw_right: bool = True,
    ) -> None:
        """绘制当前行矩形边框，并按所在画布选择左右外框。"""
        if row.height() <= 0 or row.width() <= 0:
            return
        color = QColor(self._current_line_background)
        color.setAlpha(_CURRENT_LINE_BORDER_ALPHA)
        width = min(CURRENT_LINE_BORDER_WIDTH, row.height(), max(1, row.width()))
        # 上下边框在行矩形外侧，命中检测也要使用扩展后的范围。
        visible = row.adjusted(0, -width, 0, width).intersected(clip)
        if not visible.isValid():
            return

        def fill(rect: QRect) -> None:
            """只在边框和裁剪区的交集内绘制。"""
            clipped = rect.intersected(clip)
            if clipped.isValid():
                painter.fillRect(clipped, color)

        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        # 上下边框绘制在文字布局矩形外侧。这样边框不会覆盖文字首行和
        # 末行的实际像素，行距变化时也不会把边框误看成内边框。
        outer_left = row.left() - width
        outer_width = row.width() + width * 2
        fill(QRect(outer_left, row.top() - width, outer_width, width))
        fill(QRect(outer_left, row.bottom() + 1, outer_width, width))
        interior_height = row.height()
        if interior_height > 0:
            if draw_left:
                fill(QRect(row.left(), row.top(), width, interior_height))
            if draw_right:
                fill(QRect(row.right() - width + 1, row.top(), width, interior_height))
        painter.restore()

    def _block_text_height(self, block: QTextBlock) -> int:
        """返回固定视觉行高，避免中文回退字体撑开当前行背景。"""
        layout = block.layout()
        line_count = layout.lineCount() if layout is not None else 0
        document_layout = self.document().documentLayout()
        base_height = getattr(document_layout, "_row_height", 0.0)
        spacing = float(getattr(document_layout, "line_spacing", 1.0))
        if base_height > 0 and line_count > 0:
            return max(1, round(base_height * spacing * line_count))
        height = layout.boundingRect().height() if layout is not None else 0.0
        return max(1, round(height or self.fontMetrics().lineSpacing()))

    def _block_text_top(self, block: QTextBlock) -> int:
        """按首个视觉文字行的中心反推背景顶部，保证文字垂直居中。"""
        block_rect = self.blockBoundingGeometry(block).translated(self.contentOffset())
        layout = block.layout()
        if layout is None or not layout.lineCount():
            return round(block_rect.top())
        line = layout.lineAt(0)
        row_height = max(1, round(self._block_text_height(block) /
                                   max(1, layout.lineCount())))
        centered_top = line.y() + line.height() / 2 - row_height / 2
        return round(block_rect.top() + centered_top)

    def _block_line_middle(self, block: QTextBlock, *, last: bool = False) -> int:
        """读取实际文字行中心，行号和流程连接共用居中后的 Qt 布局。"""
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        layout = block.layout()
        if layout is not None and layout.lineCount():
            line = layout.lineAt(layout.lineCount() - 1 if last else 0)
            return round(top + line.y() + line.height() / 2)
        return round(top + self.fontMetrics().height() / 2)

    def _paint_visual_cursor(self, painter: QPainter, rect: QRect) -> None:
        """在正文视觉坐标中绘制高对比度插入光标。"""
        if not self.hasFocus() or not self._cursor_visible:
            return
        cursor_rect = self._visual_cursor_rect()
        if cursor_rect is None:
            return
        # QTextCursor 在行首/行尾返回宽度为 0 的矩形，QRect.intersects
        # 会把 x=0 的首列误判为不可见；按光标线宽扩展命中区域，确保
        # 首列光标不会因恰好贴住视口边界而被跳过或裁掉。
        cursor_width = max(1, self._cursor_paint_width)
        paint_rect = cursor_rect.adjusted(
            -(cursor_width // 2), 0, (cursor_width + 1) // 2, 0
        )
        if not paint_rect.intersects(rect):
            return
        painter.save()
        pen = painter.pen()
        pen.setColor(QColor(self._cursor_color))
        pen.setWidth(self._cursor_paint_width)
        pen.setStyle(Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        x = max(cursor_width // 2, cursor_rect.left())
        painter.drawLine(x, cursor_rect.top(), x, cursor_rect.bottom())
        painter.restore()

    def _flow_text_background(self, block, palette: QPalette) -> QColor:
        """返回擦除原始正文时需要恢复的行背景颜色。"""
        line = self.source_line_number(block.blockNumber())
        if line in self._breakpoint_lines:
            return QColor("#6b3030")
        if (
            self._current_line_highlight_enabled()
            and block == self.textCursor().block()
            and not self._is_hidden_embedded_flow_row(block.blockNumber())
        ):
            return palette.base().color()
        return palette.base().color()

    def _is_hidden_embedded_flow_row(self, block_number: int) -> bool:
        """判断表格正文中是否为仅显示流程线的条件节点行。"""
        block = self.document().findBlockByNumber(block_number)
        ref = self._source_line_map.editor_to_source(block_number)
        if ref is not None and ref.display_mode.value == "flow_only":
            return True
        # 文本刚发生变化时流程布局可能仍在延迟刷新，直接读取源码行
        # 避免覆盖编辑层在这段时间把结构命令重新绘制出来。
        return block.isValid() and self._flow_only_text_fallback(
            block.text(), block_number
        )

    def paint_line_numbers(self, event):
        if self.line_number_area is None:
            return
        painter = QPainter(self.line_number_area)
        # 文档首尾留白应与正文底色一致；实际代码行再由
        # ``paint_line_numbers_at`` 覆盖为行号栏配置色。
        painter.fillRect(event.rect(), self.viewport().palette().base().color())
        self.paint_line_numbers_at(painter, event.rect(), self.line_number_area.width())
        painter.end()

    def _first_painted_block(self, clip_top: int):
        """从裁剪区附近开始绘制，兼容外层滚动的完整高度正文。

        预留前一可见行及其隐藏结构，保证分支、结束箭头跨行投影完整。
        Qt 的命中测试使用内部布局索引，避免 Python 每帧从正文首行遍历。
        """
        first = self.firstVisibleBlock()
        if clip_top <= 0:
            return first
        block = self.cursorForPosition(QPoint(0, clip_top)).block()
        if block.blockNumber() <= first.blockNumber():
            return first
        previous = block.previous()
        while previous.isValid() and previous.blockNumber() >= first.blockNumber():
            block = previous
            if block.isVisible():
                break
            previous = previous.previous()
        return block

    def paint_line_numbers_at(self, painter: QPainter, clip_rect: QRect,
                              area_width: int, y_offset: int = 0,
                              background_color: QColor | None = None) -> None:
        """在指定画布中绘制当前编辑器的可见行号区域。

        ``StructuredCodeEditor`` 使用该接口把多个正文映射到同一个行号栏，
        这里的 y 偏移是正文 viewport 在共享栏中的坐标。
        """
        area_width = max(0, int(area_width))
        if area_width <= 0:
            return
        metrics = self.gutter_metrics()
        font_height = self.fontMetrics().height()
        breakpoint_width = self.breakpoint_gutter_width()
        text_left, text_width = self.line_number_text_geometry_for_width(area_width)
        # 行号栏底色只覆盖实际文档高度。短正文顶部的文档留白和末行后的
        # 剩余区域使用编辑器底色，避免侧栏形成多余的上下色块。
        painter.save()
        painter.setClipRect(clip_rect, Qt.ClipOperation.IntersectClip)
        first_document_block = self.document().firstBlock()
        last_document_block = self.document().lastBlock()
        if first_document_block.isValid() and last_document_block.isValid():
            content_top = max(
                0,
                round(
                    self.blockBoundingGeometry(first_document_block)
                    .translated(self.contentOffset())
                    .top() + y_offset
                ),
            )
            content_bottom = min(
                clip_rect.bottom() + 1,
                round(
                    self.blockBoundingGeometry(last_document_block)
                    .translated(self.contentOffset())
                    .bottom() + y_offset
                ),
            )
            if content_bottom > content_top:
                # 行号栏与对应代码编辑框使用同一底色，不再为每段正文
                # 叠加独立深色背景，多个函数排列时保持为一个连续代码页。
                painter.fillRect(
                    QRect(0, content_top, area_width, content_bottom - content_top),
                    background_color or QColor(self._line_number_background),
                )
        block = self._first_painted_block(clip_rect.top() - y_offset)
        # 逐块调用 blockBoundingGeometry 会再次进入自定义文档布局；长正文
        # 在每次按键后重绘行号栏时会放大为 O(行数²) 的 Qt 调用。首块只取
        # 一次绝对位置，后续按块高度递推，隐藏块高度为零时仍保持坐标正确。
        first_rect = self.blockBoundingGeometry(block).translated(self.contentOffset())
        block_top = first_rect.top()
        block_number = block.blockNumber()
        while block.isValid():
            height = self.blockBoundingRect(block).height()
            top = round(block_top) + y_offset
            bottom = round(block_top + height) + y_offset
            if top > clip_rect.bottom():
                break
            if block.isVisible() and bottom >= clip_rect.top():
                layout = block.layout()
                if layout is not None and layout.lineCount():
                    line = layout.lineAt(0)
                    middle = round(block_top + line.y() + line.height() / 2) + y_offset
                else:
                    middle = round(block_top + self.fontMetrics().height() / 2) + y_offset
                # 行号栏与正文共用当前行上下边框，不再填充整行颜色。
                if (
                    self._current_line_highlight_enabled()
                    and self.hasFocus()
                    and block == self.textCursor().block()
                    and not self._is_hidden_embedded_flow_row(block_number)
                ):
                    current_row = QRect(
                        0,
                        self._block_text_top(block) + y_offset,
                        area_width,
                        self._block_text_height(block),
                    )
                    self._draw_current_line_border(
                        painter,
                        current_row,
                        clip_rect,
                        # 共享行号栏绘制整页最左边框，正文负责右边框。
                        draw_left=True,
                        draw_right=False,
                    )
                if (self._show_breakpoint_gutter
                        and self.source_line_number(block_number) in self._breakpoint_lines):
                    diameter = metrics.breakpoint_diameter
                    left = (breakpoint_width - diameter) // 2
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(left, middle - diameter // 2, diameter, diameter)
                if self._show_line_numbers:
                    painter.setPen(QColor(self._line_number_foreground))
                    painter.drawText(
                        text_left,
                        middle - font_height // 2,
                        text_width,
                        font_height,
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        str(self.display_line_number(block_number)),
                    )
                if self._show_fold_markers and block_number in self._flow_layout.fold_ranges:
                    self._paint_fold_marker(
                        painter,
                        self.fold_marker_right(area_width),
                        middle,
                        block_number in self._collapsed_flow_starts,
                    )
            block = block.next()
            block_number += 1
            block_top += height
        painter.restore()

    def _paint_flow_guides(self, painter: QPainter, rect: QRect, area_width: int | None = None) -> None:
        """在正文缩进空白中绘制块边界和分支短连接。

        坐标、嵌套轨道分工及回归约定见 docs/流程线绘制维护.md。
        """
        if not self._show_flow_guides or not self._flow_layout.depth:
            return
        painter.save()
        # 一帧内顺序建立块坐标，避免 Qt 为每个流程段从文档开头重复累加。
        # 使用浮点高度，不能逐行取整，否则 1.5 倍行距会累积偏差。
        geometry_cache: dict[int, QRectF] = {}
        geometry_block = self._first_painted_block(rect.top())
        geometry_top = self.blockBoundingGeometry(geometry_block).translated(self.contentOffset()).top()

        def geometry(target: QTextBlock) -> QRectF:
            nonlocal geometry_block, geometry_top
            number = target.blockNumber()
            while geometry_block.isValid() and geometry_block.blockNumber() <= number:
                bounds = self.blockBoundingRect(geometry_block)
                geometry_cache[geometry_block.blockNumber()] = QRectF(
                    self.contentOffset().x(), geometry_top, bounds.width(), bounds.height(),
                )
                geometry_top += bounds.height()
                geometry_block = geometry_block.next()
            cached = geometry_cache.get(number)
            return cached if cached is not None else self.blockBoundingGeometry(target).translated(self.contentOffset())

        def line_middle(target: QTextBlock, *, last: bool = False) -> int:
            top = geometry(target).top()
            layout = target.layout()
            if layout is not None and layout.lineCount():
                line = layout.lineAt(layout.lineCount() - 1 if last else 0)
                return round(top + line.y() + line.height() / 2)
            return round(top + self.fontMetrics().height() / 2)

        block = self._first_painted_block(rect.top())
        top = round(geometry(block).top())
        pen = painter.pen()
        dark = self.viewport().palette().base().color().lightness() < 128
        configured = QColor(self._flow_line_color)
        pen.setColor(configured if configured.isValid() else QColor("#ffb000" if dark else "#c77a00"))
        # 流程栏使用固定宽度的细线，保持截图中的括号式连接路径。
        pen.setWidth(self._flow_line_width)
        pen.setStyle({
            "dash": Qt.PenStyle.DashLine,
            "dot": Qt.PenStyle.DotLine,
            "dash_dot": Qt.PenStyle.DashDotLine,
        }.get(self._flow_line_style, Qt.PenStyle.SolidLine))
        # 使用方形端帽，保证短横线和箭头端点不向相邻行扩散像素。
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        # 取当前文档行首的实际屏幕位置，兼容编辑器内边距和水平滚动。
        first_cursor = QTextCursor(self.document().firstBlock())
        text_origin = self.cursorRect(first_cursor).left()
        font_height = self.fontMetrics().height()
        if self._external_line_number_area:
            # 嵌入式表格正文的共享行号栏已经通过正文视觉偏移让出一
            # 个流程槽位，这里只补一次同等偏移；此前重复补偿会使顶层
            # 流程竖线整体右移一个缩进。
            text_origin += FLOW_LANE_OFFSET

        def lane_x(lane: int, row: FlowGuideRow) -> int:
            """使当前轨道严格对齐上一层流程命令的文字起点。"""
            return flow_lane_x_for_level(
                text_origin,
                flow_lane_visual_level(row, lane),
            )

        def draw_connector(
            x: int,
            y: int,
            *,
            arrow: bool,
            stem_to: int | None = None,
            down_arrow_to: int | None = None,
            draw_shaft: bool = True,
            draw_stem: bool = True,
            stem_x: int | None = None,
            stem_start: int | None = None,
        ) -> None:
            """绘制流程轨道到代码方向的连接、箭头及可选下行线。"""
            geometry = connector_geometry(
                x,
                y,
                arrow=arrow,
                show_arrows=self._flow_show_arrows,
                stem_to=stem_to,
                down_arrow_to=down_arrow_to,
                stem_x=stem_x,
            )
            # 线段始终服从用户配置的实线、虚线或点线；只有实心箭头由
            # 共用绘制函数单独填充，不能在结束节点临时把纵线改为实线。
            if draw_stem and geometry.stem is not None:
                stem_x, geometry_start, _stem_x, stem_end = geometry.stem
                draw_vertical_segment(
                    stem_x, geometry_start if stem_start is None else stem_start, stem_end,
                )
            paint_flow_connector(
                painter,
                geometry,
                pen.color(),
                draw_shaft=draw_shaft,
                draw_stem=False,
            )

        def draw_vertical_segment(x: int, start: int, end: int) -> None:
            """正文及连接器纵线共用视口 Y 相位，偏移换算为画笔宽度单位。"""
            if end < start:
                start, end = end, start
            if pen.style() == Qt.PenStyle.SolidLine:
                painter.drawLine(x, start, x, end)
                return
            painter.save()
            # 用视口 Y 对齐逐行线段的相位，避免每段都从虚线首部开始。
            # Qt 偏移单位为画笔宽度，不能直接把像素 Y 用作粗线的偏移。
            pen_segment = painter.pen()
            pen_segment.setDashOffset(start / max(1.0, pen_segment.widthF()))
            painter.setPen(pen_segment)
            painter.drawLine(x, start, x, end)
            painter.restore()

        # 隐藏结束节点会向上一行投影；局部重绘也要读取裁剪下沿之后
        # 半行范围内的结构节点，否则滚动/选区刷新时出口箭头会消失。
        # 条件尾投影到可见正文时仍需知道对应头部，结束连接的横线应
        # 锚定在“如果”头部，而不是随着隐藏尾部落到最后一行。
        flow_tail_heads = self._flow_tail_heads
        while block.isValid() and top <= rect.bottom() + font_height:
            # 流程线绘制步骤 1：定位当前可见源码块，并计算该行的屏幕
            # 顶部、底部和垂直中心；所有后续线段都使用同一个 middle，
            # 确保横线与当前行文字基线稳定对齐。
            # 隐藏块的布局高度为零，不能人为加一，否则折叠后的后续
            # 流程线会逐行向下漂移。
            bounds = geometry(block)
            top = round(bounds.top())
            height = max(0, round(bounds.height()))
            bottom = top + height
            number = block.blockNumber()
            if (
                height
                and bottom >= rect.top()
                and number < len(self._flow_layout.rows)
                and block.text().strip()
                and (
                    number in self._structural_hidden_flow_rows
                    or self._flow_only_text_fallback(block.text(), number)
                )
                and self._is_hidden_embedded_flow_row(number)
            ):
                # 隐藏结构行与流程装饰在同一次可见块遍历中处理。
                painter.fillRect(
                    QRect(0, top, self.viewport().width(), height),
                    self._flow_text_background(block, self.viewport().palette()),
                )
            structural_projection = (
                number in self._structural_hidden_flow_rows
                and number not in self._fold_hidden_flow_rows
            )
            # 上一行的端帽或出口箭头可能跨过行底，局部重绘同样要让
            # QPainter 裁剪这部分，不能按块边界提前丢掉整条线。
            if ((structural_projection or bottom + FLOW_ARROW_LENGTH >= rect.top())
                    and number <= self._last_flow_row
                    and (block.isVisible() or structural_projection)
                    and number < len(self._flow_layout.rows)):
                row = self._flow_layout.rows[number]
                is_hidden_branch = structural_projection and row.role == "branch"
                is_hidden_tail = structural_projection and row.role == "tail"
                # “否则”入口投影到下一条可见假分支正文；“如果结束”
                # 则收束在前一条可见分支正文底部，不能借用后续代码行。
                paint_height = font_height if is_hidden_branch else height
                paint_bottom = top + paint_height
                middle = (
                    max(0, top - font_height // 2)
                    if is_hidden_tail
                    else line_middle(block)
                )
                conditional_head_middle: int | None = None
                conditional_exit_middle: int | None = None
                hidden_tail_bottom: int | None = None
                if is_hidden_branch or is_hidden_tail:
                    target = block.previous() if is_hidden_tail else block.next()
                    while target.isValid() and not target.isVisible():
                        target = target.previous() if is_hidden_tail else target.next()
                    if target.isValid():
                        middle = line_middle(target, last=is_hidden_tail)
                        if is_hidden_branch:
                            paint_bottom = round(
                                geometry(target).bottom()
                            )
                            paint_height = paint_bottom - top
                        elif is_hidden_tail:
                            # 隐藏的“如果结束”没有独立高度，结束箭头仍须
                            # 延伸到上一条可见正文的下边界；使用隐藏节点
                            # 的 top 会让箭头终点退回连接中心，导致横线、
                            # 纵线和箭头全部退化为不可见的零长度。
                            hidden_tail_bottom = round(
                                geometry(target).bottom()
                            )
                            head_number = flow_tail_heads.get(number)
                            # 只有经过无条件“否则”的条件尾，横向出口才
                            # 属于头部；没有分支的“如果结束”仍在正文
                            # 末端绘制横线，保持普通 if 的原有布局。
                            has_final_branch = row.lane in row.closing_lanes_before
                            if head_number is not None and has_final_branch:
                                head_block = self.document().findBlockByNumber(head_number)
                                if head_block.isValid() and head_block.isVisible():
                                    conditional_head_middle = line_middle(head_block)
                                # 结束纵线的起点 Y 必须和右侧出口横线重合；
                                # 该横线位于隐藏“否则”前一条可见正文中心。
                                probe = block.previous()
                                while probe.isValid() and not probe.isVisible():
                                    probe = probe.previous()
                                if probe.isValid():
                                    # 结束横线和结束纵线都从上一条可见正文
                                    # 的实际文字中心起画，保持同一 Y 坐标。
                                    conditional_exit_middle = line_middle(
                                        probe, last=True
                                    )
                previous_middle = None
                if row.role == "branch":
                    previous_visible = block.previous()
                    while previous_visible.isValid() and not previous_visible.isVisible():
                        previous_visible = previous_visible.previous()
                else:
                    previous_visible = block
                if row.role == "branch" and previous_visible.isValid():
                    previous_middle = line_middle(previous_visible, last=True)
                empty_hidden_branch = bool(
                    is_hidden_branch
                    and (
                        row.lane in row.ends
                        or (
                            number + 1 < len(self._flow_layout.rows)
                            and self._flow_layout.rows[number + 1].role == "tail"
                            and self._flow_layout.rows[number + 1].lane == row.lane
                        )
                    )
                )
                if empty_hidden_branch:
                    # 空否则没有可投影的正文，入口只能收束到上一可见行，
                    # 不能把箭头画到整个条件块之后的普通语句上。
                    middle = previous_middle if previous_middle is not None else top
                    paint_height = 0
                    paint_bottom = top
                # 流程线绘制步骤 2：从布局元数据读取当前行角色。
                # active_lanes 是仍在延伸的竖向轨道，ends 是本行收束的
                # 轨道，lane 表示当前 `.如果/.否则/.如果结束` 所属轨道。
                ends = set(row.ends)
                collapsed = number in self._collapsed_flow_starts
                end_if_stem_to = paint_bottom
                end_if_arrow_to = end_if_stem_to
                # 布局层和源码统一使用标准命令名“如果结束”。
                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL:
                    # 箭头以当前行和下一行的边界为中心分布。5px 长度无法
                    # 绝对二等分，因此按上方 2px、下方 3px 均匀落位。
                    line_boundary = (
                        hidden_tail_bottom
                        if is_hidden_tail and hidden_tail_bottom is not None
                        else paint_bottom
                    )
                    end_if_arrow_to = max(
                        middle + 1,
                        line_boundary + FLOW_ARROW_LENGTH // 2,
                    )
                    end_if_stem_to = max(
                        middle + 1,
                        round(end_if_arrow_to + 1 - FLOW_ARROW_ALTITUDE),
                    )
                if collapsed:
                    # 父块若也在隐藏区域结束，收口随最后一个可见头部上移。
                    end_row = self._flow_layout.fold_ranges[number]
                    ends.update(self._flow_layout.rows[end_row].ends)
                painter.save()
                # 流程线绘制步骤 3：先建立裁剪区域。裁剪只限制装饰线，
                # 不改变源码文字位置；隐藏的分支命令也要为横线和箭头
                # 预留完整宽度，结束节点还要额外预留向下出口高度。
                text = block.text()
                if text.strip():
                    # 草稿尾部或正文的缩进可能尚未对齐，只裁剪装饰线，不移动文字。
                    text_cursor = QTextCursor(block)
                    text_cursor.setPosition(block.position() + len(text) - len(text.lstrip()))
                    flow_offset = FLOW_LANE_OFFSET if self._external_line_number_area else 0
                    visual_text_x = (
                        round(self.contentOffset().x() + block.layout().lineAt(0).cursorToX(text_cursor.positionInBlock())[0])
                        + flow_offset
                        - self._aligned_body_shift(block, row)
                    )
                    # 裁剪边界跟随最终视觉文字位置。固定流程层距可能使
                    # 深层文字向右补齐，若仍按源码首字符裁剪会截断该层横线。
                    right = round(visual_text_x) - FLOW_TEXT_GAP
                    if row.role in {"start", "branch"} and row.lane >= 0:
                        # 判断/分支命令的横线位于文字左侧；即使文字可见，
                        # 文字安全间距也可能把箭头尖端裁掉，因此裁剪边界
                        # 至少覆盖完整连接线和箭头。
                        connector_right = (
                            lane_x(row.lane, row)
                            + FLOW_CONNECTOR_LENGTH
                            + FLOW_ARROW_LENGTH
                            + 2
                        )
                        right = max(right, connector_right)
                    # “如果结束”的出口纵线需要跨出当前行；扩大本行装饰裁剪，
                    # 让固定长度的出口线能够落到下一行区域，而文字本身仍只
                    # 在当前行绘制。
                    clip_top = top
                    if row.role == "branch" and previous_middle is not None:
                        # 结束路径起点位于否则上一行中心，必须把上一行
                        # 的横向起点纳入装饰裁剪，但不改变正文文字区域。
                        clip_top = min(clip_top, previous_middle - 1)
                    elif is_hidden_tail:
                        # 尾部投影位于上一条可见正文的下半行，裁剪也要
                        # 向上覆盖该区域，但不能延伸到后续代码行。
                        clip_top = min(
                            clip_top,
                            middle,
                            conditional_head_middle
                            if conditional_head_middle is not None
                            else middle,
                        )
                    clip_height = max(
                        paint_height,
                        end_if_arrow_to - clip_top + 2,
                        1 if is_hidden_tail else 0,
                    )
                    painter.setClipRect(QRect(0, clip_top, max(0, right + 1), clip_height),
                                        Qt.ClipOperation.IntersectClip)
                # 结束轨道 X 由连接长度和箭头高度计算，Y 随可见正文布局。
                # 不使用旧固定 10px 偏移或 20px 回溯描述替代当前公式。
                closing_stem_lanes = set(row.closing_lanes_before)
                closing_stem_x = {
                    # 结束纵线沿历史流程图几何落在横线与箭头基部之间的中心。
                    closing_lane: lane_x(closing_lane, row)
                    + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
                    for closing_lane in closing_stem_lanes
                }
                if (
                    row.role == "branch"
                    and row.lane >= 0
                    and row.command_key != "switch"
                ):
                    # 判断分支只增加横向箭头，不创建偏移出口线。
                    # 其他条件分支保留原有出口，默认/否则在此收束主轨道。
                    if row.command_key in {"else", "judge_default"}:
                        draw_vertical_segment(lane_x(row.lane, row), top, middle)
                    closing_stem_x[row.lane] = lane_x(row.lane, row) + round(
                        (FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2
                    )
                    # 隐藏分支的结束头部位于上一条可见正文中心；
                    # 横线和短纵段复用此 Y，移动时还需同步上方裁剪范围。
                    closing_start_y = (
                        previous_middle
                        if is_hidden_branch and previous_middle is not None
                        else conditional_exit_middle
                        if conditional_exit_middle is not None
                        else previous_middle if previous_middle is not None else middle
                    )
                    # 隐藏“否则”同时补横线和短纵段；纵段只接到下一条
                    # 可见正文顶部前 1px，避免覆盖后续行负责的整段纵线。
                    painter.drawLine(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        lane_x(row.lane, row) + FLOW_CONNECTOR_LENGTH,
                        closing_start_y,
                    )
                    draw_vertical_segment(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        (
                            round(
                                geometry(target).top()
                            )
                            - 1
                            if is_hidden_branch and target.isValid()
                            else paint_bottom + 1
                        ),
                    )
                # 内层分支只负责自己的入口，外层出口线仍须穿过本行。
                for closing_lane in closing_stem_lanes:
                    if row.role == "branch" and row.lane == closing_lane:
                        continue
                    x = closing_stem_x[closing_lane]
                    if (
                        row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                        and row.lane == closing_lane
                    ):
                        # 条件尾的结束纵线由下面的 draw_connector(stem=...)
                        # 统一绘制；这里跳过同一轨道，避免两次 drawLine
                        # 叠加后把虚线局部填成实线。
                        continue
                    next_row = number + 1
                    closes_on_hidden_tail = (
                        next_row < len(self._flow_layout.rows)
                        and next_row in self._structural_hidden_flow_rows
                        and next_row not in self._fold_hidden_flow_rows
                        and self._flow_layout.rows[next_row].role == "tail"
                        and self._flow_layout.rows[next_row].lane == closing_lane
                    )
                    end = middle if closing_lane in ends else paint_bottom
                    # 零高度结构行由相邻可见正文覆盖父轨道，避免点线重复叠画。
                    if structural_projection:
                        continue
                    segment_start = top - 1
                    # 最后一行的结束轨道整段交给隐藏尾节点绘制，避免在
                    # 行中心拼接两段虚线，方形端帽还会改变拼接处的空隙。
                    if closes_on_hidden_tail:
                        continue
                    segment_end = end + 1
                    draw_vertical_segment(x, segment_start, segment_end)
                for level in set(row.active_lanes) | ends:
                    if collapsed and level == row.lane:
                        continue
                    if level in row.true_flow_lanes:
                        # 如果真只画头部横线和贯穿正文的主轨道，向下箭头
                        # 与主轨道同 X；内外层分别处理，不生成普通条件尾横线。
                        # 嵌入视口无文档边距，顶层轨道可能恰在 X=0；
                        # 给向下箭头留出半个底边，防止左半边被视口裁掉。
                        x = max(FLOW_ARROW_LENGTH // 2, lane_x(level, row))
                        start_y = middle if row.role == "start" and level == row.lane else top
                        if level in row.true_flow_ends:
                            boundary = hidden_tail_bottom if is_hidden_tail else paint_bottom
                            if boundary is None:
                                boundary = paint_bottom
                            tip_y = boundary + FLOW_ARROW_LENGTH // 2
                            stem_end = round(tip_y + 1 - FLOW_ARROW_ALTITUDE)
                            if is_hidden_tail:
                                start_y = middle
                            draw_connector(
                                x, start_y, arrow=False, draw_shaft=False,
                                stem_x=x, stem_to=max(start_y + 1, stem_end),
                                down_arrow_to=tip_y,
                            )
                        else:
                            next_number = number + 1
                            end_y = paint_bottom
                            if (
                                next_number < len(self._flow_layout.rows)
                                and next_number in self._structural_hidden_flow_rows
                                and level in self._flow_layout.rows[next_number].true_flow_ends
                            ):
                                end_y = line_middle(block, last=True)
                            if not structural_projection:
                                draw_vertical_segment(x, start_y, end_y)
                        if row.role == "start" and level == row.lane:
                            draw_connector(x, middle, arrow=False)
                        continue
                    # 无条件否则终止主轨道；否则如果和判断仍需把假条件
                    # 连到下一分支，不能在第一条条件分支处提前断线。
                    skip_old_vertical = (
                        level in row.final_branch_lanes_before
                        or (row.command_key in {"else", "judge_default"} and row.role == "branch" and level == row.lane)
                    )
                    # 如果结束的旧主轨道由 ends 带入会在左侧再画一条
                    # 尾线；结束纵向线已由分支状态线负责，跳过旧轨道。
                    skip_old_vertical = skip_old_vertical or (
                        row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                        and level == row.lane
                        and (level in row.final_branch_lanes_before or is_hidden_tail)
                    )
                    x = lane_x(level, row)
                    # 当前流程头的主竖线从横线中心起画；穿过本行的
                    # 其他轨道从块顶部开始，不能借用内层命令的中心 Y。
                    start_y = middle if row.role == "start" and level == row.lane else top
                    # 真分支主纵线在“否则”行收止；否则之后的流程由
                    # 结束出口线接管，避免起始线贯穿整个判断块。
                    end_y = (
                        middle
                        if level in ends or (row.command_key in {"else", "judge_default"} and row.role == "branch" and level == row.lane)
                        else paint_bottom
                    )
                    next_number = number + 1
                    if (
                        next_number < len(self._flow_layout.rows)
                        and next_number in self._structural_hidden_flow_rows
                        and next_number not in self._fold_hidden_flow_rows
                        and self._flow_layout.rows[next_number].role == "tail"
                        and self._flow_layout.rows[next_number].lane == level
                    ):
                        # 无否则的主轨道在隐藏出口中心收口，不能先延伸到
                        # 行底再由尾节点反向叠画，造成虚线变实线。
                        end_y = max(start_y, line_middle(block, last=True))
                    if not skip_old_vertical:
                        draw_vertical_segment(x, start_y, end_y)
                    if row.role == "start" and level == row.lane:
                        # 流程线绘制步骤 5：`.如果` 起始行只画横向连接线，
                        # 不绘制箭头；连接线在命令文字左侧收止。
                        # 起始判断行只绘制连接横线，不加箭头；箭头留给
                        # `否则` 分支和结束节点，保持流程图入口简洁。
                        draw_connector(x, middle, arrow=False)
                    elif level in ends or (row.role == "branch" and level == row.lane):
                        # 流程线绘制步骤 6：`.否则` 行或收束轨道绘制横线。
                        # 分支使用右向箭头；`.如果结束` 改为从横线节点
                        # 向下延伸，并在出口末端绘制向下箭头。
                        # Qt 端点也会计入像素，短连接末端补右向箭头，
                        # 让分支和流程尾部具备明确的执行方向。
                        draw_connector(
                            x,
                            (
                                conditional_exit_middle
                                if (
                                    is_hidden_tail
                                    and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                    and level == row.lane
                                    and conditional_exit_middle is not None
                                )
                                else middle
                            ),
                            arrow=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                            ),
                            draw_shaft=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and level in row.final_branch_lanes_before
                                and not is_hidden_tail
                            ) and not (
                                is_hidden_tail
                                and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and conditional_exit_middle is not None
                            ),
                            # 隐藏结束节点也必须绘制横线中心到出口箭头的
                            # 纵向连接；其几何已投影到上一条可见正文。
                            draw_stem=True,
                            stem_start=(
                            round(geometry(target).top()) - 1
                                if is_hidden_tail and target.isValid()
                                and level == row.lane
                                and level in row.final_branch_lanes_before
                                else None
                            ),
                            stem_x=(
                                x + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                else None
                            ),
                            stem_to=(
                                end_if_stem_to
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and end_if_stem_to > (
                                    conditional_exit_middle
                                    if is_hidden_tail and conditional_exit_middle is not None
                                    else middle
                                )
                                else None
                            ),
                            down_arrow_to=(
                                end_if_arrow_to
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and end_if_stem_to > (
                                    conditional_exit_middle
                                    if is_hidden_tail and conditional_exit_middle is not None
                                    else middle
                                )
                                else None
                            ),
                        )
                if collapsed and row.lane >= 0 and self._flow_show_arrows:
                    # 收起后正文和尾节点均不可见，用双右箭头明确表示该
                    # 流程仍包含隐藏内容。偶数像素高度有上下两个中心像素，
                    # 固定取上方中心，避免箭头视觉重心落到代码行底部。
                    collapsed_middle = top + max(0, height - 1) // 2
                    paint_flow_arrows(
                        painter,
                        collapsed_flow_arrow_geometry(
                            lane_x(row.lane, row),
                            collapsed_middle,
                        ),
                        pen.color(),
                    )
                painter.restore()
            top = bottom
            block = block.next()
        painter.restore()

    def _paint_fold_marker(self, painter: QPainter, right: int, middle: int, collapsed: bool) -> None:
        """在行号栏右侧绘制展开或折叠标记。"""
        painter.save()
        # 使用单像素加减号；平头端帽避免线段端点向外扩展，保证加号
        # 中心到上下左右四个端点的视觉长度完全一致。
        pen = painter.pen()
        pen.setColor(QColor("#8c8c8c"))
        metrics = self.gutter_metrics()
        pen.setWidth(metrics.pen_width)
        pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for segment in fold_marker_segments(
            right,
            middle,
            collapsed=collapsed,
            size=metrics.fold_marker_size,
        ):
            painter.drawLine(*segment)
        painter.restore()

    def block_number_at_y(self, y: float) -> int:
        """返回流程区域纵坐标对应的可见文本块编号。"""
        block = self._first_painted_block(round(y))
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            height = self.blockBoundingRect(block).height()
            if block.isVisible() and top <= y < top + height:
                return block.blockNumber()
            top += height
            block = block.next()
        return -1

    def block_at_y(self, y: float) -> int:
        block_number = self.block_number_at_y(y)
        if block_number >= 0:
            return self.display_line_number(block_number)
        return self.display_line_number(max(0, self.blockCount() - 1))

    def set_breakpoint_lines(self, lines: set[int] | list[int]) -> None:
        normalized = {int(line) for line in lines if int(line) > 0}
        if normalized == self._breakpoint_lines:
            return
        self._breakpoint_lines = normalized
        if self.line_number_area is not None:
            self.line_number_area.update()
        self._refresh_extra_selections()

    def highlight_current_line(self):
        # 当前行边框在 paintEvent 中按最终坐标绘制；这里不再重建断点
        # ExtraSelection。光标信号随后由 _reset_cursor_blink 统一请求重绘。
        return

    def _composite_selection_active(self) -> bool:
        """返回组合页是否正在显示跨表格/正文选区。"""
        controller = getattr(self, "_selection_controller", None)
        checker = getattr(controller, "has_composite_selection", None)
        return bool(callable(checker) and checker())

    def _current_line_highlight_enabled(self) -> bool:
        """组合选区活动时隐藏当前行背景，避免与选区反馈叠加。"""
        return (
            self._highlight_current_line
            and not self._composite_selection_active()
            and not self.textCursor().hasSelection()
        )

    def _refresh_extra_selections(self, include_current: bool = True) -> None:
        del include_current
        breakpoint_lines = frozenset(self._breakpoint_lines)
        key = (breakpoint_lines, self.document().revision(), self._first_line_number)
        if key == self._extra_selection_key:
            return
        self._extra_selection_key = key
        selections = []
        # 当前行由 paintEvent 绘制低透明度矩形边框；不再使用
        # ExtraSelection 填充整行，避免与边框叠加和重复创建格式对象。
        # Keep breakpoint rows visibly marked in the editor body as well as
        # in the gutter. Breakpoint selections are appended after the current
        # line selection so the marker remains visible when both overlap.
        document = self.document()
        for line in sorted(self._breakpoint_lines):
            block = document.findBlockByNumber(line - self._first_line_number)
            if not block.isValid():
                continue
            marker = QTextEdit.ExtraSelection()
            marker.format.setBackground(QColor("#6b3030"))
            marker.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
            marker.cursor = QTextCursor(block)
            marker.cursor.clearSelection()
            selections.append(marker)
        self.setExtraSelections(selections)

    def _word_under_cursor(self) -> tuple[str, int]:
        """返回光标所在位置的单词及其起始光标位置。"""
        cursor = self.textCursor()
        text = cursor.block().text()
        match = identifier_at(text, cursor.positionInBlock())
        if match is None:
            return "", cursor.position()
        word = text[match.start:match.start + match.length]
        start = cursor.block().position() + match.start
        return word, start

    def _completion_context(self) -> tuple[str, int, int, bool]:
        """返回补全查询、替换范围及是否为井号引用查询。"""
        cursor = self.textCursor()
        block = cursor.block()
        context = constant_completion_context(block.text(), cursor.positionInBlock())
        if context is not None:
            word, start, end = context
            return word, block.position() + start, block.position() + end, True
        word, start = self._word_under_cursor()
        return word, start, start + len(word), False

    def _hide_completion_on_cursor_move(self) -> None:
        """光标脱离原输入位置时收起旧候选，避免候选范围过期。"""
        if not self._completion_input and hasattr(self, "_completer"):
            self._completer.popup().hide()

    def _clear_automatic_completion_query(self) -> None:
        """清空自动查询并保留非特殊类别，避免模型残留全部候选。"""
        self._completer.set_completion_query(
            "",
            excluded_categories=(
                *HASH_REFERENCE_CATEGORIES,
                "组件方法",
                "组件属性",
            ),
        )
        self._completer.popup().hide()

    def _completion_query_before_cursor(self, word: str, start: int, end: int) -> str:
        """返回光标左侧已经输入的查询文本，不把右侧旧文本当作新输入。"""
        position = self.textCursor().position()
        length = max(0, min(end, position) - start)
        return word[:length]

    def _update_completion(self, force: bool = False) -> None:
        """根据当前光标位置的单词更新补全弹出。"""
        # ``textChanged`` also fires while a document is loaded or refreshed.
        # Never open a popup for those programmatic changes; completion is an
        # interactive editor affordance and should start with user input (or
        # an explicit Ctrl+Space request).
        if not force and (not self._auto_completion or not self._completion_input):
            self._completer.popup().hide()
            return
        cursor = self.textCursor()
        block = cursor.block()
        row = block.blockNumber()
        in_block_comment = (
            0 <= row < len(self._flow_layout.rows)
            and self._flow_layout.rows[row].in_block_comment
        )
        if in_protected_code(
            block.text(), cursor.positionInBlock(), block_comment=in_block_comment,
        ):
            self._clear_automatic_completion_query()
            return
        word, start, end, constant_mode = self._completion_context()
        query = self._completion_query_before_cursor(word, start, end)
        member_context = self._member_completion_context()
        member_mode = member_context is not None
        if (
            not constant_mode
            and not member_mode
            and not force
            and len(query) < self._completion_min_chars
        ):
            self._clear_automatic_completion_query()
            return
        if not query and not member_mode and not force and not constant_mode:
            self._clear_automatic_completion_query()
            return
        if constant_mode:
            self._completer.set_completion_query(
                query,
                only_categories=HASH_REFERENCE_CATEGORIES,
            )
        elif member_context is not None:
            self._completer.set_completion_query(
                f"{member_context[0]}.{member_context[1]}",
                only_categories=("组件方法", "组件属性", "类方法", "类成员"),
            )
        else:
            self._completer.set_completion_query(
                query,
                excluded_categories=(
                    *HASH_REFERENCE_CATEGORIES,
                    "组件方法",
                    "组件属性",
                    "类方法",
                    "类成员",
                ),
            )
        visible_count = self._completer.proxy_model.rowCount()
        if visible_count == 0:
            self._completer.popup().hide()
            return
        popup = self._completer.popup()
        if visible_count:
            popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width())
        self._completer.complete(rect)

    def _member_completion_context(self) -> tuple[str, str] | None:
        """返回光标处组件实例名称和成员查询文本。"""
        cursor = self.textCursor()
        block_text = cursor.block().text()
        position = cursor.positionInBlock()
        prefix = block_text.encode("utf-16-le")[:position * 2].decode("utf-16-le")
        match = re.search(
            r"(?P<owner>[^\W\d]\w*(?:\.[^\W\d]\w*)*)\.(?P<member>[^\W\d]\w*)?$",
            prefix,
        )
        return (match.group("owner"), match.group("member") or "") if match else None

    def _insert_completion(
        self,
        text: str,
        cursor_offset: int = 0,
        category: str = "",
    ) -> None:
        """将选中的补全文本插入到光标位置，替换原有单词。"""
        if not text:
            return
        flow_command = canonical_flow_command(text)
        if flow_command_key(flow_command) in {"switch", "if_start", "if_true"}:
            owner = self._judge_completion_owner(
                default_only=flow_command_key(flow_command) != "switch",
            )
            if owner is None:
                if flow_command_key(flow_command) == "switch":
                    flow_command = canonical_flow_command("judge_start")
            else:
                # 三种条件候选在判断默认正文中统一追加该链的条件分支，
                # 源码使用判断表示 else if，不生成额外如果/如果真外壳。
                flow_command = canonical_flow_command("switch")
                self._align_judge_branch_completion(owner)
                # 候选前缀尚未替换为判断命令，旧正文布局会把缩进补回；
                # 在分支文字插入完成后再执行常规规范化。
        insertion = self._flow_completion_text(flow_command) if flow_command else text
        if flow_command:
            syntax = syntax_by_name(flow_command)
            parameter_count = len(syntax.parameters) if syntax is not None else 0
            # 流程头候选直接插入英文参数槽，骨架生成逻辑只负责正文与尾部。
            if syntax is not None and "（" in syntax.signature:
                insertion, cursor_offset = empty_call_completion(insertion, parameter_count)
        if flow_command_key(flow_command) != "switch":
            self._prepare_cursor_for_edit()
        cursor = self.textCursor()
        completion_block = cursor.blockNumber()
        word, start, end, constant_mode = self._completion_context()
        block = cursor.block()
        right_text = block.text()[max(0, end - block.position()):]
        insertion, cursor_offset = avoid_duplicate_call_parentheses(
            insertion,
            right_text,
            cursor_offset,
        )
        if category in {"局部变量", "全局变量", "成员变量"} and " = " in insertion:
            prefix = block.text()[: max(0, start - block.position())]
            if prefix.strip():
                # 函数参数和表达式中只插入变量名；行首选择变量时才展开赋值模板。
                insertion = insertion.split(" = ", 1)[0]
                cursor_offset = 0
        if category in HASH_REFERENCE_CATEGORIES and constant_mode:
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            cursor.insertText(insertion)
            cursor.endEditBlock()
            if cursor_offset:
                target = max(
                    0,
                    min(cursor.document().characterCount() - 1, cursor.position() + cursor_offset),
                )
                cursor.setPosition(target)
            self.setTextCursor(cursor)
            self._post_edit_cursor_sync()
            self._rehighlight_completion_range(completion_block)
            return
        if word:
            if flow_command:
                block = cursor.block()
                column = start - block.position()
                if (
                    column > 0
                    and block.text()[column - 1] == "."
                    and not block.text()[: column - 1].strip()
                ):
                    start -= 1
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            cursor.insertText(insertion)
            cursor.endEditBlock()
        else:
            if flow_command:
                block = cursor.block()
                column = cursor.positionInBlock()
                if (
                    column > 0
                    and block.text()[column - 1] == "."
                    and not block.text()[: column - 1].strip()
                ):
                    cursor.deletePreviousChar()
            cursor.insertText(insertion)
        if cursor_offset:
            target = max(0, min(cursor.document().characterCount() - 1, cursor.position() + cursor_offset))
            cursor.setPosition(target)
        self.setTextCursor(cursor)
        if flow_command:
            # 配套结构仍生成，但确认候选后应留在命令参数区填写条件。
            existing_arguments = bool(re.fullmatch(r"\s*[（(].*[）)]\s*", right_text))
            original_cursor = QTextCursor(self.textCursor())
            if existing_arguments:
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self.setTextCursor(cursor)
            self._insert_flow_pair(flow_command, cursor_offset=cursor_offset)
            self.setTextCursor(original_cursor)
        self._post_edit_cursor_sync(
            preserve_whitespace=insertion.endswith((" ", "\t")),
        )
        self._rehighlight_completion_range(
            completion_block,
            self.textCursor().blockNumber(),
        )

    def _flow_completion_text(self, command: str) -> str:
        """返回流程候选的实际插入文本，源码编辑器使用点命令。"""
        return flow_command_source_name(command)

    def _judge_completion_owner(self, *, default_only: bool = False) -> int | None:
        """以最近所属流程判断分支归属，忽略当前尚在输入的候选前缀。"""
        block = self.textCursor().block()
        number = block.blockNumber()
        lines = self._layout_source_text().split("\n")
        lines[number] = " " * self._flow_pair_source_indent(block)
        layout = build_flow_guides(lines)
        owners = [head for head, tail in layout.fold_ranges.items() if head < number <= tail]
        if not owners:
            return None
        head = max(owners)
        row = layout.rows[head]
        if row.command_key not in {"judge_start", "switch"}:
            return None
        default = next((i for i in range(head + 1, number)
                        if layout.rows[i].command_key == "judge_default"
                        and layout.rows[i].lane == row.lane), None)
        if default is not None:
            # 默认正文中的判断候选提升为默认之前的条件分支；原默认正文
            # 留在原处，避免形成 else 后追加 else if 的非法源码。
            self._move_judge_candidate_before_default(default)
        elif default_only or self._flow_pair_source_indent(block) > row.source_indent:
            # 普通条件正文允许使用嵌套判断；仅默认正文转换为 else if。
            # 已与判断头同级的分支候选仍保持分支，不能再生成一层外壳。
            return None
        return row.source_indent

    def _move_judge_candidate_before_default(self, number: int) -> None:
        """只搬移正在确认的候选行，保留默认分支中的其他代码。"""
        cursor = self.textCursor()
        block = cursor.block()
        text = block.text().lstrip()
        offset = max(0, cursor.positionInBlock() - (len(block.text()) - len(text)))
        edit = QTextCursor(block)
        edit.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        edit.removeSelectedText()
        target = self.document().findBlockByNumber(number)
        edit.setPosition(target.position())
        start = edit.position()
        edit.insertText(text + "\n")
        edit.setPosition(start + min(offset, len(text)))
        self.setTextCursor(edit)

    def _align_judge_branch_completion(self, indent: int) -> None:
        """把正文中的判断候选提升到所属判断头的层级。"""
        cursor = self.textCursor()
        block = cursor.block()
        leading = len(block.text()) - len(block.text().lstrip())
        offset = cursor.positionInBlock() - leading
        edit = QTextCursor(block)
        edit.setPosition(block.position() + leading, QTextCursor.MoveMode.KeepAnchor)
        edit.insertText(" " * indent)
        cursor.setPosition(block.position() + indent + max(0, offset))
        self.setTextCursor(cursor)

    def _flow_pair_source_indent(self, block: QTextBlock) -> int:
        """读取补全配对需要的源码层级，不使用可能尚未更新的布局缓存。"""
        text = block.text()
        return len(text[:len(text) - len(text.lstrip())].expandtabs(4))

    def _has_following_flow_pair_tail(self, block: QTextBlock, tail: str) -> bool:
        """复用已配对结构或紧邻的同层结束行，避免再次确认候选插入双尾。"""
        self._refresh_flow_guides(immediate=True)
        number = self._flow_layout.fold_ranges.get(block.blockNumber())
        if number is not None:
            row = self._flow_layout.rows[number]
            if (row.role == "tail"
                    and self._flow_pair_source_indent(self.document().findBlockByNumber(number))
                    == self._flow_pair_source_indent(block)) and (
                row.command == tail
                or flow_command_key(tail) == "if_true_end" and row.command_key == "if_end"
            ):
                return True
        following = block.next()
        if not following.isValid():
            return False
        match = re.match(r"^\s*\.?\s*([^\s（(]+)", following.text())
        return bool(
            match and canonical_flow_command(match.group(1)) == tail
            and self._flow_pair_source_indent(following) == self._flow_pair_source_indent(block)
        )

    def _insert_flow_pair(self, text: str, *, cursor_offset: int = 0) -> None:
        """为独立流程头插入匹配尾部，并把光标留在可编辑正文中。

        只有补全结果位于当前行末尾的独立流程头才会触发，避免用户在
        已带参数的调用或已有流程块中编辑时被意外改写。
        """
        completion_text = str(text)
        command_match = re.match(r"^\.?(?P<name>[^\s（(]+)", completion_text)
        command = canonical_flow_command(
            command_match.group("name") if command_match else completion_text
        )
        if flow_command_key(command) == "switch":
            # 判断候选只插入条件分支；旧判断尾仅用于读取旧源码，
            # 新的完整分支链统一通过判断开始候选生成。
            return
        tail = flow_pair_tail(command)
        if tail is None:
            return
        cursor = self.textCursor()
        block = cursor.block()
        line = block.text()
        position = cursor.positionInBlock()
        check_position = position - cursor_offset if cursor_offset < 0 else position
        if line[check_position:].strip():
            return
        match = re.match(r"^(\s*)\.?([^\s（(]+)", line)
        if match is None or canonical_flow_command(match.group(2)) != command:
            return
        if self._has_following_flow_pair_tail(block, tail):
            return
        indent = match.group(1)
        body_indent = indent + "    "
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.beginEditBlock()
        head_suffix = "" if "(" in line or "（" in line else " ()"
        tail_suffix = flow_command_source_name(tail) + ("" if flow_command_key(tail) in {"if_true_end", "judge_finish"} else " ()")
        if flow_command_key(command) in {"if_start", "judge_start"}:
            # 条件命令一次生成完整的双分支骨架，光标停在真分支正文，
            # 用户可以直接输入代码；否则分支和结束标记均保持可编辑。
            cursor.insertText(
                head_suffix
                + "\n"
                + body_indent
                + "\n"
                + indent
                + flow_command_source_name("judge_default" if flow_command_key(command) == "judge_start" else "else")
                + ("\n" if flow_command_key(command) == "judge_start" else " ()\n")
                + body_indent
                + "\n"
                + indent
                + tail_suffix
            )
        else:
            cursor.insertText(head_suffix + "\n" + body_indent + "\n" + indent + tail_suffix)
        cursor.endEditBlock()
        cursor.setPosition(block.position() + len(line) + len(head_suffix) + 1 + len(body_indent))
        self.setTextCursor(cursor)

    def _insert_completion_item(self, index) -> None:
        if not index.isValid():
            return
        # activated 传入的是代理模型索引；UserRole 中保存真正插入的命令名。
        value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
        category = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        cursor_offset = index.data(Qt.ItemDataRole.UserRole + 7) or 0
        if not value:
            page_index = self._completer.page_model.mapToSource(index)
            source_index = self._completer.proxy_model.mapToSource(page_index)
            value = source_index.data(Qt.ItemDataRole.UserRole) or source_index.data(Qt.ItemDataRole.DisplayRole)
            category = source_index.data(Qt.ItemDataRole.UserRole + 1) or ""
            cursor_offset = source_index.data(Qt.ItemDataRole.UserRole + 7) or 0
        self._insert_completion(str(value), int(cursor_offset), str(category))
        self._completer.popup().hide()

    def word_at_cursor(self) -> str:
        """返回光标处的单词，供重命名等外部操作使用。"""
        return self._word_under_cursor()[0]

    def rename_word(self, old: str, new: str) -> int:
        """在当前源码中替换 old 为 new，返回替换次数。"""
        if not old or old == new:
            return 0
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        cursor.beginEditBlock()
        count = 0
        text = self.toPlainText()
        # 按标识符边界匹配，避免子串误替换
        pattern = re.compile(rf"(?<![\w\u4e00-\u9fff]){re.escape(old)}(?![\w\u4e00-\u9fff])")
        result = pattern.sub(lambda _m: new, text)
        if result != text:
            count = len(pattern.findall(text))
            cursor.select(QTextCursor.SelectionType.Document)
            cursor.insertText(result)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        return count

    def _flow_row_for_block(self, block_number: int) -> FlowGuideRow:
        """读取本次编辑开始前已同步的块信息，不在按键热路径解析全文。"""
        return (
            self._flow_layout.rows[block_number]
            if 0 <= block_number < len(self._flow_layout.rows)
            else FlowGuideRow()
        )

    def _delete_blank_flow_line(self, event) -> bool:
        """删除流程中无需保留的空行，并退到上一可见行。"""
        if (
            not self._delete_blank_flow_line_enabled()
            or self.isReadOnly()
            or event.key() != Qt.Key.Key_Backspace
            or event.modifiers() != Qt.KeyboardModifier.NoModifier
        ):
            return False
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        block = cursor.block()
        if not block.isValid() or block.blockNumber() <= 0 or block.text().strip():
            return False
        row = self._flow_row_for_block(block.blockNumber())
        if row.role != "body" or row.minimum_indent <= 0:
            return False

        # 上一物理行可能是表格模式实际隐藏的“否则”；光标应落到用户看到的
        # 上一行，不能进入行高为 0 的结构节点。
        previous_visible = block.previous()
        while previous_visible.isValid() and not previous_visible.isVisible():
            previous_visible = previous_visible.previous()
        if not previous_visible.isValid():
            return False
        target_row = previous_visible.blockNumber()

        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        if block.next().isValid():
            # 删除当前段落及其后的换行，下一条源码行保持独立段落。
            edit.setPosition(block.position())
            edit.setPosition(block.next().position(), QTextCursor.MoveMode.KeepAnchor)
        else:
            # 末行没有后继换行，删除上一行末尾的段落分隔符和当前空白。
            edit.setPosition(block.position() - 1)
            edit.setPosition(block.position() + len(block.text()), QTextCursor.MoveMode.KeepAnchor)
        edit.removeSelectedText()
        edit.endEditBlock()

        target = self.document().findBlockByNumber(target_row)
        cursor = QTextCursor(target)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        event.accept()
        return True

    def _is_required_flow_blank_line(self, block) -> bool:
        """空分支或嵌套流程尾后的必要空行只允许导航。"""
        return block.blockNumber() in self._flow_layout.required_body_blank_rows

    def _move_to_previous_visible_line_end(self) -> bool:
        """退格导航跳过隐藏结构行与折叠正文，且不产生文本撤销记录。"""
        previous = self.textCursor().block().previous()
        while previous.isValid() and not previous.isVisible():
            previous = previous.previous()
        if not previous.isValid():
            return False
        cursor = QTextCursor(previous)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        return True

    def _navigate_flow_backspace(self, event) -> bool:
        """表格代码的受保护行首退格只导航，正文内部继续执行字符删除。"""
        if (
            not self._delete_blank_flow_line_enabled()
            or event.key() != Qt.Key.Key_Backspace
            or event.modifiers() != Qt.KeyboardModifier.NoModifier
            or self.textCursor().hasSelection()
        ):
            return False
        cursor = self.textCursor()
        block = cursor.block()
        if block.text().strip() and cursor.position() > self._line_indent_boundary(block):
            return False
        row = self._flow_row_for_block(block.blockNumber())
        previous_row = self._flow_row_for_block(block.previous().blockNumber())
        if (
            row.minimum_indent <= 0 and row.role not in {"start", "branch", "tail"}
            and previous_row.role != "tail"
        ):
            return False
        # 空行由专用删除路径判断是否还有同分支正文，不能一律保留。
        if (
            not block.text().strip() and row.role == "body" and previous_row.role != "tail"
            and not self._is_required_flow_blank_line(block)
        ):
            return False
        self._move_to_previous_visible_line_end()
        event.accept()
        return True

    def _delete_with_flow_boundary(self, event) -> bool:
        """限制字符删除范围，保留当前块的缩进；整段选区仍可正常删除。"""
        if self.isReadOnly():
            return False
        cursor = self.textCursor()
        selected = cursor.hasSelection()
        backward = event.key() == Qt.Key.Key_Backspace
        if not selected:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                move = (QTextCursor.MoveOperation.PreviousWord if backward
                        else QTextCursor.MoveOperation.NextWord)
            else:
                move = (QTextCursor.MoveOperation.PreviousCharacter if backward
                        else QTextCursor.MoveOperation.NextCharacter)
            cursor.movePosition(move, QTextCursor.MoveMode.KeepAnchor)
        if not cursor.hasSelection():
            return False
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        first = self.document().findBlock(start)
        last = self.document().findBlock(end)
        if first != last:
            # 在嵌套行首退格或上一行末尾 Delete 时，不能通过合并行绕过边界。
            # 明确选中的跨行代码允许整体编辑，包括删除整个流程块。
            if not selected and self._flow_row_for_block(last.blockNumber()).minimum_indent > 0:
                event.accept()
                return True
            return False
        minimum = self._flow_row_for_block(first.blockNumber()).minimum_indent
        protected = protected_indent_characters(first.text(), minimum)
        boundary = first.position() + protected
        if start >= boundary:
            return False
        if end <= boundary:
            # 删除请求完全落在受保护缩进内时，保持原样。
            event.accept()
            return True
        # Ctrl+退格及单行选区只删除边界右侧内容；制表符按显示列计数。
        cursor.setPosition(boundary)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self._completion_input = True
        try:
            cursor.removeSelectedText()
            self.setTextCursor(cursor)
        finally:
            self._completion_input = False
        event.accept()
        return True

    def _insert_indented_newline(self, event) -> None:
        """按换行位置所属块插入新行，并把换行和缩进合并为一次撤销。"""
        # 回车也是一次明确的编辑焦点切换点，先按统一格式化规则整理
        # 当前行首空白，再计算新行缩进；C/C++ 嵌入和注释保持原样。
        current_block = self.textCursor().block()
        if current_block.isValid() and not self._is_embedded_or_comment(current_block):
            # 普通顶层代码在回车时归零；流程块内的原始缩进交给专用
            # 换行逻辑处理，避免改变嵌套编辑的撤销语义。
            row = self._flow_row_for_block(current_block.blockNumber())
            if row.role == "body" and not row.depth:
                self._normalize_line_at_cursor()
        cursor = self.textCursor()
        # 选区跨行时，缩进应取选区起点所在代码块；否则删除尾部后会
        # 错把新行当成选区终点的尾部或普通代码行。
        start_position = cursor.selectionStart() if cursor.hasSelection() else cursor.position()
        block = self.document().findBlock(start_position)
        line = block.text()
        leading = line[:len(line) - len(line.lstrip())]
        row = self._flow_row_for_block(block.blockNumber())
        column = cursor.position() - block.position()
        size = newline_indent(
            role=row.role,
            active=bool(row.depth),
            minimum_indent=row.minimum_indent,
            current_indent=len(leading.expandtabs(4)),
            next_indent=row.next_indent,
        )
        # 注释不是流程正文，保留其已有的注释缩进风格。
        if line.lstrip().startswith(("//", "/*", "*", "'")):
            size = len(leading)

        # 尾部命令表示当前流程块已经结束。回车前先把尾部本身归位到
        # 外层缩进，避免 ``    如果结束`` 回车后仍残留在内层轨道。
        if not cursor.hasSelection() and row.role == "tail" and column >= len(leading):
            current_indent = len(leading.expandtabs(4))
            if current_indent > row.minimum_indent:
                normalized = " " * row.minimum_indent
                cursor.beginEditBlock()
                cursor.setPosition(block.position())
                cursor.setPosition(block.position() + len(leading), QTextCursor.MoveMode.KeepAnchor)
                cursor.insertText(normalized)
                cursor.setPosition(start_position - len(leading) + len(normalized))
                # 归一化和换行必须属于同一个撤销事务。
                cursor.insertText("\n" + " " * size)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
                self.ensureCursorVisible()
                event.accept()
                return

        # 光标位于原有缩进中间时，右侧残留的空白也属于新行缩进；
        # 只补足目标缩进与残留空白的差额，避免拆分行后缩进累加。
        if column < len(leading):
            residual = line[column:len(leading)]
            residual_indent = len(residual.expandtabs(4))
            size = max(0, size - residual_indent)
        cursor.beginEditBlock()
        cursor.insertText("\n" + " " * size)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
        event.accept()

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Undo) and self.delegate_history:
            self.history_requested.emit(False)
            return
        if event.matches(QKeySequence.StandardKey.Redo) and self.delegate_history:
            self.history_requested.emit(True)
            return
        if event.matches(QKeySequence.StandardKey.Undo) and not self.isReadOnly():
            self.undo()
            return
        if event.matches(QKeySequence.StandardKey.Redo) and not self.isReadOnly():
            self.redo()
            return
        if self.isReadOnly():
            # 预览仅保留复制和导航，不能进入自定义缩进、补全或流程插入逻辑。
            self._completer.popup().hide()
            super().keyPressEvent(event)
            return
        self._flush_pending_flow_layout()
        if self._navigate_flow_backspace(event):
            return
        popup = self._completer.popup()
        if popup.isVisible():
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self._completer.accept_current_completion()
                popup.hide()
                return
            if event.key() == Qt.Key.Key_Escape:
                popup.hide()
                return
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
                event.ignore()
                return
            if event.key() in (
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
                Qt.Key.Key_Home,
                Qt.Key.Key_End,
            ):
                # 导航键不会触发 textChanged；先关闭旧候选，避免候选仍按
                # 原光标位置替换文本。按键随后继续交给编辑器移动光标。
                popup.hide()
                QTimer.singleShot(0, popup.hide)
        changes_text = bool(event.text()) or event.key() in {
            Qt.Key.Key_Backspace,
            Qt.Key.Key_Delete,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Tab,
        }
        editable_flow_head = changes_text and self._begin_structural_flow_head_edit()
        if editable_flow_head and self._structural_flow_head_delete_crosses_line(event):
            event.accept()
            return
        before_start, before_end = self._cursor_row_span()
        if event.key() == Qt.Key.Key_Tab and not popup.isVisible():
            tab_block = self.textCursor().block()
            tab_column = self.textCursor().positionInBlock()
            tab_leading = (len(tab_block.text()) - len(tab_block.text().lstrip())
                           if tab_block.isValid() else 0)
            tab_is_indent = not tab_block.text().strip() or tab_column <= tab_leading
            self._prepare_cursor_for_edit()
            self._completion_input = True
            try:
                # Tab 是缩进占位符输入，直接写入光标避免通用插入钩子
                # 把刚生成的尾部空格当作脏空白立即清掉。
                cursor = self.textCursor()
                # SuLang 的结构缩进固定为四空格；“Tab 宽度”只控制真实
                # 制表符的显示宽度，避免改变流程块解析语义。
                cursor.insertText("    ")
                self.setTextCursor(cursor)
                after_start, after_end = self._cursor_row_span()
                self._post_edit_cursor_sync(
                    event, first_row=min(before_start, after_start),
                    last_row=max(before_end, after_end), preserve_whitespace=tab_is_indent)
            finally:
                # 编辑后的内部规范化也可能触发 textChanged；保持用户输入
                # 状态到同步结束，避免补全刚显示就被内部信号收起。
                self._completion_input = False
            return
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            if self.textCursor().hasSelection():
                # 显式选区删除与删除后的缩进整理必须属于同一个撤销事务；
                # 否则第一次撤销只会还原空行缩进，选中的多行仍处于删除状态。
                edit = self.textCursor()
                edit.beginEditBlock()
                self._completion_input = True
                try:
                    edit.removeSelectedText()
                    self.setTextCursor(edit)
                    if editable_flow_head and self._delete_structural_flow_group_now():
                        event.accept()
                        return
                    # 外层撤销事务结束前 Qt 可能尚未发送 textChanged；
                    # 正文占位修复必须读取删除后的结构，不能复用旧布局。
                    self._refresh_flow_guides(immediate=True)
                    after_start, after_end = self._cursor_row_span()
                    self._post_edit_cursor_sync(
                        event,
                        first_row=min(before_start, after_start),
                        last_row=max(before_end, after_end),
                    )
                finally:
                    self._completion_input = False
                    edit.endEditBlock()
                event.accept()
                return
            # 可见流程头允许在当前行内编辑；隐藏分支和尾部仍由结构保护。
            # 用户明确建立选区时按标准文本编辑语义处理；多行选区可能跨过
            # 行高为 0 的结构节点，不能因为源码范围包含隐藏行而吞掉按键。
            if (
                self._cursor_on_protected_flow_command()
                and not editable_flow_head
                and not self.textCursor().hasSelection()
            ):
                event.accept()
                return
            if self._delete_blank_flow_line(event):
                self._completion_input = True
                try:
                    after_start, after_end = self._cursor_row_span()
                    self._post_edit_cursor_sync(
                        event, first_row=min(before_start, after_start),
                        last_row=max(before_end, after_end),
                    )
                finally:
                    self._completion_input = False
                return
            self._prepare_cursor_for_edit()
            if self._delete_with_flow_boundary(event):
                self._completion_input = True
                try:
                    after_start, after_end = self._cursor_row_span()
                    self._post_edit_cursor_sync(
                        event, first_row=min(before_start, after_start),
                        last_row=max(before_end, after_end))
                finally:
                    self._completion_input = False
                return
            # 未触及受保护缩进时直接执行原生删除，避免继续落入通用字符
            # 分支后再次做一遍编辑前整理。
            self._completion_input = True
            try:
                super().keyPressEvent(event)
                after_start, after_end = self._cursor_row_span()
                self._post_edit_cursor_sync(
                    event, first_row=min(before_start, after_start),
                    last_row=max(before_end, after_end))
            finally:
                self._completion_input = False
            return
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not popup.isVisible() and not self.isReadOnly() and self._auto_indent):
            self._completion_input = True
            try:
                self._insert_indented_newline(event)
                after_start, after_end = self._cursor_row_span()
                self._post_edit_cursor_sync(
                    event, first_row=min(before_start, after_start),
                    last_row=max(before_end, after_end))
            finally:
                self._completion_input = False
            return
        if event.key() == Qt.Key.Key_Space and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._update_completion(force=True)
            return
        # 普通字符紧跟在行尾空格之后时，空格已成为代码内部的合法分隔符，
        # 输入前不能把它清掉。删除、回车和结构操作仍走默认清理路径。
        cursor = self.textCursor()
        block = cursor.block()
        if self._cursor_on_protected_flow_command() and event.text() and not editable_flow_head:
            # 同样禁止在隐藏结构行直接输入字符，避免命令被改写成普通文本。
            event.accept()
            return
        keep_trailing = bool(
            event.text()
            and (event.text() in {" ", "\t"} or not event.text().isspace())
            and not cursor.hasSelection()
            and block.isValid()
            and cursor.positionInBlock() == len(block.text())
            and (event.text() in {" ", "\t"} or block.text().endswith((" ", "\t")))
        )
        self._prepare_cursor_for_edit(
            keep_trailing_whitespace=keep_trailing,
            complete_flow_dot=event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter),
        )
        self._completion_input = True
        try:
            input_text = event.text()
            prefix = self.toPlainText()[:self.textCursor().selectionStart()]
            normalized_input = normalize_code_input(input_text, prefix)
            if input_text and normalized_input != input_text:
                cursor = self.textCursor()
                cursor.insertText(normalized_input)
                self.setTextCursor(cursor)
                event.accept()
            else:
                super().keyPressEvent(event)
            after_start, after_end = self._cursor_row_span()
            self._post_edit_cursor_sync(
                event, first_row=min(before_start, after_start),
                last_row=max(before_end, after_end))
        finally:
            # ``_post_edit_cursor_sync`` 会清理行尾并刷新流程布局，期间
            # QTextDocument 可能再次发出 textChanged。此时仍应视为用户
            # 输入，否则候选弹窗会被第二次信号立即隐藏。
            self._completion_input = False

    def insertFromMimeData(self, source) -> None:
        """粘贴按用户输入处理；只读预览禁止从剪贴板或拖放写入。"""
        if self.isReadOnly():
            return
        if not source.hasText():
            super().insertFromMimeData(source)
            return
        if self._cursor_on_protected_flow_command() and not self._begin_structural_flow_head_edit():
            return
        self._prepare_cursor_for_edit()
        before_start, before_end = self._cursor_row_span()
        cursor = self.textCursor()
        start_block = self.document().findBlock(cursor.selectionStart())
        paste_text = self._normalize_paste_text(
            source.text(), start_block, cursor.selectionStart()
        )
        paste_text = normalize_code_input(
            paste_text,
            self.toPlainText()[:cursor.selectionStart()],
        )
        if not paste_text:
            return
        self._completion_input = True
        try:
            # 纯文本插入走统一的 QTextCursor 路径，避免富文本转换改变
            # 行尾空白或在多行粘贴时重复带入来源缩进。
            super().insertPlainText(paste_text)
            after_start, after_end = self._cursor_row_span()
            self._post_edit_cursor_sync(first_row=min(before_start, after_start),
                                        last_row=max(before_end, after_end),
                                        normalize_range=True)
        finally:
            self._completion_input = False

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        """输入法提交中文后按真实用户输入刷新智能候选。"""
        if self.isReadOnly():
            event.ignore()
            return
        commit_text = event.commitString()
        if not commit_text:
            # 预编辑文字仍交由 Qt 绘制，候选只在文字正式提交后更新，
            # 避免拼音组合过程中用尚未落盘的字母反复筛选。
            super().inputMethodEvent(event)
            return
        if self._cursor_on_protected_flow_command() and not self._begin_structural_flow_head_edit():
            event.accept()
            return
        cursor = self.textCursor()
        normalized_commit = normalize_code_input(
            commit_text,
            self.toPlainText()[:cursor.selectionStart()],
        )
        self._prepare_cursor_for_edit(
            keep_trailing_whitespace=not normalized_commit.strip()
        )
        before_start, before_end = self._cursor_row_span()
        self._completion_input = True
        try:
            normalized_event = QInputMethodEvent(event.preeditString(), event.attributes())
            normalized_event.setCommitString(
                normalized_commit,
                event.replacementStart(),
                event.replacementLength(),
            )
            super().inputMethodEvent(normalized_event)
            after_start, after_end = self._cursor_row_span()
            self._post_edit_cursor_sync(
                first_row=min(before_start, after_start),
                last_row=max(before_end, after_end),
                preserve_whitespace=not normalized_commit.strip(),
                normalize_range="\n" in normalized_commit,
            )
            # 输入法提交时 Qt 可能在 textChanged 之后才完成光标更新；
            # 在最终光标位置再刷新一次，保证中文名称也能立即弹出候选。
            self._update_completion()
        finally:
            self._completion_input = False

    def _normalize_paste_text(self, text: str, block, position: int) -> str:
        """通过纯文本规则清理粘贴内容，保留原有内部调用接口。"""
        del position
        return normalize_paste_text(
            text,
            block.text() if block.isValid() else "",
            target_valid=block.isValid(),
        )

    def focusOutEvent(self, event):
        # 页面切换后隐藏候选，防止旧候选写入新页面。
        self._completion_input = False
        self._completer.popup().hide()
        if not self.isReadOnly():
            row = self.textCursor().blockNumber()
            self._trim_line_ends(row, row)
        super().focusOutEvent(event)
        # 先让 Qt 完成输入法提交；候选和右键弹窗造成的临时失焦仍视为编辑中。
        if event.reason() != Qt.FocusReason.PopupFocusReason:
            self._line_formatter.flush(include_current=True)
        self._cursor_blink_timer.stop()
        self._cursor_visible = False
        # 失去焦点后立即移除本编辑框的当前行背景；断点行仍由同一方法
        # 保留，确保整个代码页任意时刻至多只有一条焦点行背景。
        self._refresh_extra_selections()
