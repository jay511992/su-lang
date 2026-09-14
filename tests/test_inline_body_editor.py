import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from model.ast import Program, Statement, Subroutine
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.code_editor import CodeEditor
from ui.flow_guides import visual_indent_columns
from ui.inline_parameters import parse_parameter_invocation
from ui.structured_body import InlineBodyEditor
from ui.structured_editor import (
    PlainBodyEditor,
    StructuredCodeEditor,
    StructuredLineNumberArea,
)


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
    editor = InlineBodyEditor(_Commands("如果（）\n结束如果（）"))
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
    assert text_left >= 18
    assert text_left + text_width <= editor.line_number_area.width() - editor.fold_marker_gutter_width()


def test_if_completion_inserts_matching_end_marker(qapp):
    """验证补全“如果”后会自动插入对应的“结束如果”。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText("如果")
    editor.moveCursor(QTextCursor.MoveOperation.End)
    editor._insert_completion("如果")

    assert editor.toPlainText() == "如果（）\n    \n结束如果（）"


def test_inline_body_editor_nested_flow_guides_do_not_shift_text_start(qapp):
    editor = InlineBodyEditor(_Commands(
        "如果（）\n    如果（）\n        如果（）\n            普通代码（）\n        结束如果（）\n    结束如果（）\n结束如果（）"
    ))
    editor.show()
    qapp.processEvents()

    assert editor._flow_layout.depth == 3
    assert editor.flow_guide_width() > 0
    assert editor.viewportMargins().left() == editor.line_number_width() + editor.flow_guide_width()
    assert editor.flow_guide_width() == editor.flow_guide_gutter_width()
    assert editor.code_left() == editor.line_number_width() + 20
    assert editor.flow_guide_area.width() == 1


def test_nested_flow_commands_and_body_share_visual_start_column(qapp):
    """同一块普通代码与嵌套判断命令对齐，块内正文再缩进一级。"""
    lines = [
        "如果（条件）",
        "    外层代码块",
        "    如果（条件）",
        "        内层代码块",
        "        如果（条件）",
        "            深层代码块",
        "        结束如果（条件）",
        "    结束如果（条件）",
        "结束如果（条件）",
    ]
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    editor.show()
    qapp.processEvents()

    space_width = editor.fontMetrics().horizontalAdvance(" ")

    def visual_start(index, text):
        leading = len(text) - len(text.lstrip())
        shift = editor.delegate._body_visual_shift(text, index)
        return editor.code_left() + leading * space_width - round(shift)

    for index, text in enumerate(lines):
        row = editor._flow_layout.rows[index]
        if row.role == "start" and len(row.active_lanes) > 1:
            parent_lane = row.active_lanes[-2]
            previous_body = next(
                previous_index for previous_index in range(index - 1, -1, -1)
                if editor._flow_layout.rows[previous_index].role == "body"
                and parent_lane in editor._flow_layout.rows[previous_index].active_lanes
            )
            assert visual_start(index, text) == visual_start(previous_body, lines[previous_body])
        elif row.role == "body" and row.active_lanes:
            parent_start = next(
                previous_index for previous_index in range(index - 1, -1, -1)
                if editor._flow_layout.rows[previous_index].role == "start"
                and editor._flow_layout.rows[previous_index].lane == row.active_lanes[-1]
            )
            assert visual_start(index, text) == visual_start(
                parent_start, lines[parent_start]
            ) + round(visual_indent_columns(4) * space_width)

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
    editor = InlineBodyEditor(_Commands("如果（）\n结束如果（）\n\n普通流程代码（）"))
    editor.show()
    qapp.processEvents()

    assert editor._flow_layout.rows[3].role == "body"
    assert editor._flow_layout.rows[3].depth == 0

    editor.setPlainText("普通流程代码（）")
    qapp.processEvents()

    assert editor.flow_guide_width() == 0
    assert not editor.flow_guide_area.isVisible()


def test_inline_body_editor_can_fold_and_expand_flow_body(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n结束如果（）\n普通代码（）"))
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
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n结束如果（）\n普通代码（）"))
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
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n结束如果（）"))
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
    editor = InlineBodyEditor(_Commands("如果（）\n    流程代码（）\n结束如果（）"))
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
    # 正文自身不叠加行号空白，仅保留流程线槽位（文档边距已归零）。
    assert all(block.body.viewportMargins().left() == 16 for block in blocks)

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
            Statement(text="结束如果（）"),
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


@pytest.mark.parametrize("head,tail", [("如果", "结束如果"), ("判断循环首", "判断循环尾")])
def test_flow_pixels_connect_head_and_tail_without_protruding(qapp, head, tail):
    editor = InlineBodyEditor(_Commands(f"\n{head}（）\n\n\n{tail}（）\n普通代码（）"))
    rendered = _flow_image(editor)
    height = editor._line_height
    start = height + height // 2
    end = 4 * height + height // 2
    yellow = QColor("#ffb000")
    lane = editor.line_number_width() + 10

    assert all(rendered.pixelColor(lane, y) == yellow for y in range(start, end + 1))
    assert all(rendered.pixelColor(lane, y) != yellow for y in range(start))
    assert all(rendered.pixelColor(lane, y) != yellow for y in range(end + 1, rendered.height()))
    arrow_tip = editor.code_left() - 2
    assert rendered.pixelColor(arrow_tip, end) == yellow
    assert any(rendered.pixelColor(x, end - 3) == yellow for x in range(arrow_tip - 6, arrow_tip))
    assert any(rendered.pixelColor(x, end + 3) == yellow for x in range(arrow_tip - 6, arrow_tip))


def test_branch_flow_stays_connected_and_collapsed_flow_stops_on_header(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n否则（）\n    内容\n结束如果（）\n后续代码"))
    expanded = _flow_image(editor)
    height = editor._line_height
    lane = editor.line_number_width() + 10
    yellow = QColor("#ffb000")
    assert all(expanded.pixelColor(lane, y) == yellow
               for y in range(height // 2, 4 * height + height // 2 + 1))
    assert expanded.pixelColor(editor.code_left() - 4, 2 * height + height // 2) == yellow

    assert editor.toggle_flow_fold(0)
    collapsed = _flow_image(editor)
    assert collapsed.pixelColor(editor.code_left() - 4, height // 2) == yellow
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
    lines += ["    " * level + "结束如果（）" for level in reversed(range(depth))]
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    points = [(x, y) for y in range(rendered.height()) for x in range(rendered.width())
              if rendered.pixelColor(x, y) == yellow]
    assert points
    max_indent = max(len(line) - len(line.lstrip()) for line in lines)
    max_text_start = editor.code_left() + editor.fontMetrics().horizontalAdvance(
        " " * round(visual_indent_columns(max_indent))
    ) - 2
    assert all(editor.line_number_width() + 10 <= x <= max_text_start for x, _ in points)


@pytest.mark.parametrize("depth", [1, 3, 8])
@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_nested_flow_blank_rows_keep_each_lane_position(qapp, depth, blank):
    lines = []
    for level in range(depth):
        lines.extend(["    " * level + "如果（）", blank])
    for level in reversed(range(depth)):
        lines.extend(["    " * level + "结束如果（）", blank])
    editor = InlineBodyEditor(_Commands("\n".join(lines)))
    rendered = _flow_image(editor)
    yellow = QColor("#ffb000")
    step = editor.fontMetrics().horizontalAdvance(" ")

    # 检查每层从头部到尾部的整条竖线，覆盖空行、内层头尾以及收口。
    for level in range(depth):
        x = editor.line_number_width() + 10 + round(
            step * visual_indent_columns(level * 4)
        )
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
    lines += ["    " * level + "结束如果（）" for level in reversed(range(depth))]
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
    assert flow_pixels() == before
    editor._text_editor.selectAll()
    qapp.processEvents()
    assert flow_pixels() == before

    assert editor.toggle_flow_fold(1)
    qapp.processEvents()
    folded_editing = flow_pixels()
    editor._end_text_edit()
    qapp.processEvents()
    assert flow_pixels() == folded_editing
    assert editor.toggle_flow_fold(1)
    qapp.processEvents()
    assert flow_pixels() == before
    editor.stop_deferred_updates()
    editor.close()


def test_flow_header_only_shows_fold_marker_and_gutters_do_not_repaint(qapp):
    editor = InlineBodyEditor(_Commands("如果（）\n    信息框（）\n结束如果（）"))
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
    editor = InlineBodyEditor(_Commands("如果（）\n    内容\n结束如果（）\nafter"))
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
    body = "\n如果（真）\n\n    打印输出（1）\n\n结束如果（）\n\n"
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
