from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, fields, replace
from pathlib import Path
from typing import Any

from model.e_language_colors import (
    DEFAULT_E_LANGUAGE_PALETTE,
    read_e_language_palette,
    settings_from_e_language_palette,
    write_e_language_palette,
)
from model.editor_settings import EditorSettings

_SURFACE_COLOR_FIELDS: tuple[str, ...] = (
    "editor_background", "editor_foreground", "line_number_background", "line_number_foreground",
    "current_line_background", "selection_background", "selection_foreground",
    "table_background", "table_foreground", "table_grid", "table_header_background",
    "table_header_foreground", "table_selection_background", "table_selection_foreground",
)
_SYNTAX_COLOR_FIELDS: tuple[str, ...] = (
    "text_color", "keyword_color", "flow_command_color", "function_color", "builtin_type_color",
    "user_type_color", "constant_color", "parameter_color", "local_variable_color",
    "global_variable_color", "member_variable_color", "component_color", "assembly_color",
    "string_color", "number_color", "comment_color", "operator_color",
)
STYLE_COLOR_FIELDS: tuple[str, ...] = _SURFACE_COLOR_FIELDS + _SYNTAX_COLOR_FIELDS


@dataclass(frozen=True, slots=True)
class EditorStyle:
    """代码编辑器和声明表格共用的完整配色样式。"""

    style_id: str
    name: str
    editor_background: str
    editor_foreground: str
    line_number_background: str
    line_number_foreground: str
    current_line_background: str
    selection_background: str
    selection_foreground: str
    table_background: str
    table_foreground: str
    table_grid: str
    table_header_background: str
    table_header_foreground: str
    table_selection_background: str
    table_selection_foreground: str
    text_color: str = ""
    keyword_color: str = ""
    flow_command_color: str = ""
    function_color: str = ""
    builtin_type_color: str = ""
    user_type_color: str = ""
    constant_color: str = ""
    parameter_color: str = ""
    local_variable_color: str = ""
    global_variable_color: str = ""
    member_variable_color: str = ""
    component_color: str = ""
    assembly_color: str = ""
    string_color: str = ""
    number_color: str = ""
    comment_color: str = ""
    operator_color: str = ""
    cursor_color: str = ""
    e_language_palette: str = ""

    def to_settings(self, base: EditorSettings | None = None) -> EditorSettings:
        """把完整样式合并到现有编辑器行为设置中，不覆盖字体和编辑习惯。"""
        current = base or EditorSettings.defaults()
        values = current.to_dict()
        values.update({
            "style_id": self.style_id,
            "style_name": self.name,
            "style_file": "",
            "e_language_palette": self.e_language_palette,
        })
        values.update(self.color_values())
        values.update({
            "system_function_color": self.function_color,
            "user_function_color": self.function_color,
            "library_function_color": self.function_color,
            "library_type_color": self.user_type_color,
        })
        return EditorSettings.from_mapping(values)

    def color_values(self) -> dict[str, str]:
        values = {field.name: getattr(self, field.name) for field in fields(self)}
        return {key: values[key] for key in (*STYLE_COLOR_FIELDS, "cursor_color") if values.get(key)}

    def to_dict(self) -> dict[str, str]:
        result = {"id": self.style_id, "name": self.name, **self.color_values()}
        if self.e_language_palette:
            result["e_language_palette"] = self.e_language_palette
        return result


_DARK = EditorStyle(
    style_id="dark", name="深色（默认）",
    editor_background="#1e1e1e", editor_foreground="#d4d4d4",
    line_number_background="#1e1e1e", line_number_foreground="#858585",
    current_line_background="#2a2d2e", selection_background="#094771", selection_foreground="#ffffff",
    table_background="#1e1e1e", table_foreground="#d4d4d4", table_grid="#515154",
    table_header_background="#252526", table_header_foreground="#9e9ea2",
    table_selection_background="#263847", table_selection_foreground="#ffffff",
    text_color="#d4d4d4", keyword_color="#c586c0", flow_command_color="#c586c0",
    function_color="#4fc1ff", builtin_type_color="#4ec9b0", user_type_color="#4ec9b0",
    constant_color="#d7ba7d", parameter_color="#9cdcfe", local_variable_color="#9cdcfe",
    global_variable_color="#4fc1ff", member_variable_color="#9cdcfe", component_color="#9cdcfe",
    assembly_color="#4ec9b0", string_color="#ce9178", number_color="#b5cea8", comment_color="#6a9955",
    operator_color="#d4d4d4", cursor_color="#00e5ff",
)
_LIGHT = EditorStyle(
    style_id="light", name="浅色",
    editor_background="#ffffff", editor_foreground="#202124",
    line_number_background="#f0f2f5", line_number_foreground="#6b7280",
    current_line_background="#e8f0fe", selection_background="#c7dbff", selection_foreground="#111827",
    table_background="#ffffff", table_foreground="#202124", table_grid="#d1d5db",
    table_header_background="#e5e7eb", table_header_foreground="#374151",
    table_selection_background="#dbeafe", table_selection_foreground="#111827",
    text_color="#202124", keyword_color="#0000ff", flow_command_color="#0000ff",
    function_color="#795e26", builtin_type_color="#267f99", user_type_color="#267f99",
    constant_color="#0000ff", parameter_color="#001080", local_variable_color="#001080",
    global_variable_color="#267f99", member_variable_color="#267f99", component_color="#001080",
    assembly_color="#267f99", string_color="#a31515", number_color="#098658", comment_color="#008000",
    operator_color="#202124", cursor_color="#202124",
)


def _style_color(value: Any, fallback: str) -> str:
    from model.editor_settings import _color

    return _color(value, fallback)


def style_for_settings(settings: EditorSettings) -> EditorStyle:
    """从当前设置生成运行时完整样式，兼容旧版配置。"""
    values = settings.to_dict()
    return EditorStyle(
        style_id=str(values.get("style_id", "custom")),
        name=str(values.get("style_name", "自定义")),
        e_language_palette=str(values.get("e_language_palette", "")),
        **{key: str(values[key]) for key in (*STYLE_COLOR_FIELDS, "cursor_color")},
    )


def _e_language_default_style() -> EditorStyle:
    settings = settings_from_e_language_palette(
        DEFAULT_E_LANGUAGE_PALETTE,
        style_id="e_language",
        style_name="易语言 5.9（显明配色）",
    )
    return style_for_settings(settings)


_E_LANGUAGE = _e_language_default_style()


def builtin_editor_styles() -> tuple[EditorStyle, ...]:
    """返回不可变内置样式；每个预设都包含表面色与全部语法色。"""
    return (_DARK, _LIGHT, _E_LANGUAGE)


def load_editor_style(path: str | Path) -> EditorStyle:
    """读取 SuLang JSON 或易语言 .clr；旧 JSON 缺字段时沿用深色预设。"""
    source = Path(path).expanduser()
    if source.suffix.casefold() == ".clr":
        imported_palette = read_e_language_palette(source)
        settings = settings_from_e_language_palette(
            imported_palette,
            style_id=f"e_language_{source.stem}",
            style_name=source.stem,
            style_file=str(source),
        )
        return replace(style_for_settings(settings), name=source.stem)
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    if not isinstance(data, Mapping):
        raise TypeError("样式文件根节点必须是 JSON 对象")
    colors = data.get("colors", data)
    if not isinstance(colors, Mapping):
        raise TypeError("样式文件的 colors 字段必须是 JSON 对象")
    fallback = _DARK.to_dict()
    style_id = str(data.get("id", data.get("style_id", source.stem)) or source.stem).strip()
    name = str(data.get("name", style_id) or style_id).strip()
    if not style_id or not name:
        raise ValueError("样式文件必须提供有效的 id 或 name")
    values = {
        key: _style_color(colors.get(key), fallback.get(key, ""))
        for key in (*STYLE_COLOR_FIELDS, "cursor_color")
    }
    palette_text = str(data.get("e_language_palette", ""))
    return replace(EditorStyle(style_id, name, **values), e_language_palette=palette_text)


def save_editor_style(path: str | Path, style: EditorStyle) -> None:
    """按扩展名导出 SuLang JSON 或标准易语言 .clr。"""
    target = Path(path).expanduser()
    if target.suffix.casefold() == ".clr":
        write_e_language_palette(target, style.to_settings())
        return
    payload = {"format": "sulang-editor-style", "version": 1, **style.to_dict()}
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
