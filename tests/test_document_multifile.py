"""多源码文件载入、合并、诊断与回滚契约测试。"""

from __future__ import annotations

import pytest

from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable
from state.document import ProjectDocument
from storage.source_identity import encode_index_value


def _multifile_document() -> ProjectDocument:
    first = Assembly(
        name="第一程序集",
        subroutines=[Subroutine(name="第一过程", statements=[Statement(text="打印输出（1）")])],
    )
    second = Assembly(
        name="第二程序集",
        type_definitions=[TypeDefinition(name="记录", members=[Variable(name="编号", type=DataType("整数型"))])],
        subroutines=[Subroutine(name="第二过程", statements=[Statement(text="打印输出（2）")])],
    )
    return ProjectDocument(Program(name="多文件项目", assemblies=[first, second]))


def test_non_strict_source_read_error_is_diagnostic_without_mutation(tmp_path):
    """非严格载入遇到损坏编码时保留内存 AST，并给出带文件名的诊断。"""
    document = _multifile_document()
    code_file = document.program.code_files[0]
    source_path = tmp_path / code_file.relative_path
    source_path.write_bytes(b"\xff\xfe\x00")
    before = document.snapshot().to_dict()

    changed = document.load_code_file_source(code_file.id, source_path, strict=False)

    assert changed is False
    assert document.program.to_dict() == before
    assert len(document.load_diagnostics) == 1
    assert source_path.name in document.load_diagnostics[0]
    assert "UTF-8" in document.load_diagnostics[0]


def test_non_strict_bulk_reload_continues_after_corrupt_source(tmp_path):
    """一个坏文件不能阻止同项目中的其他有效源码覆盖清单内容。"""
    document = _multifile_document()
    first_file, second_file = document.program.code_files
    first_path = tmp_path / first_file.relative_path
    second_path = tmp_path / second_file.relative_path
    first_path.write_bytes(b"\xff\xfe\x00")
    second_source = document.read_code_file_source(second_file.id).replace("打印输出 (2)", "打印输出 (22)")
    second_path.write_text(second_source, encoding="utf-8")
    first_statement_id = document.program.assemblies[0].subroutines[0].statements[0].id
    second_statement_id = document.program.assemblies[1].subroutines[0].statements[0].id

    document.reload_all_code_files(tmp_path, require_all=True, strict=False)

    assert document.program.assemblies[0].subroutines[0].statements[0].text == "打印输出（1）"
    assert document.program.assemblies[0].subroutines[0].statements[0].id == first_statement_id
    assert document.program.assemblies[1].subroutines[0].statements[0].text == "打印输出 (22)"
    assert document.program.assemblies[1].subroutines[0].statements[0].id == second_statement_id
    assert len(document.load_diagnostics) == 1
    assert first_path.name in document.load_diagnostics[0]


def test_strict_bulk_reload_rolls_back_earlier_valid_file(tmp_path):
    """严格批量载入后续失败时恢复整个项目，不能留下前半批更新。"""
    document = _multifile_document()
    first_file, second_file = document.program.code_files
    first_source = document.read_code_file_source(first_file.id).replace("打印输出 (1)", "打印输出 (11)")
    (tmp_path / first_file.relative_path).write_text(first_source, encoding="utf-8")
    (tmp_path / second_file.relative_path).write_text(".程序集\n", encoding="utf-8")
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError):
        document.reload_all_code_files(tmp_path, require_all=True, strict=True)

    assert document.program.to_dict() == before
    assert document.load_diagnostics == []


def test_bulk_reload_replaces_diagnostics_and_restores_them_on_exception(tmp_path):
    """批量诊断代表本轮结果；整组异常时恢复调用前的诊断状态。"""
    document = _multifile_document()
    first_file, second_file = document.program.code_files
    (tmp_path / first_file.relative_path).write_bytes(b"\xff\xfe")
    (tmp_path / second_file.relative_path).write_text(
        document.read_code_file_source(second_file.id),
        encoding="utf-8",
    )

    document.reload_all_code_files(tmp_path, require_all=True, strict=False)
    first_diagnostics = list(document.load_diagnostics)
    document.reload_all_code_files(tmp_path, require_all=True, strict=False)

    assert document.load_diagnostics == first_diagnostics

    (tmp_path / second_file.relative_path).unlink()
    with pytest.raises(FileNotFoundError):
        document.reload_all_code_files(tmp_path, require_all=True, strict=False)
    assert document.load_diagnostics == first_diagnostics


def test_load_diagnostics_are_deduplicated():
    """同一载入批次内重复出现的诊断只在错误列表显示一次。"""
    document = _multifile_document()
    document._append_load_diagnostic("数据类型.su：类型成员名称无效")
    document._append_load_diagnostic("数据类型.su：类型成员名称无效")

    assert document.load_diagnostics == ["数据类型.su：类型成员名称无效"]


def test_unresolved_manifest_identity_blocks_save_and_hides_preview(tmp_path):
    """源码未恢复时预览不泄漏哈希，保存提示先修复载入问题。"""
    document = _multifile_document()
    placeholder = encode_index_value("a" * 64)
    document.program.assemblies[0].name = placeholder

    assert placeholder not in document.read_source()
    with pytest.raises(ValueError, match="内部索引占位值"):
        document.save(tmp_path / "未恢复.suproj")


def test_cross_file_custom_type_resolves_after_later_definition(tmp_path):
    """先载入的引用可在后续文件声明类型后重新解析为稳定的自定义类型。"""
    document = _multifile_document()
    first_file, second_file = document.program.code_files
    first_source = document.read_code_file_source(first_file.id).replace(
        ".子程序 第一过程, 无返回值",
        ".全局变量 当前记录, 第二程序集.新增记录\n\n.子程序 第一过程, 无返回值",
    )
    second_source = document.read_code_file_source(second_file.id).replace(
        ".数据类型 记录, struct",
        ".数据类型 记录, struct\n.数据类型 新增记录, struct",
    )
    (tmp_path / first_file.relative_path).write_text(first_source, encoding="utf-8")
    (tmp_path / second_file.relative_path).write_text(second_source, encoding="utf-8")

    document.reload_all_code_files(tmp_path, require_all=True, strict=True)

    data_type = document.program.assemblies[0].global_variables[0].type
    assert data_type.is_custom is True
    assert data_type.qualified_name == "第二程序集.新增记录"


def test_manifest_placeholders_are_hidden_from_table_values_and_diagnostics():
    """源码文件缺失时，清单指纹只用于内部匹配，不显示为声明名称。"""
    document = _multifile_document()
    placeholder = encode_index_value("a" * 64)
    document.program.assemblies[0].name = placeholder
    document.program.assemblies[0].type_definitions = [
        TypeDefinition(name=placeholder, members=[Variable(name=placeholder)])
    ]

    issues = document.validate(validate_calls=False)

    assert not any("sulang_source_identity" in issue.message for issue in issues)


def test_failed_function_source_keeps_original_diagnostic_and_loads_other_files(tmp_path):
    """函数文件解析失败时，内部参数类型不能中断其他文件的载入。"""
    document = _multifile_document()
    routine = document.program.assemblies[0].subroutines[0]
    routine.parameters = [Parameter(name=encode_index_value("b" * 64), type=DataType("通用型"))]
    routine.name = encode_index_value("a" * 64)
    first, second = document.program.code_files
    (tmp_path / first.relative_path).write_text(
        ".版本 2\n.程序集 主程序集\n.子程序 入口\n.无效指令\n", encoding="utf-8",
    )
    (tmp_path / second.relative_path).write_text(document.read_code_file_source(second.id), encoding="utf-8")
    document.reload_all_code_files(tmp_path, require_all=True, strict=False)
    assert any(first.relative_path in message for message in document.load_diagnostics)
    assert document.program.assemblies[1].subroutines[0].name == "第二过程"
