"""IDE 界面主题：浅色（经典模式）与暗色两套完整配色及样式表生成。

主题由三部分组成：

1. :class:`ThemePalette`——调色板，覆盖 Qt 控件树上所有可见颜色；
2. :func:`render_stylesheet`——把调色板渲染成完整 QSS，精确到每个控件；
3. :func:`apply_theme`——把 QPalette 和样式表应用到窗口，并持久化主题选择。

窗体设计器里模拟生成程序外观的颜色（Windows 标题栏、组件预览等）不属于
IDE 主题，仍由 ``form_designer``/``designer_controls`` 固定定义。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QWidget

from model.editor_settings import EditorSettings
from storage.user_settings import create_user_settings

THEME_GROUP = "interface"
THEME_KEY = "theme"
LIGHT_THEME = "light"
DARK_THEME = "dark"

_THEME_NAMES = {
    LIGHT_THEME: "浅色（经典）",
    DARK_THEME: "深色（暗色）",
}


def theme_display_name(theme_id: str) -> str:
    return _THEME_NAMES.get(theme_id, theme_id)


def theme_ids() -> tuple[str, ...]:
    return tuple(_THEME_NAMES)


@dataclass(frozen=True, slots=True)
class ThemePalette:
    """一套主题的全部界面颜色。

    字段按控件类别分组：窗口/面板背景、文字层级、强调与选中、输入框、
    滚动条、启动页、设计器和诊断输出。所有字段都是 ``#RRGGBB``。
    """

    # 顶层背景
    window_bg: str
    panel_bg: str
    toolbar_bg: str
    content_bg: str
    alt_row_bg: str
    # 边框与分隔
    border: str
    border_light: str
    separator: str
    # 3D 立体边框：亮边（上/左）与暗边（下/右）；暗色主题两色相同，等同单色边框
    edge_highlight: str
    edge_shadow: str
    # 文字
    text: str
    text_bright: str
    text_muted: str
    text_subtle: str
    text_disabled: str
    # 强调 / 选中 / 悬停
    accent: str
    accent_hover_bg: str
    accent_hover_border: str
    accent_primary: str
    accent_primary_hover: str
    accent_indicator: str
    selection_bg: str
    selection_fg: str
    item_hover_bg: str
    # 输入框
    input_bg: str
    input_border: str
    input_focus_border: str
    input_focus_bg: str
    # 按钮
    button_bg: str
    button_border: str
    button_hover_bg: str
    button_hover_border: str
    # 标签页
    tab_bg: str
    tab_selected_bg: str
    tab_hover_bg: str
    tab_text: str
    # 滚动条
    scrollbar_bg: str
    scrollbar_handle: str
    scrollbar_handle_hover: str
    # 表格
    gridline: str
    header_bg: str
    header_text: str
    # 提示
    tooltip_bg: str
    tooltip_border: str
    tooltip_text: str
    # 启动页
    startup_bg: str
    startup_panel_bg: str
    startup_border: str
    startup_card_bg: str
    startup_card_border: str
    startup_card_hover_bg: str
    startup_card_hover_border: str
    startup_selection_bg: str
    startup_accent: str
    startup_text: str
    startup_text_muted: str
    # 选项对话框 / 侧栏列表
    option_list_bg: str
    option_list_border: str
    option_list_hover: str
    # 设计器画布留白
    designer_canvas_bg: str
    # 输出与诊断
    output_error_text: str
    output_error_bg: str
    pending_text: str
    # 调用属性面板
    call_card_bg: str
    call_card_border: str
    call_text: str
    call_param: str
    call_type: str
    call_help: str
    call_input_border: str
    call_input_hover_border: str
    # 编辑器语义色（跟随主题默认值，用户可在选项里覆盖）
    editor_background: str
    editor_foreground: str
    line_number_background: str
    line_number_foreground: str
    current_line_background: str
    editor_selection_background: str
    editor_selection_foreground: str
    cursor_color: str
    # 语法色
    keyword_color: str
    function_color: str
    type_color: str
    string_color: str
    number_color: str
    comment_color: str
    constant_color: str
    variable_color: str
    global_variable_color: str


DARK_PALETTE = ThemePalette(
    window_bg="#1e1e1e",
    panel_bg="#252526",
    toolbar_bg="#2d2d30",
    content_bg="#1e1e1e",
    alt_row_bg="#29292b",
    border="#3c3c3c",
    border_light="#454549",
    separator="#333337",
    edge_highlight="#505054",
    edge_shadow="#505054",
    text="#d4d4d4",
    text_bright="#ffffff",
    text_muted="#929298",
    text_subtle="#a9a9ae",
    text_disabled="#727272",
    accent="#094771",
    accent_hover_bg="#3a3d41",
    accent_hover_border="#53565b",
    accent_primary="#0e639c",
    accent_primary_hover="#1177bb",
    accent_indicator="#569cd6",
    selection_bg="#094771",
    selection_fg="#ffffff",
    item_hover_bg="#2a2d2e",
    input_bg="#313135",
    input_border="#454549",
    input_focus_border="#569cd6",
    input_focus_bg="#20252c",
    button_bg="#343438",
    button_border="#505054",
    button_hover_bg="#414147",
    button_hover_border="#727278",
    tab_bg="#2d2d30",
    tab_selected_bg="#1e1e1e",
    tab_hover_bg="#37373d",
    tab_text="#a9a9ae",
    scrollbar_bg="#1e1e1e",
    scrollbar_handle="#454548",
    scrollbar_handle_hover="#606065",
    gridline="#363639",
    header_bg="#2d2d30",
    header_text="#a5a5aa",
    tooltip_bg="#333337",
    tooltip_border="#5b5b60",
    tooltip_text="#eeeeee",
    startup_bg="#181a1f",
    startup_panel_bg="#20242c",
    startup_border="#343a46",
    startup_card_bg="#20242b",
    startup_card_border="#3b4350",
    startup_card_hover_bg="#252c35",
    startup_card_hover_border="#4da3d8",
    startup_selection_bg="#174d73",
    startup_accent="#4fc1ff",
    startup_text="#e7edf5",
    startup_text_muted="#929298",
    option_list_bg="#202024",
    option_list_border="#3c3c40",
    option_list_hover="#303035",
    designer_canvas_bg="#202124",
    output_error_text="#f0b5a8",
    output_error_bg="#402b29",
    pending_text="#d7ba7d",
    call_card_bg="#202024",
    call_card_border="#3c4149",
    call_text="#e4e7eb",
    call_param="#9cdcfe",
    call_type="#4ec9b0",
    call_help="#a0a6b1",
    call_input_border="#494e57",
    call_input_hover_border="#697383",
    editor_background="#1e1e1e",
    editor_foreground="#d4d4d4",
    line_number_background="#1e1e1e",
    line_number_foreground="#858585",
    current_line_background="#2a2d2e",
    editor_selection_background="#094771",
    editor_selection_foreground="#ffffff",
    cursor_color="#00e5ff",
    keyword_color="#c586c0",
    function_color="#4fc1ff",
    type_color="#4ec9b0",
    string_color="#ce9178",
    number_color="#b5cea8",
    comment_color="#6a9955",
    constant_color="#d7ba7d",
    variable_color="#9cdcfe",
    global_variable_color="#4fc1ff",
)

LIGHT_PALETTE = ThemePalette(
    # VS Code Light+ 清爽浅色：白/浅灰底、细边框、蓝色强调、浅蓝选中深字。
    window_bg="#f3f3f3",
    panel_bg="#f3f3f3",
    toolbar_bg="#f3f3f3",
    content_bg="#ffffff",
    alt_row_bg="#f7f7f7",
    border="#e0e0e0",
    border_light="#c8c8c8",
    separator="#e5e5e5",
    edge_highlight="#ffffff",
    edge_shadow="#d0d0d0",
    text="#1f1f1f",
    text_bright="#000000",
    text_muted="#6e6e6e",
    text_subtle="#555555",
    text_disabled="#999999",
    accent="#007acc",
    accent_hover_bg="#e8f2fb",
    accent_hover_border="#007acc",
    accent_primary="#007acc",
    accent_primary_hover="#1a8ad4",
    accent_indicator="#007acc",
    selection_bg="#add6ff",
    selection_fg="#1f1f1f",
    item_hover_bg="#e8e8e8",
    input_bg="#ffffff",
    input_border="#c8c8c8",
    input_focus_border="#007acc",
    input_focus_bg="#ffffff",
    button_bg="#f3f3f3",
    button_border="#c8c8c8",
    button_hover_bg="#e8e8e8",
    button_hover_border="#a6a6a6",
    tab_bg="#f3f3f3",
    tab_selected_bg="#ffffff",
    tab_hover_bg="#e8e8e8",
    tab_text="#1f1f1f",
    scrollbar_bg="#f3f3f3",
    scrollbar_handle="#c2c2c2",
    scrollbar_handle_hover="#a6a6a6",
    gridline="#e5e5e5",
    header_bg="#f3f3f3",
    header_text="#333333",
    tooltip_bg="#f5f5f5",
    tooltip_border="#c8c8c8",
    tooltip_text="#1f1f1f",
    startup_bg="#f3f3f3",
    startup_panel_bg="#f3f3f3",
    startup_border="#e0e0e0",
    startup_card_bg="#ffffff",
    startup_card_border="#e0e0e0",
    startup_card_hover_bg="#f0f7fc",
    startup_card_hover_border="#007acc",
    startup_selection_bg="#add6ff",
    startup_accent="#007acc",
    startup_text="#1f1f1f",
    startup_text_muted="#6e6e6e",
    option_list_bg="#ffffff",
    option_list_border="#c8c8c8",
    option_list_hover="#e8e8e8",
    designer_canvas_bg="#f3f3f3",
    output_error_text="#a31515",
    output_error_bg="#fbe9e9",
    pending_text="#8f6b00",
    call_card_bg="#ffffff",
    call_card_border="#e0e0e0",
    call_text="#1f1f1f",
    call_param="#007acc",
    call_type="#267f99",
    call_help="#6e6e6e",
    call_input_border="#c8c8c8",
    call_input_hover_border="#007acc",
    editor_background="#ffffff",
    editor_foreground="#1f1f1f",
    line_number_background="#f3f3f3",
    line_number_foreground="#8c8c8c",
    current_line_background="#f5f5f5",
    editor_selection_background="#add6ff",
    editor_selection_foreground="#1f1f1f",
    cursor_color="#1f1f1f",
    keyword_color="#0000ff",
    function_color="#000080",
    type_color="#267f99",
    string_color="#a31515",
    number_color="#098658",
    comment_color="#008000",
    constant_color="#8f6b00",
    variable_color="#1f1f1f",
    global_variable_color="#1f1f1f",
)

_PALETTES = {
    LIGHT_THEME: LIGHT_PALETTE,
    DARK_THEME: DARK_PALETTE,
}


def palette_for(theme_id: str) -> ThemePalette:
    return _PALETTES.get(theme_id, DARK_PALETTE)


def editor_defaults(theme_id: str) -> dict[str, str]:
    """主题对应的编辑器默认配色；用户自定义后不再跟随主题。"""
    p = palette_for(theme_id)
    return {
        "editor_background": p.editor_background,
        "editor_foreground": p.editor_foreground,
        "line_number_background": p.line_number_background,
        "line_number_foreground": p.line_number_foreground,
        "current_line_background": p.current_line_background,
        "selection_background": p.editor_selection_background,
        "selection_foreground": p.editor_selection_foreground,
        "table_background": p.editor_background,
        "table_foreground": p.editor_foreground,
        "table_grid": p.gridline,
        "table_header_background": p.panel_bg,
        "table_header_foreground": p.text_subtle,
        "table_selection_background": p.selection_bg,
        "table_selection_foreground": p.selection_fg,
        "cursor_color": p.cursor_color,
        "text_color": p.editor_foreground,
        "keyword_color": p.keyword_color,
        "flow_command_color": p.keyword_color,
        "system_function_color": p.function_color,
        "user_function_color": p.function_color,
        "builtin_type_color": p.type_color,
        "user_type_color": p.type_color,
        "library_function_color": p.function_color,
        "library_type_color": p.type_color,
        "function_color": p.function_color,
        "operator_color": p.editor_foreground,
        "constant_color": p.constant_color,
        "parameter_color": p.variable_color,
        "local_variable_color": p.variable_color,
        "global_variable_color": p.global_variable_color,
        "member_variable_color": p.variable_color,
        "component_color": p.variable_color,
        "assembly_color": p.type_color,
        "string_color": p.string_color,
        "number_color": p.number_color,
        "comment_color": p.comment_color,
        "flow_line_color": "#ffb000" if theme_id == DARK_THEME else "#c77a02",
    }


# 补全候选类别 → 调色板语法色字段；两主题各自取对应可读色。
_COMPLETION_CATEGORY_FIELD = {
    "系统语法": "keyword_color",
    "系统关键词": "keyword_color",
    "内置类型": "type_color",
    "数据类型": "type_color",
    "支持库类型": "type_color",
    "类型": "type_color",
    "程序集": "type_color",
    "组件实例": "type_color",
    "支持库函数": "function_color",
    "组件方法": "function_color",
    "类方法": "function_color",
    "项目符号": "function_color",
    "函数": "function_color",
    "支持库常量": "constant_color",
    "参数": "variable_color",
    "局部变量": "variable_color",
    "全局变量": "variable_color",
    "成员变量": "variable_color",
    "组件属性": "variable_color",
    "类成员": "variable_color",
}


def completion_category_color(theme_id: str, category: str) -> str:
    """补全候选类别在当前主题下的语法色。"""
    palette = palette_for(theme_id)
    field = _COMPLETION_CATEGORY_FIELD.get(str(category))
    return getattr(palette, field) if field else palette.function_color


def detail_type_color(theme_id: str) -> str:
    """详情卡片中数据类型着色（与类型语法色同源）。"""
    return palette_for(theme_id).type_color


def editor_colors_match_defaults(settings: EditorSettings, theme_id: str) -> bool:
    """判断编辑器配色是否仍等于某主题默认（用于切换主题时跟随）。"""
    defaults = editor_defaults(theme_id)
    values = settings.to_dict()
    return all(str(values.get(name)) == value for name, value in defaults.items())


def load_theme_id(settings: QSettings | None = None) -> str:
    store = settings if settings is not None else create_user_settings()
    store.beginGroup(THEME_GROUP)
    try:
        value = str(store.value(THEME_KEY, DARK_THEME) or DARK_THEME).strip().casefold()
    finally:
        store.endGroup()
    return value if value in _PALETTES else DARK_THEME


def save_theme_id(theme_id: str, settings: QSettings | None = None) -> None:
    if theme_id not in _PALETTES:
        raise ValueError(f"未知主题：{theme_id}")
    store = settings if settings is not None else create_user_settings()
    store.beginGroup(THEME_GROUP)
    try:
        store.setValue(THEME_KEY, theme_id)
    finally:
        store.endGroup()
    store.sync()


def build_palette(palette: ThemePalette) -> QPalette:
    """生成 Qt 控件使用的 QPalette（未受 QSS 覆盖的控件由它兜底）。"""
    qt_palette = QPalette()
    role_colors = (
        (QPalette.ColorRole.Window, palette.panel_bg),
        (QPalette.ColorRole.WindowText, palette.text),
        (QPalette.ColorRole.Base, palette.content_bg),
        (QPalette.ColorRole.AlternateBase, palette.alt_row_bg),
        (QPalette.ColorRole.Text, palette.text),
        (QPalette.ColorRole.Button, palette.button_bg),
        (QPalette.ColorRole.ButtonText, palette.text),
        (QPalette.ColorRole.Highlight, palette.accent),
        (QPalette.ColorRole.HighlightedText, palette.selection_fg),
        (QPalette.ColorRole.PlaceholderText, palette.text_muted),
        (QPalette.ColorRole.ToolTipBase, palette.tooltip_bg),
        (QPalette.ColorRole.ToolTipText, palette.tooltip_text),
        (QPalette.ColorRole.Link, palette.accent_indicator),
    )
    for role, color in role_colors:
        qt_palette.setColor(role, QColor(color))
    qt_palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(palette.text_disabled)
    )
    qt_palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(palette.text_disabled)
    )
    qt_palette.setColor(
        QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(palette.text_disabled)
    )
    return qt_palette


def render_stylesheet(palette: ThemePalette, assets_dir: Path | str | None = None) -> str:
    """把调色板渲染成覆盖全部 UI 控件的 QSS。"""
    p = palette
    assets = Path(assets_dir).as_posix() if assets_dir else (Path(__file__).parent / "assets").as_posix()
    dark = QColor(palette.window_bg).lightness() < 135
    chevron_file = "chevron_down.svg" if dark else "chevron_down_light.svg"
    table_file = "table_dropdown.svg" if dark else "table_dropdown_light.svg"
    chevron = f'url("{assets}/{chevron_file}")'
    table_arrow = f'url("{assets}/{table_file}")'
    close_file = "tab_close.svg" if dark else "tab_close_light.svg"
    suffix = "" if dark else "_light"
    tab_close = f'url("{assets}/{close_file}")'
    sections = [
        f"""/* 顶层窗口与通用文字 */
QMainWindow {{ background: {p.window_bg}; }}
QWidget {{ color: {p.text}; }}
QDialog {{ background: {p.panel_bg}; }}
QGroupBox {{ border: 1px solid {p.border_light}; margin-top: 12px; padding: 14px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; }}""",
        f"""/* 菜单栏与弹出菜单 */
QMenuBar, QStatusBar {{ background: {p.panel_bg}; }}
QMenuBar {{ border-bottom: 1px solid {p.border}; }}
QMenuBar::item {{ padding: 5px 10px; background: transparent; }}
QMenuBar::item:selected, QMenu::item:selected {{ background: {p.accent}; color: {p.selection_fg}; }}
QMenu {{ background: {p.panel_bg}; border: 1px solid {p.border_light}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px; border-radius: 3px; }}
QMenu::item:selected {{ background: {p.accent}; color: {p.selection_fg}; }}
QMenu::item:disabled {{ color: {p.text_disabled}; }}
QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px; }}
QMenuBar#MainMenuBar::item {{ padding: 3px 8px; }}
QMenu#MainCommandMenu {{ padding: 2px; icon-size: 14px; }}
QMenu#MainCommandMenu::item {{ padding: 2px 14px 2px 4px; border-radius: 2px; }}
QMenu#MainCommandMenu::icon {{ width: 14px; height: 14px; margin: 0; }}
QMenu#MainCommandMenu::separator {{ margin: 2px 5px; }}
QMenu#MainCommandMenu::right-arrow {{ subcontrol-origin: padding; subcontrol-position: center right; margin-right: 3px; }}""",
        f"""/* 工具栏与工具按钮 */
QToolBar {{ background: {p.toolbar_bg}; border: 0; border-bottom: 1px solid {p.border}; spacing: 3px; padding: 4px; }}
QToolBar::separator {{ background: {p.border_light}; width: 1px; margin: 4px 6px; }}
QToolBar#MainToolbar, QToolBar#DebugToolbar {{ spacing: 1px; padding: 2px 3px; }}
QToolBar#MainToolbar::separator, QToolBar#DebugToolbar::separator {{ margin: 3px 1px; }}
QToolBar#MainToolbar QToolButton, QToolBar#DebugToolbar QToolButton {{ padding: 2px 2px; }}
QToolBar#MainToolbar QToolButton[popupMode="1"], QToolBar#DebugToolbar QToolButton[popupMode="1"] {{ padding-right: 18px; }}
QToolBar#MainToolbar QToolButton::menu-button, QToolBar#DebugToolbar QToolButton::menu-button {{ subcontrol-origin: padding; subcontrol-position: top right; width: 14px; border-left: 1px solid {p.border_light}; }}
QToolBar#MainToolbar QToolButton::menu-button:hover, QToolBar#DebugToolbar QToolButton::menu-button:hover {{ background: {p.accent_hover_bg}; }}
QToolBar#MainToolbar QToolButton::menu-arrow, QToolBar#DebugToolbar QToolButton::menu-arrow {{ image: {chevron}; width: 8px; height: 5px; }}
QToolBar#DebugToolbar QComboBox {{ padding: 1px 4px; min-height: 18px; combobox-popup: 0; }}
QToolBar#DebugToolbar QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: top right; width: 20px; border-left: 1px solid {p.border_light}; }}
QToolBar#DebugToolbar QComboBox::down-arrow {{ image: {chevron}; width: 8px; height: 5px; }}
QToolBar#DebugToolbar QComboBox QAbstractItemView::item {{ padding: 3px 6px; }}
QToolBar QComboBox {{ padding: 2px 6px; min-height: 20px; border-radius: 0; }}
QToolBar QLabel {{ padding: 0 5px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 0; padding: 4px 7px; }}
QToolButton:hover, QToolButton:checked {{ background: {p.accent_hover_bg}; border-color: {p.accent_hover_border}; }}
QToolButton:disabled {{ color: {p.text_disabled}; }}
QToolButton[objectName^="DiagnosticFilter_"] {{ padding: 2px 8px; border: 1px solid transparent; border-radius: 0; }}
QToolButton[objectName^="DiagnosticFilter_"]:checked {{ background: {p.accent}; color: {p.selection_fg}; border-color: {p.accent_indicator}; }}
QToolButton[objectName^="DiagnosticFilter_"]:unchecked {{ color: {p.text_muted}; }}
QWidget#OutputTabActions {{ background: {p.panel_bg}; }}
QWidget#OutputTabActions QToolButton {{ padding-top: 2px; padding-bottom: 2px; }}""",
        f"""/* 普通按钮 */
QPushButton {{ background: {p.button_bg}; border: 1px solid {p.button_border}; border-radius: 0; padding: 5px 12px; }}
QPushButton:hover {{ background: {p.button_hover_bg}; border-color: {p.button_hover_border}; }}
QPushButton:pressed {{ background: {p.button_hover_bg}; border-color: {p.button_hover_border}; }}
QPushButton:disabled {{ color: {p.text_disabled}; }}
QPushButton#PrimaryButton {{ background: {p.accent_primary}; border-color: {p.accent_primary}; color: white; }}
QPushButton#PrimaryButton:hover {{ background: {p.accent_primary_hover}; }}
QDialogButtonBox QPushButton {{ min-width: 72px; }}
QCheckBox, QRadioButton {{ spacing: 5px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; }}
QCheckBox::indicator {{ border: 1px solid {p.input_border}; background: {p.input_bg}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; image: url("{assets}/check_mark.svg"); }}
QCheckBox::indicator:disabled {{ border-color: {p.border}; }}
QCheckBox::indicator:checked:disabled {{ background: {p.text_disabled}; }}
QRadioButton::indicator {{ border: 1px solid {p.input_border}; border-radius: 7px; background: {p.input_bg}; }}
QRadioButton::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; }}""",
        f"""/* 输入控件 */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {p.input_bg}; color: {p.text}; border: 1px solid {p.input_border}; border-radius: 0; padding: 4px 6px; min-height: 18px; selection-background-color: {p.selection_bg}; selection-color: {p.selection_fg}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-top: 1px solid {p.input_focus_border}; border-left: 1px solid {p.input_focus_border}; border-right: 1px solid {p.input_focus_border}; border-bottom: 1px solid {p.input_focus_border}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {p.text_disabled}; background: {p.panel_bg}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{ image: {chevron}; width: 8px; height: 5px; }}
QComboBox QAbstractItemView {{ background: {p.panel_bg}; color: {p.text}; selection-background-color: {p.selection_bg}; selection-color: {p.selection_fg}; border: 1px solid {p.border_light}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 16px; border: 0; background: transparent; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover {{ background: {p.accent_hover_bg}; }}
QPlainTextEdit, QTextEdit {{ background: {p.content_bg}; color: {p.text}; border: 0; selection-background-color: {p.selection_bg}; selection-color: {p.selection_fg}; padding: 6px; }}
QPlainTextEdit#CodeEditor {{ padding: 6px 2px; }}
QSlider::groove:horizontal {{ height: 4px; background: {p.border}; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {p.accent_primary}; }}
QProgressBar {{ background: {p.panel_bg}; border: 1px solid {p.border}; text-align: center; color: {p.text}; }}
QProgressBar::chunk {{ background: {p.accent_primary}; }}""",
        f"""/* 树、表、列表 */
QTreeWidget, QTableWidget, QListWidget {{ background: {p.panel_bg}; alternate-background-color: {p.alt_row_bg}; color: {p.text}; border: 0; outline: none; selection-background-color: {p.selection_bg}; selection-color: {p.selection_fg}; }}
QTreeWidget::item {{ height: 25px; padding-left: 2px; }}
QTreeWidget::item:hover {{ background: {p.item_hover_bg}; }}
QTreeWidget::item:selected {{ background: {p.selection_bg}; color: {p.selection_fg}; }}
QTreeWidget#ProjectTree::item {{ height: 24px; padding-left: 1px; padding-right: 4px; }}
QTableWidget {{ gridline-color: {p.gridline}; }}
QListWidget::item:hover {{ background: {p.item_hover_bg}; }}
QListWidget::item:selected {{ background: {p.selection_bg}; color: {p.selection_fg}; }}
QHeaderView::section {{ background: {p.header_bg}; color: {p.header_text}; border: 0; border-right: 1px solid {p.border}; border-bottom: 1px solid {p.border}; padding: 6px; }}
QToolBar#ProjectToolbar {{ background: {p.panel_bg}; border: 0; padding: 0; spacing: 2px; }}
QToolBar#ProjectToolbar QToolButton {{ padding: 3px 5px; }}
QLineEdit#ProjectSearch {{ background: {p.input_bg}; }}""",
        f"""/* 停靠面板与分割条 */
QDockWidget {{ background: {p.panel_bg}; color: {p.text}; }}
QDockWidget::title {{ background: {p.toolbar_bg}; padding: 6px 8px; border-bottom: 1px solid {p.border}; font-weight: 600; }}
QDockWidget::close-button, QDockWidget::float-button {{ padding: 0; border: none; }}
QDockWidget::close-button {{ image: url("{assets}/dock_close{suffix}.svg"); }}
QDockWidget::float-button {{ image: url("{assets}/dock_float{suffix}.svg"); }}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {{ background: {p.accent_hover_bg}; }}
QMainWindow::separator {{ background: {p.separator}; width: 4px; height: 4px; }}
QMainWindow::separator:hover {{ background: {p.accent_indicator}; }}
QSplitter::handle {{ background: {p.separator}; }}
QSplitter::handle:hover {{ background: {p.accent_indicator}; }}""",
        f"""/* 标签页 */
QTabWidget::pane {{ border: 0; background: {p.window_bg}; }}
QTabBar {{ background: {p.panel_bg}; }}
QTabBar::tab {{ background: {p.tab_bg}; color: {p.tab_text}; padding: 6px 12px; border: 1px solid {p.border}; border-bottom: 0; margin-right: 1px; }}
QTabBar::tab:selected {{ background: {p.tab_selected_bg}; color: {p.text_bright}; }}
QTabBar::tab:hover:!selected {{ background: {p.tab_hover_bg}; }}
QTabBar::tab:top:selected {{ border-top: 2px solid {p.accent_indicator}; }}
QTabBar::tab:bottom:selected {{ border-bottom: 2px solid {p.accent_indicator}; }}
QTabWidget#WorkspaceTabs QTabBar::tab {{ min-width: 0; padding-left: 4px; padding-right: 4px; }}
QTabWidget#CodeTabs QTabBar::tab {{ padding: 1px 7px; min-height: 16px; }}
QTabWidget#CodeTabs QTabBar::close-button,
QTabWidget#CodeTabs QTabBar::close-button:hover,
QTabWidget#CodeTabs QTabBar::close-button:pressed {{ image: {tab_close}; width: 12px; height: 12px; border: 0; background: transparent; }}
QToolButton#HomeTabButton {{ background: {p.tab_bg}; border: 0; border-right: 1px solid {p.panel_bg}; padding: 2px 7px; }}
QToolButton#HomeTabButton:hover {{ background: {p.tab_hover_bg}; }}
QToolButton#HomeTabButton:pressed {{ background: {p.accent}; color: {p.selection_fg}; }}""",
        f"""/* 滚动条 */
QScrollBar:vertical {{ background: {p.scrollbar_bg}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {p.scrollbar_handle}; min-height: 24px; margin: 2px; }}
QScrollBar:horizontal {{ background: {p.scrollbar_bg}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {p.scrollbar_handle}; min-width: 24px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {p.scrollbar_handle_hover}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollArea {{ background: {p.content_bg}; border: 0; }}""",
        f"""/* 状态栏与提示 */
QStatusBar {{ border-top: 1px solid {p.border}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ padding: 3px 7px; color: {p.text_subtle}; }}
QToolTip {{ background: {p.tooltip_bg}; color: {p.tooltip_text}; border: 1px solid {p.tooltip_border}; padding: 4px; }}
QLabel#MutedLabel, QLabel#PanelHint, QLabel#RuntimeLabel {{ color: {p.text_muted}; }}
QLabel#PanelHint {{ padding: 4px 0; }}
QLabel#PendingNotice {{ color: {p.pending_text}; }}
QLabel#DiagnosticCount {{ color: {p.text_subtle}; padding: 0 4px; }}
QLabel#EditorError {{ color: {p.output_error_text}; background: {p.output_error_bg}; padding: 6px 10px; }}""",
        f"""/* 工作区面板与编辑器骨架 */
QWidget#CodeModes {{ background: {p.panel_bg}; border-top: 1px solid {p.border}; }}
QWidget#WorkspacePanel, QWidget#PropertyPanel, QWidget#LibraryPanel, QWidget#OutputPanel {{ background: {p.panel_bg}; }}
QWidget#EmptyEditor {{ background: {p.window_bg}; }}
QLabel#EmptyTitle {{ font-size: 19px; color: {p.text}; }}
QLabel#PropertyTitle {{ font-size: 14px; color: {p.keyword_color}; font-weight: 600; }}
QWidget#StructuredCodeContent, QWidget#RoutineBlock, QScrollArea#StructuredCodeEditor {{ background: {p.content_bg}; }}
QWidget#FormToolboxPanel {{ background: {p.panel_bg}; border-right: 1px solid {p.separator}; }}
QScrollArea#FormDesignerScrollArea, QScrollArea#FormDesignerScrollArea > QWidget > QWidget {{ background: {p.designer_canvas_bg}; }}
QScrollArea#FormPropertyScrollArea, QScrollArea#FormPropertyScrollArea > QWidget > QWidget {{ background: {p.panel_bg}; }}""",
        f"""/* 结构表 */
QTableView#StructureTable {{ background: {p.content_bg}; color: {p.text}; border: 1px solid {p.border_light}; gridline-color: {p.border_light}; outline: none; selection-background-color: {p.selection_bg}; selection-color: {p.selection_fg}; }}
QTableView#StructureTable QHeaderView::section, QTableView#StructureTable QHeaderView::section:hover, QTableView#StructureTable QHeaderView::section:pressed, QTableView#StructureTable QHeaderView::section:checked {{ background: {p.panel_bg}; color: {p.text_subtle}; font-weight: normal; padding: 3px 6px; border-right: 1px solid {p.border_light}; border-bottom: 1px solid {p.border_light}; }}
QTableView#StructureTable QHeaderView::section:last, QTableView#StructureTable QHeaderView::section:only-one {{ border-right: 0; }}
QTableView#StructureTable QLineEdit, QTableView#StructureTable QComboBox {{ background: {p.content_bg}; border: 0; border-radius: 0; padding: 0; min-height: 0; }}
QTableView#StructureTable QComboBox::down-arrow {{ image: {table_arrow}; width: 8px; height: 5px; }}""",
        f"""/* 调用属性面板 */
QScrollArea#CallPropertyScrollArea, QWidget#CallPropertyContent {{ background: {p.panel_bg}; border: 0; }}
QLabel#CallSectionHeading {{ color: {p.call_text}; font-size: 13px; font-weight: 600; padding: 2px 0; }}
QLabel#CallParameterName {{ color: {p.call_param}; font-weight: 600; }}
QLabel#CallParameterType {{ color: {p.call_type}; font-size: 11px; }}
QLabel#CallParameterHelp, QLabel#CallInfoCaption {{ color: {p.call_help}; font-size: 11px; }}
QLineEdit#CallArgumentInput {{ background: {p.content_bg}; color: {p.call_text}; border: 1px solid {p.call_input_border}; border-radius: 0; padding: 6px 8px; min-height: 20px; }}
QLineEdit#CallArgumentInput:hover {{ border-color: {p.call_input_hover_border}; }}
QLineEdit#CallArgumentInput:focus {{ background: {p.input_focus_bg}; border-color: {p.input_focus_border}; }}
QFrame#CallInfoCard {{ background: {p.call_card_bg}; border: 1px solid {p.call_card_border}; border-radius: 0; }}
QLabel#CallSource {{ color: {p.call_type}; }}
QLabel#CallDescription {{ color: {p.call_text}; }}""",
        f"""/* 选项对话框 */
QDialog#BuildEnvironmentDialog {{ background: {p.panel_bg}; }}
QDialog#BuildEnvironmentDialog QPlainTextEdit {{ border: 1px solid {p.border_light}; }}
QDialog#BuildEnvironmentDialog QTabWidget::pane {{ border: 1px solid {p.border}; }}
QDialog#EditorOptionsDialog {{ background: {p.panel_bg}; }}
QLabel#OptionsHeading {{ color: {p.text_bright}; font-size: 18px; font-weight: 600; }}
QLabel#OptionsPageTitle {{ color: {p.text_bright}; font-size: 16px; font-weight: 600; padding-bottom: 2px; }}
QListWidget#OptionsCategories {{ background: {p.option_list_bg}; border: 1px solid {p.option_list_border}; outline: none; padding: 4px; }}
QListWidget#OptionsCategories::item {{ padding: 9px 10px; border-radius: 0; }}
QListWidget#OptionsCategories::item:selected {{ background: {p.selection_bg}; color: {p.selection_fg}; }}
QListWidget#OptionsCategories::item:hover:!selected {{ background: {p.option_list_hover}; }}
QTextEdit#EditorFontPreview {{ background: {p.content_bg}; border: 1px solid {p.border_light}; padding: 6px; color: {p.text}; }}
QListWidget#SyntaxColorItems {{ background: {p.option_list_bg}; border: 1px solid {p.border_light}; outline: none; }}
QListWidget#SyntaxColorItems::item {{ padding: 5px 8px; }}
QListWidget#SyntaxColorItems::item:selected {{ background: {p.selection_bg}; color: {p.selection_fg}; }}""",
        f"""/* 启动页 */
QWidget#StartupPage {{ background: {p.startup_bg}; }}
QWidget#StartupBrandPanel {{ background: {p.startup_panel_bg}; border-right: 1px solid {p.startup_border}; min-width: 245px; max-width: 300px; }}
QWidget#StartupContentPanel {{ background: {p.startup_bg}; }}
QLabel#StartupLogo {{ background: {p.startup_accent}; color: #ffffff; border-radius: 12px; font-size: 32px; font-weight: 700; }}
QLabel#StartupTitle {{ font-size: 30px; font-weight: 600; color: {p.text_bright}; padding-top: 4px; }}
QLabel#StartupSubtitle {{ font-size: 15px; color: {p.startup_text}; }}
QLabel#StartupDescription {{ color: {p.startup_text_muted}; line-height: 1.4; }}
QLabel#StartupVersion {{ color: {p.text_muted}; font-size: 11px; }}
QLabel#StartupHeading {{ font-size: 22px; font-weight: 600; color: {p.text_bright}; padding-bottom: 2px; }}
QLabel#StartupSectionTitle {{ font-size: 15px; font-weight: 600; color: {p.pending_text}; padding-top: 12px; }}
QListWidget#RecentProjects {{ background: {p.startup_card_bg}; border: 1px solid {p.startup_card_border}; border-radius: 0; padding: 5px; outline: none; color: {p.startup_text}; }}
QListWidget#RecentProjects::item {{ padding: 7px 10px; border-bottom: 1px solid {p.startup_card_border}; border-radius: 0; }}
QListWidget#RecentProjects::item:selected {{ background: {p.startup_selection_bg}; color: {p.startup_text}; }}
QListWidget#RecentProjects::item:hover:!selected {{ background: {p.option_list_hover}; }}
QFrame[startupAction="true"] {{ background: {p.startup_card_bg}; border: 1px solid {p.startup_card_border}; border-radius: 0; }}
QFrame[startupAction="true"]:hover, QFrame[startupAction="true"]:focus {{ background: {p.startup_card_hover_bg}; border-color: {p.startup_card_hover_border}; }}
QPushButton#StartupActionButton {{ background: transparent; border: 0; color: {p.text_bright}; font-size: 15px; font-weight: 600; padding: 0; }}
QPushButton#StartupActionButton[primary="true"] {{ color: {p.startup_accent}; }}
QLabel#StartupActionHint {{ color: {p.startup_text_muted}; font-size: 11px; }}
QPushButton#StartupSmallButton, QPushButton#StartupFooterButton {{ padding: 4px 9px; font-size: 11px; border-color: transparent; background: transparent; color: {p.text}; }}
QPushButton#StartupSmallButton:hover, QPushButton#StartupFooterButton:hover {{ background: {p.option_list_hover}; border-color: {p.border_light}; }}
QPushButton#StartupSmallButton:disabled {{ color: {p.text_disabled}; }}
QLabel#ProjectTypeTitle {{ color: {p.startup_text}; font-size: 12px; font-weight: 600; }}
QListWidget#ProjectTemplateList {{ background: {p.startup_card_bg}; color: {p.startup_text}; border: 1px solid {p.startup_card_border}; border-radius: 0; padding: 5px; outline: none; font-size: 14px; }}
QListWidget#ProjectTemplateList::item {{ padding: 9px 10px; border-radius: 0; }}
QListWidget#ProjectTemplateList::item:selected {{ background: {p.startup_selection_bg}; color: {p.startup_text}; }}
QListWidget#ProjectTemplateList::item:hover:!selected {{ background: {p.option_list_hover}; }}
QFrame#ProjectTemplateInfo {{ background: {p.startup_card_bg}; border: 1px solid {p.startup_card_border}; border-radius: 0; }}
QLabel#ProjectTemplateInfoTitle {{ color: {p.text_bright}; font-size: 22px; font-weight: 600; }}
QLabel#ProjectTemplateInfoKind {{ color: {p.startup_accent}; font-size: 12px; }}
QLabel#ProjectTemplateInfoDescription {{ color: {p.startup_text_muted}; font-size: 13px; line-height: 1.5; }}""",
    ]
    return "\n\n".join(sections) + "\n"


def apply_theme(target: QWidget, theme_id: str, extra_stylesheet: str = "") -> ThemePalette:
    """把主题 QPalette 与 QSS 应用到窗口；返回调色板便于自绘代码取色。"""
    palette = palette_for(theme_id)
    set_current_semantic(theme_id)
    target.setPalette(build_palette(palette))
    target.setStyleSheet(render_stylesheet(palette) + extra_stylesheet)
    return palette


def with_editor_overrides(theme_id: str, extra_stylesheet: str, style: EditorSettings) -> str:
    """主题样式之上叠加用户自定义的编辑器/表格配色（来自 EditorSettings）。"""
    return extra_stylesheet + (
        "\n/* 编辑器样式运行时覆盖；字段来自 EditorSettings。 */\n"
        f"QPlainTextEdit, QPlainTextEdit#CodeEditor {{ background: {style.editor_background}; color: {style.editor_foreground};"
        f" selection-background-color: {style.selection_background}; selection-color: {style.selection_foreground}; }}\n"
        f"QTableWidget {{ background: {style.table_background}; color: {style.table_foreground}; gridline-color: {style.table_grid};"
        f" selection-background-color: {style.table_selection_background}; selection-color: {style.table_selection_foreground}; }}\n"
        f"QHeaderView::section {{ background: {style.table_header_background}; color: {style.table_header_foreground};"
        f" border-right: 1px solid {style.table_grid}; border-bottom: 1px solid {style.table_grid}; }}\n"
        f"QTableView#StructureTable {{ background: {style.table_background}; color: {style.table_foreground};"
        f" gridline-color: {style.table_grid}; selection-background-color: {style.table_selection_background};"
        f" selection-color: {style.table_selection_foreground}; }}\n"
        f"QTableView#StructureTable QHeaderView::section {{ background: {style.table_header_background};"
        f" color: {style.table_header_foreground}; border-right-color: {style.table_grid}; border-bottom-color: {style.table_grid}; }}"
    )


def is_dark_palette(widget: QWidget) -> bool:
    """供自绘代码判断当前主题明暗（与 panels/flow_guide_renderer 口径一致）。"""
    return widget.palette().color(QPalette.ColorRole.Base).lightness() < 135


@dataclass(frozen=True, slots=True)
class IdeSemanticColors:
    """自绘代码使用的语义色；随主题切换，保证两种背景下可读。"""

    muted: str
    accent: str
    accent_soft: str
    link: str
    error: str
    warning: str
    success: str
    info: str
    timestamp: str
    popup_bg: str
    popup_border: str
    popup_hover: str
    popup_selected: str
    popup_text: str
    popup_muted: str


_DARK_SEMANTIC = IdeSemanticColors(
    muted="#929298",
    accent="#4fc1ff",
    accent_soft="#29445a",
    link="#79c0ff",
    error="#f47067",
    warning="#e3b341",
    success="#56d364",
    info="#79c0ff",
    timestamp="#8b949e",
    popup_bg="#252526",
    popup_border="#34373b",
    popup_hover="#303b47",
    popup_selected="#29445a",
    popup_text="#d7e2ee",
    popup_muted="#8494a6",
)

_LIGHT_SEMANTIC = IdeSemanticColors(
    muted="#6b7686",
    accent="#2f6fd0",
    accent_soft="#cde4ff",
    link="#1d5fc4",
    error="#b3261e",
    warning="#9a6b00",
    success="#1a7f37",
    info="#174ea6",
    timestamp="#6b7686",
    popup_bg="#ffffff",
    popup_border="#c8cfda",
    popup_hover="#e9eef5",
    popup_selected="#dce9f8",
    popup_text="#1f2733",
    popup_muted="#6b7686",
)


def semantic_colors(theme_id: str) -> IdeSemanticColors:
    """自绘/弹窗代码按主题取语义色。"""
    return _DARK_SEMANTIC if theme_id == DARK_THEME else _LIGHT_SEMANTIC


_current_semantic: IdeSemanticColors = _DARK_SEMANTIC
_current_theme_id: str = DARK_THEME
_current_palette: ThemePalette = DARK_PALETTE


def set_current_semantic(theme_id: str) -> None:
    """记录当前主题的语义色，供无法访问 palette 的渲染代码查询。"""
    global _current_semantic, _current_theme_id, _current_palette
    _current_semantic = semantic_colors(theme_id)
    _current_theme_id = theme_id
    _current_palette = palette_for(theme_id)


def current_semantic() -> IdeSemanticColors:
    return _current_semantic


def current_theme_id() -> str:
    return _current_theme_id


def current_palette() -> ThemePalette:
    """当前界面主题调色板，供自绘弹窗和表格着色使用。"""
    return _current_palette


def replace_palette(palette: ThemePalette, **changes: str) -> ThemePalette:
    """测试与派生主题用的便捷复制。"""
    return replace(palette, **changes)
