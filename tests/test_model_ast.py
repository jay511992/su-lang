"""model.ast 的稳定 ID 与序列化往返契约测试。"""

import pytest

from model.ast import (
    SCHEMA_VERSION,
    Assembly,
    DataType,
    Program,
    Subroutine,
    Variable,
    new_id,
)


def test_new_id_uses_stable_prefix():
    assert new_id("program").startswith("program_")
    assert new_id("stmt").startswith("stmt_")


def test_data_type_from_dict_accepts_string():
    assert DataType.from_dict("整数型") == DataType(name="整数型")


def test_data_type_from_dict_rejects_non_mapping():
    with pytest.raises(TypeError):
        DataType.from_dict(123)


def test_program_roundtrip_preserves_stable_ids():
    routine = Subroutine(name="子程序1", variables=[Variable(name="计数", type=DataType("整数型"))])
    program = Program(name="示例", assemblies=[Assembly(name="程序集1", subroutines=[routine])])
    program.ensure_code_files()

    restored = Program.from_dict(program.to_dict())

    assert restored.id == program.id
    assert restored.assemblies[0].id == program.assemblies[0].id
    assert restored.assemblies[0].subroutines[0].id == routine.id


def test_program_from_dict_rejects_newer_schema():
    with pytest.raises(ValueError):
        Program.from_dict({"schema_version": SCHEMA_VERSION + 1, "name": "未来项目"})


def test_ensure_code_files_creates_one_file_per_assembly():
    program = Program(name="示例", assemblies=[Assembly(name="程序集1"), Assembly(name="程序集2")])
    files = program.ensure_code_files()

    assert len(files) == 2
    assert [item.name for item in files] == ["程序集1", "程序集2"]


def test_split_project_creates_three_shared_declaration_files():
    program = Program(
        name="示例",
        assemblies=[Assembly(name="程序集1"), Assembly(name="程序集2")],
        metadata={"split_declaration_files": True},
    )

    files = program.ensure_code_files()

    assert [item.file_kind for item in files] == [
        "code", "code", "globals", "types", "resources",
    ]
    assert files[2].assembly_ids == [item.id for item in program.assemblies]
    assert files[3].assembly_ids == [item.id for item in program.assemblies]
    assert files[4].assembly_ids == []


def test_find_subroutine_and_code_file():
    routine = Subroutine(name="子程序1")
    program = Program(name="示例", assemblies=[Assembly(name="程序集1", subroutines=[routine])])
    program.ensure_code_files()

    assert program.find_subroutine(routine.id) is not None
    assert program.find_code_file(program.code_files[0].id) is not None
