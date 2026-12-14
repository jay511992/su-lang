from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QDrag,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QRubberBand,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from model.window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    WindowComponent,
    WindowForm,
    component_definitions,
    resolve_component_image_path,
)
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.designer_controls import (
    DesignerCheckBox,
    DesignerComboBox,
    DesignerPicture,
    DesignerRadioButton,
)
from ui.form_menu_editor import FormMenuEditorDialog
from ui.icons import SolutionIcons

COMPONENT_MIME = "application/x-sulang-form-component"
COMPONENT_CLIPBOARD_MIME = "application/x-sulang-form-components"
GRID_SIZE = 8
DRAG_THRESHOLD = 4
HANDLE_SIZE = 7
# 缩放点与组件边缘保持间距，确保点位始终显示在组件外侧。
HANDLE_MARGIN = HANDLE_SIZE + 3
FORM_FRAME_BORDER = 1
FORM_TITLE_BAR_HEIGHT = 32
FORM_CAPTION_BUTTON_WIDTH = 46
# 窗体边框上的缩放热区：贴着边框内侧，避免与画布组件争抢点击。
FRAME_RESIZE_EDGE = 4
FRAME_RESIZE_CORNER = 10
# 设计画板：窗体外框放在固定宿主里，留白给边框缩放热区，也避免滚动区居中重排。
DESIGNER_CANVAS_PADDING = 48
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

# 八个缩放点使用与调整方向一致的系统鼠标指针。
RESIZE_CURSOR_BY_HANDLE = {
    "lt": Qt.CursorShape.SizeFDiagCursor,
    "t": Qt.CursorShape.SizeVerCursor,
    "rt": Qt.CursorShape.SizeBDiagCursor,
    "l": Qt.CursorShape.SizeHorCursor,
    "r": Qt.CursorShape.SizeHorCursor,
    "lb": Qt.CursorShape.SizeBDiagCursor,
    "b": Qt.CursorShape.SizeVerCursor,
    "rb": Qt.CursorShape.SizeFDiagCursor,
}


def create_component_preview(
    component: WindowComponent,
    parent: QWidget,
    project_root: str | Path | None = None,
) -> QWidget:
    """创建与运行时控件类型对应的 Qt 预览控件。

    设计器只负责显示和编辑布局，模型中的组件类型仍由 DUI 生成器负责转换。
    这里使用真实 Qt 控件而不是绘制近似图形，使设计态的字体、边框、内边距和
    控件内容更接近最终窗口。``project_root`` 只用于解析图片框的相对路径。
    """
    definition = COMPONENT_DEFINITION_BY_KEY.get(component.kind)
    preview_class = definition.preview.qt_class if definition is not None and definition.preview is not None else ""
    custom_factories = {
        "QLabel": QLabel,
        "QPushButton": QPushButton,
        "QLineEdit": QLineEdit,
        "QPlainTextEdit": QPlainTextEdit,
        "QCheckBox": QCheckBox,
        "QRadioButton": QRadioButton,
        "QComboBox": QComboBox,
        "QListWidget": QListWidget,
        "QTreeWidget": QTreeWidget,
        "QTableWidget": QTableWidget,
        "QSpinBox": QSpinBox,
        "QSlider": QSlider,
    }
    if component.kind == "label":
        widget: QWidget = QLabel(parent)
        widget.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    elif component.kind == "button":
        widget = QPushButton(parent)
    elif component.kind == "edit":
        widget = QLineEdit(parent)
    elif component.kind == "multiline_edit":
        widget = QPlainTextEdit(parent)
    elif component.kind == "checkbox":
        # 自绘预览：外观与运行态 OptionSkinControl 一致，点击行为仍是 QCheckBox。
        widget = DesignerCheckBox(parent)
    elif component.kind == "radio":
        widget = DesignerRadioButton(parent)
    elif component.kind == "combo":
        # 自绘预览：外观与运行态 ComboSkinControl 一致，展开下拉仍是 QComboBox。
        widget = DesignerComboBox(parent)
    elif component.kind == "listbox":
        widget = QListWidget(parent)
    elif component.kind == "picture":
        # 与运行态 bkimage 一致：有图片时铺满控件，没有图片时显示占位文本。
        widget = DesignerPicture(parent)
    elif preview_class in custom_factories:
        widget = custom_factories[preview_class](parent)
    else:
        # 自定义组件只允许使用白名单 Qt 预览类；未知类使用通用标签，不执行外部代码。
        widget = QLabel(parent)
        widget.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        placeholder = definition.preview.placeholder if definition is not None and definition.preview is not None else ""
        if placeholder:
            widget.setText(placeholder)
    widget.setObjectName("FormPreviewWidget")
    widget.setProperty("componentKind", component.kind)
    widget.setPalette(_preview_palette())
    _apply_component_preview(widget, component, project_root)
    return widget


def _apply_component_preview(
    widget: QWidget,
    component: WindowComponent,
    project_root: str | Path | None = None,
) -> None:
    """把模型内容同步到真实预览控件。"""
    text = component.text or ""
    alignment_style = ""
    properties = component.properties
    flags = {
        "left": Qt.AlignmentFlag.AlignLeft,
        "center": Qt.AlignmentFlag.AlignCenter,
        "right": Qt.AlignmentFlag.AlignRight,
    }
    family = str(properties.get("font_family", "Segoe UI")).strip() or "Segoe UI"
    try:
        point_size = max(6, min(72, int(properties.get("font_size", 9))))
    except (TypeError, ValueError):
        point_size = 9
    font = QFont(family, point_size)
    font.setBold(bool(properties.get("font_bold", False)))
    font.setItalic(bool(properties.get("font_italic", False)))
    font.setUnderline(bool(properties.get("font_underline", False)))
    widget.setFont(font)
    if isinstance(widget, (QLabel, QPushButton, QCheckBox, QRadioButton)):
        widget.setText(text or component.name)
    elif isinstance(widget, QLineEdit):
        widget.setText(text)
    elif isinstance(widget, QPlainTextEdit):
        widget.setPlainText(text)
    elif isinstance(widget, QComboBox):
        items = properties.get("items", [])
        if isinstance(items, (list, tuple)):
            current = properties.get("current_index", 0)
            widget.blockSignals(True)
            widget.clear()
            widget.addItems([str(item) for item in items])
            try:
                current_index = int(current)
            except (TypeError, ValueError):
                current_index = -1
            widget.setCurrentIndex(max(0, min(current_index, widget.count() - 1)) if widget.count() else -1)
            widget.blockSignals(False)
    elif isinstance(widget, QListWidget):
        items = properties.get("items", [])
        if isinstance(items, (list, tuple)):
            widget.clear()
            widget.addItems([str(item) for item in items])
            current = properties.get("current_index", -1)
            if widget.count() and isinstance(current, int) and 0 <= current < widget.count():
                widget.setCurrentRow(current)
    if isinstance(widget, QPlainTextEdit):
        widget.setReadOnly(bool(properties.get("read_only", False)))
    if isinstance(widget, QLineEdit):
        widget.setReadOnly(bool(properties.get("read_only", False)))
        widget.setEchoMode(
            QLineEdit.EchoMode.Password
            if properties.get("password", False)
            else QLineEdit.EchoMode.Normal
        )
    if isinstance(widget, (QCheckBox, QRadioButton)):
        widget.setChecked(bool(properties.get("checked", False)))
    if isinstance(widget, (QLabel, QPushButton, QCheckBox, QRadioButton)):
        alignment = str(properties.get("alignment", "left"))
        if isinstance(widget, QLabel):
            widget.setAlignment(Qt.AlignmentFlag.AlignVCenter | flags.get(alignment, flags["left"]))
        elif isinstance(widget, QPushButton):
            alignment_style = f" QPushButton#FormPreviewWidget {{ text-align: {alignment}; }}"
    if isinstance(widget, QLineEdit):
        widget.setAlignment(flags.get(str(properties.get("alignment", "left")), flags["left"]))
    if isinstance(widget, DesignerPicture):
        # 有图片就按运行态“整幅拉伸”显示，没有图片时回落到占位文本。
        widget.set_image(
            resolve_component_image_path(properties.get("image"), project_root),
            text or component.name or "图片",
        )
    widget.setEnabled(bool(properties.get("enabled", True)))
    widget.setVisible(bool(properties.get("visible", True)))
    if isinstance(widget, (DesignerCheckBox, DesignerRadioButton, DesignerComboBox)):
        # 自绘预览自己处理底色/文字色，再用 QSS 会和自绘打架。
        widget.apply_preview_colors(
            properties.get("text_color", "#202124"),
            properties.get("background_color", "#ffffff"),
        )
        widget.setStyleSheet("")
    else:
        widget.setStyleSheet(_preview_style(component.kind, properties) + alignment_style)


PREVIEW_BORDER_COLOR = "#9AA5B1"
PREVIEW_SELECTION_BG = "#C1E3FF"
PREVIEW_SELECTION_TEXT = "#000000"
PREVIEW_DISABLED_TEXT = "#A7A6AA"


def _preview_style(kind: str, properties: dict | None = None) -> str:
    """使用统一浅色外观，且尽量贴近 duilib 默认主题的实机配色。

    边框 ``#9AA5B1``、选中行 ``#C1E3FF``/黑字、禁用文字 ``#A7A6AA`` 都是从
    ``all_v7.png``（九组件探针）逐像素采样得到的；改 SDK 主题时要同步这里。
    """
    properties = properties or {}
    text_color = QColor(str(properties.get("text_color", "#202124")))
    background_color = QColor(str(properties.get("background_color", "#ffffff")))
    if not text_color.isValid():
        text_color = QColor("#202124")
    if not background_color.isValid():
        background_color = QColor("#ffffff")
    common = f"color: {text_color.name()}; background: {background_color.name()};"
    if kind == "label":
        return f"QLabel#FormPreviewWidget {{ {common} border: 0; }}"
    if kind == "button":
        return (
            f"QPushButton#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
            "border-radius: 0; padding: 2px 8px; }"
            "QPushButton#FormPreviewWidget:hover { background: #e9f3fb; border-color: #5b9bd5; }"
            "QPushButton#FormPreviewWidget:pressed { background: #d7eaf8; border-color: #2b78b8; }"
            f"QPushButton#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    if kind in {"checkbox", "radio"}:
        return (
            f"QCheckBox#FormPreviewWidget, QRadioButton#FormPreviewWidget {{ {common} spacing: 5px; }}"
            f"QCheckBox#FormPreviewWidget:disabled, QRadioButton#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    if kind == "edit":
        return (
            f"QLineEdit#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
            f"border-radius: 0; padding: 2px 4px; selection-background-color: {PREVIEW_SELECTION_BG}; "
            f"selection-color: {PREVIEW_SELECTION_TEXT}; }}"
            f"QLineEdit#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    if kind == "multiline_edit":
        return (
            f"QPlainTextEdit#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
            f"border-radius: 0; padding: 3px; selection-background-color: {PREVIEW_SELECTION_BG}; "
            f"selection-color: {PREVIEW_SELECTION_TEXT}; }}"
            f"QPlainTextEdit#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    if kind == "combo":
        return (
            f"QComboBox#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
            "border-radius: 0; padding: 2px 25px 2px 4px; }"
            f"QComboBox#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
            "QComboBox#FormPreviewWidget::drop-down { subcontrol-origin: padding; subcontrol-position: top right; "
            f"width: 22px; border-left: 1px solid {PREVIEW_BORDER_COLOR}; background: #ffffff; }}"
            "QComboBox#FormPreviewWidget::drop-down:hover { background: #e5f1fb; }"
            "QComboBox#FormPreviewWidget QAbstractItemView { background: #ffffff; color: #202124; "
            f"border: 1px solid {PREVIEW_BORDER_COLOR}; selection-background-color: {PREVIEW_SELECTION_BG}; "
            f"selection-color: {PREVIEW_SELECTION_TEXT}; }}"
        )
    if kind == "listbox":
        return (
            f"QListWidget#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
            "outline: none; padding: 1px; }"
            "QListWidget#FormPreviewWidget::item { padding: 2px 4px; }"
            f"QListWidget#FormPreviewWidget::item:selected {{ background: {PREVIEW_SELECTION_BG}; "
            f"color: {PREVIEW_SELECTION_TEXT}; }}"
            f"QListWidget#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    if kind == "picture":
        # 运行态图片框没有边框（图片铺满控件），设计态留一条浅边才看得出控件范围。
        return (
            f"QLabel#FormPreviewWidget {{ {common} "
            f"border: 1px solid {PREVIEW_BORDER_COLOR}; }}"
            f"QLabel#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}"
        )
    return (
        f"QLabel#FormPreviewWidget {{ {common} border: 1px solid {PREVIEW_BORDER_COLOR}; "
        "padding: 2px 4px; }"
    )


def _preview_palette() -> QPalette:
    """为设计器控件提供稳定的浅色系统调色板。"""
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: "#f0f0f0",
        QPalette.ColorRole.WindowText: "#202124",
        QPalette.ColorRole.Base: "#ffffff",
        QPalette.ColorRole.AlternateBase: "#f5f5f5",
        QPalette.ColorRole.Text: "#202124",
        QPalette.ColorRole.Button: "#f5f5f5",
        QPalette.ColorRole.ButtonText: "#202124",
        QPalette.ColorRole.Highlight: "#0078d7",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: "#777777",
    }
    for role, color in colors.items():
        palette.setColor(QPalette.ColorGroup.All, role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor("#8f8f8f"))
    return palette


class ComponentToolbox(QListWidget):
    """提供基础组件并输出稳定组件 key 的拖拽数据。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormComponentToolbox")
        self.setDragEnabled(True)
        self.setMinimumWidth(140)
        self.setMaximumWidth(210)
        self._icons = SolutionIcons()
        self.display_mode = "list"
        self.reload_components()
        self.set_display_mode("list")

    def reload_components(self) -> None:
        """按当前组件注册表重建工具箱，支持支持库热加载。"""
        previous_mode = self.display_mode
        self.clear()
        for definition in component_definitions():
            icon_name = COMPONENT_ICON_BY_KIND.get(definition.key, "component")
            item = QListWidgetItem(self._icons.icon(icon_name), definition.display_name)
            item.setData(Qt.ItemDataRole.UserRole, definition.key)
            item.setToolTip(f"单击后在窗体中单击或拖动创建{definition.display_name}")
            self.addItem(item)
        self.set_display_mode(previous_mode)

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


class DesignerOverlay(QFrame):
    """覆盖在真实预览控件上的设计期选中框和缩放控制点。"""

    def __init__(self, owner: DesignerItem, parent: QWidget | None = None):
        # 覆盖层作为画布的同级控件，才能在组件外侧接收缩放点鼠标事件。
        super().__init__(parent or owner)
        self.owner = owner
        self._forwarding = False
        self.setMouseTracking(True)
        self.setStyleSheet("background: transparent; border: 0;")

    def paintEvent(self, event) -> None:
        del event
        if not self.owner.is_selected or self.owner.preview_mode:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if not self.owner.is_active or self.owner.locked:
            return
        painter.setPen(QPen(QColor("#0b4f9c"), 1))
        painter.setBrush(QColor("#3d9bf2"))
        for handle in self.owner._handle_rects().values():
            painter.drawRect(handle.adjusted(0, 0, -1, -1))

    def _handle_at(self, position: QPoint) -> str:
        """返回鼠标位置命中的缩放点名称。"""
        return next(
            (
                name
                for name, rect in self.owner._handle_rects().items()
                if rect.adjusted(-2, -2, 2, 2).contains(position)
            ),
            "",
        )

    def _update_cursor(self, position: QPoint) -> None:
        """根据缩放点或组件移动区域更新设计期鼠标指针。"""
        if self.owner.locked:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        handle = self._handle_at(position) if self.owner.is_active else ""
        self.setCursor(
            RESIZE_CURSOR_BY_HANDLE.get(handle, Qt.CursorShape.SizeAllCursor)
        )

    def enterEvent(self, event) -> None:
        if not self.owner.preview_mode:
            self._update_cursor(event.position().toPoint())
        super().enterEvent(event)

    def event(self, event) -> bool:
        """统一处理悬停移动，避免不同平台遗漏无按钮鼠标移动事件。"""
        if (
            event.type() == QEvent.Type.MouseMove
            and not self._forwarding
            and not self.owner.preview_mode
        ):
            self._update_cursor(event.position().toPoint())
        return super().event(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        handle = self._handle_at(event.position().toPoint())
        if handle and self.owner.is_active:
            self.setCursor(RESIZE_CURSOR_BY_HANDLE[handle])
            self.owner.begin_external_resize(handle, event)
            self._forwarding = True
            event.accept()
            return
        # 覆盖层覆盖组件本体，普通点击转发给组件处理选中和移动。
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self._forwarding = True
        self.owner.mousePressEvent(event)
        event.accept()

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """把覆盖层右键请求交给所属组件。"""
        self.owner.context_menu_requested.emit(self.owner.component_id, event.globalPos())
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._forwarding:
            operation = self.owner._operation
            self.setCursor(
                RESIZE_CURSOR_BY_HANDLE.get(operation, Qt.CursorShape.SizeAllCursor)
            )
            self.owner.mouseMoveEvent(event)
            event.accept()
            return
        self._update_cursor(event.position().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._forwarding:
            self.owner.mouseReleaseEvent(event)
            self._forwarding = False
            self._update_cursor(event.position().toPoint())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """把组件上的双击转发给设计项，触发双击事件创建。"""
        if event.button() == Qt.MouseButton.LeftButton:
            self.owner.mouseDoubleClickEvent(event)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class DesignerItem(QFrame):
    """用真实 Qt 控件显示组件，并提供设计期移动与八方向缩放。"""

    selected = Signal(str, int)
    interaction_started = Signal(str, str)
    move_previewed = Signal(str, int, int)
    move_committed = Signal(str)
    geometry_committed = Signal(str, int, int, int, int)
    event_requested = Signal(str, str)
    context_menu_requested = Signal(str, object)

    def __init__(self, component: WindowComponent, parent: QWidget):
        super().__init__(parent)
        self.component_id = component.id
        self.kind = component.kind
        self.text = component.text
        self.component_name = component.name
        self.is_selected = False
        self.is_active = False
        self.preview_mode = False
        self.locked = False
        self._operation = ""
        self._press_global = QPoint()
        self._start_geometry = QRect()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("background: transparent; border: 0;")
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.preview = create_component_preview(component, self, self._project_root())
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.preview.setCursor(Qt.CursorShape.SizeAllCursor)
        self.overlay = DesignerOverlay(self, parent)
        self.update_component(component)

    def _project_root(self) -> Path | None:
        """画布上配置的项目根目录，供图片框预览解析相对路径。"""
        canvas = self.parent()
        return getattr(canvas, "project_root", None) if isinstance(canvas, FormCanvas) else None

    def update_component(self, component: WindowComponent) -> None:
        previous_kind = self.kind
        self.kind = component.kind
        self.text = component.text
        self.component_name = component.name
        self.locked = bool(component.locked)
        self.setGeometry(component.x, component.y, component.width, component.height)
        self.setToolTip(f"{COMPONENT_DEFINITION_BY_KEY[component.kind].display_name} · {component.name}")
        if previous_kind != component.kind:
            self.preview.deleteLater()
            self.preview = create_component_preview(component, self, self._project_root())
            self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not self.preview_mode)
        _apply_component_preview(self.preview, component, self._project_root())
        self.preview.setGeometry(self.rect())
        self.preview.lower()
        self._sync_overlay_geometry()
        self.overlay.raise_()
        self.overlay.update()
        if not self.preview_mode:
            cursor = Qt.CursorShape.ArrowCursor if self.locked else Qt.CursorShape.SizeAllCursor
            self.setCursor(cursor)
            self.preview.setCursor(cursor)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.preview.setGeometry(self.rect())
        self._sync_overlay_geometry()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._sync_overlay_geometry()

    def _sync_overlay_geometry(self) -> None:
        """把同级覆盖层同步到组件外扩区域。"""
        margin = HANDLE_MARGIN
        self.overlay.setGeometry(
            self.x() - margin,
            self.y() - margin,
            self.width() + margin * 2,
            self.height() + margin * 2,
        )

    def set_preview_mode(self, enabled: bool) -> None:
        """切换设计态和预览态，预览态允许真实控件接收鼠标和键盘输入。"""
        self.preview_mode = bool(enabled)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not self.preview_mode)
        if self.preview_mode:
            self.unsetCursor()
            self.preview.unsetCursor()
            self.overlay.unsetCursor()
        else:
            cursor = Qt.CursorShape.ArrowCursor if self.locked else Qt.CursorShape.SizeAllCursor
            self.setCursor(cursor)
            self.preview.setCursor(cursor)
            self.overlay.setCursor(cursor)
        self.overlay.setVisible(not self.preview_mode and self.is_selected)
        if not self.preview_mode and self.is_active:
            self.overlay.raise_()
        self.overlay.update()
        self.update()

    def set_selected(self, selected: bool, active: bool = False) -> None:
        self.is_selected = selected
        self.is_active = selected and active
        self.overlay.setVisible(not self.preview_mode and selected)
        if self.is_active and not self.preview_mode:
            self.overlay.raise_()
        self.overlay.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.selected.emit(self.component_id, int(event.modifiers().value))
        if self.parentWidget() is not None:
            self.parentWidget().setFocus()
        if not self.is_selected:
            self._operation = ""
            event.accept()
            return
        if self.locked:
            self._operation = ""
            event.accept()
            return
        self._press_global = event.globalPosition().toPoint()
        self._start_geometry = self.geometry()
        self._operation = self._hit_handle(self.mapFromGlobal(self._press_global))
        if not self._operation:
            self._operation = "move"
        self.interaction_started.emit(self.component_id, self._operation)
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """双击组件时进入该组件的默认事件，与易语言行为一致。"""
        definition = COMPONENT_DEFINITION_BY_KEY.get(self.kind)
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.is_selected
            and self.is_active
            and not self.preview_mode
            and definition is not None
            and definition.events
        ):
            # 易语言双击按钮进入“被单击”，而不是“被双击”；默认事件取
            # 支持库声明的第一个事件，其余事件仍在属性栏选择。
            self.event_requested.emit(self.component_id, definition.events[0])
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def begin_external_resize(self, operation: str, event: QMouseEvent) -> None:
        """从组件外侧的缩放点开始调整尺寸。"""
        if not self.is_active or self.preview_mode or self.locked:
            return
        if self.parentWidget() is not None:
            self.parentWidget().setFocus()
        self._press_global = event.globalPosition().toPoint()
        self._start_geometry = self.geometry()
        self._operation = operation
        self.interaction_started.emit(self.component_id, operation)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._operation:
            return super().mouseMoveEvent(event)
        delta = event.globalPosition().toPoint() - self._press_global
        if self._operation == "move":
            self.move_previewed.emit(self.component_id, delta.x(), delta.y())
            event.accept()
            return
        rect = QRect(self._start_geometry)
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
            if self._operation == "move":
                self._operation = ""
                self.move_committed.emit(self.component_id)
                event.accept()
                return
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
        left, right = 0, self.overlay.width() - HANDLE_SIZE
        top, bottom = 0, self.overlay.height() - HANDLE_SIZE
        center_x = HANDLE_MARGIN + max(0, self.width() // 2 - half)
        center_y = HANDLE_MARGIN + max(0, self.height() // 2 - half)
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
        if not self.is_active or self.locked:
            return ""
        return next((name for name, rect in self._handle_rects().items() if rect.adjusted(-2, -2, 2, 2).contains(position)), "")

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """请求显示组件设计菜单。"""
        self.context_menu_requested.emit(self.component_id, event.globalPos())
        event.accept()


class SelectionBoundsOverlay(QFrame):
    """绘制多选组件外围的统一选中区域矩形。"""

    def __init__(self, owner: FormCanvas):
        super().__init__(owner)
        self.owner = owner
        self.bounds_rect = QRect()
        self.setObjectName("FormSelectionBoundsOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet("background: transparent; border: 0;")

    def update_bounds(self) -> None:
        """根据当前选中组件刷新外围矩形。"""
        if self.owner.preview_mode:
            self.bounds_rect = QRect()
            self.hide()
            self.update()
            return
        selected_items = [
            item
            for component_id, item in self.owner.items.items()
            if component_id in self.owner.selected_ids and item.isVisible()
        ]
        if not selected_items:
            self.bounds_rect = QRect()
            self.hide()
            self.update()
            return
        # 单选组件只显示自身的 8 个外侧缩放点，多选时才显示统一包围矩形。
        if len(selected_items) < 2:
            self.bounds_rect = QRect()
            self.hide()
            self.update()
            return
        bounds = selected_items[0].geometry()
        for item in selected_items[1:]:
            bounds = bounds.united(item.geometry())
        self.bounds_rect = bounds.adjusted(-4, -4, 4, 4).intersected(self.owner.rect())
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, event) -> None:
        del event
        if self.owner.preview_mode or self.bounds_rect.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor("#1473e6"), 1, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(self.bounds_rect.adjusted(0, 0, -1, -1))


class FormCanvas(QFrame):
    """承载设计期组件，处理网格、选中和工具箱拖放。"""

    component_dropped = Signal(str, int, int)
    component_placed = Signal(str, int, int, int, int)
    component_placement_cancelled = Signal()
    component_selected = Signal(str, int)
    geometry_changes_committed = Signal(object)
    selection_box_finished = Signal(object, int)
    component_event_requested = Signal(str, str)
    cut_requested = Signal()
    copy_requested = Signal()
    paste_requested = Signal()
    delete_requested = Signal()
    duplicate_requested = Signal()
    select_all_requested = Signal()
    clear_selection_requested = Signal()
    context_menu_requested = Signal(str, object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormDesignCanvas")
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("#FormDesignCanvas { background: #f0f0f0; border: 0; }")
        self.items: dict[str, DesignerItem] = {}
        self.selected_ids: set[str] = set()
        self.active_id = ""
        # 项目根目录：图片框预览用相对路径（resources/xxx.png）定位图片文件。
        self.project_root: Path | None = None
        self._interaction_source = ""
        self._interaction_mode = ""
        self._interaction_geometries: dict[str, QRect] = {}
        self._selection_origin = QPoint()
        self._selection_modifiers = 0
        self._selection_pressed = False
        self._selecting_box = False
        self._selection_band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self._selection_band.setObjectName("FormSelectionBand")
        self._selection_band.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._selection_band.setStyleSheet(
            "#FormSelectionBand { background: rgba(20, 115, 230, 35); "
            "border: 1px solid #1473e6; }"
        )
        self._selection_band.hide()
        self._pending_component_kind = ""
        self._pending_component_size = QSize()
        self._placement_origin = QPoint()
        self._placing_component = False
        self._placement_dragging = False
        self._placement_band = QRubberBand(QRubberBand.Shape.Rectangle, self)
        self._placement_band.setObjectName("FormComponentPlacementBand")
        self._placement_band.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._placement_band.setStyleSheet(
            "#FormComponentPlacementBand { background: rgba(32, 135, 76, 35); "
            "border: 1px solid #20874c; }"
        )
        self._placement_band.hide()
        self.selection_overlay = SelectionBoundsOverlay(self)
        self.selection_overlay.setGeometry(self.rect())
        self.selection_overlay.hide()
        self.preview_mode = False

    def set_components(
        self,
        components: list[WindowComponent],
        selected_ids: set[str] | list[str] | tuple[str, ...] | str = (),
        active_id: str = "",
    ) -> None:
        if isinstance(selected_ids, str):
            selected_ids = {selected_ids} if selected_ids else set()
            active_id = active_id or next(iter(selected_ids), "")
        self.selected_ids = set(selected_ids)
        self.active_id = active_id if active_id in self.selected_ids else next(iter(self.selected_ids), "")
        incoming = {item.id: item for item in components}
        for component_id in set(self.items) - set(incoming):
            removed_item = self.items.pop(component_id, None)
            if removed_item is None:
                continue
            # 覆盖层是画布同级控件，不能依赖 DesignerItem 析构自动回收。
            removed_item.overlay.deleteLater()
            removed_item.deleteLater()
        ordered_components = [
            component
            for _, component in sorted(
                enumerate(components),
                key=lambda pair: (pair[1].z_order, pair[0]),
            )
        ]
        for component in ordered_components:
            item = self.items.get(component.id)
            if item is None:
                item = DesignerItem(component, self)
                item.selected.connect(self.component_selected)
                item.interaction_started.connect(self._begin_interaction)
                item.move_previewed.connect(self._preview_group_move)
                item.move_committed.connect(self._commit_group_move)
                item.geometry_committed.connect(self._commit_single_geometry)
                item.event_requested.connect(self.component_event_requested)
                item.context_menu_requested.connect(self.context_menu_requested)
                self.items[component.id] = item
            else:
                item.update_component(component)
            item.set_selected(
                component.id in self.selected_ids,
                component.id == self.active_id,
            )
            item.set_preview_mode(self.preview_mode)
            placing = bool(self._pending_component_kind)
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, placing)
            item.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, placing)
            item.show()
            item.raise_()
            item.overlay.raise_()
        self.selection_overlay.setGeometry(self.rect())
        self.selection_overlay.update_bounds()
        self.update()

    def set_preview_mode(self, enabled: bool) -> None:
        """切换画布的真实控件预览模式。"""
        self.preview_mode = bool(enabled)
        if self.preview_mode:
            self._finish_box_selection(cancel=True)
            self.cancel_component_placement()
        for item in self.items.values():
            item.set_preview_mode(self.preview_mode)
        self.selection_overlay.setVisible(not self.preview_mode and bool(self.selected_ids))
        self.selection_overlay.update_bounds()
        self.setFocusPolicy(
            Qt.FocusPolicy.NoFocus if self.preview_mode else Qt.FocusPolicy.StrongFocus
        )
        self.update()

    @property
    def pending_component_kind(self) -> str:
        """返回当前等待一次性放置的组件类型。"""
        return self._pending_component_kind

    def begin_component_placement(self, kind: str, default_width: int, default_height: int) -> None:
        """进入一次性组件放置模式，创建完成后由画布自动退出。"""
        if self.preview_mode:
            return
        self._finish_box_selection(cancel=True)
        self._pending_component_kind = str(kind)
        self._pending_component_size = QSize(
            max(1, int(default_width)),
            max(1, int(default_height)),
        )
        self._placement_origin = QPoint()
        self._placing_component = False
        self._placement_dragging = False
        self._placement_band.hide()
        self._set_component_mouse_passthrough(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def cancel_component_placement(self, *, notify: bool = True) -> None:
        """取消尚未完成的组件放置并恢复普通选择模式。"""
        had_pending = bool(self._pending_component_kind or self._placing_component)
        self._pending_component_kind = ""
        self._pending_component_size = QSize()
        self._placement_origin = QPoint()
        self._placing_component = False
        self._placement_dragging = False
        self._placement_band.hide()
        self._set_component_mouse_passthrough(False)
        self.unsetCursor()
        if had_pending and notify:
            self.component_placement_cancelled.emit()

    def _set_component_mouse_passthrough(self, enabled: bool) -> None:
        """放置组件时让已有组件把鼠标事件交给画布。"""
        for item in self.items.values():
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enabled)
            item.overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, enabled)

    def _component_placement_rect(self, current: QPoint) -> QRect:
        """生成最终放置矩形，并逐项补足组件默认宽高。"""
        default_width = self._pending_component_size.width()
        default_height = self._pending_component_size.height()
        delta_x = current.x() - self._placement_origin.x()
        delta_y = current.y() - self._placement_origin.y()
        width = max(default_width, abs(delta_x))
        height = max(default_height, abs(delta_y))
        left = self._placement_origin.x() if delta_x >= 0 else self._placement_origin.x() - width
        top = self._placement_origin.y() if delta_y >= 0 else self._placement_origin.y() - height
        width = min(width, self.width())
        height = min(height, self.height())
        left = max(0, min(left, max(0, self.width() - width)))
        top = max(0, min(top, max(0, self.height() - height)))
        return QRect(left, top, width, height)

    def _component_drag_preview_rect(self, current: QPoint) -> QRect:
        """按鼠标当前位置生成预览矩形，不提前套用组件默认尺寸。"""
        current_x = max(0, min(current.x(), self.width()))
        current_y = max(0, min(current.y(), self.height()))
        delta_x = current_x - self._placement_origin.x()
        delta_y = current_y - self._placement_origin.y()
        left = min(self._placement_origin.x(), current_x)
        top = min(self._placement_origin.y(), current_y)
        return QRect(left, top, max(1, abs(delta_x)), max(1, abs(delta_y)))

    def _has_placement_dragged(self, current: QPoint) -> bool:
        """判断鼠标移动量是否达到组件拖动创建阈值。"""
        delta = current - self._placement_origin
        return abs(delta.x()) >= DRAG_THRESHOLD or abs(delta.y()) >= DRAG_THRESHOLD

    def set_selected(self, component_ids: set[str] | list[str] | tuple[str, ...] | str, active_id: str = "") -> None:
        if isinstance(component_ids, str):
            selected_ids = {component_ids} if component_ids else set()
            active_id = active_id or component_ids
        else:
            selected_ids = set(component_ids)
        self.selected_ids = selected_ids
        self.active_id = active_id if active_id in selected_ids else next(iter(selected_ids), "")
        for item_id, item in self.items.items():
            item.set_selected(item_id in selected_ids, item_id == self.active_id)
        self.selection_overlay.update_bounds()

    def _begin_interaction(self, component_id: str, operation: str) -> None:
        source = self.items.get(component_id)
        if source is None or source.locked:
            self._clear_interaction()
            return
        self._interaction_source = component_id
        self._interaction_mode = operation
        if operation != "move":
            self._interaction_geometries = {}
            return
        moving_ids = self.selected_ids if component_id in self.selected_ids else {component_id}
        self._interaction_geometries = {
            item_id: QRect(self.items[item_id].geometry())
            for item_id in moving_ids
            if item_id in self.items and not self.items[item_id].locked
        }

    def _preview_group_move(self, component_id: str, delta_x: int, delta_y: int) -> None:
        if component_id != self._interaction_source or self._interaction_mode != "move":
            return
        delta_x, delta_y = self._clamped_group_delta(delta_x, delta_y)
        for item_id, start_rect in self._interaction_geometries.items():
            rect = QRect(start_rect)
            rect.translate(delta_x, delta_y)
            self.items[item_id].setGeometry(rect)
        self.selection_overlay.update_bounds()

    def _commit_group_move(self, component_id: str) -> None:
        if component_id != self._interaction_source or self._interaction_mode != "move":
            return
        source_start = self._interaction_geometries.get(component_id)
        source_item = self.items.get(component_id)
        if source_start is None or source_item is None:
            self._clear_interaction()
            return
        delta_x = source_item.x() - source_start.x()
        delta_y = source_item.y() - source_start.y()
        delta_x = int(round(delta_x / GRID_SIZE) * GRID_SIZE)
        delta_y = int(round(delta_y / GRID_SIZE) * GRID_SIZE)
        delta_x, delta_y = self._clamped_group_delta(delta_x, delta_y)
        changes: dict[str, dict[str, int]] = {}
        for item_id, start_rect in self._interaction_geometries.items():
            rect = QRect(start_rect)
            rect.translate(delta_x, delta_y)
            self.items[item_id].setGeometry(rect)
            changes[item_id] = {
                "x": rect.x(),
                "y": rect.y(),
                "width": rect.width(),
                "height": rect.height(),
            }
        self.selection_overlay.update_bounds()
        self._clear_interaction()
        self.geometry_changes_committed.emit(changes)

    def _commit_single_geometry(
        self,
        component_id: str,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> None:
        self.selection_overlay.update_bounds()
        self._clear_interaction()
        self.geometry_changes_committed.emit({
            component_id: {
                "x": x,
                "y": y,
                "width": width,
                "height": height,
            },
        })

    def _clamped_group_delta(self, delta_x: int, delta_y: int) -> tuple[int, int]:
        if not self._interaction_geometries:
            return 0, 0
        minimum_x = max(-rect.x() for rect in self._interaction_geometries.values())
        maximum_x = min(
            self.width() - rect.width() - rect.x()
            for rect in self._interaction_geometries.values()
        )
        minimum_y = max(-rect.y() for rect in self._interaction_geometries.values())
        maximum_y = min(
            self.height() - rect.height() - rect.y()
            for rect in self._interaction_geometries.values()
        )
        return (
            max(minimum_x, min(int(delta_x), maximum_x)),
            max(minimum_y, min(int(delta_y), maximum_y)),
        )

    def _clear_interaction(self) -> None:
        self._interaction_source = ""
        self._interaction_mode = ""
        self._interaction_geometries = {}

    def _finish_box_selection(self, *, cancel: bool = False) -> None:
        """结束框选并清理临时选择框。"""
        if self._selection_band.isVisible():
            selection_rect = self._selection_band.geometry()
            self._selection_band.hide()
        else:
            selection_rect = QRect()
        selecting = self._selecting_box
        modifiers = self._selection_modifiers
        self._selecting_box = False
        self._selection_origin = QPoint()
        self._selection_modifiers = 0
        self._selection_pressed = False
        if selecting and not cancel and not selection_rect.isEmpty():
            self.selection_box_finished.emit(selection_rect, modifiers)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.selection_overlay.setGeometry(self.rect())
        self.selection_overlay.update_bounds()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.preview_mode:
            return
        painter = QPainter(self)
        painter.setPen(QColor("#d4d4d4"))
        for x in range(GRID_SIZE, self.width(), GRID_SIZE):
            for y in range(GRID_SIZE, self.height(), GRID_SIZE):
                painter.drawPoint(x, y)
        # 右下角画三条斜线，提示窗体外框可以拖动缩放。
        if self.width() > 24 and self.height() > 24:
            painter.setPen(QColor("#9AA5B1"))
            right, bottom = self.width() - 5, self.height() - 5
            for step in (0, 4, 8):
                painter.drawLine(right - 10 + step, bottom, right, bottom - 10 + step)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.preview_mode:
            return super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            if self._pending_component_kind:
                self._placement_origin = event.position().toPoint()
                self._placing_component = True
                self._placement_dragging = False
                self._placement_band.hide()
                event.accept()
                return
            self._selection_origin = event.position().toPoint()
            self._selection_modifiers = int(event.modifiers().value)
            self._selection_pressed = True
            self._selecting_box = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.preview_mode or not (event.buttons() & Qt.MouseButton.LeftButton):
            return super().mouseMoveEvent(event)
        if self._placing_component:
            current = event.position().toPoint()
            if not self._placement_dragging:
                if not self._has_placement_dragged(current):
                    event.accept()
                    return
                self._placement_dragging = True
            self._placement_band.setGeometry(
                self._component_drag_preview_rect(current)
            )
            self._placement_band.show()
            self._placement_band.raise_()
            event.accept()
            return
        if not self._selection_pressed:
            return super().mouseMoveEvent(event)
        current = event.position().toPoint()
        selection_rect = QRect(self._selection_origin, current).normalized()
        if not self._selecting_box and selection_rect.width() < 4 and selection_rect.height() < 4:
            return
        self._selecting_box = True
        self._selection_band.setGeometry(selection_rect)
        self._selection_band.show()
        self._selection_band.raise_()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self._placing_component:
                kind = self._pending_component_kind
                release_point = event.position().toPoint()
                dragged = self._placement_dragging or self._has_placement_dragged(release_point)
                target_point = release_point if dragged else self._placement_origin
                rect = self._component_placement_rect(target_point)
                self.cancel_component_placement(notify=False)
                self.component_placed.emit(
                    kind,
                    rect.x(),
                    rect.y(),
                    rect.width(),
                    rect.height(),
                )
                event.accept()
                return
            if self._selecting_box:
                self._finish_box_selection()
            else:
                modifiers = self._selection_modifiers
                self._selection_origin = QPoint()
                self._selection_modifiers = 0
                self._selection_pressed = False
                if not modifiers & int(Qt.KeyboardModifier.ControlModifier.value):
                    self.component_selected.emit("", modifiers)
            event.accept()
            return
        super().mouseReleaseEvent(event)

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
        if self.preview_mode:
            return super().keyPressEvent(event)
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_requested.emit()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Cut):
            self.cut_requested.emit()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_requested.emit()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_requested.emit()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all_requested.emit()
            event.accept()
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_D:
            self.duplicate_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            if self._pending_component_kind:
                self.cancel_component_placement()
                event.accept()
                return
            self.clear_selection_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """在画布空白处显示窗体设计菜单。"""
        if not self.preview_mode:
            self.context_menu_requested.emit("", event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)


class FrameResizeGrip(QWidget):
    """窗体边框上的透明缩放热区，只负责把拖动转交给窗体外框。"""

    def __init__(self, owner: FormWindowFrame, operation: str):
        super().__init__(owner)
        self.owner = owner
        self.operation = operation
        self.setCursor(RESIZE_CURSOR_BY_HANDLE[operation])
        self.setToolTip("拖动调整窗体大小")
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.owner.begin_frame_resize(self.operation, event)
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self.owner.resize_in_progress:
            return super().mouseMoveEvent(event)
        self.owner.drag_frame_resize(event)
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        self.owner.finish_frame_resize(event)
        event.accept()


class FormWindowFrame(QFrame):
    """绘制与画布组件风格一致的 Windows/DUI 窗体外框。"""

    form_selected = Signal()
    form_resize_preview = Signal(int, int)
    form_size_committed = Signal(int, int)
    context_menu_requested = Signal(object)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormWindowFrame")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("#FormWindowFrame { background: transparent; border: 0; }")
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.form_title = ""
        self.form_properties: dict[str, object] = {}
        self.preview_mode = False
        self.canvas = FormCanvas(self)
        self._form_width = 0
        self._form_height = 0
        self._preview_size: tuple[int, int] | None = None
        self._resize_operation = ""
        self._resize_press_global = QPoint()
        self._resize_start_width = 0
        self._resize_start_height = 0
        self._resize_grips: dict[str, FrameResizeGrip] = {}
        for operation in RESIZE_CURSOR_BY_HANDLE:
            self._resize_grips[operation] = FrameResizeGrip(self, operation)

    @property
    def resize_in_progress(self) -> bool:
        return bool(self._resize_operation)

    @property
    def resize_operation(self) -> str:
        return self._resize_operation

    def set_form(self, form: WindowForm) -> None:
        """同步窗体标题、系统按钮、客户区尺寸和画布位置。"""
        self.form_title = form.title
        self.form_properties = dict(form.properties)
        self._form_width = int(form.width)
        self._form_height = int(form.height)
        self._preview_size = None
        outer_width = form.width + FORM_FRAME_BORDER * 2
        outer_height = form.height + FORM_TITLE_BAR_HEIGHT + FORM_FRAME_BORDER * 2
        self.setFixedSize(outer_width, outer_height)
        self._apply_canvas_geometry(form.width, form.height)
        self._layout_resize_grips()
        self.update()

    def _apply_canvas_geometry(self, width: int, height: int) -> None:
        self.canvas.setGeometry(
            FORM_FRAME_BORDER,
            FORM_FRAME_BORDER + FORM_TITLE_BAR_HEIGHT,
            width,
            height,
        )

    def apply_preview_size(self, width: int, height: int) -> None:
        """拖动缩放时只改外框和画布，不写文档；松手后由设计页提交。"""
        self._preview_size = (int(width), int(height))
        self.setFixedSize(
            int(width) + FORM_FRAME_BORDER * 2,
            int(height) + FORM_TITLE_BAR_HEIGHT + FORM_FRAME_BORDER * 2,
        )
        self._apply_canvas_geometry(int(width), int(height))
        self._layout_resize_grips()
        self.canvas.update()
        self.update()

    def _layout_resize_grips(self) -> None:
        width, height = self.width(), self.height()
        edge, corner = FRAME_RESIZE_EDGE, FRAME_RESIZE_CORNER
        rects = {
            "lt": QRect(0, 0, corner, corner),
            "t": QRect(corner, 0, max(0, width - corner * 2), edge),
            "rt": QRect(width - corner, 0, corner, corner),
            "l": QRect(0, corner, edge, max(0, height - corner * 2)),
            "r": QRect(width - edge, corner, edge, max(0, height - corner * 2)),
            "lb": QRect(0, height - corner, corner, corner),
            "b": QRect(corner, height - edge, max(0, width - corner * 2), edge),
            "rb": QRect(width - corner, height - corner, corner, corner),
        }
        for operation, grip in self._resize_grips.items():
            grip.setGeometry(rects[operation])
            if not self.preview_mode:
                grip.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout_resize_grips()

    @staticmethod
    def resized_form_size(
        operation: str,
        start_width: int,
        start_height: int,
        delta_x: int,
        delta_y: int,
    ) -> tuple[int, int]:
        """按拖动方向换算新的窗体客户区尺寸，并限制在允许范围内。"""
        width, height = int(start_width), int(start_height)
        if "l" in operation:
            width = start_width - delta_x
        elif "r" in operation:
            width = start_width + delta_x
        if "t" in operation:
            height = start_height - delta_y
        elif "b" in operation:
            height = start_height + delta_y
        return (
            max(WindowForm.MIN_WIDTH, min(10000, int(width))),
            max(WindowForm.MIN_HEIGHT, min(10000, int(height))),
        )

    def begin_frame_resize(self, operation: str, event: QMouseEvent) -> None:
        if self.preview_mode:
            return
        self._resize_operation = operation
        self._resize_press_global = event.globalPosition().toPoint()
        width, height = self._preview_size or (self._form_width, self._form_height)
        self._resize_start_width = width
        self._resize_start_height = height
        self.form_selected.emit()

    def drag_frame_resize(self, event: QMouseEvent) -> None:
        if not self._resize_operation:
            return
        delta = event.globalPosition().toPoint() - self._resize_press_global
        size = self.resized_form_size(
            self._resize_operation,
            self._resize_start_width,
            self._resize_start_height,
            delta.x(),
            delta.y(),
        )
        if size == self._preview_size:
            return
        self._preview_size = size
        self.form_resize_preview.emit(*size)

    def finish_frame_resize(self, event: QMouseEvent) -> None:
        del event
        if not self._resize_operation:
            return
        self._resize_operation = ""
        size = self._preview_size
        if size is None or size == (self._form_width, self._form_height):
            return
        self.form_size_committed.emit(*size)

    def set_preview_mode(self, enabled: bool) -> None:
        self.preview_mode = bool(enabled)
        self.canvas.set_preview_mode(enabled)
        for grip in self._resize_grips.values():
            grip.setVisible(not self.preview_mode)
            if not self.preview_mode:
                grip.raise_()
        self.update()


    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(self.rect(), QColor("#707070"))
        title_rect = QRect(
            FORM_FRAME_BORDER,
            FORM_FRAME_BORDER,
            self.width() - FORM_FRAME_BORDER * 2,
            FORM_TITLE_BAR_HEIGHT,
        )
        painter.fillRect(title_rect, QColor("#0078d7"))
        self._paint_window_icon(painter, title_rect)
        buttons_left = self._paint_caption_buttons(painter, title_rect)
        text_rect = QRect(
            title_rect.left() + 36,
            title_rect.top(),
            max(0, buttons_left - title_rect.left() - 44),
            title_rect.height(),
        )
        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QColor("#ffffff"))
        elided = QFontMetrics(painter.font()).elidedText(
            self.form_title,
            Qt.TextElideMode.ElideRight,
            text_rect.width(),
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

    def _paint_window_icon(self, painter: QPainter, title_rect: QRect) -> None:
        icon_rect = QRect(title_rect.left() + 10, title_rect.top() + 8, 16, 16)
        painter.fillRect(icon_rect, QColor("#ffffff"))
        painter.fillRect(icon_rect.adjusted(3, 3, -3, -3), QColor("#0078d7"))
        painter.setPen(QPen(QColor("#ffffff"), 1))
        painter.drawLine(icon_rect.left() + 4, icon_rect.top() + 8, icon_rect.right() - 4, icon_rect.top() + 8)

    def _paint_caption_buttons(self, painter: QPainter, title_rect: QRect) -> int:
        right = title_rect.right() + 1
        for kind in reversed(self.caption_button_kinds()):
            button_rect = QRect(
                right - FORM_CAPTION_BUTTON_WIDTH,
                title_rect.top(),
                FORM_CAPTION_BUTTON_WIDTH,
                title_rect.height(),
            )
            self._paint_caption_button(painter, button_rect, kind)
            right = button_rect.left()
        return right

    def caption_button_kinds(self) -> tuple[str, ...]:
        """返回标题栏从左到右显示的系统按钮。"""
        kinds: list[str] = []
        if bool(self.form_properties.get("minimize_button", True)):
            kinds.append("minimize")
        if bool(self.form_properties.get("maximize_button", True)):
            kinds.append("maximize")
        kinds.append("close")
        return tuple(kinds)

    @staticmethod
    def _paint_caption_button(painter: QPainter, rect: QRect, kind: str) -> None:
        painter.setPen(QPen(QColor("#ffffff"), 1))
        center = rect.center()
        if kind == "minimize":
            painter.drawLine(center.x() - 5, center.y() + 4, center.x() + 5, center.y() + 4)
        elif kind == "maximize":
            painter.drawRect(QRect(center.x() - 5, center.y() - 5, 10, 10))
        else:
            painter.drawLine(center.x() - 5, center.y() - 5, center.x() + 5, center.y() + 5)
            painter.drawLine(center.x() + 5, center.y() - 5, center.x() - 5, center.y() + 5)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            not self.preview_mode
            and event.button() == Qt.MouseButton.LeftButton
            and event.position().y() <= FORM_FRAME_BORDER + FORM_TITLE_BAR_HEIGHT
        ):
            self.form_selected.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """标题栏和窗体边框共用设计器右键菜单。"""
        if not self.preview_mode:
            self.context_menu_requested.emit(event.globalPos())
            event.accept()
            return
        super().contextMenuEvent(event)


class FormDesignerPage(QWidget):
    """组合工具箱和画布的 DUI 窗体设计页。"""

    document_changed = Signal()
    selection_changed = Signal(str, str)
    history_requested = Signal(bool)
    event_handler_requested = Signal(str, str, str)
    support_library_requested = Signal(str)
    support_library_detail_requested = Signal(str, str, object)
    code_page_requested = Signal(str)
    previous_location_requested = Signal()

    def __init__(self, document: ProjectDocument, form_id: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.document = document
        self.form_id = form_id
        self.editor = FormEditor(document, form_id)
        self.selected_component_ids: list[str] = []
        self.active_component_id = ""
        self.selection_anchor_id = ""
        self.preview_mode = False
        self.toolbox = ComponentToolbox()
        self.toolbox_panel = self._toolbox_panel()
        self.window_frame = FormWindowFrame()
        self.canvas = self.window_frame.canvas
        self.window_frame.form_selected.connect(lambda: self.select_component(""))
        self.window_frame.form_resize_preview.connect(self._preview_form_size)
        self.window_frame.form_size_committed.connect(self._commit_form_size)
        self.window_frame.context_menu_requested.connect(
            lambda position: self.show_context_menu("", position)
        )
        self.canvas.component_dropped.connect(self._add_component)
        self.canvas.component_placed.connect(self._add_component_rect)
        self.canvas.component_placement_cancelled.connect(self._clear_toolbox_component)
        self.toolbox.itemClicked.connect(self._select_toolbox_component)
        self.canvas.component_selected.connect(self.select_component)
        self.canvas.component_event_requested.connect(
            lambda component_id, event_name: self.event_handler_requested.emit(
                self.form_id,
                component_id,
                event_name,
            )
        )
        self.canvas.geometry_changes_committed.connect(self._commit_geometries)
        self.canvas.selection_box_finished.connect(self._select_box)
        self.canvas.cut_requested.connect(self.cut_selected)
        self.canvas.copy_requested.connect(self.copy_selected)
        self.canvas.paste_requested.connect(self.paste_components)
        self.canvas.delete_requested.connect(self.delete_selected)
        self.canvas.duplicate_requested.connect(self.duplicate_selected)
        self.canvas.select_all_requested.connect(self.select_all_components)
        self.canvas.clear_selection_requested.connect(self.clear_selection)
        self.canvas.context_menu_requested.connect(self.show_context_menu)
        self.design_toolbar = self._create_design_toolbar()
        QApplication.clipboard().dataChanged.connect(self._update_action_states)
        self.designer_canvas = QWidget()
        self.designer_canvas.setObjectName("FormDesignerCanvas")
        self.window_frame.setParent(self.designer_canvas)
        self.window_frame.show()
        self.designer_scroll_area = QScrollArea()
        self.designer_scroll_area.setObjectName("FormDesignerScrollArea")
        self.designer_scroll_area.setWidgetResizable(False)
        self.designer_scroll_area.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.designer_scroll_area.setWidget(self.designer_canvas)
        self.designer_scroll_area.viewport().installEventFilter(self)
        self.designer_scroll_area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.toolbox_panel)
        self.splitter.addWidget(self.designer_scroll_area)
        self.splitter.setCollapsible(0, False)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([180, 840])
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.design_toolbar)
        layout.addWidget(self.splitter)
        self.canvas.project_root = self._project_root
        self.refresh_from_document()

    @property
    def _project_root(self) -> Path | None:
        """已保存项目的根目录；未保存的新项目没有根目录，图片相对路径无法解析。"""
        return self.document.path.parent if self.document.path else None

    @property
    def page_name(self) -> str:
        return f"{self.editor.form.name} [设计]"

    @property
    def selected_component_id(self) -> str:
        """兼容单选调用方，返回多选中的当前主组件。"""
        return self.active_component_id

    @selected_component_id.setter
    def selected_component_id(self, component_id: str) -> None:
        self.active_component_id = component_id
        self.selected_component_ids = [component_id] if component_id else []
        self.selection_anchor_id = component_id

    def _create_design_toolbar(self) -> QToolBar:
        """创建窗体设计常用命令工具栏。"""
        toolbar = QToolBar("窗体设计工具栏", self)
        toolbar.setObjectName("FormDesignerToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(16, 16))
        toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        icons = SolutionIcons()
        self.design_actions: dict[str, QAction] = {}

        def add_action(
            key: str,
            text: str,
            callback,
            tooltip: str,
            icon_name: str = "",
        ) -> None:
            action = QAction(text, self)
            if icon_name:
                action.setIcon(icons.icon(icon_name))
            action.setToolTip(tooltip)
            action.triggered.connect(lambda _checked=False, handler=callback: handler())
            toolbar.addAction(action)
            self.design_actions[key] = action

        add_action("select_all", "全选", self.select_all_components, "选择全部组件（Ctrl+A）", "select_all")
        add_action("clear", "清除", self.clear_selection, "清除当前选择（Esc）", "clear")
        toolbar.addSeparator()
        add_action("cut", "剪切", self.cut_selected, "剪切选中组件（Ctrl+X）", "cut")
        add_action("copy", "复制", self.copy_selected, "复制选中组件（Ctrl+C）", "copy")
        add_action("paste", "粘贴", self.paste_components, "粘贴组件（Ctrl+V）", "paste")
        add_action("duplicate", "副本", self.duplicate_selected, "创建选中组件副本（Ctrl+D）", "component")
        add_action("delete", "删除", self.delete_selected, "删除选中组件（Delete）", "clean")
        add_action(
            "load_support_library",
            "加载支持库",
            self.load_selected_component_support_library,
            "将当前组件所属支持库加入项目并加载",
            "support_library",
        )
        toolbar.addSeparator()
        for key, text, tooltip in (
            ("align_left", "左对齐", "按选区左边界对齐"),
            ("align_hcenter", "水平居中", "按选区水平中心对齐"),
            ("align_right", "右对齐", "按选区右边界对齐"),
            ("align_top", "顶对齐", "按选区顶部对齐"),
            ("align_vcenter", "垂直居中", "按选区垂直中心对齐"),
            ("align_bottom", "底对齐", "按选区底部对齐"),
        ):
            mode = key.removeprefix("align_")
            add_action(
                key,
                text,
                lambda selected_mode=mode: self.align_selected(selected_mode),
                tooltip,
                key,
            )
        toolbar.addSeparator()
        add_action("same_width", "等宽", lambda: self.match_selected_size("width"), "使用主组件宽度", "same_width")
        add_action("same_height", "等高", lambda: self.match_selected_size("height"), "使用主组件高度", "same_height")
        add_action("space_horizontal", "横向等距", lambda: self.distribute_selected("horizontal"), "水平间距相等", "space_horizontal")
        add_action("space_vertical", "纵向等距", lambda: self.distribute_selected("vertical"), "垂直间距相等", "space_vertical")
        toolbar.addSeparator()
        add_action("bring_front", "置顶", lambda: self.reorder_selected(True), "把选中组件移到最上层", "bring_front")
        add_action("send_back", "置底", lambda: self.reorder_selected(False), "把选中组件移到最下层", "send_back")
        return toolbar

    def _toolbox_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("FormToolboxPanel")
        panel.setMinimumWidth(156)
        panel.setMaximumWidth(230)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        title = QLabel("基础组件")
        title.setObjectName("PropertyTitle")
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        header_row.addWidget(title)
        header_row.addStretch(1)
        self.preview_button = QToolButton()
        self.preview_button.setText("预览")
        self.preview_button.setCheckable(True)
        self.preview_button.setToolTip("切换真实控件预览；预览模式下可直接操作组件")
        self.preview_button.toggled.connect(self.set_preview_mode)
        header_row.addWidget(self.preview_button)
        display_row = QHBoxLayout()
        display_row.setContentsMargins(0, 0, 0, 0)
        display_row.setSpacing(2)
        display_label = QLabel("显示")
        display_label.setObjectName("MutedLabel")
        display_row.addWidget(display_label)
        display_row.addStretch(1)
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
            display_row.addWidget(button)
        hint = QLabel("单击组件后，在窗体中单击或拖动创建")
        hint.setObjectName("PanelHint")
        layout.addLayout(header_row)
        layout.addLayout(display_row)
        layout.addWidget(hint)
        layout.addWidget(self.toolbox, 1)
        return panel

    def refresh_from_document(self) -> None:
        form = self.editor.form
        # 另存为/打开项目会改变根目录，图片框的相对路径要跟着重新解析。
        self.canvas.project_root = self._project_root
        self.window_frame.set_form(form)
        component_ids = {item.id for item in form.components}
        self.selected_component_ids = [
            item for item in self.selected_component_ids if item in component_ids
        ]
        if self.active_component_id not in component_ids:
            self.active_component_id = self.selected_component_ids[-1] if self.selected_component_ids else ""
        if self.selection_anchor_id not in component_ids:
            self.selection_anchor_id = self.active_component_id
        self.canvas.set_components(
            form.components,
            set(self.selected_component_ids),
            self.active_component_id,
        )
        self.canvas.set_preview_mode(self.preview_mode)
        self.sync_canvas_host()
        self._update_action_states()

    def reload_components(self) -> None:
        """支持库重新扫描后刷新当前设计页工具箱。"""
        self.toolbox.reload_components()
        self.refresh_from_document()

    def load_selected_component_support_library(self) -> None:
        """请求把当前组件所属支持库加入项目并启用。"""
        component = self.editor.form.find_component(self.active_component_id)
        if component is None:
            return
        definition = COMPONENT_DEFINITION_BY_KEY.get(component.kind)
        if definition is not None and definition.module_id:
            self.support_library_requested.emit(definition.module_id)

    def show_selected_component_definition(self) -> None:
        """在支持库详情页打开当前组件的头文件接口定义。"""
        component = self.editor.form.find_component(self.active_component_id)
        definition = (
            COMPONENT_DEFINITION_BY_KEY.get(component.kind)
            if component is not None
            else None
        )
        if definition is not None and definition.module_id:
            self.support_library_detail_requested.emit(
                definition.module_id,
                "component",
                definition.key,
            )

    def open_menu_editor(self) -> None:
        """编辑窗体菜单树，并通过窗体属性事务保存。"""
        if self.preview_mode:
            return
        dialog = FormMenuEditorDialog(
            self.editor.form.properties.get("menu_items", []),
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        properties = dict(self.editor.form.properties)
        properties["menu_items"] = dialog.menu_items()
        if self.editor.update_form(properties=properties):
            self._changed()

    def open_form_assembly(self) -> None:
        """打开当前窗体默认事件所属程序集。"""
        assembly = next(iter(self.document.program.assemblies), None)
        if assembly is not None:
            self.code_page_requested.emit(assembly.id)

    def set_selected_locked(self, locked: bool) -> None:
        """锁定或解除锁定当前选中的组件。"""
        if self.preview_mode or not self.selected_component_ids:
            return
        if self.editor.set_components_locked(self.selected_component_ids, locked):
            self._changed()

    def build_context_menu(self) -> QMenu:
        """构建设计器完整右键菜单，状态与当前选择保持同步。"""
        self._update_action_states()
        # 菜单按次创建且不挂到页面对象，关闭后即可释放，避免快捷键动作不断累积。
        menu = QMenu()
        menu.setToolTipsVisible(True)
        icons = SolutionIcons()
        selected = self._selected_components()
        count = len(selected)
        available = not self.preview_mode
        any_locked = any(item.locked for item in selected)
        any_unlocked = any(not item.locked for item in selected)
        editable_count = sum(not item.locked for item in selected)

        def action(
            text: str,
            callback,
            *,
            icon: str = "",
            shortcut: str = "",
            enabled: bool = True,
            checkable: bool = False,
            checked: bool = False,
        ) -> QAction:
            item = QAction(text, menu)
            if icon:
                item.setIcon(icons.icon(icon))
            menu.addAction(item)
            item.setEnabled(enabled)
            item.setCheckable(checkable)
            item.setChecked(checked)
            if shortcut:
                item.setShortcut(QKeySequence(shortcut))
                item.setShortcutVisibleInContextMenu(True)
            item.triggered.connect(lambda _checked=False, handler=callback: handler())
            return item

        component = self.editor.form.find_component(self.active_component_id)
        definition = (
            COMPONENT_DEFINITION_BY_KEY.get(component.kind)
            if component is not None
            else None
        )
        action(
            "查看数据类型定义",
            self.show_selected_component_definition,
            icon="type_definition",
            enabled=bool(definition and definition.module_id),
        )
        menu.addSeparator()
        action("撤销", lambda: self.history_requested.emit(False), icon="undo", shortcut="Ctrl+Z", enabled=self.document.history.can_undo)
        action("重做", lambda: self.history_requested.emit(True), icon="redo", shortcut="Ctrl+Y", enabled=self.document.history.can_redo)
        action("删除", self.delete_selected, icon="clean", shortcut="Del", enabled=available and count > 0 and not any_locked)
        action("复制", self.copy_selected, icon="copy", shortcut="Ctrl+C", enabled=available and count > 0)
        action("剪切", self.cut_selected, icon="cut", shortcut="Ctrl+X", enabled=available and count > 0 and not any_locked)
        action("粘贴", self.paste_components, icon="paste", shortcut="Ctrl+V", enabled=available and bool(self._clipboard_payloads()))

        menu.addSeparator()
        position_menu = menu.addMenu(icons.icon("component"), "位置及尺寸")

        def submenu_action(text: str, callback, icon: str, enabled: bool) -> None:
            item = position_menu.addAction(icons.icon(icon), text)
            item.setEnabled(enabled)
            item.triggered.connect(lambda _checked=False, handler=callback: handler())

        for key, text in (
            ("left", "左对齐"), ("hcenter", "水平居中"), ("right", "右对齐"),
            ("top", "顶对齐"), ("vcenter", "垂直居中"), ("bottom", "底对齐"),
        ):
            submenu_action(
                text,
                lambda mode=key: self.align_selected(mode),
                f"align_{key}",
                available and editable_count >= 2 and not any_locked,
            )
        position_menu.addSeparator()
        submenu_action("等宽", lambda: self.match_selected_size("width"), "same_width", available and editable_count >= 2 and not any_locked)
        submenu_action("等高", lambda: self.match_selected_size("height"), "same_height", available and editable_count >= 2 and not any_locked)
        submenu_action("横向等距", lambda: self.distribute_selected("horizontal"), "space_horizontal", available and editable_count >= 3 and not any_locked)
        submenu_action("纵向等距", lambda: self.distribute_selected("vertical"), "space_vertical", available and editable_count >= 3 and not any_locked)

        action(
            "置于顶层",
            lambda: self.reorder_selected(True),
            icon="bring_front",
            shortcut="Ctrl+T",
            enabled=available and count > 0 and not any_locked,
        )
        action(
            "置于底层",
            lambda: self.reorder_selected(False),
            icon="send_back",
            enabled=available and count > 0 and not any_locked,
        )
        menu.addSeparator()
        action("锁定", lambda: self.set_selected_locked(True), icon="lock", enabled=available and any_unlocked)
        action("解除锁定", lambda: self.set_selected_locked(False), icon="unlock", enabled=available and any_locked)
        menu.addSeparator()
        action("菜单编辑器", self.open_menu_editor, icon="menu_editor", shortcut="Ctrl+E", enabled=available)
        action("预览", lambda: self.set_preview_mode(not self.preview_mode), icon="preview", shortcut="Ctrl+Enter", checkable=True, checked=self.preview_mode)
        action("跳回先前位置", self.previous_location_requested.emit, icon="locate", shortcut="Ctrl+J")
        action("到对应窗口程序集", self.open_form_assembly, icon="assembly", shortcut="Ctrl+U", enabled=bool(self.document.program.assemblies))
        return menu

    def show_context_menu(self, component_id: str, global_position: object) -> None:
        """选择右键目标并显示菜单。"""
        if self.preview_mode:
            return
        if component_id:
            if component_id not in self.selected_component_ids:
                self.select_component(component_id)
        else:
            self.select_component("")
        if isinstance(global_position, QPoint):
            self.build_context_menu().exec(global_position)

    def set_preview_mode(self, enabled: bool) -> None:
        """在设计模式和真实控件预览模式之间切换。"""
        self.preview_mode = bool(enabled)
        if self.preview_mode:
            self.canvas.cancel_component_placement(notify=False)
            self._clear_toolbox_component()
        self.window_frame.set_preview_mode(self.preview_mode)
        self.toolbox.setEnabled(not self.preview_mode)
        self.design_toolbar.setEnabled(not self.preview_mode)
        if self.preview_button.isChecked() != self.preview_mode:
            self.preview_button.setChecked(self.preview_mode)
        self._update_action_states()

    def select_component(self, component_id: str, modifiers: int = 0) -> None:
        """按普通、Ctrl 切换和 Shift 范围规则更新组件选择。"""
        if self.preview_mode:
            return
        form = self.editor.form
        ordered_ids = [item.id for item in form.components]
        if component_id not in ordered_ids:
            self._set_selection([], anchor="")
            return
        control = bool(modifiers & int(Qt.KeyboardModifier.ControlModifier.value))
        shift = bool(modifiers & int(Qt.KeyboardModifier.ShiftModifier.value))
        if shift and self.selection_anchor_id in ordered_ids:
            anchor_index = ordered_ids.index(self.selection_anchor_id)
            current_index = ordered_ids.index(component_id)
            first, last = sorted((anchor_index, current_index))
            range_ids = ordered_ids[first:last + 1]
            selected = list(self.selected_component_ids) if control else []
            selected.extend(item for item in range_ids if item not in selected)
            self._set_selection(selected, component_id)
            return
        if control:
            selected = list(self.selected_component_ids)
            if component_id in selected:
                selected.remove(component_id)
                active_id = selected[-1] if selected else ""
                anchor_id = active_id
            else:
                selected.append(component_id)
                active_id = component_id
                anchor_id = component_id
            self._set_selection(selected, active_id, anchor=anchor_id)
            return
        if component_id in self.selected_component_ids and len(self.selected_component_ids) > 1:
            self._set_selection(list(self.selected_component_ids), component_id)
            return
        self._set_selection([component_id], component_id, anchor=component_id)

    def _select_box(self, selection_rect: object, modifiers: int = 0) -> None:
        """按画布坐标框选与选择框相交的组件。"""
        if self.preview_mode or not isinstance(selection_rect, QRect):
            return
        selected_ids = [
            component_id
            for component_id, item in self.canvas.items.items()
            if selection_rect.intersects(item.geometry())
        ]
        control = bool(modifiers & int(Qt.KeyboardModifier.ControlModifier.value))
        if control:
            selected_set = set(self.selected_component_ids)
            for component_id in selected_ids:
                if component_id in selected_set:
                    selected_set.remove(component_id)
                else:
                    selected_set.add(component_id)
            selected_ids = [
                component.id
                for component in self.editor.form.components
                if component.id in selected_set
            ]
        active_id = selected_ids[-1] if selected_ids else ""
        self._set_selection(selected_ids, active_id, anchor=active_id)

    def select_all_components(self) -> None:
        if self.preview_mode:
            return
        component_ids = [item.id for item in self.editor.form.components]
        active_id = self.active_component_id if self.active_component_id in component_ids else (
            component_ids[-1] if component_ids else ""
        )
        self._set_selection(component_ids, active_id, anchor=active_id)

    def clear_selection(self) -> None:
        if self.preview_mode:
            return
        self._set_selection([], anchor="")

    def _set_selection(
        self,
        component_ids: list[str] | tuple[str, ...],
        active_id: str = "",
        *,
        anchor: str | None = None,
    ) -> None:
        valid_ids = {item.id for item in self.editor.form.components}
        selected = [
            item for item in dict.fromkeys(component_ids)
            if item in valid_ids
        ]
        self.selected_component_ids = selected
        self.active_component_id = active_id if active_id in selected else (
            selected[-1] if selected else ""
        )
        if anchor is not None:
            self.selection_anchor_id = anchor if anchor in valid_ids else ""
        elif self.selection_anchor_id not in valid_ids:
            self.selection_anchor_id = self.active_component_id
        self.canvas.set_selected(set(selected), self.active_component_id)
        self._update_action_states()
        self._emit_selection()

    def delete_selected(self) -> None:
        if (
            self.preview_mode
            or not self.selected_component_ids
            or any(item.locked for item in self._selected_components())
        ):
            return
        if self.editor.remove_components(self.selected_component_ids):
            self.selected_component_ids = []
            self.active_component_id = ""
            self.selection_anchor_id = ""
            self._changed()

    def duplicate_selected(self) -> None:
        if self.preview_mode or not self.selected_component_ids:
            return
        history_start = len(self.document.history.past)
        duplicated_ids = self.editor.duplicate_components(self.selected_component_ids)
        if duplicated_ids:
            self.selected_component_ids = duplicated_ids
            self.active_component_id = duplicated_ids[-1]
            self.selection_anchor_id = duplicated_ids[0]
            self._changed()
            self._request_component_support_libraries(duplicated_ids)
            self.document.coalesce_history_from(history_start, "复制窗体组件并加载支持库")

    def copy_selected(self) -> bool:
        if self.preview_mode or not self.selected_component_ids:
            return False
        selected_ids = set(self.selected_component_ids)
        components = [
            item.to_dict()
            for item in self.editor.form.components
            if item.id in selected_ids
        ]
        if not components:
            return False
        payload = json.dumps(
            {"version": 1, "components": components},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        mime = QMimeData()
        mime.setData(COMPONENT_CLIPBOARD_MIME, QByteArray(payload))
        mime.setText(f"SuLang 窗体组件（{len(components)}）")
        QApplication.clipboard().setMimeData(mime)
        self._update_action_states()
        return True

    def cut_selected(self) -> None:
        if any(item.locked for item in self._selected_components()):
            return
        if self.copy_selected():
            self.delete_selected()

    def paste_components(self) -> None:
        if self.preview_mode:
            return
        payloads = self._clipboard_payloads()
        if not payloads:
            return
        history_start = len(self.document.history.past)
        try:
            pasted_ids = self.editor.paste_components(payloads)
        except (KeyError, TypeError, ValueError):
            return
        if pasted_ids:
            self.selected_component_ids = pasted_ids
            self.active_component_id = pasted_ids[-1]
            self.selection_anchor_id = pasted_ids[0]
            self._changed()
            self._request_component_support_libraries(pasted_ids)
            self.document.coalesce_history_from(history_start, "粘贴窗体组件并加载支持库")

    def clipboard_action(self, action: str) -> None:
        """供主窗口的剪切、复制和粘贴命令统一调用。"""
        handlers = {
            "cut": self.cut_selected,
            "copy": self.copy_selected,
            "paste": self.paste_components,
        }
        handler = handlers.get(action)
        if handler is not None:
            handler()

    @staticmethod
    def _clipboard_payloads() -> list[dict[str, object]]:
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(COMPONENT_CLIPBOARD_MIME):
            return []
        try:
            payload = json.loads(
                bytes(mime.data(COMPONENT_CLIPBOARD_MIME)).decode("utf-8")
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            return []
        components = payload.get("components") if isinstance(payload, dict) else None
        if not isinstance(components, list) or not all(isinstance(item, dict) for item in components):
            return []
        return [dict(item) for item in components]

    def align_selected(self, mode: str) -> None:
        components = self._selected_components()
        if self.preview_mode or len(components) < 2 or any(item.locked for item in components):
            return
        left = min(item.x for item in components)
        top = min(item.y for item in components)
        right = max(item.x + item.width for item in components)
        bottom = max(item.y + item.height for item in components)
        center_x = (left + right) / 2
        center_y = (top + bottom) / 2
        changes: dict[str, dict[str, int]] = {}
        for component in components:
            if mode == "left":
                values = {"x": left}
            elif mode == "hcenter":
                values = {"x": round(center_x - component.width / 2)}
            elif mode == "right":
                values = {"x": right - component.width}
            elif mode == "top":
                values = {"y": top}
            elif mode == "vcenter":
                values = {"y": round(center_y - component.height / 2)}
            elif mode == "bottom":
                values = {"y": bottom - component.height}
            else:
                raise ValueError(f"不支持的对齐方式：{mode}")
            changes[component.id] = values
        self._commit_geometry_changes(changes)

    def match_selected_size(self, dimension: str) -> None:
        components = self._selected_components()
        active = self.editor.form.find_component(self.active_component_id)
        if (
            self.preview_mode
            or len(components) < 2
            or active is None
            or any(item.locked for item in components)
        ):
            return
        if dimension not in {"width", "height"}:
            raise ValueError(f"不支持的尺寸字段：{dimension}")
        value = getattr(active, dimension)
        self._commit_geometry_changes({
            component.id: {dimension: value}
            for component in components
        })

    def distribute_selected(self, orientation: str) -> None:
        components = self._selected_components()
        if self.preview_mode or len(components) < 3 or any(item.locked for item in components):
            return
        if orientation == "horizontal":
            ordered = sorted(components, key=lambda item: (item.x, item.z_order))
            start = ordered[0].x
            finish = ordered[-1].x + ordered[-1].width
            gap = (finish - start - sum(item.width for item in ordered)) / (len(ordered) - 1)
            cursor = float(start)
            changes: dict[str, dict[str, int]] = {}
            for component in ordered:
                changes[component.id] = {"x": round(cursor)}
                cursor += component.width + gap
        elif orientation == "vertical":
            ordered = sorted(components, key=lambda item: (item.y, item.z_order))
            start = ordered[0].y
            finish = ordered[-1].y + ordered[-1].height
            gap = (finish - start - sum(item.height for item in ordered)) / (len(ordered) - 1)
            cursor = float(start)
            changes = {}
            for component in ordered:
                changes[component.id] = {"y": round(cursor)}
                cursor += component.height + gap
        else:
            raise ValueError(f"不支持的分布方向：{orientation}")
        self._commit_geometry_changes(changes)

    def reorder_selected(self, to_front: bool) -> None:
        if (
            self.preview_mode
            or not self.selected_component_ids
            or any(item.locked for item in self._selected_components())
        ):
            return
        if self.editor.reorder_components(self.selected_component_ids, to_front=to_front):
            self._changed()

    def _selected_components(self) -> list[WindowComponent]:
        selected_ids = set(self.selected_component_ids)
        return [
            item for item in self.editor.form.components
            if item.id in selected_ids
        ]

    def _commit_geometry_changes(self, changes: dict[str, dict[str, int]]) -> None:
        locked_ids = {
            item.id for item in self.editor.form.components if item.locked
        }
        editable_changes = {
            component_id: values
            for component_id, values in changes.items()
            if component_id not in locked_ids
        }
        if editable_changes and self.editor.update_component_geometries(editable_changes):
            self._changed()

    def _add_component(self, kind: str, x: int, y: int) -> None:
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            return
        history_start = len(self.document.history.past)
        component_id = self.editor.add_component(
            kind,
            int(round((x - definition.default_width / 2) / GRID_SIZE) * GRID_SIZE),
            int(round((y - definition.default_height / 2) / GRID_SIZE) * GRID_SIZE),
        )
        self.selected_component_ids = [component_id]
        self.active_component_id = component_id
        self.selection_anchor_id = component_id
        self._changed()
        self._request_component_support_libraries((component_id,))
        self.document.coalesce_history_from(history_start, "添加窗体组件并加载支持库")
        self._clear_toolbox_component()

    def _select_toolbox_component(self, item: QListWidgetItem) -> None:
        """选择一个组件并让画布进入一次性放置模式。"""
        if self.preview_mode:
            return
        kind = str(item.data(Qt.ItemDataRole.UserRole) or "")
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            self._clear_toolbox_component()
            return
        self.canvas.begin_component_placement(
            kind,
            definition.default_width,
            definition.default_height,
        )

    def _clear_toolbox_component(self) -> None:
        """清除工具箱单击标记，防止连续创建同一组件。"""
        self.canvas.cancel_component_placement(notify=False)
        self.toolbox.clearSelection()
        self.toolbox.setCurrentRow(-1)

    def _add_component_rect(
        self,
        kind: str,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> None:
        """按画布拖动矩形创建组件，并保证尺寸不小于支持库默认值。"""
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            self._clear_toolbox_component()
            return
        snap = lambda value: int(round(value / GRID_SIZE) * GRID_SIZE)
        snapped_width = (
            definition.default_width
            if width <= definition.default_width
            else int((width + GRID_SIZE - 1) // GRID_SIZE * GRID_SIZE)
        )
        snapped_height = (
            definition.default_height
            if height <= definition.default_height
            else int((height + GRID_SIZE - 1) // GRID_SIZE * GRID_SIZE)
        )
        history_start = len(self.document.history.past)
        component_id = self.editor.add_component(
            kind,
            snap(x),
            snap(y),
            snapped_width,
            snapped_height,
        )
        self.selected_component_ids = [component_id]
        self.active_component_id = component_id
        self.selection_anchor_id = component_id
        self._changed()
        self._request_component_support_libraries((component_id,))
        self.document.coalesce_history_from(history_start, "添加窗体组件并加载支持库")
        self._clear_toolbox_component()

    def _request_component_support_libraries(self, component_ids: tuple[str, ...] | list[str]) -> None:
        """为新增组件请求其所属支持库；同一事务只发送一次模块 ID。"""
        requested: set[str] = set()
        for component_id in component_ids:
            component = self.editor.form.find_component(str(component_id))
            if component is None:
                continue
            definition = COMPONENT_DEFINITION_BY_KEY.get(component.kind)
            module_id = definition.module_id if definition is not None else ""
            if module_id and module_id not in requested:
                requested.add(module_id)
                self.support_library_requested.emit(module_id)

    def _preview_form_size(self, width: int, height: int) -> None:
        """拖动窗体边框的实时预览：只改外框，并让被拖的边跟住鼠标。"""
        frame = self.window_frame
        old_width, old_height = frame.width(), frame.height()
        old_x, old_y = frame.x(), frame.y()
        frame.apply_preview_size(width, height)
        operation = frame.resize_operation
        x = old_x + old_width - frame.width() if "l" in operation else old_x
        y = old_y + old_height - frame.height() if "t" in operation else old_y
        frame.move(max(0, x), max(0, y))
        self.sync_canvas_host()

    def sync_canvas_host(self) -> None:
        """按窗体外框和视口撑开画板，让放大后的窗体仍可滚动查看。"""
        frame = self.window_frame
        viewport = self.designer_scroll_area.viewport()
        padding = DESIGNER_CANVAS_PADDING
        width = max(
            viewport.width(),
            frame.x() + frame.width() + padding,
            frame.width() + padding * 2,
        )
        height = max(
            viewport.height(),
            frame.y() + frame.height() + padding,
            frame.height() + padding * 2,
        )
        if self.designer_canvas.width() != width or self.designer_canvas.height() != height:
            self.designer_canvas.resize(width, height)

    def center_canvas_frame(self) -> None:
        """空闲状态下把窗体外框居中放在画板里。"""
        frame = self.window_frame
        viewport = self.designer_scroll_area.viewport()
        padding = DESIGNER_CANVAS_PADDING
        width = max(viewport.width(), frame.width() + padding * 2)
        height = max(viewport.height(), frame.height() + padding * 2)
        self.designer_canvas.resize(width, height)
        frame.move((width - frame.width()) // 2, (height - frame.height()) // 2)
        # 画板比视口大时把滚动位置也居中，避免窗体一侧被裁掉。
        self.designer_scroll_area.horizontalScrollBar().setValue(
            max(0, (width - viewport.width()) // 2)
        )
        self.designer_scroll_area.verticalScrollBar().setValue(
            max(0, (height - viewport.height()) // 2)
        )

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if (
            watched is self.designer_scroll_area.viewport()
            and event.type() == QEvent.Type.Resize
        ):
            # 拖动中不重新居中，否则被拖的边会脱离鼠标。
            if self.window_frame.resize_in_progress:
                self.sync_canvas_host()
            else:
                self.center_canvas_frame()
        return super().eventFilter(watched, event)

    def _commit_form_size(self, width: int, height: int) -> None:
        """松手后把窗体尺寸写入文档；缩小窗体会同时把越界组件拉回客户区。"""
        form = self.editor.form
        if (int(form.width), int(form.height)) == (int(width), int(height)):
            self.refresh_from_document()
            return
        if self.editor.resize_form(width, height):
            self._changed()
        else:
            # 提交失败（校验不通过等）时回到文档里的真实尺寸，避免外框停在预览尺寸。
            self.refresh_from_document()

    def _commit_geometries(self, changes: object) -> None:
        if not isinstance(changes, dict):
            return
        normalized = {
            str(component_id): {
                str(name): int(value)
                for name, value in values.items()
            }
            for component_id, values in changes.items()
            if isinstance(values, dict)
        }
        self._commit_geometry_changes(normalized)

    def _changed(self) -> None:
        self.refresh_from_document()
        self.document_changed.emit()
        self._emit_selection()

    def _emit_selection(self) -> None:
        self.selection_changed.emit(
            "form_component" if self.active_component_id else "form",
            self.active_component_id or self.form_id,
        )

    def _update_action_states(self) -> None:
        if not hasattr(self, "design_actions"):
            return
        available = not self.preview_mode
        count = len(self.selected_component_ids)
        total = len(self.editor.form.components)
        clipboard_ready = bool(self._clipboard_payloads())
        active_component = self.editor.form.find_component(self.active_component_id)
        active_definition = (
            COMPONENT_DEFINITION_BY_KEY.get(active_component.kind)
            if active_component is not None
            else None
        )
        selected_components = self._selected_components()
        any_locked = any(item.locked for item in selected_components)
        geometry_count = count if not any_locked else 0
        enabled = {
            "select_all": total > 0 and count < total,
            "clear": count > 0,
            "cut": count > 0 and not any_locked,
            "copy": count > 0,
            "paste": clipboard_ready,
            "duplicate": count > 0,
            "delete": count > 0 and not any_locked,
            "align_left": geometry_count >= 2,
            "align_hcenter": geometry_count >= 2,
            "align_right": geometry_count >= 2,
            "align_top": geometry_count >= 2,
            "align_vcenter": geometry_count >= 2,
            "align_bottom": geometry_count >= 2,
            "same_width": geometry_count >= 2,
            "same_height": geometry_count >= 2,
            "space_horizontal": geometry_count >= 3,
            "space_vertical": geometry_count >= 3,
            "bring_front": count > 0 and not any_locked,
            "send_back": count > 0 and not any_locked,
            "load_support_library": bool(active_definition and active_definition.module_id),
        }
        for key, action in self.design_actions.items():
            action.setEnabled(available and enabled.get(key, False))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        control = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if control and event.key() == Qt.Key.Key_E:
            self.open_menu_editor()
            event.accept()
            return
        if control and event.key() in {Qt.Key.Key_Enter, Qt.Key.Key_Return}:
            self.set_preview_mode(not self.preview_mode)
            event.accept()
            return
        if control and event.key() == Qt.Key.Key_J:
            self.previous_location_requested.emit()
            event.accept()
            return
        if control and event.key() == Qt.Key.Key_U:
            self.open_form_assembly()
            event.accept()
            return
        if control and event.key() == Qt.Key.Key_T:
            self.reorder_selected(True)
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Undo):
            self.history_requested.emit(False)
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Redo):
            self.history_requested.emit(True)
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Cut):
            self.cut_selected()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selected()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_components()
            event.accept()
            return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all_components()
            event.accept()
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_D:
            self.duplicate_selected()
            event.accept()
            return
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_selected()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.clear_selection()
            event.accept()
            return
        super().keyPressEvent(event)
