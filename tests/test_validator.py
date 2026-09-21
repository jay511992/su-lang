"""model.validator 的模型校验边界测试。"""

from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable
from model.resources import ProjectResource
from model.validator import ModelValidator
from storage.source_identity import encode_index_value, mask_index_values


def _valid_program() -> Program:
    assembly = Assembly(name="程序集1", subroutines=[Subroutine(name="子程序1")])
    program = Program(name="示例", assemblies=[assembly])
    program.ensure_code_files()
    return program


def test_valid_program_has_no_errors():
    issues = ModelValidator().validate(_valid_program())
    assert [issue.code for issue in issues if issue.level == "error"] == []


def test_duplicate_names_are_rejected():
    program = _valid_program()
    program.assemblies.append(Assembly(name="程序集1"))
    issues = ModelValidator().validate(program)
    assert any(issue.code == "duplicate_name" for issue in issues)


def test_blank_declaration_names_are_skipped_without_mutating_rows():
    """空名称声明不参与校验，仍保留表格编辑占位行。"""
    program = _valid_program()
    assembly = program.assemblies[0]
    routine = assembly.subroutines[0]
    names = ("", "", " \t", " \t")
    routine.parameters = [Parameter(name=name) for name in names]
    routine.variables = [Variable(name=name) for name in names]
    assembly.global_variables = [Variable(name=name) for name in names]
    assembly.type_definitions = [
        TypeDefinition(name=name, members=[Variable(name=member) for member in names])
        for name in names
    ]
    assembly.subroutines.extend(Subroutine(name=name) for name in names)
    assembly.type_definitions.append(TypeDefinition(
        name="记录", members=[Variable(name=name) for name in names],
    ))
    program.resources = [ProjectResource(name=name) for name in names]
    before = program.to_dict()

    issues = ModelValidator().validate(program)

    assert issues == []
    assert program.to_dict() == before


def test_blank_project_name_is_still_invalid():
    program = _valid_program()
    program.name = ""

    issues = ModelValidator().validate(program, validate_calls=False)

    assert any(issue.code == "empty_name" and issue.node_id == program.id for issue in issues)


def test_unnamed_function_and_type_do_not_validate_their_contents():
    program = _valid_program()
    assembly = program.assemblies[0]
    assembly.subroutines.append(Subroutine(
        name=" ", return_type=DataType("整数型"),
        statements=[Statement(text=".否则")],
    ))
    assembly.type_definitions.append(TypeDefinition(
        name="", members=[Variable(name="1未完成成员")],
    ))

    assert ModelValidator().validate(program) == []


def test_named_parameter_and_variable_still_conflict_among_blank_rows():
    """存在空行时仍须检查参数与局部变量的非空名称冲突。"""
    program = _valid_program()
    routine = program.assemblies[0].subroutines[0]
    routine.parameters = [Parameter(name=""), Parameter(name="Count")]
    routine.variables = [Variable(name=""), Variable(name="count")]

    duplicates = [
        issue for issue in ModelValidator().validate(program, validate_calls=False)
        if issue.code == "duplicate_name"
    ]

    assert len(duplicates) == 1
    assert duplicates[0].node_id == routine.variables[1].id


def test_invalid_identifier_is_rejected():
    program = _valid_program()
    program.assemblies[0].subroutines[0].name = "1子程序"
    issues = ModelValidator().validate(program)
    assert any(issue.code == "invalid_name" for issue in issues)


def test_manifest_identity_placeholders_are_not_user_name_errors():
    """源码尚未恢复时的内部指纹不能污染表格校验提示。"""
    program = _valid_program()
    assembly = program.assemblies[0]
    assembly.name = encode_index_value("a" * 64)
    routine = assembly.subroutines[0]
    routine.name = encode_index_value("b" * 64)
    routine.parameters = [Parameter(name=encode_index_value("c" * 64))]
    assembly.global_variables = [Variable(name=encode_index_value("d" * 64))]
    assembly.type_definitions = [TypeDefinition(
        name=encode_index_value("e" * 64),
        members=[Variable(name=encode_index_value("f" * 64))],
    )]

    issues = ModelValidator().validate(program, validate_calls=False)

    assert not any(issue.code == "invalid_name" for issue in issues)
    assert not any(issue.code == "duplicate_name" for issue in issues)


def test_mask_index_values_hides_embedded_manifest_tokens():
    token = encode_index_value("a" * 64)
    assert mask_index_values(f"前缀 {token} 后缀") == "前缀 待恢复 后缀"


def test_reserved_windows_path_is_rejected():
    program = _valid_program()
    program.code_files[0].relative_path = "CON.su"
    issues = ModelValidator().validate(program)
    assert any(issue.code == "reserved_path" for issue in issues)


def test_reserved_windows_path_with_extra_suffix_is_rejected():
    """Windows 设备名追加多个扩展名后仍不可作为普通源码路径。"""
    program = _valid_program()
    program.code_files[0].relative_path = "src/CON.backup.su"
    issues = ModelValidator().validate(program)
    assert any(issue.code == "reserved_path" for issue in issues)


def test_invalid_windows_path_characters_and_trailing_dot_are_rejected():
    program = _valid_program()
    for relative_path in ("src/坏\t名称.su", "src/尾点./文件.su"):
        program.code_files[0].relative_path = relative_path
        issues = ModelValidator().validate(program)
        assert any(issue.code == "invalid_path" for issue in issues)


def test_missing_assembly_reference_is_rejected():
    program = _valid_program()
    program.code_files[0].assembly_ids = ["missing_assembly"]
    issues = ModelValidator().validate(program)
    assert any(issue.code == "missing_assembly" for issue in issues)


def test_switch_without_explicit_tail_passes_debug_preflight_validation():
    """调试前模型检查应接受按子程序结尾隐式闭合的判断流程。"""
    program = _valid_program()
    program.assemblies[0].subroutines[0].statements = [
        Statement(text=".判断（真）"),
        Statement(text="    打印输出（“命中”）"),
    ]

    issues = ModelValidator().validate(program)

    assert not any(issue.code == "flow_unclosed_flow" for issue in issues)
    assert not any("FlowSwitch" in issue.message for issue in issues)


def test_incomplete_resource_declaration_is_editable_but_warned():
    """只有名称的资源声明可载入表格，构建前再要求补齐 ID 和文件。"""
    program = _valid_program()
    program.resources.append(ProjectResource(name="图片1", kind="bitmap"))

    issues = ModelValidator().validate(program)

    assert not [
        issue for issue in issues
        if issue.level == "error" and issue.node_id == program.resources[0].id
    ]
    assert {issue.code for issue in issues if issue.level == "warning"} >= {
        "empty_resource_path", "empty_resource_id",
    }


def test_empty_return_type_is_treated_as_void():
    """未填写返回类型时按 void 校验，不能返回具体值。"""
    program = _valid_program()
    routine = program.assemblies[0].subroutines[0]
    routine.return_type = DataType("")
    routine.statements = [Statement(text="返回 (1)")]

    issues = ModelValidator().validate(program)

    assert any(issue.code == "void_return_value" for issue in issues)


def test_non_void_function_requires_valued_return_statement():
    """声明返回类型后必须至少包含一条带返回值的返回语句。"""
    program = _valid_program()
    routine = program.assemblies[0].subroutines[0]
    routine.return_type = DataType("整数型")
    routine.statements = [Statement(text="输出 (\"没有返回值\")")]

    issues = ModelValidator().validate(program)

    assert any(issue.code == "missing_return_value" for issue in issues)


def test_non_void_function_rejects_empty_return_statement():
    """有返回值函数不能使用空返回语句。"""
    program = _valid_program()
    routine = program.assemblies[0].subroutines[0]
    routine.return_type = DataType("整数型")
    routine.statements = [Statement(text="返回 ()")]

    issues = ModelValidator().validate(program)

    codes = {issue.code for issue in issues}
    assert "missing_return_value" in codes
    assert "empty_return_value" in codes
