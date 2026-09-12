from __future__ import annotations

import re

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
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
    QKeySequence,
    QPainter,
    QStandardItem,
    QStandardItemModel,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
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

from modules.code_formatter import format_code
from modules.pinyin import pinyin_initials, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.flow_guides import FlowGuideLayout, build_flow_guides
from ui.icons import SolutionIcons
from ui.inline_parameters import ParameterInvocation, collect_parameter_invocations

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


class CodeHighlighter(QSyntaxHighlighter):
    """SuLang/C++ 源码高亮器，符号来自 IDE 统一注册表。"""

    def __init__(self, document, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(document)
        # 即使编辑器由独立面板直接创建，也必须具备系统语法高亮；主窗口
        # 传入的注册表会额外包含支持库符号。
        self.syntax_registry = syntax_registry or build_syntax_registry()
        self.keyword_format = QTextCharFormat()
        self.keyword_format.setForeground(QColor("#c586c0"))
        self.keyword_format.setFontWeight(QFont.Weight.Bold)
        self.type_format = QTextCharFormat()
        self.type_format.setForeground(QColor("#4ec9b0"))
        self.comment_format = QTextCharFormat()
        self.comment_format.setForeground(QColor("#6a9955"))
        self.string_format = QTextCharFormat()
        self.string_format.setForeground(QColor("#ce9178"))
        self.number_format = QTextCharFormat()
        self.number_format.setForeground(QColor("#b5cea8"))
        self.system_format = QTextCharFormat()
        self.system_format.setForeground(QColor("#dcdcaa"))
        self.function_format = QTextCharFormat()
        self.function_format.setForeground(QColor("#4fc1ff"))
        self.library_type_format = QTextCharFormat()
        self.library_type_format.setForeground(QColor("#4ec9b0"))
        self.constant_format = QTextCharFormat()
        self.constant_format.setForeground(QColor("#d7ba7d"))
        self._patterns: list[tuple[QRegularExpression, dict[str, QTextCharFormat]]] = []
        self._number_pattern = QRegularExpression(r"\b\d+(?:\.\d+)?\b")
        self._rebuild_patterns()

    def _rebuild_patterns(self) -> None:
        """缓存每类语法的合并正则，避免每个代码行重复编译正则。"""
        categories = (
            (KEYWORDS, self.keyword_format),
            (self.syntax_registry.names("system_command"), self.system_format),
            (self.syntax_registry.names("builtin_type"), self.type_format),
            (self.syntax_registry.names("library_function"), self.function_format),
            (self.syntax_registry.names("library_type"), self.library_type_format),
            (self.syntax_registry.names("library_constant"), self.constant_format),
        )
        self._patterns.clear()
        for names, text_format in categories:
            unique_names = sorted({str(name) for name in names if name}, key=len, reverse=True)
            if not unique_names:
                continue
            expression = QRegularExpression(
                rf"(?<![A-Za-z0-9_])({'|'.join(re.escape(name) for name in unique_names)})(?![A-Za-z0-9_])"
            )
            self._patterns.append((expression, {name: text_format for name in unique_names}))

    def set_syntax_registry(self, registry: SyntaxRegistry | None) -> None:
        registry = registry or build_syntax_registry()
        if registry is self.syntax_registry:
            return
        self.syntax_registry = registry
        self._rebuild_patterns()
        self.rehighlight()

    def highlightBlock(self, text: str):
        for expression, formats in self._patterns:
            match = expression.match(text)
            while match.hasMatch():
                name = match.captured(1)
                self.setFormat(match.capturedStart(1), match.capturedLength(1), formats[name])
                match = expression.match(text, match.capturedEnd())
        comment_index = text.find("//")
        if comment_index >= 0:
            self.setFormat(comment_index, len(text) - comment_index, self.comment_format)
        for delimiter in ('"', "“"):
            start = text.find(delimiter)
            if start >= 0:
                closing = '"' if delimiter == '"' else "”"
                end = text.find(closing, start + 1)
                if end > start:
                    self.setFormat(start, end - start + 1, self.string_format)
        match = self._number_pattern.match(text)
        while match.hasMatch():
            self.setFormat(match.capturedStart(), match.capturedLength(), self.number_format)
            match = self._number_pattern.match(text, match.capturedEnd())


class _CompletionPopup(QListView):
    """补全弹窗视图，确保确认键和鼠标点击不会被 Qt 默认视图吞掉。"""

    def __init__(self, completer, parent=None):
        super().__init__(parent)
        self.completer = completer
        self.setMouseTracking(True)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Space):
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
        if (event.type() == QEvent.Type.KeyPress and self.popup().isVisible()
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Space)):
            self.accept_current_completion()
            return True
        if (watched is self.popup() and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton):
            index = self.popup().indexAt(event.position().toPoint())
            if index.isValid():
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
        query = getattr(self, "query", "")
        if not query:
            return True
        keys = item.data(Qt.ItemDataRole.UserRole + 2) or ()
        return any(query in str(key).casefold() for key in keys)

    def lessThan(self, left, right):
        query = getattr(self, "query", "")
        def score(index):
            item = self.sourceModel().itemFromIndex(index)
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
            marker_start = self.width() - self.editor.fold_marker_gutter_width()
            if self.editor.flow_folding_enabled() and event.position().x() >= marker_start:
                self.editor.toggle_flow_fold(block_number)
                event.accept()
                return
            self.editor.breakpoint_requested.emit(self.editor.block_at_y(event.position().y()))
        super().mousePressEvent(event)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class FlowGuideArea(QWidget):
    """独立流程线绘制区域，不接收行号与折叠操作。"""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # 覆盖层只绘制流程线，不能用背景色覆盖下方普通代码的视觉区域。
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def paintEvent(self, event):
        painter = QPainter(self)
        # 流程栏独立占用固定宽度，先填充编辑器底色，避免出现白色空栏。
        painter.fillRect(event.rect(), self.editor.viewport().palette().base())
        self.editor._paint_flow_guides(painter, event.rect())


class ParameterMarkerArea(QWidget):
    """代码行左侧的参数展开标记栏。"""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row = self.editor.block_number_at_y(event.position().y())
            if self.editor.toggle_parameter_panel(row):
                event.accept()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = painter.pen()
        pen.setColor(QColor("#8c8c8c"))
        pen.setWidth(1)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        block = self.editor.firstVisibleBlock()
        top = round(self.editor.blockBoundingGeometry(block).translated(self.editor.contentOffset()).top())
        while block.isValid() and top <= event.rect().bottom():
            height = max(0, round(self.editor.blockBoundingRect(block).height()))
            bottom = top + height
            row = block.blockNumber()
            if block.isVisible() and row in self.editor._parameter_invocations and bottom >= event.rect().top():
                middle = top + self.editor.fontMetrics().height() // 2
                right = self.width() - 4
                if row == self.editor._parameter_panel_row:
                    painter.drawLine(right - 7, middle - 2, right - 3, middle + 2)
                    painter.drawLine(right - 3, middle + 2, right + 1, middle - 2)
                else:
                    painter.drawLine(right - 7, middle - 3, right - 3, middle)
                    painter.drawLine(right - 3, middle, right - 7, middle + 3)
            top = bottom
            block = block.next()


class CodeEditor(QPlainTextEdit):
    history_requested = Signal(bool)
    breakpoint_requested = Signal(int)
    flow_layout_changed = Signal()

    def __init__(self, syntax_registry: SyntaxRegistry | None = None, *, show_flow_guides: bool = False,
                 parent=None):
        super().__init__(parent)
        self._show_flow_guides = bool(show_flow_guides)
        self.delegate_history = False
        self._first_line_number = 1
        self._minimum_line_number_width = 36
        self._breakpoint_lines: set[int] = set()
        self._flow_layout = FlowGuideLayout()
        self._flow_text = ""
        self._last_flow_row = -1
        self._collapsed_flow_starts: set[int] = set()
        self._hidden_flow_rows: set[int] = set()
        self._parameter_invocations: dict[int, ParameterInvocation] = {}
        self._parameter_panel_row = -1
        self._pending_flow_text: str | None = None
        self._flow_timer = QTimer(self)
        self._flow_timer.setSingleShot(True)
        self._flow_timer.setInterval(45)
        self._flow_timer.timeout.connect(self._apply_flow_guides)
        self.line_number_area = LineNumberArea(self)
        self.flow_guide_area = FlowGuideArea(self)
        self.parameter_marker_area = ParameterMarkerArea(self)
        # 流程线使用独立控件叠加在行号与正文之间，不扩大行号绘制区域，
        # 也不改变正文文本的布局位置。
        self.flow_guide_area.setVisible(self._show_flow_guides)
        self.parameter_marker_area.setVisible(False)
        self.setObjectName("CodeEditor")
        self.setFont(QFont("Consolas", 10))
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setPlaceholderText("在此输入 SuLang / C++ 风格源码…")
        self.highlighter = CodeHighlighter(self.document(), syntax_registry)
        self.blockCountChanged.connect(self.update_line_number_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)
        self.update_line_number_width(0)
        self.highlight_current_line()
        self._completer = SmartCompleter(self)
        self._completer.setWidget(self)
        self._completer.activated[QModelIndex].connect(self._insert_completion_item)
        self._completion_model = self._completer.source_model
        self._completion_input = False
        self.textChanged.connect(self._refresh_flow_guides)
        self.textChanged.connect(self._update_completion)

    def set_syntax_registry(self, registry: SyntaxRegistry | None) -> None:
        self.highlighter.set_syntax_registry(registry)

    @property
    def syntax_registry(self) -> SyntaxRegistry:
        return self.highlighter.syntax_registry

    def setPlainText(self, text: str) -> None:
        """批量载入文本后立即刷新流程布局，保持程序化载入的同步语义。"""
        self._collapsed_flow_starts.clear()
        self._hidden_flow_rows.clear()
        self._parameter_panel_row = -1
        super().setPlainText(text)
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
        self.line_number_area.update()

    def line_number_width(self):
        last_line = str(self.display_line_number(self.blockCount() - 1))
        fold_width = self.fold_marker_gutter_width() if self.flow_folding_enabled() else 0
        content_width = 24 + self.fontMetrics().horizontalAdvance(last_line) + fold_width
        return max(self._minimum_line_number_width, content_width)

    def flow_guide_width(self) -> int:
        if not self._show_flow_guides:
            return 0
        if not self._flow_layout.depth:
            return self.parameter_marker_gutter_width() if self._parameter_invocations else 0
        # 预留固定流程栏，嵌套层级只压缩在线栏内部，避免正文随层级向右漂移。
        return FLOW_GUIDE_GUTTER_WIDTH

    @staticmethod
    def fold_marker_gutter_width() -> int:
        """行号栏右侧为折叠标记预留的点击宽度。"""
        return 16

    @staticmethod
    def flow_guide_gutter_width() -> int:
        """返回表格代码编辑器固定流程栏宽度。"""
        return FLOW_GUIDE_GUTTER_WIDTH

    def flow_folding_enabled(self) -> bool:
        """返回当前编辑器是否启用了流程折叠栏。"""
        return self._show_flow_guides

    @staticmethod
    def parameter_marker_gutter_width() -> int:
        """返回参数展开标记栏宽度。"""
        return 18

    def line_number_text_geometry(self) -> tuple[int, int]:
        """返回行号数字区域，避开断点圆点和折叠标记。"""
        left = 18
        right = self.fold_marker_gutter_width() if self.flow_folding_enabled() else 6
        width = max(1, self.line_number_area.width() - right - left)
        return left, width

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
        self._parameter_invocations = collect_parameter_invocations(lines)
        self._collapsed_flow_starts.intersection_update(self._flow_layout.fold_ranges)
        self._last_flow_row = max((index for index, line in enumerate(lines) if line.strip()), default=-1)
        self._apply_flow_fold_visibility(emit_layout_change=False)
        self.update_line_number_width(0)
        self.line_number_area.update()
        if self.flow_guide_area.isVisible():
            # 流程深度可能缩短，必须主动重绘覆盖层，避免旧竖线残留到
            # 后续普通代码行。
            self.flow_guide_area.update()
        if self.parameter_marker_area.isVisible():
            self.parameter_marker_area.update()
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
        self.line_number_area.update()
        if self.flow_guide_area.isVisible():
            self.flow_guide_area.update()
        if self.parameter_marker_area.isVisible():
            self.parameter_marker_area.update()
        if emit_layout_change:
            self.flow_layout_changed.emit()

    def visible_block_count(self) -> int:
        """返回折叠后实际显示的文本行数。"""
        return max(1, self.blockCount() - len(self._hidden_flow_rows))

    def stop_deferred_updates(self) -> None:
        """停止编辑器销毁前的延迟布局任务。"""
        self._flow_timer.stop()
        self._pending_flow_text = None

    def toggle_parameter_panel(self, _row: int) -> bool:
        """基础编辑器不提供参数面板，由表格正文编辑器实现。"""
        return False

    def update_line_number_width(self, _new_block_count):
        line_width = self.line_number_width()
        viewport_width = line_width + self.flow_guide_width()
        if self.viewportMargins().left() != viewport_width:
            self.setViewportMargins(viewport_width, 0, 0, 0)
        self._position_gutters()

    def _position_gutters(self):
        content_rect = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(content_rect.left(), content_rect.top(), self.line_number_width(), content_rect.height())
        )
        guide_width = self.flow_guide_width()
        if guide_width:
            # 流程栏使用固定宽度，嵌套层级在线栏内部压缩绘制。
            self.flow_guide_area.setGeometry(
                QRect(content_rect.left() + self.line_number_width(), content_rect.top(),
                      guide_width, content_rect.height())
            )
            self.flow_guide_area.show()
        else:
            self.flow_guide_area.setGeometry(QRect())
            self.flow_guide_area.hide()
        marker_width = self.parameter_marker_gutter_width() if self._parameter_invocations else 0
        if marker_width:
            self.parameter_marker_area.setGeometry(
                QRect(content_rect.left() + self.line_number_width(), content_rect.top(),
                      marker_width, content_rect.height())
            )
            self.parameter_marker_area.show()
        else:
            self.parameter_marker_area.setGeometry(QRect())
            self.parameter_marker_area.hide()

    def update_line_number_area(self, rect, dy):
        # Qt 退出阶段偶尔会在信号参数已经失效时再次触发 updateRequest；
        # 行号栏不应阻止编辑器正常销毁。
        if not isinstance(rect, QRect):
            return
        if dy:
            self.line_number_area.scroll(0, dy)
            if self.flow_guide_area.isVisible():
                self.flow_guide_area.scroll(0, dy)
            if self.parameter_marker_area.isVisible():
                self.parameter_marker_area.scroll(0, dy)
        else:
            self.line_number_area.update(0, rect.y(), self.line_number_area.width(), rect.height())
            if self.flow_guide_area.isVisible():
                self.flow_guide_area.update(0, rect.y(), self.flow_guide_area.width(), rect.height())
            if self.parameter_marker_area.isVisible():
                self.parameter_marker_area.update(0, rect.y(), self.parameter_marker_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self.update_line_number_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._position_gutters()

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor("#252526"))
        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                if self.display_line_number(block_number) in self._breakpoint_lines:
                    painter.setBrush(QColor("#e51400"))
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.drawEllipse(5, top + 4, 10, 10)
                painter.setPen(QColor("#858585"))
                text_left, text_width = self.line_number_text_geometry()
                painter.drawText(
                    text_left,
                    top,
                    text_width,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(self.display_line_number(block_number)),
                )
                if block_number in self._flow_layout.fold_ranges:
                    self._paint_fold_marker(
                        painter,
                        self.line_number_area.width() - 4,
                        top + self.fontMetrics().height() // 2,
                        block_number in self._collapsed_flow_starts,
                    )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_number += 1

    def _paint_flow_guides(self, painter: QPainter, rect: QRect, area_width: int | None = None) -> None:
        """只绘制可见代码块的缓存行，滚动期间不重新解析源码。"""
        if not self._show_flow_guides:
            return
        guide_width = self.flow_guide_width()
        if guide_width <= 0:
            return
        guide_left = 0
        guide_right = guide_width - 3
        painter.save()
        block = self.firstVisibleBlock()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        pen = painter.pen()
        dark = self.viewport().palette().base().color().lightness() < 128
        pen.setColor(QColor("#ffb000" if dark else "#c77a00"))
        # 流程栏使用固定宽度的细线，保持截图中的括号式连接路径。
        pen.setWidth(1)
        pen.setStyle(Qt.PenStyle.SolidLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        step = max(6, min(12, (guide_width - 12) // max(self._flow_layout.depth, 1)))
        base_x = guide_left + 6

        def lane_x(level: int) -> int:
            """返回固定流程栏内指定嵌套层级的绘制位置。"""
            return base_x + level * step

        def arrow(x, y, right=False):
            painter.save()
            arrow_pen = painter.pen()
            arrow_pen.setColor(pen.color())
            arrow_pen.setStyle(Qt.PenStyle.SolidLine)
            arrow_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(arrow_pen)
            if right:
                painter.drawLine(x - 3, y - 3, x, y)
                painter.drawLine(x - 3, y + 3, x, y)
            else:
                painter.drawLine(x - 3, y - 3, x, y)
                painter.drawLine(x + 3, y - 3, x, y)
            painter.restore()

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
                for level in range(row.depth):
                    x = lane_x(level)
                    endpoint = middle if row.role == "tail" and level == row.lane else bottom
                    painter.drawLine(x, top, x, endpoint)
                if row.role == "start":
                    x = lane_x(row.lane)
                    painter.drawLine(x, middle, guide_right, middle)
                    painter.drawLine(x, middle, x, bottom)
                elif row.role in {"branch", "tail"}:
                    # 分支和尾部使用横向短线收口，形成清晰的路径箭头。
                    x = lane_x(row.lane)
                    painter.drawLine(x, middle, guide_right, middle)
                    arrow(guide_right, middle, right=True)
                for lane in row.ends:
                    if not (row.role == "tail" and lane == row.lane):
                        x = lane_x(lane)
                        painter.drawLine(x, middle, guide_right, middle)
                        arrow(guide_right, middle, right=True)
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
        self.line_number_area.update()
        self._refresh_extra_selections()

    def highlight_current_line(self):
        self._refresh_extra_selections()

    def _refresh_extra_selections(self, include_current: bool = True) -> None:
        selections = []
        if include_current:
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
        if not force and not self._completion_input:
            self._completer.popup().hide()
            return
        word, _ = self._word_under_cursor()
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
        # Insert an empty, indented body line and the matching tail.  The
        # cursor remains on that body line so typing can continue naturally.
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
        value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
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

    def keyPressEvent(self, event):
        popup = self._completer.popup()
        if popup.isVisible():
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Space):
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
        if event.key() == Qt.Key.Key_Tab and not popup.isVisible():
            self._completion_input = True
            try:
                self.insertPlainText("    ")
            finally:
                self._completion_input = False
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not popup.isVisible():
            cursor = self.textCursor()
            current_line = cursor.block().text()
            indent = current_line[: len(current_line) - len(current_line.lstrip())]
            command = re.match(r"^\s*\.?([^\s（(]+)", current_line)
            command_name = command.group(1) if command else ""
            if command_name in _FLOW_HEADS:
                indent += "    "
            elif command_name in _FLOW_TAILS:
                indent = indent[4:] if indent.endswith("    ") else indent
            self._completion_input = True
            try:
                super().keyPressEvent(event)
                self.insertPlainText(indent)
            finally:
                self._completion_input = False
            return
        if event.key() == Qt.Key.Key_Space and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._update_completion(force=True)
            return
        self._completion_input = True
        try:
            super().keyPressEvent(event)
        finally:
            self._completion_input = False

    def insertFromMimeData(self, source) -> None:
        """Treat paste as user input while keeping programmatic loads silent."""
        self._completion_input = True
        try:
            super().insertFromMimeData(source)
        finally:
            self._completion_input = False

    def focusOutEvent(self, event):
        # A popup must never survive a page switch or project load.  Hiding it
        # here also prevents a stale completion from accepting into a new tab.
        self._completion_input = False
        self._completer.popup().hide()
        super().focusOutEvent(event)

