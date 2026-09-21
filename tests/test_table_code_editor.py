import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from modules.syntax_registry import SyntaxEntry, SyntaxRegistry
from ui.completion import configure_line_edit_completion
from ui.editor_geometry import FLOW_LANE_OFFSET
from ui.table_code_editor import TableCodeEditor


def _app():
    return QApplication.instance() or QApplication([])


def _close_editor(editor) -> None:
    editor.stop_deferred_updates()
    editor.close()


def test_line_edit_flow_completion_removes_existing_source_dot():
    """表格单元格接受流程候选后统一显示无点命令。"""
    app = _app()
    for draft in (".如", ".如果"):
        editor = QLineEdit()
        completer = configure_line_edit_completion(editor)
        editor.setText(draft)
        editor.setCursorPosition(len(draft))
        completer.setCompletionPrefix("如果")
        index = next(
            completer.proxy_model.index(row, 0)
            for row in range(completer.proxy_model.rowCount())
            if completer.proxy_model.index(row, 0).data(
                Qt.ItemDataRole.DisplayRole
            ) == "如果"
        )

        completer._accept_index(index)
        app.processEvents()

        assert editor.text() == "如果"
        editor.close()


def test_line_edit_hash_completion_only_filters_constants():
    """共享行内补全也必须用井号触发常量，并在确认时保留井号。"""
    app = _app()
    registry = SyntaxRegistry()
    registry.register(SyntaxEntry("换行符", "library_constant", ("CoreConstant004",)))
    registry.register(SyntaxEntry("换行输出", "library_function", ("PrintLine",)))
    editor = QLineEdit()
    editor.show()
    editor.setFocus()
    completer = configure_line_edit_completion(editor, registry)

    QTest.keyClicks(editor, "#CoreConstant004")
    app.processEvents()
    assert completer.proxy_model.rowCount() == 1
    index = completer.proxy_model.index(0, 0)
    assert index.data(Qt.ItemDataRole.DisplayRole) == "换行符"
    assert index.data(Qt.ItemDataRole.UserRole + 1) == "支持库常量"

    completer._accept_index(index)
    app.processEvents()
    assert editor.text() == "#换行符"

    editor.clear()
    QTest.keyClicks(editor, "CoreConstant004")
    app.processEvents()
    assert completer.proxy_model.rowCount() == 0
    editor.close()


@pytest.mark.parametrize("opening, closing", (("(", ")"), ("（", "）")))
def test_line_edit_function_completion_reuses_existing_parentheses(opening, closing):
    """右侧已有参数括号时，行内候选只替换函数名。"""
    app = _app()
    registry = SyntaxRegistry()
    registry.register(SyntaxEntry(
        "信息框",
        "library_function",
        completion_text="信息框 (, , )",
        completion_cursor_offset=-5,
    ))
    editor = QLineEdit()
    editor.show()
    editor.setFocus()
    completer = configure_line_edit_completion(editor, registry)
    editor.setText(f"信息{opening}标题, 0{closing}")
    editor.setCursorPosition(2)
    completer.set_completion_query("信息")
    index = completer.proxy_model.index(0, 0)

    completer._accept_index(index)
    app.processEvents()

    assert editor.text() == f"信息框{opening}标题, 0{closing}"
    assert editor.cursorPosition() == len("信息框")
    editor.close()


@pytest.mark.parametrize("opening, closing", (("(", ")"), ("（", "）")))
def test_code_editor_function_completion_reuses_existing_parentheses(opening, closing):
    """正文候选不能在已有调用括号前重复插入空参数槽。"""
    editor = TableCodeEditor()
    editor.setPlainText(f"信息{opening}标题, 0{closing}")
    cursor = editor.textCursor()
    cursor.setPosition(2)
    editor.setTextCursor(cursor)

    editor._insert_completion("信息框 (, , )", -5, "支持库函数")

    assert editor.toPlainText() == f"信息框{opening}标题, 0{closing}"
    assert editor.textCursor().positionInBlock() == len("信息框")
    _close_editor(editor)


def test_table_code_editor_import_does_not_load_main_window():
    """导入公共控件时不能连带初始化完整主窗口模块。"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; from ui import TableCodeEditor; "
                "assert TableCodeEditor.__name__ == 'TableCodeEditor'; "
                "assert 'ui.main_window' not in sys.modules; "
                "assert 'ui.structured_editor' not in sys.modules; "
                "assert 'ui.subroutine_body_editor' not in sys.modules; "
                "assert 'state.document' not in sys.modules; "
                "assert 'state.structure_editor' not in sys.modules"
            ),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_table_code_editor_can_be_used_without_project_document():
    """通用表格代码框只接收文本，不要求项目或子程序数据模型。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 ()\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束"
    )
    app.processEvents()

    assert editor.table_mode_enabled
    assert editor.visible_block_count() == 4
    assert editor.document().findBlockByNumber(0).isVisible()
    assert not editor.document().findBlockByNumber(2).isVisible()
    assert not editor.document().findBlockByNumber(4).isVisible()
    _close_editor(editor)


def test_table_code_editor_shows_unpaired_structural_commands():
    """失去流程头的分支和尾部直接显示，用户可以看到并删除错误源码。"""
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 (条件)\n"
        "    正文（）\n"
        ".如果结束\n"
        ".如果结束"
    )

    assert not editor.document().findBlockByNumber(2).isVisible()
    assert editor.document().findBlockByNumber(3).isVisible()
    assert editor.source_line_map.editor_to_source(3).edit_policy.value == "editable"
    assert editor.visible_block_count() == 3
    _close_editor(editor)


def test_base_code_editor_does_not_apply_table_structure_policy():
    """基础源码编辑器保留全部源码行，不受表格结构隐藏策略影响。"""
    app = _app()
    from ui.code_editor import CodeEditor

    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText(
        ".如果 ()\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束"
    )
    app.processEvents()

    assert editor.visible_block_count() == 5
    assert all(
        editor.document().findBlockByNumber(row).isVisible()
        for row in range(editor.blockCount())
    )
    assert all(ref.display_mode.value == "normal" for ref in editor.source_line_map.refs)
    _close_editor(editor)


def test_table_code_editor_invalid_head_cleanup_is_model_independent():
    """通用控件自身完成结构校验，不需要子程序数据适配器参与。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 (条件)\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束\n"
        "后续代码（）"
    )
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))
    app.processEvents()

    assert editor.toPlainText().splitlines() == [
        "真分支（）",
        "假分支（）",
        "后续代码（）",
    ]
    _close_editor(editor)


def test_table_code_editor_deleting_entire_flow_head_removes_hidden_pair():
    """删空流程头后立即删除隐藏分支和尾部，不留下孤立的如果结束。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 (条件)\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束\n"
        "后续代码（）"
    )
    editor.show()
    editor.setFocus()
    app.processEvents()
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    for _ in range(len(head.text())):
        QTest.keyClick(editor, Qt.Key.Key_Backspace)
    app.processEvents()

    assert editor.to_source_text().splitlines() == [
        "真分支（）",
        "假分支（）",
        "后续代码（）",
    ]
    assert "如果结束" not in editor.to_source_text()
    _close_editor(editor)


def test_table_code_editor_delete_selected_flow_head_removes_hidden_pair():
    """整行选中流程头按 Delete 时，配对结构行也要同步删除。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 (条件)\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束\n"
        "后续代码（）"
    )
    editor.show()
    editor.setFocus()
    app.processEvents()
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.setPosition(head.position() + len(head.text()))
    cursor.setPosition(head.position(), QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Delete)
    app.processEvents()

    assert editor.to_source_text().splitlines() == [
        "真分支（）",
        "假分支（）",
        "后续代码（）",
    ]
    _close_editor(editor)


def test_table_code_editor_blank_flow_line_backspace_is_model_independent():
    """块内纯缩进空行的退格规则由通用表格代码框直接提供。"""
    editor = TableCodeEditor()
    editor.setPlainText(".如果 ()\n    内容\n    \n.如果结束")
    blank = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(blank)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)

    assert editor.toPlainText() == "如果 ()\n内容\n如果结束\n"
    assert editor.to_source_text() == ".如果 ()\n    内容\n.如果结束"
    assert editor.textCursor().blockNumber() == 1
    _close_editor(editor)


def test_table_code_editor_stores_indent_as_line_state():
    """嵌入表格正文不保存缩进字符，导出源码时再按行状态恢复。"""
    editor = TableCodeEditor()
    source = (
        ".如果 ()\n"
        "    真分支（）\n"
        "    .如果 ()\n"
        "        内层代码（）\n"
        "    .如果结束\n"
        ".如果结束"
    )
    editor.setPlainText(source)

    assert editor.toPlainText().splitlines() == [
        "如果 ()",
        "真分支（）",
        "如果 ()",
        "内层代码（）",
        "如果结束",
        "如果结束",
    ]
    assert editor.to_source_text() == source
    assert editor.textCursor().block().text().startswith("如果")
    _close_editor(editor)


def test_table_code_editor_load_does_not_leave_indent_only_undo_record():
    """载入基线时写入行状态不能污染用户撤销历史。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n    内容\n.如果结束"

    editor.setPlainText(source)

    assert not editor.document().isUndoAvailable()
    assert not editor.document().isModified()
    assert editor.to_source_text() == source
    _close_editor(editor)


def test_table_code_editor_visual_indent_uses_flow_slots_without_space_text():
    """外层正文与如果命令同列，嵌套层级只占一个流程槽。"""
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 ()\n"
        "    外层正文\n"
        "    .如果 ()\n"
        "        内层正文\n"
        "    .如果结束\n"
        ".如果结束"
    )

    def visual_left(row_number: int) -> int:
        block = editor.document().findBlockByNumber(row_number)
        row = editor._flow_layout.rows[row_number]
        return editor.cursorRect(QTextCursor(block)).left() - round(
            editor._aligned_body_shift(block, row)
        )

    outer = visual_left(0)
    assert visual_left(1) == outer
    assert visual_left(2) == outer + FLOW_LANE_OFFSET
    assert visual_left(3) == outer + FLOW_LANE_OFFSET
    assert visual_left(4) == outer + FLOW_LANE_OFFSET
    assert visual_left(5) == outer
    assert all(not line.startswith((" ", "\t")) for line in editor.toPlainText().splitlines())
    _close_editor(editor)


def test_table_code_editor_enter_creates_logically_indented_line_without_spaces():
    """回车生成的块内行在编辑文档中为空，源码投影仍保留四列缩进。"""
    editor = TableCodeEditor()
    editor.setPlainText(".如果 ()")
    cursor = editor.textCursor()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText() == "如果 ()\n"
    assert editor.to_source_text() == ".如果 ()\n    "
    assert editor.textCursor().positionInBlock() == 0
    _close_editor(editor)


def test_table_code_editor_enter_on_flow_head_reuses_existing_body_line():
    """流程头已有正文时，回车只进入正文，不重复生成空行。"""
    editor = TableCodeEditor()
    source = (
        ".如果 ()\n"
        "    正文（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束"
    )
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText().splitlines() == [
        "如果 ()", "正文（）", "否则", "假分支（）", "如果结束",
    ]
    assert editor.to_source_text() == source
    assert editor.textCursor().blockNumber() == 1
    assert editor.textCursor().positionInBlock() == 0
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_enter_inside_complete_flow_head_confirms_command():
    """完整命令头的参数中按回车也应进入正文，不能拆坏流程结构。"""
    editor = TableCodeEditor()
    source = ".如果 (条件)\n    正文（）\n.如果结束"
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.setPosition(head.position() + len(".如果（条"))
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.to_source_text() == source
    assert editor.textCursor().blockNumber() == 1
    assert editor.textCursor().positionInBlock() == 0
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_enter_at_flow_head_start_inserts_line_before():
    """完整命令头最左侧回车应在其上方插入空行，不能直接跳入正文。"""
    editor = TableCodeEditor()
    source = (
        ".如果 (条件)\n"
        "    正文（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束"
    )
    editor.setPlainText(source)
    editor.setTextCursor(QTextCursor(editor.document().firstBlock()))

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText().splitlines() == [
        "", "如果 (条件)", "正文（）", "否则", "假分支（）", "如果结束",
    ]
    assert editor.to_source_text() == "\n" + source
    assert editor.textCursor().blockNumber() == 1
    assert editor.textCursor().positionInBlock() == 0
    assert editor.document().findBlockByNumber(3).isVisible() is False
    assert editor.document().findBlockByNumber(5).isVisible() is False

    editor.undo()
    assert editor.to_source_text() == source
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_enter_at_nested_flow_head_start_preserves_indent():
    """嵌套命令头最左侧分行后，空行和原命令头都保留所在流程层级。"""
    editor = TableCodeEditor()
    source = (
        ".如果 (外层)\n"
        "    外层正文（）\n"
        "    .如果 (内层)\n"
        "        内层正文（）\n"
        "    .如果结束\n"
        ".如果结束"
    )
    editor.setPlainText(source)
    nested_head = editor.document().findBlockByNumber(2)
    editor.setTextCursor(QTextCursor(nested_head))

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText().splitlines()[2:4] == ["", "如果 (内层)"]
    assert editor.to_source_text().splitlines()[2:4] == [
        "    ",
        "    .如果 (内层)",
    ]
    assert editor.textCursor().blockNumber() == 3
    assert editor.textCursor().positionInBlock() == 0
    assert editor._logical_indent(editor.document().findBlockByNumber(2)) == 4
    assert editor._logical_indent(editor.document().findBlockByNumber(3)) == 4

    editor.undo()
    assert editor.to_source_text() == source
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_enter_on_flow_head_reuses_completion_blank_line():
    """补全骨架已有空正文时，回车定位该行且不增加第二条空行。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n    \n.否则\n    \n.如果结束"
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText().splitlines() == [
        "如果 ()", "", "否则", "", "如果结束",
    ]
    assert editor.to_source_text() == source
    assert editor.textCursor().blockNumber() == 1
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_empty_else_branch_can_expand_with_return():
    """空的否则分支按回车时继续增加分支正文，不能自动退出流程。"""
    _app()
    editor = TableCodeEditor()
    source = ".如果 ()\n    \n.否则\n    \n.如果结束"
    editor.setPlainText(source)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(3)))

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.to_source_text() == (
        ".如果 ()\n    \n.否则\n    \n    \n.如果结束"
    )
    assert editor.textCursor().blockNumber() == 4
    assert editor._logical_indent(editor.textCursor().block()) == 4
    assert not editor.document().findBlockByNumber(5).isVisible()
    _close_editor(editor)


def test_table_code_editor_empty_true_branch_keeps_enter_inside_true_body():
    """空真分支按回车继续增加真分支正文，不能直接穿过否则分支。"""
    _app()
    editor = TableCodeEditor()
    source = ".如果 ()\n    \n.否则\n    \n.如果结束"
    editor.setPlainText(source)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(1)))

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.to_source_text() == (
        ".如果 ()\n    \n    \n.否则\n    \n.如果结束"
    )
    assert editor.textCursor().blockNumber() == 2
    assert editor._logical_indent(editor.textCursor().block()) == 4
    assert editor.document().findBlockByNumber(3).text() == "否则"
    _close_editor(editor)


def test_table_code_editor_terminal_flow_keeps_protected_exit_line():
    """末尾流程后始终保留一条不写入源码且不能删除的外层输入行。"""
    _app()
    editor = TableCodeEditor()
    source = ".如果 ()\n    真分支（）\n.如果结束"
    editor.setPlainText(source)

    exit_block = editor.document().lastBlock()
    assert exit_block.blockNumber() == 3
    assert exit_block.isVisible()
    assert editor._is_terminal_exit_block(exit_block)
    assert editor._logical_indent(exit_block) == 0
    assert editor.to_source_text() == source

    editor.setTextCursor(QTextCursor(exit_block))
    for key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
        QTest.keyClick(editor, key)
        assert editor.document().lastBlock() == exit_block
        assert editor.to_source_text() == source

    editor.insertPlainText("后续代码（）")

    assert editor.to_source_text() == source + "\n后续代码()"
    assert editor.textCursor().block().text() == "后续代码()"
    next_exit = editor.document().lastBlock()
    assert next_exit.blockNumber() == 4
    assert next_exit.text() == ""
    assert editor._is_terminal_exit_block(next_exit)
    _close_editor(editor)


def test_table_code_editor_terminal_exit_return_keeps_next_protected_line():
    """末尾占位行按回车后保留真实空行，并继续补一条受保护空行。"""
    _app()
    editor = TableCodeEditor()
    source = ".如果 ()\n    真分支（）\n.如果结束"
    editor.setPlainText(source)
    editor.setTextCursor(QTextCursor(editor.document().lastBlock()))

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.to_source_text() == source + "\n"
    assert editor.textCursor().blockNumber() == 4
    assert editor.document().findBlockByNumber(3).text() == ""
    assert not editor._is_terminal_exit_block(
        editor.document().findBlockByNumber(3)
    )
    assert editor._is_terminal_exit_block(editor.document().lastBlock())
    _close_editor(editor)


def test_table_code_editor_can_move_from_last_branch_to_terminal_exit_line():
    """方向键可从最后分支进入末尾外层占位行继续输入。"""
    _app()
    editor = TableCodeEditor()
    source = ".如果 ()\n    \n.否则\n    \n.如果结束"
    editor.setPlainText(source)
    editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(3)))

    QTest.keyClick(editor, Qt.Key.Key_Down)

    assert editor.textCursor().block() == editor.document().lastBlock()
    assert editor._is_terminal_exit_block(editor.textCursor().block())
    assert editor.display_line_number(5) == editor.display_line_number(3) + 1
    _close_editor(editor)


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
@pytest.mark.parametrize("reverse", [False, True])
def test_table_code_editor_delete_selected_visible_flow_block_includes_hidden_tail(
    key, reverse
):
    """选中可见流程块删除时同步删除零高度的否则和如果结束。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 ()\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束\n"
        "后续代码（）"
    )
    head = editor.document().findBlockByNumber(0)
    last_visible_body = editor.document().findBlockByNumber(3)
    cursor = QTextCursor(head)
    body_end = last_visible_body.position() + len(last_visible_body.text())
    cursor.setPosition(body_end if reverse else head.position())
    cursor.setPosition(
        head.position() if reverse else body_end,
        QTextCursor.MoveMode.KeepAnchor,
    )
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, key)
    app.processEvents()

    assert editor.to_source_text() == "后续代码（）"
    assert "否则" not in editor.to_source_text()
    assert "如果结束" not in editor.to_source_text()
    _close_editor(editor)


@pytest.mark.parametrize("key", [Qt.Key.Key_Delete, Qt.Key.Key_Backspace])
def test_table_code_editor_delete_terminal_flow_keeps_only_exit_line(key):
    """删除位于正文末尾的完整流程后只保留受保护输入行。"""
    _app()
    editor = TableCodeEditor()
    editor.setPlainText(
        ".如果 ()\n"
        "    真分支（）\n"
        ".否则\n"
        "    假分支（）\n"
        ".如果结束"
    )
    head = editor.document().firstBlock()
    last_body = editor.document().findBlockByNumber(3)
    cursor = QTextCursor(head)
    cursor.setPosition(head.position())
    cursor.setPosition(
        last_body.position() + len(last_body.text()),
        QTextCursor.MoveMode.KeepAnchor,
    )
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, key)

    assert editor.blockCount() == 1
    assert editor.toPlainText() == ""
    assert editor.to_source_text() == ""
    assert editor._is_terminal_exit_block(editor.document().lastBlock())
    _close_editor(editor)


def test_table_code_editor_enter_on_empty_flow_block_creates_one_body_line():
    """流程头紧接尾部时，回车只补一条使用行状态缩进的正文。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n.如果结束"
    editor.setPlainText(source)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert editor.toPlainText() == "如果 ()\n\n如果结束\n"
    assert editor.to_source_text() == ".如果 ()\n    \n.如果结束"
    assert editor.textCursor().blockNumber() == 1
    editor.undo()
    assert editor.to_source_text() == source
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_enter_does_not_confirm_incomplete_flow_head():
    """缺少完整参数括号的流程头仍走离行校验，不能被回车直接确认。"""
    app = _app()
    editor = TableCodeEditor()
    editor.setPlainText(".如果\n    正文（）\n.如果结束")
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)
    app.processEvents()

    assert editor.toPlainText().splitlines() == ["", "正文（）"]
    assert editor.to_source_text().splitlines() == ["", "正文（）"]
    _close_editor(editor)


def test_table_code_editor_enter_on_collapsed_head_expands_and_enters_body():
    """折叠流程头按回车时展开流程，并把光标放到首条正文。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n    正文（）\n.如果结束"
    editor.setPlainText(source)
    assert editor.toggle_flow_fold(0)
    head = editor.document().firstBlock()
    cursor = QTextCursor(head)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Return)

    assert not editor._collapsed_flow_starts
    assert editor.document().findBlockByNumber(1).isVisible()
    assert editor.textCursor().blockNumber() == 1
    assert editor.to_source_text() == source
    _close_editor(editor)


def test_table_code_editor_tab_at_line_start_only_changes_logical_indent():
    """行首 Tab 只增加行状态，编辑文档始终没有前导空格。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n    内容\n.如果结束"
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(1)
    editor.setTextCursor(QTextCursor(block))

    QTest.keyClick(editor, Qt.Key.Key_Tab)

    assert editor.toPlainText().splitlines()[1] == "内容"
    assert editor.to_source_text().splitlines()[1] == "        内容"
    editor.undo()
    assert editor.toPlainText().splitlines()[1] == "内容"
    assert editor.to_source_text() == source
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_paste_indent_is_one_undoable_line_state_edit():
    """多行粘贴的正文与逻辑缩进必须由一次撤销完整恢复。"""
    editor = TableCodeEditor()
    source = ".如果 ()\n    原行\n.如果结束"
    editor.setPlainText(source)
    block = editor.document().findBlockByNumber(1)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    mime = QMimeData()
    mime.setText("\n    第一行\n        第二行")

    editor.insertFromMimeData(mime)

    assert editor.toPlainText().splitlines() == [
        "如果 ()", "原行", "第一行", "第二行", "如果结束",
    ]
    assert editor.to_source_text().splitlines() == [
        ".如果 ()", "    原行", "    第一行", "        第二行", ".如果结束",
    ]
    editor.undo()
    assert editor.toPlainText().splitlines() == [
        "如果 ()", "原行", "如果结束",
    ]
    assert editor.to_source_text() == source
    assert not editor.document().isUndoAvailable()
    _close_editor(editor)


def test_table_code_editor_exposes_standard_text_and_edit_signals():
    """调用方可通过标准文本接口和草稿信号自行接入任意数据源。"""
    app = _app()
    editor = TableCodeEditor()
    changes = []
    editor.draft_changed.connect(lambda: changes.append(editor.toPlainText()))
    editor.setPlainText("普通代码（）")
    cursor = QTextCursor(editor.document().firstBlock())
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)

    QTest.keyClick(editor, Qt.Key.Key_Backspace)
    app.processEvents()

    assert editor.toPlainText() == "普通代码（"
    assert changes and changes[-1] == "普通代码（"
    editor.stop_deferred_updates()
    editor.close()


def test_table_code_editor_completion_projects_loop_pair_to_dotted_source():
    """循环英文别名在表格显示无点，源码投影使用标准点命令。"""
    editor = TableCodeEditor()
    editor.setPlainText("while")
    editor.moveCursor(QTextCursor.MoveOperation.End)

    editor._insert_completion("while")

    assert editor.toPlainText().splitlines() == [
        "判断循环首 ()", "", "判断循环尾 ()",
    ]
    assert editor.to_source_text().splitlines() == [
        ".判断循环首 ()", "    ", ".判断循环尾 ()",
    ]
    _close_editor(editor)


def test_table_code_editor_completion_does_not_duplicate_typed_dot():
    """先输入点号再接受表格流程候选时，显示文本会移除前导点。"""
    editor = TableCodeEditor()
    editor.setPlainText(".如果")
    editor.moveCursor(QTextCursor.MoveOperation.End)

    editor._insert_completion(".如果")

    assert editor.toPlainText().splitlines() == [
        "如果 ()", "", "否则", "", "如果结束",
    ]
    assert ".." not in editor.to_source_text()
    _close_editor(editor)
