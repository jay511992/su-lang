from pathlib import Path

import pytest

import storage.atomic_file as atomic_file_module
from model.ast import Program
from storage.project_store import ProjectStore
from storage.source_file_store import SourceFileStore


def _reject_replace(monkeypatch, target: Path) -> None:
    original = atomic_file_module.os.replace

    def replace(source, destination):
        if Path(destination) == target:
            raise OSError("模拟原子替换失败")
        return original(source, destination)

    monkeypatch.setattr(atomic_file_module.os, "replace", replace)


def test_source_write_failure_keeps_old_content_and_cleans_temporary(tmp_path, monkeypatch):
    """源码替换失败时保留旧文件，且不留下唯一临时文件。"""
    target = tmp_path / "main.su"
    target.write_text("旧内容", encoding="utf-8")
    _reject_replace(monkeypatch, target)

    with pytest.raises(OSError, match="模拟原子替换失败"):
        SourceFileStore().write(target, "新内容")

    assert target.read_text(encoding="utf-8") == "旧内容"
    assert not list(tmp_path.glob(".main.su.tmp-*"))


def test_project_write_failure_keeps_old_content_and_cleans_temporary(tmp_path, monkeypatch):
    """项目清单替换失败时也复用同一清理规则。"""
    target = tmp_path / "demo.suproj"
    store = ProjectStore()
    store.save_manifest(Program.create_default(), target)
    old_content = target.read_bytes()
    _reject_replace(monkeypatch, target)

    with pytest.raises(OSError, match="模拟原子替换失败"):
        store.save_manifest(Program.create_default(), target)

    assert target.read_bytes() == old_content
    assert not list(tmp_path.glob(".demo.suproj.tmp-*"))
