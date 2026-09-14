"""结构编辑命令的字段校验、原子粘贴与稳定 ID 行操作测试。"""

import pytest

from model.ast import Assembly, DataType, Program, Subroutine, TypeDefinition, Variable
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor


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
    routine = Subroutine(name="读取", return_type=custom, variables=[Variable(name="结果", type=custom)])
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

