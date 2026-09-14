"""代码编辑器使用的纯文本输入规范化规则。"""

from __future__ import annotations


def _leading_whitespace_length(text: str) -> int:
    """返回行首空白字符数，保持与编辑器既有空白识别规则一致。"""
    return len(text) - len(text.lstrip())


def normalize_paste_text(text: str, target_line: str, *, target_valid: bool = True) -> str:
    """清理粘贴文本的公共缩进，并让后续行继承目标行缩进。

    全空白输入只统一换行符，不改写其中的空白字符，以保持用户粘贴
    空白内容时的既有行为。
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    nonblank = [line for line in lines if line.strip()]
    if not nonblank:
        return normalized

    common_indent = min(_leading_whitespace_length(line) for line in nonblank)
    leading = _leading_whitespace_length(target_line) if target_valid else 0
    target_indent = len(target_line[:leading].expandtabs(4)) if target_valid else 0
    for index, line in enumerate(lines):
        cleaned = line.rstrip()
        if not cleaned:
            # 首行不额外插入缩进；后续空行保留目标正文的缩进占位。
            lines[index] = "" if index == 0 else " " * target_indent
            continue
        relative = cleaned[common_indent:] if len(cleaned) >= common_indent else cleaned.lstrip()
        lines[index] = relative if index == 0 else " " * target_indent + relative
    return "\n".join(lines)


def protected_indent_characters(line: str, minimum_indent: int, *, tab_width: int = 4) -> int:
    """计算达到最小显示缩进列所需保护的行首字符数。

    制表符按其下一个制表位计算，因此返回值可直接用于文本光标边界，
    同时不会把一个制表符拆成不可表示的部分。
    """
    if minimum_indent <= 0:
        return 0
    if tab_width <= 0:
        raise ValueError("制表符宽度必须大于零")

    leading = line[:_leading_whitespace_length(line)]
    protected = 0
    columns = 0
    for char in leading:
        if columns >= minimum_indent:
            break
        columns += tab_width - columns % tab_width if char == "\t" else 1
        protected += 1
    return protected
