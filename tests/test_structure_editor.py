"""结构编辑命令的字段校验、原子粘贴与稳定 ID 行操作测试。"""

import pytest

from model.ast import Assembly, DataType, Program, Statement, Subroutine, TypeDefinition, Variable
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor, TypeDefinitionEditor


def _editors() -> tuple[ProjectDocument, AssemblyEditor, SubroutineEditor]:
    assembly = Assembly(name="程序集1", subroutines=[Subroutine(name="启动")])
    document = ProjectDocument(Program(name="结构测试", assemblies=[assembly]))
    return document, AssemblyEditor(document, assembly.id), SubroutineEditor(document, assembly.subroutines[0].id)


def test_insert_move_delete_rows_and_undo_keep_stable_ids():
    """验证插入、移动、删除和撤销均以稳定 ID 定位行。"""
    document, _assembly_editor, editor = _editors()

    first = editor.insert_row("parameters")
    second = editor.insert_row("parameters")
    assert [item.id for item in editor.snapshot().parameters] == [first, second]

    assert editor.move_row("parameters", second, -1) is True
    assert [item.id for item in editor.snapshot().parameters] == [second, first]
    assert editor.move_row("parameters", second, -1) is False

    assert editor.delete_rows("parameters", [second]) is True
    assert [item.id for item in editor.snapshot().parameters] == [first]
    assert document.undo() is True
    assert [item.id for item in editor.snapshot().parameters] == [second, first]


def test_subroutine_and_type_creation_support_explicit_insertion_positions():
    """结构新增命令应能把子程序和数据类型插入到当前项之后。"""
    document, assembly_editor, _editor = _editors()
    original_routine = assembly_editor.snapshot().subroutines[0]
    tail_routine = assembly_editor.add_subroutine("末尾函数")
    inserted_routine = assembly_editor.add_subroutine("中间函数", position=1)
    first_type = assembly_editor.add_type_definition("类型一")
    tail_type = assembly_editor.add_type_definition("类型三")
    inserted_type = assembly_editor.add_type_definition("类型二", position=1)

    snapshot = assembly_editor.snapshot()
    assert [item.id for item in snapshot.subroutines] == [
        original_routine.id, inserted_routine, tail_routine,
    ]
    assert [item.id for item in snapshot.type_definitions] == [
        first_type, inserted_type, tail_type,
    ]
    assert document.history.can_undo


@pytest.mark.parametrize("section", ["parameters", "variables", "global_variables", "members", "type_definitions"])
def test_multiple_blank_declarations_can_be_edited_and_deleted(section):
    """多条空声明不阻塞提交、改名、删除与撤销，真实重名仍原子回滚。"""
    document, assembly_editor, routine_editor = _editors()
    if section == "members":
        definition_id = assembly_editor.add_type_definition("用户信息")
        editor = TypeDefinitionEditor(document, definition_id)
    elif section in {"global_variables", "type_definitions"}:
        editor = assembly_editor
    else:
        editor = routine_editor
    rows = [editor.insert_row(section, blank_name=True) for _ in range(3)]

    assert editor.update_field(section, rows[1], "name", "") is False
    assert editor.update_field(section, rows[2], "name", "已填写") is True
    snapshot = document.snapshot().to_dict()
    history_size = len(document.history.past)
    with pytest.raises(ValueError, match="名称重复"):
        editor.update_field(section, rows[1], "name", "已填写")
    assert document.snapshot().to_dict() == snapshot
    assert len(document.history.past) == history_size
    assert editor.delete_rows(section, [rows[0]]) is True
    assert document.undo() is True
    assert [node.name for node in getattr(editor.snapshot(), section)] == ["", "", "已填写"]


def test_paste_cells_rolls_back_all_rows_when_later_value_is_invalid():
    """验证多行粘贴的后续单元格失败时不会保留前面已插入的行。"""
    document, _assembly_editor, editor = _editors()
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="布尔列仅接受"):
        editor.paste_cells(
            "parameters",
            0,
            0,
            [["参数1", "整数型", "是"], ["参数2", "文本型", "无效布尔值"]],
        )

    assert document.snapshot().to_dict() == before
    assert document.history.can_undo is False


def test_statement_edit_rejects_declaration_and_preserves_existing_row():
    """验证代码正文不能混入声明指令，失败编辑保持原行不变。"""
    document, _assembly_editor, editor = _editors()
    statement_id = editor.insert_row("statements")
    assert editor.update_field("statements", statement_id, "text", "调试输出（1）") is True
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="声明不能作为代码行"):
        editor.update_field("statements", statement_id, "text", ".参数 值, 整数型")

    assert document.snapshot().to_dict() == before


def test_assembly_rename_updates_qualified_custom_type_references():
    """验证程序集重命名同步参数、变量和返回值中的自定义限定类型。"""
    custom = DataType("记录", "程序集1.记录", True)
    routine = Subroutine(
        name="读取", return_type=custom, variables=[Variable(name="结果", type=custom)],
        statements=[Statement(text="返回 (结果)")],
    )
    assembly = Assembly(
        name="程序集1",
        type_definitions=[TypeDefinition(name="记录")],
        global_variables=[Variable(name="全局值", type=custom)],
        subroutines=[routine],
    )
    document = ProjectDocument(Program(name="类型测试", assemblies=[assembly]))
    editor = AssemblyEditor(document, assembly.id)

    assert editor.update_field("assembly", assembly.id, "name", "核心") is True

    renamed = editor.snapshot()
    assert renamed.name == "核心"
    assert renamed.global_variables[0].type.qualified_name == "核心.记录"
    assert renamed.subroutines[0].return_type.qualified_name == "核心.记录"
    assert renamed.subroutines[0].variables[0].type.qualified_name == "核心.记录"


def test_structure_editor_rejects_missing_scope_rows_and_invalid_operations():
    """验证失效 ID、越界位置和不支持的表格操作返回明确错误。"""
    _document, assembly_editor, editor = _editors()

    with pytest.raises(KeyError, match="找不到表格行"):
        editor.update_field("parameters", "missing", "name", "值")
    with pytest.raises(ValueError, match="插入位置超出"):
        editor.insert_row("variables", 2)
    with pytest.raises(ValueError, match="不能删除"):
        editor.delete_rows("declaration", [])
    with pytest.raises(ValueError, match="不支持的行移动"):
        editor.move_row("parameters", "missing", 2)
    with pytest.raises(KeyError, match="待删除的子程序"):
        assembly_editor.delete_subroutine("missing")


def test_type_definition_editor_adds_members_and_assembly_editor_deletes_type():
    document, assembly_editor, _subroutine_editor = _editors()
    definition_id = assembly_editor.add_type_definition("用户信息")
    definition_editor = TypeDefinitionEditor(document, definition_id)

    member_id = definition_editor.insert_row("members")

    definition = definition_editor.snapshot()
    assert definition.members[0].id == member_id
    assert definition.members[0].name == "成员1"
    assert assembly_editor.delete_type_definition(definition_id) is True
    assert assembly_editor.snapshot().type_definitions == []


def test_paste_source_rows_is_atomic_and_records_one_history_entry():
    """多行易源码粘贴应一次提交，失败时不保留任何行。"""
    document, _assembly_editor, editor = _editors()

    inserted = editor.paste_source_rows(
        "parameters",
        0,
        ".参数 参数1, 文本型, 参考\n.参数 参数2, 整数型, 数组",
    )

    assert len(inserted) == 2
    assert [item.name for item in editor.snapshot().parameters] == ["参数1", "参数2"]
    assert len(document.history.past) == 1
    before = document.snapshot().to_dict()
    with pytest.raises(ValueError, match="参数表不能粘贴"):
        editor.paste_source_rows(
            "parameters",
            2,
            ".参数 参数3, 文本型\n.局部变量 错误行, 整数型",
        )
    assert document.snapshot().to_dict() == before
    assert len(document.history.past) == 1


def test_move_rows_keeps_selected_relative_order_and_uses_one_commit():
    """多行上移或下移时保持选中项相对顺序。"""
    document, _assembly_editor, editor = _editors()
    editor.paste_source_rows(
        "variables",
        0,
        "\n".join(f".局部变量 变量{index}, 整数型" for index in range(1, 5)),
    )
    rows = editor.snapshot().variables
    history_count = len(document.history.past)

    assert editor.move_rows("variables", [rows[1].id, rows[2].id], 1) is True

    assert [item.name for item in editor.snapshot().variables] == [
        "变量1", "变量4", "变量2", "变量3",
    ]
    assert len(document.history.past) == history_count + 1


def test_type_definition_rows_support_multi_delete_and_source_paste():
    """数据类型主表与其他声明表使用同一套多行剪贴板和删除事务。"""
    document, assembly_editor, _subroutine_editor = _editors()
    inserted = assembly_editor.paste_source_rows(
        "type_definitions",
        0,
        ".数据类型 类型1\n.成员 编号, 整数型\n.数据类型 类型2, class",
    )
    assert [item.name for item in assembly_editor.snapshot().type_definitions] == [
        "类型1", "类型2",
    ]
    assert assembly_editor.snapshot().type_definitions[0].members[0].name == "编号"

    assert assembly_editor.delete_rows("type_definitions", inserted) is True
    assert assembly_editor.snapshot().type_definitions == []
    assert len(document.history.past) == 2


def test_type_definition_declaration_paste_keeps_members_in_current_type():
    """在数据类型声明行粘贴完整代码时，成员应追加到当前类型。"""
    document, _assembly_editor, _subroutine_editor = _editors()
    _assembly_editor.add_type_definition("原类型")
    definition = document.program.assemblies[0].type_definitions[0]
    editor = TypeDefinitionEditor(document, definition.id)

    inserted = editor.paste_source_rows(
        "type_definitions",
        0,
        ".数据类型 记录, class\n.成员 编号, 整数型\n.成员 名称, 文本型",
    )

    assert inserted == [definition.id]
    restored = editor.snapshot()
    assert restored.name == "记录"
    assert restored.kind == "class"
    assert [(member.name, member.type.name) for member in restored.members] == [
        ("编号", "整数型"),
        ("名称", "文本型"),
    ]


def test_member_table_paste_full_type_code_adds_to_matching_type():
    """成员表粘贴完整数据类型代码时自动解析并写入当前类型。"""
    document, _assembly_editor, _subroutine_editor = _editors()
    _assembly_editor.add_type_definition("原类型")
    definition = document.program.assemblies[0].type_definitions[0]
    definition.name = "用户信息"
    editor = TypeDefinitionEditor(document, definition.id)

    inserted = editor.paste_source_rows(
        "members",
        0,
        ".版本 2\n.数据类型 用户信息\n.成员 编号, 整数型\n.成员 启用, 逻辑型",
    )

    assert len(inserted) == 2
    assert [member.name for member in editor.snapshot().members] == ["编号", "启用"]


def test_member_table_paste_rejects_different_type_code():
    """成员表不能把完整代码误粘贴到另一个数据类型。"""
    document, _assembly_editor, _subroutine_editor = _editors()
    _assembly_editor.add_type_definition("原类型")
    definition = document.program.assemblies[0].type_definitions[0]
    definition.name = "用户信息"
    editor = TypeDefinitionEditor(document, definition.id)

    with pytest.raises(ValueError, match="与当前类型"):
        editor.paste_source_rows(
            "members",
            0,
            ".数据类型 订单信息\n.成员 编号, 整数型",
        )
