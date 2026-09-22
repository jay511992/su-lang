import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QContextMenuEvent, QFont, QFontDatabase, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from model.ast import DataType, Parameter, Program, Statement, Subroutine, Variable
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


def test_add_subroutine_edits_name_at_end_without_row_selection(qapp):
    """新建子程序后直接续写默认名称，不选中函数声明行。"""
    document = ProjectDocument(Program.create_default())
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.show()
    qapp.processEvents()

    node_id = editor.add_subroutine()
    qapp.processEvents()

    table = editor.blocks[node_id].tables["declaration"]
    cell_editor = table.cell_delegate.active_editor
    assert cell_editor is not None
    line_editor = table.cell_delegate._line_editor(cell_editor)
    expected = document.get_subroutine(node_id).name
    assert line_editor.text() == expected
    assert line_editor.cursorPosition() == len(expected)
    assert not line_editor.hasSelectedText()
    assert table.selectedIndexes() == []
    editor.stop_timers()
    editor.close()


def test_context_menu_new_subroutine_inserts_after_clicked_routine(qapp):
    """代码区右键新建子程序应紧跟右键所在函数，而不是追加到文件末尾。"""
    first = Subroutine(name="函数一")
    second = Subroutine(name="函数二")
    program = Program.create_default()
    program.assemblies[0].subroutines = [first, second]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.show_all_subroutines()
    editor.show()
    qapp.processEvents()
    target = editor.blocks[first.id].body
    position = target.mapToGlobal(target.rect().center())
    menu = editor.build_context_menu_for_widget(target, position)
    assert menu is not None

    new_action = next(
        action for action in menu.actions()
        if action.text() == "N.新子程序\tCtrl+N"
    )
    new_action.trigger()
    qapp.processEvents()

    routines = document.program.assemblies[0].subroutines
    assert [item.id for item in routines if item.id in {first.id, second.id}] == [
        first.id, second.id,
    ]
    assert len(routines) == 3
    assert routines[0].id == first.id
    assert routines[2].id == second.id
    assert routines[1].name.startswith("子程序")
    menu.deleteLater()
    editor.stop_timers()
    editor.close()


def test_routine_name_enter_adds_blank_parameter(qapp):
    """函数名称按回车后新增空名称参数并进入参数编辑。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.show()
    qapp.processEvents()

    declaration = editor.blocks[routine.id].tables["declaration"]
    assert declaration.edit_from_end(declaration.model().index(0, 0))
    QTest.keyClick(declaration.cell_delegate._line_editor(
        declaration.cell_delegate.active_editor
    ), Qt.Key.Key_Return)
    qapp.processEvents()

    routine = document.get_subroutine(routine.id)
    assert [parameter.name for parameter in routine.parameters] == [""]
    assert routine.parameters[0].type.name == ""
    parameters = editor.blocks[routine.id].tables["parameters"]
    assert parameters.currentIndex().row() == 0
    assert parameters.cell_delegate.active_editor is not None
    assert parameters.cell_delegate._line_editor(
        parameters.cell_delegate.active_editor
    ).text() == ""
    editor.stop_timers()
    editor.close()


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


def test_line_spacing_updates_body_edges_against_surrounding_tables(qapp):
    """行距变化后正文首尾与前后表格保持相同的额外留白。"""
    document = ProjectDocument(Program.create_default())
    assembly = document.program.assemblies[0]
    assembly.subroutines[0].statements = [
        Statement(text="第一行"),
        Statement(text="第二行"),
    ]
    assembly.subroutines.append(
        Subroutine(name="第二个子程序", statements=[Statement(text="第三行")])
    )
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(700, 600)
    editor.show()
    qapp.processEvents()

    blocks = editor._ordered_routine_blocks()
    first, second = blocks[0], blocks[1]
    first_table = first.tables["declaration"]
    second_table = second.tables["declaration"]

    def content_y(widget, y):
        return widget.mapTo(editor.content, QPoint(0, y)).y()

    def distances():
        head_gap = content_y(first.body.viewport(), 0) - content_y(
            first_table, first_table.height()
        )
        tail_gap = content_y(second_table, 0) - content_y(
            first.body.viewport(), first.body.viewport().height()
        )
        return head_gap, tail_gap

    default_head, default_tail = distances()
    editor.apply_editor_settings(EditorSettings(line_spacing=1.5))
    qapp.processEvents()
    spaced_head, spaced_tail = distances()

    expected_edge = first.body._embedded_edge_spacing()
    assert expected_edge > 0
    assert first.body.viewportMargins().top() == expected_edge
    assert first.body.viewportMargins().bottom() == expected_edge
    assert spaced_head == default_head + expected_edge
    assert spaced_tail == default_tail + expected_edge
    assert first.body.height() > first.body.viewport().height()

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
    for section in ("assembly",):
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
    for body in (first_body, second_body):
        origin = gutter.body_viewport_origin(body)
        block = body.document().firstBlock()
        top = round(body.blockBoundingGeometry(block).translated(body.contentOffset()).top())
        expected = focus_color if body.hasFocus() else body.viewport().palette().base().color()
        assert gutter_image.pixelColor(2, origin.y() + top) == expected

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


def test_structured_editor_current_line_background_crosses_gutter(qapp):
    """当前行背景应从行号栏连续绘制到代码正文。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="第一行"), Statement(text="第二行")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(640, 360)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    gutter = editor.shared_line_number_area
    body.setFocus()
    qapp.processEvents()
    origin = gutter.body_viewport_origin(body)
    block = body.textCursor().block()
    top = round(body.blockBoundingGeometry(block).translated(body.contentOffset()).top())
    row_y = origin.y() + top + body.fontMetrics().height() // 2
    gutter_image = gutter.grab().toImage()
    body_image = body.viewport().grab().toImage()

    assert gutter_image.pixelColor(2, row_y) == QColor("#2a2d2e")
    assert gutter_image.pixelColor(gutter.width() - 2, row_y) == QColor("#2a2d2e")
    assert body_image.pixelColor(2, body.fontMetrics().height() // 2) == QColor("#2a2d2e")

    editor.stop_timers()
    editor.close()


def test_structured_editor_content_fills_narrow_viewport(qapp):
    """结构化代码页变窄时正文仍铺满视口，不产生横向滚动条。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="第一行")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(360, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    assert editor.content.width() == editor.viewport().width()
    # 内容页左侧保留 8px 页面边距，正文右侧应贴住同一块内容的内边界。
    assert body.geometry().right() == editor.content.width() - 9
    assert body.frameWidth() == 0
    assert body.viewport().geometry().left() == 0
    assert body.mapTo(editor.content, body.rect().topLeft()).x() == (
        editor.shared_line_number_area.geometry().right() + 1
    )
    assert body.viewport().mapTo(editor.content, body.viewport().rect().topLeft()).x() == (
        editor.shared_line_number_area.geometry().right() + 1
    )
    assert editor.horizontalScrollBar().maximum() == 0

    editor.stop_timers()
    editor.close()


def test_shared_line_number_width_does_not_grow_after_repeated_clicks(qapp):
    """连续点击共享行号栏后，行号栏宽度不能重复累加缓冲。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="第一行"), Statement(text="第二行")]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(640, 360)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    gutter = editor.shared_line_number_area
    initial_width = gutter.width()
    click_y = gutter.body_viewport_origin(body).y() + body.fontMetrics().height() // 2
    for _ in range(5):
        QTest.mouseClick(
            gutter,
            Qt.MouseButton.LeftButton,
            pos=QPoint(8, click_y),
        )
        qapp.processEvents()

    assert gutter.width() == initial_width
    assert editor._gutter_width == initial_width

    editor.stop_timers()
    editor.close()


def test_plain_body_copy_outputs_e_source_and_paste_restores_table_rendering(qapp):
    """正文多选复制输出易源码，粘贴后继续显示表格流程样式。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id), embedded=True)
    editor.setPlainText(
        ".如果 (条件)\n"
        "    输出调试文本 (\"真\")\n"
        ".否则\n"
        "    输出调试文本 (\"假\")\n"
        ".如果结束"
    )
    cursor = editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    editor.setTextCursor(cursor)

    editor.copy()

    copied = QApplication.clipboard().text()
    assert copied == (
        ".如果 (条件)\n"
        "    输出调试文本 (\"真\")\n"
        ".否则\n"
        "    输出调试文本 (\"假\")\n"
        ".如果结束"
    )
    editor.setPlainText("")
    QApplication.clipboard().setText(copied)
    editor.paste()
    editor._flush_pending_flow_layout()
    qapp.processEvents()
    assert editor.to_source_text() == copied
    assert editor.toPlainText().splitlines()[0] == "如果 (条件)"
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()
    editor.stop_deferred_updates()
    editor.close()


def test_plain_body_flow_cut_and_undo_restore_complete_source(qapp):
    """剪切完整流程代码块后，一次撤销应恢复正文、分支和结束命令。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id), embedded=True)
    source = (
        ".如果 (条件)\n"
        "    输出调试文本 (\"真\")\n"
        ".否则\n"
        "    输出调试文本 (\"假\")\n"
        ".如果结束"
    )
    editor.setPlainText(source)
    cursor = editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    editor.setTextCursor(cursor)

    editor.cut()

    assert QApplication.clipboard().text() == source
    assert source not in editor.to_source_text()
    editor.undo()
    qapp.processEvents()
    assert editor.to_source_text() == source
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()
    assert editor.sync()
    assert SubroutineEditor(document, routine.id).read_body() == source
    editor.stop_deferred_updates()
    editor.close()


def test_structured_editor_ctrl_a_selects_tables_and_body_as_one_source(qapp):
    """表格页 Ctrl+A 应同时选择声明表和正文，并按易源码顺序复制。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text='输出调试文本 ("内容")')],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body
    body.setFocus()

    QTest.keyClick(body, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    body.copy()

    assert editor.has_composite_selection()
    assert editor.blocks[routine.id].tables["declaration"].selected_rows() == [0]
    assert editor.blocks[routine.id].tables["parameters"].selected_rows() == [0]
    assert editor.blocks[routine.id].tables["variables"].selected_rows() == [0]
    copied = QApplication.clipboard().text()
    assert ".程序集" in copied
    assert ".子程序 测试函数" in copied
    assert ".参数 参数1" in copied
    assert ".局部变量 变量1" in copied
    assert '输出调试文本 ("内容")' in copied
    editor.stop_timers()
    editor.close()


def test_code_page_menu_copy_uses_composite_table_and_body_selection(qapp):
    """代码页主菜单复制应识别声明与正文组成的页面级选区。"""
    from ui.code_page import CodePage

    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        statements=[Statement(text="代码1")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    page = CodePage(document, routine.id)
    page.show()
    qapp.processEvents()
    block = page.structured.blocks[routine.id]
    page.structured._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 0),
    )

    page.clipboard_action("copy")

    assert QApplication.clipboard().text() == ".参数 参数1, 文本型\n代码1"
    page.shutdown()
    page.close()


def test_code_page_delete_command_uses_composite_table_and_body_selection(qapp):
    """代码页删除命令应整体删除声明与正文组合选区。"""
    from ui.code_page import CodePage

    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    page = CodePage(document, routine.id)
    page.show()
    qapp.processEvents()
    block = page.structured.blocks[routine.id]
    page.structured._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 0),
    )

    page.delete_selected_row()

    changed = document.get_subroutine(routine.id)
    assert changed.parameters == []
    assert changed.variables == []
    assert [statement.text for statement in changed.statements] == ["代码2"]
    page.shutdown()
    page.close()


def test_structured_editor_shift_selects_table_and_body_range(qapp):
    """从参数表用 Shift 扩展到正文时，应同时保留中间变量表和代码行。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[
            Parameter(name="参数1", type=DataType("文本型")),
            Parameter(name="参数2", type=DataType("整数型")),
        ],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    parameter_table = block.tables["parameters"]
    anchor = (parameter_table, 1)
    editor._selection_anchor = anchor

    editor._apply_composite_selection(anchor, (block.body, 0))
    editor.copy_composite_selection()

    assert editor.has_composite_selection()
    assert parameter_table.selected_rows() == [1]
    assert block.tables["variables"].selected_rows() == [0]
    assert block.body.textCursor().hasSelection()
    assert QApplication.clipboard().text() == (
        ".参数 参数2, 整数型\n"
        ".局部变量 变量1, 整数型\n"
        "代码1"
    )
    editor.stop_timers()
    editor.close()


def test_structured_editor_composite_delete_is_one_document_transaction(qapp):
    """参数、变量和正文组合选区删除应一次提交并可一次撤销。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    start = (block.tables["parameters"], 0)
    editor._apply_composite_selection(start, (block.body, 0))

    assert editor.delete_composite_selection()

    changed = document.get_subroutine(routine.id)
    assert changed.parameters == []
    assert changed.variables == []
    assert [statement.text for statement in changed.statements] == ["代码2"]
    assert len(document.history.past) == 1
    assert document.undo()
    restored = document.get_subroutine(routine.id)
    assert [item.name for item in restored.parameters] == ["参数1"]
    assert [item.name for item in restored.variables] == ["变量1"]
    assert [statement.text for statement in restored.statements] == ["代码1", "代码2"]
    editor.stop_timers()
    editor.close()


def test_structured_editor_composite_paste_restores_mixed_declarations_and_body(qapp):
    """组合剪切内容粘贴后应分别恢复参数、变量和正文，而不误写表格区域。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    start = (block.tables["parameters"], 0)
    editor._apply_composite_selection(start, (block.body, 0))

    editor.cut_composite_selection()
    block.tables["parameters"].setCurrentIndex(
        block.tables["parameters"].model().index(0, 0)
    )
    editor.paste_composite_selection(block.tables["parameters"])

    restored = document.get_subroutine(routine.id)
    assert [item.name for item in restored.parameters] == ["参数1"]
    assert [item.name for item in restored.variables] == ["变量1"]
    assert [statement.text for statement in restored.statements] == ["代码1", "代码2"]
    editor.stop_timers()
    editor.close()


def test_structured_editor_composite_replace_paste_is_one_undo_step(qapp):
    """组合选区直接粘贴替换时，一次撤销应恢复替换前的全部内容。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="旧参数", type=DataType("文本型"))],
        variables=[Variable(name="旧变量", type=DataType("整数型"))],
        statements=[Statement(text="旧代码"), Statement(text="保留代码")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    editor._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 0),
    )
    QApplication.clipboard().setText(
        ".参数 新参数, 文本型\n"
        ".局部变量 新变量, 整数型\n"
        "新代码"
    )

    editor.paste_composite_selection(block.tables["parameters"])

    changed = document.get_subroutine(routine.id)
    assert [item.name for item in changed.parameters] == ["新参数"]
    assert [item.name for item in changed.variables] == ["新变量"]
    assert [statement.text for statement in changed.statements] == ["新代码", "保留代码"]
    assert len(document.history.past) == 1
    assert document.undo()
    restored = document.get_subroutine(routine.id)
    assert [item.name for item in restored.parameters] == ["旧参数"]
    assert [item.name for item in restored.variables] == ["旧变量"]
    assert [statement.text for statement in restored.statements] == ["旧代码", "保留代码"]
    editor.stop_timers()
    editor.close()


def test_structured_editor_invalid_composite_replace_paste_rolls_back(qapp):
    """组合替换内容解析失败时，不应删除原选区或污染撤销历史。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="旧参数", type=DataType("文本型"))],
        variables=[Variable(name="旧变量", type=DataType("整数型"))],
        statements=[Statement(text="旧代码"), Statement(text="保留代码")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    editor._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 0),
    )
    QApplication.clipboard().setText(".参数 新参数, 无返回值")

    editor.paste_composite_selection(block.tables["parameters"])

    restored = document.get_subroutine(routine.id)
    assert [item.name for item in restored.parameters] == ["旧参数"]
    assert [item.name for item in restored.variables] == ["旧变量"]
    assert [statement.text for statement in restored.statements] == ["旧代码", "保留代码"]
    assert document.history.past == []
    editor.stop_timers()
    editor.close()


@pytest.mark.parametrize("reverse", [False, True])
def test_structured_editor_mouse_release_keeps_table_and_body_selection(qapp, reverse):
    """跨表格和正文拖选松开后，不应被原生控件清除其中一段选区。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    parameter_table = block.tables["parameters"]
    parameter_position = parameter_table.viewport().mapToGlobal(
        parameter_table.visualRect(parameter_table.model().index(0, 0)).center()
    )
    body_cursor = QTextCursor(block.body.document().findBlockByNumber(1))
    body_position = block.body.viewport().mapToGlobal(
        block.body.cursorRect(body_cursor).center()
    )
    anchor_widget, anchor_position = (
        (block.body, body_position)
        if reverse
        else (parameter_table, parameter_position)
    )
    target_widget, target_position = (
        (parameter_table, parameter_position)
        if reverse
        else (block.body, body_position)
    )

    editor.selection_mouse_press(
        anchor_widget,
        anchor_position,
        Qt.KeyboardModifier.NoModifier,
    )
    editor.selection_mouse_move(target_widget, target_position)
    assert editor.has_composite_selection()

    # Qt 的表格或文本控件会在自身 mouseReleaseEvent 中更新原生选区，
    # 用清空模拟这一时序，页面协调器必须按最终鼠标位置恢复完整选区。
    parameter_table.selectionModel().clearSelection()
    cursor = block.body.textCursor()
    cursor.clearSelection()
    block.body.setTextCursor(cursor)
    editor.selection_mouse_release(target_widget, target_position)
    editor.copy_composite_selection()

    assert parameter_table.selected_rows() == [0]
    assert block.tables["variables"].selected_rows() == [0]
    assert block.body.textCursor().hasSelection()
    assert QApplication.clipboard().text() == (
        ".参数 参数1, 文本型\n"
        ".局部变量 变量1, 整数型\n"
        "代码1\n"
        "代码2"
    )
    editor.stop_timers()
    editor.close()


def test_structured_editor_body_drag_keeps_character_selection(qapp):
    """正文内部拖选继续按字符选择，不能被页面级整行选择覆盖。"""
    routine = Subroutine(
        name="测试函数",
        statements=[Statement(text="代码内容")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 420)
    editor.show()
    qapp.processEvents()
    body = editor.blocks[routine.id].body
    start_cursor = QTextCursor(body.document())
    start_cursor.setPosition(0)
    end_cursor = QTextCursor(body.document())
    end_cursor.setPosition(2)
    start = body.cursorRect(start_cursor).center()
    end = body.cursorRect(end_cursor).center()

    QTest.mousePress(body.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(body.viewport(), end, delay=20)
    QTest.mouseRelease(body.viewport(), Qt.MouseButton.LeftButton, pos=end)

    assert not editor.has_composite_selection()
    assert body.textCursor().selectedText() == "代码"
    editor.stop_timers()
    editor.close()


def test_structured_editor_body_click_clears_composite_selection(qapp):
    """组合选择后单击正文，应退出整页选择并只保留正文光标。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 420)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    editor._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 1),
    )
    target = block.body.cursorRect(
        QTextCursor(block.body.document().findBlockByNumber(0))
    ).center()

    QTest.mouseClick(block.body.viewport(), Qt.MouseButton.LeftButton, pos=target)

    assert not editor.has_composite_selection()
    assert block.tables["parameters"].selected_rows() == []
    assert not block.body.textCursor().hasSelection()
    editor.stop_timers()
    editor.close()


def test_structured_editor_background_click_clears_composite_selection(qapp):
    """点击代码页的空白容器区域也应退出组合选区。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        statements=[Statement(text="代码1")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(900, 700)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    editor._apply_composite_selection(
        (block.tables["parameters"], 0),
        (block.body, 0),
    )

    QTest.mouseClick(editor.content, Qt.MouseButton.LeftButton, pos=QPoint(850, 650))

    assert not editor.has_composite_selection()
    assert block.tables["parameters"].selected_rows() == []
    assert not block.body.textCursor().hasSelection()
    editor.stop_timers()
    editor.close()


@pytest.mark.parametrize("area", ["body", "block", "content", "scrollbar"])
def test_structured_editor_context_menu_is_available_on_whole_edit_area(qapp, area):
    """编辑页各区域右键都应使用统一的表格编辑菜单。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        statements=[Statement(text="代码1")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(900, 700)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    widgets = {
        "body": block.body,
        "block": block,
        "content": editor.content,
        "scrollbar": editor.viewport(),
    }
    target = widgets[area]
    global_position = target.mapToGlobal(target.rect().center())
    built = editor.build_context_menu_for_widget(target, global_position)

    assert built is not None
    assert target.contextMenuPolicy() == Qt.ContextMenuPolicy.NoContextMenu
    assert any(action.text() == "C.复制\tCtrl+C" for action in built.actions())
    built.deleteLater()

    dispatched = []
    editor._show_context_menu = lambda widget, event: dispatched.append(widget)
    local_position = target.rect().center()
    global_position = target.mapToGlobal(local_position)
    context_event = QContextMenuEvent(
        QContextMenuEvent.Reason.Mouse,
        local_position,
        global_position,
    )
    QApplication.sendEvent(target, context_event)
    assert dispatched == [target]
    editor.stop_timers()
    editor.close()


def test_structured_editor_selected_declaration_can_delete_routine(qapp):
    """函数声明行被明确选中后，Delete 应删除整个函数并支持撤销。"""
    first = Subroutine(
        name="函数1",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        statements=[Statement(text="代码1")],
    )
    second = Subroutine(name="函数2", statements=[Statement(text="代码2")])
    program = Program.create_default()
    program.assemblies[0].subroutines = [first, second]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show_all_subroutines()
    editor.show()
    qapp.processEvents()
    declaration = editor.blocks[first.id].tables["declaration"]
    declaration.select_rows([0])

    QTest.keyClick(declaration, Qt.Key.Key_Delete)

    assert [item.name for item in document.program.assemblies[0].subroutines] == ["函数2"]
    assert len(document.history.past) == 1
    assert document.undo()
    assert [item.name for item in document.program.assemblies[0].subroutines] == [
        "函数1", "函数2",
    ]
    editor.stop_timers()
    editor.close()


@pytest.mark.parametrize("reverse", [False, True])
def test_structured_editor_real_mouse_drag_selects_table_and_body(qapp, reverse):
    """真实鼠标事件双向跨越参数表和正文后，应形成可复制的组合选区。"""
    routine = Subroutine(
        name="测试函数",
        parameters=[Parameter(name="参数1", type=DataType("文本型"))],
        variables=[Variable(name="变量1", type=DataType("整数型"))],
        statements=[Statement(text="代码1"), Statement(text="代码2")],
    )
    program = Program.create_default()
    program.assemblies[0].subroutines = [routine]
    document = ProjectDocument(program)
    editor = StructuredCodeEditor(document, program.assemblies[0].id)
    editor.resize(720, 520)
    editor.show()
    qapp.processEvents()
    block = editor.blocks[routine.id]
    table = block.tables["parameters"]
    table_global = table.viewport().mapToGlobal(
        table.visualRect(table.model().index(0, 0)).center()
    )
    body_cursor = QTextCursor(block.body.document().findBlockByNumber(1))
    body_global = block.body.viewport().mapToGlobal(
        block.body.cursorRect(body_cursor).center()
    )
    anchor = block.body if reverse else table
    start_global = body_global if reverse else table_global
    target_global = table_global if reverse else body_global
    start = anchor.viewport().mapFromGlobal(start_global)
    target = anchor.viewport().mapFromGlobal(target_global)

    QTest.mousePress(anchor.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(anchor.viewport(), target, delay=20)
    QTest.mouseRelease(anchor.viewport(), Qt.MouseButton.LeftButton, pos=target)
    editor.copy_composite_selection()

    assert editor.has_composite_selection()
    assert QApplication.clipboard().text() == (
        ".参数 参数1, 文本型\n"
        ".局部变量 变量1, 整数型\n"
        "代码1\n"
        "代码2"
    )
    editor.stop_timers()
    editor.close()
