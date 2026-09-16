"""多文件项目保存发布、磁盘回滚与错误保真契约测试。"""

from __future__ import annotations

from pathlib import Path

import pytest

from model.ast import Assembly, CodeFile, Program, Statement, Subroutine
from state.document import ProjectDocument


def _document() -> ProjectDocument:
    assembly = Assembly(
        name="主程序集",
        subroutines=[Subroutine(name="启动", statements=[Statement(text="打印输出（1）")])],
    )
    code_file = CodeFile(name="入口", relative_path="src/入口.su", assembly_ids=[assembly.id])
    return ProjectDocument(Program(name="保存项目", assemblies=[assembly], code_files=[code_file]))


def _disk_files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".sulang-save-" not in path.as_posix()
    }


def _fail_manifest_publish(monkeypatch, target: Path) -> None:
    original_replace = Path.replace

    def fail_publish(source: Path, destination: Path):
        source_path = Path(source)
        destination_path = Path(destination)
        if (
            destination_path == target
            and ".sulang-save-" in source_path.as_posix()
            and "__backup__" not in source_path.parts
        ):
            raise OSError("模拟清单发布失败")
        return original_replace(source_path, destination_path)

    monkeypatch.setattr(Path, "replace", fail_publish)


def test_mid_publish_failure_restores_all_files_and_memory(tmp_path, monkeypatch):
    """后段发布失败时恢复全部旧字节，并删除本轮新增文件和暂存目录。"""
    document = _document()
    target = document.save(tmp_path / "保存项目.suproj")
    disk_before = _disk_files(tmp_path)
    document.create_code_file(relative_path="features/新增.su")
    document.program.assemblies[0].subroutines[0].statements[0].text = "打印输出（2）"
    memory_before = document.snapshot().to_dict()
    history_before = (
        len(document.history.past),
        len(document.history.future),
        document.path,
        document.dirty,
    )
    _fail_manifest_publish(monkeypatch, target)

    with pytest.raises(OSError, match="模拟清单发布失败"):
        document.save()

    assert _disk_files(tmp_path) == disk_before
    assert document.snapshot().to_dict() == memory_before
    assert (
        len(document.history.past),
        len(document.history.future),
        document.path,
        document.dirty,
    ) == history_before
    assert not (tmp_path / "features").exists()
    assert not list(tmp_path.glob(".保存项目.sulang-save-*"))


def test_publish_rejects_parent_symlink_that_escapes_project(tmp_path):
    """项目内目录链接不能把保存目标引向项目根目录之外。"""
    document = _document()
    project_root = tmp_path / "project"
    target = document.save(project_root / "保存项目.suproj")
    disk_before = _disk_files(project_root)
    outside = tmp_path / "outside"
    outside.mkdir()
    link = project_root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("当前环境不允许创建目录符号链接")
    document.create_code_file(relative_path="linked/逃逸.su")

    with pytest.raises(ValueError, match="保存目标路径超出项目目录"):
        document.save(target)

    assert not list(outside.iterdir())
    assert _disk_files(project_root) == disk_before
    assert not list(project_root.glob(".保存项目.sulang-save-*"))


def test_rollback_failure_keeps_original_error_and_recovery_material(tmp_path, monkeypatch):
    """回滚自身失败不能覆盖发布主异常，并必须保留可人工恢复的旧文件。"""
    document = _document()
    target = document.save(tmp_path / "保存项目.suproj")
    document.program.assemblies[0].subroutines[0].statements[0].text = "打印输出（2）"
    _fail_manifest_publish(monkeypatch, target)
    original_unlink = Path.unlink
    failed_once = False

    def fail_one_rollback_unlink(path: Path, *args, **kwargs):
        nonlocal failed_once
        candidate = Path(path)
        if candidate == tmp_path / "src" / "入口.su" and not failed_once:
            failed_once = True
            raise OSError("模拟回滚删除失败")
        return original_unlink(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_one_rollback_unlink)

    with pytest.raises(OSError, match="模拟清单发布失败") as captured:
        document.save()

    notes = getattr(captured.value, "__notes__", [])
    assert any("磁盘回滚未完全成功" in note and "模拟回滚删除失败" in note for note in notes)
    transaction_roots = list(tmp_path.glob(".保存项目.sulang-save-*"))
    assert len(transaction_roots) == 1
    assert (transaction_roots[0] / "__backup__" / "src" / "入口.su").is_file()
