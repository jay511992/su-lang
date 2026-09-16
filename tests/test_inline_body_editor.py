import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from model.ast import Parameter, Program, Statement, Subroutine, Variable
from model.editor_settings import EditorSettings
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.code_editor import _EDITOR_CURSOR_COLOR, CodeEditor
from ui.editor_geometry import (
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_END_STEM_LENGTH,
    FLOW_LANE_OFFSET,
)
from ui.inline_parameters import parse_parameter_invocation
from ui.structured_body import InlineBodyEditor
from ui.structured_editor import (
    ROUTINE_COLLAPSED_BOTTOM_SPACING,
    StructuredCodeEditor,
    StructuredLineNumberArea,
)
from ui.subroutine_body_editor import PlainBodyEditor


class _Commands:
    def __init__(self, text: str):
        self.text = text

    def read_body(self) -> str:
        return self.text

    def replace_body(self, text: str) -> bool:
        changed = text != self.text
        self.text = text
        return changed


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


def _expected_height(editor: InlineBodyEditor) -> int:
    document_margin = editor.document().documentMargin()
    block_height = editor.blockCount() * editor.fontMetrics().lineSpacing() + document_margin * 2
    margins = editor.contentsMargins()
    return round(block_height + margins.top() + margins.bottom() + 2)


def _expected_visible_height(editor: InlineBodyEditor) -> int:
    document_margin = editor.document().documentMargin()
    block_height = editor.visible_block_count() * editor.fontMetrics().lineSpacing() + document_margin * 2
    margins = editor.contentsMargins()
    return round(block_height + margins.top() + margins.bottom() + 2)


@pytest.mark.parametrize("text", ["", "第一行", "第一行\n第二行", "第一行\n\n第三行"])
def test_inline_body_editor_height_matches_document(qapp, text):
    editor = InlineBodyEditor(_Commands(text))
    editor.show()
    qapp.processEvents()

    assert editor.height() == _expected_height(editor)


def test_inline_body_editor_resizes_immediately_when_line_count_changes(qapp):
    editor = InlineBodyEditor(_Commands("第一行"))
    editor.show()
    qapp.processEvents()
    initial_height = editor.height()

    editor.insertPlainText("\n第二行")

    assert editor.height() > initial_height
    assert editor.height() == _expected_height(editor)


def test_inline_body_editor_keeps_flow_guides_outside_line_numbers(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n如果结束（）"))
    editor.show()
    qapp.processEvents()

    assert editor.flow_guide_width() > 0
    assert editor.line_number_area.width() == editor.line_number_width()
    assert editor.flow_guide_area.isVisible()
    assert editor.flow_guide_area.geometry().left() == editor.line_number_width() + 1
    assert editor.viewportMargins().left() == editor.line_number_width() + editor.flow_guide_width()
    assert editor.flow_guide_area.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert editor.flow_guide_area.testAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
    assert editor.flow_guide_area.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    text_left, text_width = editor.line_number_text_geometry()
    metrics = editor.gutter_metrics()
    assert text_left - editor.breakpoint_gutter_width() == metrics.item_padding
    assert editor.breakpoint_gutter_width() == editor.fold_marker_gutter_width()
    assert text_left + text_width <= editor.line_number_area.width() - editor.fold_marker_gutter_width()
    assert editor.line_number_width() >= (
        editor.breakpoint_gutter_width()
        + editor.fontMetrics().horizontalAdvance("2")
        + 2 * metrics.item_padding
        + editor.fold_marker_gutter_width()
    )
    assert editor.fold_marker_hit_start() - (text_left + text_width) == metrics.item_padding
    marker_left = editor.fold_marker_right() - metrics.fold_marker_size
    assert abs(
        marker_left - editor.fold_marker_hit_start()
        - (editor.line_number_width() - editor.fold_marker_right())
    ) <= 1


def test_inline_body_editor_hides_structural_text_before_flow_layout_refresh(qapp):
    """流程布局延迟刷新期间，结构节点文字也应立即保持隐藏。"""
    editor = InlineBodyEditor(_Commands("普通代码（）"))
    editor.show()
    qapp.processEvents()
    editor._begin_text_edit(0)
    cursor = editor._text_editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    editor._text_editor.setTextCursor(cursor)
    editor._text_editor.insertPlainText("否则（）")

    # 输入信号只启动延迟流程重建；此时映射仍是旧布局，必须依靠源码行
    # 即时回退判定，不能让结构命令在覆盖层或委托中短暂出现。
    assert editor.delegate._show_row_text(0, editor._flow_layout.rows[0]) is False
    assert editor._text_editor._is_hidden_embedded_flow_row(0) is True
    editor.stop_deferred_updates()
    editor.close()


def test_if_completion_inserts_matching_end_marker(qapp):
    """验证补全“如果”后会自动插入完整的否则分支和结束标记。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText("如果")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor._insert_completion("如果")

    assert editor.toPlainText() == ".如果（）\n    \n.否则（）\n    \n.如果结束（）"


def test_inline_body_editor_nested_flow_guides_do_not_shift_text_start(qapp):
    editor = InlineBodyEditor(_Commands(
        "如果（）\n    如果（）\n        如果（）\n            普通代码（）\n        如果结束（）\n    如果结束（）\n如果结束（）"
    ))
    editor.show()
    qapp.processEvents()

    assert editor._flow_layout.depth == 3
    assert editor.flow_guide_width() > 0
    assert editor.viewportMargins().left() == editor.line_number_width() + editor.flow_guide_width()
    assert editor.flow_guide_width() == editor.flow_guide_gutter_width()
    assert editor.code_left() == editor.line_number_width() + 10 + FLOW_LANE_OFFSET
    assert editor.flow_guide_area.width() == 1


def test_nested_flow_commands_and_body_share_visual_start_column(qapp):
    """直属正文与流程头同列，内嵌判断按固定流程槽逐层右移。"""
    lines = [
        "如果（条件）",
        "    外层代码块",
        "    如果（条件）",
        "        内层代码块",
        "        如果（条件）",
        "            深层代码块",
        "        如果结束（条件）",
        "    如果结束（条件）",
        "如果结束（条件）",
    ]
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    editor.show()
    qapp.processEvents()

    space_width = editor.fontMetrics().horizontalAdvance(" ")

    def visual_start(index, text):
        leading = len(text) - len(text.lstrip())
        shift = editor.delegate._body_visual_shift(text, index)
        return editor.code_left() + leading * space_width - round(shift)

    outer = visual_start(0, lines[0])
    for index, text in enumerate(lines):
        row = editor._flow_layout.rows[index]
        assert visual_start(index, text) == outer + row.visual_level * FLOW_LANE_OFFSET

    # 每个内层流程轨道与上一层流程头的文字起点严格对齐。
    for index in (2, 4):
        row = editor._flow_layout.rows[index]
        lane_level = dict(row.lane_visual_levels)[row.lane]
        lane_x = editor.line_number_width() + 10 + lane_level * FLOW_LANE_OFFSET
        assert lane_x == outer + (lane_level - 1) * FLOW_LANE_OFFSET

    # 视觉对齐不应改写嵌套正文的源码缩进。
    assert editor.toPlainText() == "\n".join(lines)
    editor.close()


def test_parameter_marker_area_does_not_extend_into_code_text(qapp):
    editor = InlineBodyEditor(_Commands("信息框（“提示”）"))
    editor.show()
    qapp.processEvents()

    assert editor.parameter_marker_area.geometry().right() < editor.code_left()


def test_parameter_invocation_parses_nested_arguments():
    invocation = parse_parameter_invocation("信息框（相加（1，2），1）")

    assert invocation is not None
    assert invocation.command == "信息框"
    assert invocation.arguments == ("相加（1，2）", "1")
    assert len(invocation.fields) == 4


def test_inline_body_editor_parameter_marker_opens_message_box_form(qapp):
    editor = InlineBodyEditor(_Commands("信息框（“你好”）"))
    editor.show()
    qapp.processEvents()

    assert set(editor._parameter_invocations) == {0}
    assert editor.parameter_marker_area.isVisible()
    assert editor.toggle_parameter_panel(0)
    qapp.processEvents()
    assert editor._parameter_panel.isVisible()
    assert len(editor._parameter_panel._editors) == 4
    editor._apply_parameter_values(
        (0, editor._parameter_invocations[0]),
        ("“提示”", "1", "“标题”", ""),
    )
    assert "“提示”" in editor.toPlainText()
    assert "“标题”" in editor.toPlainText()


def test_inline_body_editor_removes_flow_overlay_after_flow_code(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n如果结束（）\n\n普通流程代码（）"))
    editor.show()
    qapp.processEvents()

    assert editor._flow_layout.rows[3].role == "body"
    assert editor._flow_layout.rows[3].depth == 0

    editor.setPlainText("普通流程代码（）")
    qapp.processEvents()

    assert editor.flow_guide_width() == 0
    assert not editor.flow_guide_area.isVisible()


def test_inline_body_editor_can_fold_and_expand_flow_body(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n如果结束（）\n普通代码（）"))
    editor.show()
    qapp.processEvents()

    assert editor._flow_layout.fold_ranges == {0: 2}
    assert editor.visible_block_count() == 4
    assert editor.toggle_flow_fold(0)
    qapp.processEvents()

    assert editor._hidden_flow_rows == {1, 2}
    assert not editor.document().findBlockByNumber(1).isVisible()
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert editor.document().findBlockByNumber(3).isVisible()
    assert editor.visible_block_count() == 2
    assert editor.toPlainText().splitlines()[1] == "    流程代码（）"

    assert editor.toggle_flow_fold(0)
    qapp.processEvents()
    assert editor.visible_block_count() == 4
    assert all(editor.document().findBlockByNumber(index).isVisible() for index in range(4))


def test_inline_body_editor_fold_updates_height_immediately(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n如果结束（）\n普通代码（）"))
    editor.show()
    qapp.processEvents()

    expanded_height = editor.height()
    assert expanded_height == _expected_visible_height(editor)
    assert editor.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert not editor.verticalScrollBar().isVisible()

    assert editor.toggle_flow_fold(0)
    assert editor.height() == _expected_visible_height(editor)
    assert editor.height() < expanded_height


def test_inline_body_editor_line_number_fold_marker_toggles_with_mouse(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n如果结束（）"))
    editor.show()
    qapp.processEvents()
    requested = []
    editor.breakpoint_requested.connect(requested.append)

    click_point = QPoint(editor.line_number_area.width() - 4, editor.fontMetrics().height() // 2)
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, click_point)
    qapp.processEvents()
    assert editor._hidden_flow_rows == {1, 2}
    assert requested == []

    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, click_point)
    qapp.processEvents()
    assert editor._hidden_flow_rows == set()
    assert requested == []


def test_inline_body_editor_breakpoint_click_does_not_toggle_fold(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n如果结束（）"))
    editor.show()
    qapp.processEvents()
    requested = []
    editor.breakpoint_requested.connect(requested.append)

    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, QPoint(6, editor.fontMetrics().height() // 2))
    qapp.processEvents()

    assert requested == [1]
    assert editor._hidden_flow_rows == set()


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
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
    assert body.visible_block_count() == 3
    assert body.toPlainText().splitlines() == [
        "如果（）",
        "真分支（）",
        "否则（）",
        "假分支（）",
        "如果结束（）",
    ]
    assert body.to_source_text().splitlines() == [
        ".如果（）",
        "    真分支（）",
        ".否则（）",
        "    假分支（）",
        ".如果结束（）",
    ]
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_visible_line_numbers_do_not_skip_hidden_structure(qapp):
    """否则和如果结束实际隐藏后，左侧可见编号必须连续。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
    assert first_body.line_number_span() == 3

    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_keeps_structural_rows_hidden_after_fold_cycle(qapp):
    """流程块展开后只恢复正文，隐藏结构源码行不能重新获得行高。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
    assert max(row_pixels) >= FLOW_CONNECTOR_LENGTH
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
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_LENGTH) / 2)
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


def test_hidden_if_end_stem_stops_before_following_visible_row(qapp):
    """隐藏“如果结束”的出口线和箭头不能进入后续代码行。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果（）"),
        Statement(text="    真分支（）"),
        Statement(text="否则（）"),
        Statement(text="    假分支（）"),
        Statement(text="如果结束（）"),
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
    following_bottom = following_top + round(body.blockBoundingRect(following).height())
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    stem_x = round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_LENGTH) / 2)

    assert any(
        image.pixelColor(stem_x, y) == yellow
        for y in range(max(0, following_top - body.fontMetrics().height()), following_top)
    )
    assert all(
        image.pixelColor(stem_x, y) != yellow
        for y in range(following_top, min(image.height(), following_bottom))
    )
    editor.stop_timers()
    editor.close()


def test_embedded_plain_body_draws_if_flow_line_in_external_gutter(qapp):
    """共享行号栏模式必须完整绘制最外层“如果”的入口和收口横线。"""
    document = ProjectDocument(Program.create_default())
    routine = next(document.program.all_subroutines())
    routine.statements = [
        Statement(text="如果（）"),
        Statement(text=""),
        Statement(text="    如果（）"),
        Statement(text="    如果结束（）"),
        Statement(text=""),
        Statement(text="如果结束（）"),
    ]
    editor = StructuredCodeEditor(document, document.program.assemblies[0].id)
    editor.resize(520, 300)
    editor.show()
    qapp.processEvents()

    body = editor.blocks[routine.id].body
    image = body.viewport().grab().toImage()
    yellow = QColor("#ffb000")

    def line_middle(block_number: int) -> int:
        block = body.document().findBlockByNumber(block_number)
        top = round(body.blockBoundingGeometry(block).translated(body.contentOffset()).top())
        return top + body.fontMetrics().height() // 2

    expected_head_connector = set(range(FLOW_CONNECTOR_LENGTH + 1))
    # 收口行末端由抗锯齿三角形占据，不要求每个像素都是纯黄色。
    expected_tail_connector = set(range(FLOW_CONNECTOR_LENGTH))
    outer_head_x = {
        x for x in range(body.viewport().width())
        if image.pixelColor(x, line_middle(0)) == yellow
    }
    outer_tail_x = {
        x for x in range(body.viewport().width())
        if image.pixelColor(x, line_middle(5)) == yellow
    }
    assert expected_head_connector <= outer_head_x
    assert expected_tail_connector <= outer_tail_x
    assert image.pixelColor(FLOW_CONNECTOR_LENGTH, line_middle(5)) != body.palette().base().color()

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
            Statement(text="如果（）"),
            Statement(text="    信息框（1）"),
            Statement(text="如果结束（）"),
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
    assert body.visible_block_count() == 1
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
        Statement(text="如果（）"),
        *(Statement(text=f"    内容{index}") for index in range(24)),
        Statement(text="如果结束（）"),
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


def test_structured_body_double_click_opens_editor_at_click_position(qapp):
    editor = InlineBodyEditor(_Commands("abcdef\nsecond"))
    editor.resize(500, 80)
    editor.show()
    qapp.processEvents()

    row_rect = editor.view.visualRect(editor.model.index(0, 0))
    click = QPoint(editor.code_left(), row_rect.center().y())
    QTest.mouseDClick(editor.view.viewport(), Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier, click)
    qapp.processEvents()

    assert editor._active_editor is not None
    assert editor._active_editor.hasFocus()
    assert editor._active_editor.textCursor().position() == 0


def test_structured_body_single_click_opens_editor_and_places_cursor(qapp):
    editor = InlineBodyEditor(_Commands("abcdef\nsecond"))
    editor.resize(500, 80)
    editor.show()
    qapp.processEvents()

    row_rect = editor.view.visualRect(editor.model.index(0, 0))
    click = QPoint(editor.code_left() + editor.fontMetrics().horizontalAdvance("ab"), row_rect.center().y())
    QTest.mouseClick(editor.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, click)
    qapp.processEvents()

    assert editor._active_editor is not None
    assert editor._active_editor.hasFocus()
    assert editor._active_editor.textCursor().position() == 2
    assert editor._active_editor.viewport().height() >= editor._line_height - 1
    assert editor._active_editor.objectName() == "StructuredInlineRowEditor"
    assert editor._active_editor.document().documentMargin() == 0
    assert editor._active_editor.blockBoundingRect(
        editor._active_editor.document().firstBlock()
    ).height() == editor._line_height


def test_structured_body_nested_click_and_cursor_follow_visual_column(qapp):
    """表格正文内嵌行向右补齐后，点击和光标不能跳回源码缩进列。"""
    source = "如果（）\n    如果（）\n        内层代码\n    如果结束（）\n如果结束（）"
    editor = InlineBodyEditor(_Commands(source))
    editor.setFont(QFont("Consolas", 6))
    editor._text_editor.setFont(editor.font())
    editor._update_geometry()
    editor._refresh_flow_guides(immediate=True)
    editor.resize(500, 110)
    editor.show()
    qapp.processEvents()

    row_number = 1
    text = editor.model.rows[row_number]
    shift = editor.delegate._body_visual_shift(text, row_number)
    assert shift < 0
    row_rect = editor.view.visualRect(editor.model.index(row_number, 0))
    visual_end = (
        editor.code_left()
        + editor.fontMetrics().horizontalAdvance(text)
        - round(shift)
    )
    QTest.mouseClick(
        editor.view.viewport(),
        Qt.MouseButton.LeftButton,
        pos=QPoint(visual_end, row_rect.center().y()),
    )
    qapp.processEvents()

    text_editor = editor._active_editor
    assert text_editor is not None
    assert text_editor.textCursor().positionInBlock() == len(text)
    visual_cursor = text_editor._visual_cursor_rect()
    assert visual_cursor is not None
    assert visual_cursor.left() == (
        text_editor.cursorRect(text_editor.textCursor()).left() - round(shift)
    )


def test_structured_body_editor_uses_dark_text_and_selection_colors(qapp):
    editor = InlineBodyEditor(_Commands("普通代码（）"))
    editor.show()
    qapp.processEvents()
    editor.view.edit(editor.model.index(0, 0))
    qapp.processEvents()

    row_editor = editor._active_editor
    assert row_editor is not None
    assert editor.palette().color(editor.palette().ColorRole.Base).name() == "#1e1e1e"
    assert editor.palette().color(editor.palette().ColorRole.Text).name() == "#d4d4d4"
    palette = row_editor.palette()
    assert palette.color(palette.ColorRole.Base).name() == "#1e1e1e"
    assert palette.color(palette.ColorRole.Text).name() == "#d4d4d4"
    assert palette.color(palette.ColorRole.Highlight).name() == "#094771"
    assert palette.color(palette.ColorRole.HighlightedText).name() == "#ffffff"


def test_structured_body_editor_supports_multiline_enter_and_clipboard(qapp):
    editor = InlineBodyEditor(_Commands("first\nsecond\nlast"))
    editor.resize(500, 100)
    editor.show()
    qapp.processEvents()

    editor.view.edit(editor.model.index(1, 0))
    qapp.processEvents()
    row_editor = editor._active_editor
    assert row_editor is not None
    row_editor.setFocus()
    QTest.keyClick(row_editor, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(row_editor, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text() == "first\nsecond\nlast"

    QTest.keyClick(row_editor, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier)
    assert row_editor.toPlainText() == ""
    QTest.keyClick(row_editor, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert row_editor.toPlainText() == "first\nsecond\nlast"
    QTest.keyClick(row_editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert row_editor.toPlainText() == ""
    QTest.keyClick(row_editor, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert row_editor.toPlainText() == "first\nsecond\nlast"

    cursor = row_editor.textCursor()
    second = row_editor.document().findBlockByNumber(1)
    cursor.setPosition(second.position() + len(second.text()))
    row_editor.setTextCursor(cursor)
    QTest.keyClick(row_editor, Qt.Key.Key_Return)
    qapp.processEvents()
    assert editor._active_editor is not None
    assert editor._active_editor.toPlainText() == "first\nsecond\n\nlast"
    assert editor.toPlainText() == "first\nsecond\n\nlast"


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_structured_body_editor_drag_selects_and_deletes_multiple_rows(qapp, key):
    editor = InlineBodyEditor(_Commands("first\nsecond\nthird"))
    editor.resize(500, 80)
    editor.show()
    qapp.processEvents()

    start = QPoint(editor.code_left(), editor._line_height // 2)
    end = QPoint(editor.code_left(), editor._line_height * 2 + editor._line_height // 2)
    QTest.mousePress(editor.view.viewport(), Qt.MouseButton.LeftButton,
                     Qt.KeyboardModifier.NoModifier, start)
    QTest.mouseMove(editor.view.viewport(), end, 100)
    QTest.mouseRelease(editor.view.viewport(), Qt.MouseButton.LeftButton,
                       Qt.KeyboardModifier.NoModifier, end)
    qapp.processEvents()

    assert editor._text_editor.textCursor().hasSelection()
    QTest.keyClick(editor.view.viewport(), key)
    qapp.processEvents()
    assert editor.toPlainText() == "third"


def test_structured_body_editor_emits_cursor_changes_for_active_row(qapp):
    editor = InlineBodyEditor(_Commands("abcdef"))
    editor.show()
    qapp.processEvents()
    editor.view.edit(editor.model.index(0, 0))
    qapp.processEvents()
    row_editor = editor._active_editor
    assert row_editor is not None
    changes = []
    editor.cursorPositionChanged.connect(lambda: changes.append(editor.textCursor().positionInBlock()))

    row_editor.moveCursor(QTextCursor.MoveOperation.Start)
    row_editor.moveCursor(QTextCursor.MoveOperation.Right)
    qapp.processEvents()

    assert changes
    assert editor.textCursor().positionInBlock() == 1


def test_structured_body_insert_key_adds_row_after_current(qapp):
    editor = InlineBodyEditor(_Commands("one\ntwo"))
    editor.show()
    qapp.processEvents()
    editor._set_current_row(0)

    QTest.keyClick(editor.view.viewport(), Qt.Key.Key_Insert)
    qapp.processEvents()

    assert editor.toPlainText() == "one\n\ntwo"
    assert editor.current_row == 1


def _flow_image(editor):
    """独立栅格化真实流程绘制，检测首尾断线、越界和折叠残线。"""
    height = editor.model.rowCount() * editor._line_height
    # 图像必须包含最深层缩进，否则越界轨道根本没有被测试覆盖。
    text_width = max(editor.fontMetrics().horizontalAdvance(line.expandtabs(4))
                     for line in editor.model.rows)
    result = QImage(editor.code_left() + text_width + 30, height, QImage.Format.Format_ARGB32)
    result.fill(QColor("#1e1e1e"))
    painter = QPainter(result)
    for view_row in range(editor.model.rowCount()):
        physical_row = editor.model.physical_row(view_row)
        rect = QRect(0, view_row * editor._line_height, result.width(), editor._line_height)
        editor.delegate._paint_flow(painter, rect, physical_row, editor.model.rows[physical_row])
    painter.end()
    return result


@pytest.mark.parametrize("head,tail", [("如果", "如果结束"), ("判断循环首", "判断循环尾")])
def test_flow_pixels_connect_head_and_tail_without_protruding(qapp, head, tail):
    editor = InlineBodyEditor(_Commands(f"\n{head}（）\n\n\n{tail}（）\n普通代码（）"))
    rendered = _flow_image(editor)
    height = editor._line_height
    start = height + height // 2
    end = 4 * height + height // 2
    yellow = QColor("#ffb000")
    lane = editor.line_number_width() + 10

    assert all(rendered.pixelColor(lane, y) == yellow for y in range(start, end + 1))
    assert all(rendered.pixelColor(lane, y) != yellow for y in range(start - 1))
    assert all(rendered.pixelColor(lane, y) != yellow for y in range(end + 1, rendered.height()))
    arrow_tip = editor.code_left() - 2
    # 尖端为抗锯齿混合色，不能再由穿出三角形的横线伪装成纯色像素。
    assert rendered.pixelColor(arrow_tip, end) != QColor("#1e1e1e")
    assert rendered.pixelColor(arrow_tip + 1, end) == QColor("#1e1e1e")
    assert any(rendered.pixelColor(x, end - 1) == yellow
               for x in range(arrow_tip - 7, arrow_tip))
    assert any(rendered.pixelColor(x, end + 1) == yellow
               for x in range(arrow_tip - 7, arrow_tip))
    # 斜边已启用抗锯齿，边界像素为混合色；实心内部由上下两行纯色像素保证。


def test_inline_end_if_connector_has_centered_vertical_stem(qapp):
    """兼容表格正文也要从如果结束横线中心向下绘制出口线。"""
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n如果结束（）\n    "))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    tail_top = 2 * editor._line_height
    lane_x = editor.line_number_width() + 10
    connector_tip = editor.code_left() - 2
    stem_x = round((lane_x + connector_tip) / 2)
    tail_middle = tail_top + editor._line_height // 2

    assert all(
        rendered.pixelColor(stem_x, y) == yellow
        for y in range(tail_middle, tail_middle + FLOW_END_STEM_LENGTH + 1)
    )
    assert rendered.pixelColor(stem_x, tail_middle - 2) != yellow
    assert rendered.pixelColor(stem_x - 1, tail_middle + 2) != yellow
    assert rendered.pixelColor(stem_x + 1, tail_middle + 2) != yellow


def test_inline_end_if_stem_is_visible_past_delegate_row_clip(qapp):
    """真实表格视图中，如果结束出口线应越过当前项目行裁剪。"""
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n如果结束（）\n    "))
    editor.resize(600, 120)
    editor.show()
    qapp.processEvents()
    rendered = editor.view.viewport().grab().toImage()
    yellow = QColor("#ffb000")
    tail_rect = editor.view.visualRect(editor.model.index(editor.model.view_row(2), 0))
    tail_middle = tail_rect.top() + editor._line_height // 2
    lane_x = editor.line_number_width() + 10
    connector_tip = editor.code_left() - 2
    stem_x = round((lane_x + connector_tip) / 2)

    assert rendered.pixelColor(stem_x, tail_middle + editor._line_height) == yellow
    editor.close()


def test_branch_flow_stays_connected_and_collapsed_flow_stops_on_header(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n否则（）\n    内容\n如果结束（）\n后续代码"))
    expanded = _flow_image(editor)
    height = editor._line_height
    lane = editor.line_number_width() + 10
    yellow = QColor("#ffb000")
    assert all(expanded.pixelColor(lane, y) == yellow
               for y in range(height // 2, 4 * height + height // 2 + 1))
    branch_y = 2 * height + height // 2
    assert any(expanded.pixelColor(x, branch_y) == yellow
               for x in range(editor.code_left() - 8, editor.code_left()))

    assert editor.toggle_flow_fold(0)
    collapsed = _flow_image(editor)
    assert any(collapsed.pixelColor(x, height // 2) == yellow
               for x in range(editor.code_left() - 8, editor.code_left()))
    assert all(collapsed.pixelColor(x, y) != yellow
               for y in range(height // 2 + 4, collapsed.height())
               for x in range(editor.line_number_width(), editor.code_left()))


@pytest.mark.parametrize("suffix", ["\n\n\n", "\n普通代码（）", "\n\n普通代码（）"])
def test_unclosed_flow_pixels_stop_before_following_rows(qapp, suffix):
    editor = InlineBodyEditor(_Commands("如果（）\n    内容" + suffix))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    # 空行边界的箭头可以画在首个空行，其余空行和顶层代码必须干净。
    first_plain = 3 if suffix == "\n\n普通代码（）" else 2
    assert all(rendered.pixelColor(x, y) != yellow
               for y in range(first_plain * editor._line_height, rendered.height())
               for x in range(editor.line_number_width(), editor.code_left()))


@pytest.mark.parametrize("depth", [1, 3, 8])
def test_nested_flow_pixels_stay_between_parameter_marker_and_text(qapp, depth):
    lines = ["    " * level + "如果（）" for level in range(depth)]
    lines += ["    " * depth + "信息框（）"]
    lines += ["    " * level + "如果结束（）" for level in reversed(range(depth))]
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    points = [(x, y) for y in range(rendered.height()) for x in range(rendered.width())
              if rendered.pixelColor(x, y) == yellow]
    assert points
    max_text_start = editor.code_left() + (depth - 1) * FLOW_LANE_OFFSET - 2
    assert all(editor.line_number_width() + 10 <= x <= max_text_start for x, _ in points)


@pytest.mark.parametrize("depth", [1, 3, 8])
@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_nested_flow_blank_rows_keep_each_lane_position(qapp, depth, blank):
    lines = []
    for level in range(depth):
        lines.extend(["    " * level + "如果（）", blank])
    for level in reversed(range(depth)):
        lines.extend(["    " * level + "如果结束（）", blank])
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    # 检查每层从头部到尾部的整条竖线，覆盖空行、内层头尾以及收口。
    for level in range(depth):
        x = editor.line_number_width() + 10 + level * FLOW_LANE_OFFSET
        start = 2 * level * editor._line_height + editor._line_height // 2
        end = (4 * depth - 2 - 2 * level) * editor._line_height + editor._line_height // 2
        assert all(rendered.pixelColor(x, y) == yellow for y in range(start, end + 1))
        # 后续外层尾部的横线可能经过相同 x；只检查其空行中的竖线残留。
        for row in range(4 * depth - 1 - 2 * level, len(lines), 2):
            assert rendered.pixelColor(x, row * editor._line_height + 2) != yellow


@pytest.mark.parametrize("depth", [3, 8])
def test_nested_flow_pixels_survive_editing_selection_and_folding(qapp, depth):
    lines = ["    " * level + "如果（）" for level in range(depth)]
    lines += ["", "    " * depth + "内容", ""]
    lines += ["    " * level + "如果结束（）" for level in reversed(range(depth))]
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    editor.resize(900, editor.height())
    editor.show()
    qapp.processEvents()

    def flow_pixels():
        """抓取完整控件，覆盖真实编辑层和选区背景的叠加效果。"""
        rendered = editor.grab().toImage()
        yellow = QColor("#ffb000")
        return {(x, y) for y in range(rendered.height()) for x in range(rendered.width())
                if rendered.pixelColor(x, y) == yellow}

    before = flow_pixels()
    assert before
    editor._begin_text_edit(depth - 1, at_end=True)
    qapp.processEvents()
    editing = flow_pixels()
    assert (editing & {
        point for point in before
        if point[0] < editor.code_left()
    }) == {
        point for point in before
        if point[0] < editor.code_left()
    }
    editor._text_editor.selectAll()
    qapp.processEvents()
    selected = flow_pixels()
    assert (selected & {
        point for point in before
        if point[0] < editor.code_left()
    }) == {
        point for point in before
        if point[0] < editor.code_left()
    }

    assert editor.toggle_flow_fold(1)
    qapp.processEvents()
    folded_editing = flow_pixels()
    editor._end_text_edit()
    qapp.processEvents()
    # 结束编辑会移除选区覆盖层；箭头及竖线几何必须保持不变，
    # 文本光栅化的抗锯齿像素不作为流程线结果比较。
    assert (flow_pixels() & {
        point for point in folded_editing
        if point[0] < editor.code_left()
    }) == {
        point for point in folded_editing
        if point[0] < editor.code_left()
    }
    assert editor.toggle_flow_fold(1)
    qapp.processEvents()
    restored = flow_pixels()
    assert (restored & {
        point for point in before
        if point[0] < editor.code_left()
    }) == {
        point for point in before
        if point[0] < editor.code_left()
    }
    editor.stop_deferred_updates()
    editor.close()


def test_flow_header_only_shows_fold_marker_and_gutters_do_not_repaint(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    信息框（）\n如果结束（）"))
    editor.resize(450, editor.height())
    editor.show()
    qapp.processEvents()
    rendered = editor.grab().toImage()
    grey = QColor("#8c8c8c")
    assert not any(rendered.pixelColor(x, y) == grey
                   for y in range(editor._line_height)
                   for x in range(editor.line_number_width(), editor.code_left()))
    assert editor.has_parameter_marker(1)
    assert not editor.has_parameter_marker(0)
    editor.line_number_area.hide()
    editor.parameter_marker_area.hide()
    editor.flow_guide_area.hide()
    assert editor.grab().toImage() == rendered
    editor.close()


def test_first_row_parameter_click_and_dismiss_resets_marker(qapp):
    editor = InlineBodyEditor(_Commands("信息框（“提示”）\n普通代码（）"))
    editor.resize(450, editor.height())
    editor.show()
    qapp.processEvents()
    QTest.mouseClick(editor.parameter_marker_area, Qt.MouseButton.LeftButton,
                     pos=QPoint(4, editor._line_height // 2))
    assert editor._parameter_panel.isVisible()
    assert editor._parameter_panel_row == 0
    QTest.keyClick(editor._parameter_panel, Qt.Key.Key_Escape)
    qapp.processEvents()
    assert not editor._parameter_panel.isVisible()
    assert editor._parameter_panel_row == -1
    editor.close()


def test_empty_fold_slot_does_not_set_breakpoint(qapp):
    editor = InlineBodyEditor(_Commands("普通代码（）"))
    editor.show()
    qapp.processEvents()
    requested = []
    editor.breakpoint_requested.connect(requested.append)
    QTest.mouseClick(editor.line_number_area, Qt.MouseButton.LeftButton,
                     pos=QPoint(editor.line_number_width() - 4, editor._line_height // 2))
    assert requested == []
    editor.close()


def test_folded_editor_click_targets_following_visible_code(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n如果结束（）\nafter"))
    editor.resize(450, editor.height())
    editor.show()
    qapp.processEvents()
    editor._begin_text_edit(0)
    editor.toggle_flow_fold(0)
    qapp.processEvents()
    QTest.mouseClick(editor.view.viewport(), Qt.MouseButton.LeftButton,
                     pos=QPoint(editor.code_left(), editor._line_height + editor._line_height // 2))
    assert editor.textCursor().blockNumber() == 3
    assert editor._text_editor.verticalScrollBar().value() == 0
    assert not editor._text_editor.verticalScrollBar().isVisible()
    editor.close()


@pytest.mark.parametrize("suffix", [".suproj", ".eproj"])
def test_editor_recreated_from_saved_project_preserves_blank_rows(qapp, tmp_path, suffix):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = InlineBodyEditor(SubroutineEditor(document, routine.id))
    body = "\n如果（真）\n\n    打印输出（1）\n\n如果结束（）\n\n"
    editor.setPlainText(body)
    editor.sync()
    expected_height = editor.height()
    expected_folds = dict(editor._flow_layout.fold_ranges)
    editor.stop_deferred_updates()
    editor.close()
    path = document.save(tmp_path / f"编辑框空行{suffix}")

    reopened_document = ProjectDocument.load(path)
    reopened = InlineBodyEditor(SubroutineEditor(reopened_document, routine.id))
    reopened.show()
    qapp.processEvents()
    assert reopened.toPlainText() == body
    assert reopened.blockCount() == len(body.split("\n"))
    assert reopened.height() == expected_height
    assert reopened._flow_layout.fold_ranges == expected_folds
    reopened.stop_deferred_updates()
    reopened.close()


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
