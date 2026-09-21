"""源码和表格编辑器共享的智能补全视图、过滤与插入逻辑。"""

from __future__ import annotations

import re
from collections import OrderedDict
from collections.abc import Collection
from html import escape
from typing import TypedDict

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPoint,
    QRect,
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

from modules.pinyin import pinyin_initials, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry
from ui.icons import SolutionIcons

SUPPORT_LIBRARY_CONSTANT_CATEGORY = "支持库常量"
COMPLETION_DETAIL_ROLE = Qt.ItemDataRole.UserRole + 8
COMPLETION_DETAIL_DELAY_MS = 500
COMPLETION_TOOLTIP_STYLE = (
    "QToolTip { border: 1px solid #34383d; padding: 3px; }"
)
_COMPLETION_IDENTIFIER_PATTERN = r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*"
_HIDDEN_DETAIL_FIELDS = frozenset({"英文名", "英文名称", "稳定名称", "内部名称", "C++ 名称"})
_DETAIL_TYPE_PATTERN = re.compile(
    r"(?:无返回值|通用型|字节型|短整数型|整数型|长整数型|小数型|双精度小数型|"
    r"逻辑型|日期时间型|文本型|字节集|子程序指针)(?:数组)?"
)
_DETAIL_TYPE_COLOR = "#4ec9b0"
_COMPLETION_CATEGORY_COLORS = {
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
    "组件实例": "#e4b179",
    "组件方法": "#7fc98d",
    "组件属性": "#8cc7ea",
}
_COMPLETION_MODEL_CACHE: OrderedDict[
    tuple,
    tuple[QStandardItemModel, dict[str, str], dict[str, str]],
] = OrderedDict()
_COMPLETION_MODEL_CACHE_LIMIT = 32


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
    return match.group("name").rstrip(), 0


def format_completion_detail(
    detail: str,
    *,
    title: str = "",
    category: str = "",
    parent: str = "",
) -> str:
    """把候选详情转换成仅使用文字着色和分割线的富文本。"""
    lines = [line.rstrip() for line in str(detail).splitlines() if line.strip()]
    if not lines:
        return ""

    heading = str(title).strip()
    first_line = lines[0].strip()
    uses_detail_heading = not heading or (
        len(lines) > 1
        and (
            first_line == heading
            or first_line.startswith((f"{heading}（", f"{heading}("))
        )
    )
    if uses_detail_heading:
        heading = first_line
        lines = lines[1:]
    # 详情标题始终使用候选显示名，避免把括号内的英文接口名带到界面。
    heading = str(title).strip() or re.sub(r"[（(][A-Za-z_][\w:<>*&\s]*[）)]$", "", heading).strip()

    accent = _COMPLETION_CATEGORY_COLORS.get(str(category), "#75bfff")
    badge = (
        f'<span style="color:#aebdca;">&nbsp;&nbsp;{escape(str(category))}</span>'
        if category
        else ""
    )
    parent_line = (
        f'<div style="color:#8494a6; margin-top:3px;">{escape(str(parent))}</div>'
        if parent and str(parent).strip() not in {heading, category}
        else ""
    )

    rows: list[str] = []

    def colorize_type_value(label: str, raw_value: str) -> str:
        """给字段值中的中文数据类型增加类型色。"""
        escaped_value = escape(raw_value.strip()) or "&nbsp;"
        if label in {"类型", "数据类型"}:
            return f'<span style="color:{_DETAIL_TYPE_COLOR};">{escaped_value}</span>'
        matches = list(_DETAIL_TYPE_PATTERN.finditer(escaped_value))
        if not matches:
            return escaped_value
        parts: list[str] = []
        end = 0
        for match in matches:
            parts.append(escaped_value[end:match.start()])
            parts.append(
                f'<span style="color:{_DETAIL_TYPE_COLOR};">{match.group(0)}</span>'
            )
            end = match.end()
        parts.append(escaped_value[end:])
        return "".join(parts)

    for raw_line in lines:
        stripped = raw_line.strip()
        if stripped.endswith(("：", ":")) and stripped.count("：") + stripped.count(":") == 1:
            section = stripped[:-1].strip()
            rows.append(
                '<tr><td colspan="2" style="padding:7px 9px 3px 9px; '
                'border-top:1px solid #3f4b57; color:#d7ba7d;">'
                f'<b>{escape(section)}</b></td></tr>'
            )
            continue
        field = re.match(r"^(?P<label>[^：:]+)[：:]\s*(?P<value>.*)$", stripped)
        if field is not None:
            raw_label = field.group("label").strip()
            if raw_label in _HIDDEN_DETAIL_FIELDS:
                continue
            label = escape(raw_label)
            value = colorize_type_value(raw_label, field.group("value"))
            rows.append(
                '<tr><td valign="top" style="padding:3px 9px; color:#9cb2c8; '
                'white-space:nowrap;">'
                f'{label}</td><td style="padding:3px 10px 3px 2px; color:#d7e2ee;">'
                f'{value}</td></tr>'
            )
            continue
        rows.append(
            '<tr><td colspan="2" style="padding:3px 9px; color:#d7e2ee;">'
            f'{escape(stripped)}</td></tr>'
        )

    body = "".join(rows) or (
        '<tr><td style="padding:4px 9px; color:#8494a6;">暂无详细说明</td></tr>'
    )
    return (
        '<table cellspacing="0" cellpadding="0" width="420">'
        '<tr><td style="padding:6px 8px; border-bottom:1px solid #5a6570;">'
        f'<span style="color:{accent}; font-size:13px;"><b>{escape(heading)}</b></span>'
        f'{badge}{parent_line}</td></tr>'
        f'<tr><td><table cellspacing="0" cellpadding="0" width="100%">{body}</table></td></tr>'
        '</table>'
    )


def constant_completion_context(
    text: str,
    cursor_position: int,
) -> tuple[str, int, int] | None:
    """识别光标处的 ``#常量`` 查询，并返回查询文本及替换范围。"""
    position = max(0, min(int(cursor_position), len(text)))
    match = re.search(rf"#({_COMPLETION_IDENTIFIER_PATTERN})?$", text[:position])
    if match is None:
        return None
    suffix = re.match(r"[\w\u4e00-\u9fff]*", text[position:])
    end = position + (len(suffix.group(0)) if suffix else 0)
    start = match.start() + 1
    return text[start:end], start, end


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
            lambda _value: self._reset_hover_detail()
        )
        self.horizontalScrollBar().valueChanged.connect(
            lambda _value: self._reset_hover_detail()
        )

    def _reset_hover_detail(self) -> None:
        """候选内容或可视区域变化后清除旧悬停目标。"""
        self._hovered_row = -1
        self.completer._hide_detail()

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
            widget = self.completer.widget()
            if widget is not None:
                widget.insertPlainText(event.text() or " ")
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
        self._detail_by_name: dict[str, str] = {}
        self._detail_html_by_name: dict[str, str] = {}
        self._pending_detail_index = QModelIndex()
        self._pending_detail_position = QPoint()
        self._detail_timer = QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.setInterval(COMPLETION_DETAIL_DELAY_MS)
        self._detail_timer.timeout.connect(self._show_pending_detail)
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
            "QListView { background: #252526; color: #d7e2ee; border: 1px solid #34373b; padding: 2px; outline: none; }"
            "QListView::item { padding: 0; border: 0; }"
            "QListView::item:selected { background: #29445a; }"
            "QListView::item:hover:!selected { background: #303b47; }"
            + COMPLETION_TOOLTIP_STYLE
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
        if watched is self.popup() and event.type() in (QEvent.Type.Hide, QEvent.Type.Leave):
            self._hide_detail()
        if event.type() == QEvent.Type.MouseButtonRelease and watched is self.popup():
            self.popup().hide()
            return True
        return super().eventFilter(watched, event)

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
            hash(signature)
        except (TypeError, ValueError):
            signature = tuple(repr(entry) for entry in entries)
        if signature == self._entries_signature:
            return
        self.popup()._reset_hover_detail()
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
        self._detail_by_name.clear()
        self._detail_html_by_name.clear()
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
                    detail_html = format_completion_detail(
                        detail,
                        title=display,
                        category=category,
                        parent=str(current["parent"]),
                    )
                    for lookup_name in lookup_names:
                        self._detail_by_name[str(lookup_name).casefold()] = detail
                        self._detail_html_by_name[str(lookup_name).casefold()] = detail_html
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

    def detail_for_name(self, name: str) -> str:
        """按中文名、英文名或检索别名返回候选详细信息。"""
        return self._detail_by_name.get(str(name).strip().casefold(), "")

    def detail_html_for_name(self, name: str) -> str:
        """返回适合正文悬停显示的彩色候选详情卡片。"""
        return self._detail_html_by_name.get(str(name).strip().casefold(), "")

    def setCompletionPrefix(self, prefix: str) -> None:
        """设置普通查询；普通查询不检索支持库常量。"""
        self.set_completion_query(
            prefix,
            excluded_categories=(SUPPORT_LIBRARY_CONSTANT_CATEGORY,),
        )

    def set_completion_query(
        self,
        prefix: str,
        *,
        only_categories: Collection[str] | None = None,
        excluded_categories: Collection[str] = (),
    ) -> None:
        """设置查询文本和候选分类范围。"""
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
            self.proxy_model.query = self._query
            self.proxy_model.only_categories = only
            self.proxy_model.excluded_categories = excluded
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
        category = str(item.data(Qt.ItemDataRole.UserRole + 1) or "")
        only_categories = getattr(self, "only_categories", None)
        excluded_categories = getattr(self, "excluded_categories", frozenset())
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
            item = self.sourceModel().itemFromIndex(index)
            display = str(item.data(Qt.ItemDataRole.DisplayRole) or "") if item else ""
            chinese_display = bool(display and any("\u4e00" <= char <= "\u9fff" for char in display))
            return score(index), 0 if chinese_display else 1, display.casefold()

        return sort_key(left) < sort_key(right)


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
        name_color = _COMPLETION_CATEGORY_COLORS.get(category, "#d7e2ee")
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
    editor.cursorPositionChanged.connect(
        lambda _old, _new: completer.popup().hide()
    )
    return completer


def _update_line_edit_completion(editor: QLineEdit, completer: SmartCompleter, text: str) -> None:
    """在表格单元格的行内编辑框中主动显示补全。"""
    constant_context = constant_completion_context(text, editor.cursorPosition())
    if constant_context is not None:
        word, _start, _end = constant_context
        completer.set_completion_query(
            word,
            only_categories=(SUPPORT_LIBRARY_CONSTANT_CATEGORY,),
        )
        if not completer.proxy_model.rowCount():
            completer.popup().hide()
            return
        completer.setCurrentRow(0)
        rect = editor.cursorRect()
        rect.setWidth(
            max(
                420,
                completer.popup().sizeHintForColumn(0)
                + completer.popup().verticalScrollBar().sizeHint().width(),
            )
        )
        completer.complete(rect)
        return
    match = re.search(rf"{_COMPLETION_IDENTIFIER_PATTERN}$", text[: editor.cursorPosition()])
    word = match.group(0) if match else ""
    if not word:
        completer.popup().hide()
        return
    completer.set_completion_query(
        word,
        excluded_categories=(SUPPORT_LIBRARY_CONSTANT_CATEGORY,),
    )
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
    position = editor.cursorPosition()
    category = str(index.data(Qt.ItemDataRole.UserRole + 1) or "")
    constant_context = constant_completion_context(text, editor.cursorPosition())
    if category == SUPPORT_LIBRARY_CONSTANT_CATEGORY and constant_context is not None:
        _word, start, end = constant_context
        editor.setText(text[:start] + str(value) + text[end:])
        editor.setCursorPosition(start + len(str(value)))
        return
    match = re.search(rf"{_COMPLETION_IDENTIFIER_PATTERN}$", text[: editor.cursorPosition()])
    if match:
        start = match.start()
        if (
            start > 0
            and text[start - 1] == "."
            and not text[: start - 1].strip()
        ):
            start -= 1
        insertion, _cursor_offset = avoid_duplicate_call_parentheses(
            str(value), text[position:], 0,
        )
        editor.setText(text[:start] + insertion + text[position:])
        editor.setCursorPosition(start + len(insertion))
    else:
        insertion, _cursor_offset = avoid_duplicate_call_parentheses(
            str(value), text[position:], 0,
        )
        if (
            position > 0
            and text[position - 1] == "."
            and not text[: position - 1].strip()
        ):
            editor.setText(text[: position - 1] + insertion + text[position:])
            editor.setCursorPosition(position - 1 + len(insertion))
        else:
            editor.insert(insertion)
