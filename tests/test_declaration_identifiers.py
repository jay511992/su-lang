"""声明名称输入与模型校验的一致性回归。"""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtWidgets import QApplication

from compiler.cpp_generator import CppGenerator
from model.ast import Parameter, Subroutine, TypeDefinition, Variable
from model.component_events import EventParameterDefinition
from model.declarations import is_blank_name
from model.identifiers import is_identifier, migrate_legacy_default_names
from model.project_templates import create_project
from model.validator import ModelValidator
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm
from state.document import ProjectDocument
from state.form_editor import FormEditor
from state.structure_editor import AssemblyEditor, SubroutineEditor, TypeDefinitionEditor
from ui.table_models import StructureTableModel
from ui.table_view import CellLineEdit, DeclarationNameValidator


@pytest.fixture
def name_editor(qtbot, monkeypatch):
    editor = CellLineEdit()
    editor.setValidator(DeclarationNameValidator(editor))
    beep = Mock()
    monkeypatch.setattr(QApplication, "beep", beep)
    editor.inputRejected.connect(QApplication.beep)
    qtbot.addWidget(editor)
    editor.show()
    editor.setFocus()
    return editor, beep


def _set_clipboard_text(qtbot, text: str) -> None:
    """Windows 剪贴板由 COM 独占，其他测试并发占用时 setText 可能静默失败。"""
    clipboard = QApplication.clipboard()

    def ready() -> bool:
        clipboard.setText(text)
        return clipboard.text() == text

    qtbot.waitUntil(ready, timeout=3000)


@pytest.mark.parametrize("text", ["9name", "１２name", "a b", "a，b", "a。b", "a＿b", "a-b", "a\u200bb", "a\n", "中文，名", "name中文，", "éname"])
def test_invalid_name_paste_and_input_method(name_editor, qtbot, text):
    editor, beep = name_editor
    assert not is_identifier(text)
    editor.setText("valid_name")
    editor.selectAll()
    _set_clipboard_text(qtbot, text)
    editor.paste()
    assert editor.text() == "valid_name"
    editor.selectAll()
    event = QInputMethodEvent()
    event.setCommitString(text)
    QApplication.sendEvent(editor, event)
    assert editor.text() == "valid_name"
    assert beep.call_count >= 2


def test_name_editing_allows_delete_undo_and_valid_paste(name_editor, qtbot):
    editor, beep = name_editor
    qtbot.keyClicks(editor, "hello_12")
    qtbot.keyClick(editor, Qt.Key.Key_Backspace)
    assert editor.text() == "hello_1"
    editor.undo()
    assert editor.text() == "hello_12"
    editor.selectAll()
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.text() == ""
    _set_clipboard_text(qtbot, "_replacement1")
    editor.paste()
    assert editor.text() == "_replacement1"
    assert not beep.called


@pytest.mark.parametrize("name", ["p，", "p＿", "１p", " p", "p\n", "p\u200b"])
def test_invalid_name_does_not_start_project_transaction(qapp, monkeypatch, name):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name="param")]
    commands = SubroutineEditor(document, routine.id)
    model = StructureTableModel(commands, "parameters")
    commit = Mock(side_effect=AssertionError("非法名称不能开始全项目事务"))
    monkeypatch.setattr(commands, "update_field", commit)
    assert not model.setData(model.index(0, 0), name)
    commit.assert_not_called()
    assert document.get_subroutine(routine.id).parameters[0].name == "param"


@pytest.mark.parametrize("name", ["", " ", "　"])
def test_blank_declaration_name_skips_validation_and_remains_editable(qapp, monkeypatch, name):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name="param")]
    commands = SubroutineEditor(document, routine.id)
    model = StructureTableModel(commands, "parameters")
    validator = Mock(side_effect=AssertionError("空名称不应触发项目校验"))
    monkeypatch.setattr(document.validator, "validate", validator)
    assert model.setData(model.index(0, 0), name)
    assert is_blank_name(document.get_subroutine(routine.id).parameters[0].name)
    validator.assert_not_called()
    assert document.undo()
    assert document.get_subroutine(routine.id).parameters[0].name == "param"


def test_blank_declarations_skip_name_checks():
    document = ProjectDocument.create_default()
    document.program.assemblies[0].name = ""
    routine = next(document.program.all_subroutines())
    routine.name = ""
    routine.parameters = [Parameter(name=""), Parameter(name=" ")]
    assert not [issue for issue in document.validate(validate_calls=False)
                if issue.code in {"empty_name", "invalid_name", "duplicate_name"}]


def test_new_blank_declarations_do_not_start_validation(monkeypatch):
    document = ProjectDocument.create_default()
    commands = AssemblyEditor(document, document.program.assemblies[0].id)
    validator = Mock(side_effect=AssertionError("空名称不应触发项目校验"))
    monkeypatch.setattr(document.validator, "validate", validator)
    for _ in range(2):
        commands.add_subroutine("")
        commands.add_type_definition(" ")
    validator.assert_not_called()


@pytest.mark.parametrize("name", ["name_1", "_name", "_", "Name12"])
def test_allowed_names(name):
    assert is_identifier(name)


@pytest.mark.parametrize("name", ["中文名", "中文_name2", "Name中文2", "_中文"])
def test_chinese_names_are_allowed(name):
    assert is_identifier(name)


@pytest.mark.parametrize("template", ["blank", "console", "window", "static_library", "dynamic_library", "module"])
def test_templates_create_legal_declarations(template):
    program = create_project(template)
    errors = ModelValidator().validate(program, validate_calls=False)
    assert not [issue for issue in errors if issue.code == "invalid_name"]
    if template in {"console", "window"}:
        assert CppGenerator._find_startup(program) is not None


def test_legacy_template_defaults_are_migrated_without_changing_custom_names():
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.name = "主程序集"
    assembly.global_variables = [
        Variable(name="全局变量1"),
        Variable(name="自定义中文名"),
    ]
    assembly.type_definitions = [
        TypeDefinition(name="数据类型1", members=[Variable(name="成员1")]),
    ]
    assembly.subroutines.extend([
        Subroutine(name="子程序1"),
        Subroutine(name="自定义函数"),
    ])
    assert migrate_legacy_default_names(document.program)
    assert assembly.name == "MainAssembly"
    assert [item.name for item in assembly.global_variables] == ["global_var1", "自定义中文名"]
    assert assembly.type_definitions[0].name == "Type1"
    assert assembly.type_definitions[0].members[0].name == "member1"
    assert [item.name for item in assembly.subroutines][-2:] == ["Subroutine1", "自定义函数"]
    messages = [item.message for item in document.validate(validate_calls=False) if item.code == "invalid_name"]
    assert not any("自定义中文名" in message for message in messages)
    assert not any("全局变量1" in message or "子程序1" in message for message in messages)


def test_open_keeps_chinese_declaration_defaults(tmp_path):
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.name = "主程序集"
    assembly.global_variables = [Variable(name="全局变量1")]
    assembly.type_definitions = [TypeDefinition(name="数据类型1", members=[Variable(name="成员1")])]
    assembly.subroutines.append(Subroutine(name="子程序1"))
    path = tmp_path / "legacy.eproj"
    document.store.save_json(document.program, path)

    loaded = ProjectDocument.load(path)
    loaded_assembly = loaded.program.assemblies[0]
    assert loaded_assembly.name == "主程序集"
    assert loaded_assembly.global_variables[0].name == "全局变量1"
    assert loaded_assembly.type_definitions[0].name == "数据类型1"
    assert loaded_assembly.type_definitions[0].members[0].name == "成员1"
    assert any(item.name == "子程序1" for item in loaded_assembly.subroutines)
    assert not any("主程序集" in message for message in loaded.load_diagnostics)


def test_legacy_declarations_can_be_repaired_individually():
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    first, second = Subroutine(name="旧函数"), Subroutine(name="其他函数")
    assembly.subroutines.extend([first, second])
    commands = SubroutineEditor(document, first.id)
    assert commands.update_field("declaration", first.id, "name", "repaired")
    assert document.get_subroutine(first.id).name == "repaired"
    assert document.get_subroutine(second.id).name == "其他函数"
    assert commands.update_field("declaration", first.id, "name", "新中文名")
    assert document.get_subroutine(first.id).name == "新中文名"
    assert not any(issue.node_id == second.id for issue in document.validate(validate_calls=False))


def test_imported_invalid_name_can_be_deleted(name_editor, qtbot):
    editor, _beep = name_editor
    editor.setText("11bad_name")
    editor.setCursorPosition(0)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.text() == "bad_name"


def test_imported_invalid_name_allows_middle_deletion(name_editor, qtbot):
    editor, _beep = name_editor
    editor.setText("a中文b")
    editor.setCursorPosition(1)
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.text() == "a文b"
    qtbot.keyClick(editor, Qt.Key.Key_Delete)
    assert editor.text() == "ab"


def test_new_declarations_use_valid_unique_defaults():
    document = ProjectDocument.create_default()
    assembly = AssemblyEditor(document, document.program.assemblies[0].id)
    routine = SubroutineEditor(document, assembly.add_subroutine())
    for _ in range(2):
        routine.insert_row("parameters")
        routine.insert_row("variables")
        assembly.insert_row("global_variables")
    definition = TypeDefinitionEditor(document, assembly.add_type_definition())
    definition.insert_row("members")
    assert not [issue for issue in document.validate(validate_calls=False) if issue.level == "error"]
    assert [parameter.name for parameter in routine.snapshot().parameters] == ["参数1", "参数2"]


def test_editing_return_type_allows_body_to_be_completed_later():
    """设置返回类型时允许正文暂时没有返回语句，最终检查仍需返回值。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    editor = SubroutineEditor(document, routine.id)

    assert editor.update_field("declaration", routine.id, "return_type", "整数型")
    assert document.get_subroutine(routine.id).return_type.name == "整数型"
    assert editor.replace_body('输出调试文本 ("正在编辑")')
    assert not document.validate(validate_calls=False, validate_return_values=False)
    assert any(
        issue.code == "missing_return_value"
        for issue in document.validate(validate_calls=False)
    )


def test_generated_event_names_are_legal_and_parameters_do_not_collide(monkeypatch):
    definition = COMPONENT_DEFINITION_BY_KEY["button"]
    monkeypatch.setitem(COMPONENT_DEFINITION_BY_KEY, "button", replace(definition, events=("clicked",)))
    monkeypatch.setattr("state.form_editor.event_parameters", lambda _event: (
        EventParameterDefinition("中文参数"), EventParameterDefinition("param1"),
    ))
    document = ProjectDocument.create_default()
    component = WindowComponent(kind="button", name="按钮1")
    form = WindowForm(components=[component])
    document.program.forms.append(form)
    handler_id, name, changed = FormEditor(document, form.id).create_event_handler(component.id, "clicked")
    assert changed and is_identifier(name)
    assert [parameter.name for parameter in document.get_subroutine(handler_id).parameters] == ["中文参数", "param1"]
    assert not [issue for issue in document.validate(validate_calls=False) if issue.level == "error"]


def test_new_startup_produces_cpp_entry_point(tmp_path):
    program = create_project("console")
    next(program.all_subroutines()).statements.clear()
    generated = CppGenerator().generate(program, project_root=tmp_path)
    assert not any("默认入口" in message for message in generated.diagnostics)
    assert any("int main(" in file.content for file in generated.files)
