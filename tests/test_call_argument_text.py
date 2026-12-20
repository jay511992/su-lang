"""右侧参数的纯文本显示、源码回写与连续输入回归。"""

from dataclasses import replace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMenu

from model.ast import Statement
from modules.source_syntax import SourceSyntaxValidator
from state.document import ProjectDocument
from ui.call_argument_text import quote_text_content, text_literal_content
from ui.call_property_editor import CallPropertyEditor, CallPropertyTarget
from ui.code_editor import CodeEditor
from ui.inline_parameters import ParameterField, call_expression_at
from ui.main_window import MainWindow


@pytest.mark.parametrize(("source", "content"), [
    ('"内容"', "内容"),
    ('""', ""),
    ('  "  内容  "  ', "  内容  "),
    ('“中文内容”', "中文内容"),
    (r'"含\"引号\"、\n和\\路径"', r'含\"引号\"、\n和\\路径'),
    ('"甲" + "乙"', None),
    ('“甲” + “乙”', None),
    ('"甲" "乙"', None),
    ('"未完成', None),
    ('"末尾\\"', None),
    ('文本变量', None),
    ('取文本 (123)', None),
])
def test_only_single_complete_literal_loses_delimiters(source, content):
    assert text_literal_content(source) == content


@pytest.mark.parametrize(("value", "expected"), [
    ('  内容  ', '"  内容  "'),
    ('', '""'),
    ('含"引号"', r'"含\"引号\""'),
    (r'已有\"转义\"', r'"已有\"转义\""'),
    ('末尾\\', '"末尾\\\\"'),
    ('第一行\n第二行\t', r'"第一行\n第二行\t"'),
    ('文本，(内容),😀', '"文本，(内容),😀"'),
])
def test_text_writeback_keeps_valid_literal_and_escapes(value, expected):
    assert quote_text_content(value) == expected
    call = f"测试函数 ({expected})"
    assert call_expression_at(call, 1).arguments == (expected,)
    assert SourceSyntaxValidator().analyze(call).issue is None


@pytest.fixture
def argument_panel(qtbot):
    source = CodeEditor()
    panel = CallPropertyEditor()
    qtbot.addWidget(source)
    qtbot.addWidget(panel)
    panel.show()
    values = []

    def reflect(target, index, value):
        values.append(value)
        expression = replace(target.expression, arguments=(value,))
        panel.show_call(replace(target, expression=expression))

    panel.argument_changed.connect(reflect)

    def setup(value, type_name="文本型"):
        source.setPlainText(f"测试函数 ({value})")
        expression = call_expression_at(source.toPlainText(), 1)
        panel.show_call(CallPropertyTarget(
            source, 0, expression, (ParameterField("内容", type_name, "说明"),), "", "", "系统函数",
        ))
        return panel, panel._editors[0], values

    return setup


@pytest.mark.parametrize("type_name", ["文本型", "通用型（all）"])
def test_literal_edits_preserve_empty_spaces_focus_and_escape_drafts(argument_panel, qtbot, type_name):
    panel, editor, values = argument_panel('"旧内容"', type_name)
    assert editor.text() == "旧内容"
    editor.setFocus()
    editor.selectAll()
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert values[-1] == '""'
    for character in '  新😀内容\\n  ':
        editor.insert(character)
    assert editor.text() == '  新😀内容\\n  '
    assert values[-1] == '"  新😀内容\\n  "'
    assert panel._editors[0] is editor
    editor.setSelection(2, 3)
    panel.show_call(panel.target)
    assert editor.selectedText() == "新😀"
    assert editor.selectionStart() == 2


@pytest.mark.parametrize("initial", ['"旧内容"', '文本变量', ''])
@pytest.mark.parametrize("value, expected", [('"新文本"', '新文本'), ('“新文本”', '新文本'), ('""', '')])
def test_entered_quoted_text_is_normalized_on_finish(argument_panel, qtbot, initial, value, expected):
    panel, editor, values = argument_panel(initial)
    editor.setFocus()
    editor.selectAll()
    for character in value:
        editor.insert(character)
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert editor.text() == expected
    assert values[-1] == f'"{expected}"'
    assert panel.target.expression.arguments == (f'"{expected}"',)
    before = len(values)
    editor.editingFinished.emit()
    assert len(values) == before


@pytest.mark.parametrize("value", ['文本变量', '取文本 (123)', '"甲" + "乙"', '“甲” + “乙”'])
def test_existing_expressions_are_not_converted(argument_panel, value):
    _panel, editor, values = argument_panel(value)
    assert editor.text() == value
    editor.editingFinished.emit()
    assert values == []
    editor.setCursorPosition(0)
    editor.insert("(")
    editor.setCursorPosition(len(editor.text()))
    editor.insert(")")
    editor.editingFinished.emit()
    assert values[-1] == f"({value})"


def test_text_mode_has_explicit_expression_and_omission_actions(argument_panel, monkeypatch):
    panel, editor, values = argument_panel('"旧内容"')
    chosen = "按表达式填写"

    def create_menu():
        menu = QMenu(editor)
        menu.exec = lambda _position: next(action for action in menu.actions() if action.text() == chosen)
        return menu

    monkeypatch.setattr(editor, "createStandardContextMenu", create_menu)
    editor.customContextMenuRequested.emit(editor.rect().center())
    editor.selectAll()
    editor.insert("文本变量")
    assert values[-1] == "文本变量"
    assert panel.target.expression.arguments == ("文本变量",)
    chosen = "按文本填写"
    editor.customContextMenuRequested.emit(editor.rect().center())
    assert values[-1] == '"文本变量"'
    chosen = "省略此参数"
    editor.customContextMenuRequested.emit(editor.rect().center())
    assert values[-1] == ""
    assert editor.text() == ""


def test_unedited_literal_with_escaped_quotes_does_not_change_on_focus_loss(argument_panel):
    _panel, editor, values = argument_panel(r'"\"内容\""')
    assert editor.text() == r'\"内容\"'
    editor.setFocus()
    QApplication.processEvents()
    editor.editingFinished.emit()
    assert values == []


@pytest.mark.parametrize("type_name", ["文本型", "文本型（std::string）", "const std::string &"])
def test_empty_text_parameter_accepts_unquoted_text(argument_panel, type_name):
    _panel, editor, values = argument_panel("", type_name)
    for character in "直接填写":
        editor.insert(character)
    editor.editingFinished.emit()
    assert editor.text() == "直接填写"
    assert values[-1] == '"直接填写"'


def test_source_refresh_replaces_text_mode_with_expression(argument_panel):
    panel, editor, _values = argument_panel('"旧文本"')
    source = replace(panel.target.expression, arguments=("文本变量",))
    panel.show_call(replace(panel.target, expression=source))
    editor.setCursorPosition(len(editor.text()))
    editor.insert(" + 后缀")
    assert panel.target.expression.arguments == ("文本变量 + 后缀",)


def test_numeric_parameter_keeps_expression_mode(argument_panel):
    panel, editor, _values = argument_panel("123", "整数型")
    editor.selectAll()
    editor.insert("456")
    editor.editingFinished.emit()
    assert panel.target.expression.arguments == ("456",)


def test_generic_expression_can_be_replaced_with_typed_text(qtbot):
    """真实回写链在用户尚未打完引号时保留旧调用，闭合后继续输入不失效。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text="调试输出 (123)")]
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    QApplication.processEvents()
    body = window.current_page().structured.blocks[routine.id].body
    cursor = body.textCursor()
    cursor.setPosition(1)
    body.setTextCursor(cursor)
    assert window._show_call_for_editor(body)
    editor = window.property_panel.call_editor._editors[0]
    editor.setFocus()
    editor.selectAll()
    for character in '"新内容"':
        editor.insert(character)
        assert call_expression_at(body.toPlainText(), 1) is not None
    qtbot.keyClick(editor, Qt.Key.Key_Return)
    assert editor.text() == "新内容"
    editor.insert("继续")
    assert call_expression_at(body.toPlainText(), 1).arguments == ('"新内容继续"',)
    assert "重新" not in window.statusBar().currentMessage()


def test_unfinished_argument_saved_as_raw_input(qtbot, tmp_path):
    from services.recovery_service import RecoveryService
    from ui.recovery_inputs import pending_edits

    window = MainWindow()
    qtbot.addWidget(window)
    doc = ProjectDocument.create_default()
    project = doc.save(tmp_path / "demo.suproj")
    source = CodeEditor()
    qtbot.addWidget(source)
    source.setPlainText("测试函数 (1)")
    panel = window.property_panel
    panel.show_call(CallPropertyTarget(
        source, 0, call_expression_at(source.toPlainText(), 1),
        (ParameterField("数量", "整数型", ""),), "", "", "",
    ))
    edit = panel.call_editor._editors[0]
    edit.setText("求和(")
    edit.textEdited.emit(edit.text())
    panel.show_call(panel.call_editor.target)
    RecoveryService().save(doc, pending_edits(window.code_tabs, panel))
    assert source.toPlainText() == "测试函数 (1)" and edit.text() == "求和("
    recovered = ProjectDocument.load(project)
    assert recovered.load_autosave()
    assert all(part in recovered.recovered_inputs[0] for part in ("测试函数", "数量", "求和("))
