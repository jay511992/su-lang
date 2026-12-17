"""主题系统：双套调色板完整性、QSS 渲染、持久化回环与语义色一致性。"""

from __future__ import annotations

import re
from dataclasses import fields

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette

from model.editor_settings import EditorSettings
from ui import themes

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _palette_colors(palette: themes.ThemePalette) -> list[str]:
    return [getattr(palette, field.name) for field in fields(themes.ThemePalette)]


def test_palettes_all_fields_are_valid_hex_colors():
    for theme_id in themes.theme_ids():
        palette = themes.palette_for(theme_id)
        for field in fields(themes.ThemePalette):
            value = getattr(palette, field.name)
            assert _HEX_COLOR.match(value), f"{theme_id}.{field.name}={value!r} 不是合法十六进制颜色"


def test_palette_field_sets_match_between_themes():
    dark_values = _palette_colors(themes.DARK_PALETTE)
    light_values = _palette_colors(themes.LIGHT_PALETTE)
    assert len(dark_values) == len(light_values)
    assert dark_values != light_values


def test_render_stylesheet_has_no_placeholder_and_covers_controls():
    for palette in (themes.DARK_PALETTE, themes.LIGHT_PALETTE):
        qss = themes.render_stylesheet(palette)
        assert "${" not in qss
        for selector in (
            "QMainWindow", "QPushButton", "QLineEdit", "QPlainTextEdit", "QTabWidget",
            "QScrollBar", "QTableWidget", "QHeaderView", "QMenu", "QToolBar",
            "QStatusBar", "QToolTip", "QComboBox", "QSplitter", "QTreeWidget",
            "QListWidget", "QDockWidget", "QLabel", "QCheckBox",
        ):
            assert selector in qss, f"样式表缺少选择器 {selector}"


def test_render_stylesheet_uses_palette_colors():
    qss = themes.render_stylesheet(themes.LIGHT_PALETTE)
    assert themes.LIGHT_PALETTE.window_bg in qss
    assert themes.LIGHT_PALETTE.text in qss
    assert themes.LIGHT_PALETTE.accent in qss


def test_render_stylesheet_assets_paths_are_posix():
    qss = themes.render_stylesheet(themes.DARK_PALETTE)
    assert "url(" in qss  # 下拉箭头沿用 SVG 资源，路径使用正斜杠
    assert "\\" not in qss


def test_theme_id_save_load_roundtrip(tmp_path):
    settings_path = tmp_path / "test_settings.ini"
    store = QSettings(str(settings_path), QSettings.Format.IniFormat)
    themes.save_theme_id(themes.LIGHT_THEME, store)
    store.sync()
    loaded = themes.load_theme_id(store)
    assert loaded == themes.LIGHT_THEME


def test_theme_id_unknown_falls_back_to_dark(tmp_path):
    settings_path = tmp_path / "test_settings.ini"
    store = QSettings(str(settings_path), QSettings.Format.IniFormat)
    store.beginGroup(themes.THEME_GROUP)
    store.setValue(themes.THEME_KEY, "not-a-theme")
    store.endGroup()
    store.sync()
    assert themes.load_theme_id(store) == themes.DARK_THEME


def test_apply_theme_sets_widget_palette(qapp):
    from PySide6.QtWidgets import QWidget

    widget = QWidget()
    palette = themes.apply_theme(widget, themes.LIGHT_THEME)
    assert palette is themes.LIGHT_PALETTE
    window_color = widget.palette().color(QPalette.ColorRole.Window).name()
    assert window_color.lower() == themes.LIGHT_PALETTE.panel_bg.lower()
    assert themes.current_theme_id() == themes.LIGHT_THEME
    assert themes.current_palette() is themes.LIGHT_PALETTE
    themes.apply_theme(widget, themes.DARK_THEME)
    assert themes.current_theme_id() == themes.DARK_THEME
    widget.deleteLater()


def test_is_dark_palette(qapp):
    from PySide6.QtWidgets import QWidget

    widget = QWidget()
    themes.apply_theme(widget, themes.DARK_THEME)
    assert themes.is_dark_palette(widget)
    themes.apply_theme(widget, themes.LIGHT_THEME)
    assert not themes.is_dark_palette(widget)
    widget.deleteLater()


def test_editor_defaults_follow_theme_and_match_roundtrip():
    for theme_id in themes.theme_ids():
        defaults = themes.editor_defaults(theme_id)
        settings = EditorSettings()
        for name in defaults:
            assert hasattr(settings, name), f"EditorSettings 缺少字段 {name}"
        assert themes.editor_colors_match_defaults(
            EditorSettings(**defaults), theme_id
        ), f"{theme_id} 默认编辑器配色应当识别为默认值"


def test_editor_colors_custom_not_followed():
    defaults = themes.editor_defaults(themes.DARK_THEME)
    custom = dict(defaults)
    custom["editor_background"] = "#ffffff"
    settings = EditorSettings(**custom)
    assert not themes.editor_colors_match_defaults(settings, themes.DARK_THEME)


def test_with_editor_overrides_appends_editor_colors():
    style = EditorSettings()
    merged = themes.with_editor_overrides(themes.DARK_THEME, "", style)
    assert style.editor_background in merged
    assert "QPlainTextEdit" in merged
    assert "QTableWidget" in merged
    assert "QHeaderView::section" in merged


def test_semantic_colors_switch_by_theme():
    from dataclasses import fields as dc_fields

    dark = themes.semantic_colors(themes.DARK_THEME)
    light = themes.semantic_colors(themes.LIGHT_THEME)
    assert dark.popup_bg != light.popup_bg
    for semantic in (dark, light):
        for field in dc_fields(semantic):
            value = getattr(semantic, field.name)
            assert _HEX_COLOR.match(value)
    themes.set_current_semantic(themes.LIGHT_THEME)
    assert themes.current_semantic() is light
    assert themes.current_theme_id() == themes.LIGHT_THEME
    themes.set_current_semantic(themes.DARK_THEME)
    assert themes.current_semantic() is dark


def test_popup_text_contrast_is_readable(qapp):
    """弹窗前景与背景明暗差足够，避免选中态文字不可读。"""
    for theme_id in themes.theme_ids():
        semantic = themes.semantic_colors(theme_id)
        bg = QColor(semantic.popup_selected)
        fg = QColor(semantic.popup_text)
        assert abs(bg.lightness() - fg.lightness()) >= 40, (
            f"{theme_id} 弹窗文字与选中背景对比不足"
        )


def test_replace_palette_derives_theme():
    derived = themes.replace_palette(themes.DARK_PALETTE, window_bg="#000000")
    assert derived.window_bg == "#000000"
    assert derived.panel_bg == themes.DARK_PALETTE.panel_bg


def test_icon_glyphs_have_dual_theme_colors():
    from ui import icons

    categories = {category for category, _ in icons._GLYPHS.values()}
    for theme_id in themes.theme_ids():
        palette_colors = icons._CATEGORY_COLORS[theme_id]
        for category in categories:
            color = palette_colors[category]
            assert _HEX_COLOR.match(color), f"{theme_id} 图标类别 {category} 颜色非法"

    # 浅色分类色比暗色对应色更深一档，保证浅灰/白底可读。
    for category in categories:
        dark = QColor(icons._CATEGORY_COLORS[themes.DARK_THEME][category])
        light = QColor(icons._CATEGORY_COLORS[themes.LIGHT_THEME][category])
        assert light.lightness() < dark.lightness(), f"浅色图标类别 {category} 对比度不足"
    # 浅底下不能保留纯白图标（与灰底/白底融为一体）。
    light_white = QColor(icons._CATEGORY_COLORS[themes.LIGHT_THEME]["white"])
    assert light_white.lightness() < 240
    # 浅色图标对浅灰底的 WCAG 对比度不低于图形阈值 3.0。
    def _relative_luminance(q: QColor) -> float:
        def lin(c: float) -> float:
            c /= 255
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = (lin(x) for x in (q.red(), q.green(), q.blue()))
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    bg_l = _relative_luminance(QColor("#f3f3f3"))
    for category in categories:
        fg_l = _relative_luminance(QColor(icons._CATEGORY_COLORS[themes.LIGHT_THEME][category]))
        contrast = (max(fg_l, bg_l) + 0.05) / (min(fg_l, bg_l) + 0.05)
        assert contrast >= 3.0, f"浅色图标类别 {category} 前背景对比度不足 {contrast:.2f}"


def test_icon_glyph_placeholder_resolves():
    from ui import icons

    for name, (category, glyph) in icons._GLYPHS.items():
        color = icons._CATEGORY_COLORS[themes.LIGHT_THEME][category]
        resolved = glyph.replace("{C}", color)
        assert "{C}" not in resolved, f"图标 {name} 存在未替换的颜色占位"


def test_completion_category_colors_theme_aware():
    categories = ["函数", "类型", "参数", "系统关键词", "支持库常量", "组件属性"]
    for category in categories:
        dark = QColor(themes.completion_category_color(themes.DARK_THEME, category))
        light = QColor(themes.completion_category_color(themes.LIGHT_THEME, category))
        assert _HEX_COLOR.match(dark.name())
        assert _HEX_COLOR.match(light.name())
        # 浅色语法色应比暗色更深一档，保证白底可读。
        assert light.lightness() < dark.lightness(), f"类别 {category} 浅色对比度不足"
    # 未知类别回退到函数色，不抛错。
    fallback = themes.completion_category_color(themes.LIGHT_THEME, "不存在类别")
    assert _HEX_COLOR.match(fallback)


def test_main_menu_is_compact_and_groups_commands(qtbot):
    from PySide6.QtWidgets import QMenu, QStyle

    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    bar = window.menuBar()
    menus = {action.text().split("(")[0]: action.menu() for action in bar.actions()}
    assert tuple(menus) == ("文件", "编辑", "视图", "项目", "构建", "调试", "工具", "帮助")

    def commands(menu):
        for action in menu.actions():
            if not action.isSeparator():
                assert not action.icon().isNull()
                if action.menu() is not None:
                    yield from commands(action.menu())
                else:
                    yield action

    actions = [action for menu in menus.values() for action in commands(menu)]
    assert len(set(actions)) == len(actions)
    assert all(action.text() != "全部保存" for action in actions)
    assert window.environment_action in menus["项目"].actions()
    assert window.export_cpp_action in menus["文件"].actions()
    assert window.cancel_build_action in menus["构建"].actions()
    assert window.save_as_action.shortcut().toString() == "Ctrl+Shift+S"

    file_menu = menus["文件"]
    comparison = QMenu(window)
    comparison.addAction(window.save_action)
    file_menu.ensurePolished()
    comparison.ensurePolished()
    icon_metric = QStyle.PixelMetric.PM_SmallIconSize
    assert file_menu.style().pixelMetric(icon_metric, None, file_menu) == 14
    row = file_menu.actionGeometry(window.save_action)
    assert 16 <= row.height() <= 22
    assert row.height() < comparison.actionGeometry(window.save_action).height()


def test_main_menu_actions_follow_project_and_debug_state(qtbot, monkeypatch):
    from types import SimpleNamespace

    from debug.session import DebugState
    from model.project_templates import create_project
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    assert not window.save_action.isEnabled() and not window.evaluate_action.isEnabled()
    window._activate_project_document(window.project_service.create(create_project("window", "菜单测试")))
    assert window.new_form_action.isEnabled()
    assert window.close_page_action.isEnabled()
    window.open_dll_declarations()
    assert window.close_page_action.isEnabled() and window.next_page_action.isEnabled()
    window.show_startup_page()
    assert not window.close_page_action.isEnabled()
    with monkeypatch.context() as patch:
        patch.setattr(window, "_build_task_active", True)
        window._update_debug_actions()
        assert window.cancel_build_action.isEnabled() and not window.build_action.isEnabled()
    with monkeypatch.context() as patch:
        patch.setattr(window, "debug_session", SimpleNamespace(state=DebugState.STOPPED))
        window._update_debug_actions()
        assert all(action.isEnabled() for action in (window.continue_debug_action, window.evaluate_action, window.set_value_action))
        assert not window.run_action.isEnabled()
    window._update_debug_actions()
    assert not window.cancel_build_action.isEnabled() and not window.set_value_action.isEnabled()


def test_stylesheet_uses_theme_specific_arrow_assets():
    dark_qss = themes.render_stylesheet(themes.DARK_PALETTE)
    light_qss = themes.render_stylesheet(themes.LIGHT_PALETTE)
    assert "chevron_down.svg" in dark_qss and "table_dropdown.svg" in dark_qss
    assert "chevron_down_light.svg" in light_qss and "table_dropdown_light.svg" in light_qss

