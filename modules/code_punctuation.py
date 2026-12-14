"""SuLang 代码标点规范化。

编辑器输入、候选补全和源码序列化共用本模块，确保代码结构只使用
英文半角符号。字符串正文与注释属于用户文本，不改写其中的中文标点。
"""

from __future__ import annotations

import re
from functools import lru_cache

from modules.system_keywords import (
    BINARY_SYSTEM_KEYWORDS,
    PREFIX_SYSTEM_KEYWORDS,
    match_system_keyword,
)

_CODE_PUNCTUATION = str.maketrans({
    "（": "(",
    "）": ")",
    "，": ",",
    "；": ";",
    "：": ":",
    "［": "[",
    "］": "]",
    "【": "[",
    "】": "]",
    "｛": "{",
    "｝": "}",
    "＋": "+",
    "－": "-",
    "＊": "*",
    "／": "/",
    "％": "%",
    "×": "*",
    "÷": "/",
    "＜": "<",
    "＞": ">",
    "＝": "=",
    # 易语言源码常直接使用数学关系符；必须补成 ASCII 运算符，否则
    # 语法预检会把“参数 ≤ 0”误判成两个表达式缺少运算符。
    "≤": "<=",
    "≥": ">=",
    "≠": "!=",
    "≡": "==",
    "≈": "==",
    "！": "!",
    "＆": "&",
    "｜": "|",
    "＾": "^",
    "～": "~",
    "？": "?",
    "．": ".",
    "＃": "#",
    "＠": "@",
    "＄": "$",
    "＼": "\\",
})

_QUOTE_PAIRS = {
    '"': ('"', '"'),
    "“": ("”", '"'),
    "'": ("'", "'"),
    "‘": ("’", "'"),
}


def normalize_code_punctuation(text: str) -> str:
    """把代码结构符号转换为英文半角形式。

    支持跨行块注释，并识别英文和中文字符串引号。中文引号只转换定界符，
    引号内的逗号、括号等正文保持原样；行注释和块注释也完整保留。
    """
    value = str(text)
    result: list[str] = []
    quote_closer = ""
    quote_output = ""
    escaped = False
    line_comment = False
    block_comment = False
    index = 0
    line_start = 0

    while index < len(value):
        character = value[index]
        following = value[index + 1] if index + 1 < len(value) else ""

        if line_comment:
            result.append(character)
            if character == "\n":
                line_comment = False
                line_start = index + 1
            index += 1
            continue

        if block_comment:
            result.append(character)
            if character == "*" and following == "/":
                result.append(following)
                block_comment = False
                index += 2
            else:
                if character == "\n":
                    line_start = index + 1
                index += 1
            continue

        if quote_closer:
            if escaped:
                result.append(character)
                escaped = False
            elif character == "\\":
                result.append(character)
                escaped = True
            elif character == quote_closer or (
                quote_closer == '"' and character == "”"
            ) or (
                quote_closer == "'" and character == "’"
            ):
                result.append(quote_output)
                quote_closer = ""
                quote_output = ""
            else:
                result.append(character)
            index += 1
            continue

        normalized_pair = character.translate(_CODE_PUNCTUATION) + following.translate(
            _CODE_PUNCTUATION
        )
        if normalized_pair in {"//", "/*"}:
            result.extend(normalized_pair)
            line_comment = normalized_pair == "//"
            block_comment = normalized_pair == "/*"
            index += 2
            continue

        if character in {"'", "‘"} and _starts_apostrophe_comment(
            value, index, line_start
        ):
            result.append(character)
            line_comment = True
            index += 1
            continue

        quote = _QUOTE_PAIRS.get(character)
        if quote is not None:
            quote_closer, quote_output = quote
            result.append(quote_output)
            index += 1
            continue

        result.append(character.translate(_CODE_PUNCTUATION))
        if character == "\n":
            line_start = index + 1
        index += 1

    return "".join(result)


def normalize_code_input(text: str, prefix: str = "") -> str:
    """按插入位置前的源码状态规范一段新输入。"""
    prefix_value = str(prefix)
    return normalize_code_punctuation(prefix_value + str(text))[len(prefix_value):]


@lru_cache(maxsize=4096)
def normalize_code_spacing(text: str) -> str:
    """统一代码调用、参数分隔符和二元运算符周围的空格。

    本函数会先统一代码标点，再保护字符串、字符字面量和注释。空参数槽
    保留一个可见空格，便于补全后直接在括号内填写参数。

    这是无副作用的纯字符串函数，且同一源码行会在序列化、断点行号计算和
    代码生成中反复出现，因此带上限缓存以避免重复计算。调用方须传入不可
    变的 ``str``；编辑器输入和生成器均满足该前提。
    """
    value = normalize_code_punctuation(str(text))
    masked, protected = _mask_protected_text(value)
    formatted = "\n".join(_format_code_line(line) for line in masked.split("\n"))
    for marker, original in protected:
        formatted = formatted.replace(marker, original)
    return formatted


def empty_call_completion(name: str, parameter_count: int) -> tuple[str, int]:
    """生成带空参数槽的调用补全文本及首参数光标偏移。"""
    count = max(0, int(parameter_count))
    if count == 0:
        return f"{name} ()", -1
    arguments = ", ".join("" for _ in range(count))
    return f"{name} ({arguments})", -(len(arguments) + 1)


_PROTECTED_MARKER = re.compile(r"\ue000(?P<index>\d+)\ue001")
_MULTI_OPERATORS = (
    "<<=", ">>=", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/=", "%=",
    "&&", "||", "&=", "|=", "^=", "<<", ">>", "++", "--", "->",
)
_ALWAYS_BINARY_OPERATORS = frozenset({
    "=", "==", "!=", "<", ">", "<=", ">=", "+=", "-=", "*=", "/=", "%=",
    "&&", "||", "&=", "|=", "^=", "<<", ">>",
})
_AMBIGUOUS_BINARY_OPERATORS = frozenset({"+", "-", "*", "/", "%", "&", "|", "^"})
_OPENING_TOKENS = frozenset({"(", "[", "{"})
_CLOSING_TOKENS = frozenset({")", "]", "}"})


def _mask_protected_text(text: str) -> tuple[str, list[tuple[str, str]]]:
    """把字符串与注释替换为不会参与格式化的占位符。"""
    result: list[str] = []
    protected: list[tuple[str, str]] = []
    index = 0
    line_start = 0
    while index < len(text):
        character = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if character == "/" and following in {"/", "*"}:
            end = _comment_end(text, index, following == "*")
            _append_protected(result, protected, text[index:end])
            line_break = text.rfind("\n", index, end)
            if line_break >= 0:
                line_start = line_break + 1
            index = end
            continue
        if character == "'" and _starts_apostrophe_comment(text, index, line_start):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            _append_protected(result, protected, text[index:end])
            index = end
            continue
        if character in {'"', "'"}:
            end = _quoted_end(text, index, character)
            _append_protected(result, protected, text[index:end])
            line_break = text.rfind("\n", index, end)
            if line_break >= 0:
                line_start = line_break + 1
            index = end
            continue
        result.append(character)
        if character == "\n":
            line_start = index + 1
        index += 1
    return "".join(result), protected


def _append_protected(
    result: list[str],
    protected: list[tuple[str, str]],
    value: str,
) -> None:
    """保护文本内容，同时把换行留给行级格式化处理。"""
    chunks = value.split("\n")
    for index, chunk in enumerate(chunks):
        if chunk:
            marker = f"\ue000{len(protected)}\ue001"
            protected.append((marker, chunk))
            result.append(marker)
        if index + 1 < len(chunks):
            result.append("\n")


def _comment_end(text: str, start: int, block: bool) -> int:
    """返回行注释或块注释的结束位置。"""
    if not block:
        end = text.find("\n", start)
        return len(text) if end < 0 else end
    end = text.find("*/", start + 2)
    return len(text) if end < 0 else end + 2


def _quoted_end(text: str, start: int, quote: str) -> int:
    """返回字符串或字符字面量的结束位置。"""
    escaped = False
    for index in range(start + 1, len(text)):
        character = text[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == quote:
            return index + 1
    return len(text)


def _format_code_line(line: str) -> str:
    """格式化单行非保护代码。"""
    tokens, gaps = _tokenize_code_line(line)
    if not tokens:
        return line
    binary = {
        index
        for index, token in enumerate(tokens)
        if _is_binary_operator(tokens, index, token)
    }
    result = [gaps[0], tokens[0]]
    for index in range(1, len(tokens)):
        previous = tokens[index - 1]
        current = tokens[index]
        gap = gaps[index]
        if (
            index - 1 in binary
            or index in binary
            or current == "(" and _is_callable_token(previous)
        ):
            gap = " "
        elif previous == "(":
            gap = ""
        elif current == ")":
            gap = " " if previous == "," and _comma_starts_empty_slot(tokens, index - 1) else ""
        elif current == ",":
            gap = " " if previous == "," else ""
        elif previous == ",":
            gap = " "
        result.extend((gap, current))
    result.append(gaps[-1])
    return "".join(result)


def _tokenize_code_line(line: str) -> tuple[list[str], list[str]]:
    """拆分代码符号，并保留每两个符号之间的原始空白。"""
    tokens: list[str] = []
    gaps: list[str] = []
    index = 0
    whitespace_start = 0
    while index < len(line):
        if line[index].isspace():
            index += 1
            continue
        gaps.append(line[whitespace_start:index])
        marker = _PROTECTED_MARKER.match(line, index)
        if marker is not None:
            tokens.append(marker.group(0))
            index = marker.end()
            whitespace_start = index
            continue
        keyword = match_system_keyword(line, index)
        if keyword is not None:
            tokens.append(keyword.name)
            index += len(keyword.name)
            whitespace_start = index
            continue
        operator = next((item for item in _MULTI_OPERATORS if line.startswith(item, index)), "")
        if operator:
            tokens.append(operator)
            index += len(operator)
            whitespace_start = index
            continue
        character = line[index]
        if character.isalnum() or character == "_" or "\u4e00" <= character <= "\u9fff":
            end = index + 1
            while end < len(line):
                following = line[end]
                if not (
                    following.isalnum()
                    or following == "_"
                    or "\u4e00" <= following <= "\u9fff"
                ):
                    break
                end += 1
            tokens.append(line[index:end])
            index = end
        else:
            tokens.append(character)
            index += 1
        whitespace_start = index
    gaps.append(line[whitespace_start:])
    return tokens, gaps


def _is_callable_token(token: str) -> bool:
    """判断左括号前的符号是否可作为调用目标。"""
    if token in _CLOSING_TOKENS:
        return True
    if _PROTECTED_MARKER.fullmatch(token):
        return False
    return bool(token) and (
        token[0].isalnum()
        or token[0] == "_"
        or "\u4e00" <= token[0] <= "\u9fff"
    )


def _is_binary_operator(tokens: list[str], index: int, token: str) -> bool:
    """判断运算符在当前位置是否为二元形式。"""
    if token in _ALWAYS_BINARY_OPERATORS or token in BINARY_SYSTEM_KEYWORDS:
        return True
    if token not in _AMBIGUOUS_BINARY_OPERATORS or index == 0 or index + 1 >= len(tokens):
        return False
    previous = tokens[index - 1]
    following = tokens[index + 1]
    if previous in _OPENING_TOKENS or previous == "," or _is_operator_token(previous):
        return False
    return following not in _CLOSING_TOKENS and following != ","


def _is_operator_token(token: str) -> bool:
    """判断符号是否属于一元或二元运算符。"""
    return (
        token in _ALWAYS_BINARY_OPERATORS
        or token in _AMBIGUOUS_BINARY_OPERATORS
        or token in BINARY_SYSTEM_KEYWORDS
        or token in PREFIX_SYSTEM_KEYWORDS
        or token in {"!", "~", "++", "--"}
    )


def _comma_starts_empty_slot(tokens: list[str], index: int) -> bool:
    """判断逗号后是否需要保留末尾空参数槽。"""
    return index > 0 and tokens[index - 1] in {"(", ","}


def _starts_apostrophe_comment(text: str, index: int, line_start: int) -> bool:
    """识别易源码单引号注释，同时保留完整的字符字面量。

    易源码里已注释掉的流程行常写成 ``.' 如果真 (...)``：单引号前还有
    一个点号。这种情况同样属于行注释，不能把整行当成未闭合字符串。
    """
    prefix = text[line_start:index]
    trimmed = prefix.rstrip()
    if trimmed and not prefix[-1].isspace() and not trimmed.endswith((".", "．")):
        return False
    escaped = False
    for character in text[index + 1:]:
        if character == "\n":
            break
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character in {"'", "’"}:
            return False
    return True


__all__ = [
    "empty_call_completion",
    "normalize_code_input",
    "normalize_code_punctuation",
    "normalize_code_spacing",
]
