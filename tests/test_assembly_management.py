"""程序集/类模块的重命名与删除：与易语言的程序集管理语义保持一致。"""

from __future__ import annotations

import pytest

from state.document import ProjectDocument


def _document_with_class() -> tuple[ProjectDocument, str, str]:
    document = ProjectDocument.create_default()
    class_file_id = document.create_code_file("我的类", is_class=True)
    class_assembly_id = document.program.find_code_file(class_file_id).assembly_ids[0]
    return document, class_file_id, class_assembly_id


def test_rename_class_module_renames_owned_source_file() -> None:
    document, class_file_id, class_assembly_id = _document_with_class()
    assert document.rename_assembly(class_assembly_id, "订单服务") is True

    assembly = next(item for item in document.program.assemblies if item.id == class_assembly_id)
    code_file = document.program.find_code_file(class_file_id)
    assert assembly.name == "订单服务"
    assert code_file is not None
    assert code_file.name == "订单服务"
    assert code_file.relative_path == "订单服务.su"


def test_rename_assembly_keeps_manually_named_file() -> None:
    document = ProjectDocument.create_default()
    assembly = next(item for item in document.program.assemblies if not item.is_class)
    code_file = document.program.code_file_for_assembly(assembly.id)
    assert code_file is not None
    original_path = code_file.relative_path

    assert document.rename_assembly(assembly.id, "启动程序集") is True
    # 每次提交都会替换项目快照，断言必须重新从文档取值。
    renamed = next(item for item in document.program.assemblies if item.id == assembly.id)
    assert renamed.name == "启动程序集"
    # 文件名是用户自己起的，不随程序集改名。
    assert document.program.find_code_file(code_file.id).relative_path == original_path


def test_rename_assembly_rejects_duplicate_name() -> None:
    document, _, class_assembly_id = _document_with_class()
    main = next(item for item in document.program.assemblies if not item.is_class)
    with pytest.raises(ValueError, match="程序集名称重复"):
        document.rename_assembly(class_assembly_id, main.name)


def test_rename_assembly_rejects_blank_name() -> None:
    document, _, class_assembly_id = _document_with_class()
    with pytest.raises(ValueError):
        document.rename_assembly(class_assembly_id, "   ")


def test_delete_class_module_removes_assembly_and_file() -> None:
    document, class_file_id, class_assembly_id = _document_with_class()
    assert document.delete_assembly(class_assembly_id) is True
    assert all(item.id != class_assembly_id for item in document.program.assemblies)
    assert document.program.find_code_file(class_file_id) is None


def test_delete_last_program_assembly_is_rejected() -> None:
    document = ProjectDocument.create_default()
    main = next(item for item in document.program.assemblies if not item.is_class)
    others = [item for item in document.program.assemblies if item.id != main.id and not item.is_class]
    for assembly in others:
        document.delete_assembly(assembly.id)
    with pytest.raises(ValueError, match="至少保留一个程序集"):
        document.delete_assembly(main.id)


def test_delete_assembly_is_undoable() -> None:
    document, class_file_id, class_assembly_id = _document_with_class()
    document.delete_assembly(class_assembly_id)
    assert document.undo() is True
    assert any(item.id == class_assembly_id for item in document.program.assemblies)
    assert document.program.find_code_file(class_file_id) is not None


def test_delete_class_in_use_is_rejected() -> None:
    """类仍被变量引用时不能删除，避免留下悬空类型。"""
    from model.ast import DataType, Variable

    document, _, class_assembly_id = _document_with_class()
    main_id = next(item.id for item in document.program.assemblies if not item.is_class)

    def add_user(program) -> None:
        main = next(item for item in program.assemblies if item.id == main_id)
        main.assembly_variables.append(Variable(name="当前订单", type=DataType(name="我的类")))

    document.commit_validated("加变量", add_user)
    with pytest.raises(ValueError, match="仍被使用"):
        document.delete_assembly(class_assembly_id)

    def clear_users(program) -> None:
        main = next(item for item in program.assemblies if item.id == main_id)
        main.assembly_variables = []

    document.commit_validated("清引用", clear_users)
    assert document.delete_assembly(class_assembly_id) is True


def test_delete_assembly_rejects_type_definition_in_use() -> None:
    """自定义数据类型被参数引用时同样拒绝删除。"""
    from model.ast import DataType, Parameter, TypeDefinition

    document = ProjectDocument.create_default()
    document.create_code_file("辅助程序集", is_class=False)
    main_id = next(item.id for item in document.program.assemblies if not item.is_class)

    def add_type_and_parameter(program) -> None:
        main = next(item for item in program.assemblies if item.id == main_id)
        main.type_definitions.append(TypeDefinition(name="节点"))
        main.subroutines[0].parameters.append(
            Parameter(name="输入", type=DataType(name="节点", qualified_name=f"{main.name}.节点"))
        )

    document.commit_validated("加类型与参数", add_type_and_parameter)
    with pytest.raises(ValueError, match="仍被使用"):
        document.delete_assembly(main_id)
