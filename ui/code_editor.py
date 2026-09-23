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
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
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
    QPlainTextDocumentLayout,
    QPlainTextEdit,
    QTextEdit,
    QToolTip,
    QWidget,
)

from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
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
    SUPPORT_LIBRARY_CONSTANT_CATEGORY,
    SmartCompleter,
    avoid_duplicate_call_parentheses,
    configure_line_edit_completion,
    constant_completion_context,
)
from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    FLOW_TEXT_GAP,
    LINE_NUMBER_TRAILING_PADDING,
    connector_geometry,
    flow_lane_x_for_level,
    fold_marker_segments,
    gutter_metrics,
)
from ui.editor_painting import paint_flow_connector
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
from ui.text_ranges import identifier_at

KEYWORDS = [
    "如果",
    "否则",
    "循环",
    "如果结束",
    "结束循环",
    "返回",
    "调用",
    "调试输出",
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

__all__ = ["CodeEditor", "CodeHighlighter", "SmartCompleter", "configure_line_edit_completion"]


class _SpacedPlainTextDocumentLayout(QPlainTextDocumentLayout):
    """让纯文本编辑器真正支持行间距倍率。

    Qt 的块级比例行高对 ``QPlainTextDocumentLayout`` 不参与排版，单独
    写入块格式只能改变文档属性，屏幕上的行距仍保持不变。
    这里在布局层调整每个文本块的几何高度，正文、行号栏和嵌入表格会共享
    同一套 Qt 坐标，因此不需要分别维护多套行高计算。
    """

    def __init__(self, document=None):
        super().__init__(document)
        self._line_spacing = 1.0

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
        if self._line_spacing == 1.0 or rect.height() <= 0:
            return rect
        # QPlainTextDocumentLayout 会给最后一个块额外留出文档底部空间，
        # 只放大实际文字高度，避免行距设置改变编辑器底部留白比例。
        text_height = block.layout().boundingRect().height()
        if text_height <= 0:
            text_height = rect.height()
        bottom_padding = max(0.0, rect.height() - text_height)
        rect.setHeight(text_height * self._line_spacing + bottom_padding)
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
        categories: tuple[tuple[Sequence[str], QTextCharFormat], ...]
        if self.language == "cpp":
            categories = (
                (CPP_KEYWORDS, self.keyword_format),
                (CPP_BUILTIN_TYPES, self.builtin_type_format),
            )
        else:
            categories = (
                (KEYWORDS, self.keyword_format),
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
            self._patterns.append((expression, {name: text_format for name in unique_names}))
        if self.language == "sulang":
            operator_expression = QRegularExpression(
                r"(?<![A-Za-z0-9_\u4e00-\u9fff])([+*/%=<>!&|^~?:-]+)(?![A-Za-z0-9_\u4e00-\u9fff])"
            )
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
            self._patterns.append((
                expression,
                {f"#{name}": self.constant_format for name in constant_names},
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
        self.project_symbols = symbols
        self._rebuild_patterns()
        self.rehighlight()

    def highlightBlock(self, text: str):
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

    def __init__(self, syntax_registry: SyntaxRegistry | None = None, *, show_flow_guides: bool = False,
                 parent=None, create_line_number_area: bool = True, language: str = "sulang"):
        super().__init__(parent)
        # QPlainTextDocumentLayout 原生忽略块的比例行高；使用可调布局后，
        # 普通正文和表格嵌入正文都会按同一个设置计算实际行高。
        self.document().setDocumentLayout(_SpacedPlainTextDocumentLayout(self.document()))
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
        self._cached_gutter_metrics = gutter_metrics(self.fontMetrics().height())
        self._cached_space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        self.delegate_history = False
        self._first_line_number = 1
        self._first_display_line_number = 1
        self._minimum_line_number_width = 36
        self._breakpoint_lines: set[int] = set()
        self._flow_layout = FlowGuideLayout()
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
        self._completion_hover_position = QPoint()
        self._external_line_number_area = False
        self._external_line_number_width = 0
        # 嵌入结构化编辑页的正文由页面级共享栏绘制行号；这种模式不创建
        # 隐藏的独立 QWidget，避免一个编辑页存在多套行号组件。
        self.line_number_area = LineNumberArea(self) if create_line_number_area else None
        self.setObjectName("CodeEditor")
        # 只收窄并压暗提示外沿，不覆盖系统提示背景和正文控件样式。
        self.setStyleSheet(COMPLETION_TOOLTIP_STYLE)
        self.setFont(QFont("Consolas", 10))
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
        self.textChanged.connect(self._update_completion)
        self.textChanged.connect(self._clear_completion_hover)
        self._line_formatter = ChangedLineFormatter(self, self._format_changed_line)

    @property
    def editor_settings(self) -> EditorSettings:
        return self._editor_settings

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

        self.setFont(QFont(settings.font_family, settings.font_size))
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
        self.setStyleSheet(
            self.styleSheet()
            + f" QPlainTextEdit {{ background-color: {settings.editor_background};"
            f" color: {settings.editor_foreground};"
            f" selection-background-color: {settings.selection_background};"
            f" selection-color: {settings.selection_foreground}; }}"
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
        edit = QTextCursor(self.document())
        edit.beginEditBlock()
        # 从后往前删除，前面行的文档位置不会因长度变化而失效。
        for block in reversed(blocks):
            text = block.text()
            if not text.strip():
                continue
            trimmed = text.rstrip()
            if trimmed == text:
                continue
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
        self._reset_cursor_blink()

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

    def _show_completion_detail_at(self, event) -> None:
        """停留在同一符号半秒后显示详情，移动时不重复绘制。"""
        if self._completer.popup().isVisible():
            self._clear_completion_hover()
            return
        cursor = self.cursorForPosition(event.position().toPoint())
        block = cursor.block()
        if not block.isValid():
            self._clear_completion_hover()
            return
        if (
            self._completion_hover_key is not None
            and self._completion_hover_key[0] == block.blockNumber()
        ):
            # 同一物理行内移动不重新查找符号，也不重复创建提示；仅更新
            # 延迟显示坐标，避免仍使用刚进入该行时保存的旧鼠标位置。
            self._completion_hover_position = (
                event.globalPosition().toPoint() + QPoint(6, 10)
            )
            return
        match = identifier_at(block.text(), cursor.positionInBlock())
        if match is None:
            self._clear_completion_hover()
            return
        word = block.text()[match.start:match.start + match.length]
        detail = self._completer.detail_html_for_name(word)
        if not detail.strip():
            self._clear_completion_hover()
            return
        key = (block.blockNumber(), match.start, match.length, word.casefold())
        self._completion_hover_timer.stop()
        QToolTip.hideText()
        self._completion_hover_key = key
        self._completion_hover_detail = detail
        self._completion_hover_position = event.globalPosition().toPoint() + QPoint(6, 10)
        self._completion_hover_timer.start()

    def _show_pending_completion_detail(self) -> None:
        """显示当前仍有效的正文符号详情。"""
        if not self._completion_hover_key or not self._completion_hover_detail:
            return
        QToolTip.showText(
            self._completion_hover_position,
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
        super().scrollContentsBy(dx, dy)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._remap_aligned_mouse_cursor(event, preserve_anchor=True)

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
        self.setStyleSheet(
            self.styleSheet()
            + f" QPlainTextEdit {{ selection-background-color: {self._selection_background};"
            f" selection-color: {self._selection_foreground}; }}"
        )
        self.viewport().update()
        if not self.isReadOnly():
            self._normalize_line_at_cursor()
            self._trim_current_line_end()
            self._clamp_cursor_to_indent()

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
        self.viewport().update()

    def _toggle_cursor_visibility(self) -> None:
        """切换自绘光标可见状态。"""
        if not self.hasFocus() or self.isReadOnly() or self.textCursor().hasSelection():
            self._cursor_visible = True
            self._cursor_blink_timer.stop()
            return
        self._cursor_visible = not self._cursor_visible
        self.viewport().update()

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
            # 嵌入式正文会用上下 viewport 边距匹配行距；更新共享行号栏
            # 时只改变左侧栏位，不能把正文首尾边距重置为零。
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
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        self._paint_current_line_background(painter, event.rect())
        painter.end()
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        if self._show_flow_guides and self._flow_layout.depth:
            self._paint_flow_guides(painter, event.rect())
        self._paint_visual_cursor(painter, event.rect())
        painter.end()

    def _paint_current_line_background(self, painter: QPainter, rect: QRect) -> None:
        """在正文绘制前铺满当前行，让文档留白与文字区域颜色连续。"""
        if (
            not self._highlight_current_line
            or not self.hasFocus()
        ):
            return
        block = self.textCursor().block()
        if not block.isValid() or not block.isVisible():
            return
        if self._is_hidden_embedded_flow_row(block.blockNumber()):
            return
        block_rect = self.blockBoundingGeometry(block).translated(self.contentOffset())
        top = round(block_rect.top())
        bottom = top + self._block_text_height(block)
        if bottom <= rect.top() or top >= rect.bottom():
            return
        painter.fillRect(
            QRect(0, top, self.viewport().width(), max(1, bottom - top)).intersected(rect),
            QColor(self._current_line_background),
        )

    def _block_text_height(self, block: QTextBlock) -> int:
        """返回文本实际占用高度，不包含行间距和文档底部留白。"""
        layout = block.layout()
        height = layout.boundingRect().height() if layout is not None else 0.0
        return max(1, round(height or self.fontMetrics().lineSpacing()))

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
            self._highlight_current_line
            and block == self.textCursor().block()
            and not self._is_hidden_embedded_flow_row(block.blockNumber())
        ):
            return QColor(self._current_line_background)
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
        block_number = block.blockNumber()
        while block.isValid():
            # 正文当前行背景使用块几何的实际顶部。行距倍率可能产生半像素
            # 高度，不能用上一行的整数 bottom 累加，否则行号栏会逐行漂移。
            # 每次都从同一个 QTextBlock 几何读取顶部，保证两块画布坐标一致。
            block_rect = self.blockBoundingGeometry(block).translated(self.contentOffset())
            top = round(block_rect.top()) + y_offset
            bottom = top + round(self.blockBoundingRect(block).height())
            if top > clip_rect.bottom():
                break
            if block.isVisible() and bottom >= clip_rect.top():
                # 当前行背景与正文的 FullWidthSelection 使用同一颜色，
                # 这样普通编辑器和结构化页面共享行号栏时能连成一整条横带。
                if (
                    self._highlight_current_line
                    and self.hasFocus()
                    and block == self.textCursor().block()
                    and not self._is_hidden_embedded_flow_row(block_number)
                ):
                    current_row = QRect(
                        0,
                        top,
                        area_width,
                        self._block_text_height(block),
                    )
                    painter.fillRect(
                        current_row.intersected(clip_rect), QColor(self._current_line_background)
                    )
                if (self._show_breakpoint_gutter
                        and self.source_line_number(block_number) in self._breakpoint_lines):
                    diameter = metrics.breakpoint_diameter
                    left = (breakpoint_width - diameter) // 2
                    middle = top + font_height // 2
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(left, middle - diameter // 2, diameter, diameter)
                if self._show_line_numbers:
                    painter.setPen(QColor(self._line_number_foreground))
                    painter.drawText(
                        text_left,
                        top,
                        text_width,
                        font_height,
                        Qt.AlignmentFlag.AlignRight,
                        str(self.display_line_number(block_number)),
                    )
                if self._show_fold_markers and block_number in self._flow_layout.fold_ranges:
                    self._paint_fold_marker(
                        painter,
                        self.fold_marker_right(area_width),
                        top + font_height // 2,
                        block_number in self._collapsed_flow_starts,
                    )
            block = block.next()
            block_number += 1
        painter.restore()

    def _paint_flow_guides(self, painter: QPainter, rect: QRect, area_width: int | None = None) -> None:
        """在正文缩进空白中绘制块边界和分支短连接。"""
        if not self._show_flow_guides or not self._flow_layout.depth:
            return
        painter.save()
        block = self._first_painted_block(rect.top())
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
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
            paint_flow_connector(
                painter,
                geometry,
                pen.color(),
                draw_shaft=draw_shaft,
                draw_stem=draw_stem,
            )

        while block.isValid() and top <= rect.bottom():
            # 流程线绘制步骤 1：定位当前可见源码块，并计算该行的屏幕
            # 顶部、底部和垂直中心；所有后续线段都使用同一个 middle，
            # 确保横线与当前行文字基线稳定对齐。
            # 隐藏块的布局高度为零，不能人为加一，否则折叠后的后续
            # 流程线会逐行向下漂移。
            height = max(0, round(self.blockBoundingRect(block).height()))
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
            if (bottom >= rect.top() and number <= self._last_flow_row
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
                    else top + font_height // 2
                )
                previous_middle = None
                if row.role == "branch":
                    previous_visible = block.previous()
                    while previous_visible.isValid() and not previous_visible.isVisible():
                        previous_visible = previous_visible.previous()
                else:
                    previous_visible = block
                if row.role == "branch" and previous_visible.isValid():
                    previous_top = round(
                        self.blockBoundingGeometry(previous_visible)
                        .translated(self.contentOffset())
                        .top()
                    )
                    previous_middle = previous_top + font_height // 2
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
                    line_boundary = top if is_hidden_tail else paint_bottom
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
                        self.cursorRect(text_cursor).left()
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
                        clip_top = min(clip_top, middle)
                    clip_height = max(
                        paint_height,
                        end_if_arrow_to - clip_top + 2,
                        1 if is_hidden_tail else 0,
                    )
                    painter.setClipRect(QRect(0, clip_top, max(0, right + 1), clip_height),
                                        Qt.ClipOperation.IntersectClip)
                # 结束纵向线绘制：从“否则”中心上方 20px 开始，横向
                # 右移 10px，并跨过否则后的正文，直到“如果结束”行。
                closing_stem_lanes = set(row.closing_lanes_before)
                closing_stem_x = {
                    closing_lane: lane_x(closing_lane, row)
                    + round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
                    for closing_lane in closing_stem_lanes
                }
                if row.role == "branch" and row.lane >= 0:
                    # 分支横线必须与起始主纵线在“否则”中心相交；
                    # 结束出口线从该节点旁侧另行开启。
                    painter.drawLine(lane_x(row.lane, row), top, lane_x(row.lane, row), middle)
                    closing_stem_x[row.lane] = lane_x(row.lane, row) + round(
                        (FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2
                    )
                    closing_start_y = previous_middle if previous_middle is not None else middle
                    # 结束路径起点横线与“如果”横向线终点对齐。
                    painter.drawLine(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        lane_x(row.lane, row) + FLOW_CONNECTOR_LENGTH,
                        closing_start_y,
                    )
                    painter.drawLine(
                        closing_stem_x[row.lane],
                        closing_start_y,
                        closing_stem_x[row.lane],
                        # 隐藏“否则”与下一条假分支正文共享视觉行；这里只
                        # 连接到该行顶部，正文行负责后续纵线，避免两条点线
                        # 以不同相位重复叠画后在交叉处看起来像实线。
                        top if is_hidden_branch else paint_bottom + 1,
                    )
                else:
                    for closing_lane in tuple(closing_stem_lanes):
                        x = closing_stem_x[closing_lane]
                        # 表格模式会把“如果结束”隐藏并投影到上一条可见正文
                        # 底部。该段纵线随后由结束连接器完整绘制；若这里再
                        # 反向重复绘制一次，虚线相位会互相填补成一截实线。
                        if (
                            is_hidden_tail
                            and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                            and row.lane == closing_lane
                        ):
                            continue
                        next_row = number + 1
                        closes_on_hidden_tail = (
                            next_row < len(self._flow_layout.rows)
                            and next_row in self._structural_hidden_flow_rows
                            and next_row not in self._fold_hidden_flow_rows
                            and self._flow_layout.rows[next_row].role == "tail"
                            and self._flow_layout.rows[next_row].lane == closing_lane
                        )
                        end = (
                            middle
                            if row.role == "tail" and row.lane == closing_lane
                            else max(
                                top,
                                paint_bottom
                                + FLOW_ARROW_LENGTH // 2
                                + 1
                                - FLOW_ARROW_ALTITUDE,
                            )
                            if closes_on_hidden_tail
                            else paint_bottom
                        )
                        # 相邻代码行的分段线稍微重叠 1px，避免虚线/抗锯齿
                        # 在行边界形成断节。
                        segment_start = top - 1
                        segment_end = end if closes_on_hidden_tail else end + 1
                        if closes_on_hidden_tail and pen.style() != Qt.PenStyle.SolidLine:
                            # 隐藏尾节点的实心箭头均匀跨过行边界。虚线
                            # 在箭头基部前固定留出一个短间隔，避免最后一个
                            # 笔画与箭头连成截图中那段明显的实线。
                            segment_end -= max(3, pen.width() + 2)
                        painter.drawLine(x, segment_start, x, segment_end)
                for level in set(row.active_lanes) | ends:
                    if collapsed and level == row.lane:
                        continue
                    # “否则”之后已经切换到右侧结束纵向线，原主轨道
                    # 不能再随 active_lanes 穿过假分支正文，否则会形成双线。
                    skip_old_vertical = (
                        level in closing_stem_lanes
                        or (row.role == "branch" and level == row.lane)
                    )
                    # 如果结束的旧主轨道由 ends 带入会在左侧再画一条
                    # 尾线；结束纵向线已由分支状态线负责，跳过旧轨道。
                    skip_old_vertical = skip_old_vertical or (
                        row.paint_type == FlowPaintType.CONDITIONAL_TAIL and level == row.lane
                    )
                    x = lane_x(level, row)
                    # 流程线绘制步骤 4：绘制竖向主轨道。流程头从行中心
                    # 上方 1px 开始，保证后续横线穿过轨道而不是只接触端点；
                    # 结束轨道在 middle 处收口，其余活动轨道延伸到行底。
                    # 流程头的主竖线从行顶开始，完整穿过横向入口线，
                    # 避免横线与竖线只有端点相接而看起来断开。
                    # 起始竖线从横线中心开始，避免 middle-1 造成顶部
                    # 多出一个点状线头；横线本身负责覆盖中心像素。
                    start_y = middle if row.role == "start" and level == row.lane else top
                    # 真分支主纵线在“否则”行收止；否则之后的流程由
                    # 结束出口线接管，避免起始线贯穿整个判断块。
                    end_y = (
                        middle
                        if level in ends or (row.role == "branch" and level == row.lane)
                        else paint_bottom
                    )
                    if not skip_old_vertical:
                        painter.drawLine(x, start_y, x, end_y)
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
                            middle,
                            arrow=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                            ),
                            draw_shaft=not (
                                row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                            ),
                            draw_stem=not (
                                is_hidden_tail
                                and row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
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
                                and end_if_stem_to > middle
                                else None
                            ),
                            down_arrow_to=(
                                end_if_arrow_to
                                if row.paint_type == FlowPaintType.CONDITIONAL_TAIL
                                and level == row.lane
                                and end_if_stem_to > middle
                                else None
                            ),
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
        self._refresh_extra_selections()

    def _refresh_extra_selections(self, include_current: bool = True) -> None:
        selections = []
        current_block = self.textCursor().block()
        if (
            include_current
            and self._highlight_current_line
            and self.hasFocus()
            and not self._is_hidden_embedded_flow_row(current_block.blockNumber())
        ):
            selection = QTextEdit.ExtraSelection()
            selection.format.setBackground(QColor(self._current_line_background))
            selection.format.setProperty(QTextCharFormat.Property.FullWidthSelection, True)
            selection.cursor = self.textCursor()
            selection.cursor.clearSelection()
            selections.append(selection)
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
        """返回补全查询、替换范围及是否为 ``#常量`` 查询。"""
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
                SUPPORT_LIBRARY_CONSTANT_CATEGORY,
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
                only_categories=(SUPPORT_LIBRARY_CONSTANT_CATEGORY,),
            )
        elif member_context is not None:
            self._completer.set_completion_query(
                f"{member_context[0]}.{member_context[1]}",
                only_categories=("组件方法", "组件属性"),
            )
        else:
            self._completer.set_completion_query(
                query,
                excluded_categories=(
                    SUPPORT_LIBRARY_CONSTANT_CATEGORY,
                    "组件方法",
                    "组件属性",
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
        prefix = block_text[:position]
        match = re.search(
            r"(?P<owner>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)\.(?P<member>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)?$",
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
        insertion = self._flow_completion_text(flow_command) if flow_command else text
        if flow_command and flow_pair_tail(flow_command):
            syntax = syntax_by_name(flow_command)
            parameter_count = len(syntax.parameters) if syntax is not None else 0
            # 流程头候选直接插入英文参数槽，骨架生成逻辑只负责正文与尾部。
            insertion, cursor_offset = empty_call_completion(insertion, parameter_count)
        self._prepare_cursor_for_edit()
        cursor = self.textCursor()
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
        if category == SUPPORT_LIBRARY_CONSTANT_CATEGORY and constant_mode:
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
            self._insert_flow_pair(flow_command, cursor_offset=cursor_offset)
        self._post_edit_cursor_sync(
            preserve_whitespace=insertion.endswith((" ", "\t")),
        )

    def _flow_completion_text(self, command: str) -> str:
        """返回流程候选的实际插入文本，源码编辑器使用点命令。"""
        return flow_command_source_name(command)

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
        next_block = block.next()
        if next_block.isValid() and next_block.text().strip().lstrip(".").startswith(tail):
            return
        indent = match.group(1)
        body_indent = indent + "    "
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.beginEditBlock()
        head_suffix = "" if "(" in line or "（" in line else " ()"
        tail_suffix = flow_command_source_name(tail) + " ()"
        if flow_command_key(command) in {"if_start", "if_true"}:
            # 条件命令一次生成完整的双分支骨架，光标停在真分支正文，
            # 用户可以直接输入代码；否则分支和结束标记均保持可编辑。
            cursor.insertText(
                head_suffix
                + "\n"
                + body_indent
                + "\n"
                + indent
                + flow_command_source_name("否则")
                + " ()\n"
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
            source_index = self._completer.proxy_model.mapToSource(index)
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
        """删除流程块内只有缩进占位的当前行，并移动到上一条可见行。"""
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
