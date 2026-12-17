"""代码编辑器使用的纯文本命中与范围计算规则。"""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher


def mapped_character_column(source: str, displayed: str, column: int) -> int:
    """将源码字符列投影到显示文本，兼容移除缩进和规范化命令前缀。"""
    offset = min(max(0, column - 1), len(source))
    for tag, first, last, target_first, _target_last in SequenceMatcher(
        None, source, displayed, autojunk=False,
    ).get_opcodes():
        if first <= offset < last:
            return target_first + (offset - first if tag == "equal" else 0) + 1
    return len(displayed) + 1


def qt_character_offset(text: str, column: int) -> int:
    """把 1-based Unicode 字符列转成 Qt UTF-16 偏移，并限制在当前行内。"""
    prefix = text[:min(max(0, column - 1), len(text))]
    return len(prefix.encode("utf-16-le")) // 2


def python_character_offset(text: str, qt_offset: int) -> int:
    """把 Qt UTF-16 偏移转换为 Python 字符位置。"""
    offset = max(0, qt_offset)
    if text.isascii():
        return min(offset, len(text))
    return len(text.encode("utf-16-le")[:offset * 2].decode("utf-16-le", errors="ignore"))

_IDENTIFIER = re.compile(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*")


@dataclass(frozen=True, slots=True)
class TextRange:
    """零起始、右侧开区间的文本范围。"""

    start: int
    length: int


def identifier_at(text: str, position: int) -> TextRange | None:
    """返回光标位置命中的标识符范围，光标位于词尾时仍视为命中。"""
    position = max(0, min(int(position), len(text)))
    for match in _IDENTIFIER.finditer(text):
        if match.start() <= position <= match.end():
            return TextRange(match.start(), match.end() - match.start())
    return None


def selection_in_block(
    selection_start: int,
    selection_end: int,
    block_start: int,
    block_length: int,
) -> TextRange | None:
    """把文档绝对选区裁剪为当前文本块内的局部范围。"""
    block_start = max(0, int(block_start))
    block_length = max(0, int(block_length))
    start = max(min(int(selection_start), int(selection_end)), block_start)
    end = min(max(int(selection_start), int(selection_end)), block_start + block_length)
    if end <= start:
        return None
    return TextRange(start - block_start, end - start)
