"""源码和表格编辑器共享的智能补全视图、过滤与插入逻辑。"""

from __future__ import annotations

import re
from typing import TypedDict

from PySide6.QtCore import QEvent, QModelIndex, QRect, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QCompleter, QLineEdit, QListView, QStyle, QStyledItemDelegate

from modules.pinyin import pinyin_initials, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.icons import SolutionIcons


class _CompletionGroup(TypedDict):
    name: str
    insert_text: str
    display: str
    category: str
    description: str
    search_keys: set[str]
    parent: str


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
        """在按下阶段提交候选，避免 Qt 默认过滤器先隐藏弹窗。"""
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self.completer._accept_index(index)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        # 按下阶段已经提交候选；释放阶段只收起弹窗，防止同一次点击重复插入。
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
        # 安装在 QCompleter 自带过滤器之后，优先处理鼠标按下事件。
        self.popup().installEventFilter(self)
        self.popup().setUniformItemSizes(False)
        self.popup().setItemDelegate(_CompletionDelegate(self.popup()))

    def popup(self) -> QListView:
        """返回已初始化的候选视图。"""
        popup = super().popup()
        if popup is None:
            raise RuntimeError("候选视图尚未初始化")
        return popup

    def setWidget(self, widget):
        super().setWidget(widget)
        self._configure_popup()
        self.popup().installEventFilter(self)
        if widget is not None:
            widget.installEventFilter(self)

    def _configure_popup(self) -> None:
        """统一设置补全弹窗的视图、委托和配色。"""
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
        if (
            watched is self.popup()
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
        ):
            self.popup().hide()
            widget = self.widget()
            if widget is not None:
                widget.insertPlainText(event.text() or " ")
            return True
        if (
            event.type() == QEvent.Type.KeyPress
            and self.popup().isVisible()
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab)
        ):
            self.accept_current_completion()
            return True
        if (
            watched is self.popup()
            and event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
        ):
            index = self.popup().indexAt(event.position().toPoint())
            if index.isValid():
                self.popup().setCurrentIndex(index)
                self._accept_index(index)
                event.accept()
                return True
        if event.type() == QEvent.Type.MouseButtonRelease and watched is self.popup():
            self.popup().hide()
            return True
        return super().eventFilter(watched, event)

    def _accept_index(self, index: QModelIndex) -> None:
        if not index.isValid() or self._accepting_completion:
            return
        # 某些 Qt 样式会派发两次同一候选；一个事件循环内只接受一次。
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
        """提交当前候选，兼容 popup 获取焦点后的回车事件。"""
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
        dynamic_sort = self.proxy_model.dynamicSortFilter()
        self.proxy_model.setDynamicSortFilter(False)
        self.source_model.blockSignals(True)
        self.source_model.clear()
        grouped: dict[tuple[str, str, str], _CompletionGroup] = {}
        for entry in entries:
            if len(entry) >= 8:
                name, primary_name, category, description, search_keys, _primary, parent, insert_text = entry[:8]
                display = primary_name or name
            elif len(entry) >= 7:
                name, primary_name, category, description, search_keys, _primary, parent = entry[:7]
                display = primary_name or name
                insert_text = display
            elif len(entry) >= 5:
                name, display, category, description, search_keys = entry[:5]
                parent = category
                insert_text = display or name
            else:
                name, display, category, description = entry[:4]
                search_keys = (str(name).casefold(),)
                parent = category
                insert_text = display or name
            if not name:
                continue
            key = (str(display or name), str(category), str(parent))
            current = grouped.setdefault(
                key,
                {
                    "name": str(display or name),
                    "insert_text": str(insert_text or display or name),
                    "display": str(display or name),
                    "category": str(category),
                    "description": str(description or ""),
                    "search_keys": set(),
                    "parent": str(parent),
                },
            )
            current["search_keys"].update(str(value).casefold() for value in (search_keys or ()) if value)
            current["search_keys"].add(str(name).casefold())
            if description and not current["description"]:
                current["description"] = str(description)

        try:
            icon_factory = SolutionIcons()
            icon_names = {
                "系统语法": "syntax_command",
                "内置类型": "type_definition",
                "数据类型": "type_definition",
                "支持库函数": "library_function",
                "支持库类型": "type_definition",
                "支持库常量": "library_constant",
                "项目符号": "code_file",
                "程序集": "assembly",
                "函数": "subroutine",
                "类型": "type_definition",
                "参数": "parameter",
                "局部变量": "variable",
                "全局变量": "global_variable",
                "成员变量": "type_member",
            }
            for current in grouped.values():
                category = str(current["category"])
                display = str(current["display"])
                name = str(current["insert_text"])
                search_keys = tuple(sorted(current["search_keys"]))
                item = QStandardItem(icon_factory.icon(icon_names.get(category, "syntax_command")), display)
                item.setData(name, Qt.ItemDataRole.UserRole)
                item.setData(category, Qt.ItemDataRole.UserRole + 1)
                item.setData(str(current["parent"]), Qt.ItemDataRole.UserRole + 5)
                item.setData(str(current["description"]), Qt.ItemDataRole.ToolTipRole)
                item.setData(search_keys, Qt.ItemDataRole.UserRole + 2)
                item.setData(True, Qt.ItemDataRole.UserRole + 3)
                # 排序会多次比较同一候选，提前缓存拼音结果。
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
            self.proxy_model.invalidate()
            self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)
        super().setCompletionPrefix("")
        if self.proxy_model.rowCount():
            self.setCurrentRow(0)
            self.popup().setCurrentIndex(self.proxy_model.index(0, 0))


class _CompletionProxyModel(QSortFilterProxyModel):
    def filterAcceptsRow(self, source_row, source_parent):
        item = self.sourceModel().item(source_row)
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
                # 模型替换期间 Qt 可能比较已经失效的索引；排序键必须与
                # 正常候选保持同一类型，避免动态排序抛出类型错误。
                return 9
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
    """绘制图标、中文名称和所属父级。"""

    def paint(self, painter, option, index):
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#29445a"))
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon:
            icon_rect = QRect(
                option.rect.left() + 7,
                option.rect.top() + (option.rect.height() - 16) // 2,
                16,
                16,
            )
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
            "系统语法": "#dcdcaa",
            "内置类型": "#4ec9b0",
            "数据类型": "#4ec9b0",
            "支持库函数": "#7fc98d",
            "支持库类型": "#4ec9b0",
            "支持库常量": "#d7ba7d",
            "项目符号": "#75bfff",
            "程序集": "#e4b179",
            "函数": "#c3a0e8",
            "类型": "#4ec9b0",
            "参数": "#9cdcfe",
            "局部变量": "#79b9e8",
            "全局变量": "#7ec6df",
            "成员变量": "#8cc7ea",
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
    completer.set_completion_entries(
        registry.completion_entries(flow_source_prefix=False)
    )

    def accept(index: QModelIndex) -> None:
        _replace_line_edit_completion(editor, index)
        completer.popup().hide()

    completer.activated[QModelIndex].connect(accept)
    editor.setProperty("smart_completer", completer)
    editor.textEdited.connect(lambda text: _update_line_edit_completion(editor, completer, text))
    return completer


def _update_line_edit_completion(editor: QLineEdit, completer: SmartCompleter, text: str) -> None:
    """在表格单元格的行内编辑框中主动显示补全。"""
    match = re.search(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*$", text[: editor.cursorPosition()])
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
    rect.setWidth(
        max(
            420,
            completer.popup().sizeHintForColumn(0) + completer.popup().verticalScrollBar().sizeHint().width(),
        )
    )
    completer.complete(rect)


def _replace_line_edit_completion(editor: QLineEdit, index: QModelIndex) -> None:
    value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
    if value is None:
        return
    text = editor.text()
    match = re.search(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*$", text[: editor.cursorPosition()])
    if match:
        start = match.start()
        if (
            start > 0
            and text[start - 1] == "."
            and not text[: start - 1].strip()
        ):
            start -= 1
        editor.setText(text[:start] + str(value) + text[editor.cursorPosition() :])
        editor.setCursorPosition(start + len(str(value)))
    else:
        position = editor.cursorPosition()
        if (
            position > 0
            and text[position - 1] == "."
            and not text[: position - 1].strip()
        ):
            editor.setText(text[: position - 1] + str(value) + text[position:])
            editor.setCursorPosition(position - 1 + len(str(value)))
        else:
            editor.insert(str(value))
