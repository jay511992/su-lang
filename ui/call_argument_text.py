"""调用参数输入框的文本字面量转换，转义符沿用源码写法。"""

from __future__ import annotations


def text_literal_content(value: str) -> str | None:
    """仅提取完整单个双引号字面量，拼接表达式和未闭合输入返回空标记。"""
    text = value.strip()
    if len(text) < 2 or text[0] not in {'"', '“'}:
        return None
    closer = '”' if text[0] == '“' else '"'
    escaped = False
    for index, character in enumerate(text[1:], 1):
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == closer:
            return text[1:index] if index == len(text) - 1 else None
    return None


def quote_text_content(value: str) -> str:
    """补齐文本定界符，保护裸引号、控制符和末尾反斜杠，保留已有转义。"""
    parts = ['"']
    index = 0
    controls = {"\n": r"\n", "\r": r"\r", "\t": r"\t", "\0": r"\0"}
    while index < len(value):
        character = value[index]
        if character == "\\":
            if index + 1 < len(value) and value[index + 1] not in controls:
                parts.append(value[index:index + 2])
                index += 2
                continue
            parts.append(r"\\")
        elif character == '"':
            parts.append(r'\"')
        elif character == '”':
            # 源码标点规范器也接受中文结束引号，正文中的该字符须保护。
            parts.append(r"\u201d")
        else:
            parts.append(controls.get(character, character))
        index += 1
    parts.append('"')
    return "".join(parts)
