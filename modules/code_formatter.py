"""SuLang 基础代码格式化器。

格式化器不依赖 Qt，表格模式和源码模式共享同一套规则，便于后续增加
缩进、换行和项目级格式化选项。当前默认保持空行数量，清理行尾空白，
并移除命令行首部空白字符。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from modules.code_punctuation import normalize_code_spacing
from modules.core_syntax import CORE_SYNTAX
from modules.flow_commands import flow_command_spec

_COMMAND_HEAD = re.compile(r"^(?P<indent>\s*)(?P<dot>\.?\s*)(?P<name>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)(?=\s|[（(]|$)")
_CPP_MARKERS = ("#嵌入C开始", "#嵌入C结束", ".嵌入C++ 开始", ".嵌入C++ 结束")
_COMMAND_NAMES = frozenset(
    name.casefold()
    for syntax in CORE_SYNTAX
    if syntax.category == "流程控制"
    for name in (syntax.name, syntax.english_name)
    if name
)


@dataclass(frozen=True, slots=True)
class FormatOptions:
    """基础格式化选项，保留扩展空间。"""

    strip_command_leading_whitespace: bool = True
    trim_trailing_whitespace: bool = True
    preserve_blank_lines: bool = True


def is_sulang_source(source: str) -> bool:
    """判断文本是否为 SuLang 结构源码，而不是 C++ 源码。"""
    for line in source.splitlines():
        match = _COMMAND_HEAD.match(line)
        if match and "." in match.group("dot"):
            name = match.group("name")
            if name in {"程序集", "子程序", "参数", "局部变量"} or flow_command_spec(name):
                return True
    return False


def format_code(source: str, options: FormatOptions | None = None) -> str:
    """格式化一段 SuLang/源码文本并返回新文本。

    命令行只识别命令名称，不会改动 C++ 嵌入块、字符串、注释内容或空行。
    """
    if not isinstance(source, str):
        raise TypeError("代码必须是字符串")
    options = options or FormatOptions()
    normalized_source = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = _normalize_spacing_outside_embeds(normalized_source).split("\n")
    result: list[str] = []
    in_embed = False
    for raw_line in lines:
        line = raw_line.rstrip() if options.trim_trailing_whitespace else raw_line
        stripped = line.strip()
        if stripped in _CPP_MARKERS:
            in_embed = stripped in {"#嵌入C开始", ".嵌入C++ 开始"}
            result.append(stripped)
            continue
        if in_embed or not stripped or stripped.startswith(("//", "/*", "*", "'")):
            result.append(line)
            continue
        match = _COMMAND_HEAD.match(line)
        if options.strip_command_leading_whitespace and match and _is_command_line(line, match):
            start = match.start("dot") if match.group("dot").strip() else match.start("name")
            result.append(line[start:])
        else:
            result.append(line)
    return "\n".join(result)


def format_lines(lines: Iterable[str], options: FormatOptions | None = None) -> list[str]:
    """格式化行序列，供表格模型和测试使用。"""
    return format_code("\n".join(lines), options).split("\n")


def leading_columns(text: str, tab_width: int = 4) -> int:
    """返回一行前导空白的显示列数。"""
    columns = 0
    for char in text:
        if char == " ":
            columns += 1
        elif char == "\t":
            columns += tab_width - columns % tab_width
        else:
            break
    return columns


def normalize_blank_line(text: str, indent: int = 0) -> str:
    """将空行规范为指定缩进，去除多余空格和制表符。"""
    if text.strip():
        return text
    return " " * max(0, int(indent))


def trim_nonblank_line_ends(source: str) -> str:
    """清理非空代码行的尾随空白，保留空行中的结构缩进占位符。"""
    if not isinstance(source, str):
        raise TypeError("代码必须是字符串")
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line if not line.strip() else line.rstrip() for line in normalized.split("\n"))


def normalize_line_indent(text: str, indent: int = 0) -> str:
    """把代码行首空白规范到目标列。"""
    target = " " * max(0, int(indent))
    if not text.strip():
        return target
    return target + text.lstrip()


def newline_indent(*, role: str, active: bool, minimum_indent: int = 0,
                   current_indent: int = 0, next_indent: int = 0) -> int:
    """计算回车后新行缩进，普通代码行始终从零列开始。"""
    if role == "tail":
        return max(0, int(minimum_indent))
    if role in {"start", "branch"}:
        return max(0, int(minimum_indent) + 4)
    if active:
        return max(0, int(next_indent or minimum_indent))
    return 0


def _is_command(name: str) -> bool:
    return name.casefold() in _COMMAND_NAMES


def _is_command_line(line: str, match: re.Match[str]) -> bool:
    """判断普通 SuLang 命令和未注册命令调用。"""
    name = match.group("name")
    if _is_command(name) or match.group("dot"):
        return True
    tail = line[match.end():].lstrip()
    return tail.startswith(("（", "("))


def _normalize_spacing_outside_embeds(source: str) -> str:
    """只格式化 SuLang 段，完整保留嵌入的 C++ 源码。"""
    result: list[str] = []
    pending: list[str] = []
    in_embed = False

    def flush_pending() -> None:
        if pending:
            result.extend(normalize_code_spacing("\n".join(pending)).split("\n"))
            pending.clear()

    for line in source.split("\n"):
        stripped = line.strip()
        if not in_embed and stripped in {"#嵌入C开始", ".嵌入C++ 开始"}:
            flush_pending()
            result.append(line)
            in_embed = True
        elif in_embed:
            result.append(line)
            if stripped in {"#嵌入C结束", ".嵌入C++ 结束"}:
                in_embed = False
        else:
            pending.append(line)
    flush_pending()
    return "\n".join(result)
