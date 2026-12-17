"""设计器画布预览的自绘外观回归。

运行态的复选框/单选框/组合框由 DUI SDK 自绘（白底、``#9AA5B1`` 细边框、
``#2F6FD0`` 蓝色勾选与抗锯齿下拉箭头）。设计器预览改用自绘子类后，这里锁定
「类型映射 + 关键配色 + 交互行为未丢」三件事，避免以后又退回 Qt 原生外观。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QCheckBox, QComboBox, QRadioButton

from model.window_form import WindowComponent
from ui.designer_controls import (
    ACCENT_COLOR,
    BORDER_COLOR,
    CHEVRON_COLOR,
    DISABLED_TEXT_COLOR,
    POPUP_BORDER_COLOR,
    POPUP_SELECTION_BG,
    POPUP_SELECTION_TEXT,
    DesignerCheckBox,
    DesignerComboBox,
    DesignerRadioButton,
)
from ui.form_designer import (
    PREVIEW_BORDER_COLOR,
    PREVIEW_DISABLED_TEXT,
    PREVIEW_SELECTION_BG,
    _preview_style,
    create_component_preview,
)


def _render(widget) -> QImage:
    widget.resize(160, 26)
    image = QImage(widget.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("#FFFFFF"))
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    return image


def _count_color(image: QImage, hex_color: str, tolerance: int = 6) -> int:
    target = QColor(hex_color)
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if (
                abs(pixel.red() - target.red()) <= tolerance
                and abs(pixel.green() - target.green()) <= tolerance
                and abs(pixel.blue() - target.blue()) <= tolerance
            ):
                count += 1
    return count


def test_preview_widgets_are_self_drawn_subclasses(qapp) -> None:
    """复选框/单选框/组合框预览必须走自绘子类，交互类仍是 Qt 原生。"""
    checkbox = create_component_preview(WindowComponent(kind="checkbox", name="复选框1"), None)
    radio = create_component_preview(WindowComponent(kind="radio", name="单选框1"), None)
    combo = create_component_preview(
        WindowComponent(kind="combo", name="组合框1", properties={"items": ["甲", "乙", "丙"]}), None
    )
    try:
        assert isinstance(checkbox, DesignerCheckBox)
        assert isinstance(radio, DesignerRadioButton)
        assert isinstance(combo, DesignerComboBox)
        # 自绘只替换绘制，不改变可交互类型（预览模式仍要能点选/展开）。
        assert isinstance(checkbox, QCheckBox)
        assert isinstance(radio, QRadioButton)
        assert isinstance(combo, QComboBox)
        assert [combo.itemText(i) for i in range(combo.count())] == ["甲", "乙", "丙"]
    finally:
        for widget in (checkbox, radio, combo):
            widget.deleteLater()


def test_checkbox_preview_uses_runtime_colors(qapp) -> None:
    """未选中只有边框色，选中才出现主题蓝，且不能残留 QSS 绘制出的色块。"""
    checked = create_component_preview(
        WindowComponent(kind="checkbox", name="复选框2", properties={"checked": True}), None
    )
    unchecked = create_component_preview(WindowComponent(kind="checkbox", name="复选框3"), None)
    try:
        assert checked.isChecked() is True
        unchecked_image = _render(unchecked)
        checked_image = _render(checked)
        assert _count_color(unchecked_image, ACCENT_COLOR) == 0
        assert _count_color(checked_image, ACCENT_COLOR) > 20
        # 自绘方框内部必须是纯白，而不是 QSS 的灰底。
        assert unchecked_image.pixelColor(10, 13).name().lower() == "#ffffff"
    finally:
        checked.deleteLater()
        unchecked.deleteLater()


def test_option_preview_honors_theme_colors(qapp) -> None:
    """组件的 text_color / background_color 要透传给自绘，不被 QSS 覆盖。"""
    component = WindowComponent(
        kind="checkbox",
        name="复选框4",
        properties={"text_color": "#FF0000", "background_color": "#EEEEEE"},
    )
    widget = create_component_preview(component, None)
    try:
        widget.apply_preview_colors("#00AA00", "#EEEEEE")
        image = _render(widget)
        assert image.pixelColor(0, 0).name().lower() == "#eeeeee"
        assert image.pixelColor(120, 2).name().lower() == "#eeeeee"
        assert _count_color(image, "#00AA00") > 0
    finally:
        widget.deleteLater()


def test_disabled_preview_text_and_box_are_grey(qapp) -> None:
    """禁用态不能再出现主题蓝，文字灰与运行态一致。"""
    widget = create_component_preview(
        WindowComponent(kind="checkbox", name="复选框5", properties={"checked": True, "enabled": False}),
        None,
    )
    try:
        image = _render(widget)
        assert _count_color(image, ACCENT_COLOR) == 0
        assert _count_color(image, DISABLED_TEXT_COLOR, tolerance=12) > 0
    finally:
        widget.deleteLater()


def test_combo_preview_draws_border_and_chevron(qapp) -> None:
    """组合框预览要有边框和下拉箭头，否则和编辑框分不出来。"""
    widget = create_component_preview(
        WindowComponent(kind="combo", name="组合框2", properties={"items": ["甲"]}), None
    )
    try:
        image = _render(widget)
        assert image.pixelColor(0, image.height() // 2).name().lower() == BORDER_COLOR.lower()
        chevron = _count_color(image, CHEVRON_COLOR, tolerance=40)
        assert chevron > 0
    finally:
        widget.deleteLater()


def test_option_preview_keeps_click_interaction(qapp) -> None:
    """自绘不能吃掉点击：预览模式下点一下仍要切换选中态。"""
    widget = create_component_preview(WindowComponent(kind="radio", name="单选框2"), None)
    try:
        assert widget.isChecked() is False
        widget.click()
        assert widget.isChecked() is True
    finally:
        widget.deleteLater()

def test_preview_style_matches_runtime_theme() -> None:
    """除自绘三类外的预览控件也要用运行态的浅边框与浅蓝选中行。

    这些色值来自 ``all_v7.png`` 的实机采样：边框 ``#9AA5B1``、选中行
    ``#C1E3FF`` + 黑字、禁用文字 ``#A7A6AA``。历史上用的是更深的 ``#7a7a7a``
    边框和 Windows 深蓝 ``#0078d7`` 选中行，和运行态差得很明显。
    """
    for kind in ("button", "listbox", "picture"):
        style = _preview_style(kind, {})
        assert PREVIEW_BORDER_COLOR in style, kind
        assert "#7a7a7a" not in style.lower(), kind
        assert "#0078d7" not in style.lower(), kind
    for multiline, selector in ((False, "QLineEdit"), (True, "QPlainTextEdit")):
        style = _preview_style("edit", {"allow_multiline": multiline})
        assert style.startswith(f"{selector}#FormPreviewWidget")
        assert "border: 1px solid #a0a0a0" in style
    listbox_style = _preview_style("listbox", {})
    assert PREVIEW_SELECTION_BG in listbox_style
    assert "::item:selected" in listbox_style
    button_style = _preview_style("button", {})
    assert PREVIEW_DISABLED_TEXT in button_style
    # 禁用按钮保持常态底色（运行态禁用只改文字色，不改底/边）。
    assert "background: #eeeeee" not in button_style.lower()

def test_combo_popup_view_is_styled_like_runtime_list(qapp) -> None:
    """下拉列表要套运行态 CComboBodyUI 的口径：浅边框、22 行高、浅蓝选中行。"""
    from ui.designer_controls import POPUP_VIEW_STYLE

    combo = DesignerComboBox()
    try:
        style = combo.view().styleSheet()
        assert style == POPUP_VIEW_STYLE
        for token in (POPUP_BORDER_COLOR, POPUP_SELECTION_BG, POPUP_SELECTION_TEXT, "height: 22px", "padding-left: 6px"):
            assert token in style, token
    finally:
        combo.deleteLater()


def test_combo_popup_opens_without_dark_container_frame(qapp) -> None:
    """弹出后弹窗容器不能再留 Qt 自带的 2px 深色描边，行高要是 22。"""
    from ui.designer_controls import POPUP_CONTAINER_STYLE

    combo = DesignerComboBox()
    combo.resize(200, 26)
    combo.addItems(["甲", "乙", "丙"])
    combo.setCurrentIndex(1)
    try:
        combo.showPopup()
        qapp.processEvents()
        container = combo.view().window()
        if container is combo or not container.isVisible():
            pytest.skip("当前平台无法真实弹出组合框下拉")
        assert container.styleSheet() == POPUP_CONTAINER_STYLE
    finally:
        combo.hidePopup()
        combo.deleteLater()


def _write_solid_png(path: Path, width: int, height: int, color: str) -> str:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.save(str(path), "PNG")
    return str(path)


def test_picture_preview_renders_selected_image(qapp, tmp_path) -> None:
    """图片框选了图片后必须显示图片，而不是继续显示“图片”占位文字。"""
    from ui.designer_controls import DesignerPicture

    image_path = _write_solid_png(tmp_path / "resources" / "dot.png", 12, 8, "#FF8800")
    component = WindowComponent(
        kind="picture",
        name="图片框1",
        text="图片",
        properties={"image": "resources/dot.png"},
    )
    widget = create_component_preview(component, None, tmp_path)
    try:
        assert isinstance(widget, DesignerPicture)
        assert widget.has_image() is True
        assert widget.image_path == image_path
        rendered = _render(widget)
        # 边框 1px + 图片整幅拉伸：取中心点确认铺满的是图片颜色。
        center = rendered.pixelColor(rendered.width() // 2, rendered.height() // 2)
        assert abs(center.red() - 0xFF) <= 8
        assert abs(center.green() - 0x88) <= 8
        assert abs(center.blue() - 0x00) <= 8
    finally:
        widget.deleteLater()


def test_picture_preview_falls_back_to_placeholder(qapp, tmp_path) -> None:
    """没有图片或文件丢失时保留占位文字，空图片框在画布上仍看得见范围。"""
    from ui.designer_controls import DesignerPicture

    component = WindowComponent(kind="picture", name="图片框2", text="图片")
    widget = create_component_preview(component, None, tmp_path)
    try:
        assert isinstance(widget, DesignerPicture)
        assert widget.has_image() is False
        assert widget.text() == "图片"
    finally:
        widget.deleteLater()

    missing = WindowComponent(
        kind="picture", name="图片框3", text="图片", properties={"image": "resources/没有这张图.png"}
    )
    widget = create_component_preview(missing, None, tmp_path)
    try:
        assert isinstance(widget, DesignerPicture)
        assert widget.has_image() is False
        assert widget.text() == "图片"
    finally:
        widget.deleteLater()

