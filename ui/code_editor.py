from __future__ import annotations

import re

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPointF,
    QRect,
    QRegularExpression,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QKeySequence,
    QPainter,
    QPalette,
    QStandardItem,
    QStandardItemModel,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextLayout,
    QTextLine,
    QTextOption,
)
from PySide6.QtWidgets import (
    QCompleter,
    QLineEdit,
    QListView,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QTextEdit,
    QWidget,
)

from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
from modules.code_formatter import (
    format_code,
    newline_indent,
    normalize_line_indent,
    trim_nonblank_line_ends,
)
from modules.pinyin import pinyin_initials, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.flow_guides import (
    FlowGuideLayout,
    FlowGuideRow,
    build_flow_guides,
    visual_indent_columns,
)
from ui.icons import SolutionIcons

KEYWORDS = [
    "如果",
    "否则",
    "循环",
    "结束如果",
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

# Flow tails are implementation details of structured flow commands.  A
# completion of a visible head inserts its matching tail as a small editable
# block, which keeps the cursor in the body and prevents an unfinished block
# from swallowing the rest of the routine.
_FLOW_PAIR_TAILS = {
    "如果": "结束如果",
    "如果真": "结束如果",
    "判断": "判断尾",
    "判断循环首": "判断循环尾",
    "循环判断首": "循环判断尾",
    "计次循环首": "计次循环尾",
    "变量循环首": "变量循环尾",
}
_FLOW_PAIR_TAILS.update({"如果": "结束如果", "如果真": "结束如果", "判断": "判断尾"})
_FLOW_HEADS = frozenset(_FLOW_PAIR_TAILS)
_FLOW_TAILS = frozenset(_FLOW_PAIR_TAILS.values())
FLOW_GUIDE_GUTTER_WIDTH = 36
# 横向入口/出口稍长一些，便于识别流程方向。装饰栏总偏移固定，
# 只改变横线终点，不把正文起始列再次向右推移。
# 横向入口/出口比轨道多延伸少量像素，便于识别流程方向；轨道基准和
# 正文起始列保持原坐标，文字与连接线仍留出固定间隙。
_FLOW_CONNECTOR_LENGTH = 6
_FLOW_TEXT_GAP = 8
_FLOW_LANE_OFFSET = 12
_FLOW_LANE_OFFSET = _FLOW_CONNECTOR_LENGTH + _FLOW_TEXT_GAP
_EDITOR_CURSOR_COLOR = "#00e5ff"


class CodeHighlighter(QSyntaxHighlighter):
    """SuLang/C++ 源码高亮器，符号来自 IDE 统一注册表。"""

    def __init__(self, document, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(document)
        # 即使编辑器由独立面板直接创建，也必须具备系统语法高亮；主窗口
        # 传入的注册表会额外包含支持库符号。
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.project_symbols = EditorSymbolSet()
        self.keyword_format = QTextCharFormat()
        self.keyword_format.setFontWeight(QFont.Weight.Bold)
        self.flow_command_format = QTextCharFormat()
        self.flow_command_format.setFontWeight(QFont.Weight.Bold)
        self.system_function_format = QTextCharFormat()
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
        formats = (
            (self.keyword_format, settings.keyword_color),
            (self.flow_command_format, settings.flow_command_color),
            (self.system_function_format, settings.system_function_color),
            (self.user_function_format, settings.user_function_color),
            (self.builtin_type_format, settings.builtin_type_color),
            (self.user_type_format, settings.user_type_color),
            (self.library_function_format, settings.library_function_color),
            (self.library_type_format, settings.library_type_color),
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
            (self.project_symbols.constants, self.constant_format),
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
            (self.syntax_registry.names("library_constant"), self.constant_format),
        )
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

    def set_syntax_registry(self, registry: SyntaxRegistry | None) -> None:
        registry = registry or build_syntax_registry()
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
                self.setFormat(match.capturedStart(1), match.capturedLength(1), formats[name])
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


class _CompletionPopup(QListView):
    """补全弹窗视图，确保确认键和鼠标点击不会被 Qt 默认视图吞掉。"""

    def __init__(self, completer, parent=None):
        super().__init__(parent)
        self.completer = completer
        self.setMouseTracking(True)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.completer.popup().hide()
            widget = self.completer.widget()
            if widget is not None:
                widget.insertPlainText(event.text() or " ")
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self.completer.accept_current_completion()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        """提交鼠标单击的候选项。

        QCompleter 的事件过滤器可能在按下阶段隐藏弹窗；若等到释放阶段
        再取 index，候选已不可见而无法插入。因此在按下阶段直接提交。
        """
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self.completer._accept_index(index)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        # 按下阶段已经提交候选，释放阶段只负责收起弹窗，避免同一次点击
        # 同时触发 QListView、QCompleter 两套激活信号而插入两遍文本。
        if event.button() == Qt.MouseButton.LeftButton:
            self.completer.popup().hide()
        super().mouseReleaseEvent(event)


class SmartCompleter(QCompleter):
    """支持中文、英文和拼音首拼检索的候选器。"""

    def __init__(self, parent=None):
        self.source_model = QStandardItemModel(parent)
        self.proxy_model = _CompletionProxyModel(parent)
        self.proxy_model.completer = self
        self.proxy_model.query = ""
        self.proxy_model.setSourceModel(self.source_model)
        self.proxy_model.setDynamicSortFilter(True)
        super().__init__(self.proxy_model, parent)
        self._query = ""
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompletionRole(Qt.ItemDataRole.DisplayRole)
        self.setMaxVisibleItems(12)
        self._accepting_completion = False
        self._accepted_index: QModelIndex | None = None
        self._popup_configured = False
        self._entries_signature: tuple | None = None
        self.setPopup(_CompletionPopup(self, parent))
        # Install after QCompleter's own popup filter so a click is handled
        # before the default filter hides the popup on mouse press.
        self.popup().installEventFilter(self)
        self.popup().setUniformItemSizes(False)
        self.popup().setItemDelegate(_CompletionDelegate(self.popup()))

    def setWidget(self, widget):
        super().setWidget(widget)
        self._configure_popup()
        self.popup().installEventFilter(self)
        if widget is not None:
            widget.installEventFilter(self)

    def _configure_popup(self) -> None:
        """统一设置补全弹窗的视图、委托和配色。

        QCompleter 在首次 complete() 时可能重新调整 popup 属性，因此在
        setWidget 和 complete 前都调用该方法，保证源码和表格编辑器行为一致。
        """
        if self._popup_configured:
            return
        popup = self.popup()
        popup.setMouseTracking(True)
        popup.setUniformItemSizes(False)
        popup.setItemDelegate(_CompletionDelegate(popup))
        popup.setMinimumWidth(420)
        popup.setStyleSheet(
            "QListView { background: #252526; color: #d7e2ee; border: 1px solid #454549; padding: 2px; outline: none; }"
            "QListView::item { padding: 0; border: 0; }"
            "QListView::item:selected { background: #29445a; }"
            "QListView::item:hover:!selected { background: #303b47; }"
            "QToolTip { background: #31363f; color: #d7e2ee; border: 1px solid #596575; padding: 5px; }"
        )
        self._popup_configured = True

    def eventFilter(self, watched, event):
        if (watched is self.popup() and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Space):
            self.popup().hide()
            widget = self.widget()
            if widget is not None:
                widget.insertPlainText(event.text() or " ")
            return True
        if (event.type() == QEvent.Type.KeyPress and self.popup().isVisible()
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab)):
            self.accept_current_completion()
            return True
        if (watched is self.popup() and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton):
            index = self.popup().indexAt(event.position().toPoint())
            if index.isValid():
                # 鼠标点击时先让当前索引稳定，再走统一 activated 插入路径。
                self.popup().setCurrentIndex(index)
                self._accept_index(index)
                event.accept()
                return True
        if event.type() == QEvent.Type.MouseButtonRelease and watched is self.popup():
            # Keep the popup closed for styles that emit a release after the
            # custom press handler, without emitting activation twice.
            self.popup().hide()
            return True
        return super().eventFilter(watched, event)

    def _accept_index(self, index: QModelIndex) -> None:
        if not index.isValid() or self._accepting_completion:
            return
        # 某些 Qt 样式会在鼠标按下和 activated 回调中各派发一次同一
        # 个候选。保留一个事件循环周期的索引，确保一次点击只插入一次。
        if self._accepted_index is not None and self._accepted_index == index:
            return
        self._accepted_index = QModelIndex(index)
        self._accepting_completion = True
        try:
            self.activated[QModelIndex].emit(index)
        finally:
            self._accepting_completion = False
            self.popup().hide()
            QTimer.singleShot(0, self._clear_accept_guard)

    def _clear_accept_guard(self) -> None:
        self._accepted_index = None

    def accept_current_completion(self) -> None:
        """提交当前候选，兼容 popup 获取焦点后的回车/空格事件。"""
        index = self.popup().currentIndex()
        if not index.isValid() and self.proxy_model.rowCount():
            index = self.proxy_model.index(0, 0)
        self._accept_index(index)

    def complete(self, rect=None):
        self._configure_popup()
        return super().complete(QRect() if rect is None else rect)

    def set_completion_entries(self, entries) -> None:
        entries = tuple(entries)
        try:
            signature = tuple(entries)
        except TypeError:
            signature = tuple(repr(entry) for entry in entries)
        if signature == self._entries_signature:
            return
        self._entries_signature = signature
        # 关闭动态排序后批量填充模型，避免每追加一项都触发一次过滤和排序。
        dynamic_sort = self.proxy_model.dynamicSortFilter()
        self.proxy_model.setDynamicSortFilter(False)
        self.source_model.blockSignals(True)
        self.source_model.clear()
        # 一个语法项可能同时有中文名、英文别名和多个拼音检索键。
        # 候选列表只显示一个中文主条目，别名仅用于过滤，避免出现
        # “中文命令 + 英文别名”重复占据两行的情况。
        grouped: dict[tuple[str, str, str], dict[str, object]] = {}
        for entry in entries:
            if len(entry) >= 7:
                name, primary_name, category, description, search_keys, _primary, parent = entry[:7]
                display = primary_name or name
            elif len(entry) >= 5:
                name, display, category, description, search_keys = entry[:5]
                parent = category
            else:
                name, display, category, description = entry[:4]
                search_keys = (str(name).casefold(),)
                parent = category
            if not name:
                continue
            key = (str(display or name), str(category), str(parent))
            current = grouped.setdefault(key, {
                "name": str(display or name),
                "display": str(display or name),
                "category": str(category),
                "description": str(description or ""),
                "search_keys": set(),
                "parent": str(parent),
            })
            current["search_keys"].update(str(value).casefold() for value in (search_keys or ()) if value)
            current["search_keys"].add(str(name).casefold())
            if description and not current["description"]:
                current["description"] = str(description)

        try:
            icon_factory = SolutionIcons()
            icon_names = {
                "系统语法": "syntax_command", "内置类型": "type_definition",
                "支持库函数": "library_function", "支持库类型": "type_definition",
                "支持库常量": "library_constant", "项目符号": "code_file",
            }
            for current in grouped.values():
                category = str(current["category"])
                display = str(current["display"])
                name = str(current["name"])
                search_keys = tuple(sorted(current["search_keys"]))
                item = QStandardItem(icon_factory.icon(icon_names.get(category, "syntax_command")), display)
                item.setData(name, Qt.ItemDataRole.UserRole)
                item.setData(category, Qt.ItemDataRole.UserRole + 1)
                item.setData(str(current["parent"]), Qt.ItemDataRole.UserRole + 5)
                item.setData(str(current["description"]), Qt.ItemDataRole.ToolTipRole)
                item.setData(search_keys, Qt.ItemDataRole.UserRole + 2)
                item.setData(True, Qt.ItemDataRole.UserRole + 3)
                # 拼音转换在排序比较中会被重复调用，预先缓存每个候选的结果。
                item.setData(pinyin_initials(name), Qt.ItemDataRole.UserRole + 4)
                item.setData(to_pinyin(name), Qt.ItemDataRole.UserRole + 6)
                self.source_model.appendRow(item)
        finally:
            self.source_model.blockSignals(False)
            self.proxy_model.setDynamicSortFilter(dynamic_sort)
        self.proxy_model.invalidate()
        self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)

    def setCompletionPrefix(self, prefix: str) -> None:
        query = prefix.casefold().strip()
        changed = query != self._query
        self._query = query
        if changed:
            self.proxy_model.query = self._query
            # invalidateFilter 在 Qt 6.9 已标记弃用，invalidate 会同时刷新
            # 过滤与排序缓存，避免每次输入都触发兼容层警告。
            self.proxy_model.invalidate()
            self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)
        super().setCompletionPrefix("")
        if self.proxy_model.rowCount():
            self.setCurrentRow(0)
            self.popup().setCurrentIndex(self.proxy_model.index(0, 0))


class _CompletionProxyModel(QSortFilterProxyModel):
    def filterAcceptsRow(self, source_row, source_parent):
        item = self.sourceModel().item(source_row)
        # 编辑器销毁时源模型可能先释放项目，过滤回调需安全结束。
        if item is None:
            return False
        query = getattr(self, "query", "")
        if not query:
            return True
        keys = item.data(Qt.ItemDataRole.UserRole + 2) or ()
        return any(query in str(key).casefold() for key in keys)

    def lessThan(self, left, right):
        query = getattr(self, "query", "")
        def score(index):
            item = self.sourceModel().itemFromIndex(index)
            if item is None:
                return (9, 9, 9, "")
            name = str(item.data(Qt.ItemDataRole.UserRole) or "").casefold()
            display = str(item.data(Qt.ItemDataRole.DisplayRole) or "")
            primary = bool(item.data(Qt.ItemDataRole.UserRole + 3))
            keys = item.data(Qt.ItemDataRole.UserRole + 2) or ()
            initials = str(item.data(Qt.ItemDataRole.UserRole + 4) or "")
            full = str(item.data(Qt.ItemDataRole.UserRole + 6) or "")
            chinese_primary = primary and bool(display and "\u4e00" <= display[0] <= "\u9fff")
            if query and query == initials and chinese_primary:
                return 0
            if query and query in keys and chinese_primary:
                return 1
            if query and initials.startswith(query):
                return 2
            if query and full.startswith(query):
                return 3
            if query and query in name:
                return 4
            return 5
        return (score(left), str(left.data()).casefold()) < (score(right), str(right.data()).casefold())


class _CompletionDelegate(QStyledItemDelegate):
    """绘制图标+中文名称，右侧显示所属父级。"""

    def paint(self, painter, option, index):
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#29445a"))
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon:
            icon_rect = QRect(option.rect.left() + 7,
                              option.rect.top() + (option.rect.height() - 16) // 2,
                              16, 16)
            icon.paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        parent = str(index.data(Qt.ItemDataRole.UserRole + 5) or "")
        name_rect = option.rect.adjusted(34, 0, -170, 0)
        parent_rect = option.rect.adjusted(max(40, option.rect.width() - 165), 0, -10, 0)
        metrics = option.fontMetrics
        name = metrics.elidedText(name, Qt.TextElideMode.ElideRight, max(1, name_rect.width()))
        parent = metrics.elidedText(parent, Qt.TextElideMode.ElideLeft, max(1, parent_rect.width()))
        category = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
        name_color = {
            "系统语法": "#dcdcaa", "内置类型": "#4ec9b0",
            "支持库函数": "#7fc98d", "支持库类型": "#4ec9b0",
            "支持库常量": "#d7ba7d", "项目符号": "#75bfff",
        }.get(category, "#d7e2ee")
        painter.setPen(QColor(name_color))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        painter.setPen(QColor("#8494a6"))
        painter.drawText(parent_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, parent)
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(28, size.height() + 8))
        size.setWidth(max(360, size.width()))
        return size


def configure_line_edit_completion(editor: QLineEdit, registry: SyntaxRegistry | None = None) -> SmartCompleter:
    """给表格中的 QLineEdit 接入统一智能提示。"""
    completer = SmartCompleter(editor)
    completer.setWidget(editor)
    registry = registry or build_syntax_registry()
    completer.set_completion_entries(registry.completion_entries())
    def accept(index: QModelIndex) -> None:
        _replace_line_edit_completion(editor, index)
        completer.popup().hide()
    completer.activated[QModelIndex].connect(accept)
    editor.setProperty("smart_completer", completer)
    editor.textEdited.connect(lambda text: _update_line_edit_completion(editor, completer, text))
    return completer


def _update_line_edit_completion(editor: QLineEdit, completer: SmartCompleter, text: str) -> None:
    """在表格单元格的行内编辑框中主动显示补全。"""
    match = re.search(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*$", text[:editor.cursorPosition()])
    word = match.group(0) if match else ""
    if not word:
        completer.popup().hide()
        return
    completer.setCompletionPrefix(word)
    if not completer.proxy_model.rowCount():
        completer.popup().hide()
        return
    completer.setCurrentRow(0)
    rect = editor.cursorRect()
    rect.setWidth(max(420, completer.popup().sizeHintForColumn(0) + completer.popup().verticalScrollBar().sizeHint().width()))
    completer.complete(rect)


def _replace_line_edit_completion(editor: QLineEdit, index: QModelIndex) -> None:
    value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
    if value is None:
        return
    text = editor.text()
    match = re.search(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*$", text[:editor.cursorPosition()])
    if match:
        start = match.start()
        editor.setText(text[:start] + str(value) + text[editor.cursorPosition():])
        editor.setCursorPosition(start + len(str(value)))
    else:
        editor.insert(str(value))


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
            marker_start = self.width() - self.editor.fold_marker_gutter_width()
            if self.editor.flow_folding_enabled() and event.position().x() >= marker_start:
                self.editor.toggle_flow_fold(block_number)
                event.accept()
                return
            # 折叠图标左侧的行号区域用于设置断点。
            if self.editor._show_breakpoint_gutter:
                self.editor.breakpoint_requested.emit(self.editor.display_line_number(block_number))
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
                 parent=None, create_line_number_area: bool = True):
        super().__init__(parent)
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
        self._flow_line_style = "solid"
        self._flow_line_width = 1
        self._flow_line_color = "#ffb000"
        self._flow_show_arrows = True
        self._cursor_color = _EDITOR_CURSOR_COLOR
        self._cursor_paint_width = 2
        self.delegate_history = False
        self._first_line_number = 1
        self._minimum_line_number_width = 36
        self._breakpoint_lines: set[int] = set()
        self._flow_layout = FlowGuideLayout()
        self._flow_text = ""
        self._last_flow_row = -1
        self._collapsed_flow_starts: set[int] = set()
        self._hidden_flow_rows: set[int] = set()
        self._pending_flow_text: str | None = None
        self._flow_timer = QTimer(self)
        self._flow_timer.setSingleShot(True)
        self._flow_timer.setInterval(45)
        self._flow_timer.timeout.connect(self._apply_flow_guides)
        self._cursor_visible = True
        self._cursor_blink_timer = QTimer(self)
        flash_time = QGuiApplication.styleHints().cursorFlashTime()
        self._cursor_blink_timer.setInterval(max(250, flash_time // 2 if flash_time else 500))
        self._cursor_blink_timer.timeout.connect(self._toggle_cursor_visibility)
        self._external_line_number_area = False
        self._external_line_number_width = 0
        # 嵌入结构化编辑页的正文由页面级共享栏绘制行号；这种模式不创建
        # 隐藏的独立 QWidget，避免一个编辑页存在多套行号组件。
        self.line_number_area = LineNumberArea(self) if create_line_number_area else None
        self.setObjectName("CodeEditor")
        self.setFont(QFont("Consolas", 10))
        # 正文存在视觉重绘时，Qt 原生光标仍按源码缩进绘制，会被重绘覆盖。
        # 隐藏原生光标后在最终画面坐标中补绘，确保点击、输入和光标位置一致。
        self.setCursorWidth(0)
        # 给正文左侧保留流程装饰的窄空白；上下文坐标继续由 Qt 文档边距
        # 管理，流程线、文本和鼠标命中保持同一坐标系。
        self.document().setDocumentMargin(_FLOW_LANE_OFFSET + 2 if show_flow_guides else 8)
        self.setTabStopDistance(4 * QFontMetricsF(self.font()).horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("在此输入 SuLang / C++ 风格源码…")
        self.highlighter = CodeHighlighter(self.document(), syntax_registry)
        self.blockCountChanged.connect(self.update_line_number_width)
        if self.line_number_area is not None:
            self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.cursorPositionChanged.connect(self._reset_cursor_blink)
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
        self._show_flow_guides = self._supports_flow_guides and settings.show_flow_guides

        self.setFont(QFont(settings.font_family, settings.font_size))
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Text, QColor(settings.text_color))
        self.setPalette(palette)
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
        self.document().setDocumentMargin(_FLOW_LANE_OFFSET + 2 if self._show_flow_guides else 8)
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
            self.line_number_area.update()
        self.viewport().update()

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
        self._hidden_flow_rows.clear()
        super().setPlainText(trim_nonblank_line_ends(text))
        if getattr(self, "_show_flow_guides", False):
            self._refresh_flow_guides(immediate=True)

    def format_code(self) -> bool:
        """格式化当前编辑器文本并保留一次可撤销操作。"""
        source = self.toPlainText()
        formatted = format_code(source)
        if formatted == source:
            return False
        cursor_position = self.textCursor().position()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(formatted)
        cursor.endEditBlock()
        cursor.setPosition(min(cursor_position, self.document().characterCount() - 1))
        self.setTextCursor(cursor)
        return True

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
        if self._show_flow_guides:
            self._refresh_flow_guides(immediate=True)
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

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._remap_aligned_mouse_cursor(event, preserve_anchor=True)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._reset_cursor_blink()
        if not self.isReadOnly():
            self._normalize_line_at_cursor()
            self._trim_current_line_end()
            self._clamp_cursor_to_indent()

    def _aligned_body_shift(self, block, row: FlowGuideRow) -> float:
        """返回流程行视觉左移量，供绘制和鼠标命中共用。

        嵌套流程头跟随所属代码块中上一条普通正文的视觉列，尾部和
        分支跟随对应流程头。这样源码缩进不一致时，流程命令仍与同块
        代码对齐，且头尾不会互相错开。
        """
        if row.role not in {"body", "start", "branch", "tail"} or not row.lane_indents:
            return 0.0
        text = block.text()
        leading_len = len(text) - len(text.lstrip())
        actual_indent = len(text[:leading_len].expandtabs(4))
        space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        target_indent = self._flow_visual_indent(block.blockNumber(), row)
        return max(0.0, (actual_indent - target_indent) * space_width)

    def _flow_visual_indent(self, block_number: int, row: FlowGuideRow) -> float:
        """返回流程行应该使用的视觉缩进列。"""
        lane_indents = dict(row.lane_indents)
        if row.role == "body":
            # 正文使用所属流程头的视觉列再向右一级。这样即使用户
            # 暂时省略了源码缩进，嵌套流程头仍能跟随普通代码列。
            if row.active_lanes:
                parent_lane = row.active_lanes[-1]
                for index in range(block_number - 1, -1, -1):
                    previous = self._flow_layout.rows[index]
                    if previous.role == "start" and previous.lane == parent_lane:
                        return self._flow_visual_indent(index, previous) + visual_indent_columns(4)
            return visual_indent_columns(row.minimum_indent)
        if row.role == "start" and row.active_lanes:
            # active_lanes 已包含当前头部刚打开的轨道；父块是其前一层。
            parent_lane = row.active_lanes[-2] if len(row.active_lanes) > 1 else row.active_lanes[-1]
            # 优先继承父块内最近一条普通代码的视觉列；这是截图中
            # “正常代码 / 如果2”必须共用的起始列。
            for index in range(block_number - 1, -1, -1):
                previous = self._flow_layout.rows[index]
                if previous.role != "body" or parent_lane not in previous.active_lanes:
                    continue
                previous_block = self.document().findBlockByNumber(index)
                if not previous_block.isValid():
                    continue
                previous_text = previous_block.text()
                previous_leading = len(previous_text) - len(previous_text.lstrip())
                previous_actual = len(previous_text[:previous_leading].expandtabs(4))
                previous_shift = self._aligned_body_shift(previous_block, previous)
                return previous_actual - previous_shift / QFontMetricsF(self.font()).horizontalAdvance(" ")
            # 连续嵌套头部之间没有普通正文作为参照时，保留源码列，
            # 避免把深层流程线示例整体左移。
            return visual_indent_columns(lane_indents.get(row.lane, row.minimum_indent))
        if row.role in {"branch", "tail"}:
            for index in range(block_number - 1, -1, -1):
                previous = self._flow_layout.rows[index]
                if previous.role == "start" and previous.lane == row.lane:
                    return self._flow_visual_indent(index, previous)
        return visual_indent_columns(lane_indents.get(row.lane, row.minimum_indent))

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
        shift = self._aligned_body_shift(block, self._flow_layout.rows[block.blockNumber()])
        if shift <= 0.5:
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
        source_x = point.x() + shift - self.contentOffset().x()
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
            shift = self._aligned_body_shift(cursor.block(), self._flow_layout.rows[block_number])
            if shift > 0.5:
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
        return self._first_line_number + block_number

    def set_line_number_origin(self, first_line_number: int, minimum_width: int = 36) -> None:
        if first_line_number < 1:
            raise ValueError("起始行号必须大于零")
        if (first_line_number, minimum_width) == (self._first_line_number, self._minimum_line_number_width):
            return
        self._first_line_number = first_line_number
        self._minimum_line_number_width = minimum_width
        self.update_line_number_width(0)
        if self.line_number_area is not None:
            self.line_number_area.update()

    def line_number_width(self):
        return self.required_line_number_width(self.blockCount() - 1)

    def required_line_number_width(self, last_block_number: int) -> int:
        """返回给定末行编号所需的边栏宽度，供组合编辑器统一对齐。"""
        if not self._show_line_numbers and not self._show_breakpoint_gutter and not self.flow_folding_enabled():
            return 0
        last_line = str(self.display_line_number(max(0, last_block_number)))
        fold_width = self.fold_marker_gutter_width() if self.flow_folding_enabled() else 0
        # 流程线绘制在正文缩进空白中，行号栏只容纳断点、数字和折叠标记。
        breakpoint_width = 18 if self._show_breakpoint_gutter else 0
        number_width = self.fontMetrics().horizontalAdvance(last_line) + 6 if self._show_line_numbers else 0
        content_width = breakpoint_width + number_width + fold_width
        minimum_width = self._minimum_line_number_width if self._show_line_numbers else breakpoint_width + fold_width
        return max(minimum_width, content_width)

    def flow_guide_width(self) -> int:
        # 有无代码块都保留同一槽位，输入第一个条件时正文起点也不移动。
        return FLOW_GUIDE_GUTTER_WIDTH if self._show_flow_guides else 0

    def fold_marker_gutter_width(self) -> int:
        """行号栏右侧为折叠标记预留的点击宽度。"""
        return 16 if self._show_fold_markers and self._show_flow_guides else 0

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
        left = 18 if self._show_breakpoint_gutter else 0
        right = self.fold_marker_gutter_width() if self.flow_folding_enabled() else 6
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
        if not self._show_flow_guides:
            return
        text = self.toPlainText()
        if text != self._flow_text and self._collapsed_flow_starts:
            # 文本行发生变化后，旧行号已经不能可靠对应原折叠块；
            # 自动展开，避免折叠状态错套到另一段代码。
            self._collapsed_flow_starts.clear()
        if text == self._flow_text and self._pending_flow_text is None:
            return
        self._pending_flow_text = text
        if not immediate:
            self._flow_timer.start()
            return
        self._flow_timer.stop()
        self._apply_flow_guides()

    def _apply_flow_guides(self) -> None:
        text = self._pending_flow_text
        if text is None:
            return
        self._pending_flow_text = None
        if text == self._flow_text:
            return
        self._flow_text = text
        lines = text.split("\n")
        self._flow_layout = build_flow_guides(lines)
        self._collapsed_flow_starts.intersection_update(self._flow_layout.fold_ranges)
        self._last_flow_row = max((index for index, line in enumerate(lines) if line.strip()), default=-1)
        self._apply_flow_fold_visibility(emit_layout_change=False)
        self.update_line_number_width(0)
        if self.line_number_area is not None:
            self.line_number_area.update()
        self.flow_layout_changed.emit()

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
        hidden_rows: set[int] = set()
        for start_row in self._collapsed_flow_starts:
            end_row = self._flow_layout.fold_ranges.get(start_row, start_row)
            hidden_rows.update(range(start_row + 1, end_row + 1))
        self._hidden_flow_rows = hidden_rows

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
        self._flow_timer.stop()
        self._cursor_blink_timer.stop()
        self._pending_flow_text = None

    def update_line_number_width(self, _new_block_count):
        line_width = self.line_number_width()
        # 结构化编辑器的共享行号栏位于正文控件之外，正文内部只给流程线
        # 使用文档边距；普通源码编辑器继续把自己的行号栏计入 viewport 边距。
        external_width = 0 if self._external_line_number_area else line_width
        desired_margin = external_width
        if self.viewportMargins().left() != desired_margin:
            self.setViewportMargins(desired_margin, 0, 0, 0)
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
        super().paintEvent(event)
        painter = QPainter(self.viewport())
        painter.setClipRect(event.rect())
        if self._show_flow_guides and self._flow_layout.depth:
            self._paint_aligned_flow_text(painter, event.rect())
            self._paint_flow_guides(painter, event.rect())
        self._paint_visual_cursor(painter, event.rect())
        painter.end()

    def _paint_visual_cursor(self, painter: QPainter, rect: QRect) -> None:
        """在正文视觉坐标中绘制高对比度插入光标。"""
        if not self.hasFocus() or not self._cursor_visible:
            return
        cursor_rect = self._visual_cursor_rect()
        if cursor_rect is None or not cursor_rect.intersects(rect):
            return
        painter.save()
        pen = painter.pen()
        pen.setColor(QColor(self._cursor_color))
        pen.setWidth(self._cursor_paint_width)
        pen.setStyle(Qt.PenStyle.SolidLine)
        painter.setPen(pen)
        x = cursor_rect.left()
        painter.drawLine(x, cursor_rect.top(), x, cursor_rect.bottom())
        painter.restore()

    def _selection_format_ranges(self, block) -> list[QTextLayout.FormatRange]:
        """把编辑器选区转换为当前文本布局的局部高亮范围。"""
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return []
        start = max(cursor.selectionStart(), block.position())
        end = min(cursor.selectionEnd(), block.position() + len(block.text()))
        if end <= start:
            return []
        text_format = QTextCharFormat()
        palette = self.viewport().palette()
        text_format.setBackground(palette.highlight())
        text_format.setForeground(palette.highlightedText())
        selected = QTextLayout.FormatRange()
        selected.start = start - block.position()
        selected.length = end - start
        selected.format = text_format
        return [selected]

    def _flow_text_background(self, block, palette: QPalette) -> QColor:
        """返回擦除原始正文时需要恢复的行背景颜色。"""
        line = self.display_line_number(block.blockNumber())
        if line in self._breakpoint_lines:
            return QColor("#6b3030")
        if self._highlight_current_line and block == self.textCursor().block():
            return QColor("#2a2d2e")
        return palette.base().color()

    def _paint_aligned_flow_text(self, painter: QPainter, rect: QRect) -> None:
        """按流程布局的当前代码块列重绘文本，源码内容保持不变。"""
        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        palette = self.viewport().palette()
        while block.isValid() and top <= rect.bottom():
            height = max(0, round(self.blockBoundingRect(block).height()))
            number = block.blockNumber()
            if (height and rect.top() <= top + height and number < len(self._flow_layout.rows)
                    and block.text().strip()):
                row = self._flow_layout.rows[number]
                if row.role in {"body", "start", "branch", "tail"} and row.lane_indents:
                    text = block.text()
                    leading_len = len(text) - len(text.lstrip())
                    shift = self._aligned_body_shift(block, row)
                    if shift > 0.5:
                        text_cursor = QTextCursor(block)
                        text_cursor.setPosition(block.position() + leading_len)
                        start = self.cursorRect(text_cursor).left()
                        # 擦除原始文本及其前导空格，再在目标列重绘，避免
                        # 原位置和目标位置的字形叠加；选中行和断点行恢复其背景。
                        painter.fillRect(
                            QRect(round(start - shift), top,
                                  max(0, round(shift + self.fontMetrics().horizontalAdvance(text[leading_len:])) + 2),
                                  height),
                            self._flow_text_background(block, palette),
                        )
                        cursor = self.textCursor()
                        if (cursor.hasSelection()
                                and cursor.selectionStart() <= block.position() + len(text)
                                < cursor.selectionEnd()):
                            # 跨行选区会由 Qt 在原始行尾额外绘制换行标记；
                            # 流程正文视觉左移后，该标记留在旧坐标，看起来
                            # 像真实的尾随空格。清掉旧标记，选区正文仍由布局重绘。
                            end_cursor = QTextCursor(block)
                            end_cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                            source_end = self.cursorRect(end_cursor)
                            painter.fillRect(
                                QRect(source_end.left(), top,
                                      max(3, self.fontMetrics().horizontalAdvance(" ")), height),
                                self._flow_text_background(block, palette),
                            )
                        # 直接重绘布局，保留语法高亮颜色；选区格式随布局一起
                        # 移动，避免选中文本跳回源码缩进位置。
                        painter.setPen(palette.text().color())
                        line = block.layout().lineForTextPosition(leading_len)
                        if not line.isValid():
                            line = block.layout().lineAt(0)
                        if not line.isValid():
                            continue
                        # QTextLayout 的 draw 原点必须扣除布局中前导空白的
                        # 实际 x，而不是再次减去固定字符宽度。否则文本与
                        # 自绘光标会相差一个字符，输入看起来像插入到下一位。
                        layout_line = line
                        target_x = start - shift
                        draw_x = target_x - layout_line.cursorToX(leading_len)[0]
                        block.layout().draw(
                            painter,
                            QPointF(round(draw_x), top),
                            self._selection_format_ranges(block),
                        )
            top += height
            block = block.next()

    def paint_line_numbers(self, event):
        if self.line_number_area is None:
            return
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), self.viewport().palette().base())
        self.paint_line_numbers_at(painter, event.rect(), self.line_number_area.width())
        painter.end()

    def paint_line_numbers_at(self, painter: QPainter, clip_rect: QRect,
                              area_width: int, y_offset: int = 0) -> None:
        """在指定画布中绘制当前编辑器的可见行号区域。

        ``StructuredCodeEditor`` 使用该接口把多个正文映射到同一个行号栏，
        这里的 y 偏移是正文 viewport 在共享栏中的坐标。
        """
        area_width = max(0, int(area_width))
        if area_width <= 0:
            return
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
                painter.fillRect(
                    QRect(0, content_top, area_width, content_bottom - content_top),
                    QColor("#252526"),
                )
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top()) + y_offset
        bottom = top + round(self.blockBoundingRect(block).height())
        while block.isValid() and top <= clip_rect.bottom():
            if block.isVisible() and bottom >= clip_rect.top():
                if (self._show_breakpoint_gutter
                        and self.display_line_number(block_number) in self._breakpoint_lines):
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(5, top + 4, 10, 10)
                if self._show_line_numbers:
                    painter.setPen(QColor("#858585"))
                    text_left, text_width = self.line_number_text_geometry_for_width(area_width)
                    painter.drawText(
                        text_left,
                        top,
                        text_width,
                        self.fontMetrics().height(),
                        Qt.AlignmentFlag.AlignRight,
                        str(self.display_line_number(block_number)),
                    )
                if self._show_fold_markers and block_number in self._flow_layout.fold_ranges:
                    self._paint_fold_marker(
                        painter,
                        area_width - 4,
                        top + self.fontMetrics().height() // 2,
                        block_number in self._collapsed_flow_starts,
                    )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1
        painter.restore()

    def _paint_flow_guides(self, painter: QPainter, rect: QRect, area_width: int | None = None) -> None:
        """在正文缩进空白中绘制块边界和分支短连接。"""
        if not self._show_flow_guides or not self._flow_layout.depth:
            return
        painter.save()
        block = self.firstVisibleBlock()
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
        # 使用浮点字宽，避免逐字符取整的误差随嵌套层级累积到正文中。
        space_width = QFontMetricsF(self.font()).horizontalAdvance(" ")
        # 取当前文档行首的实际屏幕位置，兼容编辑器内边距和水平滚动。
        first_cursor = QTextCursor(self.document().firstBlock())
        text_origin = self.cursorRect(first_cursor).left()

        def lane_x(level: int, indent_map: dict[int, int]) -> int:
            """把流程轨道对齐到对应源码缩进的左侧。"""
            indent = indent_map.get(level, level * 4)
            return round(text_origin + visual_indent_columns(indent) * space_width - _FLOW_LANE_OFFSET)

        def draw_connector(x: int, y: int, *, arrow: bool) -> None:
            """绘制流程轨道到代码方向的短连接，可选右向箭头。"""
            # 箭头与文字固定留白，横线长度不随层级增加。
            tip = x + _FLOW_CONNECTOR_LENGTH
            painter.drawLine(x, y, tip, y)
            if arrow and self._flow_show_arrows:
                painter.drawLine(tip - 3, y - 3, tip, y)
                painter.drawLine(tip - 3, y + 3, tip, y)

        while block.isValid() and top <= rect.bottom():
            # 隐藏块的布局高度为零，不能人为加一，否则折叠后的后续
            # 流程线会逐行向下漂移。
            height = max(0, round(self.blockBoundingRect(block).height()))
            bottom = top + height
            number = block.blockNumber()
            if (bottom >= rect.top() and number <= self._last_flow_row
                    and block.isVisible() and number < len(self._flow_layout.rows)):
                row = self._flow_layout.rows[number]
                middle = top + self.fontMetrics().height() // 2
                ends = set(row.ends)
                collapsed = number in self._collapsed_flow_starts
                if collapsed:
                    # 父块若也在隐藏区域结束，收口随最后一个可见头部上移。
                    end_row = self._flow_layout.fold_ranges[number]
                    ends.update(self._flow_layout.rows[end_row].ends)
                indent_map = dict(row.lane_indents)
                painter.save()
                text = block.text()
                if text.strip():
                    # 草稿尾部或正文的缩进可能尚未对齐，只裁剪装饰线，不移动文字。
                    text_cursor = QTextCursor(block)
                    text_cursor.setPosition(block.position() + len(text) - len(text.lstrip()))
                    # 流程线裁剪仍以源码首字符为边界；文字视觉左移只
                    # 影响正文重绘，不能缩短轨道的可绘制区域。
                    right = self.cursorRect(text_cursor).left() - _FLOW_TEXT_GAP
                    painter.setClipRect(QRect(0, top, max(0, right + 1), height),
                                        Qt.ClipOperation.IntersectClip)
                for level in set(row.active_lanes) | ends:
                    if collapsed and level == row.lane:
                        continue
                    x = lane_x(level, indent_map)
                    start_y = middle if row.role == "start" and level == row.lane else top
                    end_y = middle if level in ends else bottom
                    painter.drawLine(x, start_y, x, end_y)
                    if row.role == "start" and level == row.lane:
                        # 流程头从竖线向源码方向引出短横线，标明入口方向。
                        draw_connector(x, middle, arrow=False)
                    elif level in ends or (row.role == "branch" and level == row.lane):
                        # Qt 端点也会计入像素，短连接末端补右向箭头，
                        # 让分支和流程尾部具备明确的执行方向。
                        draw_connector(x, middle, arrow=True)
                painter.restore()
            top = bottom
            block = block.next()
        painter.restore()

    @staticmethod
    def _paint_fold_marker(painter: QPainter, right: int, middle: int, collapsed: bool) -> None:
        """在行号栏右侧绘制展开或折叠标记。"""
        painter.save()
        # 使用线框箭头，和常见 IDE 的折叠标记保持一致；填充三角形容易
        # 与行号及流程线混在一起，折叠状态也不够直观。
        pen = painter.pen()
        pen.setColor(QColor("#8c8c8c"))
        pen.setWidth(1)
        pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if collapsed:
            painter.drawLine(right - 7, middle - 4, right - 3, middle)
            painter.drawLine(right - 3, middle, right - 7, middle + 4)
        else:
            painter.drawLine(right - 8, middle - 2, right - 4, middle + 2)
            painter.drawLine(right - 4, middle + 2, right, middle - 2)
        painter.restore()

    def block_number_at_y(self, y: float) -> int:
        """返回流程区域纵坐标对应的可见文本块编号。"""
        block = self.firstVisibleBlock()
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
        self._breakpoint_lines = {int(line) for line in lines if int(line) > 0}
        if self.line_number_area is not None:
            self.line_number_area.update()
        self._refresh_extra_selections()

    def highlight_current_line(self):
        self._refresh_extra_selections()

    def _refresh_extra_selections(self, include_current: bool = True) -> None:
        selections = []
        if include_current and self._highlight_current_line:
            selection = QTextEdit.ExtraSelection()
            selection.format.setBackground(QColor("#2a2d2e"))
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
        pos = cursor.positionInBlock()
        match = None
        for candidate in re.finditer(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*", text):
            if candidate.start() <= pos <= candidate.end():
                match = candidate
                break
        if match is None:
            return "", cursor.position()
        word = match.group(0)
        start = cursor.block().position() + match.start()
        return word, start

    def _update_completion(self, force: bool = False) -> None:
        """根据当前光标位置的单词更新补全弹出。"""
        # ``textChanged`` also fires while a document is loaded or refreshed.
        # Never open a popup for those programmatic changes; completion is an
        # interactive editor affordance and should start with user input (or
        # an explicit Ctrl+Space request).
        if not force and (not self._auto_completion or not self._completion_input):
            self._completer.popup().hide()
            return
        word, _ = self._word_under_cursor()
        if not force and len(word) < self._completion_min_chars:
            self._completer.popup().hide()
            return
        if not word and not force:
            self._completer.popup().hide()
            return
        self._completer.setCompletionPrefix(word)
        visible_count = self._completer.proxy_model.rowCount()
        if visible_count == 0 and not force:
            self._completer.popup().hide()
            return
        popup = self._completer.popup()
        if visible_count:
            popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        rect = self.cursorRect()
        rect.setWidth(popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width())
        self._completer.complete(rect)

    def _insert_completion(self, text: str) -> None:
        """将选中的补全文本插入到光标位置，替换原有单词。"""
        if not text:
            return
        self._prepare_cursor_for_edit()
        cursor = self.textCursor()
        word, start = self._word_under_cursor()
        if word:
            cursor.setPosition(start)
            cursor.movePosition(QTextCursor.MoveOperation.Right,
                                QTextCursor.MoveMode.KeepAnchor, len(word))
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            cursor.insertText(text)
            cursor.endEditBlock()
        else:
            cursor.insertText(text)
        self.setTextCursor(cursor)
        self._insert_flow_pair(text)
        self._post_edit_cursor_sync()

    def _insert_flow_pair(self, text: str) -> None:
        """Insert a matching flow tail and leave the cursor in its body.

        Pair insertion only applies when the completion produced a standalone
        flow head at the end of the current line.  This avoids modifying lines
        where the user is completing a call that already has arguments or
        editing an existing block.
        """
        tail = _FLOW_PAIR_TAILS.get(text)
        if tail is None:
            return
        cursor = self.textCursor()
        block = cursor.block()
        line = block.text()
        position = cursor.positionInBlock()
        if line[position:].strip():
            return
        match = re.match(r"^(\s*)\.?([^\s（(]+)", line)
        if match is None or match.group(2) != text:
            return
        next_block = block.next()
        if next_block.isValid() and next_block.text().strip().lstrip(".").startswith(tail):
            return
        indent = match.group(1)
        body_indent = indent + "    "
        # 条件判断的尾部可以由缩进自动确定，因此补全时只创建正文行，
        # 不再强制插入“结束如果”。其他循环/判断流程仍保留成对尾部。
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.beginEditBlock()
        head_suffix = "（）"
        tail_suffix = tail + "（）"
        cursor.insertText(head_suffix + "\n" + body_indent + "\n" + indent + tail_suffix)
        cursor.endEditBlock()
        cursor.setPosition(block.position() + len(line) + len(head_suffix) + 1 + len(body_indent))
        self.setTextCursor(cursor)

    def _insert_completion_item(self, index) -> None:
        if not index.isValid():
            return
        # activated 传入的是代理模型索引；UserRole 中保存真正插入的命令名。
        value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
        if not value:
            source_index = self._completer.proxy_model.mapToSource(index)
            value = source_index.data(Qt.ItemDataRole.UserRole) or source_index.data(Qt.ItemDataRole.DisplayRole)
        self._insert_completion(str(value))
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
        """编辑时读取最新块信息，不让延迟绘制缓存影响快速连续输入。"""
        if self._show_flow_guides:
            self._refresh_flow_guides(immediate=True)
            layout = self._flow_layout
        else:
            # 不显示连接线的编辑器仍保留流程命令的自动缩进能力。
            layout = build_flow_guides(self.toPlainText().split("\n"))
        return layout.rows[block_number] if block_number < len(layout.rows) else FlowGuideRow()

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
        leading = first.text()[:len(first.text()) - len(first.text().lstrip())]
        protected = 0
        columns = 0
        for char in leading:
            if columns >= minimum:
                break
            columns += 4 - columns % 4 if char == "\t" else 1
            protected += 1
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
        # 外层缩进，避免 ``    结束如果`` 回车后仍残留在内层轨道。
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
        if event.matches(QKeySequence.StandardKey.Undo) and self.delegate_history:
            self.history_requested.emit(False)
            return
        if event.matches(QKeySequence.StandardKey.Redo) and self.delegate_history:
            self.history_requested.emit(True)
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
        """Treat paste as user input while keeping programmatic loads silent."""
        if not source.hasText():
            super().insertFromMimeData(source)
            return
        self._prepare_cursor_for_edit()
        before_start, before_end = self._cursor_row_span()
        cursor = self.textCursor()
        start_block = self.document().findBlock(cursor.selectionStart())
        paste_text = self._normalize_paste_text(source.text(), start_block, cursor.selectionStart())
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

    def _normalize_paste_text(self, text: str, block, position: int) -> str:
        """清理粘贴文本的公共缩进和行尾空白。

        粘贴到当前行缩进末端时，首行前导空格是来源格式而非新的代码
        缩进；后续行保留相对层级，最终由流程块的最小缩进统一承接。
        """
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.split("\n")
        nonblank = [line for line in lines if line.strip()]
        if not nonblank:
            return normalized
        common_indent = min(len(line) - len(line.lstrip()) for line in nonblank)
        leading = len(block.text()) - len(block.text().lstrip()) if block.isValid() else 0
        target_indent = len(block.text()[:leading].expandtabs(4)) if block.isValid() else 0
        for index, line in enumerate(lines):
            line = line.rstrip()
            if not line:
                # 多行粘贴中的空行仍是当前正文的缩进占位符。
                lines[index] = "" if index == 0 else " " * target_indent
                continue
            relative = line[common_indent:] if len(line) >= common_indent else line.lstrip()
            if index == 0:
                lines[index] = relative
            else:
                # 后续行落在新建正文行，继承目标行已有缩进并保留来源
                # 文本相对于公共缩进的层级。
                lines[index] = " " * target_indent + relative
        return "\n".join(lines)

    def focusOutEvent(self, event):
        # A popup must never survive a page switch or project load.  Hiding it
        # here also prevents a stale completion from accepting into a new tab.
        self._completion_input = False
        self._completer.popup().hide()
        if not self.isReadOnly():
            row = self.textCursor().blockNumber()
            self._trim_line_ends(row, row)
        super().focusOutEvent(event)
        self._cursor_blink_timer.stop()
        self._cursor_visible = False
