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


@dataclass(frozen=True, slots=True)
class EditorSettings:
    """跨项目共享的代码编辑器设置。"""

    FLOW_LINE_STYLES: ClassVar[tuple[str, ...]] = ("solid", "dash", "dot", "dash_dot")

    # 字号单位为点（8～36）；缩进宽度为字符数（2～8），表格正文保留逻辑缩进。
    font_family: str = "Consolas"
    font_size: int = 10
    tab_width: int = 4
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
    constant_color: str = "#d7ba7d"
    parameter_color: str = "#9cdcfe"
    local_variable_color: str = "#9cdcfe"
    global_variable_color: str = "#4fc1ff"
    member_variable_color: str = "#9cdcfe"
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
        return cls(
            font_family=family,
            font_size=_bounded_int(values.get("font_size"), defaults.font_size, 8, 36),
            tab_width=_bounded_int(values.get("tab_width"), defaults.tab_width, 2, 8),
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
            system_function_color=_color(
                values.get("system_function_color"), defaults.system_function_color
            ),
            user_function_color=_color(
                values.get("user_function_color"), defaults.user_function_color
            ),
            builtin_type_color=_color(values.get("builtin_type_color"), defaults.builtin_type_color),
            user_type_color=_color(values.get("user_type_color"), defaults.user_type_color),
            library_function_color=_color(
                values.get("library_function_color"), defaults.library_function_color
            ),
            library_type_color=_color(values.get("library_type_color"), defaults.library_type_color),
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
