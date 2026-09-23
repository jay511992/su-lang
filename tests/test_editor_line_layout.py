"""正文行距、中文垂直居中与真实 Qt 光标命中的定向回归。"""

from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import QApplication

from ui.table_code_editor import TableCodeEditor


@pytest.fixture(params=[False, True], ids=["standalone", "embedded"])
def editor(qtbot, request):
    widget = TableCodeEditor(embedded=request.param)
    qtbot.addWidget(widget)
    widget.resize(540, 420)
    widget.show()
    yield widget
    widget.stop_deferred_updates()


@pytest.mark.parametrize("spacing", [1.0, 1.25, 1.5, 2.0])
def test_chinese_lines_center_text_and_cursor_without_height_drift(editor, spacing, qtbot):
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing))
    editor.setPlainText("中文居中 ABC123\n第二行中文\n末行中文")
    QApplication.processEvents()
    heights = []
    for number in range(editor.document().blockCount()):
        block = editor.document().findBlockByNumber(number)
        height = editor.blockBoundingRect(block).height()
        heights.append(height)
        line = block.layout().lineAt(0)
        bottom_margin = editor.document().documentMargin() if not block.next().isValid() else 0
        bottom = height - bottom_margin - line.y() - line.height()
        assert line.y() == pytest.approx(bottom)
        top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + 2)
        editor.setTextCursor(cursor)
        cursor_rect = editor.cursorRect(cursor)
        assert abs(cursor_rect.top() - (top + line.y())) <= 1
        qtbot.mouseClick(editor.viewport(), Qt.MouseButton.LeftButton,
                         pos=QPoint(cursor_rect.left(), cursor_rect.center().y()))
        assert editor.textCursor().position() == cursor.position()
    for _ in range(3):
        editor.viewport().repaint()
        assert [editor.blockBoundingRect(editor.document().findBlockByNumber(i)).height()
                for i in range(3)] == heights


def test_spacing_reset_and_wrapping_keep_each_visual_line_centered(editor):
    editor.setPlainText("中文混排 ABC123 " * 28 + "\n尾行")
    source = editor.toPlainText()
    for spacing in (2.0, 1.25, 1.0):
        editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing, word_wrap=True))
        QApplication.processEvents()
        undo_steps = editor.document().availableUndoSteps()
        block = editor.document().firstBlock()
        height = editor.blockBoundingRect(block).height()
        layout = block.layout()
        assert layout.lineCount() > 1
        top = 0.0
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            assert line.y() - top == pytest.approx(line.height() * (spacing - 1) / 2)
            top += line.height() * spacing
        assert height == pytest.approx(top)
        assert editor.toPlainText() == source
        assert editor.document().availableUndoSteps() == undo_steps


@pytest.mark.parametrize("editor", [False], indirect=True, ids=["standalone"])
def test_scrolled_chinese_line_cursor_uses_centered_layout(editor):
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=1.5))
    editor.setPlainText("\n".join(f"中文第 {i} 行" for i in range(80)))
    cursor = QTextCursor(editor.document().findBlockByNumber(65))
    editor.setTextCursor(cursor)
    editor.ensureCursorVisible()
    QApplication.processEvents()
    point = editor.cursorRect(cursor).center()
    assert editor.viewport().rect().contains(point)
    assert editor.cursorForPosition(point).blockNumber() == 65


def test_selection_background_follows_centered_chinese_text(editor):
    editor.apply_editor_settings(replace(
        editor.editor_settings, line_spacing=2.0, selection_background="#147bc3",
        highlight_current_line=False,
    ))
    editor.setPlainText("中文选区 ABC\n下一行")
    editor.setFocus()
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.movePosition(QTextCursor.MoveOperation.Right, QTextCursor.MoveMode.KeepAnchor, 3)
    editor.setTextCursor(cursor)
    QApplication.processEvents()
    image = editor.viewport().grab().toImage()
    selected_rows = [y for y in range(image.height())
                     if any(image.pixelColor(x, y) == QColor("#147bc3") for x in range(image.width()))]
    assert selected_rows
    block = editor.document().firstBlock()
    top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
    line = block.layout().lineAt(0)
    assert abs(min(selected_rows) - (top + line.y())) <= 1
    assert abs(max(selected_rows) + 1 - (top + line.y() + line.height())) <= 1
    assert min(selected_rows) > top
