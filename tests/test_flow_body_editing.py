"""流程正文保留一行和退格导航的真实按键回归。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QInputMethodEvent, QTextCursor
from PySide6.QtWidgets import QApplication

from compiler.cpp_generator import CppGenerator
from model.ast import Statement
from model.flow_ast import FlowIf, build_flow_ast
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.subroutine_body_editor import PlainBodyEditor
from ui.table_code_editor import TableCodeEditor


@pytest.fixture(params=[True, False], ids=["embedded", "standalone"])
def body_editor(qtbot, request):
    editor = TableCodeEditor(embedded=request.param)
    editor.delegate_history = False
    if request.param:
        editor.set_external_line_number_area(True, 60)
    qtbot.addWidget(editor)
    editor.resize(800, 500)
    editor.show()
    yield editor
    editor.stop_deferred_updates()


def _load(editor, lines):
    editor.setPlainText("\n".join(lines))
    QApplication.processEvents()


def _cursor(editor, row, *, end=False):
    block = editor.document().findBlockByNumber(row)
    cursor = QTextCursor(block)
    if end:
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    else:
        cursor.setPosition(editor._line_indent_boundary(block))
    editor.setTextCursor(cursor)
    return cursor


def _find(editor, text):
    cursor = editor.document().find(text)
    assert not cursor.isNull()
    return cursor.blockNumber()


def test_if_true_completion_uses_own_tail_without_else(body_editor):
    editor = body_editor
    _load(editor, [""])
    editor._insert_completion("如果真", category="system_command")
    source = editor.to_source_text()
    assert "如果真结束" in source
    assert "否则" not in source
    assert "如果结束" not in source
    tail = _find(editor, "如果真结束")
    assert editor._flow_layout.fold_ranges == {0: tail}
    assert editor._flow_layout.rows[tail].true_flow_ends == (0,)
    if editor.embedded:
        assert not editor.document().findBlockByNumber(tail).isVisible()
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics


def test_if_true_end_does_not_close_normal_if():
    flow = build_flow_ast([
        Statement(text=".如果 (a)"), Statement(text="    A()"), Statement(text=".如果真结束"),
    ])
    assert not flow.valid
    assert any(item.code == "mismatched_flow_tail" for item in flow.diagnostics)


@pytest.mark.parametrize("tail", ["如果真结束", "如果真尾", "如果结束"])
def test_if_true_tail_round_trip_and_nested_pairing(body_editor, tail):
    editor = body_editor
    source = f".如果 (outer)\n    .如果真 (inner)\n        A()\n    .{tail}\n    B()\n.如果结束\nZ()"
    _load(editor, source.splitlines())
    assert editor._flow_layout.fold_ranges == {1: 3, 0: 5}
    document = ProjectDocument.create_default()
    statements = document.serializer.deserialize_statements(editor.to_source_text())
    flow = build_flow_ast(statements)
    assert flow.valid, flow.diagnostics
    assert len(flow.nodes) == 2
    outer = flow.nodes[0]
    assert isinstance(outer, FlowIf)
    assert isinstance(outer.then_body[0], FlowIf)
    assert len(outer.then_body) == 2
    assert len(outer.then_body[0].then_body) == 1
    assert statements[3].kind == "if_end"
    restored = "\n".join(document.serializer.statement_source(item) for item in statements)
    assert tail in restored or tail == "如果真尾" and "如果真结束" in restored


@pytest.mark.parametrize("name", ["如果1", "如果2", "如果真1", "判断1", "如果函数", "if_value", "while2"])
@pytest.mark.parametrize("suffix", [" = 1", " ()"])
@pytest.mark.parametrize("following", [False, True])
def test_typing_flow_prefixed_identifier_does_not_keep_flow(body_editor, qtbot, name, suffix, following):
    """逐字输入先经过命令前缀，补全标识符后必须立即取消流程布局。"""
    editor = body_editor
    _load(editor, ["", "Z()"] if following else [""])
    for char in name:
        event = QInputMethodEvent()
        event.setCommitString(char)
        QApplication.sendEvent(editor, event)
    assert editor.toPlainText().splitlines()[0] == name
    assert editor._flow_layout.rows[0].role == "body"
    assert not editor._flow_layout.depth
    event = QInputMethodEvent()
    event.setCommitString(suffix)
    QApplication.sendEvent(editor, event)
    editor._completer.popup().hide()
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert editor.toPlainText() == name + suffix + ("\n\nZ()" if following else "\n")
    assert not editor._flow_layout.depth


@pytest.mark.parametrize("head,tail", [
    ("如果 (a)", "如果结束 ()"), ("判断 (a)", "判断尾 ()"),
    ("计次循环首 (2)", "计次循环尾 ()"),
    ("判断循环首 (a)", "判断循环尾 ()"),
    ("循环判断首 ()", "循环判断尾 (a)"),
    ("变量循环首 (1, 3, 1, i)", "变量循环尾 ()"),
])
def test_last_body_line_survives_backspace(body_editor, qtbot, head, tail):
    editor = body_editor
    _load(editor, [head, "    ", tail])
    _cursor(editor, 1, end=True)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == 0
    assert editor.textCursor().atBlockEnd()
    assert not editor.document().isUndoAvailable()


def test_each_conditional_branch_keeps_its_own_line(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    A()", "否则如果 (b)", "    ", "否则 ()", "    ", "如果结束 ()"])
    for command in ["否则如果", "否则 ()"]:
        row = _find(editor, command) + 1
        previous = editor.document().findBlockByNumber(row).previous()
        while not previous.isVisible():
            previous = previous.previous()
        target = previous.blockNumber()
        _cursor(editor, row, end=True)
        before = editor.toPlainText()
        qtbot.keyClick(editor, Qt.Key.Key_Backspace)
        assert editor.toPlainText() == before
        assert editor.document().findBlockByNumber(row).isVisible()
        assert editor.textCursor().block().isVisible()
        assert editor.textCursor().blockNumber() == target
        assert editor.textCursor().atBlockEnd()


def test_extra_empty_body_line_can_be_removed(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ", "    ", "计次循环尾 ()"])
    _cursor(editor, 2, end=True)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().blockCount() == 3
    assert editor.textCursor().blockNumber() == 1
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().blockCount() == 3
    assert editor.textCursor().blockNumber() == 0


def test_nonempty_body_start_backspace_only_navigates(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()"])
    _cursor(editor, 1)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == 0
    assert editor.textCursor().atBlockEnd()


def test_character_backspace_still_deletes_text(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()"])
    _cursor(editor, 1, end=True)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().findBlockByNumber(1).text().strip() == "AB"
    assert editor.textCursor().blockNumber() == 1


def test_nested_branch_keeps_body_and_parent_structure(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ", "    如果结束 ()", "计次循环尾 ()"])
    _cursor(editor, 2, end=True)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == 1
    assert editor._flow_layout.fold_ranges == {1: 3, 0: 5}


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_selected_body_deletion_keeps_blank_line_and_undo(body_editor, qtbot, key):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "    DEF", "计次循环尾 ()"])
    before = editor.toPlainText()
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.setPosition(editor.document().findBlockByNumber(3).position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, key)
    assert editor.document().blockCount() == 3
    assert not editor.document().findBlockByNumber(1).text().strip()
    assert editor._flow_layout.rows[2].role == "tail"
    assert editor.textCursor().blockNumber() == 1
    editor.undo()
    assert editor.toPlainText() == before
    editor.redo()
    assert editor.document().blockCount() == 3
    assert not editor.document().findBlockByNumber(1).text().strip()


def test_selecting_entire_flow_still_removes_it(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()", "Z"])
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.setPosition(editor.document().findBlockByNumber(_find(editor, "Z")).position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.toPlainText() == "Z"
    assert not editor._flow_layout.fold_ranges


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_multiline_delete_across_branches_preserves_structure(body_editor, qtbot, reverse, key):
    """可见正文跨隐藏分支删除时，未选中的流程头仍拥有完整结构。"""
    editor = body_editor
    if not editor.embedded:
        pytest.skip("隐藏结构保护仅用于嵌入模式")
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "如果结束 ()", "Z"])
    before = editor.to_source_text()
    first = editor.document().find("ABC").selectionStart() + 1
    last = editor.document().find("DEF").selectionStart() + 2
    cursor = QTextCursor(editor.document())
    cursor.setPosition(last if reverse else first)
    cursor.setPosition(first if reverse else last, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, key)
    expected = before.splitlines()
    expected[1] = "    A"
    expected[3] = "    F"
    assert editor.to_source_text().splitlines() == expected
    assert editor._flow_layout.rows[_find(editor, "否则")].role == "branch"
    after = editor.to_source_text()
    flow = build_flow_ast([Statement(text=line) for line in after.splitlines()])
    assert flow.valid, flow.diagnostics
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == after


def test_multiline_delete_from_body_past_tail_preserves_pair(body_editor, qtbot):
    editor = body_editor
    if not editor.embedded:
        pytest.skip("隐藏结构保护仅用于嵌入模式")
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "如果结束 ()", "XYZ"])
    cursor = editor.document().find("ABC")
    cursor.setPosition(cursor.selectionStart())
    cursor.setPosition(editor.document().find("XYZ").selectionStart() + 1,
                       QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert [r.role for r in editor._flow_layout.rows[:5]] == [
        "start", "body", "branch", "body", "tail",
    ]
    assert editor.document().lastBlock().text() == "YZ"
    assert editor._flow_layout.fold_ranges == {0: 4}


@pytest.mark.parametrize("whole_nested", [False, True])
def test_multiline_delete_nested_else_keeps_outer_flow(body_editor, qtbot, whole_nested):
    """删除内层正文保留内外层外壳；选中内层命令头则只移除内层整块。"""
    editor = body_editor
    if not editor.embedded:
        pytest.skip("隐藏结构保护仅用于嵌入模式")
    _load(editor, [
        "如果 (outer)", "    OUT", "否则 ()", "    如果 (inner)",
        "        ABC", "    否则 ()", "        DEF", "    如果结束 ()",
        "    AFTER", "如果结束 ()", "Z",
    ])
    before = editor.to_source_text()
    start = editor.document().find("如果 (inner)" if whole_nested else "ABC").selectionStart()
    end = editor.document().find("AFTER").selectionStart() + 2
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    source = editor.to_source_text()
    assert "OUT" in source and "TER" in source and source.endswith("Z")
    assert "ABC" not in source and "DEF" not in source
    assert len(editor._flow_layout.fold_ranges) == (1 if whole_nested else 2)
    assert source.count(".否则") == (1 if whole_nested else 2)
    assert source.count(".如果结束") == (1 if whole_nested else 2)
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == source


def test_selecting_flow_head_with_newline_removes_whole_group(body_editor, qtbot):
    editor = body_editor
    if not editor.embedded:
        pytest.skip("隐藏结构保护仅用于嵌入模式")
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "如果结束 ()", "Z"])
    before = editor.to_source_text()
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.setPosition(editor.document().findBlockByNumber(1).position(),
                       QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.to_source_text() == "Z"
    assert not editor._flow_layout.fold_ranges
    editor.undo()
    assert editor.to_source_text() == before


def test_multiline_delete_in_same_branch_joins_text(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "    DEF", "如果结束 ()"])
    cursor = editor.document().find("ABC")
    cursor.setPosition(cursor.selectionStart() + 1)
    cursor.setPosition(editor.document().find("DEF").selectionStart() + 2,
                       QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.document().findBlockByNumber(1).text().strip() == "AF"
    assert editor._flow_layout.fold_ranges == {0: 2}


def test_multiline_cut_across_branches_preserves_structure(body_editor):
    editor = body_editor
    if not editor.embedded:
        pytest.skip("隐藏结构保护仅用于嵌入模式")
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "如果结束 ()", "Z"])
    before = editor.to_source_text()
    cursor = editor.document().find("ABC")
    cursor.setPosition(cursor.selectionStart())
    cursor.setPosition(editor.document().find("DEF").selectionEnd(),
                       QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.cut()
    assert "ABC" in QApplication.clipboard().text() and "DEF" in QApplication.clipboard().text()
    assert [row.role for row in editor._flow_layout.rows[:5]] == [
        "start", "body", "branch", "body", "tail",
    ]
    assert "ABC" not in editor.to_source_text() and "DEF" not in editor.to_source_text()
    editor.undo()
    assert editor.to_source_text() == before


def test_loading_empty_branches_adds_input_lines(body_editor):
    editor = body_editor
    _load(editor, ["如果 (a)", "否则如果 (b)", "否则 ()", "如果结束 ()"])
    assert [row.role for row in editor._flow_layout.rows[:7]] == [
        "start", "body", "branch", "body", "branch", "body", "tail",
    ]
    assert all(editor.document().findBlockByNumber(row).isVisible() for row in [1, 3, 5])
    assert not editor.document().isUndoAvailable()


def test_terminal_input_backspace_goes_to_last_visible_body(body_editor, qtbot):
    editor = body_editor
    if not editor.embedded:
        pytest.skip("末尾占位行仅用于嵌入模式")
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()"])
    _cursor(editor, editor.document().blockCount() - 1)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == _find(editor, "ABC")
    assert editor.textCursor().atBlockEnd()


def test_last_body_navigation_preserves_unformatted_head(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首(2)", "    ", "计次循环尾()"])
    _cursor(editor, 1, end=True)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    QApplication.processEvents()
    assert editor.toPlainText() == before
    assert not editor.document().isUndoAvailable()


def test_blank_body_delete_does_not_merge_tail(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ", "计次循环尾 ()"])
    _cursor(editor, 1, end=True)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.document().blockCount() == 3
    assert editor._flow_layout.rows[1].role == "body"
    assert editor._flow_layout.rows[2].role == "tail"


def test_cutting_only_body_retains_placeholder_and_undo(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()"])
    before = editor.toPlainText()
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.setPosition(editor.document().findBlockByNumber(2).position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    editor.cut()
    assert "ABC" in QApplication.clipboard().text()
    assert editor.document().blockCount() == 3
    assert not editor.document().findBlockByNumber(1).text().strip()
    editor.undo()
    assert editor.toPlainText() == before


def test_backspace_after_flow_tail_navigates_without_merging(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()", "XYZ"])
    _cursor(editor, _find(editor, "XYZ"))
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == _find(editor, "计次循环尾")
    assert editor.textCursor().atBlockEnd()


def test_navigation_skips_folded_lines_and_uses_utf16_line_end(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2, 😀)", "    ABC", "计次循环尾 ()", "XYZ"])
    assert editor.toggle_flow_fold(0)
    _cursor(editor, _find(editor, "XYZ"))
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == 0
    assert editor.textCursor().atBlockEnd()


def test_backspace_does_not_remove_unclosed_body_line(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    "])
    _cursor(editor, 1, end=True)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == 0


def test_incomplete_head_does_not_gain_body_while_typing(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 ("])
    assert editor.document().blockCount() == 1


@pytest.mark.parametrize("body_text", ["ABC", "DEF"])
def test_deleting_conditional_body_preserves_other_branch(body_editor, qtbot, body_text):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "如果结束 ()", "XYZ"])
    body_row = _find(editor, body_text)
    cursor = QTextCursor(editor.document().findBlockByNumber(body_row))
    cursor.setPosition(editor.document().findBlockByNumber(body_row + 1).position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().findBlockByNumber(body_row).isVisible()
    assert not editor.document().findBlockByNumber(body_row).text().strip()
    assert _find(editor, "DEF" if body_text == "ABC" else "ABC") > 0
    assert editor._flow_layout.fold_ranges == {0: _find(editor, "如果结束")}


def test_deleting_only_nested_group_keeps_parent_body(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    判断循环首 (a)", "        ABC", "    判断循环尾 ()", "计次循环尾 ()"])
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.setPosition(editor.document().findBlockByNumber(_find(editor, "判断循环尾")).next().position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.document().blockCount() == 3
    assert editor._flow_layout.fold_ranges == {0: 2}
    assert not editor.document().findBlockByNumber(1).text().strip()


def test_readonly_editor_does_not_add_or_delete_body(body_editor, qtbot):
    editor = body_editor
    editor.setReadOnly(True)
    _load(editor, ["计次循环首 (2)", "计次循环尾 ()"])
    before = editor.toPlainText()
    _cursor(editor, 1)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.document().blockCount() == 2


def _indent(editor, block):
    if editor.embedded:
        return editor._logical_indent(block)
    text = block.text().expandtabs(4)
    return len(text) - len(text.lstrip())


def _blank_before(editor, marker, indent):
    block = editor.document().findBlockByNumber(_find(editor, marker)).previous()
    assert block.isVisible()
    assert not block.text().strip()
    assert _indent(editor, block) == indent
    return block


def test_nested_flow_only_leaves_blank_after_inner_tail(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    outer_blank = _blank_before(editor, "计次循环尾", 4)
    assert _find(editor, "如果结束") == _find(editor, "ABC") + 1
    assert outer_blank.blockNumber() == _find(editor, "如果结束") + 1
    assert editor._flow_layout.rows[outer_blank.blockNumber()].active_lanes == (0,)
    assert not editor._flow_layout.body_blank_insertions


def test_typing_after_nested_flow_preserves_cursor_without_another_blank(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    outer_blank = _blank_before(editor, "计次循环尾", 4)
    row = outer_blank.blockNumber()
    _cursor(editor, row, end=True)
    qtbot.keyClicks(editor, "XYZ")
    assert editor.textCursor().blockNumber() == row
    assert editor.textCursor().block().text().strip() == "XYZ"
    assert _indent(editor, editor.textCursor().block()) == 4
    assert _find(editor, "计次循环尾") == row + 1
    assert not editor._flow_layout.body_blank_insertions
    assert not editor._flow_layout.required_body_blank_rows
    assert editor._flow_layout.fold_ranges[_find(editor, "如果 (a)")] < row


@pytest.mark.parametrize("branch", ["否则如果 (b)", "判断 (b)"])
def test_populated_branches_do_not_gain_trailing_blanks(body_editor, branch):
    editor = body_editor
    head = "判断 (a)" if branch.startswith("判断") else "如果 (a)"
    tail = "判断尾 ()" if branch.startswith("判断") else "如果结束 ()"
    _load(editor, [head, "    ABC", branch, "    DEF", tail])
    assert _find(editor, branch) == _find(editor, "ABC") + 1
    assert _find(editor, tail) == _find(editor, "DEF") + 1
    assert not editor._flow_layout.body_blank_insertions
    assert not editor._flow_layout.required_body_blank_rows


def test_trailing_blank_backspace_only_navigates_and_can_be_reentered(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    blank = _blank_before(editor, "计次循环尾", 4)
    previous = blank.previous()
    while not previous.isVisible():
        previous = previous.previous()
    _cursor(editor, blank.blockNumber(), end=True)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before
    assert editor.textCursor().blockNumber() == previous.blockNumber()
    assert editor.textCursor().atBlockEnd()
    assert not editor.document().isUndoAvailable()
    qtbot.keyClick(editor, Qt.Key.Key_Down)
    assert editor.textCursor().blockNumber() == blank.blockNumber()
    assert not editor.textCursor().block().text().strip()


def test_typing_in_nested_exit_line_undo_restores_required_blank(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    blank = _blank_before(editor, "计次循环尾", 4)
    _cursor(editor, blank.blockNumber(), end=True)
    before = editor.toPlainText()
    qtbot.keyClicks(editor, "X")
    after = editor.toPlainText()
    assert after != before
    assert _find(editor, "计次循环尾") == editor.textCursor().blockNumber() + 1
    editor.undo()
    assert editor.toPlainText() == before
    _blank_before(editor, "计次循环尾", 4)
    editor.redo()
    assert editor.toPlainText() == after


def test_deleting_selected_trailing_blank_restores_it_in_same_undo(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    blank = _blank_before(editor, "计次循环尾", 4)
    cursor = QTextCursor(blank)
    cursor.setPosition(blank.next().position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.toPlainText() == before
    _blank_before(editor, "计次循环尾", 4)
    editor.undo()
    assert editor.toPlainText() == before


def test_reload_does_not_accumulate_trailing_blanks(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()", "计次循环尾 ()"])
    for _ in range(3):
        before = editor.to_source_text()
        editor.setPlainText(before)
        assert editor.to_source_text() == before
        assert not editor._flow_layout.body_blank_insertions


def test_unclosed_nested_blocks_do_not_add_blanks_after_plain_code(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    如果 (a)", "        ABC"])
    lines = editor.to_source_text().split("\n")
    assert len(lines) == 3
    assert lines[-1] == "        ABC"
    for _ in range(2):
        editor._post_edit_cursor_sync()
        assert editor.to_source_text().split("\n") == lines


def test_nested_paste_preserves_outer_trailing_input_line(body_editor):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ", "计次循环尾 ()"])
    _cursor(editor, 1, end=True)
    before = editor.toPlainText()
    QApplication.clipboard().setText("如果 (a)\n    ABC\n如果结束 ()")
    editor.paste()
    QApplication.processEvents()
    assert _find(editor, "如果结束") == _find(editor, "ABC") + 1
    _blank_before(editor, "计次循环尾", 4)
    editor.undo()
    assert editor.toPlainText() == before


@pytest.mark.parametrize("method", ["ime", "insert", "completion"])
def test_input_paths_only_add_blank_after_nested_flow_and_undo_together(body_editor, method):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ", "计次循环尾 ()"])
    _cursor(editor, 1, end=True)
    before = editor.toPlainText()
    if method == "ime":
        event = QInputMethodEvent()
        event.setCommitString("中文代码")
        QApplication.sendEvent(editor, event)
    elif method == "insert":
        editor.insertPlainText("ABC")
    else:
        editor._insert_completion("如果")
        _blank_before(editor, "如果结束", 8)
        _blank_before(editor, "计次循环尾", 4)
    if method != "completion":
        assert _find(editor, "计次循环尾") == 2
        assert not editor._flow_layout.body_blank_insertions
        assert not editor._flow_layout.required_body_blank_rows
    editor.undo()
    assert editor.toPlainText() == before


def test_three_nested_levels_keep_distinct_trailing_blanks(body_editor):
    editor = body_editor
    _load(editor, [
        "计次循环首 (2)", "    如果 (a)", "        判断循环首 (b)", "            ABC",
        "        判断循环尾 ()", "    如果结束 ()", "计次循环尾 ()",
    ])
    assert _find(editor, "判断循环尾") == _find(editor, "ABC") + 1
    _blank_before(editor, "如果结束", 8)
    _blank_before(editor, "计次循环尾", 4)
    assert not editor._flow_layout.body_blank_insertions


@pytest.mark.parametrize("source", ["ABC", "信息框 (1)", "返回 ()", "跳出循环 ()"])
def test_plain_code_does_not_require_a_trailing_blank(body_editor, source):
    editor = body_editor
    _load(editor, [source])
    _cursor(editor, 0, end=True)
    editor.insertPlainText("X")
    assert editor.document().blockCount() == 1
    assert not editor._flow_layout.body_blank_insertions
    assert not editor._flow_layout.required_body_blank_rows
    assert not editor._terminal_exit_block().isValid()


@pytest.mark.parametrize("method", ["typing", "paste", "ime"])
def test_plain_code_in_flow_exit_line_stops_replenishing_blank(body_editor, qtbot, method):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()", ""])
    _cursor(editor, editor.document().blockCount() - 1)
    if method == "typing":
        qtbot.keyClicks(editor, "XYZ")
    elif method == "paste":
        QApplication.clipboard().setText("XYZ")
        editor.paste()
    else:
        event = QInputMethodEvent()
        event.setCommitString("XYZ")
        QApplication.sendEvent(editor, event)
    assert editor.document().lastBlock().text() == "XYZ"
    assert editor.textCursor().block() == editor.document().lastBlock()
    assert not editor._terminal_exit_block().isValid()
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    count = editor.document().blockCount()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().blockCount() == count - 1
    assert editor.document().lastBlock().text() == "XYZ"


def test_plain_lines_after_flow_merge_normally(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()", ""])
    _cursor(editor, editor.document().blockCount() - 1)
    editor.insertPlainText("XYZ\nDEF")
    _cursor(editor, _find(editor, "DEF"))
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().lastBlock().text() == "XYZDEF"
    assert not editor._terminal_exit_block().isValid()


def test_loading_plain_code_after_flow_clears_protection(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()"])
    editor.setPlainText("XYZ")
    assert editor.toPlainText() == "XYZ"
    assert not editor._terminal_exit_block().isValid()
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == "XYZ"


def test_deleting_flow_removes_stale_terminal_marker(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()"])
    editor.selectAll()
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert not editor.toPlainText().strip()
    assert not editor._terminal_exit_block().isValid()
    qtbot.keyClicks(editor, "XYZ")
    assert editor.toPlainText() == "XYZ"


def test_plain_input_in_exit_line_and_marker_cleanup_undo_together(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()", ""])
    _cursor(editor, editor.document().blockCount() - 1)
    before = editor.toPlainText()
    qtbot.keyClicks(editor, "X")
    after = editor.toPlainText()
    editor.undo()
    assert editor.toPlainText() == before
    editor.redo()
    assert editor.toPlainText() == after
    assert not editor._terminal_exit_block().isValid()


@pytest.mark.parametrize("key", [Qt.Key.Key_Backspace, Qt.Key.Key_Delete])
def test_plain_trailing_blank_is_deletable_without_a_flow(body_editor, qtbot, key):
    editor = body_editor
    _load(editor, ["ABC", ""])
    _cursor(editor, 1 if key == Qt.Key.Key_Backspace else 0, end=True)
    qtbot.keyClick(editor, key)
    assert editor.toPlainText() == "ABC"
    assert not editor._flow_layout.required_body_blank_rows


@pytest.mark.parametrize("source", ["ABC", "信息框 (1)", "返回 ()", "跳出循环 ()"])
def test_plain_body_inside_flow_does_not_require_trailing_blank(body_editor, source):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", f"    {source}", "计次循环尾 ()"])
    assert editor.document().blockCount() == 3
    assert _find(editor, "计次循环尾") == 2
    assert not editor._flow_layout.body_blank_insertions
    assert not editor._flow_layout.required_body_blank_rows


def test_plain_body_trailing_blank_can_be_deleted_without_replenishing(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "    ", "计次循环尾 ()"])
    before = editor.toPlainText()
    _cursor(editor, 2, end=True)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    after = editor.toPlainText()
    assert editor.document().blockCount() == 3
    assert editor.textCursor().blockNumber() == 1
    assert editor.textCursor().atBlockEnd()
    editor.undo()
    assert editor.toPlainText() == before
    editor.redo()
    assert editor.toPlainText() == after


def test_return_after_plain_body_adds_only_user_requested_blank(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["计次循环首 (2)", "    ABC", "计次循环尾 ()"])
    _cursor(editor, 1, end=True)
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert editor.document().blockCount() == 4
    qtbot.keyClicks(editor, "XYZ")
    assert editor.document().blockCount() == 4
    assert _find(editor, "计次循环尾") == _find(editor, "XYZ") + 1


def test_extra_blank_after_hidden_tail_is_deletable(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "如果结束 ()", "", ""])
    assert not editor._terminal_exit_block().isValid()
    _cursor(editor, editor.document().blockCount() - 1)
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.document().blockCount() == 4
    before = editor.toPlainText()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.toPlainText() == before


def test_comment_after_nested_tail_does_not_force_another_blank(body_editor):
    editor = body_editor
    _load(editor, [
        "计次循环首 (2)", "    如果 (a)", "        ABC", "    如果结束 ()",
        "    // 后续说明", "计次循环尾 ()",
    ])
    assert _find(editor, "计次循环尾") == _find(editor, "// 后续说明") + 1
    assert not editor._flow_layout.body_blank_insertions
    assert not editor._flow_layout.required_body_blank_rows


@pytest.mark.parametrize("nested", [False, True], ids=["top_level", "nested"])
@pytest.mark.parametrize("method", ["typing", "paste", "insert", "ime", "completion", "replace"])
@pytest.mark.parametrize("body_editor", [True], indirect=True, ids=["embedded"])
def test_else_input_repairs_missing_body_indent_without_breaking_pair(body_editor, qtbot, nested, method):
    editor = body_editor
    indent = "    " if nested else ""
    lines = [
        indent + "如果 (a)", indent + "    ABC", indent + "否则 ()",
        "", indent + "如果结束 ()",
    ]
    if nested:
        lines = ["计次循环首 (2)", *lines, "计次循环尾 ()"]
    _load(editor, lines)
    head = QTextCursor(editor.document().find("如果 (a)").block())
    tail = QTextCursor(editor.document().find("如果结束").block())
    parent_tail = QTextCursor(editor.document().find("计次循环尾").block()) if nested else None
    body_row = _find(editor, "否则") + 1
    if method == "replace":
        # 保留载入时缺失的缩进，模拟对已有正文建立精确单行选区。
        raw = QTextCursor(editor.document().findBlockByNumber(body_row))
        raw.insertText("DEF")
        editor._force_rebuild_flow_guides()
    _cursor(editor, body_row, end=True)
    if method == "replace":
        cursor = editor.textCursor()
        cursor.setPosition(cursor.block().position(), QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
    before = editor.toPlainText()
    source_before = editor.to_source_text()
    if method == "typing":
        qtbot.keyClicks(editor, "X")
    elif method == "paste":
        QApplication.clipboard().setText("XYZ\nUVW")
        editor.paste()
    elif method in {"insert", "replace"}:
        editor.insertPlainText("XYZ\nUVW")
    elif method == "ime":
        event = QInputMethodEvent()
        event.setCommitString("中文代码\n继续输入")
        QApplication.sendEvent(editor, event)
    else:
        editor._insert_completion("计次循环首")
    QApplication.processEvents()
    assert _indent(editor, editor.document().findBlockByNumber(body_row)) == (8 if nested else 4)
    assert editor._flow_layout.fold_ranges[head.blockNumber()] == tail.blockNumber()
    assert editor._flow_layout.rows[tail.blockNumber()].role == "tail"
    assert tail.block().isVisible() == (not editor.embedded)
    if nested:
        assert editor._flow_layout.fold_ranges[0] == parent_tail.blockNumber()
    after = editor.toPlainText()
    editor.undo()
    assert editor.toPlainText() == before
    assert editor.to_source_text() == source_before
    editor.redo()
    assert editor.toPlainText() == after
    assert editor._flow_layout.fold_ranges[head.blockNumber()] == tail.blockNumber()


def test_backtab_in_else_body_does_not_dedent_out_of_branch(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "    DEF", "    UVW", "如果结束 ()"])
    _cursor(editor, _find(editor, "UVW"))
    qtbot.keyClick(editor, Qt.Key.Key_Backtab)
    qtbot.keyClicks(editor, "X")
    tail = _find(editor, "如果结束")
    assert _indent(editor, editor.document().findBlockByNumber(_find(editor, "XUVW"))) == 4
    assert editor._flow_layout.fold_ranges[0] == tail
    assert editor._flow_layout.rows[tail].role == "tail"
    assert editor.document().findBlockByNumber(tail).isVisible() == (not editor.embedded)


@pytest.mark.parametrize("body_editor", [True], indirect=True, ids=["embedded"])
@pytest.mark.parametrize("branch", ["否则 ()", "否则如果 (b)"])
def test_paste_after_existing_branch_body_preserves_pair_and_extra_indent(body_editor, branch):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", branch, "DEF", "如果结束 ()"])
    _cursor(editor, _find(editor, "DEF"), end=True)
    before = editor.to_source_text()
    QApplication.clipboard().setText("X\n    UVW")
    editor.paste()
    assert _indent(editor, editor.document().findBlockByNumber(_find(editor, "DEFX"))) == 4
    assert _indent(editor, editor.document().findBlockByNumber(_find(editor, "UVW"))) == 8
    tail = _find(editor, "如果结束")
    assert editor._flow_layout.fold_ranges[0] == tail
    assert not editor.document().findBlockByNumber(tail).isVisible()
    editor.undo()
    assert editor.to_source_text() == before


@pytest.mark.parametrize("body_editor", [True], indirect=True, ids=["embedded"])
def test_backtab_removes_only_extra_indent_in_nested_else(body_editor, qtbot):
    editor = body_editor
    _load(editor, [
        "计次循环首 (2)", "    如果 (a)", "        ABC", "    否则 ()",
        "            DEF", "    如果结束 ()", "计次循环尾 ()",
    ])
    row = _find(editor, "DEF")
    _cursor(editor, row)
    qtbot.keyClick(editor, Qt.Key.Key_Backtab)
    assert _indent(editor, editor.document().findBlockByNumber(row)) == 8
    before = editor.to_source_text()
    qtbot.keyClick(editor, Qt.Key.Key_Backtab)
    assert editor.to_source_text() == before
    assert editor._flow_layout.fold_ranges[1] == _find(editor, "如果结束")


@pytest.mark.parametrize("body_editor", [True], indirect=True, ids=["embedded"])
def test_backspace_in_unindented_empty_else_only_navigates(body_editor, qtbot):
    editor = body_editor
    _load(editor, ["如果 (a)", "    ABC", "否则 ()", "", "如果结束 ()"])
    _cursor(editor, _find(editor, "否则") + 1)
    before = editor.to_source_text()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.to_source_text() == before
    assert editor.textCursor().blockNumber() == _find(editor, "ABC")
    assert editor.textCursor().atBlockEnd()
    assert not editor.document().isUndoAvailable()


@pytest.mark.parametrize("input_prefix", [False, True], ids=["completion", "ime_then_completion"])
def test_third_if_in_second_else_keeps_all_branch_pairs(body_editor, input_prefix):
    editor = body_editor
    _load(editor, [""])
    editor._insert_completion("如果")
    # 补全现在停留在参数括号内；进入正文后再创建嵌套流程。
    _cursor(editor, 1, end=True)
    editor._insert_completion("如果")
    second_else = next(i for i, row in enumerate(editor._flow_layout.rows)
                       if row.role == "branch" and row.lane == 1)
    _cursor(editor, second_else + 1, end=True)
    before = editor.to_source_text()
    if input_prefix:
        event = QInputMethodEvent()
        event.setCommitString("如果")
        QApplication.sendEvent(editor, event)
        before = editor.to_source_text()
    editor._insert_completion("如果")
    QApplication.processEvents()
    source = editor.to_source_text()
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    outer = next(node for node in flow.nodes if isinstance(node, FlowIf))
    second = next(node for node in outer.then_body if isinstance(node, FlowIf))
    third = next(node for node in second.else_body if isinstance(node, FlowIf))
    assert all(node.has_else for node in (outer, second, third))
    assert len([node for node in flow.walk() if isinstance(node, FlowIf)]) == 3
    rows = editor._flow_layout.rows
    assert len([row for row in rows if row.role == "branch"]) == 3
    assert len([row for row in rows if row.role == "tail"]) == 3
    assert len(editor._flow_layout.fold_ranges) == 3
    for start, end in editor._flow_layout.fold_ranges.items():
        assert rows[start].lane == rows[end].lane
        assert rows[start].source_indent == rows[end].source_indent
        assert editor.document().findBlockByNumber(end).isVisible() == (not editor.embedded)
    assert editor.textCursor().blockNumber() == max(editor._flow_layout.fold_ranges)
    assert editor.textCursor().positionInBlock() == editor.textCursor().block().text().index("(") + 1
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == source
    editor.setPlainText(source)
    assert editor.to_source_text() == source


@pytest.mark.parametrize("command,tail", [
    ("计次循环首", "计次循环尾"), ("判断循环首", "判断循环尾"), ("判断开始", "判断结束"),
])
def test_nested_same_command_completion_does_not_reuse_parent_tail(body_editor, command, tail):
    editor = body_editor
    _load(editor, [""])
    editor._insert_completion(command)
    _cursor(editor, 1, end=True)
    editor._insert_completion(command)
    rows = editor._flow_layout.rows
    assert len(editor._flow_layout.fold_ranges) == 2
    assert len([row for row in rows if row.command == tail]) == 2
    for start, end in editor._flow_layout.fold_ranges.items():
        assert rows[start].source_indent == rows[end].source_indent
        assert rows[start].lane == rows[end].lane
    flow = build_flow_ast([Statement(text=line) for line in editor.to_source_text().splitlines()])
    assert flow.valid, flow.diagnostics


@pytest.mark.parametrize("tail", ["如果结束 ()", ".endif ()", "如果结束辅助 ()"])
def test_completion_reuses_only_exact_same_level_tail(body_editor, tail):
    editor = body_editor
    _load(editor, ["如", tail])
    _cursor(editor, 0, end=True)
    editor._insert_completion("如果")
    branches = [row for row in editor._flow_layout.rows if row.role == "branch"]
    if "辅助" in tail:
        assert len(branches) == 1
        assert editor.document().find("如果结束辅助").block().isValid()
    else:
        assert not branches
        assert len(editor._flow_layout.fold_ranges) == 1


def test_nested_else_completion_commits_and_generates_three_separate_ifs(qtbot):
    document = ProjectDocument.create_default()
    routine = document.program.assemblies[0].subroutines[0]
    routine.statements = []
    commands = SubroutineEditor(document, routine.id)
    editor = PlainBodyEditor(commands, embedded=True)
    qtbot.addWidget(editor)
    try:
        editor._insert_completion("如果")
        _cursor(editor, 1, end=True)
        editor._insert_completion("如果")
        assert editor.sync()
        second_else = next(i for i, row in enumerate(editor._flow_layout.rows)
                           if row.role == "branch" and row.lane == 1)
        _cursor(editor, second_else + 1)
        editor._insert_completion("如果")
        assert editor.sync()
        flow = build_flow_ast(commands.snapshot().statements)
        assert flow.valid, flow.diagnostics
        generated = "\n".join(CppGenerator()._render_flow_nodes(flow.nodes))
        assert generated.count("if (true)") == 3
        assert generated.count("} else {") == 3
        assert "else if" not in generated
        assert generated.count("{") == generated.count("}")
        # 使用实际提交后的源码重新载入，确认保存不会改变三级分支归属。
        editor.setPlainText(commands.read_body())
        assert len(editor._flow_layout.fold_ranges) == 3
        for start, end in editor._flow_layout.fold_ranges.items():
            assert editor._flow_layout.rows[start].lane == editor._flow_layout.rows[end].lane
            assert not editor.document().findBlockByNumber(end).isVisible()
    finally:
        editor.stop_deferred_updates()
