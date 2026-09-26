"""代码上下文候选与声明表类型下拉回归。"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QComboBox, QLineEdit

from model.ast import Parameter, TypeDefinition, Variable
from model.resources import ProjectResource
from modules.code_context import in_protected_code
from state.document import ProjectDocument
from state.structure_editor import ResourceEditor
from ui.code_editor import CodeEditor
from ui.completion import _update_line_edit_completion, configure_line_edit_completion
from ui.declaration_file_page import DeclarationFilePage
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


@pytest.mark.parametrize("text,protected", [
    ('输出（"提示：如果', True),
    ('输出（“提示：如果', True),
    ('输出（"//并非备注"）', False),
    ('输出（"结束"） // 如果', True),
    ("输出（）'如果", True),
    ("输出（）'已结束'如果", True),
    ("输出（） ' 如果", True),
    ("/* 如果", True),
    ("/* 已结束 */ 如果", False),
    ("输出（\"结束\"） + 如果", False),
])
def test_protected_completion_context(text, protected):
    assert in_protected_code(text, len(text)) is protected


@pytest.mark.parametrize("source", ['输出（"如果', '输出（“如果', '输出（） // 如果', "输出（） ' 如果", "输出（）'如果"])
def test_code_editor_suppresses_popup_in_text_and_remarks(qtbot, source):
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.resize(700, 220)
    editor.show()
    editor.setFocus()
    editor.setPlainText(source)
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    editor._update_completion(force=True)
    assert not editor._completer.popup().isVisible()


@pytest.mark.parametrize("source", ['"文本型', '“文本型', '//文本型', "'文本型"])
def test_table_line_edit_suppresses_popup_in_text_and_remarks(qtbot, source):
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = configure_line_edit_completion(editor)
    completer.set_completion_entries([("文本型", "文本型", "数据类型", "")])
    editor.show()
    editor.setFocus()
    editor.setText(source)
    editor.setCursorPosition(len(source))
    _update_line_edit_completion(editor, completer, source)
    assert not completer.popup().isVisible()


@pytest.mark.parametrize("section", ["global_variables", "members", "parameters", "variables", "declaration"])
def test_type_cells_show_dropdown_and_match_initials(qtbot, section):
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.global_variables = [Variable(name="全局1")]
    assembly.type_definitions = [TypeDefinition(name="记录", members=[Variable(name="成员1")])]
    routine = assembly.subroutines[0]
    routine.parameters = [Parameter(name="参数1")]
    routine.variables = [Variable(name="局部1")]
    file_kind = "types" if section == "members" else "globals" if section == "global_variables" else "code"
    if file_kind == "code":
        from state.structure_editor import SubroutineEditor
        from ui.table_models import StructureTableModel
        from ui.table_view import StructureTableView

        commands = SubroutineEditor(document, routine.id)
        table = StructureTableView(StructureTableModel(commands, section))
    else:
        page = DeclarationFilePage(document, document.code_file_for_kind(file_kind).id)
        qtbot.addWidget(page)
        page.resize(800, 450)
        page.show()
        table = next(item for item in page.tables if item.model().section == section)
    if table.parent() is None:
        qtbot.addWidget(table)
    table.resize(750, 120)
    table.show()
    column = next(index for index, item in enumerate(table.model().columns) if item.kind == "type")
    assert table.edit_from_end(table.model().index(0, column))
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    assert editor.isEditable()
    assert editor.findText("文本型") >= 0
    original_line = editor.lineEdit()
    line = editor.lineEdit()
    assert line is original_line
    line.setFocus()
    assert line.hasFocus()
    line.selectAll()
    qtbot.keyClicks(line, "wbx")
    qtbot.wait(30)
    completer = editor.property("smart_completer")
    assert completer is not None
    assert "文本型" in [
        completer.completionModel().index(row, 0).data()
        for row in range(completer.completionModel().rowCount())
    ]
    assert completer.popup().isVisible()
    candidate = next(
        completer.completionModel().index(row, 0)
        for row in range(completer.completionModel().rowCount())
        if completer.completionModel().index(row, 0).data() == "文本型"
    )
    completer._accept_index(candidate)
    assert editor.currentText() == "文本型"
    assert editor.lineEdit() is original_line


def test_resource_kind_matches_initials_and_keeps_underlying_key(qtbot):
    document = ProjectDocument.create_default()
    document.program.resources = [ProjectResource(name="图片1", kind="bitmap")]
    table = StructureTableView(StructureTableModel(ResourceEditor(document, "resource-file"), "resources"))
    qtbot.addWidget(table)
    table.resize(750, 120)
    table.show()
    assert table.edit_from_end(table.model().index(0, 1))
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    line = editor.lineEdit()
    line.setFocus()
    line.selectAll()
    qtbot.keyClicks(line, "tp")
    qtbot.wait(20)
    completer = editor.property("smart_completer")
    assert completer.popup().isVisible()
    candidate = next(
        completer.completionModel().index(row, 0)
        for row in range(completer.completionModel().rowCount())
        if completer.completionModel().index(row, 0).data() == "图片"
    )
    completer._accept_index(candidate)
    assert editor.currentData() == "bitmap"
