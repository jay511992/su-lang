from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_GLYPHS = {
    "save": ('#c5a5ee', '<path d="M2 2h10l2 2v10H2zM5 2v4h6V2M5 14V9h6v5"/>'),
    "save_all": ('#c5a5ee', '<path d="M4 1h9l2 2v9M1 4h9l2 2v9H1zM4 4v4h5V4M4 15v-4h5v4"/>'),
    "undo": ('#9cdcfe', '<path d="m5 2-4 4 4 4M1 6h8a5 5 0 0 1 0 10"/>'),
    "redo": ('#9cdcfe', '<path d="m11 2 4 4-4 4M15 6H7a5 5 0 0 0 0 10"/>'),
    "cut": ('#c5c5cc', '<circle cx="4" cy="12" r="2.5"/><circle cx="12" cy="12" r="2.5"/><path d="M5.5 10 13 2M10.5 10 3 2"/>'),
    "copy": ('#9cdcfe', '<path d="M5 2h8v10H5zM3 4H1v11h9v-1"/>'),
    "paste": ('#d7ba7d', '<path d="M5 3H2v11h11V3h-3M5 1h5v4H5zM5 8h5M5 11h5"/>'),
    "run": ('#7fc98d', '<path fill="#7fc98d" d="m4 2 9 6-9 6z"/>'),
    "continue": ('#7fc98d', '<path fill="#7fc98d" d="m2 2 7 6-7 6z"/><path d="M11 2v12"/>'),
    "stop": ('#e58080', '<rect fill="#e58080" x="3" y="3" width="10" height="10"/>'),
    "pause": ('#d7ba7d', '<path stroke-width="3" d="M5 3v10M11 3v10"/>'),
    "restart": ('#7fc98d', '<path d="M3 6a5.5 5.5 0 1 1 0 5M1 2v5h5"/>'),
    "step_over": ('#78b8ec', '<path d="M2 7a6 6 0 0 1 12 0M11 5l3 3 1-4M6 12h4"/>'),
    "step_into": ('#78b8ec', '<path d="M8 1v9M4 6l4 4 4-4M4 14h8"/>'),
    "step_out": ('#78b8ec', '<path d="M8 10V1M4 5l4-4 4 4M4 14h8"/>'),
    "breakpoint": ('#e58080', '<circle fill="#e58080" cx="8" cy="8" r="5"/>'),
    "breakpoint_remove_all": ('#e58080', '<circle cx="6" cy="6" r="4"/><path stroke-width="1.6" d="m10 10 5 5m0-5-5 5"/>'),
    "breakpoint_list": ('#e58080', '<circle fill="#e58080" cx="3" cy="4" r="1.5"/><circle fill="#e58080" cx="3" cy="8" r="1.5"/><circle fill="#e58080" cx="3" cy="12" r="1.5"/><path d="M6 4h8M6 8h8M6 12h8"/>'),
    "clean": ('#d7ba7d', '<path d="m12 1-5 7M6 6l5 4-5 5-5-4zM3 10l4 3"/>'),
    "select_all": ('#9cdcfe', '<path d="M2 5V2h3M11 2h3v3M14 11v3h-3M5 14H2v-3"/><rect x="5" y="5" width="6" height="6"/>'),
    "clear": ('#d7ba7d', '<path d="m3 3 10 10M13 3 3 13"/>'),
    "align_left": ('#9cdcfe', '<path d="M3 2v12M6 4h7M6 8h5M6 12h7"/>'),
    "align_hcenter": ('#9cdcfe', '<path d="M8 2v12M3 4h10M5 8h6M3 12h10"/>'),
    "align_right": ('#9cdcfe', '<path d="M13 2v12M3 4h7M5 8h5M3 12h7"/>'),
    "font_bold": ('#dcdcaa', '<path stroke-width="1.6" d="M5 2h4a3 3 0 0 1 0 6H5zm0 6h4.5a3 3 0 0 1 0 6H5z"/>'),
    "font_italic": ('#dcdcaa', '<path stroke-width="1.6" d="M7 2h5M4 14h5M9.5 2l-3 12"/>'),
    "font_underline": ('#dcdcaa', '<path stroke-width="1.6" d="M4 2v5a4 4 0 0 0 8 0V2M3 14h10"/>'),
    "align_top": ('#9cdcfe', '<path d="M2 3h12M4 6v7M8 6v5M12 6v7"/>'),
    "align_vcenter": ('#9cdcfe', '<path d="M2 8h12M4 3v10M8 5v6M12 3v10"/>'),
    "align_bottom": ('#9cdcfe', '<path d="M2 13h12M4 3v7M8 5v5M12 3v7"/>'),
    "same_width": ('#c5c5cc', '<path d="M2 5h12M2 11h12M4 3v10M12 3v10"/>'),
    "same_height": ('#c5c5cc', '<path d="M5 2v12M11 2v12M3 4h10M3 12h10"/>'),
    "space_horizontal": ('#b8c5d1', '<rect x="2" y="5" width="3" height="6"/><rect x="11" y="5" width="3" height="6"/><path d="M6 8h4M7 6l-1 2 1 2M9 6l1 2-1 2"/>'),
    "space_vertical": ('#b8c5d1', '<rect x="5" y="2" width="6" height="3"/><rect x="5" y="11" width="6" height="3"/><path d="M8 6v4M6 7l2-1 2 1M6 9l2 1 2-1"/>'),
    "bring_front": ('#7fc98d', '<rect x="5" y="5" width="8" height="8"/><path d="M3 10V3h7M7 1l3 2-3 2"/>'),
    "send_back": ('#d7ba7d', '<rect x="3" y="3" width="8" height="8"/><path d="M13 6v7H6M9 15l-3-2 3-2"/>'),
    "lock": ('#d7ba7d', '<rect x="3" y="7" width="10" height="8" rx="1"/><path d="M5 7V5a3 3 0 0 1 6 0v2M8 10v2"/>'),
    "unlock": ('#7fc98d', '<rect x="3" y="7" width="10" height="8" rx="1"/><path d="M6 7V5a3 3 0 0 1 5-2M8 10v2"/>'),
    "menu_editor": ('#c5a5ee', '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 5h12M4 3.5h.2M6 3.5h.2M4 8h2M8 8h4M4 11h2M8 11h4"/>'),
    "preview": ('#9cdcfe', '<path d="M2 1h8l3 3v4M10 1v3h3M2 1v13h4M4 6h4M4 9h2"/><circle cx="10.5" cy="10.5" r="3"/><path d="m13 13 2 2"/>'),
    "check": ('#7fc98d', '<path stroke-width="2" d="m2 8 4 4 8-9"/>'),
    "settings": ('#b8c5d1', '<circle cx="8" cy="8" r="3"/><path d="M6 1h4l1 3 3 1 1 4-3 2-1 3-4 1-2-3-3-1-1-4 3-2z"/>'),
    "watch": ('#9cdcfe', '<path d="M1 8q7-10 14 0-7 10-14 0z"/><circle cx="8" cy="8" r="2"/>'),
    "program": ('#c5a5ee', '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 6h12M6 6v8"/>'),
    "form": ('#7fc98d', '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 5h12M4 3.5h.5M6 3.5h.5M4 8h3v3H4zM9 8h3"/>'),
    "resource": ('#d9ad68', '<path d="M3 2h7l3 3v9H3z"/><path d="M10 2v4h4M5 9h6M5 12h4"/>'),
    "component": ('#9cdcfe', '<rect x="2.5" y="3" width="11" height="10"/><path d="M5 6h6M5 9h4"/><path d="M1 1h3v3H1zM12 1h3v3h-3zM1 12h3v3H1zM12 12h3v3h-3z"/>'),
    "component_label": ('#dcdcaa', '<path d="M2 3h12M8 3v10M5.5 13h5"/>'),
    "component_button": ('#9cdcfe', '<rect x="1.5" y="4" width="13" height="8" rx="2"/><path d="M5 8h6"/>'),
    "component_edit": ('#c5c5cc', '<rect x="1.5" y="3.5" width="13" height="9"/><path d="M4 8h6M11.5 5.5v5"/>'),
    "component_multiline_edit": ('#75bfff', '<rect x="1.5" y="2" width="13" height="12"/><path d="M4 5h8M4 8h8M4 11h5"/>'),
    "component_checkbox": ('#7fc98d', '<rect x="1.5" y="3" width="10" height="10" rx="1"/><path stroke-width="1.5" d="m3.5 8 2.2 2.2L10 5.5M13 5h2M13 8h2M13 11h2"/>'),
    "component_radio": ('#c5a5ee', '<circle cx="8" cy="8" r="5.5"/><circle fill="#c5a5ee" cx="8" cy="8" r="2"/>'),
    "component_combo": ('#e4b179', '<rect x="1.5" y="3.5" width="13" height="9"/><path d="M10.5 3.5v9m1.5-5.5 1.2 1.5L14.4 7M4 8h4"/>'),
    "component_listbox": ('#b8c5d1', '<rect x="1.5" y="2" width="13" height="12"/><path d="M5 5h7M5 8h7M5 11h7M3 5h.2M3 8h.2M3 11h.2"/>'),
    "component_picture": ('#96c6a1', '<rect x="1.5" y="2.5" width="13" height="11"/><circle cx="11" cy="5.5" r="1.5"/><path d="m3.5 11 3-3 2 2 1.5-1.5 2.5 2.5"/>'),
    "source_folder": ('#d7ba7d', '<path d="M1.5 4h5l1.5 2h6.5v7H1.5z"/><path d="M1.5 4V2.5h5L8 4h5.5v2"/>'),
    "sources_root": ('#d7ba7d', '<path d="M1.5 4h5l1.5 2h6.5v7H1.5z"/><path stroke="#75bfff" d="m6 8-2 1.5L6 11m4-3 2 1.5-2 1.5"/>'),
    "code_file": ('#75bfff', '<path d="M3 1.5h6L13 5v9.5H3zM9 1.5V5h4"/><path stroke="#a8d9ed" d="M10 7H6v5h4M6 9.5h3"/>'),
    "assembly": ('#e4b179', '<path d="m8 1.5 6 3.2v6.6L8 14.5l-6-3.2V4.7zM2 4.7l6 3.2 6-3.2M8 7.9v6.6"/><path d="m5 3.1 6 3.3v3.1"/>'),
    "subroutine": ('#c3a0e8', '<path d="m8 2 5.5 3.1v5.8L8 14l-5.5-3.1V5.1zM2.5 5.1 8 8l5.5-2.9M8 8v6"/>'),
    "variable": ('#79b9e8', '<path d="m8 3 5 5-5 5-5-5z"/><path d="m5.5 5.5 5 5"/>'),
    "global_variable": ('#7ec6df', '<circle cx="8" cy="8" r="6"/><ellipse cx="8" cy="8" rx="2.7" ry="6"/><path d="M2 8h12"/>'),
    "parameter": ('#9cdcfe', '<path d="M2 8h8M7 5l3 3-3 3M11 3h3v10h-3"/>'),
    "type_definition": ('#dcdcaa', '<rect x="5.5" y="2" width="5" height="4"/><path d="M8 6v3M3.5 9h9M3.5 9v1M12.5 9v1"/><rect x="1.5" y="10" width="4" height="4"/><rect x="10.5" y="10" width="4" height="4"/>'),
    "class": ('#dcdcaa', '<rect x="2" y="2" width="12" height="12" rx="1"/><path d="M2 6h12M5 9h6M5 11.5h4"/>'),
    "type_member": ('#8cc7ea', '<rect x="3" y="3" width="10" height="10"/><path d="M5 8h6M8 5v6"/>'),
    "references_root": ('#c5a5ee', '<path d="m6.5 10-1 1a2.5 2.5 0 0 1-3.5-3.5l3-3a2.5 2.5 0 0 1 3.5 0M9.5 6l1-1A2.5 2.5 0 0 1 14 8.5l-3 3a2.5 2.5 0 0 1-3.5 0M5.5 9.5l5-5"/>'),
    "library": ('#bba2dc', '<rect x="2" y="3" width="3" height="11"/><rect x="6.5" y="3" width="3" height="11"/><path d="m11 3 2-.5 2.5 10.5-2 .5zM2 6h3M6.5 6h3"/>'),
    "support_library": ('#bba2dc', '<rect x="2" y="3" width="3" height="11"/><rect x="6.5" y="3" width="3" height="11"/><path d="m11 3 2-.5 2.5 10.5-2 .5zM2 6h3M6.5 6h3"/>'),
    "flow_control": ('#d7ba7d', '<path d="M8 1v4M8 11v4M2 5h12M2 11h12"/><path d="m5 3 3 2-3 2M11 9l-3 2 3 2"/>'),
    "syntax_command": ('#78b8ec', '<path d="M3 2h10v12H3zM5 5h6M5 8h6M5 11h4"/>'),
    "syntax_hidden": ('#929298', '<path d="M2 8q6-7 12 0-6 7-12 0z"/><path d="m3 3 10 10"/>'),
    "library_function": ('#7fc98d', '<path d="M2 4h5M5 2l2 2-2 2M14 12H9M11 10l-2 2 2 2"/><path d="M8 4a4 4 0 0 1 4 4v4M8 12a4 4 0 0 0-4-4V4"/>'),
    "library_constant": ('#d7ba7d', '<path d="M3 3h10v10H3zM5 6h6M5 9h4"/>'),
    "collapse": ('#c5c5cc', '<path d="M4 3V1.5h10.5V12H13"/><rect x="1.5" y="4" width="10.5" height="10.5" rx="1"/><path d="M4 9.2h5.5"/>'),
    "locate": ('#9cdcfe', '<circle cx="8" cy="8" r="4.5"/><circle cx="8" cy="8" r="1.5"/><path d="M8 1v2.5M8 12.5V15M1 8h2.5M12.5 8H15"/>'),
    "search": ('#9d9da5', '<circle cx="6.5" cy="6.5" r="4.5"/><path d="m10 10 4 4"/>'),
    "new_session": ('#79c0ff', '<path d="M3 2.5h7l3 3v8H3zM10 2.5v3h3M8 8v4M6 10h4"/>'),
    "agent": ('#79c0ff', '<path d="m8 1 1.7 5.3L15 8l-5.3 1.7L8 15l-1.7-5.3L1 8l5.3-1.7z"/>'),
    "send": ('#ffffff', '<path fill="#ffffff" d="m2 2 12 6-12 6 2.4-5.1L9 8 4.4 7.1z"/>'),
    "trash": ('#f2a6a6', '<path d="M3 4h10M6 4V2h4v2M5 6v7h6V6M7 7.5v4M9 7.5v4"/>'),
}

_ALIASES = {
    "globals": "global_variable", "types": "type_definition", "subroutines": "subroutine",
    "parameters": "parameter", "variables": "variable",
    "module_reference": "references_root", "reference_group": "references_root",
    "form_component": "component",
    "windows_root": "form", "resources_root": "resource", "resource_editor": "resource",
}


class SolutionIcons:
    """Render local vector glyphs into cached, high-DPI Qt icons."""

    def __init__(self):
        self._cache: dict[tuple[str, bool], QIcon] = {}

    def icon(self, name: str, muted: bool = False) -> QIcon:
        name = _ALIASES.get(name, name)
        key = name, muted
        if key not in self._cache:
            color, glyph = _GLYPHS.get(name, _GLYPHS["code_file"])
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
