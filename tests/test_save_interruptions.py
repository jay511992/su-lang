"""保存中断时必须保留源码、内存状态及必要的恢复材料。"""

from pathlib import Path

import pytest

from state.document import ProjectDocument


@pytest.mark.parametrize("interruption", [KeyboardInterrupt, SystemExit, OSError])
@pytest.mark.parametrize("phase", ["backup", "source", "manifest"])
def test_interrupted_save_restores_files_and_document(tmp_path, monkeypatch, interruption, phase):
    document = ProjectDocument.create_default()
    target = tmp_path / "project.suproj"
    document.save(target)
    originals = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    document.program.metadata["source_format"] = "legacy"
    # 未变化源码不再发布；必须修改正文后才能注入源码发布中断。
    document.program.assemblies[0].subroutines[0].remark = "待保存的修改"
    document.dirty = True
    before = document.program.to_dict()
    original_replace = Path.replace
    interrupted = False

    def replace(source, destination):
        nonlocal interrupted
        destination = Path(destination)
        in_stage = ".sulang-save-" in str(source)
        publishing = in_stage and "__backup__" not in source.parts and destination.parent == tmp_path
        if not interrupted:
            if phase == "backup" and "__backup__" in destination.parts:
                # 模拟文件系统已移动旧文件、随后才向调用方报告中断。
                interrupted = True
                original_replace(source, destination)
                raise interruption("备份阶段中断")
            if publishing and source.suffix == (".su" if phase == "source" else ".suproj"):
                interrupted = True
                raise interruption("发布阶段中断")
        return original_replace(source, destination)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(interruption):
        document.save(target)

    assert interrupted
    assert {path: path.read_bytes() for path in originals} == originals
    assert document.program.to_dict() == before
    assert document.path == target
    assert document.dirty
    assert not list(tmp_path.glob(".*.sulang-save-*"))


@pytest.mark.parametrize("recovery_error", [PermissionError, KeyboardInterrupt, SystemExit])
def test_interrupted_save_keeps_backup_when_rollback_fails(tmp_path, monkeypatch, recovery_error):
    document = ProjectDocument.create_default()
    target = tmp_path / "project.suproj"
    document.save(target)
    document.program.assemblies[0].subroutines[0].remark = "待保存的修改"
    original_replace = Path.replace
    interrupted_source = None

    def replace(source, destination):
        nonlocal interrupted_source
        destination = Path(destination)
        if "__backup__" in source.parts:
            raise recovery_error("恢复过程失败或中断")
        if ".sulang-save-" in str(source) and source.suffix == ".su" and destination.parent == tmp_path:
            interrupted_source = destination
            raise KeyboardInterrupt("发布中断")
        return original_replace(source, destination)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(KeyboardInterrupt, match="发布中断") as failure:
        document.save(target)

    stages = list(tmp_path.glob(".*.sulang-save-*"))
    assert len(stages) == 1
    assert interrupted_source is not None
    assert (stages[0] / "__backup__" / interrupted_source.name).is_file()
    assert "恢复材料保留" in "\n".join(getattr(failure.value, "__notes__", ())) + str(failure.value)


def test_interrupted_aggregate_removal_restores_all_files(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    target = tmp_path / "project.suproj"
    document.save(target, write_source_sidecar=True)
    originals = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    original_replace = Path.replace

    def replace(source, destination):
        result = original_replace(source, destination)
        if source == target.with_suffix(".su"):
            raise KeyboardInterrupt("移除汇总文件后中断")
        return result

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(KeyboardInterrupt):
        document.save(target)

    assert {path: path.read_bytes() for path in originals} == originals
    assert not list(tmp_path.glob(".*.sulang-save-*"))


def test_successful_save_round_trip(tmp_path):
    document = ProjectDocument.create_default()
    target = tmp_path / "project.suproj"
    document.save(target)

    restored = ProjectDocument.load(target)
    assert restored.read_source() == document.read_source()
    # 解析阶段会补充源码行映射并规范化可执行调用文本；源码往返才是
    # 项目保存接口对外承诺的稳定结果。
    assert not restored.dirty


def test_atomic_write_retains_original_error_when_cleanup_fails(tmp_path, monkeypatch):
    target = tmp_path / "draft.txt"
    target.write_text("原文", encoding="utf-8")
    original_write = Path.write_text

    def fail_write(path, text, **kwargs):
        original_write(path, text, **kwargs)
        raise OSError("原始写入失败")

    def fail_cleanup(path, **kwargs):
        raise PermissionError("临时文件被占用")

    monkeypatch.setattr(Path, "write_text", fail_write)
    monkeypatch.setattr(Path, "unlink", fail_cleanup)
    with pytest.raises(OSError, match="原始写入失败"):
        ProjectDocument._atomic_write(target, "新文")
    assert target.read_text(encoding="utf-8") == "原文"
