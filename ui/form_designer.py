from __future__ import annotations

import json
from copy import deepcopy
from itertools import chain, pairwise
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QContextMenuEvent,
    QCursor,
    QDrag,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QRubberBand,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionSlider,
    QTableWidget,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from model import project_metadata
from model.component_cursor import CURSOR_PROPERTY, cursor_preview_image, decode_cursor_data, system_cursor_index
from model.window_form import (
    BUILTIN_COMPONENT_KEYS,
    COMPONENT_ARROW_FOCUS_KINDS,
    CONTAINER_COMPONENT_KINDS,
    NONVISUAL_COMPONENT_KINDS,
    RANGE_COMPONENT_KINDS,
    TAB_HEADER_HEIGHT,
    WindowComponent,
    WindowForm,
    component_alignment,
    component_color_text,
    component_definition,
    component_definitions,
    component_preview_properties,
    component_tab_order,
    normalize_range_component_properties,
    resolve_component_image_path,
)
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.designer_backend import DesignerBackend
from ui.designer_controls import (
    DesignerCheckBox,
    DesignerComboBox,
    DesignerLineEdit,
    DesignerMultilineEdit,
    DesignerPicture,
    DesignerRadioButton,
)
from ui.dui_designer import attach_designer
from ui.extended_component_preview import (
    AnimationPreview,
    CanvasPreview,
    GridPreview,
    apply_extended_preview,
    create_extended_preview,
)
from ui.form_menu_editor import FormMenuEditorDialog
from ui.icons import SolutionIcons, component_icon_name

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


class DesignerScrollBar(QScrollBar):
    """绘制和命中测试使用 DUI 滑块比例，翻页继续使用组件的页步长。"""

    def initStyleOption(self, option: QStyleOptionSlider) -> None:
        super().initStyleOption(option)
        option.pageStep = self.width() if self.orientation() == Qt.Orientation.Horizontal else self.height()


class DesignerSlider(QSlider):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.tick_style = 0
        self.selection_enabled = False
        self.selection_start = 0
        self.selection_length = 0

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.tick_style and not self.selection_enabled:
            return
        option = QStyleOptionSlider()
        self.initStyleOption(option)
        style = self.style()
        handle = style.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderHandle, self)
        groove = style.subControlRect(QStyle.ComplexControl.CC_Slider, option, QStyle.SubControl.SC_SliderGroove, self)
        horizontal = self.orientation() == Qt.Orientation.Horizontal
        travel = max(0, (groove.width() - handle.width()) if horizontal else (groove.height() - handle.height()))
        first = groove.left() + handle.width() // 2 if horizontal else groove.top() + handle.height() // 2
        minimum, maximum = self.minimum(), self.maximum()
        span = maximum - minimum

        def pixel(value: int) -> int:
            offset = (value - minimum) * travel // span if span else 0
            return first + (travel - offset if option.upsideDown else offset)

        painter = QPainter(self)
        if self.selection_enabled and self.selection_length > 0:
            low, high = sorted((pixel(self.selection_start), pixel(self.selection_start + self.selection_length)))
            # 用两段填色绕过滑块，保留滑块本身的焦点和禁用状态。
            start, end = (handle.left(), handle.right() + 1) if horizontal else (handle.top(), handle.bottom() + 1)
            color = QColor("#3478bc" if self.isEnabled() else "#9ba9b8")
            for begin, finish in ((low, min(high, start)), (max(low, end), high)):
                if finish > begin:
                    selection = QRect(begin, groove.center().y() - 1, finish - begin, 4) if horizontal else QRect(
                        groove.center().x() - 1, begin, 4, finish - begin,
                    )
                    painter.fillRect(selection, color)
        if self.tick_style and travel:
            step = max(1, self.tickInterval())
            pixel_step = (span + travel - 1) // travel
            stride = max(1, (pixel_step + step - 1) // step) * step
            painter.setPen(QColor("#64748b"))
            for value in chain(range(minimum, maximum, stride), (maximum,)):
                position = pixel(value)
                if self.tick_style & 1:
                    if horizontal:
                        painter.drawLine(position, handle.top() - 4, position, handle.top() - 2)
                    else:
                        painter.drawLine(handle.left() - 4, position, handle.left() - 2, position)
                if self.tick_style & 2:
                    if horizontal:
                        painter.drawLine(position, handle.bottom() + 2, position, handle.bottom() + 4)
                    else:
                        painter.drawLine(handle.right() + 2, position, handle.right() + 4, position)


def create_component_preview(
    component: WindowComponent,
    parent: QWidget,
    project_root: str | Path | None = None,
) -> QWidget:
    """创建与运行时控件类型对应的 Qt 预览控件。

    组件模型由对应后端转换，宿主不可用时使用 Qt 控件示意。
    这里使用真实 Qt 控件而不是绘制近似图形，使设计态的字体、边框、内边距和
    控件内容更接近最终窗口。``project_root`` 只用于解析图片框的相对路径。
    """
    definition = component_definition(component.kind)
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
        "QSlider": DesignerSlider,
        "QProgressBar": QProgressBar,
        "QScrollBar": QScrollBar,
        "QGroupBox": QGroupBox,
    }
    widget: QWidget
    extended = create_extended_preview(component, parent)
    if extended is not None:
        widget = extended
    elif component.kind == "label":
        widget = QLabel(parent)
        widget.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    elif component.kind == "button":
        widget = QPushButton(parent)
    elif component.kind == "edit":
        widget = DesignerMultilineEdit(parent) if component.properties.get("allow_multiline") else DesignerLineEdit(parent)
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
    elif component.kind in {"hscrollbar", "vscrollbar"}:
        widget = DesignerScrollBar(parent)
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
    properties = component_preview_properties(component.kind, component.properties)
    flags = {
        "left": Qt.AlignmentFlag.AlignLeft,
        "center": Qt.AlignmentFlag.AlignCenter,
        "right": Qt.AlignmentFlag.AlignRight,
    }
    family = str(properties.get("font_family", "Segoe UI")).strip() or "Segoe UI"
    try:
        point_size = max(1, min(1638, int(properties.get("font_size", 9))))
    except (TypeError, ValueError):
        point_size = 9
    font = QFont(family, point_size)
    font.setBold(bool(properties.get("font_bold", False)))
    font.setItalic(bool(properties.get("font_italic", False)))
    font.setUnderline(bool(properties.get("font_underline", False)))
    font.setStrikeOut(bool(properties.get("font_strike_out", False)))
    widget.setFont(font)
    if apply_extended_preview(widget, component, project_root, properties):
        pass
    elif isinstance(widget, (QLabel, QPushButton, QCheckBox, QRadioButton)):
        widget.setText(text)
    elif isinstance(widget, QGroupBox):
        widget.setTitle(text)
        widget.setAlignment(int(flags.get(component_alignment(properties.get("alignment")), flags["left"]).value))
    elif isinstance(widget, (QProgressBar, QSlider, QScrollBar)) and component.kind in RANGE_COMPONENT_KINDS:
        _apply_range_preview(widget, component)
    elif isinstance(widget, DesignerLineEdit):
        widget.apply_preview_text(text, properties["max_length"])
    elif isinstance(widget, QLineEdit):
        widget.setText(text)
    elif isinstance(widget, DesignerMultilineEdit):
        widget.apply_preview_text(text, properties["max_length"])
    elif isinstance(widget, QPlainTextEdit):
        widget.setPlainText(text)
    elif isinstance(widget, QComboBox):
        items = properties.get("items", [])
        if isinstance(items, (list, tuple)):
            current = properties.get("current_index", 0)
            old_block = widget.blockSignals(True)
            widget.clear()
            widget.addItems([str(item) for item in items])
            try:
                current_index = int(current)
            except (TypeError, ValueError):
                current_index = -1
            widget.setCurrentIndex(current_index)
            widget.blockSignals(old_block)
    elif isinstance(widget, QTreeWidget) and component.kind == "tree":
        widget.setHeaderHidden(True)
        widget.clear()
        parents = []
        for index, value in enumerate(properties.get("items", [])):
            label = str(value).lstrip("\t")
            parents = parents[:len(str(value)) - len(label)]
            node = QTreeWidgetItem(parents[-1] if parents else widget, [label])
            parents.append(node)
            if index == properties.get("current_index"):
                widget.setCurrentItem(node)
        widget.expandAll()
    elif isinstance(widget, QListWidget):
        items = properties.get("items", [])
        multi_select = component.kind == "listbox" and bool(properties.get("multi_select", False))
        if component.kind == "listbox":
            widget.setSelectionMode(
                QAbstractItemView.SelectionMode.ExtendedSelection
                if multi_select else QAbstractItemView.SelectionMode.SingleSelection
            )
        if isinstance(items, (list, tuple)):
            widget.clear()
            widget.addItems([str(item) for item in items])
            current = properties.get("current_index", -1)
            if not multi_select and widget.count() and isinstance(current, int) and 0 <= current < widget.count():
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
    if isinstance(widget, (DesignerLineEdit, DesignerMultilineEdit)):
        widget.configure_input(properties["input_mode"], properties["convert_mode"])
        if isinstance(widget, DesignerLineEdit):
            widget.configure_spin(properties["spin_mode"], properties["spin_minimum"], properties["spin_maximum"])
        else:
            scrollbars = properties["scrollbars"]
            off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            on = Qt.ScrollBarPolicy.ScrollBarAsNeeded
            widget.setHorizontalScrollBarPolicy(on if scrollbars & 1 else off)
            widget.setVerticalScrollBarPolicy(on if scrollbars & 2 else off)
            widget.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap if scrollbars & 1 else QPlainTextEdit.LineWrapMode.WidgetWidth)
            text_alignment = flags.get(component_alignment(properties.get("alignment")), flags["left"])
            widget.apply_alignment(text_alignment)
        widget.apply_preview_selection(properties.get("selection_start"), properties.get("selection_length"))
    if isinstance(widget, (QCheckBox, QRadioButton)):
        widget.setChecked(bool(properties.get("checked", False)))
    if isinstance(widget, (QLabel, QPushButton, QCheckBox, QRadioButton)):
        alignment = component_alignment(properties.get("alignment"))
        vertical = {0: "top", 1: "center", 2: "bottom"}.get(properties.get("vertical_alignment", 1), "center")
        vertical_flags = {
            "top": Qt.AlignmentFlag.AlignTop, "center": Qt.AlignmentFlag.AlignVCenter, "bottom": Qt.AlignmentFlag.AlignBottom,
        }
        if isinstance(widget, QLabel) and not isinstance(widget, AnimationPreview):
            default = "center" if component.kind == "hyperlink" else "left"
            horizontal = flags.get(component_alignment(properties.get("alignment", default)), flags[default])
            wrap = component.kind == "label" and bool(properties.get("word_wrap", False))
            if component.kind == "label":
                widget.setWordWrap(wrap)
            vertical_flag = vertical_flags["top" if wrap else vertical]
            widget.setAlignment(vertical_flag | horizontal)
        elif isinstance(widget, QPushButton) and component.kind not in {"image_button", "color_picker"}:
            alignment_style = f" QPushButton#FormPreviewWidget {{ text-align: {alignment} {vertical}; }}"
        elif isinstance(widget, (DesignerCheckBox, DesignerRadioButton)):
            widget.set_preview_alignment(flags.get(alignment, flags["left"]), vertical_flags[vertical])
    if isinstance(widget, QLineEdit):
        widget.setAlignment(flags.get(component_alignment(properties.get("alignment")), flags["left"]))
    if isinstance(widget, DesignerPicture):
        # 有图片就按运行态“整幅拉伸”显示，没有图片时回落到占位文本。
        widget.set_image(
            resolve_component_image_path(properties.get("image"), project_root),
            text,
        )
    widget.setEnabled(bool(properties.get("enabled", True)) and not properties.get("disabled", False))
    widget.setVisible(component.kind in NONVISUAL_COMPONENT_KINDS or bool(properties.get("visible", True)))
    if isinstance(widget, DesignerComboBox):
        widget.apply_preview_colors(
            component_color_text(properties.get("text_color", "#202124")),
            component_color_text(properties.get("background_color", "#ffffff")),
            properties["row_spacing"],
        )
        widget.setStyleSheet("")
    elif isinstance(widget, (DesignerCheckBox, DesignerRadioButton)):
        # 自绘预览自己处理底色/文字色，再用 QSS 会和自绘打架。
        widget.apply_preview_colors(
            component_color_text(properties.get("text_color", "#202124")),
            component_color_text(properties.get("background_color", "#ffffff")),
        )
        widget.setStyleSheet("")
    else:
        widget.setStyleSheet(_preview_style(component.kind, properties) + alignment_style)
    _apply_cursor_preview(widget, properties.get(CURSOR_PROPERTY) if widget.isEnabled() else None)


_SYSTEM_CURSOR_SHAPES = (
    Qt.CursorShape.ArrowCursor, Qt.CursorShape.CrossCursor, Qt.CursorShape.IBeamCursor,
    Qt.CursorShape.WaitCursor, Qt.CursorShape.WhatsThisCursor, Qt.CursorShape.BusyCursor,
    Qt.CursorShape.ForbiddenCursor, Qt.CursorShape.SizeAllCursor, Qt.CursorShape.SizeBDiagCursor,
    Qt.CursorShape.SizeVerCursor, Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeHorCursor,
    Qt.CursorShape.UpArrowCursor, Qt.CursorShape.PointingHandCursor,
)


def _apply_cursor_preview(widget: QWidget, value: object) -> None:
    previous = widget.property("componentCursorData")
    if value == previous:
        return
    data = decode_cursor_data(value)
    index = system_cursor_index(data)
    cursor = QCursor(_SYSTEM_CURSOR_SHAPES[index - 1]) if index else None
    if index is None and (image := cursor_preview_image(data)):
        payload, x, y = image
        pixmap = QPixmap()
        if pixmap.loadFromData(payload):
            cursor = QCursor(pixmap, x, y)
    targets = [widget, *widget.findChildren(QLineEdit)]
    if isinstance(widget, QAbstractScrollArea):
        targets.append(widget.viewport())
    elif isinstance(widget, QComboBox):
        targets.extend((widget.view(), widget.view().viewport()))
    for target in targets:
        # 编辑区有自己的 I 形光标，清除资源时恢复控件原有设置。
        saved = target.property("componentDefaultCursor")
        if cursor is not None:
            if saved is None:
                explicit = target.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
                target.setProperty("componentDefaultCursor", target.cursor() if explicit else False)
            target.setCursor(cursor)
        elif saved is not None:
            if isinstance(saved, QCursor):
                target.setCursor(saved)
            else:
                target.unsetCursor()
            target.setProperty("componentDefaultCursor", None)
    widget.setProperty("componentCursorData", value)


def _apply_range_preview(widget: QProgressBar | QSlider | QScrollBar, component: WindowComponent) -> None:
    properties = dict(component.properties)
    normalize_range_component_properties(component.kind, properties)
    widget.setRange(properties["minimum"], properties["maximum"])
    widget.setValue(properties["value"])
    vertical = component.kind == "vscrollbar" or properties.get("orientation") == 1
    widget.setOrientation(Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal)
    if isinstance(widget, QProgressBar):
        widget.setTextVisible(False)
    else:
        widget.setSingleStep(properties["line_step"])
        widget.setPageStep(properties["page_step"])
        if isinstance(widget, QScrollBar):
            widget.setTracking(properties["track_drag"])
        elif isinstance(widget, DesignerSlider):
            widget.tick_style = properties.get("tick_style", 0)
            widget.setTickInterval(properties["tick_frequency"])
            widget.selection_enabled = bool(properties.get("allow_selection", False))
            widget.selection_start = properties["selection_start"]
            widget.selection_length = properties["selection_length"]


PREVIEW_BORDER_COLOR = "#9AA5B1"
PREVIEW_SELECTION_BG = "#C1E3FF"
PREVIEW_SELECTION_TEXT = "#000000"
PREVIEW_DISABLED_TEXT = "#A7A6AA"
RANGE_BORDER_STYLES = (
    "border: 0;",
    "border: 2px inset #a0a0a0;",
    "border: 2px outset #a0a0a0;",
    "border: 1px inset #a0a0a0;",
    "border: 2px groove #a0a0a0;",
    "border: 1px solid #a0a0a0;",
)


def _preview_style(kind: str, properties: dict | None = None) -> str:
    """使用统一浅色外观，且尽量贴近 duilib 默认主题的实机配色。

    边框 ``#9AA5B1``、选中行 ``#C1E3FF``/黑字、禁用文字 ``#A7A6AA`` 都是从
    ``all_v7.png``（九组件探针）逐像素采样得到的；改 SDK 主题时要同步这里。
    """
    properties = properties or {}
    text_color = QColor(component_color_text(properties.get("text_color", "#202124")))
    background_color = QColor(component_color_text(properties.get("background_color", "#ffffff")))
    if not text_color.isValid():
        text_color = QColor("#202124")
    if not background_color.isValid():
        background_color = QColor("#ffffff")
    background = (
        "transparent" if component_color_text(properties.get("background_color", "")).strip().lower() in {"", "transparent", "none"}
        else background_color.name()
    )
    common = f"color: {text_color.name()}; background: {background};"
    if kind == "progress":
        fill = QColor(str(properties.get("fill_color", "#2d7dd2")))
        color = fill.name() if fill.isValid() else "#2d7dd2"
        gap = "margin: 1px; width: 8px; height: 8px;" if str(properties.get("draw_mode")) == "0" else ""
        border = RANGE_BORDER_STYLES[properties.get("border_style", 5)]
        return (f"QProgressBar#FormPreviewWidget {{ {common} {border} }}"
                f" QProgressBar#FormPreviewWidget::chunk {{ background: {color}; {gap} }}")
    if kind == "groupbox":
        align = {"left": "left", "center": "center", "right": "right"}.get(component_alignment(properties.get("alignment")), "left")
        background = "transparent" if str(properties.get("background_color")) in {"transparent", ""} else background_color.name()
        return (f"QGroupBox#FormPreviewWidget {{ color: {text_color.name()}; background: {background};"
                f" border: 1px solid {PREVIEW_BORDER_COLOR}; margin-top: 0.6em; }}"
                " QGroupBox#FormPreviewWidget::title { subcontrol-origin: margin;"
                f" subcontrol-position: top {align}; padding: 0 5px; }}")
    if kind == "slider":
        border = RANGE_BORDER_STYLES[properties.get("border_style", 0)]
        return (f"QSlider#FormPreviewWidget {{ background: {background_color.name()}; {border} }}"
                " QSlider::groove:horizontal { height: 4px; background: #bbc7d4; }"
                " QSlider::groove:vertical { width: 4px; background: #bbc7d4; }"
                " QSlider::handle:horizontal { width: 10px; margin: -3px 0; background: #3478bc; }"
                " QSlider::handle:vertical { height: 10px; margin: 0 -3px; background: #3478bc; }"
                " QSlider::handle:disabled { background: #9ba9b8; }")
    if kind == "spin":
        return (
            "QToolButton { background: #f0f0f0; color: black; border: 1px solid #888;"
            " border-top-color: #fff; border-left-color: #fff; border-radius: 0; }"
            "QToolButton:pressed { background: #d6d6d6; border: 1px inset #888; }"
            "QToolButton:disabled { background: #ededed; color: #8f8f8f; }"
        )
    if kind == "checked_list":
        # 列表公共属性（文本颜色、背景颜色、行间距）与列表框预览保持一致。
        return (
            f"QListWidget#FormPreviewWidget {{ {common} border: 1px inset #9aa5b1; outline: none; }}"
            f"QListWidget#FormPreviewWidget::item {{ padding: 0 2px; margin-bottom: {properties.get('row_spacing', 0)}px; }}"
            f"QListWidget#FormPreviewWidget::item:selected:!active {{ background: #eee; color: {text_color.name()}; }}"
            "QListWidget#FormPreviewWidget::indicator { width: 11px; height: 11px; }"
        )
    if kind == "grid":
        return ""
    if kind == "tabs":
        return (
            "QTabWidget::pane { border: 1px solid #9aa5b1; background: white; }"
            "QTabBar::tab { background: #eee; color: #202124; border: 1px solid #a7a7a7;"
            " border-radius: 0; padding: 3px 6px; }"
            "QTabBar::tab:selected { background: #fafafa; }"
        )
    if kind == "calendar":
        return (
            "QCalendarWidget QTableView { background: white; alternate-background-color: white; color: #202124; }"
            "QCalendarWidget QWidget#qt_calendar_navigationbar { background: #a6bfd6; }"
            "QCalendarWidget QToolButton { color: #202124; background: #a6bfd6; }"
        )
    if kind in {"hscrollbar", "vscrollbar"}:
        axis = "horizontal" if kind == "hscrollbar" else "vertical"
        dimension = "width" if axis == "horizontal" else "height"
        lead, tail = ("left", "right") if axis == "horizontal" else ("top", "bottom")
        return (
            f"QScrollBar:{axis} {{ background: {background_color.name()}; margin: "
            + ("0 20px;" if axis == "horizontal" else "20px 0;")
            + " }"
            + f"QScrollBar::handle:{axis} {{ background: #7d92a8; min-{dimension}: 20px; }}"
            + f"QScrollBar::sub-line:{axis} {{ background: #adbac7; {dimension}: 20px; subcontrol-position: {lead}; subcontrol-origin: margin; }}"
            + f"QScrollBar::add-line:{axis} {{ background: #adbac7; {dimension}: 20px; subcontrol-position: {tail}; subcontrol-origin: margin; }}"
            + f"QScrollBar::add-page:{axis}, QScrollBar::sub-page:{axis} {{ background: none; }}"
        )
    if kind in {"label", "canvas", "hyperlink"}:
        foreground = "color: #1559a5;" if kind == "hyperlink" else ""
        return f"QLabel#FormPreviewWidget {{ {common} {foreground} border: 0; }}"
    if kind in {"button", "image_button", "color_picker"}:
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
    if kind == "edit" and not properties.get("allow_multiline"):
        password_char = ord(str(properties.get("password_char") or "*")[0])
        border = RANGE_BORDER_STYLES[properties.get("border_style", 5)]
        inactive = (
            f"QLineEdit#FormPreviewWidget:!focus {{ selection-background-color: {background}; selection-color: {text_color.name()}; }}"
            if properties.get("hide_selection", True) else ""
        )
        return (
            f"QLineEdit#FormPreviewWidget {{ {common} {border} "
            f"border-radius: 0; padding: 2px 4px; selection-background-color: {PREVIEW_SELECTION_BG}; "
            f"selection-color: {PREVIEW_SELECTION_TEXT}; lineedit-password-character: {password_char}; }}"
            f"QLineEdit#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}" + inactive
        )
    if kind == "edit":
        border = RANGE_BORDER_STYLES[properties.get("border_style", 5)]
        inactive = (
            f"QPlainTextEdit#FormPreviewWidget:!focus {{ selection-background-color: {background}; selection-color: {text_color.name()}; }}"
            if properties.get("hide_selection", True) else ""
        )
        return (
            f"QPlainTextEdit#FormPreviewWidget {{ {common} {border} "
            f"border-radius: 0; padding: 3px; selection-background-color: {PREVIEW_SELECTION_BG}; "
            f"selection-color: {PREVIEW_SELECTION_TEXT}; }}"
            f"QPlainTextEdit#FormPreviewWidget:disabled {{ color: {PREVIEW_DISABLED_TEXT}; }}" + inactive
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
            f"QListWidget#FormPreviewWidget::item {{ padding: 2px 4px; margin-bottom: {properties.get('row_spacing', 0)}px; }}"
            f"QListWidget#FormPreviewWidget::item:selected {{ background: {PREVIEW_SELECTION_BG}; "
            f"color: {text_color.name()}; }}"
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


class _ToolboxDelegate(QStyledItemDelegate):
    """图标模式只隐藏绘制文字，保留名称供键盘搜索和辅助功能使用。"""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        if self.parent().display_mode == "icon":
            option.text = ""
            option.decorationAlignment = Qt.AlignmentFlag.AlignCenter


class ComponentToolbox(QListWidget):
    """组件列表和图标网格共用同一组条目与拖拽数据。"""

    mode_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("FormComponentToolbox")
        self.setAccessibleName("窗体组件")
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._icons = SolutionIcons()
        self.display_mode = "list"
        self.setItemDelegate(_ToolboxDelegate(self))
        self.set_display_mode("list")
        self.reload_components()

    def reload_components(self, ui_framework: str | None = None) -> None:
        """刷新工具箱，可选按项目 ui_framework 过滤组件。

        过滤规则：
          - framework="dui" → 只显示有 dui 定义的组件
          - framework="win32" → 只显示有 win32 定义的组件
          - framework=None 或空 → 显示所有
        """
        current = self.currentItem()
        selected = current.data(Qt.ItemDataRole.UserRole) if current is not None and current.isSelected() else None
        scroll = self.verticalScrollBar().value()
        self.clear()
        for definition in component_definitions():
            # 按后端能力过滤：DUI 项目跳过无 dui 定义的，Win32 项目跳过无 win32 定义的
            if ui_framework == "dui" and definition.dui is None:
                continue
            if ui_framework == "win32" and definition.win32 is None:
                continue
            item = QListWidgetItem(self._icons.icon(component_icon_name(definition.key)), definition.display_name)
            item.setData(Qt.ItemDataRole.UserRole, definition.key)
            description = definition.description.strip()
            item.setToolTip(f"{definition.display_name}\n{description}" if description else definition.display_name)
            self._format_item(item)
            self.addItem(item)
            if definition.key == selected:
                self.setCurrentItem(item)
        self.doItemsLayout()
        self.verticalScrollBar().setValue(scroll)

    def _format_item(self, item: QListWidgetItem) -> None:
        if self.display_mode == "icon":
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            item.setSizeHint(self.gridSize())
        else:
            item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            item.setSizeHint(QSize(0, max(26, self.fontMetrics().height() + 8)))

    def _update_icon_grid(self) -> None:
        # Qt 图标布局即使隐藏滚动条也会预留宽度，避免末列意外换行。
        width = self.contentsRect().width() - self.verticalScrollBar().sizeHint().width() - 2
        columns = max(1, width // 36)
        height = 38
        size = QSize(max(1, width // columns), height)
        if self.gridSize() != size:
            self.setGridSize(size)
            for row in range(self.count()):
                self.item(row).setSizeHint(size)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.display_mode == "icon":
            self._update_icon_grid()

    def set_display_mode(self, mode: str) -> None:
        """切换布局并保留当前条目。"""
        if mode not in {"list", "icon"}:
            raise ValueError(f"不支持的组件显示方式：{mode}")
        self.display_mode = mode
        icons = mode == "icon"
        self.setViewMode(QListView.ViewMode.IconMode if icons else QListView.ViewMode.ListMode)
        self.setMovement(QListView.Movement.Static)
        self.setFlow(QListView.Flow.LeftToRight if icons else QListView.Flow.TopToBottom)
        self.setWrapping(icons)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setSpacing(0)
        self.setIconSize(QSize(24, 24) if icons else QSize(18, 18))
        if icons:
            self._update_icon_grid()
        else:
            self.setGridSize(QSize())
        for row in range(self.count()):
            item = self.item(row)
            if item is not None:
                self._format_item(item)
        self.doItemsLayout()
        current = self.currentItem()
        if current is not None and current.isSelected():
            self.scrollToItem(current)
        self.mode_changed.emit(mode)

    def startDrag(self, _supported_actions) -> None:
        item = self.currentItem()
        if item is None:
            return
        mime = QMimeData()
        mime.setData(COMPONENT_MIME, QByteArray(str(item.data(Qt.ItemDataRole.UserRole)).encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class ComponentGeometryPreview(QWidget):
    """在拖动期间只绘制虚线轮廓。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def show_rect(self, rect: QRect) -> None:
        if not self.isHidden() and self.geometry() == rect:
            return
        self.setGeometry(rect)
        self.show()
        self.raise_()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#20874c"), 1, Qt.PenStyle.DashLine))
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))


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
    resize_previewed = Signal(object)
    geometry_committed = Signal(str, int, int, int, int)
    event_requested = Signal(str, str)
    context_menu_requested = Signal(str, object)

    def __init__(self, component: WindowComponent, parent: QWidget):
        super().__init__(parent)
        self.component = component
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
        self._preview_signature = deepcopy(self._appearance(component))
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.overlay = DesignerOverlay(self, parent)
        self.update_component(component)

    def _project_root(self) -> Path | None:
        """画布上配置的项目根目录，供图片框预览解析相对路径。"""
        canvas = self.parent()
        return getattr(canvas, "project_root", None) if isinstance(canvas, FormCanvas) else None

    def _appearance(self, component: WindowComponent) -> tuple:
        return component.kind, component.name, component.text, component.properties, self._project_root()

    def update_component(self, component: WindowComponent) -> None:
        previous_kind = self.kind
        self.kind = component.kind
        self.text = component.text
        self.component = component
        self.component_name = component.name
        self.locked = bool(component.locked)
        self.setGeometry(component.x, component.y, component.width, component.height)
        definition = component_definition(component.kind)
        self.setToolTip(f"{definition.display_name if definition else component.kind} · {component.name}")
        appearance = self._appearance(component)
        edit_mode_changed = component.kind == "edit" and (
            isinstance(self.preview, DesignerMultilineEdit) != bool(component.properties.get("allow_multiline"))
        )
        if previous_kind != component.kind or edit_mode_changed:
            self.preview.hide()
            self.preview.deleteLater()
            self.preview = create_component_preview(component, self, self._project_root())
            self.set_preview_mode(self.preview_mode)
            self.preview.show()
        elif appearance != self._preview_signature:
            _apply_component_preview(self.preview, component, self._project_root())
        if appearance != self._preview_signature:
            self._preview_signature = deepcopy(appearance)
        self.preview.setGeometry(self.rect())
        self.preview.lower()
        self._sync_overlay_geometry()
        self.overlay.raise_()
        self.overlay.update()
        if not self.preview_mode:
            cursor = Qt.CursorShape.ArrowCursor if self.locked else Qt.CursorShape.SizeAllCursor
            self.setCursor(cursor)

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
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if self.preview_mode else Qt.FocusPolicy.StrongFocus)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not self.preview_mode)
        definition = component_definition(self.component.kind)
        if self.component.kind in BUILTIN_COMPONENT_KEYS and definition is not None:
            if not self.preview_mode or "tab_stop" not in definition.properties:
                focus = Qt.FocusPolicy.NoFocus
            elif self.component.properties.get("tab_stop", True):
                focus = Qt.FocusPolicy.StrongFocus
            else:
                focus = Qt.FocusPolicy.ClickFocus
            self.preview.setFocusPolicy(focus)
            # 日期框、调节器和月历含子控件，也要遵守整项的焦点设置。
            for child in self.preview.findChildren(QWidget):
                saved = child.property("componentTabFocusPolicy")
                if isinstance(saved, Qt.FocusPolicy):
                    if focus & Qt.FocusPolicy.TabFocus:
                        child.setFocusPolicy(saved)
                        child.setProperty("componentTabFocusPolicy", None)
                    else:
                        child.setFocusPolicy(focus)
                elif not focus & Qt.FocusPolicy.TabFocus and child.focusPolicy() & Qt.FocusPolicy.TabFocus:
                    child.setProperty("componentTabFocusPolicy", child.focusPolicy())
                    child.setFocusPolicy(focus)
        if isinstance(self.preview, AnimationPreview):
            self.preview.set_interactive(self.preview_mode)
        if self.preview_mode:
            self.unsetCursor()
            self.overlay.unsetCursor()
        else:
            cursor = Qt.CursorShape.ArrowCursor if self.locked else Qt.CursorShape.SizeAllCursor
            self.setCursor(cursor)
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
        definition = component_definition(self.kind)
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
            self._operation = ""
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
        self.resize_previewed.emit(self._resize_rect(delta))
        event.accept()

    def _resize_rect(self, delta: QPoint) -> QRect:
        rect = QRect(self._start_geometry)
        if delta.isNull():
            return rect
        if "l" in self._operation:
            rect.setLeft(min(rect.right() - 15, rect.left() + delta.x()))
        if "r" in self._operation:
            rect.setRight(max(rect.left() + 15, rect.right() + delta.x()))
        if "t" in self._operation:
            rect.setTop(min(rect.bottom() - 15, rect.top() + delta.y()))
        if "b" in self._operation:
            rect.setBottom(max(rect.top() + 15, rect.bottom() + delta.y()))
        return self._bounded(self._snap(rect))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._operation:
            if self._operation == "move":
                delta = event.globalPosition().toPoint() - self._press_global
                self.move_previewed.emit(self.component_id, delta.x(), delta.y())
                self._operation = ""
                self.move_committed.emit(self.component_id)
                event.accept()
                return
            delta = event.globalPosition().toPoint() - self._press_global
            rect = self._resize_rect(delta)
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
        # 网格图块固定在画布原点，局部重绘和滚动时不会产生相位偏移。
        self._grid_tile = QPixmap(GRID_SIZE, GRID_SIZE)
        self._grid_tile.fill(Qt.GlobalColor.transparent)
        grid = QPainter(self._grid_tile)
        grid.setPen(QColor("#d4d4d4"))
        grid.drawPoint(0, 0)
        grid.end()
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("#FormDesignCanvas { background: #f0f0f0; border: 0; }")
        self._radio_groups: list[QButtonGroup] = []
        self.items: dict[str, DesignerItem] = {}
        self.selected_ids: set[str] = set()
        self.active_id = ""
        # 项目根目录：图片框预览用相对路径（resources/xxx.png）定位图片文件。
        self.project_root: Path | None = None
        self._interaction_source = ""
        self._interaction_mode = ""
        self._move_delta = QPoint()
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
        self._placement_band = ComponentGeometryPreview(self)
        self.selection_overlay = SelectionBoundsOverlay(self)
        self.selection_overlay.setGeometry(self.rect())
        self.selection_overlay.hide()
        self.preview_mode = False
        self.form_properties: dict = {}
        self.dui: DesignerBackend | None = None

    def request_dui(self, bounds: dict[str, QRect] | None = None) -> None:
        if self.dui is not None:
            self.dui.schedule(bounds)

    def _resize_preview(self, rect: QRect) -> None:
        self._placement_band.show_rect(rect)
        self.request_dui({self._interaction_source: rect})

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
                item = self.add_component_item(component, sync_radio=False)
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
        self._sync_radio_groups()
        self._sync_grid_sources()
        self._update_container_visibility()
        self._update_preview_tab_order()
        self.selection_overlay.setGeometry(self.rect())
        self.selection_overlay.update_bounds()
        self.request_dui()
        self.update()

    def add_component_item(self, component: WindowComponent, *, sync_radio: bool = True) -> DesignerItem:
        """挂接单个组件。新放置的组件位于现有控件之上。"""
        item = DesignerItem(component, self)
        item.selected.connect(self.component_selected)
        item.interaction_started.connect(self._begin_interaction)
        item.move_previewed.connect(self._preview_group_move)
        item.move_committed.connect(self._commit_group_move)
        item.resize_previewed.connect(self._resize_preview)
        item.geometry_committed.connect(self._commit_single_geometry)
        item.event_requested.connect(self.component_event_requested)
        item.context_menu_requested.connect(self.context_menu_requested)
        self.items[component.id] = item
        if sync_radio and isinstance(item.preview, QRadioButton):
            self._sync_radio_groups()
        if isinstance(item.preview, QTabWidget):
            item.preview.currentChanged.connect(self._update_container_visibility)
        elif isinstance(item.preview, GridPreview):
            item.preview.currentCellChanged.connect(self._sync_grid_edits)
            item.preview.itemChanged.connect(self._sync_grid_edits)
        item.show()
        if sync_radio:
            item.set_preview_mode(self.preview_mode)
        self._update_container_visibility()
        if sync_radio:
            self._update_preview_tab_order()
            self.request_dui()
        return item

    def _sync_radio_groups(self) -> None:
        for group in self._radio_groups:
            for button in group.buttons():
                group.removeButton(button)
            group.deleteLater()
        groups: dict[str, QButtonGroup] = {}
        for item in sorted(self.items.values(), key=lambda entry: entry.component.z_order):
            if not isinstance(item.preview, QRadioButton):
                continue
            radio = item.preview
            radio.setAutoExclusive(False)
            radio.setChecked(bool(item.component.properties.get("checked", False)))
            name = str(item.component.properties.get("group") or "")
            if not name:
                continue
            if name not in groups:
                groups[name] = QButtonGroup(self)
            group = groups[name]
            checked = group.checkedButton()
            if checked is not None and radio.isChecked():
                radio.setChecked(False)
                group.addButton(radio)
                radio.setChecked(True)
            else:
                group.addButton(radio)
        self._radio_groups = list(groups.values())

    def _sync_grid_sources(self) -> None:
        grids = {item.component.name: item for item in self.items.values() if isinstance(item.preview, GridPreview)}
        for item in grids.values():
            source_name = item.component.properties.get("data_source")
            source = grids.get(source_name) if isinstance(source_name, str) else None
            props = component_preview_properties("grid", item.component.properties)
            if source is not None and source is not item:
                source_props = component_preview_properties("grid", source.component.properties)
                props.update({key: source_props.get(key, "") for key in ("columns", "rows")})
            if props.get("data_source") or item.preview.has_bound_source:
                item.preview.configure(props)
                item.preview.has_bound_source = source is not None and source is not item
        self._sync_grid_edits()

    def _sync_grid_edits(self, *_args: object) -> None:
        if not self.preview_mode:
            return
        grids = {item.component.name: item.preview for item in self.items.values() if isinstance(item.preview, GridPreview)}
        for item in self.items.values():
            widget = item.preview
            if not isinstance(widget, (DesignerLineEdit, DesignerMultilineEdit)):
                continue
            source = str(item.component.properties.get("data_source") or "")
            column_name = str(item.component.properties.get("data_column") or "")
            grid = grids.get(source)
            if grid is None or not column_name:
                continue
            names = [
                header.text() if (header := grid.horizontalHeaderItem(index)) is not None else str(index + 1)
                for index in range(grid.columnCount())
            ]
            if column_name in names:
                column = names.index(column_name)
            elif column_name.isascii() and column_name.isdecimal() and len(column_name.lstrip("0")) <= 5:
                column = int(column_name.lstrip("0") or "0") - 1
            else:
                continue
            if not 0 <= column < len(names):
                continue
            cell = grid.item(max(0, grid.currentRow()), column)
            text = cell.text() if cell is not None else ""
            current = widget.text() if isinstance(widget, DesignerLineEdit) else widget.toPlainText()
            if text != current:
                properties = component_preview_properties(item.component.kind, item.component.properties)
                widget.apply_preview_text(text, properties["max_length"])

    def _update_container_visibility(self, _index: int = -1) -> None:
        for item in self.items.values():
            component = item.component
            nonvisual = component.kind in NONVISUAL_COMPONENT_KINDS
            visible = not (self.preview_mode and nonvisual)
            bounds = item.geometry()
            clipped = bounds
            seen = {component.id}
            child = component
            while visible and child.parent_id and child.parent_id not in seen:
                parent = self.items.get(child.parent_id)
                if parent is None or parent.component.kind not in CONTAINER_COMPONENT_KINDS or nonvisual:
                    break
                seen.add(child.parent_id)
                if self.preview_mode:
                    visible = bool(parent.component.properties.get("visible", True))
                    frame = parent.geometry()
                    if isinstance(parent.preview, QTabWidget):
                        frame.setTop(frame.top() + parent.preview.tabBar().height())
                    clipped = clipped.intersected(frame)
                    visible = visible and not clipped.isEmpty()
                if isinstance(parent.preview, QTabWidget):
                    try:
                        page = int(child.properties.get("tab_page", 0))
                    except (TypeError, ValueError, OverflowError):
                        page = 0
                    visible = visible and parent.preview.currentIndex() == page
                child = parent.component
            if self.preview_mode and visible and clipped != bounds:
                item.setMask(QRegion(clipped.translated(-bounds.topLeft())))
            elif not item.mask().isEmpty():
                item.clearMask()
            item.setVisible(visible)
            if not visible:
                item.overlay.hide()
            elif not self.preview_mode and item.is_selected:
                item.overlay.show()

    def _preview_focus_items(self) -> list[DesignerItem]:
        return sorted(self.items.values(), key=lambda item: (
            component_tab_order(item.component.properties.get("tab_order")), item.component.z_order,
        ))

    def _update_preview_tab_order(self) -> None:
        if self.preview_mode:
            widgets = [item.preview for item in self._preview_focus_items()
                       if item.preview.focusPolicy() & Qt.FocusPolicy.TabFocus]
            for before, after in pairwise(widgets):
                QWidget.setTabOrder(before, after)

    def focusNextPrevChild(self, next: bool) -> bool:
        if self.preview_mode and self._move_preview_focus(next):
            return True
        return super().focusNextPrevChild(next)

    def _move_preview_focus(self, forward: bool, *, with_arrows: bool = False) -> bool:
        items = [item for item in self._preview_focus_items() if item.preview.isVisible() and item.preview.isEnabled()]
        widget = QApplication.focusWidget()
        if widget is None:
            return False
        current = next((index for index, item in enumerate(items)
                        if item.preview is widget or item.preview.isAncestorOf(widget)), None)
        if current is None or (with_arrows and items[current].component.kind not in COMPONENT_ARROW_FOCUS_KINDS):
            return False
        step = 1 if forward else -1
        reason = Qt.FocusReason.TabFocusReason if forward else Qt.FocusReason.BacktabFocusReason
        for offset in range(1, len(items) + 1):
            target = items[(current + step * offset) % len(items)].preview
            if target.focusPolicy() & Qt.FocusPolicy.TabFocus:
                target.setFocus(reason)
                return True
        return False

    def set_preview_mode(self, enabled: bool) -> None:
        """切换画布的真实控件预览模式。"""
        enabled = bool(enabled)
        if enabled == self.preview_mode:
            return
        self.preview_mode = enabled
        if self.preview_mode:
            self._finish_box_selection(cancel=True)
            self.cancel_component_placement()
        for item in self.items.values():
            old_block = item.preview.blockSignals(True)
            try:
                _apply_component_preview(item.preview, item.component, item._project_root())
                if isinstance(item.preview, CanvasPreview):
                    item.preview.reset()
                elif isinstance(item.preview, AnimationPreview):
                    item.preview.reset_preview()
            finally:
                item.preview.blockSignals(old_block)
            item.set_preview_mode(self.preview_mode)
        self._sync_radio_groups()
        self._sync_grid_sources()
        self._update_container_visibility()
        self._update_preview_tab_order()
        self.selection_overlay.setVisible(not self.preview_mode and bool(self.selected_ids))
        self.selection_overlay.update_bounds()
        self.setFocusPolicy(
            Qt.FocusPolicy.NoFocus if self.preview_mode else Qt.FocusPolicy.StrongFocus
        )
        self.request_dui()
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

    def _component_placement_rect(self, current: QPoint, *, dragged: bool) -> QRect:
        """单击使用默认尺寸，拖绘使用鼠标划出的尺寸。"""
        if not dragged:
            return self._placement_geometry(
                self._placement_origin.x(), self._placement_origin.y(),
                self._pending_component_size.width(), self._pending_component_size.height(),
            )
        delta_x = current.x() - self._placement_origin.x()
        delta_y = current.y() - self._placement_origin.y()
        width = self._placement_extent(abs(delta_x))
        height = self._placement_extent(abs(delta_y))
        # 反向拖动时，按最终尺寸从按下的位置往回放置。
        left = self._placement_origin.x() - width if delta_x < 0 else self._placement_origin.x()
        top = self._placement_origin.y() - height if delta_y < 0 else self._placement_origin.y()
        return self._placement_geometry(left, top, width, height)

    @staticmethod
    def _placement_extent(value: int) -> int:
        return max(WindowComponent.MIN_DESIGN_SIZE, round(value / GRID_SIZE) * GRID_SIZE)

    def _placement_geometry(self, x: float, y: float, width: int, height: int) -> QRect:
        width, height = min(width, self.width()), min(height, self.height())
        left = max(0, min(round(x / GRID_SIZE) * GRID_SIZE, self.width() - width))
        top = max(0, min(round(y / GRID_SIZE) * GRID_SIZE, self.height() - height))
        return QRect(left, top, width, height)

    def _drop_placement(self, event) -> tuple[str, QRect] | None:
        mime = event.mimeData()
        if self.preview_mode or not mime.hasFormat(COMPONENT_MIME):
            return None
        kind = bytes(mime.data(COMPONENT_MIME)).decode("utf-8", "replace")
        definition = component_definition(kind)
        if definition is None:
            return None
        point = event.position().toPoint()
        width, height = definition.default_width, definition.default_height
        return kind, self._placement_geometry(point.x() - width / 2, point.y() - height / 2, width, height)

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
        delta_x, delta_y = self._clamped_group_delta(round(delta_x / GRID_SIZE) * GRID_SIZE,
                                                     round(delta_y / GRID_SIZE) * GRID_SIZE)
        self._move_delta = QPoint(delta_x, delta_y)
        if not self._move_delta.isNull() or not self._placement_band.isHidden():
            bounds = QRect()
            for rect in self._interaction_geometries.values():
                bounds = bounds.united(rect)
            self._placement_band.show_rect(bounds.translated(self._move_delta))
            if self.dui is not None:
                self.request_dui({key: rect.translated(self._move_delta)
                                  for key, rect in self._interaction_geometries.items()})

    def _commit_group_move(self, component_id: str) -> None:
        if component_id != self._interaction_source or self._interaction_mode != "move":
            return
        if self._move_delta.isNull():
            self._clear_interaction()
            return
        changes: dict[str, dict[str, int]] = {}
        for item_id, start_rect in self._interaction_geometries.items():
            rect = start_rect.translated(self._move_delta)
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
        item = self.items.get(component_id)
        if item is not None and item.geometry() == QRect(x, y, width, height):
            return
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
        self._move_delta = QPoint()
        self._placement_band.hide()
        self.request_dui()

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
        if self.dui is not None and not self.dui.image.isNull():
            painter.drawImage(0, 0, self.dui.image)
            # 保留网格，避免点阵覆盖 DUI 控件的文字。
            painter.setClipRegion(self.dui.grid_region)
        # Qt 自动裁剪到本次重绘区域，不在 Python 中逐点检查可见性。
        painter.drawTiledPixmap(self.rect().adjusted(GRID_SIZE, GRID_SIZE, 0, 0), self._grid_tile)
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
                self._placement_band.show_rect(
                    self._component_placement_rect(self._placement_origin, dragged=False),
                )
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
            self._placement_band.show_rect(self._component_placement_rect(current, dragged=True))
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
                rect = self._component_placement_rect(release_point, dragged=dragged)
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
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event) -> None:
        placement = self._drop_placement(event)
        if placement is not None:
            self._placement_band.show_rect(placement[1])
            event.acceptProposedAction()
            # 预览位置随光标变化，只接受当前像素，避免平台跳过后续移动通知。
            event.accept(QRect(event.position().toPoint(), QSize(1, 1)))

    def dragLeaveEvent(self, event) -> None:
        self._placement_band.hide()
        event.accept()

    def dropEvent(self, event) -> None:
        self._placement_band.hide()
        placement = self._drop_placement(event)
        if placement is None:
            return
        kind, rect = placement
        self.component_placed.emit(kind, rect.x(), rect.y(), rect.width(), rect.height())
        event.acceptProposedAction()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.preview_mode:
            arrows = (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_Right, Qt.Key.Key_Down)
            if (event.key() in arrows and event.modifiers() == Qt.KeyboardModifier.NoModifier
                    and self._move_preview_focus(event.key() in arrows[2:], with_arrows=True)):
                event.accept()
                return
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
            max(WindowForm.MIN_WIDTH, min(WindowForm.MAX_DIMENSION, int(width))),
            max(WindowForm.MIN_HEIGHT, min(WindowForm.MAX_DIMENSION, int(height))),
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
    """组合工具箱和画布的窗体设计页。"""

    document_changed = Signal()
    component_added = Signal()
    geometry_changed = Signal()
    selection_changed = Signal(str, str)
    history_requested = Signal(bool)
    event_handler_requested = Signal(str, str, str)
    support_library_requested = Signal(str)
    placed_component_library_requested = Signal(str)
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
        framework = project_metadata.ui_framework(document.program.metadata)
        self.toolbox = ComponentToolbox()
        self.toolbox.reload_components(framework)
        self.toolbox_panel = self._toolbox_panel()
        self.window_frame = FormWindowFrame()
        self.canvas = self.window_frame.canvas
        self._preview_form: WindowForm | None = None
        if framework == "win32":
            from ui.win32_designer import Win32Designer

            self.canvas.dui = Win32Designer(self.canvas)
        else:
            self.canvas.dui = attach_designer(self.canvas)
        if self.canvas.dui is not None:
            self.canvas.dui.exit_preview.connect(lambda: self.set_preview_mode(False))
        self.window_frame.form_selected.connect(lambda: self.select_component(""))
        self.window_frame.form_resize_preview.connect(self._preview_form_size)
        self.window_frame.form_size_committed.connect(self._commit_form_size)
        self.window_frame.context_menu_requested.connect(
            lambda position: self.show_context_menu("", position)
        )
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
        panel.setMinimumWidth(174)
        panel.setMaximumWidth(286)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 3, 6, 4)
        layout.setSpacing(2)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addStretch()
        button = QToolButton(panel)
        button.setObjectName("FormToolboxMode")
        button.setAutoRaise(True)
        button.setIconSize(QSize(16, 16))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        icons = SolutionIcons()

        def show_target(mode: str) -> None:
            label = "切换到列表模式" if mode == "icon" else "切换到图标模式"
            button.setIcon(icons.icon("toolbox_list" if mode == "icon" else "toolbox_grid"))
            button.setToolTip(label)
            button.setAccessibleName(label)

        button.clicked.connect(lambda: self.toolbox.set_display_mode(
            "list" if self.toolbox.display_mode == "icon" else "icon"
        ))
        self.toolbox.mode_changed.connect(show_target)
        show_target(self.toolbox.display_mode)
        header.addWidget(button)
        layout.addLayout(header)
        layout.addWidget(self.toolbox, 1)
        return panel

    def refresh_from_document(self) -> None:
        form = self.editor.form
        # 非窗体编辑也会请求刷新。保持预览中的输入、选区以及原生子窗口的焦点。
        if self.preview_mode and self.canvas.project_root == self._project_root and self._preview_form == form:
            self._update_action_states()
            return
        self._preview_form = deepcopy(form) if self.preview_mode else None
        # 另存为/打开项目会改变根目录，图片框的相对路径要跟着重新解析。
        self.canvas.project_root = self._project_root
        self.canvas.form_properties = dict(form.properties)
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
        """支持库重新扫描或项目后端变更后刷新工具箱。"""
        framework = project_metadata.ui_framework(self.document.program.metadata)
        self.toolbox.reload_components(framework)
        self._preview_form = None
        if self.canvas.pending_component_kind and self.toolbox.currentItem() is None:
            self._clear_toolbox_component()
        self.refresh_from_document()

    def load_selected_component_support_library(self) -> None:
        """请求把当前组件所属支持库加入项目并启用。"""
        component = self.editor.form.find_component(self.active_component_id)
        if component is None:
            return
        definition = component_definition(component.kind)
        if definition is not None and definition.module_id:
            self.support_library_requested.emit(definition.module_id)

    def show_selected_component_definition(self) -> None:
        """在支持库详情页打开当前组件的头文件接口定义。"""
        component = self.editor.form.find_component(self.active_component_id)
        definition = (
            component_definition(component.kind)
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
        assembly = self.editor.event_assembly()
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
            component_definition(component.kind)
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
        action("到对应窗口程序集", self.open_form_assembly, icon="assembly", shortcut="Ctrl+U", enabled=self.editor.event_assembly() is not None)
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
        if self.preview_mode == bool(enabled) and self.canvas.preview_mode == bool(enabled):
            return
        self.preview_mode = bool(enabled)
        if self.preview_mode:
            self.canvas.cancel_component_placement(notify=False)
            self._clear_toolbox_component()
        self._preview_form = deepcopy(self.editor.form) if self.preview_mode else None
        self.window_frame.set_preview_mode(self.preview_mode)
        self.toolbox.setEnabled(not self.preview_mode)
        self.design_toolbar.setEnabled(not self.preview_mode)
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
        active_id = active_id if active_id in selected else (
            selected[-1] if selected else ""
        )
        if anchor is not None:
            self.selection_anchor_id = anchor if anchor in valid_ids else ""
        elif self.selection_anchor_id not in valid_ids:
            self.selection_anchor_id = active_id
        if selected == self.selected_component_ids and active_id == self.active_component_id:
            return
        self.selected_component_ids = selected
        self.active_component_id = active_id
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
        history = self.document.history.past
        previous = history[-1] if history else None
        duplicated_ids = self.editor.duplicate_components(self.selected_component_ids)
        if duplicated_ids:
            self.selected_component_ids = duplicated_ids
            self.active_component_id = duplicated_ids[-1]
            self.selection_anchor_id = duplicated_ids[0]
            self._changed()
            self._request_component_support_libraries(duplicated_ids)
            self.document.coalesce_history_after(previous, "复制窗体组件并加载支持库")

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
        history = self.document.history.past
        previous = history[-1] if history else None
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
            self.document.coalesce_history_after(previous, "粘贴窗体组件并加载支持库")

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
            form = self.editor.form
            for component in form.components:
                item = self.canvas.items.get(component.id)
                if item is not None:
                    item.component = component
                    bounds = QRect(component.x, component.y, component.width, component.height)
                    if item.geometry() != bounds:
                        item.setGeometry(bounds)
            self.canvas.selection_overlay.update_bounds()
            self.canvas.request_dui()
            self.geometry_changed.emit()
            self._emit_selection()

    def _select_toolbox_component(self, item: QListWidgetItem) -> None:
        """选择一个组件并让画布进入一次性放置模式。"""
        if self.preview_mode:
            return
        kind = str(item.data(Qt.ItemDataRole.UserRole) or "")
        definition = component_definition(kind)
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
        """提交画布已经吸附并限制边界的预览矩形。"""
        definition = component_definition(kind)
        if definition is None:
            self._clear_toolbox_component()
            return
        history = self.document.history.past
        previous = history[-1] if history else None
        containing = [
            item for item in self.editor.form.components
            if item.kind in CONTAINER_COMPONENT_KINDS
            and item.x <= x and item.y + (TAB_HEADER_HEIGHT if item.kind == "tabs" else 0) <= y
            and x + width <= item.x + item.width and y + height <= item.y + item.height
            and (view := self.canvas.items.get(item.id)) is not None and not view.isHidden()
        ]
        parent = max(containing, key=lambda item: item.z_order, default=None)
        component_id = self.editor.add_component(
            kind, x, y, width, height, parent_id=parent.id if parent is not None else "",
        )
        component = self.editor.form.find_component(component_id)
        if component is not None:
            self.canvas.add_component_item(component)
        self._clear_toolbox_component()
        self._set_selection([component_id], component_id, anchor=component_id)
        self._request_component_support_libraries((component_id,), from_placement=True)
        self.document.coalesce_history_after(previous, "添加窗体组件并加载支持库")
        self.component_added.emit()

    def _request_component_support_libraries(
        self, component_ids: tuple[str, ...] | list[str], *, from_placement: bool = False,
    ) -> None:
        """为新增组件请求其所属支持库；同一事务只发送一次模块 ID。"""
        requested: set[str] = set()
        enabled = {reference.module_id for reference in self.document.program.module_references if reference.enabled}
        for component_id in component_ids:
            component = self.editor.form.find_component(str(component_id))
            if component is None:
                continue
            definition = component_definition(component.kind)
            module_id = definition.module_id if definition is not None else ""
            if module_id and module_id not in enabled and module_id not in requested:
                requested.add(module_id)
                signal = self.placed_component_library_requested if from_placement else self.support_library_requested
                signal.emit(module_id)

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
            component_definition(active_component.kind)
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
