"""视图切换、正文首尾边框和函数悬停的交互回归。"""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QCursor, QMouseEvent, QTextCursor
from PySide6.QtWidgets import QApplication, QToolTip

from model.ast import Parameter, Statement, Variable
from state.document import ProjectDocument
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.editor_geometry import CURRENT_LINE_BORDER_WIDTH
from ui.editor_hover import completion_hover_target
from ui.table_code_editor import TableCodeEditor
from ui.text_ranges import qt_character_offset


@pytest.fixture
def page(qtbot):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name="参数一")]
    routine.variables = [Variable(name="变量一")]
    routine.statements = [Statement(text="输出调试文本 (1)")]
    widget = CodePage(document, routine.id)
    qtbot.addWidget(widget)
    widget.resize(1000, 700)
    widget.show()
    QApplication.processEvents()
    yield widget
    widget.shutdown()


@pytest.mark.parametrize("section", ["declaration", "parameters", "variables"])
@pytest.mark.parametrize("edit_source", [False, True])
def test_switch_back_from_source_does_not_select_table_rows(page, section, edit_source):
    """恢复模式不等同于导航选行，参数和变量行也不应遗留选区。"""
    block = page.structured.blocks[page.subroutine_id]
    table = block.tables[section]
    table.edit_from_end(table.model().index(0, 0))
    QApplication.processEvents()
    assert page.set_mode("e_source")
    if edit_source:
        text = page.source_editor.toPlainText()
        updated = text.replace("输出调试文本 (1)", "输出调试文本 (2)")
        assert updated != text
        page.source_editor.setPlainText(updated)
    assert page.set_mode("table")
    QApplication.processEvents()
    assert all(not item.selected_rows() for item in page.structured._all_tables())
    assert page.structured.blocks[page.subroutine_id].body.hasFocus()


def test_switch_back_preserves_body_cursor_and_collapsed_state(page):
    """模式切换不重置正文光标，也不展开用户收起的函数。"""
    block = page.structured.blocks[page.subroutine_id]
    cursor = block.body.textCursor()
    cursor.setPosition(3)
    block.body.setTextCursor(cursor)
    assert page.set_mode("e_source")
    assert page.set_mode("table")
    assert block.body.textCursor().position() == 3
    page.structured.set_routine_collapsed(page.subroutine_id, True)
    assert page.set_mode("e_source")
    assert page.set_mode("table")
    assert block.collapsed
    assert all(not item.selected_rows() for item in page.structured._all_tables())


@pytest.fixture
def editor(qtbot):
    widget = TableCodeEditor()
    qtbot.addWidget(widget)
    widget.resize(640, 300)
    widget.show()
    yield widget
    widget.stop_deferred_updates()


@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
@pytest.mark.parametrize("font_size", [10, 22])
@pytest.mark.parametrize("text", ["", "ABC123", "输出调试文本 (1)\n输出调试文本 (2)"])
def test_embedded_body_reserves_two_drawable_pixels_at_both_ends(editor, spacing, font_size, text):
    """首尾外侧边框必须位于视口内，不能被相邻声明表或裁剪区遮住。"""
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing, font_size=font_size))
    editor.setPlainText(text)
    editor.fit_embedded_content()
    QApplication.processEvents()
    first = editor.document().firstBlock()
    last = editor.document().lastBlock()
    assert editor._block_text_top(first) - CURRENT_LINE_BORDER_WIDTH == 2
    bottom = editor._block_text_top(last) + editor._block_text_height(last)
    # 边框外 2px 间隔之外只容许 Qt 的 1px 安全量和小数行高取整误差。
    assert 2 <= editor.viewport().height() - bottom - CURRENT_LINE_BORDER_WIDTH <= 4
    assert editor.verticalScrollBar().maximum() == 0


@pytest.mark.parametrize("at_end", [False, True])
def test_first_and_last_body_borders_are_painted_beside_tables(page, at_end):
    """组合页实绘首尾两像素边框，且共享行号栏与正文对齐。"""
    block = page.structured.blocks[page.subroutine_id]
    body = block.body
    body.setFocus()
    cursor = QTextCursor(body.document().lastBlock() if at_end else body.document().firstBlock())
    body.setTextCursor(cursor)
    QApplication.processEvents()
    image = body.viewport().grab().toImage()
    top = body._block_text_top(cursor.block())
    bottom = top + body._block_text_height(cursor.block())
    x = image.width() // 2
    background = QColor(body.editor_settings.editor_background)
    for y in (top - 2, top - 1, bottom, bottom + 1):
        assert 0 <= y < image.height()
        assert image.pixelColor(x, y) != background
    assert image.pixelColor(x, (top + bottom) // 2) == background
    if at_end:
        assert image.pixelColor(x, bottom + 2) == background
        assert image.pixelColor(x, bottom + 3) == background
    else:
        assert image.pixelColor(x, top - 4) == background
        assert image.pixelColor(x, top - 3) == background
    # 声明表末端到首行边框之间，保留两像素真正的空白。
    table = block.tables["variables"]
    table_bottom = table.mapTo(block, QPoint(0, table.height())).y()
    body_top = body.viewport().mapTo(block, QPoint()).y()
    border_top = body_top + body._block_text_top(body.document().firstBlock()) - CURRENT_LINE_BORDER_WIDTH
    assert border_top - table_bottom == 2


def _hover(editor, position):
    event = QMouseEvent(
        QEvent.Type.MouseMove, QPointF(position),
        QPointF(editor.viewport().mapToGlobal(position)),
        Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    editor._show_completion_detail_at(event)


def test_hover_leaving_name_on_same_line_cancels_pending_detail(editor, monkeypatch):
    """同一行移动到括号或空白，也必须取消上个名称的悬停计时。"""
    monkeypatch.setattr(editor._completer, "detail_html_for_name", lambda _name: "函数说明")
    editor.setPlainText("输出调试文本 (1)")
    QApplication.processEvents()
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.setPosition(1)
    _hover(editor, editor.cursorRect(cursor).center())
    assert editor._completion_hover_key is not None
    _hover(editor, QPoint(editor.viewport().width() - 10, editor.cursorRect(cursor).center().y()))
    assert editor._completion_hover_key is None
    assert not editor._completion_hover_timer.isActive()


def _character_point(editor, text, index, row=0):
    """按 Qt 原生插入边界取字符中心，覆盖中文和 UTF-16 扩展字符。"""
    block = editor.document().findBlockByNumber(row)
    first = QTextCursor(block)
    first.setPosition(block.position() + qt_character_offset(text, index + 1))
    last = QTextCursor(block)
    last.setPosition(block.position() + qt_character_offset(text, index + 2))
    left, right = editor.cursorRect(first), editor.cursorRect(last)
    return QPoint((left.x() + right.x()) // 2, left.center().y())


@pytest.mark.parametrize("text,index,expected", [
    ("输出调试文本 ()", 0, "输出调试文本"),
    ("输出调试文本 ()", 5, "输出调试文本"),
    ("输出调试文本 ()", 6, None),
    ("输出调试文本 ()", 7, None),
    ("输出调试文本 ()", 8, None),
    ('输出调试文本 ("输出调试文本")', 12, None),
    ("// 输出调试文本 ()", 5, None),
    ("' 输出调试文本 ()", 4, None),
    ('输出调试文本 ("😀", 取主机名 ())', 15, "取主机名"),
])
def test_hover_only_hits_visible_unprotected_names(editor, text, index, expected):
    editor.setPlainText(text)
    QApplication.processEvents()
    target = completion_hover_target(editor, _character_point(editor, text, index))
    assert (target[3] if target else None) == expected


def test_source_hover_rejects_indent_and_space_below_last_line(qtbot):
    """易源码保留实际缩进，最近光标映射不能把行外空白当作名称。"""
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.resize(640, 300)
    editor.show()
    editor.setPlainText("    输出调试文本 ()")
    QApplication.processEvents()
    text = editor.document().firstBlock().text()
    assert completion_hover_target(editor, _character_point(editor, text, 0)) is None
    point = _character_point(editor, text, text.index("输"))
    assert completion_hover_target(editor, point)[3] == "输出调试文本"
    assert completion_hover_target(editor, QPoint(point.x(), editor.viewport().height() - 5)) is None
    editor.stop_deferred_updates()


@pytest.mark.parametrize("external_gutter", [False, True])
def test_hover_uses_visual_function_position_inside_nested_flow(editor, external_gutter):
    """表格流程缩进重绘后的命中框必须跟随实际显示的函数名称。"""
    editor.set_external_line_number_area(external_gutter)
    editor.setPlainText(".如果 (真)\n    .如果 (真)\n        输出调试文本 ()\n    .如果结束\n.如果结束")
    QApplication.processEvents()
    cursor = editor.document().find("输出调试文本")
    cursor.setPosition(cursor.selectionStart() + 1)
    editor.setTextCursor(cursor)
    QApplication.processEvents()
    visual = editor._visual_cursor_rect().center()
    assert completion_hover_target(editor, visual)[3] == "输出调试文本"
    assert completion_hover_target(editor, QPoint(0, visual.y())) is None


def test_wrapped_source_hover_uses_the_visual_line(qtbot):
    """换行后的名称使用当前视觉行的字形范围，不能套用上一行。"""
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.resize(230, 250)
    editor.setLineWrapMode(editor.LineWrapMode.WidgetWidth)
    editor.setPlainText('输出调试文本 ("较长的中文文本ABC1234567890", 取主机名 ())')
    editor.show()
    QApplication.processEvents()
    text = editor.document().firstBlock().text()
    assert editor.document().firstBlock().layout().lineCount() > 1
    point = _character_point(editor, text, text.index("取"))
    assert completion_hover_target(editor, point)[3] == "取主机名"
    editor.stop_deferred_updates()


def test_hover_switches_between_two_names_on_same_line(editor, monkeypatch):
    detail = Mock(side_effect=lambda name: name + "说明")
    monkeypatch.setattr(editor._completer, "detail_html_for_name", detail)
    text = "输出调试文本 (取主机名 ())"
    editor.setPlainText(text)
    QApplication.processEvents()
    _hover(editor, _character_point(editor, text, 1))
    _hover(editor, _character_point(editor, text, 2))
    assert detail.call_count == 1
    _hover(editor, _character_point(editor, text, text.index("取")))
    assert editor._completion_hover_detail == "取主机名说明"
    assert detail.call_count == 2


@pytest.mark.parametrize("move_away", [False, True])
def test_pending_hover_rechecks_mouse_before_showing(editor, monkeypatch, move_away):
    text = "输出调试文本 ()"
    editor.setPlainText(text)
    QApplication.processEvents()
    monkeypatch.setattr(editor._completer, "detail_html_for_name", lambda _name: "函数说明")
    point = _character_point(editor, text, 1)
    _hover(editor, point)
    assert editor._completion_hover_key is not None
    current = QPoint(editor.viewport().width() - 5, point.y()) if move_away else point
    monkeypatch.setattr(QCursor, "pos", lambda: editor.viewport().mapToGlobal(current))
    monkeypatch.setattr(QApplication, "widgetAt", lambda _point: editor.viewport())
    # 与上面的无按键悬停事件保持一致，隔离其他拖选测试留下的全局按键状态。
    monkeypatch.setattr(QApplication, "mouseButtons", lambda: Qt.MouseButton.NoButton)
    show = Mock()
    monkeypatch.setattr(QToolTip, "showText", show)
    editor._show_pending_completion_detail()
    assert show.call_count == (0 if move_away else 1)
    if move_away:
        assert editor._completion_hover_key is None


def test_outer_scroll_and_mode_switch_cancel_hover(page, monkeypatch):
    body = page.structured.blocks[page.subroutine_id].body
    body.setPlainText("\n".join(["输出调试文本 ()"] * 80))
    QApplication.processEvents()
    monkeypatch.setattr(body._completer, "detail_html_for_name", lambda _name: "函数说明")
    _hover(body, _character_point(body, body.document().firstBlock().text(), 1))
    assert body._completion_hover_key is not None
    scroll = page.structured.verticalScrollBar()
    assert scroll.maximum() > 0
    scroll.setValue(30)
    assert body._completion_hover_key is None
    scroll.setValue(0)
    _hover(body, _character_point(body, body.document().firstBlock().text(), 1))
    assert page.set_mode("e_source")
    assert body._completion_hover_key is None


@pytest.mark.parametrize("target", ["body", "gutter"])
def test_click_cancels_hover_without_starting_another_timer(editor, qtbot, monkeypatch, target):
    """正文和独立行号栏点击均取消提示，避免按下鼠标后仍延迟弹出。"""
    text = "输出调试文本 ()"
    editor.setPlainText(text)
    QApplication.processEvents()
    monkeypatch.setattr(editor._completer, "detail_html_for_name", lambda _name: "函数说明")
    point = _character_point(editor, text, 1)
    _hover(editor, point)
    assert editor._completion_hover_key is not None
    widget = editor.viewport() if target == "body" else editor.line_number_area
    if target == "gutter":
        point = QPoint(widget.width() // 2, point.y())
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton, pos=point)
    assert editor._completion_hover_key is None
    assert not editor._completion_hover_timer.isActive()
