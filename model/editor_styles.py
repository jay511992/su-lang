from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from model.editor_settings import EditorSettings


@dataclass(frozen=True, slots=True)
class EditorStyle:
    """代码编辑器和声明表格共用的配色样式。"""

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

    def to_settings(self, base: EditorSettings | None = None) -> EditorSettings:
        """把样式颜色合并到现有编辑器行为设置中。"""
        current = base or EditorSettings.defaults()
        values = current.to_dict()
        values.update({
            "style_id": self.style_id,
            "style_file": "",
            "editor_background": self.editor_background,
            "editor_foreground": self.editor_foreground,
            "line_number_background": self.line_number_background,
            "line_number_foreground": self.line_number_foreground,
            "current_line_background": self.current_line_background,
            "selection_background": self.selection_background,
            "selection_foreground": self.selection_foreground,
            "table_background": self.table_background,
            "table_foreground": self.table_foreground,
            "table_grid": self.table_grid,
            "table_header_background": self.table_header_background,
            "table_header_foreground": self.table_header_foreground,
            "table_selection_background": self.table_selection_background,
            "table_selection_foreground": self.table_selection_foreground,
        })
        return EditorSettings.from_mapping(values)

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.style_id,
            "name": self.name,
            "editor_background": self.editor_background,
            "editor_foreground": self.editor_foreground,
            "line_number_background": self.line_number_background,
            "line_number_foreground": self.line_number_foreground,
            "current_line_background": self.current_line_background,
            "selection_background": self.selection_background,
            "selection_foreground": self.selection_foreground,
            "table_background": self.table_background,
            "table_foreground": self.table_foreground,
            "table_grid": self.table_grid,
            "table_header_background": self.table_header_background,
            "table_header_foreground": self.table_header_foreground,
            "table_selection_background": self.table_selection_background,
            "table_selection_foreground": self.table_selection_foreground,
        }


_DARK = EditorStyle(
    "dark", "深色（默认）", "#1e1e1e", "#d4d4d4", "#1e1e1e", "#858585",
    "#2a2d2e", "#094771", "#ffffff", "#1e1e1e", "#d4d4d4", "#515154",
    "#252526", "#9e9ea2", "#263847", "#ffffff",
)
_LIGHT = EditorStyle(
    "light", "浅色", "#ffffff", "#202124", "#f0f2f5", "#6b7280",
    "#e8f0fe", "#c7dbff", "#111827", "#ffffff", "#202124", "#d1d5db",
    "#e5e7eb", "#374151", "#dbeafe", "#111827",
)


def builtin_editor_styles() -> tuple[EditorStyle, ...]:
    """返回内置样式；每次调用都返回不可变样式对象。"""
    return (_DARK, _LIGHT)


def _style_color(value: Any, fallback: str) -> str:
    from model.editor_settings import _color

    return _color(value, fallback)


def load_editor_style(path: str | Path) -> EditorStyle:
    """读取 JSON 样式文件，缺少字段时使用深色样式的对应值。"""
    source = Path(path).expanduser()
    data = json.loads(source.read_text(encoding="utf-8-sig"))
    if not isinstance(data, Mapping):
        raise TypeError("样式文件根节点必须是 JSON 对象")
    fallback = _DARK.to_dict()
    style_id = str(data.get("id", data.get("style_id", source.stem)) or source.stem).strip()
    name = str(data.get("name", style_id) or style_id).strip()
    if not style_id or not name:
        raise ValueError("样式文件必须提供有效的 id 或 name")
    values = {
        key: _style_color(data.get(key), fallback[key])
        for key in fallback
        if key not in {"id", "name"}
    }
    return EditorStyle(style_id, name, **values)


def style_for_settings(settings: EditorSettings) -> EditorStyle:
    """从当前设置生成运行时样式，兼容旧版仅保存颜色字段的配置。"""
    values = settings.to_dict()
    return EditorStyle(
        str(values.get("style_id", "custom")),
        str(values.get("style_name", "自定义")),
        **{
            key: str(values[key])
            for key in _DARK.to_dict()
            if key not in {"id", "name"}
        },
    )
