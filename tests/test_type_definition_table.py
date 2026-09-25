"""验证数据类型表和成员表的字段、源码往返及公开标记。"""

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, Program, TypeDefinition, Variable
from state.structure_editor import SECTION_FIELDS
from storage.source_serializer import SourceSerializer
from ui.table_models import TABLE_COLUMNS


def test_type_definition_table_uses_public_column_and_member_table_hides_static():
    assert [column.title for column in TABLE_COLUMNS["type_definitions"]] == [
        "类型名称", "公开", "备注",
    ]
    assert [column.title for column in TABLE_COLUMNS["members"]] == [
        "成员名", "类型", "数组", "备注",
    ]
    assert SECTION_FIELDS["type_definitions"] == ("name", "is_public", "remark")
    assert SECTION_FIELDS["members"] == ("name", "type", "is_array", "remark")


def test_public_type_round_trips_through_dict_and_source():
    definition = TypeDefinition(
        name="用户信息",
        kind="class",
        is_public=True,
        remark="登录用户",
        members=[Variable(name="标签", is_array=True, remark="多个标签")],
    )
    restored = TypeDefinition.from_dict(definition.to_dict())
    assert restored.is_public is True
    assert restored.kind == "class"
    assert restored.members[0].is_array is True

    serializer = SourceSerializer()
    program = Program(assemblies=[Assembly(name="核心", type_definitions=[definition])])
    source = serializer.serialize(program)
    parsed = serializer.deserialize(source)
    parsed_definition = parsed.assemblies[0].type_definitions[0]
    assert parsed_definition.name == "用户信息"
    assert parsed_definition.kind == "class"
    assert parsed_definition.is_public is True
    assert parsed_definition.members[0].is_array is True


def test_old_type_source_without_public_flag_remains_private():
    parsed = SourceSerializer().deserialize(
        ".版本 2\n\n.数据类型 旧类型, class\n.成员 项目, 文本型\n"
    )
    definition = parsed.assemblies[0].type_definitions[0]
    assert definition.kind == "class"
    assert definition.is_public is False


def test_public_type_is_exported_in_shared_header(tmp_path):
    assembly = Assembly(
        name="核心",
        type_definitions=[TypeDefinition(name="公开类型", is_public=True)],
    )
    program = Program(
        metadata={"target_kind": "shared"},
        assemblies=[assembly],
    )
    generated = CppGenerator().generate(program, project_root=tmp_path)
    header = next(item.content for item in generated.files if item.relative_path.endswith(".hpp"))
    assert "API struct" in header
