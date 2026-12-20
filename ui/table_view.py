from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QPersistentModelIndex,
    QPoint,
    QRectF,
    QSignalBlocker,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QTextCharFormat,
    QTextLayout,
    QTextOption,
    QValidator,
)
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHeaderView,
    QLineEdit,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionFrame,
    QStyleOptionHeader,
    QStyleOptionViewItem,
    QTableView,
)

from model.declarations import is_blank_name
from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet
from model.identifiers import is_identifier
from modules.syntax_registry import SyntaxRegistry
from ui import themes
from ui.completion import configure_type_combo_completion, configure_type_input_completion
from ui.menu_actions import add_menu_action
from ui.table_models import StructureTableModel
from ui.text_metrics import mixed_text_height
from ui.text_ranges import qt_character_offset

if TYPE_CHECKING:
    from ui.table_code_editor import TableCodeEditor

TABLE_CELL_HORIZONTAL_PADDING = 6
TABLE_CELL_VERTICAL_PADDING = 3
TABLE_WIDTH_SAMPLE_ROWS = 64

DECLARATION_CONTEXT_LABELS = {
    "assembly_variables": "新建程序集变量",
    "global_variables": "新建全局变量",
    "type_definitions": "新建数据类型",
    "members": "新建成员",
    "constants": "新建常量",
    "resources": "新建资源",
    "dll_commands": "新建 DLL 命令",
    "dll_parameters": "新建参数",
}


class StructureHeaderView(QHeaderView):
    """支持结构表选区高亮的水平表头。"""

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._selection_active = False

    def set_selection_active(self, active: bool) -> None:
        """同步表头是否属于当前结构行选区。"""
        active = bool(active)
        if self._selection_active == active:
            return
        self._selection_active = active
        self.viewport().update()

    def paintSection(self, painter, rect, logical_index) -> None:
        if not rect.isValid() or self.model() is None:
            return
        option = QStyleOptionHeader()
        self.initStyleOption(option)
        self.initStyleOptionForIndex(option, logical_index)
        option.rect = rect
        style = self.style() if self.style() is not None else QApplication.style()
        table = self.parent()
        configured_grid = getattr(
            getattr(table, "_editor_settings", None),
            "table_grid",
            themes.current_palette().gridline,
        )
        grid_color = QColor(configured_grid)
        # 通过原生 paintSection 进入 Qt 的表头样式表绘制路径，避免直接
        # 调用 CE_Header 退回平台立体边框，产生颜色和线宽不一致。
        super().paintSection(painter, rect, logical_index)
        if self._selection_active:
            # 样式表会覆盖 QHeaderView 的 Button 调色板角色，直接改 palette
            # 无法显示选中背景。先复用原生布局完成普通标题绘制，再覆盖
            # 选中背景，并使用同一个 SE_HeaderLabel 矩形重画文字，保证位置
            # 与未选中状态完全一致。
            # 内部列保留一像素分隔线；最后一列右侧直接贴表格外框，
            # 不再露出原生表头背景形成深色竖线。
            right_inset = 1 if logical_index < self.count() - 1 else 0
            # 最后一行像素留给表头底部网格线；多选只改变内容背景，
            # 不能覆盖横向分隔线后让表格看起来断开。
            selected_rect = rect.adjusted(0, 0, -right_inset, -1)
            settings = getattr(table, "_editor_settings", None)
            selection_color = QColor(settings.table_selection_background) if settings else self.palette().color(
                QPalette.ColorRole.Highlight
            )
            text_palette = self.palette()
            if settings:
                text_palette.setColor(QPalette.ColorRole.HighlightedText, QColor(settings.table_selection_foreground))
            painter.save()
            painter.fillRect(
                selected_rect,
                selection_color,
            )
            label_rect = style.subElementRect(
                QStyle.SubElement.SE_HeaderLabel,
                option,
                self,
            )
            if not label_rect.isValid():
                label_rect = selected_rect.adjusted(6, 0, -6, 0)
            style.drawItemText(
                painter,
                label_rect,
                option.textAlignment,
                text_palette,
                True,
                option.text,
                QPalette.ColorRole.HighlightedText,
            )
            painter.restore()
        # 选中背景绘制完成后统一补回表头网格。这样内部列线和底线不会
        # 因整行多选被高亮背景覆盖，且最后一列仍由表格外框承担右边线。
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        if logical_index < self.count() - 1:
            painter.fillRect(rect.right(), rect.top(), 1, rect.height(), grid_color)
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, grid_color)
        painter.restore()


class DeclarationNameValidator(QValidator):
    """让键盘、输入法及粘贴共用声明规则，并允许清空后重新填写。"""

    def validate(self, text: str, position: int):
        if is_blank_name(text) or is_identifier(text):
            return self.State.Acceptable, text, position
        editor = self.parent()
        previous = editor.text()
        # 旧文件可能已有非法名称；允许逐字删除修正，不能锁死退格键。
        if not is_identifier(previous) and len(text) < len(previous):
            prefix = 0
            while prefix < len(text) and text[prefix] == previous[prefix]:
                prefix += 1
            removed = len(previous) - len(text)
            if previous[prefix + removed:] == text[prefix:]:
                return self.State.Intermediate, text, position
        return self.State.Invalid, text, position


class CellLineEdit(QLineEdit):
    """支持在程序化进入编辑时固定文本光标位置。"""

    def _identifier_input_allowed(self, text: str) -> bool:
        """供页面粘贴入口检查替换选区后的完整名称。"""
        validator = self.validator()
        if validator is None:
            return True
        start = self.selectionStart()
        if start < 0:
            start = self.cursorPosition()
        end = start + len(self.selectedText())
        candidate = self.text()[:start] + text + self.text()[end:]
        return validator.validate(candidate, start + len(text))[0] != QValidator.State.Invalid

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if self.property("cursor_at_start"):
            self.deselect()
            self.setCursorPosition(0)
        elif self.property("cursor_at_end"):
            self.deselect()
            self.setCursorPosition(len(self.text()))


class CellDelegate(QStyledItemDelegate):
    LINE_EDIT_HORIZONTAL_MARGIN = 2
    # QLineEdit 顶对齐绘制时在文本边距之外再保留一个垂直像素。
    LINE_EDIT_VERTICAL_MARGIN = 1

    draft_changed = Signal()
    def __init__(self, parent=None, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(parent)
        self.syntax_registry = syntax_registry
        self.project_symbols: EditorSymbolSet | None = None
        self._color_key: tuple | None = None
        self._colored_words: dict[str, QColor] = {}
        self._color_pattern: re.Pattern[str] | None = None
        self.active_editor: QLineEdit | QComboBox | None = None
        self.editing_index = QPersistentModelIndex()
        self._submitting = False
        self._pressed_check_index = QPersistentModelIndex()
        self._cursor_at_start_requested = False
        self._cursor_at_end_requested = False

    def request_cursor_at_start(self) -> None:
        """让下一个文本单元格编辑器从内容最左侧开始输入。"""
        self._cursor_at_start_requested = True
        self._cursor_at_end_requested = False

    def request_cursor_at_end(self) -> None:
        """让下一个文本单元格编辑器从现有内容末尾继续输入。"""
        self._cursor_at_start_requested = False
        self._cursor_at_end_requested = True

    def clear_cursor_request(self) -> None:
        """清除尚未被编辑器消费的程序化光标请求。"""
        self._cursor_at_start_requested = False
        self._cursor_at_end_requested = False

    def paint(self, painter, option, index):
        cell_option = QStyleOptionViewItem(option)
        self.initStyleOption(cell_option, index)
        table = self.parent()
        if isinstance(table, QTableView):
            # 局部样式表可能让 Qt 重新生成默认字体选项；单元格显示必须
            # 始终采用表格从系统设置接收的字体。
            cell_option.font = table.font()
            cell_option.fontMetrics = table.fontMetrics()
        cell_option.rect = self._content_rect(option.rect, index)
        cell_option.state &= ~(QStyle.StateFlag.State_HasFocus | QStyle.StateFlag.State_MouseOver)
        if isinstance(table, QTableView) and not table.selectionModel().hasSelection():
            cell_option.state &= ~QStyle.StateFlag.State_Selected
            cell_option.backgroundBrush = cell_option.palette.brush(QPalette.ColorRole.Base)
        is_boolean = index.model().column_for_index(index).kind == "bool"
        if is_boolean:
            cell_option.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style = cell_option.widget.style() if cell_option.widget else QApplication.style()

        # 语法着色：代码列的正文用支持库符号和系统关键词着色。
        column_kind = index.model().column_for_index(index).kind
        text = str(cell_option.text) if cell_option.text else ""
        if (text and self.syntax_registry and isinstance(table, StructureTableView)
                and column_kind in {"text", "statement", "code"}
                and self._draw_highlighted_text(painter, style, cell_option, text, table)):
            self._paint_grid(painter, option, index, table, style, cell_option)
            return

        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell_option, painter, cell_option.widget)
        if column_kind == "resource_kind" and index.flags() & Qt.ItemFlag.ItemIsEditable:
            # 非编辑态仍提示此列可下拉；右侧保留独立区域，不覆盖文字。
            arrow = QRectF(cell_option.rect.right() - 16, cell_option.rect.top(), 14, cell_option.rect.height())
            center = arrow.center()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(themes.current_palette().text_muted))
            path = QPainterPath()
            path.moveTo(center.x() - 4, center.y() - 2)
            path.lineTo(center.x() + 4, center.y() - 2)
            path.lineTo(center.x(), center.y() + 3)
            path.closeSubpath()
            painter.drawPath(path)
            painter.restore()
        if is_boolean and cell_option.checkState == Qt.CheckState.Checked:
            bounds = QRectF(0, 0, 12, 8)
            bounds.moveCenter(QRectF(cell_option.rect).center())
            path = QPainterPath()
            path.moveTo(bounds.left(), bounds.top() + 4)
            path.lineTo(bounds.left() + 4, bounds.bottom())
            path.lineTo(bounds.right(), bounds.top())
            role = QPalette.ColorRole.HighlightedText if cell_option.state & QStyle.StateFlag.State_Selected else QPalette.ColorRole.Text
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(cell_option.palette.color(role), 1.8, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            painter.restore()
        self._paint_grid(painter, option, index, table, style, cell_option)

    def _paint_grid(self, painter, option, index, table, style, cell_option):
        """绘制单元格网格线。"""
        settings = getattr(table, "_editor_settings", None)
        grid_color = (
            QColor(settings.table_grid)
            if settings is not None
            else QColor.fromRgba(
                style.styleHint(
                    QStyle.StyleHint.SH_Table_GridLineColor,
                    None,
                    cell_option.widget,
                ) & 0xffffffff
            )
        )
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        if index.column() < index.model().columnCount() - 1:
            painter.fillRect(option.rect.right(), option.rect.top(), 1, option.rect.height(), grid_color)
        if index.row() < index.model().rowCount() - 1 or (
            isinstance(table, StructureTableView)
            and not table._fit_content
            and option.rect.bottom() < table.viewport().height() - 1
        ):
            painter.fillRect(option.rect.left(), option.rect.bottom(), option.rect.width(), 1, grid_color)
        elif (
            isinstance(table, StructureTableView)
            and not table._show_bottom_border
            and table._bottom_selection_active
            and table.selectionModel().isSelected(index)
        ):
            selection_color = QColor(
                table._editor_settings.table_selection_background
                if table._editor_settings is not None
                else cell_option.palette.color(QPalette.ColorRole.Highlight)
            )
            painter.fillRect(option.rect.left(), option.rect.bottom(), option.rect.width(), 1, selection_color)
        painter.restore()

    def _update_color_pattern(self, settings: EditorSettings) -> None:
        colors = (
            settings.keyword_color, settings.function_color, settings.user_type_color, settings.builtin_type_color,
            settings.component_color, settings.global_variable_color, settings.local_variable_color,
            settings.member_variable_color, settings.parameter_color, settings.constant_color,
        )
        key = (id(self.syntax_registry), self.project_symbols, colors)
        if key == self._color_key:
            return
        self._color_key = key
        colored_words: dict[str, QColor] = {}
        if self.syntax_registry is not None:
            for category, color in zip(("system_keyword", "library_function", "library_type", "builtin_type"), colors):
                colored_words.update(dict.fromkeys(self.syntax_registry.names(category), QColor(color)))
        symbols = self.project_symbols
        if symbols is not None:
            for names, color in (
                (symbols.user_functions, settings.function_color), (symbols.user_types, settings.user_type_color),
                (symbols.components, settings.component_color), (symbols.global_variables, settings.global_variable_color),
                (symbols.local_variables, settings.local_variable_color), (symbols.member_variables, settings.member_variable_color),
                (symbols.parameters, settings.parameter_color), (symbols.constants, settings.constant_color),
            ):
                colored_words.update(dict.fromkeys(names, QColor(color)))
        self._colored_words = colored_words
        alternatives = "|".join(re.escape(name) for name in sorted(colored_words, key=len, reverse=True))
        self._color_pattern = re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)") if alternatives else None

    def _draw_highlighted_text(self, painter, style, option, text, table) -> bool:
        """保持 Qt 单元格排版，按完整名称叠加编辑器语义色。"""
        if table._editor_settings is None or option.state & QStyle.StateFlag.State_Selected:
            return False
        self._update_color_pattern(table._editor_settings)
        if self._color_pattern is None:
            return False
        text_rect = self._text_rect(style, option)
        if text_rect.width() <= 0 or "\n" in text:
            return False
        text = option.fontMetrics.elidedText(text, option.textElideMode, text_rect.width())
        formats = []
        for match in self._color_pattern.finditer(text):
            span = QTextLayout.FormatRange()
            span.start = qt_character_offset(text, match.start() + 1)
            span.length = qt_character_offset(match.group(), len(match.group()) + 1)
            span.format = QTextCharFormat()
            span.format.setForeground(self._colored_words[match.group()])
            formats.append(span)
        if not formats:
            return False
        layout = QTextLayout(text, option.font)
        layout.setFormats(formats)
        text_top = self._layout_cell_text(layout, option, text_rect)
        option.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        painter.save()
        painter.setClipRect(text_rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(option.palette.color(QPalette.ColorRole.Text))
        layout.draw(painter, QPoint(text_rect.left(), text_top))
        painter.restore()
        return True

    @staticmethod
    def _text_rect(style, option):
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, option.widget)
        margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, option.widget) + 1
        return text_rect.adjusted(margin, 0, -margin, 0)

    @staticmethod
    def _layout_cell_text(layout, option, text_rect) -> int:
        """单行布局按 Qt 单元格样式取整，着色和编辑态共用。"""
        text_option = QTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.ManualWrap)
        text_option.setTextDirection(option.direction)
        text_option.setAlignment(QStyle.visualAlignment(option.direction, option.displayAlignment))
        layout.setTextOption(text_option)
        layout.beginLayout()
        line = layout.createLine()
        line.setLineWidth(max(1, text_rect.width()))
        layout.endLayout()
        return QStyle.alignedRect(
            option.direction, option.displayAlignment, layout.boundingRect().size().toSize(), text_rect,
        ).top()

    @staticmethod
    def _content_rect(rect, index):
        right = int(index.column() < index.model().columnCount() - 1)
        # 最后一行新增后会变成中间行；若只为中间行预留底部网格像素，
        # 原最后一行的文字和编辑框会突然缩小一像素。所有行统一预留。
        return rect.adjusted(0, 0, -right, -1)

    def editorEvent(self, event, model, option, index):
        if model.column_for_index(index).kind != "bool":
            return super().editorEvent(event, model, option, index)
        flags = index.flags()
        if not flags & Qt.ItemFlag.ItemIsEnabled or not flags & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        if not option.state & QStyle.StateFlag.State_Enabled:
            return False
        event_type = event.type()
        if event_type in {QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick}:
            pressed_index = self._pressed_check_index
            self._pressed_check_index = QPersistentModelIndex()
            if event.button() != Qt.MouseButton.LeftButton or event.modifiers() != Qt.KeyboardModifier.NoModifier:
                return False
            if not option.rect.contains(event.position().toPoint()):
                return False
            if event_type == QEvent.Type.MouseButtonPress:
                self._pressed_check_index = QPersistentModelIndex(index)
                return False
            if event_type == QEvent.Type.MouseButtonDblClick or pressed_index != index:
                return True
        elif event_type == QEvent.Type.KeyPress:
            if event.key() not in {Qt.Key.Key_Space, Qt.Key.Key_Select} or event.modifiers() != Qt.KeyboardModifier.NoModifier:
                return False
            if event.isAutoRepeat():
                return True
        else:
            return False
        checked = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        return model.setData(index, Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked,
                             Qt.ItemDataRole.CheckStateRole)

    @property
    def pending(self) -> bool:
        editor = self.active_editor
        if editor is None:
            return False
        value = (
            editor.currentData()
            if isinstance(editor, QComboBox) and editor.property("resource_kind_editor")
            else editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        )
        return value != editor.property("original_value")

    def createEditor(self, parent, option, index):
        column_kind = index.model().column_for_index(index).kind
        if column_kind == "resource_kind":
            editor = QComboBox(parent)
            editor.setFrame(False)
            cell_option = QStyleOptionViewItem(option)
            self.initStyleOption(cell_option, index)
            foreground = cell_option.palette.color(QPalette.ColorRole.Text).name()
            # 在创建内部文本框和连接补全前设置组合框文字色。Qt 使用
            # 组合框样式绘制选中文本，只修改内部文本框调色板仍会变白。
            editor.setStyleSheet(
                f"QComboBox {{ color: {foreground}; selection-color: {foreground}; }}"
            )
            editor.setProperty("semantic_foreground", foreground)
            editor.setEditable(True)
            editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            for key, label in index.model().available_resource_kinds():
                editor.addItem(label, key)
            editor.setCompleter(None)
            configure_type_combo_completion(
                editor, [editor.itemText(row) for row in range(editor.count())], category="项目资源",
            )
            editor.setProperty("resource_kind_editor", True)
        else:
            editor = CellLineEdit(parent)
            editor.setFrame(False)
            if column_kind == "type":
                model, column = index.model(), index.column()
                configure_type_input_completion(editor, lambda: model.available_types(column))
            if index.model().column_for_index(index).field == "name":
                # 声明名称在输入阶段就限制为与模型校验一致的标识符，
                # 允许清空以便用户替换已有的非法名称。
                editor.setValidator(DeclarationNameValidator(editor))
                editor.inputRejected.connect(lambda: QApplication.beep())
        self.active_editor = editor
        self.editing_index = QPersistentModelIndex(index)
        editor.setProperty("cursor_at_start", self._cursor_at_start_requested)
        editor.setProperty("cursor_at_end", self._cursor_at_end_requested)
        self.clear_cursor_request()
        table = self.parent()
        if isinstance(table, StructureTableView):
            # 单元格编辑器是双击时动态创建的，必须同步交给页面级右键
            # 协调器，否则编辑状态下会重新出现 Qt 默认菜单。
            controller = table._selection_controller
            register = getattr(controller, "register_context_menu_widget", None)
            if callable(register):
                register(editor)
            registrar = table._context_menu_registrar
            if callable(registrar):
                registrar(editor)
        if isinstance(editor, QComboBox):
            # QTableView 只会给组合框本身安装代理事件过滤器；键盘输入实际
            # 落在内部文本框，必须显式接入相同的剪贴板和提交逻辑。
            line_editor = self._line_editor(editor)
            line_editor.installEventFilter(self)
            if isinstance(table, StructureTableView) and callable(register):
                register(line_editor)
            if isinstance(table, StructureTableView) and callable(table._context_menu_registrar):
                table._context_menu_registrar(line_editor)
        if isinstance(table, QTableView):
            # 创建编辑框时显式同步，确保设置早于本次编辑时也能立即生效。
            self.apply_editor_font(table.font())
        editor.setProperty("commit_ok", True)
        editor.setProperty("original_value", str(index.data(Qt.ItemDataRole.EditRole) or ""))
        if isinstance(editor, QComboBox):
            editor.currentTextChanged.connect(self.draft_changed)
        else:
            editor.textChanged.connect(self.draft_changed)
        if isinstance(table, StructureTableView):
            # 编辑草稿尚未提交到模型，单靠 dataChanged 无法及时撑开列宽。
            # 监听实际输入框，确保用户键入或删除文字时都能即时重算当前列。
            cell_index = QPersistentModelIndex(index)
            line_editor = self._line_editor(editor)
            line_editor.textChanged.connect(
                lambda value, table=table, cell_index=cell_index:
                table.fit_column_to_editor(cell_index, value)
            )
        return editor

    @staticmethod
    def _configure_combo_popup(editor: QComboBox) -> None:
        """按最长候选项撑开原生下拉列表，避免类型名称被省略。"""
        view = editor.view()
        if view is None:
            return
        view.setFont(editor.font())
        metrics = editor.fontMetrics()
        longest = max(
            (metrics.horizontalAdvance(editor.itemText(row)) for row in range(editor.count())),
            default=0,
        )
        view.setUniformItemSizes(True)
        foreground = str(editor.property("semantic_foreground") or themes.current_palette().text)
        view.setStyleSheet(
            f"QAbstractItemView {{ padding: 2px 0; color: {foreground}; selection-color: {foreground}; }}"
            f" QAbstractItemView::item {{ padding: 3px 8px; min-height: {mixed_text_height(editor.font())}px; }}"
            f" QAbstractItemView::item:selected {{ color: {foreground}; }}"
        )
        # 按实际候选委托测量，并预留滚动条、内边距和外框；使用最终
        # 编辑字体计算，不能在创建组合框时沿用界面默认的小字号。
        content_width = max(longest + 16, view.sizeHintForColumn(0))
        scroll_width = view.verticalScrollBar().sizeHint().width()
        view.setMinimumWidth(max(editor.width(), content_width + scroll_width + 2 * view.frameWidth() + 4))

    @staticmethod
    def _line_editor(editor: QLineEdit | QComboBox) -> QLineEdit:
        """返回单元格使用的文本编辑器，并防御异常 Qt 状态。"""
        if isinstance(editor, QLineEdit):
            return editor
        try:
            line_editor = editor.lineEdit()
        except RuntimeError as error:
            raise RuntimeError("单元格编辑器已经销毁") from error
        if line_editor is None:
            raise RuntimeError("可编辑下拉框缺少文本编辑器")
        return line_editor

    def apply_editor_font(self, font: QFont) -> None:
        """把表格字体即时同步到当前单元格编辑器。"""
        editor = self.active_editor
        if editor is None:
            return
        editor.setFont(font)
        line_editor = self._line_editor(editor)
        line_editor.setFont(font)
        if isinstance(editor, QComboBox):
            self._configure_combo_popup(editor)

    def setEditorData(self, editor, index):
        value = str(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setProperty("original_value", value)
        line_editor = self._line_editor(editor)
        # 从模型填入原值并非编辑草稿；阻断代理转发的修改通知，
        # 保留输入框自身信号，让自动列宽和可编辑下拉框照常同步。
        with QSignalBlocker(self):
            if isinstance(editor, QComboBox):
                if index.model().column_for_index(index).kind == "resource_kind":
                    editor.setCurrentIndex(max(0, editor.findData(value)))
                else:
                    editor.setCurrentText(value)
            else:
                editor.setText(value)
        if editor.property("cursor_at_start"):
            line_editor.deselect()
            line_editor.setCursorPosition(0)
        elif editor.property("cursor_at_end"):
            line_editor.deselect()
            line_editor.setCursorPosition(len(value))
        else:
            line_editor.setSelection(len(value), -len(value))

    def updateEditorGeometry(self, editor, option, index):
        cell_option = QStyleOptionViewItem(option)
        self.initStyleOption(cell_option, index)
        table = self.parent()
        if isinstance(table, QTableView):
            # 与显示路径使用同一字体，避免进入编辑状态后因样式表回退到
            # 界面默认字体，造成字号变化和文字位置跳动。
            cell_option.font = table.font()
            cell_option.fontMetrics = table.fontMetrics()
        cell_option.rect = self._content_rect(option.rect, index)
        editor.setLayoutDirection(cell_option.direction)
        editor.setGeometry(cell_option.rect)
        line_editor = self._line_editor(editor)
        foreground = cell_option.palette.color(QPalette.ColorRole.Text).name()
        table_settings = getattr(table, "_editor_settings", None)
        background = (
            QColor(table_settings.table_background)
            if table_settings is not None else cell_option.palette.color(QPalette.ColorRole.Base)
        )
        selection_background = (
            QColor(table_settings.table_selection_background)
            if table_settings is not None else cell_option.palette.color(QPalette.ColorRole.Highlight)
        )
        selection_foreground = (
            QColor(table_settings.table_selection_foreground)
            if table_settings is not None else cell_option.palette.color(QPalette.ColorRole.HighlightedText)
        )
        if index.model().column_for_index(index).kind in {"type", "resource_kind"}:
            # 类型输入时即使全选也保持语义颜色，不使用表格整行选中的白色。
            selection_foreground = QColor(foreground)
        line_editor.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        editor.ensurePolished()
        line_editor.ensurePolished()
        # 表格层的通用文字色优先于 palette；直接为内部文本框设置
        # 模型提供的语义颜色，保留文本框实例及首拼补全信号。
        line_editor.setStyleSheet(
            f"background-color: {background.name()}; color: {foreground};"
            f" selection-background-color: {selection_background.name()};"
            f" selection-color: {selection_foreground.name()};"
        )
        # 样式初始化可能清除编辑器创建阶段设置的显式字体，必须在
        # polished 之后重新应用，确保文本框和资源类别下拉框都不回退。
        editor.setFont(cell_option.font)
        line_editor.setFont(cell_option.font)
        if isinstance(editor, QComboBox):
            self._configure_combo_popup(editor)
        style = cell_option.widget.style() if cell_option.widget else QApplication.style()
        text_rect = self._text_rect(style, cell_option)
        text_layout = QTextLayout(cell_option.text or " ", cell_option.font)
        text_top = self._layout_cell_text(text_layout, cell_option, text_rect)
        # QLineEdit 将文字上升高度按 Qt 的规则取整，再放到编辑框基线。
        baseline = text_top + int(text_layout.lineAt(0).ascent() + 0.5)
        frame_option = QStyleOptionFrame()
        line_editor.initStyleOption(frame_option)
        contents = line_editor.style().subElementRect(QStyle.SubElement.SE_LineEditContents, frame_option, line_editor)
        parent_widget = editor.parentWidget()
        if parent_widget is None:
            raise RuntimeError("单元格编辑器缺少父控件")
        origin = line_editor.mapTo(parent_widget, contents.topLeft())
        contents_right = line_editor.mapTo(parent_widget, contents.bottomRight()).x()
        left_margin = text_rect.left() - origin.x() - self.LINE_EDIT_HORIZONTAL_MARGIN
        top_margin = baseline - origin.y() - line_editor.fontMetrics().ascent() - self.LINE_EDIT_VERTICAL_MARGIN
        right_margin = contents_right - text_rect.right() + self.LINE_EDIT_HORIZONTAL_MARGIN
        line_editor.setTextMargins(left_margin, top_margin, right_margin, 0)

    def setModelData(self, editor, model, index):
        value = (
            editor.currentData()
            if isinstance(editor, QComboBox)
            and index.model().column_for_index(index).kind == "resource_kind"
            else editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        )
        accepted = model.setData(index, value)
        editor.setProperty("commit_ok", accepted)
        if accepted:
            editor.setProperty("original_value", value)

    def destroyEditor(self, editor, index):
        if self.active_editor is editor:
            self.active_editor = None
        super().destroyEditor(editor, index)
        self.draft_changed.emit()

    def submit(self) -> bool:
        editor = self.active_editor
        if editor is None or self._submitting:
            return True
        self._submitting = True
        try:
            self.commitData.emit(editor)
            if not editor.property("commit_ok"):
                editor.setFocus()
                return False
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
            return True
        finally:
            self._submitting = False

    def cancel(self) -> None:
        if self.active_editor is not None:
            self.closeEditor.emit(self.active_editor, QAbstractItemDelegate.EndEditHint.RevertModelCache)

    def eventFilter(self, watched, event):
        active_editor = self.active_editor
        if active_editor is not None:
            try:
                line_editor = self._line_editor(active_editor)
            except (RuntimeError, RuntimeWarning):
                # Qt 在页面关闭时可能先销毁下拉框，再发送最后一个事件；
                # 代理不能继续访问已失效的 C++ 对象。
                self.active_editor = None
                return False
            table = self.parent()
            if (
                watched in {active_editor, line_editor}
                and event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
                and isinstance(table, StructureTableView)
            ):
                table._begin_editor_mouse_drag(event)
            if (
                watched in {active_editor, line_editor}
                and event.type() == QEvent.Type.ShortcutOverride
                and isinstance(table, StructureTableView)
                and (table._is_context_new_shortcut(event) or table._is_variable_shortcut(event))
            ):
                event.accept()
                return True
            if (
                watched in {active_editor, line_editor}
                and event.type() == QEvent.Type.KeyPress
            ):
                key = event.key()
                if isinstance(table, StructureTableView):
                    if table._handle_structure_shortcut(event):
                        return True
                    if table._selection_controller is not None and table._selection_key_handled(event):
                        return True
                    if event.matches(QKeySequence.StandardKey.SelectAll):
                        table.select_all_rows()
                        return True
                    if event.matches(QKeySequence.StandardKey.Copy) and not line_editor.hasSelectedText():
                        table.copy()
                        return True
                    if event.matches(QKeySequence.StandardKey.Cut) and not line_editor.hasSelectedText():
                        table.cut()
                        return True
                    if event.matches(QKeySequence.StandardKey.Paste):
                        clipboard_text = QApplication.clipboard().text()
                        normalized = clipboard_text.replace("\r\n", "\n").replace("\r", "\n")
                        if "\n" in normalized or "\t" in normalized or any(
                            line.strip().startswith(".")
                            for line in normalized.split("\n")
                            if line.strip()
                        ):
                            table.paste()
                            return True
                        if isinstance(line_editor, CellLineEdit) and not line_editor._identifier_input_allowed(normalized):
                            QApplication.beep()
                            return True
                if key in {Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
                    current_row = table.currentIndex().row() if isinstance(table, StructureTableView) else -1
                    if key in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and isinstance(table, StructureTableView):
                        # 回车提交和新增由表格统一处理，避免全局变量/数据类型
                        # 依赖 singleShot(0) 才执行，表现为按键有延时。
                        table.finish_enter(active_editor, current_row)
                        return True
                    self.commitData.emit(active_editor)
                    if active_editor.property("commit_ok"):
                        hint = QAbstractItemDelegate.EndEditHint.NoHint
                        if key == Qt.Key.Key_Tab:
                            hint = QAbstractItemDelegate.EndEditHint.EditNextItem
                        elif key == Qt.Key.Key_Backtab:
                            hint = QAbstractItemDelegate.EndEditHint.EditPreviousItem
                        self.closeEditor.emit(active_editor, hint)
                    return True
            if watched is active_editor and event.type() == QEvent.Type.FocusOut:
                if QApplication.activePopupWidget() is not None:
                    return False
                self.submit()
                return False
        return super().eventFilter(watched, event)


class StructureTableView(QTableView):
    focused = Signal(object)
    position_changed = Signal()
    draft_changed = Signal()
    # 列宽或表格高度变化后通知所属声明块重新同步组宽度。
    dimensions_changed = Signal()

    def __init__(self, model, parent=None, syntax_registry: SyntaxRegistry | None = None, *,
                 read_only: bool = False, fit_content: bool = True):
        super().__init__(parent)
        self.read_only = read_only
        self._fit_content = fit_content
        self._edit_click_position = QPoint()
        self._first_line_number = 1
        self._selection_controller = None
        self._mouse_press_position = QPoint()
        self._mouse_press_row = -1
        self._mouse_press_active = False
        self._mouse_dragged = False
        self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
        self._editor_mouse_drag_row = -1
        self._editor_mouse_drag_bounds = (0, 0)
        self._editor_mouse_drag_started = False
        self._header_mouse_press_position = QPoint()
        self._header_mouse_dragged = False
        self._header_mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
        self._header_selection_requested = False
        self._bottom_selection_active = False
        self._context_add_callback = None
        self._child_actions: list[tuple[str, Callable[[], object]]] = []
        self._context_menu_registrar = None
        self._context_add_handles_rows = False
        self._context_delete_callback = None
        self._path_picker_callback = None
        self._enter_add_callback = None
        self._enter_insert_target: tuple[str, Callable[[str, int], None], Callable[[], int] | None] | None = None
        # 连续声明表只保留上一张表的底边，避免相邻外框叠成两像素粗线。
        self._show_top_border = True
        self._show_bottom_border = True
        self._editor_settings: EditorSettings | None = None
        self._uniform_width: int | None = None
        self._uniform_width_guard = False
        # 空表只绘制表头。新增声明统一通过右键菜单、快捷键或关联结构
        # 的回车入口完成，不能用一行虚拟数据撑高表格，否则表头下方会
        # 出现无法定位到真实节点的空白行。
        self.setModel(model)
        self.setHorizontalHeader(StructureHeaderView(self))
        self.setObjectName("StructureTable")
        self.setAccessibleName({
            "assembly": "程序集声明表",
            "assembly_variables": "程序集变量或类成员表",
            "global_variables": "全局变量表",
            "type_definitions": "数据类型声明表",
            "members": "数据类型成员表",
            "declaration": "子程序声明表",
            "parameters": "参数表",
            "variables": "局部变量表",
            "statements": "代码行表",
            "constants": "常量表",
            "resources": "资源表",
        }.get(model.section, "声明表"))
        # 单元格显示状态由样式提供统一内边距；编辑器几何继续使用
        # SE_ItemViewItemText，因此双击进入编辑后文字不会跳回单元格边缘。
        self.setStyleSheet(
            "QTableView#StructureTable::item {"
            f" padding: {TABLE_CELL_VERTICAL_PADDING}px "
            f"{TABLE_CELL_HORIZONTAL_PADDING}px;"
            " }"
        )
        self.cell_delegate = CellDelegate(self, syntax_registry)
        self.setItemDelegate(self.cell_delegate)
        self.cell_delegate.draft_changed.connect(self.draft_changed)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.AnyKeyPressed)
        if self.read_only:
            self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAlternatingRowColors(False)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTabKeyNavigation(True)
        self.verticalHeader().setDefaultSectionSize(24)
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.verticalHeader().hide()
        self.horizontalHeader().setMinimumSectionSize(36)
        self.horizontalHeader().setStretchLastSection(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for header in (self.horizontalHeader(), self.verticalHeader()):
            header.setHighlightSections(False)
            header.setSectionsClickable(False)
            header.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # 表头默认不参与 QTableView 的选择模型；通过事件过滤把它接入
        # 结构行选择，避免单击或拖动到表头时选区突然中断。
        self.horizontalHeader().installEventFilter(self)
        # 鼠标事件通常由表头的 viewport 接收，必须同时过滤 viewport，
        # 否则按下表头时不会进入整页选择协调逻辑。
        self.horizontalHeader().viewport().installEventFilter(self)
        self.viewport().installEventFilter(self)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for position, column in enumerate(model.columns):
            self.setColumnWidth(position, column.width)
            if column.kind in {"bool", "flow"}:
                self.horizontalHeader().setSectionResizeMode(position, QHeaderView.ResizeMode.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        if not self._fit_content:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.horizontalHeader().setStretchLastSection(True)
            self.horizontalScrollBar().rangeChanged.connect(lambda *_: self.fit_height())
        self.clicked.connect(self._edit_clicked_cell)
        self.selectionModel().selectionChanged.connect(
            lambda *_args: self._update_header_selection()
        )
        self.selectionModel().currentChanged.connect(self._current_index_changed)
        model.modelReset.connect(self._refresh_dimensions)
        model.rowsInserted.connect(self._refresh_inserted_row)
        model.rowsRemoved.connect(lambda *_: self.fit_height())
        model.dataChanged.connect(self._refresh_changed_columns)
        self.horizontalHeader().sectionResized.connect(lambda *_: self.fit_height())
        self._refresh_dimensions()

    def _current_index_changed(self, current, _previous) -> None:
        """同步表格当前单元格和外层光标状态。"""
        self.position_changed.emit()

    def _update_header_selection(self) -> None:
        """让表头选区状态与当前表格行选区保持同步。"""
        has_selection = self.selectionModel().hasSelection()
        if not has_selection:
            self._header_selection_requested = False
        header = self.horizontalHeader()
        if isinstance(header, StructureHeaderView):
            active = self._header_selection_requested and has_selection
            last_row = self.model().rowCount() - 1
            bottom_active = (
                not self._show_bottom_border
                and last_row >= 0
                and self.selectionModel().isSelected(self.model().index(last_row, 0))
            )
            if header._selection_active != active or self._bottom_selection_active != bottom_active:
                header.set_selection_active(active)
                self._bottom_selection_active = bottom_active
                if self._editor_settings is not None:
                    self._apply_table_stylesheet(self._editor_settings)

    def set_selection_controller(self, controller) -> None:
        """接入组合代码页的跨控件选择协调器。"""
        self._selection_controller = controller
        register = getattr(controller, "register_context_menu_widget", None)
        if callable(register):
            register(self)
            register(self.viewport())

    def add_child_action(self, label: str, callback: Callable[[], object]) -> None:
        """在父声明表上提供新增子项的入口，空子表无需占位。"""
        self._child_actions.append((label, callback))

    def set_context_add_callback(
        self,
        callback,
        *,
        handles_row_insertion: bool = False,
    ) -> None:
        """设置声明文件菜单首项的新建动作。"""
        self._context_add_callback = callback
        self._context_add_handles_rows = bool(handles_row_insertion)

    def set_context_menu_registrar(self, registrar) -> None:
        """让独立声明页也能接管动态单元格编辑器的右键菜单。"""
        self._context_menu_registrar = registrar

    def set_context_delete_callback(self, callback) -> None:
        """设置声明块整行删除动作，由页面处理跨表格结构刷新。"""
        self._context_delete_callback = callback

    def set_path_picker_callback(self, callback) -> None:
        """设置只读路径列的双击选择回调。"""
        self._path_picker_callback = callback

    def request_context_add(self) -> bool:
        """请求页面执行结构级新增；普通表格返回未处理。"""
        if (
            not self._context_add_handles_rows
            or not callable(self._context_add_callback)
        ):
            return False
        self._context_add_callback()
        return True

    def request_context_new(self) -> bool:
        """执行声明页“新建”动作，供菜单和快捷键共用。"""
        if not callable(self._context_add_callback):
            return False
        if not self.submit():
            return True
        self._context_add_callback()
        return True

    def _is_context_new_shortcut(self, event) -> bool:
        """声明页优先处理单元格 Ctrl+N，避免主窗口新建项目动作抢占。"""
        return bool(
            callable(self._context_add_callback)
            and event.key() == Qt.Key.Key_N
            and event.modifiers() == Qt.KeyboardModifier.ControlModifier
        )

    def _is_variable_shortcut(self, event) -> bool:
        """判断当前变量表是否支持统一的局部变量插入快捷键。"""
        if (
            event.key() != Qt.Key.Key_L
            or event.modifiers() != Qt.KeyboardModifier.ControlModifier
        ):
            return False
        controller = self._selection_controller
        handler = getattr(controller, "can_handle_variable_shortcut", None)
        return bool(callable(handler) and handler(self))

    def _handle_structure_shortcut(self, event) -> bool:
        """表格和动态单元格共用新建、删除和编辑当前行的事件分派。"""
        if self._is_context_new_shortcut(event):
            return self.request_context_new()
        if self._is_variable_shortcut(event):
            handler = getattr(self._selection_controller, "handle_variable_shortcut", None)
            return bool(callable(handler) and handler(self, event))
        if event.key() == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.NoModifier:
            self.delete_selected()
            return True
        if (event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}
                and event.modifiers() == Qt.KeyboardModifier.ShiftModifier):
            self._edit_current_row()
            return True
        return False

    def set_enter_add_callback(self, callback, *, trigger_column: int = 0) -> None:
        """设置当前行按回车新增关联结构项的回调。"""
        del trigger_column
        self._enter_add_callback = callback

    def set_enter_insert_target(
        self, target_section: str, callback: Callable[[str, int], None], *,
        target_position: Callable[[], int] | None = None,
    ) -> None:
        """为名称回车提供单次事务的插入目标和新行定位动作。"""
        self._enter_insert_target = (target_section, callback, target_position)

    def handle_enter_add(self, row: int) -> None:
        """按当前结构块新增下一项，名称先保持为空。"""
        if callable(self._enter_add_callback):
            self._enter_add_callback(self, row)
            return
        self.add_row(row + 1, blank_name=True)

    def finish_enter(self, editor=None, current_row: int | None = None) -> bool:
        """统一处理所有表格编辑器的回车提交和关联行新增。"""
        editor = editor or self.cell_delegate.active_editor
        if editor is not None and self.cell_delegate.active_editor is not editor:
            return False
        row = current_row
        if row is None:
            index = self.currentIndex()
            row = index.row() if index.isValid() else -1
        updates_enabled = self.updatesEnabled()
        if updates_enabled:
            self.setUpdatesEnabled(False)
        try:
            if (editor is not None and self._enter_insert_target is not None
                    and self.currentIndex().column() == 0
                    and self.model().columns[0].field == "name"):
                target_section, reveal, target_position = self._enter_insert_target
                value = self.cell_delegate._line_editor(editor).text()
                position = row + 1 if target_section == self.model().section else 0
                if target_position is not None:
                    position = target_position()
                node_id = self.model().update_name_and_insert(
                    row, value, target_section, position
                )
                if node_id is None:
                    editor.setFocus()
                    return False
                self.cell_delegate.closeEditor.emit(
                    editor, QAbstractItemDelegate.EndEditHint.NoHint
                )
                reveal(node_id, position)
                return True
            if not self.submit():
                return False
            if callable(self._enter_add_callback) or (
                self.model().section not in {"assembly", "declaration"}
                and (editor is None or self.model().section != "statements")
            ):
                self.handle_enter_add(row)
            return True
        finally:
            if updates_enabled:
                self.setUpdatesEnabled(True)
                self.viewport().update()

    def _selection_key_handled(self, event) -> bool:
        controller = self._selection_controller
        return bool(
            controller is not None
            and controller.handle_selection_key(self, event)
        )

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """把系统字体同步到表格、表头和正在编辑的单元格。"""
        settings = settings.normalized()
        model = self.model()
        if isinstance(model, StructureTableModel):
            settings = model.apply_editor_settings(settings)
        self._editor_settings = settings
        font = QFont(settings.font_family, settings.font_size)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor(settings.table_background))
        palette.setColor(QPalette.ColorRole.Text, QColor(settings.table_foreground))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(settings.table_selection_background))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(settings.table_selection_foreground))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(settings.table_background))
        self.setPalette(palette)
        self.horizontalHeader().setPalette(palette)
        # 网格由 CellDelegate 在单元格边缘绘制一次；Qt 原生网格会先缩小
        # 委托区域，再在相邻像素补线，叠加后内部线宽变成两像素。
        self.setShowGrid(False)
        self.setGridStyle(Qt.PenStyle.SolidLine)
        self._apply_table_stylesheet(settings)
        self.setFont(font)
        self.viewport().setFont(font)
        for header in (self.horizontalHeader(), self.verticalHeader()):
            header.setFont(font)
            # 全局主题通过 QHeaderView::section 绘制标题。Qt 的样式表代理会
            # 为这个子控件保留应用默认字体，即使表头控件本身已经 setFont，
            # 因而会出现表头变高但标题字号不变。把编辑器字体同时写入实际
            # 绘制规则，标题字体名称和大小才能与表格正文保持一致。
            escaped_family = font.family().replace("\\", "\\\\").replace('"', '\\"')
            header.setStyleSheet(
                "QHeaderView::section {"
                f' font-family: "{escaped_family}";'
                f" font-size: {font.pointSize()}pt;"
                f" background: {settings.table_header_background};"
                f" color: {settings.table_header_foreground};"
                " border: none;"
            " border-right: none;"
                f" border-bottom: 1px solid {settings.table_grid};"
                " }"
                " QHeaderView::section:last, QHeaderView::section:only-one {"
                " border-right: none;"
                " font-weight: normal; padding: 3px 6px;"
                " }"
            )
        self.cell_delegate.apply_editor_font(font)
        self._refresh_dimensions()
        # 活动编辑框的字体变化后需要重算基线和边距，否则文字仍会按旧
        # 字号定位，在单元格内出现上移、下沉或裁切。
        if self.cell_delegate.active_editor is not None:
            self.updateEditorGeometries()
        self.horizontalHeader().update()
        self.viewport().update()
        self._update_header_selection()

    def _apply_table_stylesheet(self, settings: EditorSettings) -> None:
        """同步固定网格外框和相接表格末行背景。"""
        # 顶部外框始终属于表格网格。表头参与多选时若改为选中背景色，
        # 外框会和高亮区域融为一体，视觉上就像表格线消失。
        top_color = settings.table_grid
        # 相接的表格即使关闭底边，Qt 仍为框架预留一像素。将这一像素
        # 绘成相邻单元格的背景，避免选中“子程序名”后出现深色横线。
        bottom_color = (
            settings.table_grid if self._show_bottom_border else
            settings.table_selection_background if self._bottom_selection_active else
            settings.table_background
        )
        self.setStyleSheet(
            "QTableView#StructureTable {"
            f" background: {settings.table_background}; color: {settings.table_foreground};"
            f" gridline-color: {settings.table_grid};"
            f" selection-background-color: {settings.table_selection_background};"
            f" selection-color: {settings.table_selection_foreground};"
            " border: 1px solid " + settings.table_grid + ";"
            f" border-top: {'1px' if self._show_top_border else '0px'} solid {top_color};"
            f" border-bottom: 1px solid {bottom_color};"
            " outline: none; }"
            " QTableView#StructureTable::item {"
            f" padding: {TABLE_CELL_VERTICAL_PADDING}px {TABLE_CELL_HORIZONTAL_PADDING}px; }}"
            " QTableView#StructureTable QHeaderView::section {"
            f" background: {settings.table_header_background}; color: {settings.table_header_foreground};"
            f" border-right: 1px solid {settings.table_grid}; border-bottom: 1px solid {settings.table_grid};"
            " font-weight: normal; padding: 3px 6px; }"
            # 在表格层设置编辑控件样式，避免编辑时回退到原生白底，
            # 同时保留组合框内部文本框及已连接的补全信号。
            " QTableView#StructureTable QLineEdit, QTableView#StructureTable QComboBox {"
            f" background: {settings.table_background}; color: {settings.table_foreground};"
            f" selection-background-color: {settings.table_selection_background};"
            f" selection-color: {settings.table_selection_foreground};"
            " border: 0; border-radius: 0; padding: 0; min-height: 0; }"
            " QTableView#StructureTable QComboBox::drop-down { border: 0; width: 20px; background: transparent; }"
            " QTableView#StructureTable QComboBox::down-arrow {"
            f" image: url(\"{Path(__file__).with_name('assets').as_posix()}/table_dropdown.svg\");"
            " width: 8px; height: 5px; }"
        )

    def set_outer_border_sides(
        self,
        *,
        top: bool | None = None,
        bottom: bool | None = None,
    ) -> None:
        """设置表格外框上下边线，连续表格共享一条分隔线。"""
        previous = (self._show_top_border, self._show_bottom_border)
        if top is not None:
            self._show_top_border = bool(top)
        if bottom is not None:
            self._show_bottom_border = bool(bottom)
        if previous == (self._show_top_border, self._show_bottom_border):
            return
        # 边线变化只影响框架和尺寸，复用已有字体、表头和列宽。
        if self._editor_settings is not None:
            self._apply_table_stylesheet(self._editor_settings)
            self.fit_height()

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        """更新后续单元格编辑器持有的语法注册表。"""
        self.cell_delegate.syntax_registry = registry

    def set_project_symbols(self, symbols: EditorSymbolSet | None) -> None:
        """更新单元格着色用的项目符号。"""
        if symbols == self.cell_delegate.project_symbols:
            return
        self.cell_delegate.project_symbols = symbols
        self.viewport().update()

    def fit_height(self) -> None:
        # 24px 保持默认紧凑布局；大字号则按实际字形高度扩展，确保表头、
        # 参数、变量以及活动输入框中的文字都不会被上下裁切。
        section_height = max(
            24,
            mixed_text_height(self.font()) + 2 * TABLE_CELL_VERTICAL_PADDING + 2,
        )
        self.verticalHeader().setDefaultSectionSize(section_height)
        rows = self.model().rowCount()
        self.horizontalHeader().setFixedHeight(section_height)
        # 有数据时上下外框各占一像素；空表的表头底线已经占用最后一行，
        # 只再保留顶部外框，避免表头底线和表格底框相邻叠成粗线。
        frame_count = 1 if rows == 0 else 2
        target_height = (
            section_height
            + rows * self.verticalHeader().defaultSectionSize()
            + frame_count * self.frameWidth()
        )
        if not self._fit_content:
            # 少量行时把底边收在最后一行，大列表仍由表格自身滚动。
            if self.horizontalScrollBar().maximum() > 0:
                target_height += self.horizontalScrollBar().sizeHint().height()
            if self.maximumHeight() != target_height:
                self.setMaximumHeight(target_height)
            return
        content_width = (
            sum(self.columnWidth(column) for column in range(self.model().columnCount()))
            + 2 * self.frameWidth()
        )
        target_width = max(content_width, self._uniform_width or 0)
        height_changed = self.height() != target_height
        size_changed = height_changed or self.width() != target_width
        if height_changed:
            self.setFixedHeight(target_height)
        if self.width() != target_width:
            self.setFixedWidth(target_width)
        if self._uniform_width is not None and not self._uniform_width_guard:
            # 组内表格使用同一宽度，最后一列吸收额外空间；手动调整而非
            # 依赖平台样式的 StretchLastSection，保证离屏和 Windows 一致。
            available = target_width - 2 * self.frameWidth()
            current = sum(
                self.columnWidth(column)
                for column in range(self.model().columnCount())
            )
            extra = available - current
            if extra > 0 and self.model().columnCount() > 0:
                self._uniform_width_guard = True
                try:
                    last = self.model().columnCount() - 1
                    self.horizontalHeader().resizeSection(
                        last,
                        self.columnWidth(last) + extra,
                    )
                finally:
                    self._uniform_width_guard = False
        if not size_changed:
            return
        self.updateGeometry()
        self.dimensions_changed.emit()
        # 固定高度改变后，嵌套在数据类型块中的表格不会总是自动触发
        # 外层布局请求。只在高度真的变化时激活父布局，避免每个字符输入
        # 引起整棵声明页重复布局。
        if not height_changed:
            return
        parent = self.parentWidget()
        while parent is not None:
            layout = parent.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            parent.updateGeometry()
            parent = parent.parentWidget()

    def set_uniform_width(self, width: int | None) -> None:
        """让同一声明组内的表格共享宽度，并拉伸最后一列。"""
        normalized = None if width is None else max(0, int(width))
        if self._uniform_width == normalized:
            return
        self._uniform_width = normalized
        self.fit_height()

    def fit_columns_to_contents(self) -> None:
        """按内容调整普通列宽，并保留模型定义的最小宽度。"""
        # 编辑态和失焦后的提交态必须共用同一套测量逻辑，否则 Qt 的
        # ResizeToContents 可能比活动编辑框少几个像素，最终显示省略号。
        for position in range(self.model().columnCount()):
            self._fit_column_values(position)

    def _text_content_width(self, value: object) -> int:
        """按当前表格字体估算文字宽度，并同时保留显示和编辑内边距。"""
        text = "" if value is None else str(value)
        focus_margin = self.style().pixelMetric(
            QStyle.PixelMetric.PM_FocusFrameHMargin,
            None,
            self,
        )
        # 编辑框会在单元格文字区域之外再加入自身的左右边距；如果只按
        # 普通绘制区域测量，鼠标点入编辑后可用宽度会少几个像素并出现省略号。
        edit_margin = self.cell_delegate.LINE_EDIT_HORIZONTAL_MARGIN
        # 光标位于末尾时，QLineEdit 还需要保留光标矩形本身的空间；否则
        # 即使文字刚好放下，Qt 也会把整段文字向左滚动来显示光标。
        cursor_reserve = max(1, self.fontMetrics().height() // 2 + 2)
        return (
            self.fontMetrics().horizontalAdvance(text)
            + 2 * TABLE_CELL_HORIZONTAL_PADDING
            + 2 * max(1, focus_margin)
            + 2 * edit_margin
            + cursor_reserve
            + 2
        )

    def _header_content_width(self, value: object) -> int:
        """按表头字体和左右内边距计算标题所需的最小宽度。"""
        text = "" if value is None else str(value)
        focus_margin = self.style().pixelMetric(
            QStyle.PixelMetric.PM_FocusFrameHMargin,
            None,
            self,
        )
        return (
            self.fontMetrics().horizontalAdvance(text)
            + 2 * TABLE_CELL_HORIZONTAL_PADDING
            + 2 * max(1, focus_margin)
            + 2
        )

    def _fit_column_values(
        self,
        position: int,
        draft_row: int | None = None,
        draft_text: object = None,
    ) -> None:
        """按模型内容和当前编辑草稿重算单列宽度。"""
        model = self.model()
        if model is None or not 0 <= position < model.columnCount():
            return
        column = model.columns[position]
        header = self.horizontalHeader()
        minimum_width = max(header.minimumSectionSize(), int(column.width))
        header_text = model.headerData(
            position,
            Qt.Orientation.Horizontal,
            Qt.ItemDataRole.DisplayRole,
        )
        if column.kind in {"bool", "flow", "reserved"}:
            # 固定列的数据区保持紧凑，但表头标题仍需完整显示，尤其是
            # 较大字号下“公开”“静态”“数组”等双字标题不能互相覆盖。
            minimum_width = max(minimum_width, self._header_content_width(header_text))
            header.setSectionResizeMode(position, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(position, minimum_width)
            return

        width = self._text_content_width(header_text)
        row_count = model.rowCount()
        rows: list[int] | range
        if not self._fit_content and row_count > TABLE_WIDTH_SAMPLE_ROWS:
            # 长列表按全表均匀取样，宽列仍可手动调整，完整文字可悬停查看。
            rows = [offset * (row_count - 1) // (TABLE_WIDTH_SAMPLE_ROWS - 1)
                    for offset in range(TABLE_WIDTH_SAMPLE_ROWS)]
            if draft_row is not None and draft_row not in rows:
                rows.append(draft_row)
        else:
            rows = range(row_count)
        for row in rows:
            if row == draft_row:
                value = draft_text
            else:
                value = model.data(
                    model.index(row, position),
                    Qt.ItemDataRole.DisplayRole,
                )
            width = max(width, self._text_content_width(value))

        header.setSectionResizeMode(
            position, QHeaderView.ResizeMode.Fixed if self._fit_content else QHeaderView.ResizeMode.Interactive,
        )
        header.resizeSection(position, max(minimum_width, width))

    def fit_column_to_editor(self, index: QPersistentModelIndex, value: object) -> None:
        """编辑单元格时即时适配列宽，删除文字也能恢复到最小宽度。"""
        if not index.isValid():
            return
        self._fit_column_values(index.column(), index.row(), value)
        self.fit_height()
        self.updateEditorGeometries()

    def _refresh_dimensions(self) -> None:
        """模型或字体变化后同步列宽和表格整体尺寸。"""
        self.fit_columns_to_contents()
        self.fit_height()

    def _refresh_inserted_row(self, _parent, first: int, last: int) -> None:
        """新增行只可能撑宽列；逐列测量新值，不扫描所有旧行。"""
        model = self.model()
        header = self.horizontalHeader()
        for column in range(model.columnCount()):
            definition = model.columns[column]
            if definition.kind in {"bool", "flow", "reserved"}:
                continue
            width = header.sectionSize(column)
            for row in range(first, last + 1):
                value = model.data(model.index(row, column), Qt.ItemDataRole.DisplayRole)
                width = max(width, self._text_content_width(value))
            if width > header.sectionSize(column):
                header.resizeSection(column, width)
        self.fit_height()

    def _refresh_changed_columns(self, first, last, _roles=None) -> None:
        """单元格提交只重新测量受影响的列，避免扫描全局变量所有字段。"""
        for column in range(first.column(), last.column() + 1):
            self._fit_column_values(column)
        self.fit_height()

    def set_line_number_origin(self, first_line: int) -> None:
        """设置表格首行在共享行号栏中的起始编号。"""
        self._first_line_number = first_line

    def display_line_number(self, row: int) -> int:
        """返回表格指定行在共享行号栏中的编号。"""
        return self._first_line_number + row

    def row_top(self, row: int) -> int:
        """返回表格行在表格 viewport（数据区）中的顶部 y 坐标。"""
        if row < 0 or row >= self.model().rowCount():
            return 0
        return row * self.verticalHeader().defaultSectionSize()

    def refresh_from_document(self) -> None:
        if self.cell_delegate.active_editor is not None:
            return
        # 常规表格命令已同步模型；项目对象换代后行对象也可能全部换代，
        # 但 ID 与显示值不变。只有真实结构/内容变化才重置 Qt 视图。
        rows = self.model()._read_rows()
        if rows == self.model()._rows:
            self.model()._rows = rows
            return
        index = self.currentIndex()
        current_node_id = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        selected_node_ids = [
            self.model().node_id(row)
            for row in self.selected_rows()
            if 0 <= row < self.model().rowCount()
        ]
        column = index.column()
        with QSignalBlocker(self.selectionModel()):
            self.model().refresh(rows)
            self.select_node_ids(
                selected_node_ids,
                column,
                current_node_id=current_node_id,
            )

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(self)

    @staticmethod
    def _event_global_position(event) -> QPoint:
        """兼容 Qt 鼠标事件的全局坐标接口。"""
        position = event.globalPosition()
        to_point = getattr(position, "toPoint", None)
        return to_point() if callable(to_point) else QPoint(position)

    def _row_at_global_position(self, global_position: QPoint) -> int:
        """把表格或表头位置转换为可用于拖动选择的行号。"""
        count = self.model().rowCount()
        if not count:
            return -1
        local = self.viewport().mapFromGlobal(global_position)
        if local.y() < 0:
            return 0
        if local.y() >= self.viewport().height():
            return count - 1
        index = self.indexAt(local)
        if index.isValid():
            return index.row()
        section_height = max(1, self.verticalHeader().defaultSectionSize())
        return max(0, min(count - 1, local.y() // section_height))

    def _select_mouse_drag_range(self, target_row: int) -> None:
        """按当前鼠标起点和目标行更新连续整行选区。"""
        if self._mouse_press_row < 0 or target_row < 0:
            return
        first, last = sorted((self._mouse_press_row, target_row))
        current = self.currentIndex()
        column = current.column() if current.isValid() else self.first_editable_column()
        self.select_rows(list(range(first, last + 1)), column)

    def _select_header_drag_range(self, target_row: int) -> None:
        """从表头拖向正文时，把表头视为首行之前的全表锚点。"""
        if target_row < 0:
            return
        current = self.currentIndex()
        column = current.column() if current.isValid() else self.first_editable_column()
        self.select_rows(list(range(target_row + 1)), column, header_selection=True)

    def _begin_editor_mouse_drag(self, event) -> None:
        """记录文本框内按下位置，纵向离开本行时转入整行多选。"""
        index = self.currentIndex()
        if not index.isValid():
            return
        self._end_editor_mouse_drag()
        row_rect = self.visualRect(index)
        top = self.viewport().mapToGlobal(row_rect.topLeft()).y()
        self._editor_mouse_drag_row = index.row()
        self._editor_mouse_drag_bounds = (top, top + row_rect.height())
        self._editor_mouse_drag_started = False
        QApplication.instance().installEventFilter(self)

    def _end_editor_mouse_drag(self) -> None:
        """松开鼠标或重新按下后撤销临时全局鼠标监听。"""
        if self._editor_mouse_drag_row >= 0:
            QApplication.instance().removeEventFilter(self)
        if self._editor_mouse_drag_started:
            self._mouse_press_position = QPoint()
            self._mouse_press_row = -1
            self._mouse_press_active = False
            self._mouse_dragged = False
            self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
        self._editor_mouse_drag_row = -1
        self._editor_mouse_drag_started = False

    def _editor_mouse_drag_event(self, event) -> bool | None:
        """文本框内水平拖动仍选字；纵向跨行后沿用表格选择协调器。"""
        if self._editor_mouse_drag_row < 0:
            return None
        event_type = event.type()
        if event_type == QEvent.Type.MouseMove and event.buttons() & Qt.MouseButton.LeftButton:
            global_position = self._event_global_position(event)
            if not self._editor_mouse_drag_started:
                top, bottom = self._editor_mouse_drag_bounds
                if top <= global_position.y() < bottom:
                    return None
                if not self.submit():
                    self._end_editor_mouse_drag()
                    return True
                self._editor_mouse_drag_started = True
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self._mouse_press_row = self._editor_mouse_drag_row
                self._mouse_press_active = True
                self._mouse_dragged = True
                controller = self._selection_controller
                if controller is not None:
                    anchor = self.viewport().mapToGlobal(
                        self.visualRect(self.model().index(self._editor_mouse_drag_row, 0)).center()
                    )
                    controller.selection_mouse_press(self, anchor, Qt.KeyboardModifier.NoModifier)
            controller = self._selection_controller
            if controller is not None:
                controller.selection_mouse_move(self, global_position)
            else:
                local = self.viewport().mapFromGlobal(global_position)
                target_row = self._row_at_global_position(global_position)
                if local.y() < 0:
                    self.select_rows(
                        list(range(self._editor_mouse_drag_row + 1)),
                        header_selection=True,
                    )
                else:
                    self._select_mouse_drag_range(target_row)
            event.accept()
            return True
        if event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            dragged = self._editor_mouse_drag_started
            if dragged:
                global_position = self._event_global_position(event)
                controller = self._selection_controller
                if controller is not None:
                    controller.selection_mouse_release(self, global_position)
                else:
                    local = self.viewport().mapFromGlobal(global_position)
                    if local.y() < 0:
                        self.select_rows(
                            list(range(self._editor_mouse_drag_row + 1)),
                            header_selection=True,
                        )
                    else:
                        self._select_mouse_drag_range(self._row_at_global_position(global_position))
            self._end_editor_mouse_drag()
            if dragged:
                event.accept()
                return True
        return None

    def eventFilter(self, watched, event) -> bool:
        """让水平表头参与整行选择和跨控件组合选择。"""
        handled = self._editor_mouse_drag_event(event)
        if handled is not None:
            return handled
        header = self.horizontalHeader()
        if (
            event.type() == QEvent.Type.ContextMenu
            and self.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
            and watched in {self.viewport(), header, header.viewport()}
        ):
            self.show_context_menu(event.globalPos())
            event.accept()
            return True
        if watched not in {header, header.viewport()}:
            return super().eventFilter(watched, event)
        event_type = event.type()
        if event_type == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.LeftButton:
                return super().eventFilter(watched, event)
            self._header_mouse_press_position = event.position().toPoint()
            self._header_mouse_dragged = False
            self._header_mouse_press_modifiers = event.modifiers()
            if not self.submit():
                event.accept()
                return True
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            controller = self._selection_controller
            global_position = self._event_global_position(event)
            if controller is not None:
                controller.selection_mouse_press(
                    self,
                    global_position,
                    event.modifiers(),
                )
                controller.selection_mouse_pressed(
                    self,
                    global_position,
                    event.modifiers(),
                )
            # 普通表头点击只定位到当前表格并保留单元格光标；整行选区
            # 必须等鼠标真正移动超过拖动阈值后才建立。Shift 点击仍由
            # 组合选择控制器立即扩展已有选区。
            if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.selectionModel().clearSelection()
                current = self.currentIndex()
                section = header.logicalIndexAt(int(event.position().x()))
                if self.model().rowCount() and section >= 0:
                    row = current.row() if current.isValid() else 0
                    self.selectionModel().setCurrentIndex(
                        self.model().index(row, section),
                        QItemSelectionModel.SelectionFlag.NoUpdate,
                    )
                self._header_selection_requested = False
                self._update_header_selection()
            event.accept()
            return True
        if event_type == QEvent.Type.MouseMove:
            if not event.buttons() & Qt.MouseButton.LeftButton:
                return super().eventFilter(watched, event)
            if (
                not self._header_mouse_dragged
                and (
                    event.position().toPoint() - self._header_mouse_press_position
                ).manhattanLength() >= QApplication.startDragDistance()
            ):
                self._header_mouse_dragged = True
            if self._header_mouse_dragged:
                global_position = self._event_global_position(event)
                self._select_header_drag_range(
                    self._row_at_global_position(global_position)
                )
                controller = self._selection_controller
                if controller is not None:
                    controller.selection_mouse_move(self, global_position)
            event.accept()
            return True
        if event_type == QEvent.Type.MouseButtonRelease:
            if event.button() != Qt.MouseButton.LeftButton:
                return super().eventFilter(watched, event)
            global_position = self._event_global_position(event)
            if self._header_mouse_dragged:
                self._select_header_drag_range(
                    self._row_at_global_position(global_position)
                )
            controller = self._selection_controller
            if controller is not None:
                controller.selection_mouse_release(self, global_position)
            self._header_mouse_press_position = QPoint()
            self._header_mouse_dragged = False
            self._header_mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event):
        # 右键只打开上下文菜单，不改变当前单元格、整行选区或跨表格选区。
        # QAbstractItemView 默认会在右键按下时更新 currentIndex，随后
        # 菜单构建又可能把命中行扩展为整行选中，导致用户已有多选被破坏。
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            # 表格行选择时把焦点从正文移到表格，避免正文仍绘制当前行背景，
            # 让选区颜色成为唯一的选择反馈。
            self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._mouse_press_position = event.position().toPoint()
        pressed_index = self.indexAt(self._mouse_press_position)
        self._mouse_press_row = pressed_index.row() if pressed_index.isValid() else -1
        self._mouse_press_active = event.button() == Qt.MouseButton.LeftButton
        self._mouse_dragged = False
        self._mouse_press_modifiers = event.modifiers()
        controller = self._selection_controller
        if controller is not None and event.button() == Qt.MouseButton.LeftButton:
            controller.selection_mouse_press(
                self,
                event.globalPosition().toPoint(),
                event.modifiers(),
            )
        index = self.indexAt(event.position().toPoint())
        if index != self.currentIndex() and not self.submit():
            self._mouse_press_active = False
            event.accept()
            return
        super().mousePressEvent(event)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            # 普通单击只移动当前单元格。真正发生拖动后再建立整行选区，
            # 避免光标定位被误显示成已选择一行。
            self.selectionModel().clearSelection()
        if controller is not None and event.button() == Qt.MouseButton.LeftButton:
            controller.selection_mouse_pressed(
                self,
                event.globalPosition().toPoint(),
                event.modifiers(),
            )

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        # Qt 的原生行选择可能在尚未达到拖动阈值时先点亮一行；普通点击
        # 只移动单元格光标，跨表选择控制器也要等真正拖动后才接收移动。
        if not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (
            self._mouse_press_active
            and not self._mouse_dragged
            and (
                event.position().toPoint() - self._mouse_press_position
            ).manhattanLength() >= QApplication.startDragDistance()
        ):
            self._mouse_dragged = True
        if self._mouse_press_active and not self._mouse_dragged:
            if self._mouse_press_modifiers == Qt.KeyboardModifier.NoModifier:
                self.selectionModel().clearSelection()
            return
        if (
            self._mouse_press_active
            and self._mouse_dragged
            and self._mouse_press_row >= 0
            and self._mouse_press_modifiers == Qt.KeyboardModifier.NoModifier
            and not getattr(self._selection_controller, "_suppress_native_drag", False)
        ):
            self._select_mouse_drag_range(
                self._row_at_global_position(self._event_global_position(event))
            )
        controller = self._selection_controller
        if controller is not None:
            controller.selection_mouse_move(
                self,
                event.globalPosition().toPoint(),
            )

    def _edit_clicked_cell(self, index) -> None:
        if (
            QApplication.keyboardModifiers() != Qt.KeyboardModifier.NoModifier
            or self._mouse_dragged
        ):
            return
        if index.flags() & Qt.ItemFlag.ItemIsEditable and self.cell_delegate.active_editor is None:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.edit(index)
            editor = self.cell_delegate.active_editor
            if editor is not None:
                line_editor = editor.lineEdit() if isinstance(editor, QComboBox) else editor
                line_editor.setCursorPosition(0)
                position = line_editor.mapFrom(self.viewport(), self._edit_click_position)
                line_editor.setCursorPosition(line_editor.cursorPositionAt(position))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        self._edit_click_position = event.position().toPoint()
        try:
            super().mouseReleaseEvent(event)
            if (
                event.button() == Qt.MouseButton.LeftButton
                and self._mouse_press_active
                and self._mouse_dragged
                and self._mouse_press_modifiers == Qt.KeyboardModifier.NoModifier
                and not getattr(self._selection_controller, "_suppress_native_drag", False)
            ):
                self._select_mouse_drag_range(
                    self._row_at_global_position(self._event_global_position(event))
                )
            if (
                event.button() == Qt.MouseButton.LeftButton
                and self._mouse_press_active
                and not self._mouse_dragged
                and self._mouse_press_modifiers == Qt.KeyboardModifier.NoModifier
            ):
                self.selectionModel().clearSelection()
            controller = self._selection_controller
            if controller is not None and event.button() == Qt.MouseButton.LeftButton:
                controller.selection_mouse_release(
                    self,
                    event.globalPosition().toPoint(),
                )
        finally:
            if event.button() == Qt.MouseButton.LeftButton:
                self._mouse_press_position = QPoint()
                self._mouse_press_row = -1
                self._mouse_press_active = False
                self._mouse_dragged = False
                self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier

    def mouseDoubleClickEvent(self, event):
        """资源路径列双击打开文件选择；其他单元格沿用 Qt 默认编辑。"""
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.indexAt(event.position().toPoint())
            column = self.model().columns[index.column()] if index.isValid() else None
            if (
                index.isValid()
                and column is not None
                and column.kind == "readonly"
                and column.field == "path"
                and callable(self._path_picker_callback)
            ):
                # 双击事件通常已经经过一次按下/释放；路径选择回调会提前
                # 返回，因此这里也要清掉按下状态，避免后续鼠标移动被误判为拖选。
                self._mouse_press_position = QPoint()
                self._mouse_press_row = -1
                self._mouse_press_active = False
                self._mouse_dragged = False
                self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier
                self._path_picker_callback(index)
                event.accept()
                return
        super().mouseDoubleClickEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._mouse_press_position = QPoint()
            self._mouse_press_row = -1
            self._mouse_press_active = False
            self._mouse_dragged = False
            self._mouse_press_modifiers = Qt.KeyboardModifier.NoModifier

    def submit(self) -> bool:
        return self.cell_delegate.submit()

    def first_editable_column(self) -> int:
        return 1 if self.model().section == "statements" else 0

    def edit_from_start(self, index) -> bool:
        """打开指定文本单元格，并把输入光标放在文本最左侧。"""
        return self._edit_with_cursor(index, at_end=False)

    def edit_from_end(self, index) -> bool:
        """打开指定文本单元格，并把输入光标放在现有内容末尾。"""
        return self._edit_with_cursor(index, at_end=True)

    def focus_row_at_end(self, row: int) -> bool:
        """将右侧空白点击定位到指定行第一列文本末尾。"""
        if not 0 <= row < self.model().rowCount() or not self.submit():
            return False
        index = self.model().index(row, self.first_editable_column())
        return self.edit_from_end(index)

    def _edit_with_cursor(self, index, *, at_end: bool) -> bool:
        """按指定光标位置进入单元格编辑，同时取消整行选择。"""
        if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEditable:
            return False
        self.setCurrentIndex(index)
        self.selectionModel().clearSelection()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        if at_end:
            self.cell_delegate.request_cursor_at_end()
        else:
            self.cell_delegate.request_cursor_at_start()
        # QTableView.edit() 在不同 Qt 平台上成功时可能返回 None，不能把
        # 返回值当作编辑是否启动的唯一依据；委托是否创建编辑器才是准确信号。
        self.edit(index)
        editor = self.cell_delegate.active_editor
        if editor is None:
            self.cell_delegate.clear_cursor_request()
            return False
        line_editor = self.cell_delegate._line_editor(editor)
        line_editor.setFocus(Qt.FocusReason.OtherFocusReason)
        line_editor.deselect()
        line_editor.setCursorPosition(len(line_editor.text()) if at_end else 0)
        self.selectionModel().clearSelection()
        return True

    def add_row(
        self,
        position: int | None = None,
        *,
        blank_name: bool = False,
    ) -> None:
        if not self.submit():
            return
        if self.request_context_add():
            return
        offset = self.model().rowCount() if position is None else position
        updates_enabled = self.updatesEnabled()
        if updates_enabled:
            self.setUpdatesEnabled(False)
        try:
            if self.model().insert_row(offset, blank_name=blank_name):
                index = self.model().index(offset, self.first_editable_column())
                self.edit_from_end(index)
        finally:
            if updates_enabled:
                self.setUpdatesEnabled(True)
                self.viewport().update()

    def delete_selected(self) -> None:
        controller = self._selection_controller
        if controller is not None and controller.has_composite_selection():
            controller.delete_composite_selection()
            return
        if self.submit():
            rows = self.selected_rows()
            if rows:
                if callable(self._context_delete_callback):
                    self._context_delete_callback([
                        self.model().node_id(row) for row in rows
                    ])
                    self.selectionModel().clearSelection()
                    return
                if self.model().section == "declaration":
                    controller = self._selection_controller
                    if controller is not None:
                        controller.delete_selected_routines([
                            self.model().node_id(row) for row in rows
                        ])
                    return
                first = min(rows)
                current = self.currentIndex()
                current_column = (
                    current.column()
                    if current.isValid()
                    else self.first_editable_column()
                )
                # 删除后模型刷新可能短暂把当前项落到首行；按删除位置
                # 恢复光标，删除中间行时优先定位后继行。
                changed = self.model().delete_rows(rows, notify_changed=False)
                if not changed:
                    return
                if self.model().rowCount():
                    target_row = min(first, self.model().rowCount() - 1)
                    self.selectionModel().clearSelection()
                    self.selectionModel().setCurrentIndex(
                        self.model().index(target_row, current_column),
                        QItemSelectionModel.SelectionFlag.NoUpdate,
                    )
                self.model().changed.emit()

    def move_selected(self, direction: int) -> None:
        if not self.submit():
            return
        rows = self.selected_rows()
        if not rows:
            return
        if direction < 0 and rows[0] == 0:
            return
        if direction > 0 and rows[-1] == self.model().rowCount() - 1:
            return
        node_ids = [self.model().node_id(row) for row in rows]
        column = self.currentIndex().column() if self.currentIndex().isValid() else self.first_editable_column()
        if self.model().move_rows(rows, direction):
            self.select_node_ids(node_ids, column)

    def selected_rows(self, *, include_current: bool = False) -> list[int]:
        """返回真实选中行；复制等兼容操作可按需使用当前光标行。"""
        rows = sorted({row for span in self.selectionModel().selection()
                       for row in range(span.top(), span.bottom() + 1)})
        if not rows and include_current and self.currentIndex().isValid():
            return [self.currentIndex().row()]
        return rows

    def select_node_ids(
        self,
        node_ids: list[str],
        column: int | None = None,
        *,
        current_node_id: str | None = None,
    ) -> None:
        """刷新模型后按稳定 ID 恢复整行多选。"""
        requested = set(node_ids)
        rows = [
            row for row in range(self.model().rowCount())
            if self.model().node_id(row) in requested
        ]
        current_row = next((
            row for row in range(self.model().rowCount())
            if self.model().node_id(row) == current_node_id
        ), None)
        if not rows:
            self.selectionModel().clearSelection()
            if current_row is not None:
                target_column = (
                    self.first_editable_column() if column is None else column
                )
                self.selectionModel().setCurrentIndex(
                    self.model().index(current_row, target_column),
                    QItemSelectionModel.SelectionFlag.NoUpdate,
                )
            return
        selection = self.selectionModel()
        target_column = self.first_editable_column() if column is None else column
        selected_current_row = next((
            row for row in rows
            if self.model().node_id(row) == current_node_id
        ), rows[0])
        selection.setCurrentIndex(
            self.model().index(selected_current_row, target_column),
            QItemSelectionModel.SelectionFlag.NoUpdate,
        )
        selection.clearSelection()
        for row in rows:
            selection.select(
                self.model().index(row, target_column),
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows,
            )

    def select_all_rows(self) -> None:
        """选择当前表格的全部结构行。"""
        controller = self._selection_controller
        select_all = getattr(controller, "select_all_rows", None)
        if callable(select_all):
            select_all(self)
            return
        if self.submit() and self.model().rowCount():
            self._header_selection_requested = True
            self.selectAll()
            # 已经选中全部数据行时 Qt 不再发 selectionChanged，仍须同步表头。
            self._update_header_selection()

    def select_rows(
        self,
        rows: list[int],
        column: int | None = None,
        *,
        header_selection: bool = False,
    ) -> None:
        """由组合页面选中指定整行，不修改文档。"""
        controller = self._selection_controller
        notify = getattr(controller, "selection_rows_set", None)
        if callable(notify):
            notify(self)
        valid_rows = sorted({
            row for row in rows if 0 <= row < self.model().rowCount()
        })
        selection = self.selectionModel()
        if not valid_rows:
            selection.clearSelection()
            self._header_selection_requested = False
            self._update_header_selection()
            return
        # 表头高亮由视觉范围决定，不能仅根据是否选中数据行推断。
        requested_header = bool(header_selection)
        # 表格拖动事件按像素频率到达；目标行未变化时保持原选区，
        # 不重复清空/重建 QItemSelection，也不触发表头重绘。
        if (
            self.selected_rows() == valid_rows
            and self._header_selection_requested == requested_header
        ):
            return
        self._header_selection_requested = requested_header
        target_column = self.first_editable_column() if column is None else column
        # 连续行合成一个范围，一次发布选区；保留信号让原生视图可靠刷新。
        ranges = QItemSelection()
        first = last = valid_rows[0]
        for row in valid_rows[1:]:
            if row == last + 1:
                last = row
                continue
            ranges.select(self.model().index(first, 0), self.model().index(last, self.model().columnCount() - 1))
            first = last = row
        ranges.select(self.model().index(first, 0), self.model().index(last, self.model().columnCount() - 1))
        selection.setCurrentIndex(
            self.model().index(valid_rows[0], target_column), QItemSelectionModel.SelectionFlag.NoUpdate,
        )
        selection.select(ranges, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        self._update_header_selection()

    def copy(self) -> None:
        controller = self._selection_controller
        if controller is not None and controller.has_composite_selection():
            controller.copy_composite_selection()
            return
        editor = self.cell_delegate.active_editor
        if editor is not None:
            line_editor = self.cell_delegate._line_editor(editor)
            if line_editor.hasSelectedText():
                line_editor.copy()
                return
            if not self.submit():
                return
        rows = self.selected_rows(include_current=True)
        if rows:
            self._copy_rows(rows)

    def _copy_rows(self, rows: list[int], *, verify: bool = False) -> bool:
        try:
            text = self.model().serialize_rows(rows)
        except (ValueError, KeyError) as error:
            self.model().fail(error)
            return False
        if not text:
            return False
        clipboard = QApplication.clipboard()
        clipboard.setText(text)
        # Windows 剪贴板被占用时写入可能失败，剪切必须先确认内容已经写入。
        copied = clipboard.text() if verify else text
        if copied.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
            self.model().fail(ValueError("无法写入剪贴板，请重试"))
            return False
        return True

    def cut(self) -> None:
        controller = self._selection_controller
        if controller is not None and controller.has_composite_selection():
            controller.cut_composite_selection()
            return
        editor = self.cell_delegate.active_editor
        if editor is not None:
            line_editor = self.cell_delegate._line_editor(editor)
            if line_editor.hasSelectedText():
                line_editor.cut()
                return
            if not self.submit():
                return
        rows = self.selected_rows()
        if not rows and self.model().section != "declaration":
            rows = self.selected_rows(include_current=True)
        if not rows or not self._copy_rows(rows, verify=True):
            return
        if self.model().section != "assembly":
            if callable(self._context_delete_callback):
                self._context_delete_callback([
                    self.model().node_id(row) for row in rows
                ])
                return
            if self.model().section == "declaration":
                controller = self._selection_controller
                if controller is not None:
                    controller.delete_selected_routines([
                        self.model().node_id(row) for row in rows
                    ])
            else:
                first = min(rows)
                current = self.currentIndex()
                current_column = (
                    current.column()
                    if current.isValid()
                    else self.first_editable_column()
                )
                changed = self.model().delete_rows(rows, notify_changed=False)
                if not changed:
                    return
                if self.model().rowCount():
                    target_row = min(first, self.model().rowCount() - 1)
                    self.selectionModel().clearSelection()
                    self.setCurrentIndex(self.model().index(
                        target_row,
                        current_column,
                    ))
                self.model().changed.emit()

    def paste(self) -> None:
        controller = self._selection_controller
        text = QApplication.clipboard().text()
        if (
            controller is not None
            and controller.should_handle_composite_paste(self, text)
        ):
            controller.paste_composite_selection(self)
            return
        editor = self.cell_delegate.active_editor
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        has_directive = any(
            line.strip().startswith(".")
            for line in normalized.split("\n")
            if line.strip()
        )
        if (
            editor is not None
            and "\n" not in normalized
            and "\t" not in normalized
            and not has_directive
        ):
            self.cell_delegate._line_editor(editor).paste()
            return
        if not text or not self.submit():
            return
        current = self.currentIndex()
        row = current.row() if current.isValid() else self.model().rowCount()
        if has_directive or self.model().section == "statements":
            node_ids = self.model().paste_source_rows(row, normalized)
            if node_ids:
                self.select_node_ids(node_ids, current.column() if current.isValid() else None)
            return
        if "\t" not in normalized:
            matrix = [[line] for line in normalized.split("\n")]
        else:
            try:
                matrix = list(csv.reader(io.StringIO(normalized), delimiter="\t", strict=True))
            except csv.Error as error:
                self.model().fail(ValueError(f"粘贴格式不正确：{error}"))
                return
        if not matrix:
            return
        column = current.column() if current.isValid() else self.first_editable_column()
        if self.model().paste_cells(row, column, matrix):
            self.setCurrentIndex(self.model().index(row, column))

    def keyPressEvent(self, event):
        if self.read_only:
            if self._selection_key_handled(event):
                return
            if event.matches(QKeySequence.StandardKey.Copy):
                self.copy()
                return
            if event.matches(QKeySequence.StandardKey.SelectAll):
                self.select_all_rows()
                return
            return super().keyPressEvent(event)
        if self._handle_structure_shortcut(event):
            return
        if self._selection_key_handled(event):
            return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all_rows()
        elif event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif event.matches(QKeySequence.StandardKey.Cut):
            self.cut()
        elif (
            event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}
            and event.modifiers() in {
                Qt.KeyboardModifier.NoModifier,
                Qt.KeyboardModifier.ControlModifier,
            }
            and self.model().section != "assembly"
        ):
            self.delete_selected()
        elif event.key() in {Qt.Key.Key_Up, Qt.Key.Key_Down} and event.modifiers() == Qt.KeyboardModifier.AltModifier:
            self.move_selected(-1 if event.key() == Qt.Key.Key_Up else 1)
        elif event.key() in {
            Qt.Key.Key_Insert, Qt.Key.Key_Return, Qt.Key.Key_Enter
        }:
            self.finish_enter()
        else:
            super().keyPressEvent(event)

    def event(self, event):
        if not getattr(self, "read_only", False) and event.type() == QEvent.Type.ShortcutOverride and (
            self._is_context_new_shortcut(event) or self._is_variable_shortcut(event)
            or (event.key() == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and (bool(self.selected_rows()) or (
                    self._selection_controller is not None and self._selection_controller.has_composite_selection()
                )))
        ):
            event.accept()
            return True
        return super().event(event)

    def _selection_routine_block(self):
        controller = self._selection_controller
        resolver = getattr(controller, "_routine_block_for_widget", None)
        return resolver(self) if callable(resolver) else None

    def _trigger_history(self, redo: bool = False) -> None:
        """通过页面或主窗口统一执行撤销/重做。"""
        if not self.submit():
            return
        controller = self._selection_controller
        signal = getattr(controller, "history_requested", None)
        if signal is not None:
            signal.emit(bool(redo))
            return
        callback = getattr(self.window(), "redo_current" if redo else "undo_current", None)
        if callable(callback):
            callback()

    def _edit_current_row(self) -> None:
        if not self.submit():
            return
        index = self.currentIndex()
        if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEditable:
            return
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.edit(index)

    def _collapse_current_subroutine(self) -> None:
        block = self._selection_routine_block()
        controller = self._selection_controller
        if block is not None and controller is not None:
            controller.set_routine_collapsed(block.subroutine_id, True)

    def _expand_current_subroutine(self) -> None:
        block = self._selection_routine_block()
        controller = self._selection_controller
        if block is not None and controller is not None:
            controller.set_routine_collapsed(block.subroutine_id, False)

    def _expand_all_subroutines(self) -> None:
        controller = self._selection_controller
        if controller is None:
            return
        show_all = getattr(controller, "show_all_subroutines", None)
        if callable(show_all):
            show_all()
        for block in list(getattr(controller, "blocks", {}).values()):
            controller.set_routine_collapsed(block.subroutine_id, False)

    def build_context_menu(
        self, position, *, body: TableCodeEditor | None = None, allow_insert: bool = True,
    ) -> QMenu:
        """构建表格编辑器右键菜单，供界面和自动化测试复用。"""
        if self.read_only:
            menu = QMenu(self)
            index = self.indexAt(position)
            if index.isValid() and not self.selected_rows():
                self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
            menu.addAction("复制\tCtrl+C", self.copy).setEnabled(bool(self.selected_rows(include_current=True)))
            menu.addAction("全选\tCtrl+A", self.select_all_rows).setEnabled(self.model().rowCount() > 0)
            return menu
        section = self.model().section
        can_insert = allow_insert and section not in {"assembly", "declaration"}
        can_delete = section != "assembly"
        controller = self._selection_controller
        has_routine_actions = self._selection_routine_block() is not None
        is_declaration_file = section in DECLARATION_CONTEXT_LABELS

        menu = QMenu(self)
        if is_declaration_file:
            add_label = DECLARATION_CONTEXT_LABELS[section]
            if section == "assembly_variables":
                add_label = "新建类成员" if self.model().columns[0].title == "类成员" else "新建程序集变量"
            add_callback = self._context_add_callback
            if not callable(add_callback):
                add_callback = lambda: self.add_row(
                    self.currentIndex().row() + 1
                    if self.currentIndex().isValid()
                    else self.model().rowCount()
                )
            new_action = add_menu_action(menu, f"N.{add_label}\tCtrl+N")
            new_action.triggered.connect(
                self.request_context_new if callable(self._context_add_callback) else add_callback
            )
            new_action.setEnabled(can_insert)
        else:
            new_action = add_menu_action(menu, "N.新子程序\tCtrl+N")
            add_subroutine = getattr(controller, "add_subroutine", None)
            if callable(add_subroutine):
                block = self._selection_routine_block()
                anchor_id = block.subroutine_id if block is not None else ""
                new_action.triggered.connect(
                    lambda _checked=False, anchor=anchor_id: add_subroutine(anchor)
                )
            else:
                new_action.setEnabled(False)
        if body is None and allow_insert:
            for label, callback in self._child_actions:
                add_menu_action(menu, label, callback)
        menu.addAction("U.撤销\tCtrl+Z", lambda: self._trigger_history(False))
        menu.addAction("C.复制\tCtrl+C", self.copy)
        menu.addAction("T.剪切\tCtrl+X", self.cut)
        paste_action = menu.addAction("P.粘贴\tCtrl+V", self.paste)
        paste_action.setEnabled(allow_insert and bool(QApplication.clipboard().text()))
        menu.addAction("F.全选\tCtrl+A", self.select_all_rows)
        menu.addSeparator()

        if controller is not None and controller.has_composite_selection():
            label = "E.删除行\tF10" if is_declaration_file else "E.删除选区\tF10"
            delete_action = menu.addAction(label, controller.delete_composite_selection)
            delete_action.setEnabled(not self.read_only)
        elif body is not None:
            delete_action = menu.addAction("E.删除选区\tF10", body.delete_selected_text)
            delete_action.setEnabled(not body.isReadOnly() and body.textCursor().hasSelection())
        else:
            delete_action = menu.addAction("E.删除行\tF10", self.delete_selected)
            delete_action.setEnabled(can_delete and bool(self.selected_rows()))
        insert_action = menu.addAction(
            "I.插入新行\tIns",
            lambda: self.add_row(self.currentIndex().row() + 1),
        )
        insert_action.setEnabled(can_insert)
        edit_action = menu.addAction("K.编辑当前行\tShift+Enter", self._edit_current_row)
        edit_action.setEnabled(self.currentIndex().isValid())

        # 全局变量、数据类型、成员、常量和资源属于独立声明文件，只有
        # 基础表格编辑命令；代码块转换、跳转和函数折叠只在代码文件显示。
        if is_declaration_file:
            return menu
        menu.addSeparator()

        block_menu = menu.addMenu("L.加到当前块首尾")
        add_menu_action(block_menu, "加到当前块首部", enabled=False)
        add_menu_action(block_menu, "加到当前块尾部", enabled=False)

        convert_menu = menu.addMenu("H.转换为 ->")
        add_menu_action(convert_menu, "转换为流程命令", enabled=False)
        add_menu_action(convert_menu, "转换为普通代码", enabled=False)
        add_menu_action(menu, "W.插入判断分支", enabled=False)

        move_menu = menu.addMenu("R.相对双击移动")
        move_up = move_menu.addAction("向上移动\tAlt+↑", lambda: self.move_selected(-1))
        move_down = move_menu.addAction("向下移动\tAlt+↓", lambda: self.move_selected(1))
        move_up.setEnabled(can_insert and bool(self.selected_rows()))
        move_down.setEnabled(can_insert and bool(self.selected_rows()))

        add_menu_action(menu, "S.跳转到定义\tCtrl+B / Ctrl+单击", enabled=False)
        add_menu_action(menu, "Z.跳回先前位置\tCtrl+J", enabled=False)
        add_menu_action(menu, "J.到对应窗口\tCtrl+U", enabled=False)
        menu.addSeparator()

        collapse_action = menu.addAction("A.收缩", self._collapse_current_subroutine)
        collapse_action.setEnabled(has_routine_actions)
        expand_action = menu.addAction("X.展开子程序", self._expand_current_subroutine)
        expand_action.setEnabled(has_routine_actions)
        expand_all_action = menu.addAction("D.展开所有子程序", self._expand_all_subroutines)
        expand_all_action.setEnabled(callable(getattr(controller, "show_all_subroutines", None)))
        add_menu_action(menu, "G.屏蔽\tCtrl+K", enabled=False)
        add_menu_action(menu, "B.解除屏蔽\tCtrl+M", enabled=False)
        add_menu_action(menu, "Y.高亮标记待搜单词\tCtrl+Q / Alt+双击", enabled=False)
        return menu

    def _context_menu(self, position) -> None:
        self.show_context_menu(self.viewport().mapToGlobal(position))

    def show_context_menu(self, global_position: QPoint) -> None:
        menu = self.build_context_menu(self.viewport().mapFromGlobal(global_position))
        menu.exec(global_position)
        menu.deleteLater()
