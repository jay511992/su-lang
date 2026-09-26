"""代码候选使用的字符串与备注位置识别。"""

from __future__ import annotations


def in_protected_code(text: str, position: int, *, block_comment: bool = False) -> bool:
    """判断光标是否位于字符串、字符文本或备注内。"""
    quote = ""
    escaped = False
    comment = block_comment
    index = 0
    end = max(0, min(position, len(text)))
    while index < end:
        char = text[index]
        pair = text[index:index + 2]
        if comment:
            if pair == "*/":
                comment = False
                index += 2
                continue
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif pair == "//":
            return True
        elif pair == "/*":
            comment = True
            index += 2
            continue
        elif char == "'":
            # 易语言单引号从当前位置起始终表示行备注，与流程解析规则一致。
            return True
        elif char in {'"', "“", "‘"}:
            if char == "‘" and _starts_remark(text, index):
                return True
            quote = {"“": "”", "‘": "’"}.get(char, char)
        index += 1
    return bool(comment or quote)


def _starts_remark(text: str, index: int) -> bool:
    """单引号未在本行闭合时视为易语言备注。"""
    prefix = text[:index]
    if prefix.strip() and not prefix[-1].isspace():
        return False
    closer = "’" if text[index] == "‘" else "'"
    escaped = False
    for char in text[index + 1:]:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == closer:
            return False
    return True
