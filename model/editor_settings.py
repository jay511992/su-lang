from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, ClassVar

_COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")


def _as_bool(value: Any, default: bool) -> bool:
    """兼容 QSettings 返回的布尔值、数字和字符串。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    normalized = str(value).strip().casefold()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    """读取整数并限制到设置界面允许的范围。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = default
    return min(maximum, max(minimum, number))


def _color(value: Any, default: str) -> str:
    """只接受完整的 RGB 十六进制颜色。"""
    text = str(value or "").strip()
    return text.lower() if _COLOR_PATTERN.fullmatch(text) else default


def _bounded_float(value: Any, default: float, minimum: float, maximum: float) -> float:
    """读取小数设置并限制在可用范围。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    return round(min(maximum, max(minimum, number)), 2)


def _e_language_palette(value: Any) -> str:
    """规范化内部 CLR 色表；损坏或异常大的元数据直接丢弃。"""
    if value is None or value == "":
        return ""
    parts = value if isinstance(value, (list, tuple)) else str(value).split(",")
    if not 1 <= len(parts) <= 1024:
        return ""
    numbers: list[str] = []
    try:
        for part in parts:
            number = int(str(part).strip(), 10)
            if not 0 <= number <= 0xFFFFFFFF:
                return ""
            numbers.append(str(number))
    except (TypeError, ValueError):
        return ""
    return ",".join(numbers)


@dataclass(frozen=True, slots=True)
class EditorSettings:
    """跨项目共享的代码编辑器设置。"""

    FLOW_LINE_STYLES: ClassVar[tuple[str, ...]] = ("solid", "dash", "dot", "dash_dot")

    # 字号单位为点（8～36）；缩进宽度为字符数（2～8），表格正文保留逻辑缩进。
    font_family: str = "Consolas"
    font_size: int = 10
    # 行间距倍率：1.0 表示默认高度，范围由 from_mapping 统一限制。
    line_spacing: float = 1.0
    tab_width: int = 4
    # 样式来源只保存用户选择，不把样式文件内容写入项目源码。
    style_id: str = "dark"
    style_name: str = "深色（默认）"
    style_file: str = ""
    # 完整保留导入的易语言整数色表，供再次导出时回写未映射项。
    e_language_palette: str = ""
    editor_background: str = "#1e1e1e"
    editor_foreground: str = "#d4d4d4"
    line_number_background: str = "#1e1e1e"
    line_number_foreground: str = "#858585"
    current_line_background: str = "#2a2d2e"
    selection_background: str = "#094771"
    selection_foreground: str = "#ffffff"
    table_background: str = "#1e1e1e"
    table_foreground: str = "#d4d4d4"
    table_grid: str = "#515154"
    table_header_background: str = "#252526"
    table_header_foreground: str = "#9e9ea2"
    table_selection_background: str = "#263847"
    table_selection_foreground: str = "#ffffff"
    # 显示开关只影响编辑器投影，不修改 AST、源码行或断点身份。
    word_wrap: bool = False
    show_line_numbers: bool = True
    show_breakpoint_gutter: bool = True
    highlight_current_line: bool = True
    show_whitespace: bool = False
    # 编辑行为：自动缩进与保存时清理行尾空白，可能调整源码文本。
    auto_indent: bool = True
    trim_trailing_whitespace_on_save: bool = True
    # 自动候选的触发长度限制在 1～8；显式 Ctrl+Space 仍可请求候选。
    auto_completion: bool = True
    completion_min_chars: int = 1
    show_flow_guides: bool = True
    show_fold_markers: bool = True
    # 参考流程图使用细点线，仍可在系统设置中切换为实线或虚线。
    flow_line_style: str = "dot"
    # 流程线宽 1～3 逻辑像素，颜色使用 #RRGGBB；无效设置由 from_mapping 回退。
    flow_line_width: int = 1
    flow_line_color: str = "#ffb000"
    flow_show_arrows: bool = True
    cursor_color: str = "#00e5ff"
    # 光标宽 1～4 逻辑像素；下方语义色与主题底色独立，可在设置界面覆盖。
    cursor_width: int = 2
    text_color: str = "#d4d4d4"
    keyword_color: str = "#c586c0"
    flow_command_color: str = "#c586c0"
    system_function_color: str = "#dcdcaa"
    user_function_color: str = "#4fc1ff"
    builtin_type_color: str = "#4ec9b0"
    user_type_color: str = "#4ec9b0"
    library_function_color: str = "#4fc1ff"
    library_type_color: str = "#4ec9b0"
    # 函数统一颜色；旧版三类函数颜色字段仍保留用于兼容配置。
    function_color: str = "#4fc1ff"
    operator_color: str = "#d4d4d4"
    constant_color: str = "#d7ba7d"
    parameter_color: str = "#9cdcfe"
    local_variable_color: str = "#9cdcfe"
    global_variable_color: str = "#4fc1ff"
    member_variable_color: str = "#9cdcfe"
    # 窗体设计器中的组件实例名；易语言 CLR 第 59 项“所引用窗口组件名称前景”。
    component_color: str = "#9cdcfe"
    assembly_color: str = "#4ec9b0"
    string_color: str = "#ce9178"
    number_color: str = "#b5cea8"
    comment_color: str = "#6a9955"

    @classmethod
    def defaults(cls) -> EditorSettings:
        return cls()

    @classmethod
    def from_mapping(cls, values: Mapping[str, Any] | None) -> EditorSettings:
        """从持久化字典读取设置，损坏或过期的值自动回退。"""
        values = values or {}
        defaults = cls()
        style = str(values.get("flow_line_style", defaults.flow_line_style) or "").strip().casefold()
        if style not in cls.FLOW_LINE_STYLES:
            style = defaults.flow_line_style
        family = str(values.get("font_family", defaults.font_family) or "").strip() or defaults.font_family
        # 用户类型和支持库类型统一使用同一颜色，兼容旧版本两个字段。
        user_type_color = _color(values.get("user_type_color"), defaults.user_type_color)
        library_type_color = _color(values.get("library_type_color"), defaults.library_type_color)
        if "data_type_color" in values:
            data_type_color = _color(values.get("data_type_color"), defaults.user_type_color)
        elif user_type_color != defaults.user_type_color:
            data_type_color = user_type_color
        elif library_type_color != defaults.library_type_color:
            data_type_color = library_type_color
        else:
            data_type_color = defaults.user_type_color
        configured_function_color = _color(values.get("function_color"), defaults.function_color)
        if "function_color" not in values:
            configured_function_color = next(
                (
                    color for color, default in (
                        (_color(values.get("user_function_color"), defaults.user_function_color), defaults.user_function_color),
                        (_color(values.get("library_function_color"), defaults.library_function_color), defaults.library_function_color),
                        (_color(values.get("system_function_color"), defaults.system_function_color), defaults.system_function_color),
                    ) if color != default
                ),
                defaults.function_color,
            )
        style_id = str(values.get("style_id", defaults.style_id) or defaults.style_id).strip() or defaults.style_id
        style_name = str(values.get("style_name", defaults.style_name) or defaults.style_name).strip() or defaults.style_name
        style_file = str(values.get("style_file", defaults.style_file) or "").strip()
        return cls(
            font_family=family,
            font_size=_bounded_int(values.get("font_size"), defaults.font_size, 8, 36),
            line_spacing=_bounded_float(values.get("line_spacing"), defaults.line_spacing, 0.8, 2.0),
            tab_width=_bounded_int(values.get("tab_width"), defaults.tab_width, 2, 8),
            style_id=style_id,
            style_name=style_name,
            style_file=style_file,
            e_language_palette=_e_language_palette(values.get("e_language_palette")),
            editor_background=_color(values.get("editor_background"), defaults.editor_background),
            editor_foreground=_color(values.get("editor_foreground"), defaults.editor_foreground),
            line_number_background=_color(values.get("line_number_background"), defaults.line_number_background),
            line_number_foreground=_color(values.get("line_number_foreground"), defaults.line_number_foreground),
            current_line_background=_color(values.get("current_line_background"), defaults.current_line_background),
            selection_background=_color(values.get("selection_background"), defaults.selection_background),
            selection_foreground=_color(values.get("selection_foreground"), defaults.selection_foreground),
            table_background=_color(values.get("table_background"), defaults.table_background),
            table_foreground=_color(values.get("table_foreground"), defaults.table_foreground),
            table_grid=_color(values.get("table_grid"), defaults.table_grid),
            table_header_background=_color(values.get("table_header_background"), defaults.table_header_background),
            table_header_foreground=_color(values.get("table_header_foreground"), defaults.table_header_foreground),
            table_selection_background=_color(values.get("table_selection_background"), defaults.table_selection_background),
            table_selection_foreground=_color(values.get("table_selection_foreground"), defaults.table_selection_foreground),
            word_wrap=_as_bool(values.get("word_wrap"), defaults.word_wrap),
            show_line_numbers=_as_bool(values.get("show_line_numbers"), defaults.show_line_numbers),
            show_breakpoint_gutter=_as_bool(
                values.get("show_breakpoint_gutter"), defaults.show_breakpoint_gutter
            ),
            highlight_current_line=_as_bool(
                values.get("highlight_current_line"), defaults.highlight_current_line
            ),
            show_whitespace=_as_bool(values.get("show_whitespace"), defaults.show_whitespace),
            auto_indent=_as_bool(values.get("auto_indent"), defaults.auto_indent),
            trim_trailing_whitespace_on_save=_as_bool(
                values.get("trim_trailing_whitespace_on_save"),
                defaults.trim_trailing_whitespace_on_save,
            ),
            auto_completion=_as_bool(values.get("auto_completion"), defaults.auto_completion),
            completion_min_chars=_bounded_int(
                values.get("completion_min_chars"), defaults.completion_min_chars, 1, 8
            ),
            show_flow_guides=_as_bool(values.get("show_flow_guides"), defaults.show_flow_guides),
            show_fold_markers=_as_bool(values.get("show_fold_markers"), defaults.show_fold_markers),
            flow_line_style=style,
            flow_line_width=_bounded_int(values.get("flow_line_width"), defaults.flow_line_width, 1, 3),
            flow_line_color=_color(values.get("flow_line_color"), defaults.flow_line_color),
            flow_show_arrows=_as_bool(values.get("flow_show_arrows"), defaults.flow_show_arrows),
            cursor_color=_color(values.get("cursor_color"), defaults.cursor_color),
            cursor_width=_bounded_int(values.get("cursor_width"), defaults.cursor_width, 1, 4),
            text_color=_color(values.get("text_color"), defaults.text_color),
            keyword_color=_color(values.get("keyword_color"), defaults.keyword_color),
            flow_command_color=_color(
                values.get("flow_command_color"), defaults.flow_command_color
            ),
            system_function_color=configured_function_color,
            user_function_color=configured_function_color,
            builtin_type_color=_color(values.get("builtin_type_color"), defaults.builtin_type_color),
            user_type_color=data_type_color,
            library_function_color=configured_function_color,
            library_type_color=data_type_color,
            function_color=configured_function_color,
            operator_color=_color(values.get("operator_color"), defaults.operator_color),
            constant_color=_color(values.get("constant_color"), defaults.constant_color),
            parameter_color=_color(values.get("parameter_color"), defaults.parameter_color),
            local_variable_color=_color(
                values.get("local_variable_color"), defaults.local_variable_color
            ),
            global_variable_color=_color(
                values.get("global_variable_color"), defaults.global_variable_color
            ),
            member_variable_color=_color(
                values.get("member_variable_color"), defaults.member_variable_color
            ),
            component_color=_color(
                values.get("component_color"), defaults.component_color
            ),
            assembly_color=_color(values.get("assembly_color"), defaults.assembly_color),
            string_color=_color(values.get("string_color"), defaults.string_color),
            number_color=_color(values.get("number_color"), defaults.number_color),
            comment_color=_color(values.get("comment_color"), defaults.comment_color),
        )

    def normalized(self) -> EditorSettings:
        """返回经过范围校验的设置副本。"""
        return type(self).from_mapping(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
