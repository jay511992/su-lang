"""代码编辑器使用的纯文本命中与范围计算规则。"""

import re
from dataclasses import dataclass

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
