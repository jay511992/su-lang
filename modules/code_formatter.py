"""SuLang 基础代码格式化器。

格式化器不依赖 Qt，表格模式和源码模式共享同一套规则，便于后续增加
缩进、换行和项目级格式化选项。当前默认保持空行数量，清理行尾空白，
并移除命令行首部空白字符。
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from modules.core_syntax import CORE_SYNTAX

_COMMAND_HEAD = re.compile(r"^(?P<indent>\s*)(?P<dot>\.?\s*)(?P<name>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)(?=\s|[（(]|$)")
_CPP_MARKERS = ("#嵌入C开始", "#嵌入C结束", ".嵌入C++ 开始", ".嵌入C++ 结束")
_COMMAND_NAMES = frozenset(
    name.casefold()
    for syntax in CORE_SYNTAX
    if syntax.category in {"流程控制", "常用函数"}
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
    return any(line.lstrip().startswith((".程序集", ".子程序", ".参数", ".局部变量", ".如果", ".判断"))
               for line in source.splitlines())


def format_code(source: str, options: FormatOptions | None = None) -> str:
    """格式化一段 SuLang/源码文本并返回新文本。

    命令行只识别命令名称，不会改动 C++ 嵌入块、字符串、注释内容或空行。
    """
    if not isinstance(source, str):
        raise TypeError("代码必须是字符串")
    options = options or FormatOptions()
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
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


def _is_command(name: str) -> bool:
    return name.casefold() in _COMMAND_NAMES


def _is_command_line(line: str, match: re.Match[str]) -> bool:
    """判断普通 SuLang 命令和未注册命令调用。"""
    name = match.group("name")
    if _is_command(name) or match.group("dot"):
        return True
    tail = line[match.end():].lstrip()
    return tail.startswith(("（", "("))
