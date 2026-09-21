import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFocusEvent, QInputMethodEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import ui.code_editor as editor_module
from model.ast import Statement
from model.editor_settings import EditorSettings
from modules.code_formatter import (
    FormatOptions,
    format_code,
    normalize_line_indent,
    trim_nonblank_line_ends,
)
from ui.code_editor import CodeEditor
from ui.table_code_editor import TableCodeEditor


def test_formatter_removes_leading_whitespace_from_command_lines():
    source = "    如果（）  \n        信息框（“提示”）\n    如果结束（）\n    普通变量 = 1\n"

    assert format_code(source) == '如果 ()\n信息框 ("提示")\n如果结束 ()\n    普通变量 = 1\n'


def test_formatter_preserves_blank_lines_and_comment_indentation():
    source = "\n  // 注释  \n\t\n    打印输出（1）  \n\n"

    assert format_code(source) == "\n  // 注释\n\n打印输出 (1)\n\n"


def test_formatter_does_not_touch_cpp_embed_content():
    source = "  #嵌入C开始  \n    if (ready) {  \n        call();  \n    }  \n  #嵌入C结束  \n    信息框（）  \n"

    assert format_code(source) == "#嵌入C开始\n    if (ready) {\n        call();\n    }\n#嵌入C结束\n信息框 ()\n"


def test_formatter_can_disable_command_indent_stripping():
    source = "    信息框（）  \n"

    assert format_code(source, FormatOptions(strip_command_leading_whitespace=False)) == "    信息框 ()\n"


def test_formatter_adds_call_comma_and_operator_spacing():
    source = '函数(参数1， 参数2，  参数3,)\n判断(a=1)\n变量1=“”\n外层(内层(1,2),3)+4'

    assert format_code(source) == (
        '函数 (参数1, 参数2, 参数3,)\n'
        '判断 (a = 1)\n'
        '变量1 = ""\n'
        '外层 (内层 (1, 2), 3) + 4'
    )


def test_formatter_preserves_strings_comments_and_unary_operators():
    source = '结果=-1\n乘积=a*-2\n!条件\n输出("a,b=c") // 注释（a，b＝c）'

    assert format_code(source) == (
        '结果 = -1\n乘积 = a * -2\n!条件\n'
        '输出 ("a,b=c") // 注释（a，b＝c）'
    )


def test_normalize_line_indent_removes_extra_leading_whitespace():
    assert normalize_line_indent("\t    普通代码（）  ", 4) == "    普通代码（）  "
    assert normalize_line_indent("    普通代码（）", 0) == "普通代码（）"
    assert normalize_line_indent("\t  ", 4) == "    "


def test_trim_nonblank_line_ends_preserves_only_blank_line_indent():
    source = "如果（）  \n    正文\t\n    \n\t\n如果结束（） "

    assert trim_nonblank_line_ends(source) == "如果（）\n    正文\n    \n\t\n如果结束（）"


def test_code_editor_load_removes_nonblank_trailing_whitespace(qapp):
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText("如果（）  \n    正文\t\n    \n如果结束（） ")

    assert editor.toPlainText() == "如果（）\n    正文\n    \n如果结束（）"
    editor.close()


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def test_code_editor_formats_text_as_one_undoable_edit(qapp):
    editor = CodeEditor()
    editor.setPlainText("    信息框（）\n")
    assert editor.format_code()
    assert editor.toPlainText() == "信息框 ()\n"
    editor.undo()
    assert editor.toPlainText() == "    信息框（）\n"
    editor.close()


def test_table_body_formatter_keeps_logical_indent_out_of_document():
    editor = TableCodeEditor()
    editor.setPlainText("    信息框（）\n")
    # 表格文档只保存可见文本，源码缩进由逐行逻辑状态维护。
    assert editor.toPlainText() == "信息框（）\n"
    assert editor.to_source_text() == "    信息框（）\n"
    assert editor.format_code()
    assert editor.toPlainText() == "信息框 ()\n"
    assert editor.to_source_text() == "信息框 ()\n"
    editor.close()


@pytest.fixture(params=[CodeEditor, TableCodeEditor])
def line_editor(qapp, request):
    editor = request.param()
    # 表格正文默认把快捷键委托页面，独立控件测试补齐页面的历史转发。
    editor.history_requested.connect(lambda redo: editor.redo() if redo else editor.undo())
    editor.apply_editor_settings(EditorSettings(auto_completion=False))
    editor.resize(500, 240)
    yield editor
    editor.stop_deferred_updates()
    editor.close()
    editor.deleteLater()
    qapp.processEvents()


def _move_to_line(editor, number, *, end=False):
    cursor = QTextCursor(editor.document().findBlockByNumber(number))
    if end:
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)


def test_changed_line_formats_after_keyboard_navigation(line_editor, qapp):
    line_editor.setPlainText('结果=调用(1,2)\n未修改=调用(3,4)')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+1')
    assert line_editor.document().firstBlock().text() == '结果=调用(1,2)+1'

    QTest.keyClick(line_editor, Qt.Key.Key_Down)
    qapp.processEvents()

    assert line_editor.toPlainText() == '结果 = 调用 (1, 2) + 1\n未修改=调用(3,4)'
    assert line_editor.textCursor().blockNumber() == 1


def test_unchanged_or_reverted_line_is_not_formatted(line_editor, qapp):
    line_editor.setPlainText('结果=调用(1,2)\n下一行=2')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '9')
    QTest.keyClick(line_editor, Qt.Key.Key_Backspace)
    _move_to_line(line_editor, 1)
    qapp.processEvents()
    _move_to_line(line_editor, 0)
    qapp.processEvents()
    line_editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))

    assert line_editor.toPlainText() == '结果=调用(1,2)\n下一行=2'


def test_changed_line_formats_on_focus_loss_with_undo_redo(line_editor, qapp):
    line_editor.setPlainText('结果=1\n其他=2')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    line_editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))

    assert line_editor.toPlainText() == '结果 = 1 + 2\n其他=2'
    QTest.keyClick(line_editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert line_editor.toPlainText() == '结果=1+2\n其他=2'
    _move_to_line(line_editor, 1)
    qapp.processEvents()
    assert line_editor.toPlainText() == '结果=1+2\n其他=2'
    line_editor.redo()
    assert line_editor.toPlainText() == '结果 = 1 + 2\n其他=2'


def test_enter_formats_previous_line_without_moving_new_cursor(line_editor, qapp):
    line_editor.setPlainText('结果=1')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    QTest.keyClick(line_editor, Qt.Key.Key_Return)
    qapp.processEvents()

    assert line_editor.toPlainText() == '结果 = 1 + 2\n'
    assert line_editor.textCursor().blockNumber() == 1
    assert line_editor.textCursor().positionInBlock() == 0


def test_changed_line_formats_after_mouse_navigation(line_editor, qapp):
    line_editor.setPlainText('结果=1\n其他=2')
    line_editor.show()
    line_editor.setFocus()
    qapp.processEvents()
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    target = QTextCursor(line_editor.document().findBlockByNumber(1))
    QTest.mouseClick(line_editor.viewport(), Qt.MouseButton.LeftButton, pos=line_editor.cursorRect(target).center())
    qapp.processEvents()

    assert line_editor.toPlainText() == '结果 = 1 + 2\n其他=2'
    assert line_editor.textCursor().blockNumber() == 1


def test_ime_preedit_and_popup_focus_do_not_format_early(line_editor, qapp):
    line_editor.setPlainText('结果=1\n其他=2')
    _move_to_line(line_editor, 0, end=True)
    line_editor.inputMethodEvent(QInputMethodEvent('zhong', []))
    assert line_editor.toPlainText() == '结果=1\n其他=2'
    commit = QInputMethodEvent()
    commit.setCommitString('+中文')
    line_editor.inputMethodEvent(commit)
    line_editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.PopupFocusReason))
    assert line_editor.toPlainText() == '结果=1+中文\n其他=2'
    _move_to_line(line_editor, 1)
    qapp.processEvents()

    assert line_editor.toPlainText() == '结果 = 1 + 中文\n其他=2'


@pytest.mark.parametrize('source,row', [
    ('// a=1\n其他=2', 0),
    ('/* 注释\na=1\n*/\n其他=2', 1),
    ('#嵌入C开始\na=1;\n#嵌入C结束\n其他=2', 1),
])
def test_line_formatting_preserves_comment_and_cpp_content(line_editor, qapp, source, row):
    line_editor.setPlainText(source)
    _move_to_line(line_editor, row, end=True)
    QTest.keyClicks(line_editor, '+2')
    expected = line_editor.toPlainText()
    _move_to_line(line_editor, row + 1)
    qapp.processEvents()

    assert line_editor.toPlainText() == expected


def test_changed_line_preserves_flow_indent_and_literal_contents(line_editor, qapp):
    line_editor.setPlainText('.如果 (条件)\n    输出("😀a,b=c",2) // a=1\n.如果结束 ()')
    _move_to_line(line_editor, 1, end=True)
    QTest.keyClicks(line_editor, '!')
    _move_to_line(line_editor, 0)
    qapp.processEvents()
    source = line_editor.to_source_text() if isinstance(line_editor, TableCodeEditor) else line_editor.toPlainText()

    assert source.split('\n')[1] == '    输出 ("😀a,b=c", 2) // a=1!'


def test_pending_line_formatting_is_cancelled_by_reload(line_editor, qapp):
    line_editor.setPlainText('结果=1\n下一行=2')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    _move_to_line(line_editor, 1)
    line_editor.setPlainText('新文档=3\n第二行=4')
    qapp.processEvents()
    _move_to_line(line_editor, 1)
    qapp.processEvents()

    assert line_editor.toPlainText() == '新文档=3\n第二行=4'
    assert not line_editor.document().isUndoAvailable()


def test_multiline_insertion_keeps_last_line_dirty_until_focus_loss(line_editor, qapp):
    line_editor.setPlainText('')
    line_editor.insertPlainText('第一行=1\n最后一行=2')
    qapp.processEvents()
    assert line_editor.toPlainText() == '第一行 = 1\n最后一行=2'

    line_editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))

    assert line_editor.toPlainText() == '第一行 = 1\n最后一行 = 2'


def test_returning_to_changed_line_before_timer_keeps_editing(line_editor, qapp):
    line_editor.setPlainText('结果=1\n其他=2')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    _move_to_line(line_editor, 1)
    _move_to_line(line_editor, 0)
    qapp.processEvents()
    assert line_editor.document().firstBlock().text() == '结果=1+2'
    _move_to_line(line_editor, 1)
    qapp.processEvents()
    assert line_editor.document().firstBlock().text() == '结果 = 1 + 2'


def test_deleted_pending_line_does_not_format_its_replacement(line_editor, qapp):
    line_editor.setPlainText('结果=1\n其他=2')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    _move_to_line(line_editor, 1)
    cursor = QTextCursor(line_editor.document())
    cursor.select(QTextCursor.SelectionType.Document)
    cursor.removeSelectedText()
    qapp.processEvents()

    assert line_editor.toPlainText() == ''


def test_main_window_can_undo_autoformatted_body(qtbot, monkeypatch):
    """真实页面的历史委托能撤销格式化，草稿也保留格式化后的源码。"""
    from model.project_templates import create_project
    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    program = create_project('console', '离行格式化')
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text='打印输出(1)'), Statement(text='等待输入()')]
    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window, '_confirm_discard_or_save', lambda: True)
    monkeypatch.setattr(window, '_save_on_close', lambda: True)
    window._activate_project_document(ProjectDocument(program))
    window._on_node_selected('subroutine', routine.id)
    page = window.current_page()
    body = page.structured.blocks[routine.id].body
    body.apply_editor_settings(EditorSettings(auto_completion=False))
    _move_to_line(body, 0, end=True)
    QTest.keyClicks(body, '+2')
    body.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
    assert body.pending_source().split('\n')[0] == '打印输出 (1) + 2'

    window.undo_current()
    # 输入阶段已经规范化了调用前空格；撤销只回退本次离行格式化。
    assert body.toPlainText().split('\n')[0] == '打印输出 (1)+2'
    window.redo_current()
    assert body.pending_source().split('\n')[0] == '打印输出 (1) + 2'
    window._close_all_tabs_without_prompt()
    window.document.dirty = False
    window.close()


def test_line_formatting_keeps_selection_and_has_no_full_document_pass(line_editor, qapp, monkeypatch):
    line_editor.setPlainText('结果=1\n选中=调用(1,2)')
    _move_to_line(line_editor, 0, end=True)
    QTest.keyClicks(line_editor, '+2')
    cursor = QTextCursor(line_editor.document().findBlockByNumber(1))
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    line_editor.setTextCursor(cursor)
    original = editor_module.format_code
    calls = []

    def format_one_line(source, options=None):
        calls.append(source)
        assert '\n' not in source
        return original(source, options)

    monkeypatch.setattr(editor_module, 'format_code', format_one_line)
    qapp.processEvents()

    assert calls == ['结果=1+2']
    assert line_editor.textCursor().selectedText() == '选中=调用(1,2)'


@pytest.mark.parametrize('readonly,language', [(True, 'sulang'), (False, 'cpp')])
def test_line_formatting_skips_readonly_and_cpp_editors(qapp, readonly, language):
    editor = CodeEditor(language=language)
    editor.setPlainText('a=1\nb=2')
    _move_to_line(editor, 0, end=True)
    editor.insertPlainText('+2')
    editor.setReadOnly(readonly)
    _move_to_line(editor, 1)
    qapp.processEvents()
    editor.focusOutEvent(QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))

    assert editor.toPlainText() == 'a=1+2\nb=2'
    editor.stop_deferred_updates()
    editor.close()
