from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui import themes

# 图标按语义类别归并；两套主题各取一类颜色。glyph 内需要与主色一致的
# 实心填充/描边用 {C} 占位，渲染时替换为当前主题类别色。
_GLYPHS = {
    "save": ("purple", '<path d="M2 2h10l2 2v10H2zM5 2v4h6V2M5 14V9h6v5"/>'),
    "save_as": ("purple", '<path d="M2 2h10l2 2v3M2 2v12h5M5 2v4h6V2M5 14v-4h3M8 14l1-4 4-4 2 2-4 4z"/>'),
    "export": ("blue", '<path d="M8 2H3v12h10V9M8 7l6-5m-4 0h4v4"/>'),
    "exit": ("gray", '<path d="M7 2H3v12h4M6 8h8m-3-3 3 3-3 3"/>'),
    "rename": ("blue", '<path d="M2 12l1-4 7-7 4 4-7 7zm7-10 4 4M2 15h12"/>'),
    "format": ("blue", '<path d="M2 3h12M2 7h4m2 0h6M5 11h9M2 10l2 1-2 1M2 14h12"/>'),
    "home": ("blue", '<path d="m1 7 7-5 7 5M3 6v8h10V6M7 14v-4h2v4"/>'),
    "panel": ("gray", '<rect x="2" y="3" width="12" height="10" rx="1"/><path d="M6 3v10"/>'),
    "build": ("orange", '<path d="M2 4l2-2h6l3 3-2 2-2-2H5v3H2zm5 3 2 1-4 7-2-1z"/>'),
    "terminal": ("gray", '<rect x="1.5" y="3" width="13" height="10" rx="1"/><path d="m4 6 2 2-2 2m4 0h4"/>'),
    "info": ("blue", '<circle cx="8" cy="8" r="6"/><path d="M8 7v4m0-6h.1"/>'),
    "warning_list": ("orange", '<path d="M2 12l4-8 4 8zM6 7v2m0 1.5h.1M11 5h3m-2 3h2m-2 3h2"/>'),
    "back": ("blue", '<path d="m7 3-5 5 5 5M2 8h12"/>'),
    "forward": ("blue", '<path d="m9 3 5 5-5 5M2 8h12"/>'),
    "undo": ("blue", '<path d="m5 2-4 4 4 4M1 6h8a5 5 0 0 1 0 10"/>'),
    "redo": ("blue", '<path d="m11 2 4 4-4 4M15 6H7a5 5 0 0 0 0 10"/>'),
    "cut": ("gray", '<circle cx="4" cy="12" r="2.5"/><circle cx="12" cy="12" r="2.5"/><path d="M5.5 10 13 2M10.5 10 3 2"/>'),
    "copy": ("blue", '<path d="M5 2h8v10H5zM3 4H1v11h9v-1"/>'),
    "paste": ("yellow", '<path d="M5 3H2v11h11V3h-3M5 1h5v4H5zM5 8h5M5 11h5"/>'),
    "run": ("green", '<path fill="{C}" d="m4 2 9 6-9 6z"/>'),
    "continue": ("green", '<path fill="{C}" d="m2 2 7 6-7 6z"/><path d="M11 2v12"/>'),
    "stop": ("red", '<rect fill="{C}" x="3" y="3" width="10" height="10"/>'),
    "pause": ("yellow", '<path stroke-width="3" d="M5 3v10M11 3v10"/>'),
    "restart": ("green", '<path d="M3 6a5.5 5.5 0 1 1 0 5M1 2v5h5"/>'),
    "step_over": ("blue", '<path d="M2 7a6 6 0 0 1 12 0M11 5l3 3 1-4M6 12h4"/>'),
    "step_into": ("blue", '<path d="M8 1v9M4 6l4 4 4-4M4 14h8"/>'),
    "step_out": ("blue", '<path d="M8 10V1M4 5l4-4 4 4M4 14h8"/>'),
    "breakpoint": ("red", '<circle fill="{C}" cx="8" cy="8" r="5"/>'),
    "breakpoint_remove_all": ("red", '<circle cx="6" cy="6" r="4"/><path stroke-width="1.6" d="m10 10 5 5m0-5-5 5"/>'),
    "breakpoint_list": ("red", '<circle fill="{C}" cx="3" cy="4" r="1.5"/><circle fill="{C}" cx="3" cy="8" r="1.5"/><circle fill="{C}" cx="3" cy="12" r="1.5"/><path d="M6 4h8M6 8h8M6 12h8"/>'),
    "clean": ("yellow", '<path d="m12 1-5 7M6 6l5 4-5 5-5-4zM3 10l4 3"/>'),
    "select_all": ("blue", '<path d="M2 5V2h3M11 2h3v3M14 11v3h-3M5 14H2v-3"/><rect x="5" y="5" width="6" height="6"/>'),
    "clear": ("yellow", '<path d="m3 3 10 10M13 3 3 13"/>'),
    "align_left": ("blue", '<path d="M3 2v12M6 4h7M6 8h5M6 12h7"/>'),
    "align_hcenter": ("blue", '<path d="M8 2v12M3 4h10M5 8h6M3 12h10"/>'),
    "align_right": ("blue", '<path d="M13 2v12M3 4h7M5 8h5M3 12h7"/>'),
    "font_bold": ("yellow", '<path stroke-width="1.6" d="M5 2h4a3 3 0 0 1 0 6H5zm0 6h4.5a3 3 0 0 1 0 6H5z"/>'),
    "font_italic": ("yellow", '<path stroke-width="1.6" d="M7 2h5M4 14h5M9.5 2l-3 12"/>'),
    "font_underline": ("yellow", '<path stroke-width="1.6" d="M4 2v5a4 4 0 0 0 8 0V2M3 14h10"/>'),
    "font_strike_out": ("yellow", '<path stroke-width="1.6" d="M11.8 4.2C10.5 2 5 2 5 5c0 2.3 6 2.2 6 5 0 3.1-5.3 3.4-7 1.3M2 8h12"/>'),
    "align_top": ("blue", '<path d="M2 3h12M4 6v7M8 6v5M12 6v7"/>'),
    "align_vcenter": ("blue", '<path d="M2 8h12M4 3v10M8 5v6M12 3v10"/>'),
    "align_bottom": ("blue", '<path d="M2 13h12M4 3v7M8 5v5M12 3v7"/>'),
    "same_width": ("gray", '<path d="M2 5h12M2 11h12M4 3v10M12 3v10"/>'),
    "same_height": ("gray", '<path d="M5 2v12M11 2v12M3 4h10M3 12h10"/>'),
    "space_horizontal": ("gray", '<rect x="2" y="5" width="3" height="6"/><rect x="11" y="5" width="3" height="6"/><path d="M6 8h4M7 6l-1 2 1 2M9 6l1 2-1 2"/>'),
    "space_vertical": ("gray", '<rect x="5" y="2" width="6" height="3"/><rect x="5" y="11" width="6" height="3"/><path d="M8 6v4M6 7l2-1 2 1M6 9l2 1 2-1"/>'),
    "bring_front": ("green", '<rect x="5" y="5" width="8" height="8"/><path d="M3 10V3h7M7 1l3 2-3 2"/>'),
    "send_back": ("yellow", '<rect x="3" y="3" width="8" height="8"/><path d="M13 6v7H6M9 15l-3-2 3-2"/>'),
    "lock": ("yellow", '<rect x="3" y="7" width="10" height="8" rx="1"/><path d="M5 7V5a3 3 0 0 1 6 0v2M8 10v2"/>'),
    "unlock": ("green", '<rect x="3" y="7" width="10" height="8" rx="1"/><path d="M6 7V5a3 3 0 0 1 5-2M8 10v2"/>'),
    "menu_editor": ("purple", '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 5h12M4 3.5h.2M6 3.5h.2M4 8h2M8 8h4M4 11h2M8 11h4"/>'),
    "preview": ("blue", '<path d="M2 1h8l3 3v4M10 1v3h3M2 1v13h4M4 6h4M4 9h2"/><circle cx="10.5" cy="10.5" r="3"/><path d="m13 13 2 2"/>'),
    "check": ("green", '<path stroke-width="2" d="m2 8 4 4 8-9"/>'),
    "settings": ("gray", '<circle cx="8" cy="8" r="3"/><path d="M6 1h4l1 3 3 1 1 4-3 2-1 3-4 1-2-3-3-1-1-4 3-2z"/>'),
    "watch": ("blue", '<path d="M1 8q7-10 14 0-7 10-14 0z"/><circle cx="8" cy="8" r="2"/>'),
    "program": ("purple", '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 6h12M6 6v8"/>'),
    "form": ("green", '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 5h12M4 3.5h.5M6 3.5h.5M4 8h3v3H4zM9 8h3"/>'),
    "resource": ("orange", '<path d="M3 2h7l3 3v9H3z"/><path d="M10 2v4h4M5 9h6M5 12h4"/>'),
    "component": ("blue", '<rect x="2.5" y="3" width="11" height="10"/><path d="M5 6h6M5 9h4"/><path d="M1 1h3v3H1zM12 1h3v3h-3zM1 12h3v3H1zM12 12h3v3h-3z"/>'),
    "component_label": ("yellow", '<path d="M2 3h12M8 3v10M5.5 13h5"/>'),
    "component_button": ("blue", '<rect x="1.5" y="4" width="13" height="8" rx="2"/><path d="M5 8h6"/>'),
    "component_edit": ("gray", '<rect x="1.5" y="3.5" width="13" height="9"/><path d="M4 8h6M11.5 5.5v5"/>'),
    "component_checkbox": ("green", '<rect x="1.5" y="3" width="10" height="10" rx="1"/><path stroke-width="1.5" d="m3.5 8 2.2 2.2L10 5.5M13 5h2M13 8h2M13 11h2"/>'),
    "component_radio": ("purple", '<circle cx="8" cy="8" r="5.5"/><circle fill="{C}" cx="8" cy="8" r="2"/>'),
    "component_combo": ("orange", '<rect x="1.5" y="3.5" width="13" height="9"/><path d="M10.5 3.5v9m1.5-5.5 1.2 1.5L14.4 7M4 8h4"/>'),
    "component_listbox": ("gray", '<rect x="1.5" y="2" width="13" height="12"/><path d="M5 5h7M5 8h7M5 11h7M3 5h.2M3 8h.2M3 11h.2"/>'),
    "component_picture": ("green", '<rect x="1.5" y="2.5" width="13" height="11"/><circle cx="11" cy="5.5" r="1.5"/><path d="m3.5 11 3-3 2 2 1.5-1.5 2.5 2.5"/>'),
    "component_progress": ("green", '<rect x="1.5" y="5" width="13" height="6"/><path d="M4 7.5h6M4 9h6"/>'),
    "component_slider": ("blue", '<path d="M2 8h4m4 0h4"/><rect x="6" y="4" width="4" height="8" rx="1"/>'),
    "component_hscrollbar": ("gray", '<rect x="1.5" y="5" width="13" height="6"/><path d="M4.5 7l-1 1 1 1m7-2 1 1-1 1M7 8h2"/>'),
    "component_vscrollbar": ("gray", '<rect x="5" y="1.5" width="6" height="13"/><path d="M7 4.5l1-1 1 1m-2 7 1 1 1-1M8 7v2"/>'),
    "component_calendar": ("blue", '<rect x="2" y="4" width="12" height="10" rx="1"/><path d="M2 7h12M5 2v4m6-4v4M5 10h2m2 0h2"/>'),
    "component_grid": ("gray", '<rect x="2" y="2" width="12" height="12"/><path d="M2 6h12M2 10h12M8 2v12"/>'),
    "component_timer": ("orange", '<circle cx="8" cy="8" r="6"/><path d="M8 4.5V8l2.5 1.5"/>'),
    "toolbox_list": ("gray", '<path d="M6 4h8M6 8h8M6 12h8M2 4h1M2 8h1M2 12h1"/>'),
    "toolbox_grid": ("gray", '<path d="M2 2h5v5H2zM9 2h5v5H9zM2 9h5v5H2zM9 9h5v5H9z"/>'),
    "component_image_button": ("blue", '<rect x="1.5" y="3" width="13" height="10" rx="2"/><circle cx="10.5" cy="6" r="1"/><path d="m4 10 2.5-2.5L9 10h2.5"/>'),
    "component_shape": ("purple", '<ellipse cx="8" cy="8" rx="6" ry="4.5"/><path d="M2 2h2M12 14h2"/>'),
    "component_animation": ("purple", '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M5 2v12M11 2v12m-5-9 4 3-4 3z"/>'),
    "component_file_box": ("gray", '<path d="M2 3h12v10H2zM5 6h6M5 9h6M3.5 6h.1M3.5 9h.1"/>'),
    "component_date_picker": ("blue", '<path d="M2 4h12v9H2zM2 7h12M5 2v3m6-3v3m0 5 1 1 1-1M4 10h4"/>'),
    "component_canvas": ("green", '<path d="M8 13H2V3h12v5M8 13l.5-3 4-4 2 2-4 4z"/>'),
    "component_directory_box": ("yellow", '<path d="M2 4h4l2 2h6v7H2zM4 9h8M4 11h5"/>'),
    "component_spin": ("gray", '<rect x="4" y="2" width="8" height="12" rx="1"/><path d="M4 8h8M6 6l2-2 2 2m-4 4 2 2 2-2"/>'),
    "component_hyperlink": ("blue", '<path d="m6 5 2-2a3 3 0 0 1 4 4l-2 2M6 7l-2 2a3 3 0 0 0 4 4l2-2M6 10l4-4"/>'),
    "component_checked_list": ("green", '<path d="M6 4h8M6 8h8M6 12h8m-12-8 1 1 2-2m-3 9 1 1 2-2M2 8h2"/>'),
    "component_tabs": ("purple", '<path d="M2 6V3h5l2 2h5v8H2zM2 6h12"/>'),
    "component_color_picker": ("orange", '<path d="m3 11 7-8 3 3-8 7H3zM8 5l3 3M2 14h12"/>'),
    "component_drive_box": ("gray", '<path d="M3 4h10l2 7v2H1v-2zm-2 7h14M4 12h.5M7 12h1"/>'),
    "component_common_dialog": ("blue", '<path d="M2 3h12v10H2zM2 6h12M5 9h6m-4 2h4"/>'),
    "component_groupbox": ("blue", '<path d="M1.5 4h2m6 0h5v9h-13V4m3.5 0h3"/>'),
    "source_folder": ("yellow", '<path d="M1.5 4h5l1.5 2h6.5v7H1.5z"/><path d="M1.5 4V2.5h5L8 4h5.5v2"/>'),
    "sources_root": ("yellow", '<path d="M1.5 4h5l1.5 2h6.5v7H1.5z"/><path stroke="{C}" d="m6 8-2 1.5L6 11m4-3 2 1.5-2 1.5"/>'),
    "code_file": ("blue", '<path d="M3 1.5h6L13 5v9.5H3zM9 1.5V5h4"/><path stroke="{C}" d="M10 7H6v5h4M6 9.5h3"/>'),
    "assembly": ("orange", '<path d="m8 1.5 6 3.2v6.6L8 14.5l-6-3.2V4.7zM2 4.7l6 3.2 6-3.2M8 7.9v6.6"/><path d="m5 3.1 6 3.3v3.1"/>'),
    "subroutine": ("purple", '<path d="m8 2 5.5 3.1v5.8L8 14l-5.5-3.1V5.1zM2.5 5.1 8 8l5.5-2.9M8 8v6"/>'),
    "variable": ("blue", '<path d="m8 3 5 5-5 5-5-5z"/><path d="m5.5 5.5 5 5"/>'),
    "global_variable": ("blue", '<circle cx="8" cy="8" r="6"/><ellipse cx="8" cy="8" rx="2.7" ry="6"/><path d="M2 8h12"/>'),
    "parameter": ("blue", '<path d="M2 8h8M7 5l3 3-3 3M11 3h3v10h-3"/>'),
    "type_definition": ("yellow", '<rect x="5.5" y="2" width="5" height="4"/><path d="M8 6v3M3.5 9h9M3.5 9v1M12.5 9v1"/><rect x="1.5" y="10" width="4" height="4"/><rect x="10.5" y="10" width="4" height="4"/>'),
    "class": ("yellow", '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 6h12M5 9h6M5 11.5h4"/>'),
    "type_member": ("blue", '<rect x="3" y="3" width="10" height="10"/><path d="M5 8h6M8 5v6"/>'),
    "references_root": ("purple", '<path d="m6.5 10-1 1a2.5 2.5 0 0 1-3.5-3.5l3-3a2.5 2.5 0 0 1 3.5 0M9.5 6l1-1A2.5 2.5 0 0 1 14 8.5l-3 3a2.5 2.5 0 0 1-3.5 0M5.5 9.5l5-5"/>'),
    "library": ("purple", '<rect x="2" y="3" width="3" height="11"/><rect x="6.5" y="3" width="3" height="11"/><path d="m11 3 2-.5 2.5 10.5-2 .5zM2 6h3M6.5 6h3"/>'),
    "flow_control": ("yellow", '<path d="M8 1v4M8 11v4M2 5h12M2 11h12"/><path d="m5 3 3 2-3 2M11 9l-3 2 3 2"/>'),
    "syntax_command": ("blue", '<path d="M3 2h10v12H3zM5 5h6M5 8h6M5 11h4"/>'),
    "syntax_hidden": ("gray", '<path d="M2 8q6-7 12 0-6 7-12 0z"/><path d="m3 3 10 10"/>'),
    "library_function": ("green", '<path d="M2 4h5M5 2l2 2-2 2M14 12H9M11 10l-2 2 2 2"/><path d="M8 4a4 4 0 0 1 4 4v4M8 12a4 4 0 0 0-4-4V4"/>'),
    "library_constant": ("yellow", '<path d="M3 3h10v10H3zM5 6h6M5 9h4"/>'),
    "collapse": ("gray", '<path d="M4 3V1.5h10.5V12H13"/><rect x="1.5" y="4" width="10.5" height="10.5" rx="1"/><path d="M4 9.2h5.5"/>'),
    "locate": ("blue", '<circle cx="8" cy="8" r="4.5"/><circle cx="8" cy="8" r="1.5"/><path d="M8 1v2.5M8 12.5V15M1 8h2.5M12.5 8H15"/>'),
    "search": ("gray", '<circle cx="6.5" cy="6.5" r="4.5"/><path d="m10 10 4 4"/>'),
    "new_session": ("blue", '<path d="M3 2.5h7l3 3v8H3zM10 2.5v3h3M8 8v4M6 10h4"/>'),
    "agent": ("blue", '<path d="m8 1 1.7 5.3L15 8l-5.3 1.7L8 15l-1.7-5.3L1 8l5.3-1.7z"/>'),
    "send": ("white", '<path fill="{C}" d="m2 2 12 6-12 6 2.4-5.1L9 8 4.4 7.1z"/>'),
    "trash": ("red", '<path d="M3 4h10M6 4V2h4v2M5 6v7h6V6M7 7.5v4M9 7.5v4"/>'),
}

_ALIASES = {
    "globals": "global_variable", "types": "type_definition", "subroutines": "subroutine",
    "parameters": "parameter", "variables": "variable",
    "module_reference": "references_root", "reference_group": "references_root",
    "form_component": "component",
    "windows_root": "form", "resources_root": "resource", "resource_editor": "resource",
    "assemblies_root": "assembly", "classes_root": "class", "dll_commands_root": "syntax_command",
    "global_variables_root": "global_variable", "types_root": "type_definition",
    "constants_root": "library_constant", "constant": "library_constant",
    "modules_root": "library", "native_dependencies_root": "library",
    "support_libraries_root": "library", "support_library": "library",
    "fixed_file": "code_file", "assembly_variable": "variable", "class_member": "type_member",
    "module_group": "library", "native_dependency_group": "library",
    "support_library_group": "library",
}

# 双主题图标类别色：暗色为浅亮分类配色；浅色为深一档同色系，保证浅灰/白底可读。
_CATEGORY_COLORS = {
    themes.DARK_THEME: {
        "blue": "#9cdcfe",
        "purple": "#c5a5ee",
        "green": "#7fc98d",
        "yellow": "#d7ba7d",
        "orange": "#d9ad68",
        "red": "#e58080",
        "gray": "#c5c5cc",
        "white": "#ffffff",
    },
    themes.LIGHT_THEME: {
        "blue": "#1f4e79",
        "purple": "#6b3fa0",
        "green": "#1a7f37",
        "yellow": "#7a5a00",
        "orange": "#9a5b13",
        "red": "#b3261e",
        "gray": "#404040",
        "white": "#404040",
    },
}


# 组件类型与图标名称保持独立映射，后续增加专用图标时只需修改这里。
COMPONENT_ICON_BY_KIND = {
    "label": "component_label",
    "button": "component_button",
    "edit": "component_edit",
    "checkbox": "component_checkbox",
    "radio": "component_radio",
    "combo": "component_combo",
    "listbox": "component_listbox",
    "picture": "component_picture",
    "progress": "component_progress",
    "slider": "component_slider",
    "hscrollbar": "component_hscrollbar",
    "vscrollbar": "component_vscrollbar",
    "groupbox": "component_groupbox",
    "image_button": "component_image_button",
    "shape": "component_shape",
    "animation": "component_animation",
    "file_box": "component_file_box",
    "date_picker": "component_date_picker",
    "calendar": "component_calendar",
    "canvas": "component_canvas",
    "directory_box": "component_directory_box",
    "grid": "component_grid",
    "spin": "component_spin",
    "hyperlink": "component_hyperlink",
    "checked_list": "component_checked_list",
    "tabs": "component_tabs",
    "color_picker": "component_color_picker",
    "drive_box": "component_drive_box",
    "timer": "component_timer",
    "common_dialog": "component_common_dialog",
}

def component_icon_name(kind: str) -> str:
    return COMPONENT_ICON_BY_KIND.get(kind, "component")


class SolutionIcons:
    """Render local vector glyphs into cached, high-DPI Qt icons."""

    def __init__(self):
        self._cache: dict[tuple[str, bool, str], QIcon] = {}

    def _category_color(self, category: str) -> str:
        theme_id = themes.current_theme_id()
        return _CATEGORY_COLORS[theme_id].get(
            category, _CATEGORY_COLORS[theme_id].get("blue", "#9cdcfe")
        )

    def icon(self, name: str, muted: bool = False) -> QIcon:
        name = _ALIASES.get(name, name)
        theme_id = themes.current_theme_id()
        key = name, muted, theme_id
        if key not in self._cache:
            category, glyph = _GLYPHS.get(name, _GLYPHS["code_file"])
            color = self._category_color(category)
            glyph = glyph.replace("{C}", color)
            svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
                   f'<g fill="none" stroke="{color}" stroke-width="1.15" stroke-linecap="round" '
                   f'stroke-linejoin="round">{glyph}</g></svg>')
            renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
            icon = QIcon()
            for size in (16, 20, 24, 32, 48, 64):
                pixmap = QPixmap(size, size)
                pixmap.fill(Qt.GlobalColor.transparent)
                painter = QPainter(pixmap)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                if muted:
                    painter.setOpacity(0.45)
                renderer.render(painter, QRectF(0, 0, size, size))
                painter.end()
                for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
                    icon.addPixmap(pixmap, mode)
            self._cache[key] = icon
        return self._cache[key]
