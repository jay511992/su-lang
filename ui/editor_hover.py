"""按编辑器实际文字布局识别悬停名称，拒绝附近空白与受保护文本。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextLine

from modules.code_context import in_protected_code
from ui.editor_geometry import FLOW_LANE_OFFSET
from ui.text_ranges import identifier_at, qt_character_offset

if TYPE_CHECKING:
    from ui.code_editor import CodeEditor


def completion_hover_target(editor: CodeEditor, point: QPoint) -> tuple[int, int, int, str] | None:
    """返回真正位于名称字形范围内的目标，偏移统一使用 Unicode 字符。"""
    if not editor.viewport().rect().contains(point):
        return None
    block = editor.cursorForPosition(point).block()
    if not block.isValid() or not block.isVisible() or editor._is_embedded_or_comment(block):
        return None
    text = block.text()
    block_top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
    layout = block.layout()
    if layout is None:
        return None
    row_number = block.blockNumber()
    row = editor._flow_layout.rows[row_number] if row_number < len(editor._flow_layout.rows) else None
    origin_x = editor.contentOffset().x()
    if row is not None:
        origin_x -= editor._aligned_body_shift(block, row)
        if editor._external_line_number_area and row.lane_indents:
            origin_x += FLOW_LANE_OFFSET
    for index in range(layout.lineCount()):
        line = layout.lineAt(index)
        if not block_top + line.y() <= point.y() < block_top + line.y() + line.height():
            continue
        source_x = point.x() - origin_x
        offset = line.xToCursor(source_x, QTextLine.CursorPosition.CursorOnCharacter)
        position = len(text.encode("utf-16-le")[:offset * 2].decode("utf-16-le", errors="ignore"))
        match = identifier_at(text, position)
        if match is None or position >= match.start + match.length:
            return None
        if in_protected_code(text, match.start, block_comment=bool(row and row.in_block_comment)):
            return None
        first = max(line.textStart(), qt_character_offset(text, match.start + 1))
        last = min(line.textStart() + line.textLength(), qt_character_offset(text, match.start + match.length + 1))
        left = line.cursorToX(first)[0]
        right = line.cursorToX(last)[0]
        if min(left, right) <= source_x < max(left, right):
            return row_number, match.start, match.length, text[match.start:match.start + match.length]
    return None
