from __future__ import annotations

import csv
import io

from PySide6.QtCore import QEvent, QPersistentModelIndex, QPoint, QRectF, QSignalBlocker, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QTextLayout,
    QTextOption,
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
    QStyleOptionViewItem,
    QTableView,
)

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from ui.completion import configure_line_edit_completion
from ui.table_models import StructureTableModel

TABLE_CELL_HORIZONTAL_PADDING = 6
TABLE_CELL_VERTICAL_PADDING = 3


class CellDelegate(QStyledItemDelegate):
    LINE_EDIT_HORIZONTAL_MARGIN = 2
    LINE_EDIT_VERTICAL_MARGIN = 1

    draft_changed = Signal()
    def __init__(self, parent=None, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(parent)
        self.syntax_registry = syntax_registry
        self.active_editor: QLineEdit | QComboBox | None = None
        self._submitting = False
        self._pressed_check_index = QPersistentModelIndex()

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
        if isinstance(table, QTableView) and len(table.selectedIndexes()) <= 1:
            cell_option.state &= ~QStyle.StateFlag.State_Selected
            cell_option.backgroundBrush = cell_option.palette.brush(QPalette.ColorRole.Base)
        is_boolean = index.model().columns[index.column()].kind == "bool"
        if is_boolean:
            cell_option.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style = cell_option.widget.style() if cell_option.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell_option, painter, cell_option.widget)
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
        grid_color = QColor.fromRgba(style.styleHint(QStyle.StyleHint.SH_Table_GridLineColor,
                                                    None, cell_option.widget) & 0xffffffff)
        if index.column() < index.model().columnCount() - 1:
            painter.fillRect(option.rect.right(), option.rect.top(), 1, option.rect.height(), grid_color)
        if index.row() < index.model().rowCount() - 1:
            painter.fillRect(option.rect.left(), option.rect.bottom(), option.rect.width(), 1, grid_color)

    @staticmethod
    def _content_rect(rect, index):
        right = int(index.column() < index.model().columnCount() - 1)
        bottom = int(index.row() < index.model().rowCount() - 1)
        return rect.adjusted(0, 0, -right, -bottom)

    def editorEvent(self, event, model, option, index):
        if model.columns[index.column()].kind != "bool":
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
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
        return value != editor.property("original_value")

    def createEditor(self, parent, option, index):
        if index.model().columns[index.column()].kind == "type":
            editor = QComboBox(parent)
            editor.setFrame(False)
            editor.setEditable(True)
            editor.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            editor.addItems(index.model().available_types(index.column()))
            configure_line_edit_completion(self._line_editor(editor), self.syntax_registry)
        else:
            editor = QLineEdit(parent)
            editor.setFrame(False)
            configure_line_edit_completion(editor, self.syntax_registry)
        self.active_editor = editor
        table = self.parent()
        if isinstance(table, QTableView):
            # 补全弹窗是独立窗口，不能只依赖父控件字体继承；创建编辑框
            # 时显式同步，确保设置早于本次编辑时也能立即生效。
            self.apply_editor_font(table.font())
        editor.setProperty("commit_ok", True)
        editor.setProperty("original_value", str(index.data(Qt.ItemDataRole.EditRole) or ""))
        if isinstance(editor, QComboBox):
            editor.currentTextChanged.connect(self.draft_changed)
        else:
            editor.textChanged.connect(self.draft_changed)
        return editor

    @staticmethod
    def _line_editor(editor: QLineEdit | QComboBox) -> QLineEdit:
        """返回单元格使用的文本编辑器，并防御异常 Qt 状态。"""
        if isinstance(editor, QLineEdit):
            return editor
        line_editor = editor.lineEdit()
        if line_editor is None:
            raise RuntimeError("可编辑下拉框缺少文本编辑器")
        return line_editor

    def apply_editor_font(self, font: QFont) -> None:
        """把表格字体即时同步到当前单元格编辑器及其补全列表。"""
        editor = self.active_editor
        if editor is None:
            return
        editor.setFont(font)
        line_editor = self._line_editor(editor)
        line_editor.setFont(font)
        completer = line_editor.property("smart_completer")
        if completer is not None:
            completer.popup().setFont(font)

    def setEditorData(self, editor, index):
        value = str(index.data(Qt.ItemDataRole.EditRole) or "")
        editor.setProperty("original_value", value)
        if isinstance(editor, QComboBox):
            editor.setCurrentText(value)
        else:
            editor.setText(value)
        line_editor = self._line_editor(editor)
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
        editor.setStyleSheet(f"color: {foreground};")
        line_editor.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        editor.ensurePolished()
        line_editor.ensurePolished()
        # 样式初始化可能清除编辑器创建阶段设置的显式字体，必须在
        # polished 之后重新应用，确保文本框和类型下拉框都不回退。
        editor.setFont(cell_option.font)
        line_editor.setFont(cell_option.font)
        style = cell_option.widget.style() if cell_option.widget else QApplication.style()
        text_rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, cell_option, cell_option.widget)
        text_margin = style.pixelMetric(QStyle.PixelMetric.PM_FocusFrameHMargin, None, cell_option.widget) + 1
        text_rect.adjust(text_margin, 0, -text_margin, 0)
        text_layout = QTextLayout(cell_option.text or " ", cell_option.font)
        text_option = QTextOption()
        text_option.setWrapMode(QTextOption.WrapMode.ManualWrap)
        text_option.setTextDirection(cell_option.direction)
        text_layout.setTextOption(text_option)
        text_layout.beginLayout()
        text_line = text_layout.createLine()
        text_line.setLineWidth(max(1, text_rect.width()))
        text_layout.endLayout()
        aligned_rect = QStyle.alignedRect(cell_option.direction, cell_option.displayAlignment,
                                         text_layout.boundingRect().size().toSize(), text_rect)
        baseline = aligned_rect.top() + text_line.ascent()
        frame_option = QStyleOptionFrame()
        line_editor.initStyleOption(frame_option)
        contents = line_editor.style().subElementRect(QStyle.SubElement.SE_LineEditContents, frame_option, line_editor)
        parent_widget = editor.parentWidget()
        if parent_widget is None:
            raise RuntimeError("单元格编辑器缺少父控件")
        origin = line_editor.mapTo(parent_widget, contents.topLeft())
        contents_right = line_editor.mapTo(parent_widget, contents.bottomRight()).x()
        left_margin = text_rect.left() - origin.x() - self.LINE_EDIT_HORIZONTAL_MARGIN
        top_margin = round(baseline) - origin.y() - line_editor.fontMetrics().ascent() - self.LINE_EDIT_VERTICAL_MARGIN
        right_margin = contents_right - text_rect.right() + self.LINE_EDIT_HORIZONTAL_MARGIN
        line_editor.setTextMargins(left_margin, top_margin, right_margin, 0)

    def setModelData(self, editor, model, index):
        value = editor.currentText() if isinstance(editor, QComboBox) else editor.text()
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
        if active_editor is not None and watched is active_editor:
            if event.type() == QEvent.Type.KeyPress:
                key = event.key()
                line_editor = self._line_editor(active_editor)
                smart_completer = line_editor.property("smart_completer")
                # 补全器优先处理确认键，选中候选后再由表格提交编辑。
                if (smart_completer is not None and smart_completer.popup().isVisible()
                        and key in {Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab}):
                    smart_completer.accept_current_completion()
                    return True
                if key in {Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
                    self.commitData.emit(active_editor)
                    if active_editor.property("commit_ok"):
                        hint = QAbstractItemDelegate.EndEditHint.NoHint
                        if key == Qt.Key.Key_Tab:
                            hint = QAbstractItemDelegate.EndEditHint.EditNextItem
                        elif key == Qt.Key.Key_Backtab:
                            hint = QAbstractItemDelegate.EndEditHint.EditPreviousItem
                        self.closeEditor.emit(active_editor, hint)
                    return True
            if event.type() == QEvent.Type.FocusOut:
                if QApplication.activePopupWidget() is not None:
                    return False
                self.submit()
                return False
        return super().eventFilter(watched, event)


class StructureTableView(QTableView):
    focused = Signal(object)
    position_changed = Signal()
    draft_changed = Signal()

    def __init__(self, model: StructureTableModel, parent=None, syntax_registry: SyntaxRegistry | None = None):
        super().__init__(parent)
        self._edit_click_position = QPoint()
        self._first_line_number = 1
        self.setModel(model)
        self.setObjectName("StructureTable")
        self.setAccessibleName({"assembly": "程序集声明表", "global_variables": "全局变量表", "declaration": "子程序声明表", "parameters": "参数表", "variables": "局部变量表", "statements": "代码行表"}[model.section])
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
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.AnyKeyPressed)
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
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for position, column in enumerate(model.columns):
            self.setColumnWidth(position, column.width)
            if column.kind in {"bool", "flow"}:
                self.horizontalHeader().setSectionResizeMode(position, QHeaderView.ResizeMode.Fixed)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        self.clicked.connect(self._edit_clicked_cell)
        self.selectionModel().currentChanged.connect(lambda *_: self.position_changed.emit())
        model.modelReset.connect(self.fit_height)
        self.horizontalHeader().sectionResized.connect(lambda *_: self.fit_height())
        self.fit_height()

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """把系统字体同步到表格、表头和正在编辑的单元格。"""
        settings = settings.normalized()
        font = QFont(settings.font_family, settings.font_size)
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
                " }"
            )
        self.cell_delegate.apply_editor_font(font)
        self.fit_height()
        # 活动编辑框的字体变化后需要重算基线和边距，否则文字仍会按旧
        # 字号定位，在单元格内出现上移、下沉或裁切。
        if self.cell_delegate.active_editor is not None:
            self.updateEditorGeometries()
        self.horizontalHeader().update()
        self.viewport().update()

    def set_syntax_registry(self, registry: SyntaxRegistry) -> None:
        """更新后续单元格编辑器及当前补全弹窗使用的语法注册表。"""
        self.cell_delegate.syntax_registry = registry
        editor = self.cell_delegate.active_editor
        if editor is None:
            return
        line_editor = self.cell_delegate._line_editor(editor)
        completer = line_editor.property("smart_completer")
        if completer is not None:
            completer.set_completion_entries(
                registry.completion_entries(flow_source_prefix=False)
            )

    def fit_height(self) -> None:
        # 24px 保持默认紧凑布局；大字号则按实际字形高度扩展，确保表头、
        # 参数、变量以及活动输入框中的文字都不会被上下裁切。
        section_height = max(
            24,
            self.fontMetrics().height() + 2 * TABLE_CELL_VERTICAL_PADDING + 2,
        )
        self.verticalHeader().setDefaultSectionSize(section_height)
        rows = max(1, self.model().rowCount())
        self.horizontalHeader().setFixedHeight(section_height)
        self.setFixedHeight(
            section_height
            + rows * self.verticalHeader().defaultSectionSize()
            + 2 * self.frameWidth()
        )
        self.setFixedWidth(sum(self.columnWidth(column) for column in range(self.model().columnCount())) + 2 * self.frameWidth())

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
        index = self.currentIndex()
        node_id = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        column = index.column()
        with QSignalBlocker(self.selectionModel()):
            self.model().refresh()
            if node_id is not None:
                for row in range(self.model().rowCount()):
                    if self.model().node_id(row) == node_id:
                        self.setCurrentIndex(self.model().index(row, column))
                        break

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(self)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        if index != self.currentIndex() and not self.submit():
            event.accept()
            return
        super().mousePressEvent(event)

    def _edit_clicked_cell(self, index) -> None:
        if QApplication.keyboardModifiers() != Qt.KeyboardModifier.NoModifier or len(self.selectedIndexes()) != 1:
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
        self._edit_click_position = event.position().toPoint()
        super().mouseReleaseEvent(event)

    def submit(self) -> bool:
        return self.cell_delegate.submit()

    def first_editable_column(self) -> int:
        return 1 if self.model().section == "statements" else 0

    def add_row(self, position: int | None = None) -> None:
        if not self.submit():
            return
        offset = self.model().rowCount() if position is None else position
        if self.model().insert_row(offset):
            index = self.model().index(offset, self.first_editable_column())
            self.setCurrentIndex(index)
            self.setFocus()
            self.edit(index)

    def delete_selected(self) -> None:
        if self.submit():
            rows = [index.row() for index in self.selectedIndexes()]
            if rows:
                first = min(rows)
                self.model().delete_rows(rows)
                if self.model().rowCount():
                    self.setCurrentIndex(self.model().index(min(first, self.model().rowCount() - 1), self.first_editable_column()))

    def move_selected(self, direction: int) -> None:
        if self.submit() and self.currentIndex().isValid():
            row = self.currentIndex().row()
            column = self.currentIndex().column()
            if self.model().move_row(row, direction):
                self.setCurrentIndex(self.model().index(row + direction, column))

    def copy(self) -> None:
        editor = self.cell_delegate.active_editor
        if editor is not None:
            self.cell_delegate._line_editor(editor).copy()
            return
        indexes = [index for index in self.selectedIndexes() if self.model().columns[index.column()].kind not in {"flow", "reserved"}]
        if not indexes:
            return
        first_row, last_row = min(index.row() for index in indexes), max(index.row() for index in indexes)
        first_column, last_column = min(index.column() for index in indexes), max(index.column() for index in indexes)
        selected = {(index.row(), index.column()) for index in indexes}
        matrix = []
        for row in range(first_row, last_row + 1):
            values = []
            for column in range(first_column, last_column + 1):
                value = self.model().index(row, column).data(Qt.ItemDataRole.EditRole)
                values.append(("1" if value else "0") if isinstance(value, bool) else str(value or ""))
                if (row, column) not in selected:
                    values[-1] = ""
            matrix.append(values)
        if self.model().section == "statements":
            text = "\n".join(values[0] for values in matrix)
        else:
            stream = io.StringIO(newline="")
            csv.writer(stream, delimiter="\t", lineterminator="\n").writerows(matrix)
            text = stream.getvalue().removesuffix("\n")
        QApplication.clipboard().setText(text)

    def cut(self) -> None:
        editor = self.cell_delegate.active_editor
        if editor is not None:
            self.cell_delegate._line_editor(editor).cut()
            return
        self.copy()
        if self.model().section not in {"assembly", "declaration"}:
            self.delete_selected()

    def paste(self) -> None:
        editor = self.cell_delegate.active_editor
        text = QApplication.clipboard().text()
        if editor is not None and "\n" not in text and "\t" not in text:
            self.cell_delegate._line_editor(editor).paste()
            return
        if not text or not self.submit():
            return
        if self.model().section == "statements":
            matrix = [[line] for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
        else:
            try:
                matrix = list(csv.reader(io.StringIO(text), delimiter="\t", strict=True))
            except csv.Error as error:
                self.model().fail(ValueError(f"粘贴格式不正确：{error}"))
                return
        current = self.currentIndex()
        row, column = (current.row(), current.column()) if current.isValid() else (0, self.first_editable_column())
        if self.model().paste_cells(row, column, matrix):
            self.setCurrentIndex(self.model().index(row, column))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste()
        elif event.matches(QKeySequence.StandardKey.Cut):
            self.cut()
        elif event.key() == Qt.Key.Key_Delete and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.delete_selected()
        elif event.key() in {Qt.Key.Key_Up, Qt.Key.Key_Down} and event.modifiers() == Qt.KeyboardModifier.AltModifier:
            self.move_selected(-1 if event.key() == Qt.Key.Key_Up else 1)
        elif event.key() in {Qt.Key.Key_Insert, Qt.Key.Key_Return, Qt.Key.Key_Enter} and self.model().section not in {"assembly", "declaration"}:
            offset = self.currentIndex().row() + 1 if self.currentIndex().isValid() else 0
            self.add_row(offset)
        else:
            super().keyPressEvent(event)

    def _context_menu(self, position) -> None:
        index = self.indexAt(position)
        if index.isValid() and not self.selectionModel().isSelected(index):
            self.setCurrentIndex(index)
        menu = QMenu(self)
        menu.addAction("复制\tCtrl+C", self.copy)
        menu.addAction("粘贴\tCtrl+V", self.paste)
        if self.model().section not in {"assembly", "declaration"}:
            menu.addSeparator()
            menu.addAction("在下方插入行\tInsert", lambda: self.add_row(self.currentIndex().row() + 1))
            menu.addAction("删除选中行\tCtrl+Delete", self.delete_selected)
            menu.addAction("上移\tAlt+↑", lambda: self.move_selected(-1))
            menu.addAction("下移\tAlt+↓", lambda: self.move_selected(1))
        menu.exec(self.viewport().mapToGlobal(position))
