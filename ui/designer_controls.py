"""设计器画布里与运行态外观一致的预览控件。

运行态的复选框、单选框和组合框由 DUI SDK 自绘（白底、`#9AA5B1` 细边框、
`#2F6FD0` 蓝色勾选、抗锯齿下拉箭头）。设计器原先直接用 Qt 原生控件，
两边外观差别明显。这里保留 QCheckBox / QRadioButton / QComboBox 的交互行为
（预览模式下仍可点选、展开下拉），只替换绘制，让设计态和运行态对齐。

所有尺寸与配色都取自 `lib/dui_sdk/include/dui_component_sdk.h` 的自绘实现，
改动那边时需同步这里。
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QMimeData, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QInputMethodEvent, QKeyEvent, QPainter, QPen, QPixmap, QTextCursor, QValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QRadioButton,
    QToolButton,
    QWidget,
)

# 与 dui_component_sdk.h 的 OptionSkinControl / ComboSkinControl 保持一致。
BORDER_COLOR = "#9AA5B1"
ACCENT_COLOR = "#2F6FD0"
PRESSED_COLOR = "#245FBB"
DISABLED_BORDER_COLOR = "#D8DDE3"
DISABLED_FILL_COLOR = "#F4F5F7"
DISABLED_CHECKED_FILL_COLOR = "#C9D4E3"
DISABLED_MARK_COLOR = "#F2F5F9"
DISABLED_TEXT_COLOR = "#A7A6AA"
# 运行态 ComboSkinControl 的禁用正文色取自 SDK 覆盖值，与选项类的 duilib 默认值不同。
DISABLED_COMBO_TEXT_COLOR = "#9AA5B1"
CHEVRON_COLOR = "#5A6472"
CHEVRON_DISABLED_COLOR = "#B4BCC6"
DEFAULT_TEXT_COLOR = "#202124"
DEFAULT_BACKGROUND_COLOR = "#FFFFFF"

OPTION_BOX_MIN = 9
OPTION_BOX_MAX = 18
OPTION_TEXT_GAP = 8
COMBO_TEXT_PADDING = 6
COMBO_CHEVRON_INSET = 13
# 下拉弹窗沿用 duilib CComboBodyUI 的默认外观：`#C6C7D2` 1px 边框、
# 白底、行高 22、文字左内边距 6、选中行浅蓝黑字。
POPUP_BORDER_COLOR = "#C6C7D2"
POPUP_ROW_HEIGHT = 22
POPUP_TEXT_PADDING = 6
POPUP_SELECTION_BG = "#C1E3FF"
POPUP_SELECTION_TEXT = "#000000"

def _popup_view_style(text: str, selection: str, spacing: int = 0) -> str:
    return (
        "QAbstractItemView {"
        f" background: #ffffff; color: {text};"
        f" border: 1px solid {POPUP_BORDER_COLOR}; outline: 0;"
        f" selection-background-color: {POPUP_SELECTION_BG}; selection-color: {selection}; }}"
        "QAbstractItemView::item {"
        f" height: {POPUP_ROW_HEIGHT}px; padding-left: {POPUP_TEXT_PADDING}px; margin-bottom: {spacing}px; }}"
        f"QAbstractItemView::item:selected {{ background: {POPUP_SELECTION_BG}; color: {selection}; }}"
    )


POPUP_VIEW_STYLE = _popup_view_style(DEFAULT_TEXT_COLOR, POPUP_SELECTION_TEXT)

# Qt 的 QComboBoxPrivateContainer 自带 2px 深色描边，和运行态只留一层 #C6C7D2 对不上；
# 弹窗延迟创建，只能在 showPopup 之后给容器套无边框样式。
POPUP_CONTAINER_STYLE = "QComboBoxPrivateContainer { border: 0; background: #ffffff; }"


def _color(value: QColor | str | None, fallback: str) -> QColor:
    result = QColor(str(value)) if value is not None else QColor(fallback)
    return result if result.isValid() else QColor(fallback)


def _paint_option_box(
    painter: QPainter,
    box: QRectF,
    *,
    round_shape: bool,
    checked: bool,
    enabled: bool,
    hot: bool,
) -> None:
    """按运行态的配色画出勾选框/单选框和标记。"""
    if not enabled:
        border = QColor(DISABLED_BORDER_COLOR)
        fill = QColor(DISABLED_CHECKED_FILL_COLOR if checked else DISABLED_FILL_COLOR)
        mark = QColor(DISABLED_MARK_COLOR)
    elif checked:
        border = QColor(ACCENT_COLOR)
        fill = QColor(ACCENT_COLOR)
        mark = QColor("#FFFFFF")
    else:
        border = QColor(ACCENT_COLOR if hot else BORDER_COLOR)
        fill = QColor("#FFFFFF")
        mark = QColor("#FFFFFF")

    painter.save()
    painter.setPen(QPen(border, 1.0))
    painter.setBrush(fill)
    if round_shape:
        painter.drawEllipse(box)
    else:
        painter.drawRoundedRect(box, 3.0, 3.0)
    if checked:
        painter.setPen(QPen(mark, 2.0 if box.height() >= 14 else 1.0))
        if round_shape:
            radius = box.width() / 4.0
            center = box.center()
            painter.setBrush(mark)
            painter.drawEllipse(center, radius, radius)
        else:
            points = [
                QPointF(box.left() + box.width() * 0.28, box.top() + box.height() * 0.50),
                QPointF(box.left() + box.width() * 0.45, box.top() + box.height() * 0.68),
                QPointF(box.left() + box.width() * 0.74, box.top() + box.height() * 0.31),
            ]
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(points)
    painter.restore()


def _option_extent(height: int) -> float:
    """运行态勾选框边长：控件高度减 8，夹在 9~18 像素。"""
    return float(max(OPTION_BOX_MIN, min(OPTION_BOX_MAX, height - 8)))


if TYPE_CHECKING:
    # 仅供类型检查：给 mixin 声明一个 QWidget 宿主；运行时仍是普通 object，
    # 真实控件类型由 QCheckBox / QRadioButton 提供。
    class _OptionPreviewHost(QWidget): ...
else:
    _OptionPreviewHost = object


class _OptionPreviewMixin(_OptionPreviewHost):
    """复选框/单选框共用的自绘逻辑，保留原控件的点击行为。"""

    _round_shape = False

    def _init_option_preview(self) -> None:
        self._preview_text_color = QColor(DEFAULT_TEXT_COLOR)
        self._preview_background = QColor(DEFAULT_BACKGROUND_COLOR)
        self._preview_hot = False
        self._preview_alignment = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        self.setMouseTracking(True)

    def set_preview_alignment(self, horizontal: Qt.AlignmentFlag, vertical: Qt.AlignmentFlag) -> None:
        self._preview_alignment = horizontal | vertical
        self.update()

    def apply_preview_colors(self, text_color: QColor | str | None, background: QColor | str | None) -> None:
        self._preview_text_color = _color(text_color, DEFAULT_TEXT_COLOR)
        self._preview_background = _color(background, DEFAULT_BACKGROUND_COLOR)
        self.update()

    def enterEvent(self, event) -> None:
        self._preview_hot = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._preview_hot = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        painter.fillRect(rect, self._preview_background)

        enabled = self.isEnabled()
        extent = _option_extent(self.height())
        box = QRectF(1.0, (self.height() - extent) / 2.0, extent, extent)
        _paint_option_box(
            painter,
            box,
            round_shape=self._round_shape,
            checked=self.isChecked(),
            enabled=enabled,
            hot=self._preview_hot,
        )

        text_color = self._preview_text_color if enabled else QColor(DISABLED_TEXT_COLOR)
        text_left = box.right() + OPTION_TEXT_GAP
        text_rect = QRectF(text_left, 0.0, max(0.0, self.width() - text_left - 2.0), float(self.height()))
        font = self.font()
        painter.setFont(font)
        painter.setPen(text_color)
        elided = painter.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(
            text_rect,
            self._preview_alignment,
            elided,
        )


class DesignerCheckBox(_OptionPreviewMixin, QCheckBox):
    """设计器里的复选框预览：运行态自绘外观 + Qt 原生点击行为。"""

    _round_shape = False

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._init_option_preview()


class DesignerRadioButton(_OptionPreviewMixin, QRadioButton):
    """设计器里的单选框预览：圆形自绘 + Qt 原生点击行为。"""

    _round_shape = True

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._init_option_preview()


def _initial_edit_selection(length: int, start: int | None, count: int | None, default_start: int) -> tuple[int, int]:
    if count == -1:
        return 0, length
    position = default_start if start is None else length if start == -1 else min(start, length)
    return position, min(length - position, count or 0)


_INTEGER_EDIT_LIMITS = {5: (0, 255), 6: (-32768, 32767), 7: (-2147483648, 2147483647), 8: (-(2**63), 2**63 - 1)}
_INTEGER_EDIT = re.compile(r"[+-]?[0-9]*")
_DECIMAL_EDIT = re.compile(r"[+-]?[0-9]*(?:\.[0-9]*)?")
_DATE_EDIT = re.compile(r"[0-9\-/: .年月日时分秒T]*")


def _valid_edit_input(text: str, mode: int) -> bool:
    if mode < 3:
        return True
    if mode == 11:
        return _DATE_EDIT.fullmatch(text) is not None
    decimal = mode in {4, 9, 10}
    if not (_DECIMAL_EDIT if decimal else _INTEGER_EDIT).fullmatch(text):
        return False
    if mode == 5 and text.startswith("-"):
        return False
    if text in {"", "+", "-", ".", "+.", "-."} or mode in {3, 4}:
        return True
    if mode in _INTEGER_EDIT_LIMITS:
        lower, upper = _INTEGER_EDIT_LIMITS[mode]
        digits = text.lstrip("+-").lstrip("0") or "0"
        return len(digits) <= 19 and lower <= int(("-" if text.startswith("-") else "") + digits) <= upper
    value = float(text)
    return math.isfinite(value) and (mode != 9 or abs(value) <= 3.4028234663852886e38)


class EditInputValidator(QValidator):
    def __init__(self, owner: QWidget, input_mode: int, convert_mode: int):
        super().__init__(owner)
        self.input_mode = input_mode
        self.convert_mode = convert_mode

    def validate(self, text: str, position: int) -> tuple[QValidator.State, str, int]:
        if self.convert_mode:
            convert = str.lower if self.convert_mode == 1 else str.upper
            # 保留转换后前缀的 UTF-16 长度，避免展开字符后的光标偏移。
            prefix = text.encode("utf-16-le", errors="surrogatepass")[:position * 2]
            position = len(convert(prefix.decode("utf-16-le", errors="surrogatepass")).encode(
                "utf-16-le", errors="surrogatepass",
            )) // 2
            text = convert(text)
        state = QValidator.State.Acceptable if _valid_edit_input(text, self.input_mode) else QValidator.State.Invalid
        return state, text, position


class DesignerLineEdit(QLineEdit):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_length = 0
        self._spin_mode = 0
        self._spin_minimum, self._spin_maximum = -32767, 32767
        self._spin_buttons: tuple[QToolButton, QToolButton] | None = None
        self._preview_validator: EditInputValidator | None = None
        self.textEdited.connect(self._apply_input_limit)

    def configure_input(self, input_mode: int, convert_mode: int) -> None:
        old = self._preview_validator
        self._preview_validator = EditInputValidator(self, input_mode, convert_mode) if input_mode >= 3 or convert_mode else None
        self.setValidator(self._preview_validator)
        if old is not None:
            old.deleteLater()

    def configure_spin(self, mode: int, minimum: int, maximum: int) -> None:
        self._spin_mode, self._spin_minimum, self._spin_maximum = mode, minimum, maximum
        if not self._spin_buttons and mode:
            up, down = QToolButton(self), QToolButton(self)
            self._spin_buttons = up, down
            for button, arrow, step in ((up, Qt.ArrowType.UpArrow, 1), (down, Qt.ArrowType.DownArrow, -1)):
                button.setArrowType(arrow)
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.pressed.connect(lambda value=step: self._step_spin(value))
        if self._spin_buttons:
            for button in self._spin_buttons:
                button.setVisible(bool(mode))
        self.setTextMargins(0, 0, 18 if mode else 0, 0)
        self._position_spin()

    def _position_spin(self) -> None:
        if self._spin_buttons and self._spin_mode:
            up, down = self._spin_buttons
            height, x = max(0, self.height() - 2), max(1, self.width() - 19)
            up.setGeometry(x, 1, 18, height // 2)
            down.setGeometry(x, 1 + height // 2, 18, height - height // 2)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_spin()

    def _step_spin(self, step: int) -> None:
        if self._spin_mode == 1 and not self.isReadOnly():
            try:
                current = int(self.text())
            except ValueError:
                current = 0
            current = max(-32767, min(32767, current))
            self.setText(str(max(self._spin_minimum, min(self._spin_maximum, current + step))))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self._spin_mode and event.key() in {Qt.Key.Key_Up, Qt.Key.Key_Down}:
            self._step_spin(1 if event.key() == Qt.Key.Key_Up else -1)
            event.accept()
            return
        super().keyPressEvent(event)

    def apply_preview_text(self, text: str, max_length: int) -> None:
        # 输入长度只限制后续输入，保留从工程载入的已有文本。
        self._max_length = max_length or 2147483647
        self.setMaxLength(2147483647)
        self.setText(text)
        self._apply_input_limit(text)

    def apply_preview_selection(self, start: int | None, count: int | None) -> None:
        length = self.cursorPosition()
        position, count = _initial_edit_selection(length, start, count, length)
        self.setSelection(position, count)

    def _apply_input_limit(self, text: str) -> None:
        if self.maxLength() != self._max_length:
            length = len(text.encode("utf-16-le", errors="surrogatepass")) // 2
            limit = max(self._max_length, length)
            if limit != self.maxLength():
                self.setMaxLength(limit)


class DesignerMultilineEdit(QPlainTextEdit):
    """将输入长度限制应用于键盘、粘贴和输入法提交。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_length = 0
        self._input_mode = 0
        self._convert_mode = 0
        self._text_alignment = Qt.AlignmentFlag.AlignLeft

    def configure_input(self, input_mode: int, convert_mode: int) -> None:
        self._input_mode = input_mode
        self._convert_mode = convert_mode

    def apply_preview_text(self, text: str, max_length: int) -> None:
        self.setPlainText(text)
        self._max_length = max_length
        self.apply_alignment(self._text_alignment)

    def apply_alignment(self, alignment: Qt.AlignmentFlag) -> None:
        self._text_alignment = alignment
        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        block = cursor.blockFormat()
        block.setAlignment(alignment)
        cursor.mergeBlockFormat(block)
        self.document().setModified(False)

    def apply_preview_selection(self, start: int | None, count: int | None) -> None:
        cursor = self.textCursor()
        length = self.document().characterCount() - 1
        position, count = _initial_edit_selection(length, start, count, 0)
        cursor.setPosition(position)
        cursor.setPosition(position + count, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)

    def _limit_insertion(self, text: str, replaced: int = 0, replacement_start: int = 0) -> str:
        if self._convert_mode:
            text = text.lower() if self._convert_mode == 1 else text.upper()
        cursor = self.textCursor()
        if self._input_mode >= 3:
            current = self.toPlainText().encode("utf-16-le")
            start = max(0, (cursor.selectionStart() + replacement_start) * 2)
            end = max(start, (cursor.selectionEnd() + replacement_start + replaced) * 2)
            proposed = current[:start] + text.encode("utf-16-le") + current[end:]
            if not _valid_edit_input(proposed.decode("utf-16-le", errors="replace"), self._input_mode):
                return ""
        if not self._max_length:
            return text
        size = self.document().characterCount() - 1
        selected = cursor.selectionEnd() - cursor.selectionStart()
        available = max(0, max(size, self._max_length) - size + selected + replaced)
        normalized = text.replace("\r\n", "\n")
        encoded = normalized.encode("utf-16-le")
        return normalized if len(encoded) <= available * 2 else encoded[:available * 2].decode("utf-16-le", errors="ignore")

    def insertPlainText(self, text: str) -> None:
        if limited := self._limit_insertion(text):
            super().insertPlainText(limited)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasText() and (self._max_length or self._input_mode >= 3 or self._convert_mode):
            self.insertPlainText(source.text())
        else:
            super().insertFromMimeData(source)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        text = event.text()
        is_text = text.isprintable() or text in {"\n", "\r", "\t"}
        if is_text and not self.isReadOnly() and (limited := self._limit_insertion(text)) != text:
            if limited:
                super().insertPlainText(limited)
            event.accept()
            return
        super().keyPressEvent(event)

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        text = event.commitString()
        if text:
            limited = self._limit_insertion(text, event.replacementLength(), event.replacementStart())
            if limited != text:
                edited = QInputMethodEvent(event.preeditString(), event.attributes())
                if limited:
                    edited.setCommitString(limited, event.replacementStart(), event.replacementLength())
                super().inputMethodEvent(edited)
                event.accept()
                return
        super().inputMethodEvent(event)


class DesignerComboBox(QComboBox):
    """设计器里的组合框预览：运行态白底细边框 + 抗锯齿下拉箭头。

    下拉弹窗也按运行态 ``CComboBodyUI`` 的口径上样式：白色底、``#C6C7D2``
    1px 边框、行高 22、文字左内边距 6、选中行 ``#C1E3FF`` 黑字。
    不这么做时预览模式点开下拉会是一屏 Windows 深蓝选中行。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._preview_text_color = QColor(DEFAULT_TEXT_COLOR)
        self._preview_background = QColor(DEFAULT_BACKGROUND_COLOR)
        self._preview_hot = False
        self.setMouseTracking(True)
        self._style_popup()

    def _style_popup(self) -> None:
        """给下拉列表套运行态样式；QSS 挂在 view 上才能穿透到弹窗。"""
        view = self.view()
        if view is None:
            return
        view.setStyleSheet(POPUP_VIEW_STYLE)
        view.setFrameShape(QFrame.Shape.NoFrame)

    def showPopup(self) -> None:
        """弹窗容器是延迟创建的，弹出后才把它的深色边框换成运行态的单层浅边。"""
        super().showPopup()
        container = self.view().window() if self.view() is not None else None
        if container is None or container is self or container is self.window():
            return
        container.setStyleSheet(POPUP_CONTAINER_STYLE)
        container.update()

    def apply_preview_colors(self, text_color: QColor | str | None, background: QColor | str | None, row_spacing: int = 0) -> None:
        self._preview_text_color = _color(text_color, DEFAULT_TEXT_COLOR)
        self._preview_background = _color(background, DEFAULT_BACKGROUND_COLOR)
        text = self._preview_text_color.name()
        self.view().setStyleSheet(_popup_view_style(text, text, row_spacing))
        self.update()

    def enterEvent(self, event) -> None:
        self._preview_hot = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._preview_hot = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        rect = QRectF(0.5, 0.5, float(self.width()) - 1.0, float(self.height()) - 1.0)
        if enabled:
            border = QColor(ACCENT_COLOR if self._preview_hot else BORDER_COLOR)
        else:
            border = QColor(DISABLED_BORDER_COLOR)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(self._preview_background)
        painter.drawRoundedRect(rect, 2.0, 2.0)

        chevron = QColor(CHEVRON_COLOR if enabled else CHEVRON_DISABLED_COLOR)
        if self._preview_hot and enabled:
            chevron = QColor(ACCENT_COLOR)
        center_x = self.width() - COMBO_CHEVRON_INSET
        center_y = self.height() / 2.0
        points = [
            QPointF(center_x - 4.5, center_y - 2.0),
            QPointF(center_x, center_y + 2.5),
            QPointF(center_x + 4.5, center_y - 2.0),
        ]
        painter.setPen(QPen(chevron, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPolyline(points)

        text_rect = QRectF(
            COMBO_TEXT_PADDING,
            2.0,
            max(0.0, center_x - 4.5 - 4.0 - COMBO_TEXT_PADDING),
            float(self.height()) - 4.0,
        )
        font = self.font()
        painter.setFont(font)
        painter.setPen(self._preview_text_color if enabled else QColor(DISABLED_COMBO_TEXT_COLOR))
        elided = painter.fontMetrics().elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, int(text_rect.width())
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            elided,
        )


class DesignerPicture(QLabel):
    """设计器里的图片框预览：按运行态 ``bkimage`` 的口径把图片铺满控件。

    duilib 的 ``CControlUI::PaintBkImage`` → ``CRenderEngine::DrawImage`` 把原图
    直接拉伸到控件矩形（不保持宽高比、也不裁切），所以这里同样用
    ``IgnoreAspectRatio`` 缩放，选了图片后设计态和运行态尺寸才对得上。
    没有图片时仍用占位文本，空图片框在画布上才看得见范围。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._source = QPixmap()
        self._source_path = ""
        self._placeholder = "图片"

    @property
    def image_path(self) -> str:
        """当前预览的图片绝对路径；没有图片时为空串。"""
        return self._source_path

    def has_image(self) -> bool:
        """是否已经成功加载图片。"""
        return not self._source.isNull()

    def set_image(self, path: Path | str | None, placeholder: str = "图片") -> None:
        """载入图片；文件不存在或无法解码时退回占位文本。"""
        self._placeholder = placeholder
        self._source_path = str(path) if path is not None else ""
        self._source = QPixmap(self._source_path) if self._source_path else QPixmap()
        if self._source.isNull():
            super().setPixmap(QPixmap())
            super().setText(self._placeholder)
            self.setToolTip(self._source_path or self._placeholder)
            return
        # 图片框在运行态只画图片，标签文字会盖在图片上，预览同步清空。
        super().setText("")
        self.setToolTip(self._source_path)
        self._apply_scaled_pixmap()

    def clear_image(self) -> None:
        """回到没有图片的占位状态。"""
        self.set_image(None, self._placeholder)

    def _apply_scaled_pixmap(self) -> None:
        if self._source.isNull():
            return
        target = self.contentsRect().size()
        if target.width() <= 0 or target.height() <= 0:
            return
        super().setPixmap(
            self._source.scaled(
                target,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_scaled_pixmap()
