import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from model.ast import Parameter, Program, Statement, Subroutine, Variable
from model.editor_settings import EditorSettings
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.code_editor import _EDITOR_CURSOR_COLOR, CodeEditor
from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
)
from ui.inline_parameters import format_parameter_invocation, parse_parameter_invocation
from ui.structured_editor import (
    ROUTINE_COLLAPSED_BOTTOM_SPACING,
    StructuredCodeEditor,
    StructuredLineNumberArea,
)
from ui.subroutine_body_editor import PlainBodyEditor


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    # Windows 的 offscreen 插件不会自动枚举系统字体；加载已有中文
    # 字体以避免把缩进空格画成方框，影响文字与流程线的遮挡验证。
    font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc"
    if os.name == "nt" and not QFontDatabase.families() and font_path.exists():
        font_id = QFontDatabase.addApplicationFont(str(font_path))
        families = QFontDatabase.applicationFontFamilies(font_id)
        if families:
            app.setFont(QFont(families[0], 9))
    return app


def test_if_completion_inserts_matching_end_marker(qapp):
    """验证补全“如果”后会自动插入完整的否则分支和结束标记。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText("如果")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor._insert_completion("如果")

    assert editor.toPlainText() == ".如果 ()\n    \n.否则 ()\n    \n.如果结束 ()"


def test_parameter_invocation_parses_nested_arguments():
    invocation = parse_parameter_invocation("计次循环首(相加(1,2),1)")

    assert invocation is not None
    assert invocation.command == "计次循环首"
    assert invocation.arguments == ("相加(1,2)", "1")
    assert len(invocation.fields) == 2


def test_parameter_invocation_formats_argument_spacing():
    invocation = parse_parameter_invocation("计次循环首(,)")

    assert invocation is not None
    assert format_parameter_invocation(invocation, ["相加(1,2)", "次数=3"]) == (
        "计次循环首 (相加 (1, 2), 次数 = 3)"
    )


def test_source_editor_line_number_does_not_overlap_breakpoint_area(qapp):
    editor = CodeEditor()
    editor.setPlainText("\n".join("代码" for _ in range(120)))
    editor.show()
    qapp.processEvents()

    text_left, text_width = editor.line_number_text_geometry()
    number_width = editor.fontMetrics().horizontalAdvance("120")
    assert text_left > 15
    assert text_width >= number_width
    assert not editor.flow_folding_enabled()


def test_structured_editor_hides_horizontal_scrollbar_for_narrow_pages(qapp):
    document = ProjectDocument(Program.create_default())
    assembly_id = document.program.assemblies[0].id
    editor = StructuredCodeEditor(document, assembly_id)
    editor.resize(455, 302)
    editor.show()
    qapp.processEvents()

    assert editor.horizontalScrollBarPolicy().name == "ScrollBarAlwaysOff"
    assert not editor.horizontalScrollBar().isVisible()


def test_plain_body_expands_to_show_all_code_without_internal_scroll(qapp):
    """表格正文完整显示代码，超出窗口时只由外层代码页滚动。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text=f"代码{i}") for i in range(30)]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = next(iter(editor.blocks.values())).body
    body_height = body.height()
    table_bottom = body.parentWidget().layout().itemAt(0).widget().geometry().bottom()
    assert body.geometry().top() == table_bottom + 1
    assert body_height >= body.blockCount() * body.fontMetrics().lineSpacing()
    assert body.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert body.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert not body.verticalScrollBar().isVisible()
    assert not body.horizontalScrollBar().isVisible()
    assert body.verticalScrollBar().maximum() == 0
    assert body.verticalScrollBar().value() == 0
    assert editor.verticalScrollBar().maximum() > 0
    cursor = QTextCursor(body.document().lastBlock())
    body.setTextCursor(cursor)
    body.ensureCursorVisible()
    qapp.processEvents()
    assert body.verticalScrollBar().value() == 0
    assert body.height() == body_height
    editor.stop_timers()
    editor.close()


def test_plain_body_refits_wrapped_text_and_routes_wheel_to_outer_page(qapp):
    """延迟自动换行后正文不留隐藏行，滚轮只滚动外层代码页。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="abcdefghij" * 30) for _ in range(6)]
    settings = replace(EditorSettings.defaults(), font_size=6, word_wrap=True)
    editor = StructuredCodeEditor(
        document,
        document.program.assemblies[0].id,
        editor_settings=settings,
    )
    editor.resize(620, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    visible_height = 0.0
    block = body.document().firstBlock()
    while block.isValid():
        if block.isVisible():
            visible_height += body.blockBoundingRect(block).height()
        block = block.next()
    assert body.viewport().height() >= visible_height
    assert body.verticalScrollBar().maximum() == 0
    assert body.verticalScrollBar().value() == 0

    outer_scrollbar = editor.verticalScrollBar()
    assert outer_scrollbar.maximum() > 0
    body_top = body.mapTo(editor.content, QPoint(0, 0)).y()
    outer_scrollbar.setValue(min(outer_scrollbar.maximum() - 1, max(0, body_top - 60)))
    qapp.processEvents()
    outer_before = outer_scrollbar.value()
    wheel_position = body.viewport().mapTo(editor.window(), QPoint(30, 20))
    QTest.wheelEvent(
        editor.window().windowHandle(),
        wheel_position,
        QPoint(0, -120),
        QPoint(),
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
    )
    qapp.processEvents()

    assert body.verticalScrollBar().value() == 0
    assert outer_scrollbar.value() > outer_before
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_cursor_at_column_zero_is_visible(qapp):
    """函数正文首列光标不能因贴住视口左边界而消失。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="普通代码（）")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    body.setTextCursor(QTextCursor(body.document().firstBlock()))
    body.setFocus()
    body._cursor_visible = True
    qapp.processEvents()
    body.viewport().repaint()
    image = body.viewport().grab().toImage()
    cursor_rect = body._visual_cursor_rect()
    assert cursor_rect is not None
    assert cursor_rect.left() == 0
    cursor_color = QColor(_EDITOR_CURSOR_COLOR)
    assert any(
        image.pixelColor(x, y) == cursor_color
        for x in range(min(3, image.width()))
        for y in range(cursor_rect.top(), cursor_rect.bottom() + 1)
    )
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_physically_hides_structural_source_rows(qapp):
    """表格正文不为否则和如果结束创建可见文本行，但保留源码映射。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    for row in (2, 4):
        block = body.document().findBlockByNumber(row)
        ref = body.source_line_for_block(row)
        assert block.isValid() and not block.isVisible()
        assert block.lineCount() == 0
        assert ref is not None and ref.hidden
        assert ref.visual_row is None
    assert body.visible_block_count() == 4
    assert body.toPlainText().splitlines() == [
        "如果 ()",
        "真分支 ()",
        "否则",
        "假分支 ()",
        "如果结束",
    ]
    assert body.to_source_text().splitlines() == [
        ".如果 ()",
        "    真分支 ()",
        ".否则",
        "    假分支 ()",
        ".如果结束",
    ]
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_visible_line_numbers_do_not_skip_hidden_structure(qapp):
    """否则和如果结束实际隐藏后，左侧可见编号必须连续。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
        Statement(text="后续代码（）"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    first_display = body.display_line_number(0)
    first_source = body.source_line_number(0)

    assert body.display_line_number(1) == first_display + 1
    assert body.display_line_number(3) == first_display + 2
    assert body.display_line_number(5) == first_display + 3
    assert body.source_line_number(3) == first_source + 3
    assert body.source_line_number(5) == first_source + 5

    editor.stop_timers()
    editor.close()


def test_hidden_structure_line_number_click_keeps_physical_breakpoint_line(qapp):
    """连续显示编号不能改变假分支在源码中的真实断点行。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    gutter = editor.shared_line_number_area
    requested = []
    editor.breakpoint_requested.connect(
        lambda routine_id, line: requested.append((routine_id, line))
    )
    false_branch = body.document().findBlockByNumber(3)
    false_top = round(
        body.blockBoundingGeometry(false_branch).translated(body.contentOffset()).top()
    )
    body_top = gutter.body_viewport_origin(body).y()
    QTest.mouseClick(
        gutter,
        Qt.MouseButton.LeftButton,
        pos=QPoint(8, body_top + false_top + body.fontMetrics().height() // 2),
    )

    assert body.display_line_number(3) == body.display_line_number(0) + 2
    assert requested == [(routine.id, 4)]

    editor.stop_timers()
    editor.close()


def test_next_routine_line_numbers_follow_visible_flow_rows(qapp):
    """前一函数隐藏流程结构行后，后一函数从下一可见编号继续。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    first = assembly.subroutines[0]
    first.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
    ]
    second = Subroutine(name="第二个子程序", statements=[Statement(text="后续代码（）")])
    assembly.subroutines.append(second)
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(620, 420)
    editor.show()
    qapp.processEvents()

    first_body = editor.blocks[first.id].body
    second_body = editor.blocks[second.id].body
    declaration_rows = sum(
        editor.blocks[second.id].tables[section].model().rowCount()
        for section in ("declaration", "parameters", "variables")
    )
    assert second_body.display_line_number(0) == (
        first_body.display_line_number(0)
        + first_body.line_number_span()
        + declaration_rows
    )
    assert first_body.line_number_span() == 4
    assert first_body.source_line_span() == 5
    assert second_body.source_line_number(0) == (
        first_body.source_line_number(0)
        + first_body.source_line_span()
        + declaration_rows
    )

    editor.stop_timers()
    editor.close()


def test_tail_flow_completion_keeps_numbered_exit_and_adds_true_branch_rows(qapp):
    """末尾补全流程后出口行有行号，真分支回车持续增加正文。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="第一行"), Statement(text="第二行")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(620, 420)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    body.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(body, Qt.Key.Key_Return)
    body._insert_completion("如果")
    qapp.processEvents()

    last_visible = body.document().lastBlock()
    while last_visible.isValid() and not last_visible.isVisible():
        last_visible = last_visible.previous()
    visible_bottom = round(
        body.blockBoundingGeometry(last_visible)
        .translated(body.contentOffset())
        .bottom()
    )
    assert body.viewport().height() - visible_bottom <= 2

    before_span = body.line_number_span()
    QTest.keyClick(body, Qt.Key.Key_Return)
    qapp.processEvents()

    assert body.line_number_span() == before_span + 1
    assert body.textCursor().blockNumber() == 4

    QTest.keyClick(body, Qt.Key.Key_Return)
    qapp.processEvents()

    current_row = body.textCursor().blockNumber()
    current_ref = body.source_line_map.editor_to_source(current_row)
    assert current_ref is not None
    assert current_ref.visual_row is not None
    assert body.document().findBlockByNumber(current_row).isVisible()
    assert body.line_number_span() == before_span + 2
    assert body.display_line_number(current_row) == (
        body.display_line_number(current_row - 1) + 1
    )

    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_keeps_structural_rows_hidden_after_fold_cycle(qapp):
    """流程块展开后只恢复正文，隐藏结构源码行不能重新获得行高。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
        Statement(text="后续代码（）"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body

    assert body.toggle_flow_fold(0)
    assert body._fold_hidden_flow_rows == {1, 2, 3, 4}
    assert body.toggle_flow_fold(0)
    qapp.processEvents()

    assert body._fold_hidden_flow_rows == set()
    assert body._structural_hidden_flow_rows == {2, 4}
    assert body._hidden_flow_rows == {2, 4}
    assert body.document().findBlockByNumber(1).isVisible()
    assert body.document().findBlockByNumber(3).isVisible()
    assert not body.document().findBlockByNumber(2).isVisible()
    assert not body.document().findBlockByNumber(4).isVisible()
    editor.stop_timers()
    editor.close()


def test_hidden_else_projects_horizontal_connector_and_arrow_to_visible_branch(qapp):
    """隐藏“否则”源码行后，假分支入口仍显示完整横线和右向箭头。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body

    branch_block = body.document().findBlockByNumber(2)
    assert not branch_block.isVisible() and branch_block.lineCount() == 0
    branch_top = round(
        body.blockBoundingGeometry(branch_block).translated(body.contentOffset()).top()
    )
    branch_middle = branch_top + body.fontMetrics().height() // 2
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    row_pixels = {
        x for x in range(image.width())
        if image.pixelColor(x, branch_middle) == yellow
    }

    # 顶层轨道位于视口左侧，连接段和箭头必须延伸到完整连接宽度。
    assert row_pixels
    arrow_pixels = [
        (x, y)
        for y in range(branch_middle - 3, branch_middle + 4)
        for x in range(
            max(0, round(FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE)),
            FLOW_CONNECTOR_LENGTH + 2,
        )
        if (color := image.pixelColor(x, y)).red() > 200
        and color.green() < 250
        and color.blue() < 200
    ]
    assert arrow_pixels
    assert max(x for x, _y in arrow_pixels) >= round(
        FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE / 2
    )
    assert any(
        image.pixelColor(x, y) == yellow
        for x in range(max(0, FLOW_CONNECTOR_LENGTH - FLOW_ARROW_LENGTH), FLOW_CONNECTOR_LENGTH + 2)
        for y in range(branch_middle - 4, branch_middle + 5)
    )
    editor.stop_timers()
    editor.close()


def test_hidden_else_closing_stem_is_not_double_painted_as_solid(qapp):
    """隐藏“否则”投影不能与假分支正文重复绘制结束点线。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body
    body._flow_line_style = "dot"
    body.viewport().repaint()
    qapp.processEvents()

    false_body = body.document().findBlockByNumber(3)
    false_top = round(
        body.blockBoundingGeometry(false_body).translated(body.contentOffset()).top()
    )
    false_bottom = false_top + round(body.blockBoundingRect(false_body).height())
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    # 只检查“否则”交叉后的上半行；下半行包含“如果结束”的实心箭头，
    # 箭头填充本来就会形成连续像素，不能据此判断纵线是否重复叠画。
    inspect_bottom = min(false_bottom, false_top + body.fontMetrics().height() // 2)
    stem_pixels = [
        image.pixelColor(stem_x, y) == yellow
        for y in range(false_top, inspect_bottom)
    ]

    assert any(stem_pixels)
    assert any(not painted for painted in stem_pixels)
    assert not any(
        all(stem_pixels[index:index + 3])
        for index in range(max(0, len(stem_pixels) - 2))
    )
    editor.stop_timers()
    editor.close()


def test_hidden_if_end_arrow_is_centered_across_line_boundary(qapp):
    """隐藏“如果结束”的箭头应均匀跨过当前行与下一行边界。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
        Statement(text="后续代码（）"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body

    tail = body.document().findBlockByNumber(4)
    following = body.document().findBlockByNumber(5)
    assert not tail.isVisible() and tail.lineCount() == 0
    following_top = round(
        body.blockBoundingGeometry(following).translated(body.contentOffset()).top()
    )
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)

    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(max(0, following_top - body.fontMetrics().height()), following_top)
    )
    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(max(0, following_top - 2), following_top)
    )
    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(
            following_top,
            min(image.height(), following_top + 3),
        )
    )
    assert all(
        image.pixelColor(stem_x, y) != yellow
        for y in range(following_top + 3, min(image.height(), following_top + 5))
    )
    editor.stop_timers()
    editor.close()


def test_hidden_if_end_dash_stem_keeps_gap_before_solid_arrow(qapp):
    """隐藏结束节点的虚线在实心箭头前保留间隔，不能连成一节实线。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text="    真分支（）"),
        Statement(text="否则"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束"),
        Statement(text="后续代码（）"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body
    body._flow_line_style = "dash"
    body.viewport().repaint()
    qapp.processEvents()

    tail = body.document().findBlockByNumber(4)
    following = body.document().findBlockByNumber(5)
    assert not tail.isVisible() and tail.lineCount() == 0
    following_top = round(
        body.blockBoundingGeometry(following).translated(body.contentOffset()).top()
    )
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(
            max(0, following_top - body.fontMetrics().height()),
            max(0, following_top - 2),
        )
    )
    arrow_base = following_top - 2
    assert image.pixelColor(stem_x, arrow_base - 1) != yellow
    assert image.pixelColor(stem_x, following_top - 4) != yellow
    assert image.pixelColor(stem_x, following_top - 3) != yellow
    upper_base = image.pixelColor(stem_x, following_top - 2)
    assert upper_base.red() > upper_base.green() > upper_base.blue()
    lower_tip = image.pixelColor(stem_x, following_top + 2)
    assert lower_tip.red() > 200 and lower_tip.green() < 230 and lower_tip.blue() < 130
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_draws_if_flow_line_in_external_gutter(qapp):
    """共享行号栏模式必须完整绘制最外层“如果”的入口和尾部收束。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果 ()"),
        Statement(text=""),
        Statement(text="    如果 ()"),
        Statement(text="    如果结束"),
        Statement(text=""),
        Statement(text="如果结束"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    body._flow_line_style = "solid"
    body.viewport().repaint()
    qapp.processEvents()
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")

    def line_middle(block_number: int) -> int:
        block = body.document().findBlockByNumber(block_number)
        top = round(body.blockBoundingGeometry(block).translated(body.contentOffset()).top())
        return top + body.fontMetrics().height() // 2

    expected_head_connector = set(range(FLOW_CONNECTOR_LENGTH + 1))
    outer_head_x = {
        x for x in range(body.viewport().width())
        if image.pixelColor(x, line_middle(0)) == yellow
    }
    assert expected_head_connector <= outer_head_x

    # “如果结束”是零高度结构行，尾部纵线投影到上一条可见正文的
    # 下半行并在底部收止；向下箭头从底部另行绘制。
    tail = body.document().findBlockByNumber(5)
    previous = body.document().findBlockByNumber(4)
    assert not tail.isVisible() and tail.lineCount() == 0
    previous_top = round(
        body.blockBoundingGeometry(previous).translated(body.contentOffset()).top()
    )
    previous_bottom = previous_top + round(body.blockBoundingRect(previous).height())
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2)
    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(line_middle(4), previous_bottom)
    )
    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(
            previous_bottom,
            min(image.height(), previous_bottom + FLOW_ARROW_LENGTH + 1),
        )
    )

    body.setTextCursor(QTextCursor(body.document().firstBlock()))
    cursor_rect = body._visual_cursor_rect()
    assert cursor_rect is not None
    assert cursor_rect.left() - FLOW_CONNECTOR_LENGTH >= 2
    editor.stop_timers()
    editor.close()


def test_structured_editor_uses_one_shared_line_number_area(qapp):
    """多个子程序共用一个行号栏，正文不再各自显示独立侧栏。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    first = assembly.subroutines[0]
    first.statements = [Statement(text="第一行"), Statement(text="第二行")]
    second = Subroutine(
        name="第二个子程序",
        statements=[Statement(text="第三行"), Statement(text="第四行")],
    )
    assembly.subroutines.append(second)

    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(620, 420)
    editor.show()
    qapp.processEvents()

    blocks = editor._ordered_routine_blocks()
    assert editor.findChildren(StructuredLineNumberArea) == [editor.shared_line_number_area]
    assert editor.shared_line_number_area.isVisible()
    assert all(not block.body.line_number_area.isVisible() for block in blocks)
    # 声明表格与正文按布局顺序连续编号，正文起始行号需跳过前置表格行。
    first_body_line = 1
    for section in ("assembly", "global_variables"):
        first_body_line += editor.tables[section].model().rowCount()
    for section in ("declaration", "parameters", "variables"):
        first_body_line += blocks[0].tables[section].model().rowCount()
    assert blocks[0].body.display_line_number(0) == first_body_line
    second_body_line = first_body_line + blocks[0].body.blockCount()
    for section in ("declaration", "parameters", "variables"):
        second_body_line += blocks[1].tables[section].model().rowCount()
    assert blocks[1].body.display_line_number(0) == second_body_line
    # 正文自身不叠加行号空白，流程线和文字的窄间距由绘制层保留。
    assert all(block.body.viewportMargins().left() == 0 for block in blocks)

    gutter_right = editor.shared_line_number_area.geometry().right()
    for block in blocks:
        body_left = block.body.mapTo(editor.content, QPoint(0, 0)).x()
        table_left = block.tables["declaration"].mapTo(editor.content, QPoint(0, 0)).x()
        assert body_left == gutter_right + 1
        assert table_left == body_left

    editor.stop_timers()
    editor.close()


def test_shared_line_number_area_renders_visible_numbers(qapp):
    """共享栏必须在正文对应位置实际绘制行号数字。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="第一行"), Statement(text="第二行")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(620, 420)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    gutter = editor.shared_line_number_area
    body_origin = gutter.body_viewport_origin(body)
    # 正文和共享栏不是直接父子控件；映射后的纵坐标仍应位于共享栏内。
    assert 0 <= body_origin.y() < gutter.height()

    first = body.document().firstBlock()
    first_top = round(body.blockBoundingGeometry(first).translated(body.contentOffset()).top())
    first_bottom = first_top + round(body.blockBoundingRect(first).height())
    text_left, text_width = body.line_number_text_geometry_for_width(gutter.width())
    image = gutter.grab().toImage()
    assert any(
        image.pixelColor(x, y) != QColor("#252526")
        for y in range(body_origin.y() + first_top, body_origin.y() + first_bottom)
        for x in range(text_left, text_left + text_width)
    )

    editor.stop_timers()
    editor.close()


def test_structured_page_only_highlights_focused_body_and_gutter_matches_background(qapp):
    """多函数代码页只能有一条焦点行，且共享行号栏使用正文底色。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    first = assembly.subroutines[0]
    first.statements = [Statement(text="函数一代码")]
    second = Subroutine(name="第二个子程序", statements=[Statement(text="函数二代码")])
    assembly.subroutines.append(second)
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(720, 480)
    editor.show()
    qapp.processEvents()

    first_body = editor.blocks[first.id].body
    second_body = editor.blocks[second.id].body
    focus_color = QColor("#2a2d2e")

    def focus_rows(body: PlainBodyEditor):
        return [
            selection
            for selection in body.extraSelections()
            if selection.format.background().color() == focus_color
        ]

    first_body.setFocus()
    qapp.processEvents()
    assert len(focus_rows(first_body)) == 1
    assert focus_rows(second_body) == []

    second_body.setFocus()
    qapp.processEvents()
    assert focus_rows(first_body) == []
    assert len(focus_rows(second_body)) == 1

    gutter = editor.shared_line_number_area
    gutter_image = gutter.grab().toImage()
    body_background = first_body.viewport().palette().base().color()
    for body in (first_body, second_body):
        origin = gutter.body_viewport_origin(body)
        block = body.document().firstBlock()
        top = round(body.blockBoundingGeometry(block).translated(body.contentOffset()).top())
        assert gutter_image.pixelColor(2, origin.y() + top) == body_background

    editor.stop_timers()
    editor.close()


def test_shared_line_number_area_routes_breakpoints_and_folds(qapp):
    """共享栏点击能准确映射到对应子程序的断点和折叠行。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    assembly.subroutines[0].statements = [Statement(text="第一行")]
    second = Subroutine(
        name="第二个子程序",
        statements=[
            Statement(text="如果 ()"),
            Statement(text="    信息框（1）"),
            Statement(text="如果结束"),
        ],
    )
    assembly.subroutines.append(second)

    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(620, 440)
    editor.show()
    qapp.processEvents()
    second_block = editor.blocks[second.id]
    body = second_block.body
    gutter = editor.shared_line_number_area
    body_top = gutter.body_viewport_origin(body).y()

    requested = []
    editor.breakpoint_requested.connect(lambda routine_id, line: requested.append((routine_id, line)))
    second_row = body.document().findBlockByNumber(1)
    second_top = round(body.blockBoundingGeometry(second_row).translated(body.contentOffset()).top())
    QTest.mouseClick(
        gutter,
        Qt.MouseButton.LeftButton,
        pos=QPoint(8, body_top + second_top + body.fontMetrics().height() // 2),
    )
    assert requested == [(second.id, 2)]

    first_row = body.document().firstBlock()
    first_top = round(body.blockBoundingGeometry(first_row).translated(body.contentOffset()).top())
    QTest.mouseClick(
        gutter,
        Qt.MouseButton.LeftButton,
        pos=QPoint(gutter.width() - 4, body_top + first_top + body.fontMetrics().height() // 2),
    )
    assert body.visible_block_count() == 2
    assert body.height() < 3 * body.fontMetrics().lineSpacing() + 40
    assert body.verticalScrollBar().maximum() == 0

    editor.stop_timers()
    editor.close()


def test_shared_fold_commits_outer_layout_before_next_paint(qapp):
    """折叠必须在一次刷新内完成函数块、后续内容和滚动范围的布局。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    first = assembly.subroutines[0]
    first.statements = [
        Statement(text="如果 ()"),
        *(Statement(text=f"    内容{index}") for index in range(24)),
        Statement(text="如果结束"),
    ]
    second = Subroutine(name="第二个子程序", statements=[Statement(text="后续代码（）")])
    assembly.subroutines.append(second)
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(620, 420)
    editor.show()
    qapp.processEvents()

    first_block = editor.blocks[first.id]
    second_block = editor.blocks[second.id]
    expanded_height = first_block.height()
    assert editor.verticalScrollBar().maximum() > 0

    assert first_block.body.toggle_flow_fold(0)
    # 不调用 processEvents：这些值必须在折叠点击返回前已经是最终状态，
    # 否则下一帧会先绘制旧函数块留下的大块空白，从而造成闪烁。
    assert first_block.height() < expanded_height
    assert second_block.y() == first_block.geometry().bottom() + 1
    assert editor.verticalScrollBar().maximum() == 0
    assert editor.content.width() == editor.viewport().width()
    assert editor.shared_line_number_area.height() == editor.content.height()

    assert first_block.body.toggle_flow_fold(0)
    assert first_block.height() == expanded_height
    assert second_block.y() == first_block.geometry().bottom() + 1
    assert editor.verticalScrollBar().maximum() > 0
    assert editor.shared_line_number_area.height() == editor.content.height()
    editor.stop_timers()
    editor.close()


def test_routine_gutter_fold_hides_only_its_details_and_preserves_draft(qapp):
    """左侧栏箭头只收起本函数详情，展开后正文草稿应保持不变。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    first = assembly.subroutines[0]
    first.parameters.append(Parameter(name="参数一"))
    first.variables.append(Variable(name="变量一"))
    first.statements = [Statement(text="第一行"), Statement(text="第二行")]
    second = Subroutine(name="第二个子程序", statements=[Statement(text="后续代码")])
    assembly.subroutines.append(second)
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(900, 520)
    editor.show()
    qapp.processEvents()

    first_block = editor.blocks[first.id]
    second_block = editor.blocks[second.id]
    first_block.body.moveCursor(QTextCursor.MoveOperation.End)
    first_block.body.insertPlainText("草稿")
    draft = first_block.body.toPlainText()
    expanded_height = first_block.height()
    second_top = second_block.y()
    gutter = editor.shared_line_number_area

    def click_first_routine_fold() -> None:
        declaration = first_block.tables["declaration"]
        origin = gutter.table_viewport_origin(declaration)
        row_height = declaration.verticalHeader().defaultSectionSize()
        QTest.mouseClick(
            gutter,
            Qt.MouseButton.LeftButton,
            pos=QPoint(gutter.width() - 4, origin.y() + row_height // 2),
        )

    marker_color = QColor("#8c8c8c")
    declaration = first_block.tables["declaration"]
    declaration_origin = gutter.table_viewport_origin(declaration)
    marker_middle = (
        declaration_origin.y() + declaration.verticalHeader().defaultSectionSize() // 2
    )
    gutter_image = gutter.grab().toImage()
    assert any(
        gutter_image.pixelColor(x, y) == marker_color
        for x in range(gutter.width() - 12, gutter.width())
        for y in range(marker_middle - 6, marker_middle + 7)
    )

    click_first_routine_fold()
    assert first_block.collapsed
    assert first_block.tables["declaration"].isVisible()
    assert not first_block.tables["parameters"].isVisible()
    assert not first_block.tables["variables"].isVisible()
    assert not first_block.body.isVisible()
    assert first_block.height() < expanded_height
    assert second_block.y() < second_top
    assert second_block.body.isVisible()
    first_declaration = first_block.tables["declaration"]
    second_declaration = second_block.tables["declaration"]
    first_declaration_bottom = first_declaration.mapTo(
        editor.content,
        QPoint(0, first_declaration.height()),
    ).y()
    second_declaration_top = second_declaration.mapTo(
        editor.content,
        QPoint(0, 0),
    ).y()
    assert (
        second_declaration_top - first_declaration_bottom
        == ROUTINE_COLLAPSED_BOTTOM_SPACING
    )

    click_first_routine_fold()
    assert not first_block.collapsed
    assert first_block.tables["parameters"].isVisible()
    assert first_block.tables["variables"].isVisible()
    assert first_block.body.isVisible()
    assert first_block.body.toPlainText() == draft
    assert first_block.body.pending
    assert first_block.height() == expanded_height
    editor.stop_timers()
    editor.close()


def test_shared_line_number_area_follows_outer_page_scroll(qapp):
    """正文完整展开后，共享栏随外层页面滚动并保持行号点击映射。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text=f"代码{i}") for i in range(40)]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(540, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    assert body.verticalScrollBar().maximum() == 0
    assert editor.verticalScrollBar().maximum() > 0
    editor.verticalScrollBar().setValue(editor.verticalScrollBar().maximum())
    qapp.processEvents()

    requested = []
    editor.breakpoint_requested.connect(lambda routine_id, line: requested.append((routine_id, line)))
    gutter = editor.shared_line_number_area
    body_top = gutter.body_viewport_origin(body).y()
    target_row = 35
    target_block = body.document().findBlockByNumber(target_row)
    row_top = round(body.blockBoundingGeometry(target_block).translated(body.contentOffset()).top())
    QTest.mouseClick(
        gutter,
        Qt.MouseButton.LeftButton,
        pos=QPoint(8, body_top + row_top + body.fontMetrics().height() // 2),
    )
    assert requested == [(routine.id, target_row + 1)]

    editor.stop_timers()
    editor.close()
    # 斜边已启用抗锯齿，边界像素为混合色；实心内部由上下两行纯色像素保证。


def test_plain_body_sync_cleans_unused_line_end_space(qapp):
    """正文提交时清理仍停留在行尾的空格。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id))
    editor.setPlainText("代码")
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert editor.toPlainText() == "代码 "

    assert editor.sync()
    assert editor.toPlainText() == "代码"
    assert SubroutineEditor(document, routine.id).read_body() == "代码"
    editor.stop_deferred_updates()
    editor.close()
