"""通过真实候选列表确认流程配套命令，而非直接调用插入函数。"""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QInputMethodEvent, QTextCursor
from PySide6.QtWidgets import QApplication

from model.ast import Statement
from model.flow_ast import build_flow_ast
from ui.table_code_editor import TableCodeEditor


@pytest.mark.parametrize("command", ["无参函数", "返回", "结束", "输出调试文本"])
@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Space])
def test_call_candidates_place_cursor_inside_parentheses(qtbot, command, existing, key):
    """真实候选确认覆盖无参函数、普通系统命令和已有参数括号。"""
    from modules.code_punctuation import empty_call_completion

    editor = TableCodeEditor()
    qtbot.addWidget(editor)
    editor.resize(800, 300)
    editor.show()
    editor.setFocus()
    if command == "无参函数":
        insertion, offset = empty_call_completion(command, 0)
        editor._completer.set_completion_entries([
            (command, command, "函数", "", (command,), True, "函数", insertion, offset),
        ])
    editor.setPlainText(command + (" (123)" if existing else ""))
    cursor = editor.textCursor()
    cursor.setPosition(len(command))
    editor.setTextCursor(cursor)
    editor._update_completion(force=True)
    model = editor._completer.completionModel()
    candidate = next(model.index(row, 0) for row in range(model.rowCount())
                     if str(model.index(row, 0).data()).lstrip(".") == command)
    editor._completer.popup().setCurrentIndex(candidate)
    qtbot.keyClick(editor, key)
    QApplication.processEvents()
    text = editor.textCursor().block().text()
    assert text.count("(") == text.count(")") == 1
    assert editor.textCursor().positionInBlock() == text.index("(") + 1
    if existing:
        assert "123" in text
    editor.stop_deferred_updates()


@pytest.mark.parametrize("command,tail", [
    ("如果", "如果结束"), ("如果真", "如果真结束"), ("判断", "判断结束"),
    ("计次循环首", "计次循环尾"),
])
@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Tab, Qt.Key.Key_Space])
@pytest.mark.parametrize("existing", [False, True])
def test_accept_flow_candidate_builds_one_pair(qtbot, command, tail, key, existing):
    editor = TableCodeEditor(embedded=True)
    editor.delegate_history = False
    qtbot.addWidget(editor)
    editor.resize(800, 500)
    editor.show()
    editor.setFocus()
    if existing:
        editor.setPlainText(command + " ()")
        cursor = QTextCursor(editor.document().firstBlock())
        cursor.setPosition(len(editor.document().firstBlock().text().split(" (")[0]))
        editor.setTextCursor(cursor)
    else:
        event = QInputMethodEvent()
        event.setCommitString(command)
        QApplication.sendEvent(editor, event)
    before = editor.to_source_text()
    editor._update_completion(force=True)
    model = editor._completer.completionModel()
    index = next(model.index(row, 0) for row in range(model.rowCount())
                 if model.index(row, 0).data(Qt.ItemDataRole.DisplayRole) == command)
    editor._completer.popup().setCurrentIndex(index)
    assert editor._completer.popup().isVisible()
    qtbot.keyClick(editor, key)
    QApplication.processEvents()
    source = editor.to_source_text()
    assert source.count(tail) == 1
    assert len(editor._flow_layout.fold_ranges) == 1
    assert build_flow_ast([Statement(text=line) for line in source.splitlines()]).valid
    assert editor.textCursor().blockNumber() == 0
    assert editor.textCursor().positionInBlock() == editor.textCursor().block().text().index("(") + 1
    assert not editor._completer.popup().isVisible()
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == source
    editor.stop_deferred_updates()


@pytest.mark.parametrize("command,tail", [("如果真", "如果真结束"), ("判断开始", "判断结束")])
def test_candidate_does_not_duplicate_existing_pair(qtbot, command, tail):
    editor = TableCodeEditor()
    qtbot.addWidget(editor)
    editor.setPlainText(command + " (a)\n    A()\n" + tail + "\nZ()")
    before = editor.to_source_text()
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.setPosition(len(editor.document().firstBlock().text().split(" (")[0]))
    editor.setTextCursor(cursor)
    editor._insert_completion(command)
    assert editor.to_source_text() == before
    assert editor.textCursor().blockNumber() == 0
    editor.stop_deferred_updates()


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("accept", ["click", "enter", "tab"])
def test_judge_candidate_inserts_default_source_skeleton(qtbot, embedded, accept):
    editor = TableCodeEditor(embedded=embedded)
    qtbot.addWidget(editor)
    editor.resize(800, 500)
    editor.show()
    editor.setFocus()
    event = QInputMethodEvent()
    event.setCommitString("判断")
    QApplication.sendEvent(editor, event)
    editor._update_completion(force=True)
    model = editor._completer.completionModel()
    index = next(model.index(row, 0) for row in range(model.rowCount())
                 if str(model.index(row, 0).data(Qt.ItemDataRole.DisplayRole)).lstrip(".") == "判断")
    popup = editor._completer.popup()
    popup.setCurrentIndex(index)
    if accept == "click":
        qtbot.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualRect(index).center())
    else:
        qtbot.keyClick(editor, Qt.Key.Key_Return if accept == "enter" else Qt.Key.Key_Tab)
    QApplication.processEvents()
    source = editor.to_source_text()
    assert [line for line in source.splitlines() if line.strip()] == [
        ".判断开始 ()", ".默认", ".判断结束",
    ]
    assert editor.textCursor().blockNumber() == 0
    assert editor.textCursor().positionInBlock() == editor.textCursor().block().text().index("(") + 1
    editor.stop_deferred_updates()


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("candidate", ["判断", "判断开始"])
@pytest.mark.parametrize("prefix", ["判", "判断"])
def test_judge_in_condition_body_creates_nested_chain(qtbot, embedded, candidate, prefix):
    editor = TableCodeEditor(embedded=embedded)
    qtbot.addWidget(editor)
    editor.setPlainText(f".判断开始 (a)\n    {prefix}\n.默认\n    D()\n.判断结束")
    cursor = QTextCursor(editor.document().findBlockByNumber(1))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    before = editor.to_source_text()
    editor.delegate_history = False
    editor._insert_completion(candidate)
    source = editor.to_source_text()
    assert source.count("判断开始") == source.count("判断结束") == 2
    assert "\n    .判断开始 ()\n" in source
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    assert not flow.nodes[0].branches
    assert len(flow.nodes[0].body) == 1
    assert flow.nodes[0].body[0].has_default
    if embedded:
        for row in editor._flow_layout.rows:
            if row.command_key in {"judge_default", "judge_finish"}:
                number = editor._flow_layout.rows.index(row)
                assert not editor.document().findBlockByNumber(number).isVisible()
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == source
    editor.stop_deferred_updates()


@pytest.mark.parametrize("context", ["nested_if", "outside"])
def test_judge_candidate_does_not_attach_to_unrelated_or_finished_branch(qtbot, context):
    editor = TableCodeEditor()
    qtbot.addWidget(editor)
    lines = {
        "nested_if": [".判断开始 (a)", "    .如果真 (b)", "        判", "    .如果真结束", ".判断结束"],
        "outside": [".判断开始 (a)", "    A()", ".判断结束", "判"],
    }[context]
    editor.setPlainText("\n".join(lines))
    number = next(i for i, line in enumerate(lines) if line.strip() == "判")
    cursor = QTextCursor(editor.document().findBlockByNumber(number))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor._insert_completion("判断")
    source = editor.to_source_text()
    assert source.count("判断开始") == source.count("判断结束") == 2
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    editor.stop_deferred_updates()


@pytest.mark.parametrize("embedded", [True, False])
@pytest.mark.parametrize("candidate", ["判断", "如果", "如果真"])
def test_judge_in_default_becomes_branch_before_default(qtbot, embedded, candidate):
    editor = TableCodeEditor(embedded=embedded)
    editor.delegate_history = False
    qtbot.addWidget(editor)
    editor.setPlainText(f".判断开始 (a)\n    A()\n.默认\n    KEEP()\n    {candidate}\n    AFTER()\n.判断结束")
    before = editor.to_source_text()
    cursor = QTextCursor(editor.document().findBlockByNumber(4))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor._insert_completion(candidate)
    source = editor.to_source_text()
    assert source.count("判断开始") == source.count("判断结束") == source.count("默认") == 1
    assert source.index(".判断 ()") < source.index(".默认") < source.index("KEEP()") < source.index("AFTER()")
    assert "判断" in editor.textCursor().block().text()
    assert editor.textCursor().positionInBlock() == editor.textCursor().block().text().index("(") + 1
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    assert len(flow.nodes[0].branches) == 1
    if embedded:
        assert editor.document().firstBlock().text() == "判断 (a)"
        assert "判断开始" not in editor.toPlainText()
        for number, row in enumerate(editor._flow_layout.rows):
            if row.command_key in {"judge_default", "judge_finish"}:
                assert not editor.document().findBlockByNumber(number).isVisible()
    after = editor.to_source_text()
    editor.undo()
    assert editor.to_source_text() == before
    editor.redo()
    assert editor.to_source_text() == after
    editor.stop_deferred_updates()


def test_repeated_judge_default_completion_keeps_source_indent(qtbot):
    editor = TableCodeEditor()
    editor.delegate_history = False
    qtbot.addWidget(editor)
    editor._insert_completion("判断")
    for _ in range(3):
        default = next(i for i, row in enumerate(editor._flow_layout.rows)
                       if row.command_key == "judge_default")
        cursor = QTextCursor(editor.document().findBlockByNumber(default + 1))
        editor.setTextCursor(cursor)
        event = QInputMethodEvent()
        event.setCommitString("判断")
        QApplication.sendEvent(editor, event)
        editor._insert_completion("判断")
        source = editor.to_source_text()
        assert all(line == line.lstrip() for line in source.splitlines() if line.strip().startswith(".")), source
        assert source.count("判断开始") == source.count("判断结束") == source.count("默认") == 1
    assert sum(row.command_key == "switch" for row in editor._flow_layout.rows) == 3
    editor.stop_deferred_updates()


@pytest.mark.parametrize("in_default", [False, True])
def test_nested_judge_candidate_uses_nearest_branch_context(qtbot, in_default):
    """外层默认不能把内层普通正文误判为追加 else if 的位置。"""
    editor = TableCodeEditor()
    qtbot.addWidget(editor)
    lines = [".判断开始 (outer)", "    A()", ".默认", "    .判断开始 (inner)",
             "        I()", "    .默认", "        D()", "    .判断结束", ".判断结束"]
    number = 6 if in_default else 4
    lines[number] = "        判"
    editor.setPlainText("\n".join(lines))
    cursor = QTextCursor(editor.document().findBlockByNumber(number))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor._insert_completion("判断")
    flow = build_flow_ast([Statement(text=line) for line in editor.to_source_text().splitlines()])
    assert flow.valid, flow.diagnostics
    outer = flow.nodes[0]
    inner = outer.else_body[0]
    assert not outer.branches
    if in_default:
        assert len(inner.branches) == 1
        assert len(editor._flow_layout.fold_ranges) == 2
    else:
        assert not inner.branches
        assert inner.body[0].has_default
        assert len(editor._flow_layout.fold_ranges) == 3
    editor.stop_deferred_updates()


@pytest.mark.parametrize("candidate,tail", [("如果", "如果结束"), ("如果真", "如果真结束"), ("判断", "判断结束")])
@pytest.mark.parametrize("inner", [False, True])
def test_conditional_candidates_in_regular_body_remain_nested(qtbot, candidate, tail, inner):
    """外层默认中的内层普通正文，三种 if 候选仍须创建嵌套。"""
    editor = TableCodeEditor()
    qtbot.addWidget(editor)
    lines = [".判断开始 (a)", "    占位", ".默认", "    D()", ".判断结束"]
    number = 1
    if inner:
        lines = [".判断开始 (outer)", "    A()", ".默认"] + ["    " + line for line in lines] + [".判断结束"]
        number += 3
    editor.setPlainText("\n".join(lines))
    cursor = QTextCursor(editor.document().findBlockByNumber(number))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor._insert_completion(candidate)
    source = editor.to_source_text()
    assert tail in source
    assert len(editor._flow_layout.fold_ranges) == (3 if inner else 2)
    flow = build_flow_ast([Statement(text=line) for line in source.splitlines()])
    assert flow.valid, flow.diagnostics
    owner = flow.nodes[0].else_body[0] if inner else flow.nodes[0]
    assert not owner.branches
    assert len(owner.body) == 1
    editor.stop_deferred_updates()
