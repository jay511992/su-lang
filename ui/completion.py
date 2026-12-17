"""源码和表格编辑器共享的智能补全视图、过滤与插入逻辑。"""

from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Callable, Collection
from functools import lru_cache
from typing import TypedDict

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPoint,
    QRect,
    QSize,
    QSortFilterProxyModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QCompleter,
    QLineEdit,
    QListView,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
)

from modules.code_context import in_protected_code
from modules.pinyin import pinyin_initials, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui import themes
from ui.completion_details import format_completion_detail
from ui.icons import SolutionIcons
from ui.text_metrics import mixed_text_height
from ui.text_ranges import python_character_offset, qt_character_offset

# 显式保留详情格式化的旧导入入口，调用方无需随内部拆分一起修改。
__all__ = [
    "COMPLETION_DETAIL_DELAY_MS",
    "COMPLETION_DETAIL_ROLE",
    "PROJECT_CONSTANT_CATEGORY",
    "PROJECT_RESOURCE_CATEGORY",
    "SUPPORT_LIBRARY_CONSTANT_CATEGORY",
    "SmartCompleter",
    "avoid_duplicate_call_parentheses",
    "configure_line_edit_completion",
    "configure_type_combo_completion",
    "constant_completion_context",
    "format_completion_detail",
    "hash_completion_context",
]

SUPPORT_LIBRARY_CONSTANT_CATEGORY = "支持库常量"
PROJECT_CONSTANT_CATEGORY = "项目常量"
PROJECT_RESOURCE_CATEGORY = "项目资源"
# 井号引用只允许支持库常量、项目常量和项目资源；数据类型走普通标识符补全。
HASH_REFERENCE_CATEGORIES = (
    SUPPORT_LIBRARY_CONSTANT_CATEGORY,
    PROJECT_CONSTANT_CATEGORY,
    PROJECT_RESOURCE_CATEGORY,
)
COMPLETION_PAGE_SIZE = 50
COMPLETION_DETAIL_ROLE = Qt.ItemDataRole.UserRole + 8
# 单位毫秒；仅影响悬停详情，避免鼠标经过候选时连续弹出提示。
COMPLETION_DETAIL_DELAY_MS = 500
def _popup_stylesheet() -> str:
    """补全弹窗与详情提示的主题化样式；主题切换后重新生成。"""
    semantic = themes.current_semantic()
    return (
        f"QListView {{ background: {semantic.popup_bg}; color: {semantic.popup_text}; "
        f"border: 1px solid {semantic.popup_border}; padding: 2px; outline: none; }}"
        "QListView::item { padding: 0; border: 0; }"
        f"QListView::item:selected {{ background: {semantic.popup_selected}; }}"
        f"QListView::item:hover:!selected {{ background: {semantic.popup_hover}; }}"
        f"QToolTip {{ border: 1px solid {semantic.popup_border}; padding: 3px; }}"
    )


_COMPLETION_IDENTIFIER_PATTERN = r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*"
_HASH_REFERENCE_PATTERN = rf"(?:{_COMPLETION_IDENTIFIER_PATTERN}|\d+)"
_COMPLETION_MODEL_CACHE: OrderedDict[
    tuple,
    tuple[QStandardItemModel, dict[str, str], dict[str, tuple[str, str, str, str]]],
] = OrderedDict()
# 最多保留 32 组候选模型；增加容量会降低重建次数，但占用更多 Qt 对象内存。
_COMPLETION_MODEL_CACHE_LIMIT = 32


@lru_cache(maxsize=256)
def _detail_html(detail: str, title: str, category: str, parent: str, theme_id: str) -> str:
    """详情仅在悬停时生成；别名共享同一张卡片并限制缓存大小。"""
    return format_completion_detail(
        detail, title=title, category=category, parent=parent, theme_id=theme_id
    )


def avoid_duplicate_call_parentheses(
    insertion: str,
    right_text: str,
    cursor_offset: int = 0,
) -> tuple[str, int]:
    """右侧已有调用括号时，只补全调用名称，保留用户现有参数内容。"""
    if not str(right_text).lstrip().startswith(("(", "（")):
        return insertion, cursor_offset
    match = re.fullmatch(r"(?P<name>.+?)\s*[（(][^\r\n（）()]*[）)]", str(insertion))
    if match is None:
        return insertion, cursor_offset
    # 保留已有参数，光标越过空白和左括号进入参数区。
    return match.group("name").rstrip(), len(right_text) - len(right_text.lstrip()) + 1


def constant_completion_context(
    text: str,
    cursor_position: int,
) -> tuple[str, int, int] | None:
    """识别光标处的 ``#常量`` 查询，并返回查询文本及替换范围。"""
    position = max(0, min(int(cursor_position), len(text)))
    match = re.search(rf"#({_HASH_REFERENCE_PATTERN})?$", text[:position])
    if match is None:
        return None
    suffix = re.match(r"[\w\u4e00-\u9fff]*", text[position:])
    end = position + (len(suffix.group(0)) if suffix else 0)
    start = match.start() + 1
    return text[start:end], start, end


def hash_completion_context(text: str, cursor_position: int) -> tuple[str, int, int] | None:
    """识别光标处的井号引用，保留旧常量函数名兼容入口。"""
    return constant_completion_context(text, cursor_position)


def configure_type_combo_completion(
    combo, names: Collection[str], *, category: str = "数据类型",
) -> SmartCompleter:
    """为类型及资源类别下拉框提供首拼候选。"""
    line = combo.lineEdit()
    if line is None:
        raise RuntimeError("类型下拉框缺少文本编辑器")
    completer = SmartCompleter(combo)
    completer.setWidget(line)
    completer.set_completion_entries([
        (name, name, category, "", (name.casefold(), to_pinyin(name), pinyin_initials(name)))
        for name in names
    ])
    combo.setProperty("smart_completer", completer)

    timer = QTimer(combo)
    timer.setSingleShot(True)
    timer.setInterval(0)

    def update() -> None:
        # Qt 可在组合框应用样式或设置编辑值时替换内部文本框；每次取当前实例。
        current_line = combo.lineEdit()
        if current_line is None:
            return
        query = current_line.text().strip()
        if not query or not current_line.hasFocus():
            completer.popup().hide()
            return
        completer.set_completion_query(query)
        if not completer.proxy_model.rowCount():
            completer.popup().hide()
            return
        if completer.widget() is not current_line:
            completer.setWidget(current_line)
        rect = current_line.cursorRect()
        rect.setWidth(max(combo.width(), 240))
        completer.complete(rect)

    def accept(index: QModelIndex) -> None:
        value = str(index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole) or "")
        timer.stop()
        current_line = combo.lineEdit()
        if current_line is None:
            return
        item = combo.findText(value)
        if item >= 0:
            combo.setCurrentIndex(item)
        else:
            combo.setCurrentText(value)
        current_line = combo.lineEdit()
        if current_line is not None:
            current_line.setCursorPosition(len(value))
        completer.popup().hide()

    completer.activated[QModelIndex].connect(accept)
    timer.timeout.connect(update)
    line.textEdited.connect(lambda _text: timer.start())
    return completer


def configure_type_input_completion(editor: QLineEdit, names: Callable[[], Collection[str]]) -> None:
    """输入有效查询后才构造类型候选。"""
    timer = QTimer(editor)
    timer.setSingleShot(True)
    completer: SmartCompleter | None = None

    def update() -> None:
        nonlocal completer
        query = editor.text().strip()
        if not query or not editor.hasFocus():
            if completer is not None:
                completer.popup().hide()
            return
        if completer is None:
            completer = SmartCompleter(editor)
            completer.setWidget(editor)
            completer.set_completion_entries(
                (name, name, "数据类型", "", (name.casefold(), to_pinyin(name), pinyin_initials(name)))
                for name in names()
            )
            completer.activated[QModelIndex].connect(accept)
            editor.setProperty("smart_completer", completer)
        completer.set_completion_query(query)
        if not completer.proxy_model.rowCount():
            completer.popup().hide()
            return
        completer.setCurrentRow(0)
        rect = editor.cursorRect()
        rect.setWidth(max(editor.width(), 240))
        completer.complete(rect)

    def accept(index: QModelIndex) -> None:
        editor.setText(str(index.data(Qt.ItemDataRole.UserRole) or index.data() or ""))
        if completer is not None:
            completer.popup().hide()

    timer.timeout.connect(update)
    editor.textEdited.connect(lambda _text: timer.start(0))


class _CompletionGroup(TypedDict):
    name: str
    insert_text: str
    display: str
    category: str
    description: str
    search_keys: set[str]
    parent: str
    cursor_offset: int
    detail: str


class _CompletionPopup(QListView):
    """补全弹窗视图，确保确认键和鼠标点击不会被 Qt 默认视图吞掉。"""

    def __init__(self, completer, parent=None):
        super().__init__(parent)
        self.completer = completer
        self.setMouseTracking(True)
        self._hovered_row = -1
        self.verticalScrollBar().valueChanged.connect(
            self._on_vertical_scroll
        )
        self.horizontalScrollBar().valueChanged.connect(
            lambda _value: self._reset_hover_detail()
        )

    def _reset_hover_detail(self) -> None:
        """候选内容或可视区域变化后清除旧悬停目标。"""
        self._hovered_row = -1
        self.completer._hide_detail()

    def _on_vertical_scroll(self, value: int) -> None:
        self._reset_hover_detail()
        scroll_bar = self.verticalScrollBar()
        if self.isVisible() and scroll_bar.maximum() > 0 and value >= scroll_bar.maximum():
            self.completer.load_next_page()

    def sizeHintForColumn(self, column: int) -> int:
        """候选采用固定双列布局，测宽不再遍历全部检索结果。"""
        return 400

    def mouseMoveEvent(self, event):
        """跨候选行后重新计时，同一行内移动不重复刷新详情。"""
        index = self.indexAt(event.position().toPoint())
        if index.isValid():
            self.setCurrentIndex(index)
            if index.row() != self._hovered_row:
                self._hovered_row = index.row()
                self.completer._schedule_detail(
                    index,
                    event.globalPosition().toPoint() + QPoint(16, 16),
                )
            else:
                self.completer._pending_detail_position = (
                    event.globalPosition().toPoint() + QPoint(16, 16)
                )
        else:
            self._reset_hover_detail()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._reset_hover_detail()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._reset_hover_detail()
        super().hideEvent(event)

    def viewportEvent(self, event):
        """屏蔽 Qt 原生即时提示，仅使用统一的半秒延迟详情。"""
        if event.type() == QEvent.Type.ToolTip:
            event.accept()
            return True
        return super().viewportEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.completer.popup().hide()
            self.completer.insert_separator(event.text() or " ")
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
            self.completer.accept_current_completion()
            event.accept()
            return
        if event.key() in (
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        ):
            # 弹窗拥有键盘焦点时，导航键不会到达正文编辑器；把按键
            # 转交给编辑器，同时清除已经失效的候选替换范围。
            self.completer.popup().hide()
            QTimer.singleShot(0, self.completer.popup().hide)
            widget = self.completer.widget()
            if widget is not None:
                widget.keyPressEvent(event)
            else:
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
        # 候选模型可以被同一代码页的多个编辑器共享，不能挂到单个编辑器
        # 的 QObject 生命周期下，否则页面创建时会重复格式化和排序数千项。
        self.source_model = QStandardItemModel()
        self.proxy_model = _CompletionProxyModel(parent)
        self.proxy_model.completer = self
        self.proxy_model.query = ""
        self.proxy_model.only_categories = None
        self.proxy_model.excluded_categories = frozenset()
        self.proxy_model.setSourceModel(self.source_model)
        self.proxy_model.setDynamicSortFilter(True)
        self.page_model = _CompletionPageModel(parent)
        self.page_model.setSourceModel(self.proxy_model)
        super().__init__(self.page_model, parent)
        self._query = ""
        self.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.setFilterMode(Qt.MatchFlag.MatchContains)
        self.setCompletionRole(Qt.ItemDataRole.DisplayRole)
        self.setMaxVisibleItems(12)
        self._accepting_completion = False
        self._accepted_index: QModelIndex | None = None
        self._popup_configured = False
        self._popup_theme = ""
        self._entries_signature: tuple | None = None
        self._pending_entries: tuple | None = None
        self._detail_by_name: dict[str, str] = {}
        self._detail_html_by_name: dict[str, tuple[str, str, str, str]] = {}
        self._pending_detail_index = QModelIndex()
        self._pending_detail_position = QPoint()
        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.setInterval(COMPLETION_DETAIL_DELAY_MS)
        self._detail_timer.timeout.connect(self._show_pending_detail)
        self.setPopup(_CompletionPopup(self, parent))
        # 安装在 QCompleter 自带过滤器之后，优先处理鼠标按下事件。
        self.popup().installEventFilter(self)
        self.popup().setUniformItemSizes(True)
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
            self._sync_popup_font()

    def _sync_popup_font(self) -> None:
        """候选继承当前输入控件的用户字体，图标随文字等比例调整。"""
        widget = self.widget()
        if widget is None:
            return
        popup = self.popup()
        font = widget.font()
        icon_size = QSize(mixed_text_height(font), mixed_text_height(font))
        if popup.font() != font or popup.iconSize() != icon_size:
            popup.setFont(font)
            popup.setIconSize(icon_size)
            popup.doItemsLayout()

    def _configure_popup(self) -> None:
        """统一设置补全弹窗的视图、委托和配色。"""
        theme_id = themes.current_theme_id()
        if self._popup_configured and self._popup_theme == theme_id:
            return
        popup = self.popup()
        popup.setMouseTracking(True)
        popup.setUniformItemSizes(True)
        popup.setItemDelegate(_CompletionDelegate(popup))
        popup.setMinimumWidth(400)
        popup.setMaximumWidth(400)
        popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        popup.setStyleSheet(_popup_stylesheet())
        self._popup_configured = True
        self._popup_theme = theme_id

    def eventFilter(self, watched, event):
        if watched is self.widget() and event.type() == QEvent.Type.FontChange:
            self._sync_popup_font()
        if (
            watched is self.popup()
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
        ):
            self.popup().hide()
            self.insert_separator(event.text() or " ")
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
        if watched is self.popup() and event.type() in (QEvent.Type.Hide, QEvent.Type.Leave):
            self._hide_detail()
        if event.type() == QEvent.Type.MouseButtonRelease and watched is self.popup():
            self.popup().hide()
            return True
        return super().eventFilter(watched, event)

    def insert_separator(self, text: str) -> None:
        """正文与声明单元格使用各自的插入接口，保留局部撤销历史。"""
        widget = self.widget()
        if isinstance(widget, QLineEdit):
            widget.insert(text)
        elif widget is not None:
            widget.insertPlainText(text)

    def _schedule_detail(self, index: QModelIndex, global_position: QPoint) -> None:
        """延迟显示候选详情；只有切换候选行时才调用。"""
        self._detail_timer.stop()
        QToolTip.hideText()
        self._pending_detail_index = QModelIndex(index)
        self._pending_detail_position = QPoint(global_position)
        if index.isValid():
            self._detail_timer.start()

    def _show_pending_detail(self) -> None:
        index = self._pending_detail_index
        if not index.isValid() or not self.popup().isVisible():
            return
        self._show_detail(index, self._pending_detail_position)

    def _show_detail(self, index: QModelIndex, global_position: QPoint) -> None:
        """在候选项旁显示函数、类型或常量的完整说明。"""
        detail = str(index.data(COMPLETION_DETAIL_ROLE) or index.data(Qt.ItemDataRole.ToolTipRole) or "")
        if not detail.strip():
            self._hide_detail()
            return
        QToolTip.showText(
            global_position,
            format_completion_detail(
                detail,
                title=str(index.data(Qt.ItemDataRole.DisplayRole) or ""),
                category=str(index.data(Qt.ItemDataRole.UserRole + 1) or ""),
                parent=str(index.data(Qt.ItemDataRole.UserRole + 5) or ""),
            ),
            self.popup(),
        )

    def _hide_detail(self) -> None:
        self._detail_timer.stop()
        self._pending_detail_index = QModelIndex()
        QToolTip.hideText()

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
        if not index.isValid() and self.page_model.rowCount():
            index = self.completionModel().index(0, 0)
        self._accept_index(index)

    def load_next_page(self) -> None:
        """滚动到当前页末尾时，按排序后的顺序再显示一批候选。"""
        if self.page_model.rowCount() < self.proxy_model.rowCount():
            self.page_model.set_limit(self.page_model.limit + COMPLETION_PAGE_SIZE)

    def complete(self, rect=None):
        self._configure_popup()
        self._sync_popup_font()
        return super().complete(QRect() if rect is None else rect)

    def set_completion_entries(self, entries) -> None:
        self._pending_entries = None
        entries = tuple(entries)
        try:
            signature = tuple(entries)
            hash(signature)
        except (TypeError, ValueError):
            signature = tuple(repr(entry) for entry in entries)
        if signature == self._entries_signature:
            return
        self.popup()._reset_hover_detail()
        self.page_model.set_limit(COMPLETION_PAGE_SIZE)
        self._entries_signature = signature
        cached = _COMPLETION_MODEL_CACHE.get(signature)
        if cached is not None:
            _COMPLETION_MODEL_CACHE.move_to_end(signature)
            self.source_model, self._detail_by_name, self._detail_html_by_name = cached
            self.proxy_model.setDynamicSortFilter(False)
            self.proxy_model.sort(-1)
            self.proxy_model.setSourceModel(self.source_model)
            self.proxy_model.setDynamicSortFilter(True)
            self.proxy_model.invalidate()
            if self._query:
                self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)
            return
        dynamic_sort = self.proxy_model.dynamicSortFilter()
        self.proxy_model.setDynamicSortFilter(False)
        self.proxy_model.sort(-1)
        self.source_model = QStandardItemModel()
        self.proxy_model.setSourceModel(self.source_model)
        self.source_model.blockSignals(True)
        # 已缓存的索引被其他编辑器共享；更新候选必须创建独立字典。
        self._detail_by_name = {}
        self._detail_html_by_name = {}
        grouped: dict[tuple[str, str, str], _CompletionGroup] = {}
        for entry in entries:
            if len(entry) >= 9:
                (
                    name,
                    primary_name,
                    category,
                    description,
                    search_keys,
                    _primary,
                    parent,
                    insert_text,
                    cursor_offset,
                ) = entry[:9]
                detail = str(entry[9] or "") if len(entry) >= 10 else ""
                display = primary_name or name
            elif len(entry) >= 8:
                name, primary_name, category, description, search_keys, _primary, parent, insert_text = entry[:8]
                display = primary_name or name
                cursor_offset = 0
                detail = ""
            elif len(entry) >= 7:
                name, primary_name, category, description, search_keys, _primary, parent = entry[:7]
                display = primary_name or name
                insert_text = display
                cursor_offset = 0
                detail = ""
            elif len(entry) >= 5:
                name, display, category, description, search_keys = entry[:5]
                parent = category
                insert_text = display or name
                cursor_offset = 0
                detail = ""
            else:
                name, display, category, description = entry[:4]
                search_keys = (str(name).casefold(),)
                parent = category
                insert_text = display or name
                cursor_offset = 0
                detail = ""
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
                    "cursor_offset": int(cursor_offset or 0),
                    "detail": detail,
                },
            )
            current["search_keys"].update(str(value).casefold() for value in (search_keys or ()) if value)
            current["search_keys"].add(str(name).casefold())
            if description and not current["description"]:
                current["description"] = str(description)
            if detail and not current["detail"]:
                current["detail"] = detail

        try:
            icon_factory = SolutionIcons()
            icon_names = {
                "系统语法": "syntax_command",
                "系统关键词": "syntax_command",
                "内置类型": "type_definition",
                "数据类型": "type_definition",
                "支持库函数": "library_function",
                "支持库类型": "type_definition",
                "支持库常量": "library_constant",
                "项目常量": "library_constant",
                "项目资源": "resource",
                "项目符号": "code_file",
                "程序集": "assembly",
                "函数": "subroutine",
                "类型": "type_definition",
                "参数": "parameter",
                "局部变量": "variable",
                "全局变量": "global_variable",
                "成员变量": "type_member",
                "组件实例": "component",
                "组件方法": "library_function",
                "组件属性": "type_member",
            }
            ordered_groups = sorted(
                grouped.values(),
                key=lambda current: (
                    0 if any("\u4e00" <= char <= "\u9fff" for char in str(current["display"])) else 1,
                    str(current["display"]).casefold(),
                ),
            )
            for current in ordered_groups:
                category = str(current["category"])
                display = str(current["display"])
                name = str(current["insert_text"])
                search_keys = tuple(sorted(current["search_keys"]))
                item = QStandardItem(icon_factory.icon(icon_names.get(category, "syntax_command")), display)
                item.setData(name, Qt.ItemDataRole.UserRole)
                item.setData(category, Qt.ItemDataRole.UserRole + 1)
                item.setData(str(current["parent"]), Qt.ItemDataRole.UserRole + 5)
                item.setData(str(current["description"]), Qt.ItemDataRole.ToolTipRole)
                item.setData(
                    str(current["detail"] or current["description"]),
                    COMPLETION_DETAIL_ROLE,
                )
                detail = str(current["detail"] or current["description"])
                if detail:
                    lookup_names = {
                        display.casefold(),
                        *search_keys,
                    }
                    insert_match = re.match(_COMPLETION_IDENTIFIER_PATTERN, name)
                    if insert_match is not None:
                        lookup_names.add(insert_match.group(0).casefold())
                    detail_payload = (detail, display, category, str(current["parent"]))
                    for lookup_name in lookup_names:
                        self._detail_by_name[str(lookup_name).casefold()] = detail
                        self._detail_html_by_name[str(lookup_name).casefold()] = detail_payload
                item.setData(search_keys, Qt.ItemDataRole.UserRole + 2)
                item.setData(True, Qt.ItemDataRole.UserRole + 3)
                # 排序会多次比较同一候选；拼音必须按中文显示名计算，
                # 源码流程命令的前导点也不能参与首拼，否则“如果”的 rg
                # 会被错误计算成 .rg，失去中文首拼优先级。
                pinyin_text = re.sub(
                    r"^[^A-Za-z0-9_\u4e00-\u9fff]+|[^A-Za-z0-9_\u4e00-\u9fff]+$",
                    "",
                    display,
                )
                item.setData(pinyin_initials(pinyin_text), Qt.ItemDataRole.UserRole + 4)
                item.setData(to_pinyin(pinyin_text), Qt.ItemDataRole.UserRole + 6)
                item.setData(int(current["cursor_offset"]), Qt.ItemDataRole.UserRole + 7)
                self.source_model.appendRow(item)
        finally:
            self.source_model.blockSignals(False)
            self.proxy_model.setDynamicSortFilter(dynamic_sort)
        self.proxy_model.invalidate()
        if self._query:
            self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)
        _COMPLETION_MODEL_CACHE[signature] = (
            self.source_model,
            self._detail_by_name,
            self._detail_html_by_name,
        )
        _COMPLETION_MODEL_CACHE.move_to_end(signature)
        while len(_COMPLETION_MODEL_CACHE) > _COMPLETION_MODEL_CACHE_LIMIT:
            _COMPLETION_MODEL_CACHE.popitem(last=False)

    def defer_completion_entries(self, entries: tuple) -> None:
        """正文的候选清单在查询时装配 Qt 模型。"""
        self._pending_entries = entries
        self.popup().hide()

    def _load_pending_entries(self) -> None:
        if self._pending_entries is not None:
            self.set_completion_entries(self._pending_entries)

    def detail_for_name(self, name: str) -> str:
        """按中文名、英文名或检索别名返回候选详细信息。"""
        self._load_pending_entries()
        return self._detail_by_name.get(str(name).strip().casefold(), "")

    def detail_html_for_name(self, name: str) -> str:
        """返回适合正文悬停显示的彩色候选详情卡片。"""
        self._load_pending_entries()
        payload = self._detail_html_by_name.get(str(name).strip().casefold())
        if payload is None:
            return ""
        return _detail_html(*payload, themes.current_theme_id())

    def setCompletionPrefix(self, prefix: str) -> None:
        """设置普通查询；普通查询不检索支持库常量。"""
        self.set_completion_query(
            prefix,
            excluded_categories=HASH_REFERENCE_CATEGORIES,
        )

    def set_completion_query(
        self,
        prefix: str,
        *,
        only_categories: Collection[str] | None = None,
        excluded_categories: Collection[str] = (),
    ) -> None:
        """设置查询文本和候选分类范围。"""
        self._load_pending_entries()
        query = prefix.casefold().strip()
        only = None if only_categories is None else frozenset(str(item) for item in only_categories)
        excluded = frozenset(str(item) for item in excluded_categories)
        changed = (
            query != self._query
            or only != self.proxy_model.only_categories
            or excluded != self.proxy_model.excluded_categories
        )
        self._query = query
        if changed:
            self.popup()._reset_hover_detail()
            self.page_model.set_limit(COMPLETION_PAGE_SIZE)
            self.proxy_model.query = self._query
            self.proxy_model.only_categories = only
            self.proxy_model.excluded_categories = excluded
            self.proxy_model.invalidate()
            self.proxy_model.sort(0, Qt.SortOrder.AscendingOrder)
        super().setCompletionPrefix("")
        if self.page_model.rowCount():
            self.setCurrentRow(0)
            self.popup().setCurrentIndex(self.completionModel().index(0, 0))


class _CompletionProxyModel(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.query = ""
        self.only_categories: frozenset[str] | None = None
        self.excluded_categories: frozenset[str] = frozenset()
        self._sort_keys: dict[int, tuple[int, int, str]] = {}

    def invalidate(self) -> None:
        self._sort_keys.clear()
        super().invalidate()

    def setSourceModel(self, model) -> None:
        self._sort_keys.clear()
        super().setSourceModel(model)

    def filterAcceptsRow(self, source_row, source_parent):
        item = self.sourceModel().item(source_row)
        if item is None:
            return False
        category = str(item.data(Qt.ItemDataRole.UserRole + 1) or "")
        only_categories = self.only_categories
        excluded_categories = self.excluded_categories
        if only_categories is not None and category not in only_categories:
            return False
        if category in excluded_categories:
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
            keys = item.data(Qt.ItemDataRole.UserRole + 2) or ()
            initials = str(item.data(Qt.ItemDataRole.UserRole + 4) or "")
            full = str(item.data(Qt.ItemDataRole.UserRole + 6) or "")
            chinese_display = bool(display and any("\u4e00" <= char <= "\u9fff" for char in display))
            ascii_query = bool(query and query.isascii() and query.isalpha())
            if query and chinese_display and ascii_query:
                # 中文首拼优先于英文别名，支持输入一个或多个首字母逐步筛选。
                if query == initials:
                    return 0
                if initials.startswith(query):
                    return 1
                if query == full:
                    return 2
                if full.startswith(query):
                    return 3
                if query in display.casefold():
                    return 4
            if query and query in keys:
                return 5
            if query and query in name:
                return 6
            return 7

        def sort_key(index):
            cached = self._sort_keys.get(index.row())
            if cached is not None:
                return cached
            item = self.sourceModel().itemFromIndex(index)
            display = str(item.data(Qt.ItemDataRole.DisplayRole) or "") if item else ""
            chinese_display = bool(display and any("\u4e00" <= char <= "\u9fff" for char in display))
            key = score(index), 0 if chinese_display else 1, display.casefold()
            self._sort_keys[index.row()] = key
            return key

        return sort_key(left) < sort_key(right)


class _CompletionPageModel(QSortFilterProxyModel):
    """只展示已加载的前缀，保留上游完整的筛选与匹配排序。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.limit = COMPLETION_PAGE_SIZE

    def set_limit(self, limit: int) -> None:
        limit = max(COMPLETION_PAGE_SIZE, int(limit))
        if limit != self.limit:
            if hasattr(self, "beginFilterChange") and hasattr(QSortFilterProxyModel, "Direction"):
                self.beginFilterChange()
                self.limit = limit
                self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
            else:
                # 项目仍支持旧版 Qt，其代理模型只有 invalidateFilter 接口。
                self.limit = limit
                self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        return source_row < self.limit


class _CompletionDelegate(QStyledItemDelegate):
    """绘制图标、中文名称和所属父级。"""

    def paint(self, painter, option, index):
        painter.save()
        painter.setFont(option.font)
        semantic = themes.current_semantic()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(semantic.popup_selected))
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        icon_size = mixed_text_height(option.font)
        if icon:
            icon_rect = QRect(
                option.rect.left() + 7,
                option.rect.top() + (option.rect.height() - icon_size) // 2,
                icon_size,
                icon_size,
            )
            icon.paint(painter, icon_rect, Qt.AlignmentFlag.AlignCenter)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        # 右侧只显示中文分类，不显示支持库英文模块名或 C++ 别名。
        category = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
        metrics = option.fontMetrics
        category_width = min(metrics.horizontalAdvance(category), option.rect.width() // 3)
        name_rect = option.rect.adjusted(icon_size + 15, 0, -category_width - 20, 0)
        parent_rect = option.rect.adjusted(option.rect.width() - category_width - 10, 0, -10, 0)
        name = metrics.elidedText(name, Qt.TextElideMode.ElideRight, max(1, name_rect.width()))
        parent = metrics.elidedText(category, Qt.TextElideMode.ElideLeft, max(1, parent_rect.width()))
        name_color = themes.completion_category_color(themes.current_theme_id(), category)
        painter.setPen(QColor(name_color))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, name)
        painter.setPen(QColor(semantic.popup_muted))
        painter.drawText(parent_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, parent)
        painter.restore()

    def sizeHint(self, option, index):
        # 宽度继续统一；行高按混排字体统一计算，大字号中文不能被裁切。
        return QSize(400, max(20, mixed_text_height(option.font) + 4))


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
        # insert 会再次发出 textEdited；提交后取消该通知安排的下一次弹窗。
        update_timer.stop()
        completer.popup().hide()

    completer.activated[QModelIndex].connect(accept)
    editor.setProperty("smart_completer", completer)
    # QLineEdit 在 textEdited 后才发送光标变化信号。合并到事件循环末尾，
    # 避免刚显示的候选被同次输入的光标通知立即关闭。
    update_timer = QTimer(editor)
    update_timer.setSingleShot(True)
    update_timer.setInterval(0)

    def update() -> None:
        if editor.hasFocus() and not editor.isReadOnly():
            _update_line_edit_completion(editor, completer, editor.text())

    update_timer.timeout.connect(update)

    def text_edited(text: str) -> None:
        # 查询状态同步更新，弹窗显示延后；失焦期间也不会残留旧分类筛选。
        _update_line_edit_completion(editor, completer, text, show_popup=False)
        update_timer.start()

    editor.textEdited.connect(text_edited)
    editor.cursorPositionChanged.connect(
        lambda _old, _new: completer.popup().hide()
    )
    return completer


def _update_line_edit_completion(
    editor: QLineEdit, completer: SmartCompleter, text: str, *, show_popup: bool = True,
) -> None:
    """在表格单元格的行内编辑框中主动显示补全。"""
    position = python_character_offset(text, editor.cursorPosition())
    if in_protected_code(text, position):
        completer.popup().hide()
        return
    constant_context = hash_completion_context(text, position)
    if constant_context is not None:
        word, _start, _end = constant_context
        completer.set_completion_query(
            word,
            only_categories=HASH_REFERENCE_CATEGORIES,
        )
    else:
        match = re.search(rf"{_COMPLETION_IDENTIFIER_PATTERN}$", text[:position])
        word = match.group(0) if match else ""
        if not word:
            completer.popup().hide()
            return
        completer.set_completion_query(
            word,
            excluded_categories=HASH_REFERENCE_CATEGORIES,
        )
    if not completer.proxy_model.rowCount():
        completer.popup().hide()
        return
    if not show_popup:
        return
    completer.setCurrentRow(0)
    rect = editor.cursorRect()
    rect.setWidth(
        max(
            400,
            completer.popup().sizeHintForColumn(0) + completer.popup().verticalScrollBar().sizeHint().width(),
        )
    )
    completer.complete(rect)


def _replace_line_edit_completion(editor: QLineEdit, index: QModelIndex) -> None:
    value = index.data(Qt.ItemDataRole.UserRole) or index.data(Qt.ItemDataRole.DisplayRole)
    if value is None:
        return
    text = editor.text()
    position = python_character_offset(text, editor.cursorPosition())
    category = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
    constant_context = hash_completion_context(text, position)
    if category in HASH_REFERENCE_CATEGORIES and constant_context is not None:
        _word, start, end = constant_context
        qt_start = qt_character_offset(text, start + 1)
        editor.setSelection(qt_start, qt_character_offset(text, end + 1) - qt_start)
        editor.insert(str(value))
        return
    match = re.search(rf"{_COMPLETION_IDENTIFIER_PATTERN}$", text[:position])
    start = match.start() if match else position
    suffix = re.match(r"[\w\u4e00-\u9fff]*", text[position:]) if match else None
    end = position + (len(suffix.group(0)) if suffix else 0)
    if start > 0 and text[start - 1] == "." and not text[:start - 1].strip():
        start -= 1
    insertion, cursor_offset = avoid_duplicate_call_parentheses(
        str(value), text[end:], int(index.data(Qt.ItemDataRole.UserRole + 7) or 0),
    )
    qt_start = qt_character_offset(text, start + 1)
    editor.setSelection(qt_start, qt_character_offset(text, end + 1) - qt_start)
    editor.insert(insertion)
    target = max(start, start + len(insertion) + cursor_offset)
    editor.setCursorPosition(qt_character_offset(editor.text(), target + 1))
