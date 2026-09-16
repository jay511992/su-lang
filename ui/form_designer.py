from __future__ import annotations

from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QKeyEvent, QKeySequence, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListView,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from model.window_form import COMPONENT_DEFINITION_BY_KEY, COMPONENT_DEFINITIONS, WindowComponent
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.icons import SolutionIcons

COMPONENT_MIME = "application/x-sulang-form-component"
GRID_SIZE = 8
HANDLE_SIZE = 7
# 组件类型与图标名称保持独立映射，后续增加专用图标时只需修改这里。
COMPONENT_ICON_BY_KIND = {
    "label": "component_label",
    "button": "component_button",
    "edit": "component_edit",
    "multiline_edit": "component_multiline_edit",
    "checkbox": "component_checkbox",
    "radio": "component_radio",
    "combo": "component_combo",
    "listbox": "component_listbox",
    "picture": "component_picture",
}


class ComponentToolbox(QListWidget):
    """提供基础组件并输出稳定组件 key 的拖拽数据。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormComponentToolbox")
        self.setDragEnabled(True)
        self.setMinimumWidth(150)
        self.setMaximumWidth(210)
        icons = SolutionIcons()
        for definition in COMPONENT_DEFINITIONS:
            icon_name = COMPONENT_ICON_BY_KIND.get(definition.key, "component")
            item = QListWidgetItem(icons.icon(icon_name), definition.display_name)
            item.setData(Qt.ItemDataRole.UserRole, definition.key)
            item.setToolTip(f"拖到窗体中创建{definition.display_name}")
            self.addItem(item)
        self.set_display_mode("list")

    def set_display_mode(self, mode: str) -> None:
        """在同一组件数据源上切换列表或图标布局。"""
        if mode not in {"list", "icon"}:
            raise ValueError(f"不支持的组件显示方式：{mode}")
        self.display_mode = mode
        if mode == "list":
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
            self.setResizeMode(QListView.ResizeMode.Fixed)
            self.setIconSize(QSize(18, 18))
            self.setGridSize(QSize())
            self.setSpacing(1)
        else:
            self.setViewMode(QListView.ViewMode.IconMode)
            self.setFlow(QListView.Flow.LeftToRight)
            self.setWrapping(True)
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setIconSize(QSize(32, 32))
            self.setGridSize(QSize(78, 62))
            self.setSpacing(3)

    def startDrag(self, _supported_actions) -> None:
        item = self.currentItem()
        if item is None:
            return
        mime = QMimeData()
        mime.setData(COMPONENT_MIME, QByteArray(str(item.data(Qt.ItemDataRole.UserRole)).encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class DesignerItem(QFrame):
    """在设计期绘制组件，并提供移动与八方向缩放。"""

    selected = Signal(str)
    geometry_committed = Signal(str, int, int, int, int)

    def __init__(self, component: WindowComponent, parent: QWidget):
        super().__init__(parent)
        self.component_id = component.id
        self.kind = component.kind
        self.text = component.text
        self.component_name = component.name
        self.is_selected = False
        self._operation = ""
        self._press_global = QPoint()
        self._start_geometry = QRect()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.update_component(component)

    def update_component(self, component: WindowComponent) -> None:
        self.kind = component.kind
        self.text = component.text
        self.component_name = component.name
        self.setGeometry(component.x, component.y, component.width, component.height)
        self.setToolTip(f"{COMPONENT_DEFINITION_BY_KEY[component.kind].display_name} · {component.name}")
        self.update()

    def set_selected(self, selected: bool) -> None:
        self.is_selected = selected
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = self.rect().adjusted(1, 1, -2, -2)
        painter.fillRect(rect, QColor("#f5f5f5"))
        border = QColor("#7a8696")
        if self.kind in {"edit", "multiline_edit", "combo", "listbox", "picture"}:
            painter.setPen(border)
            painter.drawRect(rect)
        if self.kind in {"button", "checkbox", "radio"}:
            if self.kind == "button":
                painter.fillRect(rect, QColor("#e7e7e7"))
                painter.setPen(border)
                painter.drawRect(rect)
            else:
                marker = QRect(5, max(4, (self.height() - 14) // 2), 13, 13)
                painter.setPen(QColor("#59636f"))
                painter.drawEllipse(marker) if self.kind == "radio" else painter.drawRect(marker)
        if self.kind == "combo":
            painter.fillRect(QRect(max(0, self.width() - 24), 2, 21, max(0, self.height() - 4)), QColor("#e2e5e8"))
            painter.drawText(QRect(max(0, self.width() - 24), 0, 21, self.height()), Qt.AlignmentFlag.AlignCenter, "▼")
        elif self.kind == "picture":
            painter.setPen(QColor("#9199a3"))
            painter.drawLine(rect.topLeft(), rect.bottomRight())
            painter.drawLine(rect.topRight(), rect.bottomLeft())
        elif self.kind == "listbox":
            painter.setPen(QColor("#8c949e"))
            for y in range(8, min(self.height() - 4, 48), 14):
                painter.drawLine(7, y, max(7, self.width() - 8), y)
        elif self.kind == "multiline_edit":
            painter.setPen(QColor("#9ca3ab"))
            for y in range(9, min(self.height() - 4, 50), 14):
                painter.drawLine(7, y, max(7, self.width() - 8), y)
        text_rect = rect.adjusted(7, 2, -7, -2)
        if self.kind in {"checkbox", "radio"}:
            text_rect.adjust(17, 0, 0, 0)
        alignment = Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignCenter if self.kind == "button" else Qt.AlignmentFlag.AlignLeft
        )
        painter.setPen(QColor("#20252b"))
        painter.drawText(text_rect, alignment, self.text or self.component_name)
        if self.is_selected:
            painter.setPen(QPen(QColor("#1473e6"), 1, Qt.PenStyle.DashLine))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QColor("#1473e6"))
            for handle in self._handle_rects().values():
                painter.drawRect(handle)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.selected.emit(self.component_id)
        if self.parentWidget() is not None:
            self.parentWidget().setFocus()
        self._press_global = event.globalPosition().toPoint()
        self._start_geometry = self.geometry()
        self._operation = self._hit_handle(event.position().toPoint())
        if not self._operation:
            self._operation = "move"
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._operation:
            return super().mouseMoveEvent(event)
        delta = event.globalPosition().toPoint() - self._press_global
        rect = QRect(self._start_geometry)
        if self._operation == "move":
            rect.moveTo(self._start_geometry.topLeft() + delta)
        else:
            if "l" in self._operation:
                rect.setLeft(min(rect.right() - 15, rect.left() + delta.x()))
            if "r" in self._operation:
                rect.setRight(max(rect.left() + 15, rect.right() + delta.x()))
            if "t" in self._operation:
                rect.setTop(min(rect.bottom() - 15, rect.top() + delta.y()))
            if "b" in self._operation:
                rect.setBottom(max(rect.top() + 15, rect.bottom() + delta.y()))
        self.setGeometry(self._bounded(rect))
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._operation:
            rect = self._snap(self._bounded(self.geometry()))
            self.setGeometry(rect)
            self._operation = ""
            self.geometry_committed.emit(self.component_id, rect.x(), rect.y(), rect.width(), rect.height())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _bounded(self, rect: QRect) -> QRect:
        parent_rect = self.parentWidget().rect() if self.parentWidget() is not None else QRect()
        rect.setWidth(max(16, min(rect.width(), parent_rect.width())))
        rect.setHeight(max(16, min(rect.height(), parent_rect.height())))
        rect.moveLeft(max(0, min(rect.left(), max(0, parent_rect.width() - rect.width()))))
        rect.moveTop(max(0, min(rect.top(), max(0, parent_rect.height() - rect.height()))))
        return rect

    @staticmethod
    def _snap(rect: QRect) -> QRect:
        snap = lambda value: int(round(value / GRID_SIZE) * GRID_SIZE)
        return QRect(snap(rect.x()), snap(rect.y()), max(16, snap(rect.width())), max(16, snap(rect.height())))

    def _handle_rects(self) -> dict[str, QRect]:
        half = HANDLE_SIZE // 2
        left, right = 0, self.width() - HANDLE_SIZE
        top, bottom = 0, self.height() - HANDLE_SIZE
        center_x = max(0, self.width() // 2 - half)
        center_y = max(0, self.height() // 2 - half)
        return {
            "lt": QRect(left, top, HANDLE_SIZE, HANDLE_SIZE),
            "t": QRect(center_x, top, HANDLE_SIZE, HANDLE_SIZE),
            "rt": QRect(right, top, HANDLE_SIZE, HANDLE_SIZE),
            "l": QRect(left, center_y, HANDLE_SIZE, HANDLE_SIZE),
            "r": QRect(right, center_y, HANDLE_SIZE, HANDLE_SIZE),
            "lb": QRect(left, bottom, HANDLE_SIZE, HANDLE_SIZE),
            "b": QRect(center_x, bottom, HANDLE_SIZE, HANDLE_SIZE),
            "rb": QRect(right, bottom, HANDLE_SIZE, HANDLE_SIZE),
        }

    def _hit_handle(self, position: QPoint) -> str:
        return next((name for name, rect in self._handle_rects().items() if rect.adjusted(-2, -2, 2, 2).contains(position)), "")


class FormCanvas(QFrame):
    """承载设计期组件，处理网格、选中和工具箱拖放。"""

    component_dropped = Signal(str, int, int)
    component_selected = Signal(str)
    geometry_committed = Signal(str, int, int, int, int)
    delete_requested = Signal()
    duplicate_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormDesignCanvas")
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QFrame.Shape.Box)
        self.setStyleSheet("#FormDesignCanvas { background: #ffffff; border: 1px solid #7f8791; }")
        self.items: dict[str, DesignerItem] = {}

    def set_components(self, components: list[WindowComponent], selected_id: str = "") -> None:
        incoming = {item.id: item for item in components}
        for component_id in set(self.items) - set(incoming):
            self.items.pop(component_id).deleteLater()
        for component in components:
            item = self.items.get(component.id)
            if item is None:
                item = DesignerItem(component, self)
                item.selected.connect(self.component_selected)
                item.geometry_committed.connect(self.geometry_committed)
                self.items[component.id] = item
            else:
                item.update_component(component)
            item.set_selected(component.id == selected_id)
            item.show()
            item.raise_()
        self.update()

    def set_selected(self, component_id: str) -> None:
        for item_id, item in self.items.items():
            item.set_selected(item_id == component_id)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(QColor("#e6e9ed"))
        for x in range(GRID_SIZE, self.width(), GRID_SIZE):
            for y in range(GRID_SIZE, self.height(), GRID_SIZE):
                painter.drawPoint(x, y)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.component_selected.emit("")
            self.setFocus()
        super().mousePressEvent(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(COMPONENT_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(COMPONENT_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if not event.mimeData().hasFormat(COMPONENT_MIME):
            return
        kind = bytes(event.mimeData().data(COMPONENT_MIME)).decode("utf-8", "replace")
        point = event.position().toPoint()
        self.component_dropped.emit(kind, point.x(), point.y())
        event.acceptProposedAction()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_requested.emit()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Copy):
            return super().keyPressEvent(event)
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_D:
            self.duplicate_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class FormDesignerPage(QWidget):
    """组合工具箱和画布的 MFC 窗体设计页。"""

    document_changed = Signal()
    selection_changed = Signal(str, str)
    history_requested = Signal(bool)

    def __init__(self, document: ProjectDocument, form_id: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.document = document
        self.form_id = form_id
        self.editor = FormEditor(document, form_id)
        self.selected_component_id = ""
        self.toolbox = ComponentToolbox()
        self.canvas = FormCanvas()
        self.canvas.component_dropped.connect(self._add_component)
        self.canvas.component_selected.connect(self.select_component)
        self.canvas.geometry_committed.connect(self._commit_geometry)
        self.canvas.delete_requested.connect(self.delete_selected)
        self.canvas.duplicate_requested.connect(self.duplicate_selected)
        scroll = QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setWidget(self.canvas)
        scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self._toolbox_panel())
        self.splitter.addWidget(scroll)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([180, 840])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.splitter)
        self.refresh_from_document()

    @property
    def page_name(self) -> str:
        return f"{self.editor.form.name} [设计]"

    def _toolbox_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 4, 8)
        title = QLabel("基础组件")
        title.setObjectName("PropertyTitle")
        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.addWidget(title)
        mode_row.addStretch(1)
        self.toolbox_mode_group = QButtonGroup(self)
        self.toolbox_mode_group.setExclusive(True)
        for text, mode in (("列表", "list"), ("图标", "icon")):
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            button.setChecked(mode == self.toolbox.display_mode)
            button.setToolTip(f"以{text}方式显示组件")
            button.clicked.connect(lambda _checked=False, value=mode: self.toolbox.set_display_mode(value))
            self.toolbox_mode_group.addButton(button)
            mode_row.addWidget(button)
        hint = QLabel("拖动组件到窗体中创建")
        hint.setObjectName("PanelHint")
        layout.addLayout(mode_row)
        layout.addWidget(hint)
        layout.addWidget(self.toolbox, 1)
        return panel

    def refresh_from_document(self) -> None:
        form = self.editor.form
        self.canvas.setFixedSize(form.width, form.height)
        if self.selected_component_id and form.find_component(self.selected_component_id) is None:
            self.selected_component_id = ""
        self.canvas.set_components(form.components, self.selected_component_id)

    def select_component(self, component_id: str) -> None:
        self.selected_component_id = component_id
        self.canvas.set_selected(component_id)
        self.selection_changed.emit("form_component" if component_id else "form", component_id or self.form_id)

    def delete_selected(self) -> None:
        if not self.selected_component_id:
            return
        self.editor.remove_component(self.selected_component_id)
        self.selected_component_id = ""
        self._changed()

    def duplicate_selected(self) -> None:
        if not self.selected_component_id:
            return
        self.selected_component_id = self.editor.duplicate_component(self.selected_component_id)
        self._changed()

    def _add_component(self, kind: str, x: int, y: int) -> None:
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            return
        self.selected_component_id = self.editor.add_component(
            kind,
            int(round((x - definition.default_width / 2) / GRID_SIZE) * GRID_SIZE),
            int(round((y - definition.default_height / 2) / GRID_SIZE) * GRID_SIZE),
        )
        self._changed()

    def _commit_geometry(self, component_id: str, x: int, y: int, width: int, height: int) -> None:
        self.editor.update_component(component_id, x=x, y=y, width=width, height=height)
        self.selected_component_id = component_id
        self._changed()

    def _changed(self) -> None:
        self.refresh_from_document()
        self.document_changed.emit()
        self.selection_changed.emit(
            "form_component" if self.selected_component_id else "form",
            self.selected_component_id or self.form_id,
        )

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.matches(QKeySequence.StandardKey.Undo):
            self.history_requested.emit(False)
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self.history_requested.emit(True)
            event.accept()
            return
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_selected()
            event.accept()
            return
        super().keyPressEvent(event)
