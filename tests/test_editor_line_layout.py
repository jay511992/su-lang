"""正文行距、中文垂直居中与真实 Qt 光标命中的定向回归。"""

from dataclasses import replace
from itertools import pairwise

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTextCursor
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
        row_height = height / layout.lineCount()
        for index in range(layout.lineCount()):
            line = layout.lineAt(index)
            assert line.y() - top == pytest.approx((row_height - line.height()) / 2)
            top += row_height
        assert height == pytest.approx(top)
        assert editor.toPlainText() == source
        assert editor.document().availableUndoSteps() == undo_steps


@pytest.mark.parametrize("font_size", [10, 22])
@pytest.mark.parametrize("spacing", [1.0, 1.5])
def test_mixed_language_rows_keep_height_when_chinese_is_inserted(editor, font_size, spacing):
    """纯英文、数字、中文及空行等高，插入中文不能挤动后续行。"""
    editor.apply_editor_settings(replace(editor.editor_settings, font_size=font_size, line_spacing=spacing))
    editor.setPlainText("DSA\n12332asd\n\n中文测试\nAg中文123\n末行")
    QApplication.processEvents()

    def row_tops():
        return [editor.blockBoundingGeometry(editor.document().findBlockByNumber(i)).top()
                for i in range(editor.blockCount())]

    before = row_tops()
    steps = [b - a for a, b in pairwise(before)]
    assert steps == pytest.approx([steps[0]] * len(steps))
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor.insertPlainText("调试")
    QApplication.processEvents()
    assert row_tops() == pytest.approx(before)
    for number in range(editor.blockCount()):
        block = editor.document().findBlockByNumber(number)
        cursor = QTextCursor(block)
        editor.setTextCursor(cursor)
        assert editor.cursorForPosition(editor.cursorRect(cursor).center()).blockNumber() == number
        line = block.layout().lineAt(0)
        assert line.height() <= steps[0]
        assert editor._block_line_middle(block) == round(
            editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top() + steps[0] / 2
        )


def test_current_line_background_height_does_not_follow_chinese_fallback(editor):
    """当前行背景不能因英文行插入中文而单独变高。"""
    editor.setPlainText("ABC123\n中文测试\nAg中文123")
    QApplication.processEvents()
    heights = [editor._block_text_height(editor.document().findBlockByNumber(i)) for i in range(3)]
    assert heights == [heights[0]] * 3
    editor.setTextCursor(QTextCursor(editor.document().firstBlock()))
    editor.insertPlainText("调试")
    QApplication.processEvents()
    assert editor._block_text_height(editor.document().firstBlock()) == heights[0]


def test_current_line_background_centers_english_and_chinese_text(editor):
    """当前行背景中心与中英文首行文字中心保持一致。"""
    editor.setPlainText("ABC123\n中文测试")
    QApplication.processEvents()
    centers = []
    for number in range(2):
        block = editor.document().findBlockByNumber(number)
        layout = block.layout()
        line = layout.lineAt(0)
        block_top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
        text_center = block_top + line.y() + line.height() / 2
        background_top = editor._block_text_top(block)
        background_center = background_top + editor._block_text_height(block) / 2
        centers.append((text_center, background_center))
    assert centers[0][0] == pytest.approx(centers[0][1], abs=0.5)
    assert centers[1][0] == pytest.approx(centers[1][1], abs=0.5)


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


def test_current_line_uses_low_alpha_two_pixel_outer_horizontal_borders(editor):
    """当前行上下线位于文字区域外侧，左右边框不在栏正文交界处重复。"""
    editor.apply_editor_settings(replace(
        editor.editor_settings,
        current_line_background="#147bc3",
        highlight_current_line=True,
    ))
    editor.setPlainText("第一行\n当前行\n第三行")
    editor.setFocus()
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    editor.setTextCursor(cursor)
    QApplication.processEvents()

    image = QImage(editor.viewport().size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(editor.editor_settings.editor_background))
    painter = QPainter(image)
    editor._paint_current_line_background(painter, image.rect())
    painter.end()

    block = editor.document().findBlockByNumber(1)
    block_top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    line = block.layout().lineAt(0)
    top = block_top + round(line.y())
    height = round(line.height())
    bottom = top + height - 1
    border = QColor("#147bc3")
    background = QColor(editor.editor_settings.editor_background)
    # 上下边框位于文字布局矩形外侧，文字行内部保持编辑器底色。
    assert image.pixelColor(image.width() // 2, top) == background
    assert image.pixelColor(image.width() // 2, bottom) == background
    top_color = image.pixelColor(image.width() // 2, top - 1)
    bottom_color = image.pixelColor(image.width() // 2, bottom + 1)
    assert top_color == bottom_color
    assert top_color != background
    assert top_color != border
    assert top_color.getRgb()[3] == 255
    middle_y = (top + bottom) // 2
    # 正文不绘制左侧竖线，左边由独立行号栏负责；右侧边框由正文绘制。
    assert image.pixelColor(1, middle_y) == background
    assert image.pixelColor(image.width() - 1, middle_y) != background
    assert image.pixelColor(image.width() - 1, middle_y) != border
    if bottom - top > 6:
        assert image.pixelColor(image.width() // 2, middle_y) == background

    # 行号栏只绘制左侧竖线，右侧保持底色，避免和正文交界处出现双线。
    gutter = QImage(80, image.height(), QImage.Format.Format_ARGB32)
    gutter.fill(background)
    gutter_painter = QPainter(gutter)
    editor._draw_current_line_border(
        gutter_painter,
        QRect(0, top, 40, height),
        gutter.rect(),
        draw_left=True,
        draw_right=False,
    )
    gutter_painter.end()
    assert gutter.pixelColor(0, middle_y) != background
    assert gutter.pixelColor(39, middle_y) == background


def test_cursor_move_does_not_rebuild_breakpoint_extra_selections(editor, monkeypatch):
    """光标移动只刷新绘制区域，不重建与光标无关的断点选区。"""
    editor.setPlainText("第一行\n第二行\n第三行")
    editor.set_breakpoint_lines({1})
    calls = 0
    original = editor.setExtraSelections

    def counted(selections):
        nonlocal calls
        calls += 1
        return original(selections)

    monkeypatch.setattr(editor, "setExtraSelections", counted)
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    editor.setTextCursor(cursor)
    QApplication.processEvents()
    assert calls == 0
    editor.set_breakpoint_lines({2})
    assert calls == 1


@pytest.mark.parametrize("editor", [True], indirect=True, ids=["embedded"])
def test_embedded_typing_keeps_incremental_flow_layout(editor, monkeypatch):
    """嵌入正文普通字符输入不应退回整篇流程布局重建。"""
    editor.setPlainText("\n".join(["    普通正文"] * 120))
    QApplication.processEvents()
    import ui.code_editor as code_editor_module
    import ui.flow_guides as flow_guides_module

    calls = 0
    original = flow_guides_module.build_flow_guides

    def counted(lines):
        nonlocal calls
        calls += 1
        return original(lines)

    monkeypatch.setattr(flow_guides_module, "build_flow_guides", counted)
    monkeypatch.setattr(code_editor_module, "build_flow_guides", counted)
    editor.moveCursor(QTextCursor.MoveOperation.End)
    for _ in range(8):
        editor.insertPlainText("x")
    QApplication.processEvents()
    assert calls == 0


@pytest.mark.parametrize("editor", [True], indirect=True, ids=["embedded"])
def test_embedded_height_reuses_unchanged_layout(editor, monkeypatch):
    """相同排版状态的重复通知不应重新遍历全部文本块。"""
    editor.setPlainText("\n".join(["普通正文"] * 120))
    QApplication.processEvents()
    original = editor.blockBoundingRect
    calls = 0

    def counted(block):
        nonlocal calls
        calls += 1
        return original(block)

    monkeypatch.setattr(editor, "blockBoundingRect", counted)
    editor.fit_embedded_content()
    editor.fit_embedded_content()
    assert calls == 0
