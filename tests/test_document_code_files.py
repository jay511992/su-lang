"""代码文件路径、事务回滚与撤销重做契约测试。"""

from __future__ import annotations

import pytest

from model.ast import Assembly, CodeFile, Program, Statement, Subroutine
from state.document import ProjectDocument


def _nested_document() -> ProjectDocument:
    statement = Statement(text="打印输出（1）")
    assembly = Assembly(name="主程序集", subroutines=[Subroutine(name="启动", statements=[statement])])
    code_file = CodeFile(name="入口", relative_path=r"src\入口.su", assembly_ids=[assembly.id])
    return ProjectDocument(Program(name="路径项目", assemblies=[assembly], code_files=[code_file]))


def _history_state(document: ProjectDocument) -> tuple[int, int]:
    return len(document.history.past), len(document.history.future)


def test_create_code_file_normalizes_separator_and_suffix():
    document = _nested_document()

    code_file_id = document.create_code_file(relative_path=r"modules\网络.e")

    code_file = document.get_code_file(code_file_id)
    assert code_file.name == "网络"
    assert code_file.relative_path == "modules/网络.su"


def test_create_code_file_rejects_case_insensitive_path_conflict_atomically():
    document = _nested_document()
    before = document.snapshot().to_dict()
    history_before = _history_state(document)

    with pytest.raises(ValueError, match="路径重复"):
        document.create_code_file(relative_path="SRC/入口.su")

    assert document.snapshot().to_dict() == before
    assert _history_state(document) == history_before


@pytest.mark.parametrize("name", ["坏:名称", "CON", "CON.txt", "../越界", "尾点."])
def test_rename_code_file_rejects_invalid_name_without_mutation(name):
    document = _nested_document()
    code_file_id = document.program.code_files[0].id
    before = document.snapshot().to_dict()
    history_before = _history_state(document)

    with pytest.raises(ValueError):
        document.rename_code_file(code_file_id, name)

    assert document.snapshot().to_dict() == before
    assert _history_state(document) == history_before


def test_rename_code_file_keeps_parent_and_uses_posix_path():
    document = _nested_document()
    code_file_id = document.program.code_files[0].id

    assert document.rename_code_file(code_file_id, "新入口.su") is True

    code_file = document.get_code_file(code_file_id)
    assert code_file.name == "新入口"
    assert code_file.relative_path == "src/新入口.su"


def test_rename_code_file_rejects_duplicate_name_and_path_atomically():
    document = _nested_document()
    other_id = document.create_code_file(relative_path="other/工具.su")
    document.history.clear()
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="名称重复"):
        document.rename_code_file(other_id, "入口")

    assert document.snapshot().to_dict() == before
    assert _history_state(document) == (0, 0)


@pytest.mark.parametrize(
    "folder",
    ["../外部", "/绝对目录", "C:/绝对目录", "CON", "坏?目录", "控制\t目录"],
)
def test_move_code_file_rejects_unsafe_folder_without_mutation(folder):
    document = _nested_document()
    code_file_id = document.program.code_files[0].id
    before = document.snapshot().to_dict()
    history_before = _history_state(document)

    with pytest.raises(ValueError):
        document.move_code_file(code_file_id, folder)

    assert document.snapshot().to_dict() == before
    assert _history_state(document) == history_before


def test_move_code_file_rejects_case_insensitive_conflict_atomically():
    document = _nested_document()
    moved_id = document.create_code_file(relative_path="other/工具.su")
    conflict_id = document.create_code_file(relative_path="TARGET/占位.su")
    document.get_code_file(conflict_id).relative_path = "TARGET/工具.su"
    document.history.clear()
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="路径重复"):
        document.move_code_file(moved_id, "target")

    assert document.snapshot().to_dict() == before
    assert _history_state(document) == (0, 0)


def test_move_code_file_supports_nested_folder_root_undo_and_redo():
    document = _nested_document()
    code_file = document.program.code_files[0]
    assembly_ids = list(code_file.assembly_ids)
    statement_id = document.program.assemblies[0].subroutines[0].statements[0].id
    line = document.get_statement_line_ranges(code_file.id)[statement_id][0]
    document.set_debug_breakpoints([{
        "file_id": code_file.id,
        "line": line,
        "statement_id": statement_id,
        "enabled": True,
    }])
    document.history.clear()
    breakpoints = document.get_debug_breakpoints()

    assert document.move_code_file(code_file.id, r"features\core") is True
    assert document.get_code_file(code_file.id).relative_path == "features/core/入口.su"
    assert document.get_code_file(code_file.id).assembly_ids == assembly_ids
    assert document.get_debug_breakpoints() == breakpoints

    assert document.undo() is True
    assert document.get_code_file(code_file.id).relative_path == r"src\入口.su"
    assert document.get_debug_breakpoints() == breakpoints
    assert document.redo() is True
    assert document.get_code_file(code_file.id).relative_path == "features/core/入口.su"
    assert document.get_debug_breakpoints() == breakpoints

    assert document.move_code_file(code_file.id, "") is True
    assert document.get_code_file(code_file.id).relative_path == "入口.su"
    assert document.move_code_file(code_file.id, "") is False


def test_rename_source_folder_updates_nested_files_and_folder_index():
    """重命名源码目录时同步更新子目录和代码文件相对路径。"""
    document = _nested_document()
    document.program.metadata["source_folders"] = ["src", "src/子目录"]
    nested_id = document.create_code_file(relative_path="src/子目录/工具.su")
    document.history.clear()

    target = document.rename_source_folder("src", "源码")

    assert target == "源码"
    assert document.program.metadata["source_folders"] == ["源码", "源码/子目录"]
    assert document.program.code_files[0].relative_path == "源码/入口.su"
    assert document.get_code_file(nested_id).relative_path == "源码/子目录/工具.su"
    assert document.undo()
    assert document.program.code_files[0].relative_path == r"src\入口.su"


def test_remove_source_folder_only_accepts_empty_leaf_folder():
    """项目索引只能移除不含子目录和源码文件的空目录。"""
    document = _nested_document()
    document.program.metadata["source_folders"] = ["src", "空目录"]

    assert document.remove_empty_source_folder("空目录")
    assert document.program.metadata["source_folders"] == ["src"]

    with pytest.raises(ValueError, match="空文件夹"):
        document.remove_empty_source_folder("src")


def test_system_declaration_files_cannot_be_renamed_moved_or_removed():
    assembly = Assembly(name="主程序集")
    document = ProjectDocument(Program(
        name="拆分项目",
        assemblies=[assembly],
        metadata={"split_declaration_files": True},
    ))
    declaration = document.code_file_for_kind("globals")
    assert declaration is not None

    with pytest.raises(ValueError, match="不能重命名"):
        document.rename_code_file(declaration.id, "其他名称")
    with pytest.raises(ValueError, match="不能移动"):
        document.move_code_file(declaration.id, "src")
    with pytest.raises(ValueError, match="不能从项目移除"):
        document.remove_code_file(declaration.id)
