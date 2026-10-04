"""易源码布尔、比较和逻辑关键词的统一定义与转换。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SystemKeyword:
    """描述一个可在易源码表达式中独立使用的系统关键词。"""

    name: str
    cpp: str
    kind: str
    description: str


SYSTEM_KEYWORDS: tuple[SystemKeyword, ...] = (
    SystemKeyword("真", "true", "literal", "逻辑真值。"),
    SystemKeyword("假", "false", "literal", "逻辑假值。"),
    SystemKeyword("大于或等于", ">=", "binary", "左侧值大于或等于右侧值时结果为真。"),
    SystemKeyword("小于或等于", "<=", "binary", "左侧值小于或等于右侧值时结果为真。"),
    SystemKeyword("大于等于", ">=", "binary", "“大于或等于”的兼容写法。"),
    SystemKeyword("小于等于", "<=", "binary", "“小于或等于”的兼容写法。"),
    SystemKeyword("不大于", "<=", "binary", "左侧值不大于右侧值时结果为真。"),
    SystemKeyword("不小于", ">=", "binary", "左侧值不小于右侧值时结果为真。"),
    SystemKeyword("不等于", "!=", "binary", "两侧值不相等时结果为真。"),
    SystemKeyword("等于", "==", "binary", "两侧值相等时结果为真。"),
    SystemKeyword("大于", ">", "binary", "左侧值大于右侧值时结果为真。"),
    SystemKeyword("小于", "<", "binary", "左侧值小于右侧值时结果为真。"),
    SystemKeyword("并且", "&&", "binary", "两侧条件都为真时结果为真。"),
    SystemKeyword("或者", "||", "binary", "任一侧条件为真时结果为真。"),
    SystemKeyword("且", "&&", "binary", "两侧条件都为真时结果为真。"),
    SystemKeyword("或", "||", "binary", "任一侧条件为真时结果为真。"),
    SystemKeyword("与", "&&", "binary", "“且”的兼容写法。"),
    SystemKeyword("非", "!", "prefix", "对后面的逻辑条件取反。"),
)

SYSTEM_KEYWORD_BY_NAME = {item.name: item for item in SYSTEM_KEYWORDS}
SYSTEM_KEYWORD_NAMES = tuple(item.name for item in SYSTEM_KEYWORDS)
BINARY_SYSTEM_KEYWORDS = frozenset(
    item.name for item in SYSTEM_KEYWORDS if item.kind == "binary"
)
PREFIX_SYSTEM_KEYWORDS = frozenset(
    item.name for item in SYSTEM_KEYWORDS if item.kind == "prefix"
)
_MATCH_ORDER = tuple(sorted(SYSTEM_KEYWORDS, key=lambda item: (-len(item.name), item.name)))


def _is_identifier_character(character: str) -> bool:
    """判断字符是否能出现在易源码标识符中。"""
    return bool(character) and (character == "_" or character.isalnum())


def match_system_keyword(value: str, index: int) -> SystemKeyword | None:
    """在指定位置匹配独立关键词，不拆分变量名或函数名。"""
    if index < 0 or index >= len(value):
        return None
    previous = value[index - 1] if index else ""
    if _is_identifier_character(previous):
        return None
    for keyword in _MATCH_ORDER:
        if not value.startswith(keyword.name, index):
            continue
        end = index + len(keyword.name)
        following = value[end] if end < len(value) else ""
        if not _is_identifier_character(following):
            return keyword
    return None


def translate_system_keywords(value: str) -> str:
    """把字符串和备注之外的独立中文关键词转换为 C++ 表达式。"""
    result: list[str] = []
    index = 0
    while index < len(value):
        if value.startswith("//", index):
            result.append(value[index:])
            break
        if value.startswith("/*", index):
            end = value.find("*/", index + 2)
            if end < 0:
                result.append(value[index:])
                break
            result.append(value[index:end + 2])
            index = end + 2
            continue
        character = value[index]
        if character in {'"', "'", "“", "‘"}:
            closer = {"“": "”", "‘": "’"}.get(character, character)
            end = _quoted_end(value, index, closer)
            result.append(value[index:end])
            index = end
            continue
        keyword = match_system_keyword(value, index)
        if keyword is not None:
            result.append(keyword.cpp)
            index += len(keyword.name)
            continue
        result.append(character)
        index += 1
    return "".join(result)


def _quoted_end(value: str, start: int, closer: str) -> int:
    """返回受保护文本的结束位置；未闭合时保护到表达式末尾。"""
    escaped = False
    for index in range(start + 1, len(value)):
        character = value[index]
        if escaped:
            escaped = False
        elif character == "\\" and closer in {'"', "'"}:
            escaped = True
        elif character == closer:
            return index + 1
    return len(value)


__all__ = [
    "BINARY_SYSTEM_KEYWORDS",
    "PREFIX_SYSTEM_KEYWORDS",
    "SYSTEM_KEYWORDS",
    "SYSTEM_KEYWORD_BY_NAME",
    "SYSTEM_KEYWORD_NAMES",
    "SystemKeyword",
    "match_system_keyword",
    "translate_system_keywords",
]
