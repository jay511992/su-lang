"""空名称声明在校验、源码往返及生成阶段使用一致的占位行规则。"""

import pytest

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from compiler.mfc_generator import MfcProjectGenerator
from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable
from model.resources import ProjectResource
from model.validator import ModelValidator
from modules.call_validation import validate_function_calls
from state.document import ProjectDocument
from storage.source_serializer import SourceSerializer


def _program():
    """未填写名称的行也可能已有类型或备注，不能因此成为有效声明。"""
    routine = Subroutine(
        name="处理", return_type=DataType(""),
        parameters=[
            Parameter(name="", type=DataType("")),
            Parameter(name="输入", type=DataType("整数型")),
            Parameter(name=" \t", type=DataType("无返回值")),
        ],
        variables=[
            Variable(name="", type=DataType("")),
            Variable(name="结果", type=DataType("")),
            Variable(name=" ", type=DataType("未完成!"), remark="待填写"),
        ],
        statements=[Statement(text="结果 = 输入")],
    )
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(name="", type=DataType("")), Variable(name="总数", type=DataType(""))],
        type_definitions=[
            TypeDefinition(name="", members=[Variable(name="占位类型成员", type=DataType("未完成!"))]),
            TypeDefinition(name="记录", members=[
                Variable(name="", type=DataType("")),
                Variable(name="编号", type=DataType("")),
                Variable(name=" ", type=DataType("无返回值")),
            ]),
        ],
        subroutines=[
            routine,
            Subroutine(name="", return_type=DataType("整数型")),
            Subroutine(name="_启动子程序", parameters=[Parameter(name="", type=DataType(""))],
                       statements=[Statement(text="处理 (1)")]),
        ],
    )
    program = Program(name="占位声明", assemblies=[assembly], metadata={"split_declaration_files": True})
    program.ensure_code_files()
    return program


def test_call_validation_counts_only_named_parameters():
    program = _program()
    assert validate_function_calls(program) == ()
    caller = program.assemblies[0].subroutines[-1]
    caller.statements[0].text = "处理 ()"
    assert [issue.code for issue in validate_function_calls(program)] == ["call_argument_count"]
    caller.statements[0].text = '处理 ("文本")'
    assert [issue.code for issue in validate_function_calls(program)] == ["call_argument_type"]


@pytest.mark.parametrize("symbol_mode", ["readable", "hashed"])
def test_cpp_generation_skips_blank_rows_in_definitions_and_signatures(symbol_mode):
    program = _program()
    before = program.to_dict()
    generator = CppGenerator()
    project = generator.generate(program, symbol_mode=symbol_mode)
    content = "\n".join(file.content for file in project.files)
    routine = program.assemblies[0].subroutines[0]
    signature = f"void {generator._symbol(routine)}(int {generator._symbol(routine.parameters[1])})"
    assert signature + ";" in content
    assert signature + " {" in content
    assert f"{generator._symbol(routine)} (1);" in content
    assert "未完成" not in content
    assert "占位类型成员" not in content
    assert project.diagnostics == []
    assert program.to_dict() == before


@pytest.mark.parametrize("kind", ["globals", "types"])
def test_declaration_preview_skips_blank_rows(kind):
    program = _program()
    file = next(item for item in program.code_files if item.file_kind == kind)
    content = CppGenerator().generate_declaration_file(program, file.id).content
    assert ("int 总数 = 0;" if kind == "globals" else "int 编号 = 0;") in content
    assert "未完成" not in content
    assert "占位类型成员" not in content
    assert " 符号" not in content


def test_save_and_load_preserve_placeholder_rows_and_stable_ids(tmp_path):
    document = ProjectDocument(_program())
    document.program.resources = [ProjectResource(name="", kind="bitmap")]
    before = document.program.assemblies[0]
    path = document.save(tmp_path / "占位声明.suproj")

    restored = ProjectDocument.load(path)

    assert restored.load_diagnostics == []
    assert restored.validate() == []
    assembly = restored.program.assemblies[0]
    assert [item.id for item in assembly.subroutines] == [item.id for item in before.subroutines]
    assert [item.name for item in assembly.subroutines[0].parameters] == ["", "输入", ""]
    assert [item.id for item in assembly.subroutines[0].parameters] == [item.id for item in before.subroutines[0].parameters]
    assert [item.name for item in assembly.subroutines[0].variables] == ["", "结果", ""]
    assert [item.name for item in assembly.type_definitions[1].members] == ["", "编号", ""]
    assert [item.name for item in assembly.global_variables] == ["", "总数"]
    assert restored.program.resources[0].name == ""
    assert BuildManager._resource_input_error(restored.program, tmp_path) == ""
    assert restored.program.assemblies[0].subroutines[0].variables[2].type.name == "未完成!"


@pytest.mark.parametrize("section,directive", [
    ("parameters", ".参数"), ("variables", ".局部变量"),
    ("global_variables", ".全局变量"), ("members", ".成员"),
    ("type_definitions", ".数据类型"), ("declaration", ".子程序"),
])
def test_clipboard_parser_accepts_bare_blank_declarations(section, directive):
    serializer = SourceSerializer()
    rows = serializer.deserialize_table_rows(section, directive + "\n")
    assert len(rows) == 1
    assert rows[0].name == ""


def test_named_rows_remain_validated_after_placeholder_is_filled():
    program = _program()
    routine = program.assemblies[0].subroutines[0]
    routine.variables[0].name = "1非法名称"
    assert any(issue.code == "invalid_name" for issue in ModelValidator().validate(program))
    routine.variables[0].name = "输入"
    assert any(issue.code == "duplicate_name" for issue in ModelValidator().validate(program))


def test_mfc_invocation_ignores_blank_parameters():
    program = _program()
    assembly = program.assemblies[0]
    routine = assembly.subroutines[0]
    generator = MfcProjectGenerator()
    generator.cpp_generator.generate(program)
    assert "处理(int);" in generator._subroutine_declaration(assembly, routine)
    assert generator._subroutine_invocation(assembly, routine, "", "测试") == ["主程序集::处理(0);"]
    startup = assembly.subroutines[-1]
    assert generator._subroutine_call(assembly, startup) == "主程序集::_启动子程序()"


def test_paste_keeps_unnamed_rows_without_resolving_their_types():
    from state.structure_editor import SubroutineEditor, TypeDefinitionEditor

    document = ProjectDocument(_program())
    assembly = document.program.assemblies[0]
    routine = SubroutineEditor(document, assembly.subroutines[0].id)
    routine.paste_source_rows("parameters", 0, ".参数 , 无返回值\n.参数")
    definition = TypeDefinitionEditor(document, assembly.type_definitions[1].id)
    definition.paste_source_rows("members", 0, ".成员 , 未完成!\n.成员")
    assert document.validate() == []


def test_mfc_event_arguments_keep_positions_after_blank_parameters(monkeypatch):
    from model.component_events import EventParameterDefinition

    program = _program()
    assembly = program.assemblies[0]
    routine = assembly.subroutines[0]
    monkeypatch.setattr("compiler.mfc_generator.event_parameters", lambda _name: (
        EventParameterDefinition(name="输入", type_name="整数型"),
    ))
    generator = MfcProjectGenerator()
    generator.cpp_generator.generate(program)

    lines = generator._event_subroutine_invocation(None, "测试事件", assembly, routine, "", "test")

    assert "su_test_arguments.integer_value(0)" in lines[-1]
    assert "主程序集::处理(" in lines[-1]
