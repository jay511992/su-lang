"""扩展窗口组件在设计器中的预览及属性同步。"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QDate, QDir, QLineF, QLocale, QPoint, QRect, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen, QPixmap, QPolygon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCalendarWidget,
    QColorDialog,
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolButton,
    QWidget,
)

from model.window_form import (
    TAB_HEADER_HEIGHT,
    WindowComponent,
    component_color_text,
    resolve_component_directory,
    resolve_component_image_path,
)

if TYPE_CHECKING:
    from PySide6.QtMultimedia import QMediaPlayer, QVideoFrame


class ShapePreview(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.properties: dict[str, Any] = {}

    def paintEvent(self, event) -> None:
        props = self.properties
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = max(0, min(64, _integer(props.get("line_width"), 1)))
        line_style = _integer(props.get("line_style"), 1)
        effect = _integer(props.get("line_effect"), 0)
        styles = (
            Qt.PenStyle.NoPen, Qt.PenStyle.SolidLine, Qt.PenStyle.DashLine, Qt.PenStyle.DotLine,
            Qt.PenStyle.DashDotLine, Qt.PenStyle.DashDotDotLine,
        )
        color = QColor(component_color_text(props.get("line_color", "#64748b")))
        explicit_fill = "fill_color" in props
        background = QColor(component_color_text(props.get("background_color", "#ffffff")))
        if explicit_fill and background.isValid():
            painter.fillRect(self.rect(), background)
        fill = QColor(component_color_text(props["fill_color"])) if explicit_fill else background
        painter.setBrush(fill if fill.isValid() else Qt.BrushStyle.NoBrush)
        stroke_width = width if not effect and line_style == 1 else 1
        style = styles[line_style]
        offset = max(0.5, stroke_width / 2)
        rc = QRectF(self.rect()).adjusted(offset, offset, -offset, -offset)
        shape = _integer(props.get("shape"))
        if shape in {1, 3, 5}:
            side = min(rc.width(), rc.height())
            rc.setSize(rc.size().boundedTo(QRectF(0, 0, side, side).size()))
        if effect and line_style:
            palette = self.palette()
            light, dark = palette.color(QPalette.ColorRole.Light), palette.color(QPalette.ColorRole.Dark)
            first, second = (dark, light) if effect == 1 else (light, dark)
            painter.setPen(QPen(first, 1, style))
            self._draw_shape(painter, rc, shape)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(second, 1, style))
            inner = rc.translated(int(shape == 7), int(shape == 6)) if shape >= 6 else rc.adjusted(1, 1, -1, -1)
            self._draw_shape(painter, inner, shape)
        else:
            painter.setPen(QPen(color, stroke_width, style) if stroke_width and color.isValid() else Qt.PenStyle.NoPen)
            self._draw_shape(painter, rc, shape)

    @staticmethod
    def _draw_shape(painter: QPainter, rc: QRectF, shape: int) -> None:
        if rc.isEmpty():
            return
        if shape in {2, 3}:
            painter.drawEllipse(rc)
        elif shape in {4, 5}:
            painter.drawRoundedRect(rc, 6, 6)
        elif shape == 6:
            painter.drawLine(QLineF(rc.left(), rc.center().y(), rc.right(), rc.center().y()))
        elif shape == 7:
            painter.drawLine(QLineF(rc.center().x(), rc.top(), rc.center().x(), rc.bottom()))
        else:
            painter.drawRect(rc)


class SpinPreview(QWidget):
    """运行时是独立调节器，预览只绘制两个方向按钮。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self._buttons = [QToolButton(self), QToolButton(self)]
        for button in self._buttons:
            button.setAutoRepeat(True)
            self._layout.addWidget(button)

    def configure(self, vertical: bool, hot_track: bool) -> None:
        from PySide6.QtWidgets import QBoxLayout, QSizePolicy

        direction = QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight
        self._layout.setDirection(direction)
        arrows = (Qt.ArrowType.UpArrow, Qt.ArrowType.DownArrow) if vertical else (
            Qt.ArrowType.LeftArrow, Qt.ArrowType.RightArrow,
        )
        for button, arrow in zip(self._buttons, arrows, strict=True):
            button.setArrowType(arrow)
            button.setAutoRaise(not hot_track)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)


class CanvasPreview(QWidget):
    """预览与运行时使用相同的画笔颜色、线宽和鼠标轨迹。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.background = QColor("#ffffff")
        self.pen = QPen(QColor("#202124"))
        self._strokes: list[tuple[QPen, QPolygon]] = []
        self._drawing = False

    def reset(self) -> None:
        self._strokes.clear()
        self._drawing = False
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._strokes.append((QPen(self.pen), QPolygon([event.position().toPoint()])))
        self._drawing = True
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not self._drawing or not event.buttons() & Qt.MouseButton.LeftButton:
            self._drawing = False
            super().mouseMoveEvent(event)
            return
        points = self._strokes[-1][1]
        point: QPoint = event.position().toPoint()
        if point != points.last():
            points.append(point)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drawing:
            self._drawing = False
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(event.rect(), self.background)
        for pen, points in self._strokes:
            if points.count() > 1:
                painter.setPen(pen)
                painter.drawPolyline(points)


class ImageButtonPreview(QPushButton):
    """按运行时的状态优先级绘制铺满按钮的图片。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.images: dict[str, QPixmap] = {}

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        state = "disabled_image" if not self.isEnabled() else "pushed_image" if self.isDown() else "hot_image" if self.underMouse() else "image"
        image = self.images.get(state) or self.images.get("image")
        if image is None or image.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(self.rect(), image)
        painter.setFont(self.font())
        painter.setPen(self.palette().buttonText().color())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class ColorPickerPreview(QPushButton):
    """预览按运行窗口的位置绘制色块，颜色选择仅改变预览状态。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.color = QColor("#3399ff")
        self.allow_transparent = False
        self.clicked.connect(self._choose_color)

    def apply_color(self, value: object) -> None:
        if isinstance(value, int):
            self.color = QColor(value & 255, value >> 8 & 255, value >> 16 & 255)
            self.color.setAlpha(0 if value == -16777216 else 255)
        else:
            color = QColor(str(value))
            self.color = color if color.isValid() else QColor("#3399ff")
        self.update()

    def _choose_color(self) -> None:
        if self.allow_transparent and QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.color.setAlpha(0)
        else:
            color = QColorDialog.getColor(self.color, self, "选择颜色")
            if not color.isValid():
                return
            self.color = color
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        chip = QRect(5, 5, max(0, min(14, self.width() - 10)), max(0, self.height() - 10))
        if chip.isEmpty():
            return
        painter = QPainter(self)
        if self.color.alpha() == 0:
            painter.setPen(QColor("#808080"))
            painter.drawRect(chip.adjusted(0, 0, -1, -1))
            painter.drawLine(chip.bottomLeft(), chip.topRight())
        else:
            painter.fillRect(chip, self.color)


class AnimationPreview(QLabel):
    """显示 AVI 首帧，交互预览时按播放属性驱动媒体。"""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._player: QMediaPlayer | None = None
        self._file: Path | None = None
        self._repeat = -1
        self._playing = False
        self._interactive = False
        self._frame_ready = False
        self._transparent_background = True
        self._first_pixel: int | None = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def _ensure_player(self) -> QMediaPlayer:
        if self._player is None:
            from PySide6.QtMultimedia import QMediaPlayer, QVideoSink

            self._player = QMediaPlayer(self)
            sink = QVideoSink(self)
            self._player.setVideoSink(sink)
            sink.videoFrameChanged.connect(self._show_frame)
        return self._player

    def reset_preview(self) -> None:
        if self._player is not None and self._file is not None:
            self._player.setPosition(0)

    def _show_frame(self, frame: QVideoFrame) -> None:
        if not frame.isValid() or self._file is None:
            return
        image = frame.toImage()
        if image.isNull():
            return
        if self._first_pixel is None:
            self._first_pixel = image.pixel(0, 0) & 0xFFFFFF
        if self._transparent_background:
            # Windows AVI 控件使用首帧左上角颜色作为透明色。
            key = QColor.fromRgb(self._first_pixel)
            pixmap = QPixmap.fromImage(image.convertToFormat(QImage.Format.Format_RGB32))
            pixmap.setMask(pixmap.createMaskFromColor(key, Qt.MaskMode.MaskInColor))
        else:
            pixmap = QPixmap.fromImage(image)
        self.setPixmap(pixmap)
        self._frame_ready = True
        if self._player is not None and not self._should_play():
            self._player.pause()

    def _should_play(self) -> bool:
        return self._interactive and self._playing and self._repeat != 0

    def configure(self, path: Path | None, title: str, props: dict[str, Any]) -> None:
        self._playing = bool(props.get("playing"))
        self._repeat = _integer(props.get("repeat_count"), -1)
        centered = props.get("center_playback", True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter if centered else Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        transparent = bool(props.get("transparent_background", True))
        changed = transparent != self._transparent_background
        self._transparent_background = transparent
        if path != self._file:
            self._file = path
            self._frame_ready = False
            self._first_pixel = None
            self.setText(title)
            if path is None:
                if self._player is not None:
                    self._player.setSource(QUrl())
            else:
                self._ensure_player().setSource(QUrl.fromLocalFile(str(path)))
        elif changed and self._player is not None and self._player.videoSink() is not None:
            self._show_frame(self._player.videoSink().videoFrame())
        elif not self._frame_ready:
            self.setText(title)
        self._sync_playback()

    def set_interactive(self, enabled: bool) -> None:
        self._interactive = enabled
        self._sync_playback()

    def _sync_playback(self) -> None:
        if self._player is None or self._file is None:
            return
        if self._should_play():
            self._player.setLoops(-1 if self._repeat < 0 else max(1, self._repeat))
            self._player.play()
        elif self._frame_ready:
            self._player.pause()
        else:
            self._player.setLoops(1)
            self._player.play()


class CalendarPreview(QCalendarWidget):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.month_step = 1
        self._today = QDate.currentDate()
        self._hide_today_circle = False
        self._today_button = QToolButton(self)
        self._today_button.setObjectName("calendar_today")
        self._today_button.setAutoRaise(True)
        self._today_button.clicked.connect(self._select_today)
        self.layout().addWidget(self._today_button)
        # Qt 的月份按钮默认只翻一页，交互预览按工程记录的月数翻页。
        for name, direction in (("qt_calendar_prevmonth", -1), ("qt_calendar_nextmonth", 1)):
            button = self.findChild(QToolButton, name)
            if button is not None:
                button.clicked.disconnect()
                button.clicked.connect(lambda checked=False, step=direction: self._scroll_months(step))

    def _scroll_months(self, direction: int) -> None:
        month = QDate(self.yearShown(), self.monthShown(), 1)
        target = min(self.maximumDate(), max(self.minimumDate(), month.addMonths(direction * self.month_step)))
        self.setCurrentPage(target.year(), target.month())

    def set_today_display(self, today: QDate, hide_today: bool, hide_circle: bool) -> None:
        old = self._today
        self._today = today
        self._hide_today_circle = hide_circle
        self._today_button.setText(f"今天 {self.locale().toString(today, QLocale.FormatType.ShortFormat)}")
        self._today_button.setVisible(not hide_today)
        self.updateCell(old)
        self.updateCell(today)

    def _select_today(self) -> None:
        self.setSelectedDate(min(self.maximumDate(), max(self.minimumDate(), self._today)))

    def paintCell(self, painter: QPainter, rect: QRect, date: QDate) -> None:
        super().paintCell(painter, rect, date)
        if date == self._today and not self._hide_today_circle:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(QColor("#346fa7"), 1.3))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            circle = QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5)
            if circle.isValid():
                painter.drawRoundedRect(circle, 3, 3)
            painter.restore()


class GridCellDelegate(QStyledItemDelegate):
    """使用虚线标出空单元格，实线保留给有内容的单元格。"""

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        table = self.parent()
        if not isinstance(table, GridPreview):
            return
        empty = not index.data()
        if empty and not table.show_empty_lines:
            return
        painter.save()
        painter.setPen(QPen(table.line_color, 1, Qt.PenStyle.DotLine if empty else Qt.PenStyle.SolidLine))
        box = option.rect.adjusted(0, 0, -1, -1)
        painter.drawLine(box.bottomLeft(), box.bottomRight())
        painter.drawLine(box.topRight(), box.bottomRight())
        painter.restore()


class GridPreview(QTableWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.line_color = QColor("#c0c0c0")
        self.has_bound_source = False
        self.show_empty_lines = True
        self.auto_extend = False
        self._configuration: tuple[object, ...] | None = None
        self._base_palette = self.palette()
        self.setShowGrid(False)
        self.setItemDelegate(GridCellDelegate(self))
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.horizontalHeader().setMinimumSectionSize(1)
        self.verticalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

    def configure(self, props: dict[str, Any]) -> None:
        configuration = tuple(props.get(key) for key in (
            "columns", "rows", "current_index", "scale", "show_empty_lines", "auto_extend",
            "line_color", "background_color", "show_ruler", "disable_resize_column",
            "disable_resize_row", "enable_selection",
        ))
        if configuration == self._configuration:
            return
        self._configuration = configuration
        source = str(props.get("rows") or "")
        headers = str(props.get("columns") or "").split("|") if props.get("columns") else []
        rows = source.replace("\r\n", "\n").replace("\r", "\n").split("\n") if source else []
        scale = max(20, min(1000, _integer(props.get("scale"), 100)))
        self.show_empty_lines = bool(props.get("show_empty_lines", True))
        self.auto_extend = bool(props.get("auto_extend", False))
        palette = QPalette(self._base_palette)
        self.line_color = QColor(component_color_text(props.get("line_color", 0xC0C0C0)))
        if not self.line_color.isValid() or self.line_color.alpha() == 0:
            self.line_color = palette.color(QPalette.ColorRole.Mid)
        base = QColor(component_color_text(props.get("background_color", 0xFFFFFF)))
        if base.isValid() and base.alpha() != 0:
            palette.setColor(QPalette.ColorRole.Base, base)
        self.setPalette(palette)
        font = self.font()
        font.setPixelSize(max(1, round(14 * scale / 100)))
        self.setFont(font)
        ruler = bool(props.get("show_ruler", True))
        for header, field in ((self.horizontalHeader(), "column"), (self.verticalHeader(), "row")):
            header.setVisible(ruler)
            fixed = props.get(f"disable_resize_{field}", False)
            header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed if fixed else QHeaderView.ResizeMode.Interactive)
        self.verticalHeader().setFixedWidth(max(1, round(42 * scale / 100)))
        self.horizontalHeader().setFixedHeight(max(1, round(24 * scale / 100)))
        self.horizontalHeader().setDefaultSectionSize(max(1, round(116 * scale / 100)))
        self.verticalHeader().setDefaultSectionSize(max(1, round(22 * scale / 100)))
        self.setSelectionMode(
            QAbstractItemView.SelectionMode.ContiguousSelection if props.get("enable_selection", True)
            else QAbstractItemView.SelectionMode.SingleSelection
        )
        updates = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        try:
            self.setRowCount(0)
            self.setColumnCount(0)
            self.setColumnCount(len(headers))
            self.setHorizontalHeaderLabels(headers)
            self.setRowCount(len(rows) if headers else 0)
            for row, record in enumerate(rows if headers else ()):
                for column, text in enumerate(record.split("|")[:len(headers)]):
                    self.setItem(row, column, QTableWidgetItem(text))
            selected = _integer(props.get("current_index"), -1)
            if 0 <= selected < self.rowCount():
                self.setCurrentCell(selected, 0)
        finally:
            self.setUpdatesEnabled(updates)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() in (Qt.Key.Key_C, Qt.Key.Key_V):
            if event.key() == Qt.Key.Key_C:
                self._copy_selection()
            else:
                self._paste_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def _copy_selection(self) -> None:
        ranges = self.selectedRanges()
        if not ranges:
            return
        region = ranges[0]
        with io.StringIO(newline="") as output:
            writer = csv.writer(output, delimiter="\t")
            for row in range(region.topRow(), region.bottomRow() + 1):
                writer.writerow([
                    item.text() if (item := self.item(row, column)) else ""
                    for column in range(region.leftColumn(), region.rightColumn() + 1)
                ])
            QApplication.clipboard().setText(output.getvalue().removesuffix("\r\n"))

    def _paste_selection(self) -> None:
        text = QApplication.clipboard().text()
        if not text or len(text) > 8 * 1024 * 1024:
            return
        row, column = max(0, self.currentRow()), max(0, self.currentColumn())
        with io.StringIO(text, newline="") as source:
            values = list(csv.reader(source, delimiter="\t"))
        if not values:
            return
        if self.auto_extend:
            rows = max(self.rowCount(), row + len(values))
            columns = max(self.columnCount(), column + max(map(len, values)))
            if rows > 100_000 or columns > 4096 or rows * columns > 2_000_000:
                return
            self.setRowCount(rows)
            self.setColumnCount(columns)
        for y, record in enumerate(values[:max(0, self.rowCount() - row)], row):
            for x, value in enumerate(record[:max(0, self.columnCount() - column)], column):
                self.setItem(y, x, QTableWidgetItem(value))


_PREVIEW_WIDGETS = {
    "image_button": ImageButtonPreview,
    "shape": ShapePreview,
    "animation": AnimationPreview,
    "file_box": QListWidget,
    "date_picker": QDateEdit,
    "calendar": CalendarPreview,
    "canvas": CanvasPreview,
    "directory_box": QListWidget,
    "grid": GridPreview,
    "spin": SpinPreview,
    "hyperlink": QLabel,
    "checked_list": QListWidget,
    "tabs": QTabWidget,
    "color_picker": ColorPickerPreview,
    "drive_box": QComboBox,
    "timer": QLabel,
    "common_dialog": QLabel,
}


def create_extended_preview(component: WindowComponent, parent: QWidget) -> QWidget | None:
    factory = _PREVIEW_WIDGETS.get(component.kind)
    if factory is None:
        return None
    widget = factory(parent)
    if isinstance(widget, QDateEdit):
        widget.setCalendarPopup(True)
    elif isinstance(widget, QTabWidget):
        widget.tabBar().setFixedHeight(TAB_HEADER_HEIGHT)
    elif isinstance(widget, QLabel):
        widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def _integer(value: object, default: int = 0) -> int:
    try:
        return max(-2147483648, min(2147483647, int(str(value))))
    except (TypeError, ValueError):
        return default


def _items(value: object) -> list[str]:
    return [str(item) for item in value] if isinstance(value, (list, tuple)) else []


def _date(value: object, default: QDate) -> QDate:
    date = QDate.fromString(str(value), Qt.DateFormat.ISODate)
    return date if date.isValid() else default


def apply_extended_preview(
    widget: QWidget,
    component: WindowComponent,
    project_root: str | Path | None,
    properties: dict[str, Any],
) -> bool:
    """同步当前组件属性；文件列表在设计态按设置摘要展示。"""
    kind, props = component.kind, properties
    text = component.text
    index = _integer(props.get("current_index"), -1)
    if isinstance(widget, ShapePreview):
        widget.properties = props
        widget.update()
    elif isinstance(widget, CanvasPreview):
        widget.background = QColor(component_color_text(props.get("background_color", "#ffffff")))
        widget.pen = QPen(QColor(component_color_text(props.get("line_color", "#202124"))))
        widget.pen.setWidth(max(1, min(64, _integer(props.get("line_width"), 1))))
        widget.update()
    elif isinstance(widget, ImageButtonPreview):
        widget.setText(text)
        widget.images = {
            key: QPixmap(str(path))
            for key in ("image", "hot_image", "pushed_image", "disabled_image")
            if (path := resolve_component_image_path(props.get(key), project_root)) is not None
        }
        widget.update()
    elif isinstance(widget, ColorPickerPreview):
        widget.setText(text)
        widget.allow_transparent = bool(props.get("allow_transparent"))
        widget.apply_color(props.get("color", "#3399ff"))
    elif isinstance(widget, AnimationPreview):
        filename = str(props.get("file_path") or "")
        path = resolve_component_image_path(filename, project_root)
        widget.configure(path, Path(filename).name or "影像框", props)
    elif kind in {"timer", "common_dialog", "hyperlink"} and isinstance(widget, QLabel):
        label = {
            "timer": f"时钟  {_integer(props.get('interval'))} ms",
            "common_dialog": text or "通用对话框",
            "hyperlink": text,
        }[kind]
        widget.setText(label)
        if kind == "hyperlink":
            font = widget.font()
            font.setUnderline(True)
            widget.setFont(font)
            widget.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    elif kind in {"date_picker", "calendar"} and isinstance(widget, (QDateEdit, QCalendarWidget)):
        start = _date(props.get("minimum_date", ""), QDate(1601, 1, 1))
        end = max(start, _date(props.get("maximum_date", ""), QDate(9999, 12, 31)))
        selected = min(end, max(start, _date(props.get("date", ""), QDate.currentDate())))
        widget.setDateRange(start, end)
        if isinstance(widget, QDateEdit):
            widget.setDate(selected)
        elif isinstance(widget, CalendarPreview):
            widget.setSelectedDate(selected)
            widget.month_step = props["month_step"]
            widget.set_today_display(
                _date(props.get("today", ""), QDate.currentDate()),
                bool(props.get("hide_today", False)),
                bool(props.get("hide_today_circle", False)),
            )
            widget.setFirstDayOfWeek(Qt.DayOfWeek(props["first_day_of_week"] + 1))
            widget.setVerticalHeaderFormat(
                QCalendarWidget.VerticalHeaderFormat.ISOWeekNumbers
                if bool(props.get("show_week_numbers"))
                else QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader
            )
    elif isinstance(widget, SpinPreview):
        widget.configure(_integer(props.get("orientation")) == 1, bool(props.get("hot_track", True)))
    elif isinstance(widget, GridPreview):
        widget.configure(props)
    elif kind == "checked_list" and isinstance(widget, QListWidget):
        checked = {_integer(value, -1) for value in str(props.get("checked_indices", "")).split(",")}
        widget.clear()
        for position, item_text in enumerate(_items(props.get("items"))):
            item = QListWidgetItem(item_text, widget)
            item.setCheckState(Qt.CheckState.Checked if position in checked else Qt.CheckState.Unchecked)
        widget.setCurrentRow(index)
    elif kind == "tabs" and isinstance(widget, QTabWidget):
        titles = _items(props.get("items"))
        while widget.count() > len(titles):
            last = widget.widget(widget.count() - 1)
            widget.removeTab(widget.count() - 1)
            if last is not None:
                last.deleteLater()
        for position, title in enumerate(titles):
            if position < widget.count():
                widget.setTabText(position, title)
            else:
                widget.addTab(QWidget(), title)
        if index >= 0:
            widget.setCurrentIndex(index)
    elif kind in {"file_box", "directory_box"} and isinstance(widget, QListWidget):
        widget.clear()
        directory = resolve_component_directory(props.get("directory"), project_root)
        if directory:
            folder = QDir(directory)
            filters = QDir.Filter.Files if kind == "file_box" else QDir.Filter.Dirs
            filters |= QDir.Filter.Hidden | QDir.Filter.System | QDir.Filter.NoDotAndDotDot
            pattern = str(props.get("pattern") or "*") if kind == "file_box" else "*"
            if not any(char in pattern for char in "\\/:"):
                names = sorted(folder.entryList(["*" if pattern == "*.*" else pattern], filters))
                selected_path = resolve_component_directory(props.get("selected_path"), project_root).replace("/", "\\").casefold()
                widget.addItems(names)
                widget.setCurrentRow(next((
                    i for i, name in enumerate(names)
                    if folder.filePath(name).replace("/", "\\").casefold() == selected_path
                ), -1))
    elif kind == "drive_box" and isinstance(widget, QComboBox):
        widget.clear()
        widget.addItems([entry.absoluteFilePath().replace("/", "\\") for entry in QDir.drives()])
        selected_path = str(props.get("selected_path") or "")
        index = next(
            (i for i in range(widget.count()) if widget.itemText(i).casefold() == selected_path.casefold()),
            0 if not selected_path and widget.count() else -1,
        )
        widget.setCurrentIndex(index)
    else:
        return False
    return True
