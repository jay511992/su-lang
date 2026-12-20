"""设计面板与原生 DUI 宿主的绘制、布局和故障回退。"""

import sys
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

from compiler.designer_scene import encode_scene, native_components, physical_form
from model.project_templates import create_project
from model.window_form import (
    BUILTIN_COMPONENT_KEYS,
    WindowComponent,
    WindowForm,
    component_definition,
    isolated_component_definitions,
    register_component_definition,
)
from modules.loader import ModuleLoader
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.dui_designer import HOST
from ui.form_designer import FormDesignerPage

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def controls():
    with isolated_component_definitions():
        ModuleLoader().discover([ROOT / "lib"])
        yield


def test_scene_uses_runtime_styles_and_relative_geometry(controls):
    parent = WindowComponent(kind="groupbox", x=16, y=24, width=220, height=160)
    child = WindowComponent(kind="button", parent_id=parent.id, x=26, y=56, width=120, height=32,
                            text='甲&乙"丙', properties={"visible": False})
    form = WindowForm(components=[parent, child])
    data = encode_scene(form, None, mapping="test")
    assert b'pos="10,32,130,64"' in data and b'bordercolor="#FF9AA5B1"' in data
    assert '甲&amp;乙&quot;丙'.encode() in data
    assert data != encode_scene(form, None, mapping="test", interactive=True)
    assert child.properties["visible"] is False
    form.width = form.height = 10000
    with pytest.raises(ValueError, match="画布"):
        encode_scene(form, None, mapping="test")


@pytest.fixture
def page(qtbot, controls):
    if sys.platform != "win32" or not HOST.is_file():
        pytest.skip("未生成 Windows DUI 设计宿主")
    document = ProjectDocument(create_project("window", "实时预览"))
    editor = FormEditor(document, document.program.forms[0].id)
    editor.add_component("button", 16, 24, 120, 32)
    widget = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(widget)
    widget.show()
    qtbot.waitUntil(lambda: not widget.canvas.dui.image.isNull(), timeout=5000)
    yield widget
    widget.close()


def test_live_drag_property_undo_delete_and_recovery(qtbot, page):
    canvas = page.canvas
    dui = canvas.dui
    key = next(iter(canvas.items))
    item = canvas.items[key]
    assert item.preview.isHidden()
    scale = canvas.devicePixelRatioF()
    assert canvas.grab().toImage().pixelColor(round(16 * scale), round(24 * scale)).alpha() == 255
    old = dui.image.copy()
    process = dui.process
    canvas._begin_interaction(key, "move")
    for x in range(8, 81, 8):
        canvas._preview_group_move(key, x, 0)
    qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
    assert dui.process is process and not dui.failed
    assert dui.image.pixelColor(96, 24) == old.pixelColor(16, 24)
    assert dui.image.pixelColor(16, 24) != old.pixelColor(16, 24)
    assert item.geometry() == QRect(16, 24, 120, 32)
    canvas._commit_group_move(key)
    assert item.x() == 96
    assert page.document.undo()
    page.refresh_from_document()
    qtbot.waitUntil(lambda: dui.image == old)
    assert page.editor.update_component(key, text="新内容")
    page.refresh_from_document()
    qtbot.waitUntil(lambda: dui.image != old and not dui.image.isNull())
    assert page.editor.remove_component(key)
    page.refresh_from_document()
    qtbot.waitUntil(lambda: dui.process is None)
    assert dui.image.isNull() and dui.mapping is None
    assert page.document.undo()
    page.refresh_from_document()
    qtbot.waitUntil(lambda: not dui.image.isNull())
    dui.process.kill()
    qtbot.waitUntil(lambda: dui.failed)
    assert canvas.items[key].preview.isVisible()
    assert dui.process is None and dui.mapping is None
    page.hide()
    page.show()
    qtbot.waitUntil(lambda: not dui.image.isNull())
    assert not dui.failed


def test_designer_matrix_and_mode_switch(qtbot, page):
    form = page.editor.form
    form.width, form.height = 960, 660
    form.components = [
        WindowComponent(kind=key, name=key, x=10 + i % 5 * 190, y=10 + i // 5 * 105, width=175, height=80)
        for i, key in enumerate(sorted(BUILTIN_COMPONENT_KEYS))
    ]
    page.refresh_from_document()
    dui = page.canvas.dui
    qtbot.waitUntil(lambda: dui.image.size() == page.canvas.size() and not dui.pending and not dui.expected)
    assert not dui.failed
    page.set_preview_mode(True)
    if QGuiApplication.platformName() == "windows":
        qtbot.waitUntil(lambda: dui.surface is not None and dui.surface.isVisible())
    else:
        qtbot.waitUntil(lambda: dui.process is None)
    page.set_preview_mode(False)
    qtbot.waitUntil(lambda: not dui.image.isNull())
    page.hide()
    assert dui.process is None and dui.mapping is None


def test_relative_picture_and_container_drag(qtbot, page, tmp_path):
    from PySide6.QtGui import QImage

    image = QImage(32, 32, QImage.Format.Format_RGB32)
    image.fill(0xFF20C050)
    assert image.save(str(tmp_path / "图.png"))
    page.document.path = tmp_path / "项目.suproj"
    group = page.editor.add_component("groupbox", 32, 96, 200, 150)
    picture = page.editor.add_component("picture", 64, 144, 32, 32, parent_id=group)
    page.editor.update_component(picture, properties={"image": "图.png"})
    page.refresh_from_document()
    canvas = page.canvas
    dui = canvas.dui
    qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
    assert dui.image.pixelColor(75, 156).name() == "#20c050"
    canvas._begin_interaction(group, "move")
    canvas._preview_group_move(group, 64, 0)
    qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
    assert dui.image.pixelColor(139, 156).name() == "#20c050"
    assert page.editor.form.find_component(picture).x == 64
    canvas._commit_group_move(group)
    assert page.editor.form.find_component(picture).x == 128


@pytest.mark.parametrize("scale", [1.25, 1.5, 1.75, 2.0])
def test_scaled_scene_preserves_edges_and_model(controls, scale):
    group = WindowComponent(kind="groupbox", x=11, y=17, width=230, height=180)
    left = WindowComponent(kind="edit", x=13, y=51, width=67, parent_id=group.id)
    right = WindowComponent(kind="button", x=80, y=51, width=103, parent_id=group.id)
    form = WindowForm(width=500, height=500, components=[group, left, right])
    before = form.to_dict()
    result = physical_form(form, scale)
    parent, first, second = result.components
    assert first.x + first.width == second.x == int(80 * scale)
    assert result.width == result.height == int(500 * scale)
    assert f'pos="{first.x - parent.x},{first.y - parent.y},'.encode() in encode_scene(
        result, None, mapping="", interactive=True,
    )
    assert form.to_dict() == before


def test_mixed_controls_keep_independent_native_groups(qtbot, page):
    register_component_definition(replace(component_definition("label"), key="extra_display", module_id="extra"))
    form = page.editor.form
    button = form.components[0]
    group = WindowComponent(kind="groupbox", x=32, y=96, width=240, height=144)
    extra = WindowComponent(kind="extra_display", parent_id=group.id, x=48, y=128)
    label = WindowComponent(kind="label", parent_id=group.id, x=48, y=176)
    form.components.extend([group, extra, label])
    assert native_components(form.components) == {button.id}
    overlap = WindowComponent(kind="button", x=48, y=128, z_order=5)
    assert native_components([*form.components, overlap]) == {button.id}
    page.refresh_from_document()
    canvas = page.canvas
    dui = canvas.dui
    qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
    assert not dui.failed and dui.native_ids == {button.id}
    assert canvas.items[button.id].preview.isHidden()
    assert all(canvas.items[c.id].preview.isVisible() for c in (group, label, extra))
    page.set_preview_mode(True)
    if QGuiApplication.platformName() == "windows":
        qtbot.waitUntil(lambda: dui.surface is not None and dui.surface.isVisible())
        assert not dui.surface.mask().contains(canvas.items[extra.id].geometry().center())
        assert dui.surface.mask().contains(canvas.items[button.id].geometry().center())
        process = dui.process
        extra.text = "外部标签修改"
        page.refresh_from_document()
        qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
        assert dui.process is process and canvas.items[extra.id].preview.isVisible()
    page.set_preview_mode(False)
    form.components.remove(extra)
    page.refresh_from_document()
    qtbot.waitUntil(lambda: dui.native_ids == {button.id, group.id, label.id})
    assert canvas.items[label.id].preview.isHidden()


@pytest.mark.skipif(sys.platform != "win32", reason="检查真实 Windows 子窗口")
def test_native_editor_scaled_input(qtbot, page):
    if QGuiApplication.platformName() != "windows":
        pytest.skip("离屏模式无原生子窗口")
    import ctypes
    from ctypes.wintypes import RECT

    # 原生输入使用定向窗口消息，避免桌面指针落入测试窗口。
    page.move(-4000, -4000)
    control_id = page.editor.add_component("edit", 231, 101, 173, 36)
    page.refresh_from_document()
    page.set_preview_mode(True)
    dui = page.canvas.dui
    qtbot.waitUntil(lambda: dui.surface is not None and dui.surface.isVisible())
    user = ctypes.windll.user32
    parent = int(dui.surface.winId())
    host = user.FindWindowExW(parent, 0, "SuDuiDesigner", None)
    assert host and user.IsWindowVisible(host)
    box = RECT()
    assert user.GetClientRect(host, ctypes.byref(box))
    scale = page.canvas.devicePixelRatioF()
    assert abs(box.right - page.canvas.width() * scale) <= 1
    assert abs(box.bottom - page.canvas.height() * scale) <= 1
    # 点击编辑框右端，未缩放时该点会落在控件以外。
    pos = (round(118 * scale) << 16) | round(390 * scale)
    assert user.PostMessageW(host, 0x0201, 1, pos)
    assert user.PostMessageW(host, 0x0202, 0, pos)
    # duilib 先创建 HWND，再设置初值并显示，须等待初始化完成再写入。
    qtbot.waitUntil(lambda: bool(user.IsWindowVisible(user.FindWindowExW(host, 0, "EditWnd", None))))
    edit = user.FindWindowExW(host, 0, "EditWnd", None)
    assert user.GetWindowRect(edit, ctypes.byref(box))
    user.MapWindowPoints(0, host, ctypes.byref(box), 2)
    assert 230 * scale <= box.left < 244 * scale and 390 * scale < box.right <= 405 * scale
    assert 100 * scale <= box.top < box.bottom <= 138 * scale
    assert user.SendMessageTimeoutW(edit, 0x000C, 0, "中文预览", 2, 500, None)
    text = ctypes.create_unicode_buffer(64)
    assert user.SendMessageTimeoutW(edit, 0x000D, 64, text, 2, 500, None)
    assert text.value == "中文预览"
    process = dui.process
    page.refresh_from_document()
    qtbot.waitUntil(lambda: not dui.pending and not dui.expected)
    assert dui.process is process
    text.value = ""
    assert user.SendMessageTimeoutW(edit, 0x000D, 64, text, 2, 500, None)
    assert text.value == "中文预览"
    assert page.editor.update_component(control_id, text="正式内容")
    page.refresh_from_document()
    qtbot.waitUntil(lambda: dui.process is not process and not dui.pending and not dui.expected)
    assert not dui.failed and dui.surface.isVisible()
    page.set_preview_mode(False)
    assert page.editor.form.find_component(control_id).text == "正式内容"


def test_grid_origin_and_control_clipping(qtbot, page):
    canvas = page.canvas
    image = canvas.grab().toImage()
    scale = canvas.devicePixelRatioF()
    step = round(8 * scale)
    assert image.pixelColor(step, step).name() == "#d4d4d4"
    assert image.pixelColor(0, step) == image.pixelColor(step + 3, step)
    assert image.pixelColor(3 * step, 4 * step) == canvas.dui.image.pixelColor(24, 32)
    partial = canvas.grab(QRect(4, 4, 12, 12)).toImage()
    offset = round(4 * scale)
    assert partial.pixelColor(offset, offset) == image.pixelColor(step, step)
