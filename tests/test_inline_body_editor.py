import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from model.ast import Program
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.code_editor import CodeEditor
from ui.inline_parameters import parse_parameter_invocation
from ui.structured_editor import InlineBodyEditor, StructuredCodeEditor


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
    return QApplication.instance() or QApplication([])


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
    result = QImage(editor.code_left() + 30, height, QImage.Format.Format_ARGB32)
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
    arrow_tip = editor.code_left() - 4
    assert rendered.pixelColor(arrow_tip, end) == yellow
    assert rendered.pixelColor(arrow_tip - 3, end - 3) == yellow
    assert rendered.pixelColor(arrow_tip - 3, end + 3) == yellow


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
        " " * max_indent
    ) - 4
    assert all(editor.line_number_width() + 10 <= x <= max_text_start for x, _ in points)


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
