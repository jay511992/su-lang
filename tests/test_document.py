"""state.document 的事务提交、撤销重做与断点绑定契约测试。"""

from pathlib import Path

import pytest

from model.ast import Assembly, ModuleReference, Program
from state.document import ProjectDocument


def _document() -> ProjectDocument:
    return ProjectDocument(Program(name="示例", assemblies=[Assembly(name="程序集1")]))


def test_commit_rolls_back_on_error():
    document = _document()
    before = document.snapshot().to_dict()

    def failing(program):
        program.name = "被修改"
        raise ValueError("模拟失败")

    try:
        document.commit("失败操作", failing)
    except ValueError:
        pass

    assert document.snapshot().to_dict() == before


def test_commit_records_history_and_undo_redo():
    document = _document()

    def rename(program):
        program.name = "新名字"

    assert document.commit("重命名", rename) is True
    assert document.program.name == "新名字"
    assert document.undo() is True
    assert document.program.name == "示例"
    assert document.redo() is True
    assert document.program.name == "新名字"


def test_commit_validated_rejects_invalid_name():
    document = _document()

    def bad(program):
        program.name = "1无效"

    try:
        document.commit_validated("非法名称", bad)
    except ValueError:
        pass
    else:
        raise AssertionError("非法名称必须被拒绝")

    assert document.program.name == "示例"


def test_breakpoints_normalized_on_set():
    document = _document()
    file_id = document.program.code_files[0].id
    document.set_debug_breakpoints([
        {"file_id": file_id, "line": 3},
        {"file_id": file_id, "line": 0},
    ])

    items = document.get_debug_breakpoints()
    assert len(items) == 1
    assert items[0]["line"] == 3


def test_get_debug_breakpoints_returns_independent_copy():
    document = _document()
    file_id = document.program.code_files[0].id
    document.set_debug_breakpoints([{"file_id": file_id, "line": 3}])

    items = document.get_debug_breakpoints()
    items[0]["line"] = 99
    assert document.get_debug_breakpoints()[0]["line"] == 3


def test_failed_save_validation_restores_format_path_and_dirty_state(tmp_path):
    """验证保存校验失败不会提前改变源码格式、路径或修改状态。"""
    document = _document()
    document.program.name = "1非法项目名"
    document.dirty = True
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="项目校验失败"):
        document.save(tmp_path / "失败.suproj")

    assert document.snapshot().to_dict() == before
    assert document.path is None
    assert document.dirty is True
    assert not (tmp_path / "失败.suproj").exists()


def test_failed_disk_save_restores_memory_and_removes_staging(tmp_path, monkeypatch):
    """验证磁盘发布失败时恢复内存状态并清理本次暂存目录。"""
    document = _document()
    document.dirty = True
    before = document.snapshot().to_dict()

    def fail_manifest(_program, _path):
        raise OSError("模拟清单写入失败")

    monkeypatch.setattr(document.store, "save_manifest", fail_manifest)
    with pytest.raises(OSError, match="模拟清单写入失败"):
        document.save(tmp_path / "失败.suproj")

    assert document.snapshot().to_dict() == before
    assert document.path is None
    assert document.dirty is True
    assert not list(tmp_path.glob(".失败.sulang-save-*"))


def test_save_staging_path_does_not_use_untrusted_program_id(tmp_path):
    """验证损坏或外部项目 ID 不能控制保存暂存目录。"""
    document = _document()
    document.program.id = "../越界目录"

    saved = document.save(tmp_path / "安全.suproj")

    assert saved.is_file()
    assert not (tmp_path.parent / "越界目录").exists()
    assert not list(tmp_path.glob(".安全.sulang-save-*"))


def test_module_reference_update_supports_runtime_files_and_is_atomic():
    """验证运行时文件可更新，未知字段或错误类型不会部分写入。"""
    document = _document()
    reference_id = document.add_module_reference("网络库")

    assert document.update_module_reference(
        reference_id,
        {"runtime_files": ["runtime/net.dll"], "remark": "运行时依赖"},
    ) is True
    reference = document.program.module_references[0]
    assert reference.runtime_files == ["runtime/net.dll"]
    assert reference.remark == "运行时依赖"
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="不支持的模块引用字段"):
        document.update_module_reference(reference_id, {"name": "被修改", "enabled": False})
    assert document.snapshot().to_dict() == before

    with pytest.raises(ValueError, match="字符串列表"):
        document.update_module_reference(reference_id, {"runtime_files": "net.dll"})
    assert document.snapshot().to_dict() == before


def test_module_reference_add_with_all_values_is_atomic():
    """验证新增引用一次提交全部字段，非法输入不会留下占位引用。"""
    document = _document()
    values = {
        "name": "网络库",
        "kind": "dynamic_library",
        "path": "lib/network",
        "include_dirs": ["include"],
        "library_dirs": ["lib"],
        "libraries": ["network"],
        "compile_definitions": ["NETWORK_ENABLED"],
        "headers": ["include/network.hpp"],
        "runtime_files": ["runtime/network.dll"],
        "remark": "网络运行库",
    }

    reference_id = document.add_module_reference("网络库", values=values)

    reference = document.program.module_references[0]
    assert reference.id == reference_id
    assert reference.name == "网络库"
    assert reference.kind == "dynamic_library"
    assert reference.headers == ["include/network.hpp"]
    assert reference.runtime_files == ["runtime/network.dll"]
    assert reference.remark == "网络运行库"
    before = document.snapshot().to_dict()

    with pytest.raises(ValueError, match="字符串列表"):
        document.add_module_reference("错误库", values={"runtime_files": "network.dll"})
    assert document.snapshot().to_dict() == before


def test_module_reference_batch_add_is_atomic_and_keeps_support_library_identity():
    document = _document()
    references = [
        ModuleReference(name="基础库", module_id="base", module_version="1.0.0"),
        ModuleReference(name="网络库", module_id="network", module_version="2.0.0"),
    ]

    ids = document.add_module_references(references)

    assert len(ids) == 2
    assert [item.module_id for item in document.program.module_references] == ["base", "network"]
    before = document.snapshot().to_dict()
    with pytest.raises(ValueError, match="已经加入项目"):
        document.add_module_references([
            ModuleReference(name="重复", module_id="base", module_version="1.0.0")
        ])
    assert document.snapshot().to_dict() == before


def test_module_reference_compatibility_fields_roundtrip():
    """支持库兼容性约束随项目引用保存，避免重开项目后失效。"""
    original = ModuleReference(
        name="兼容库",
        module_id="compat",
        module_version="2.0.0",
        module_api_version="1.0.0",
        module_ide_version=">=0.1,<1.0",
        module_manifest_version=2,
        module_abi="msvc",
        module_systems=["windows-x64"],
        module_toolchains=["msvc"],
        module_configurations=["Release"],
    )

    restored = ModuleReference.from_dict(original.to_dict())

    assert restored.to_dict() == original.to_dict()


def test_missing_reference_or_cpp_embed_delete_fails_explicitly():
    """验证删除已失效对象不会伪装成成功事务。"""
    document = _document()
    code_file_id = document.program.code_files[0].id

    with pytest.raises(KeyError, match="找不到模块引用"):
        document.remove_module_reference("missing")
    with pytest.raises(ValueError, match="启用状态必须是布尔值"):
        document.set_module_reference_enabled("missing", 1)
    with pytest.raises(KeyError, match=r"找不到 C\+\+ 嵌入"):
        document.remove_cpp_embed(code_file_id, "missing")


def test_source_path_rejects_project_escape(tmp_path):
    """验证代码文件路径即使由损坏项目数据注入也不能逃出项目目录。"""
    document = _document()
    code_file = document.program.code_files[0]
    code_file.relative_path = "../外部.su"

    with pytest.raises(ValueError, match="必须位于项目目录内"):
        document.source_path_for_code_file(code_file.id, Path(tmp_path))
