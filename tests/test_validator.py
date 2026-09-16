"""model.validator 的模型校验边界测试。"""

from model.ast import Assembly, Program, Subroutine
from model.validator import ModelValidator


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


def test_invalid_identifier_is_rejected():
    program = _valid_program()
    program.assemblies[0].subroutines[0].name = "1子程序"
    issues = ModelValidator().validate(program)
    assert any(issue.code == "invalid_name" for issue in issues)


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
