"""项目历史、自动恢复与保存清理的一致性测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from model.ast import Assembly, Program, Statement, Subroutine
from state.document import ProjectDocument
from storage.project_store import ProjectStore


def _document() -> ProjectDocument:
    routine = Subroutine(name="启动", statements=[Statement(text="打印输出（1）")])
    return ProjectDocument(Program(name="恢复项目", assemblies=[Assembly(name="主程序集", subroutines=[routine])]))


def _rename(document: ProjectDocument, name: str) -> None:
    assert document.commit("重命名项目", lambda program: setattr(program, "name", name))


def test_autosave_roundtrip_restores_complete_program_and_clears_history(tmp_path):
    document = _document()
    document.path = tmp_path / "恢复项目.suproj"
    _rename(document, "草稿项目")
    routine_id = next(document.program.all_subroutines()).id

    recovery_path = document.autosave()
    assert recovery_path is not None
    payload = json.loads(recovery_path.read_text(encoding="utf-8"))
    assert payload["version"] == ProjectStore.VERSION

    _rename(document, "后续修改")
    assert document.load_autosave() is True

    assert document.program.name == "草稿项目"
    assert document.program.find_subroutine(routine_id) is not None
    assert document.dirty is True
    assert document.history.can_undo is False
    assert document.history.can_redo is False


def test_recovery_accepts_version_four_autosave_written_by_previous_release(tmp_path):
    """兼容上一版误用清单版本号写出的完整项目恢复副本。"""
    document = _document()
    document.path = tmp_path / "兼容恢复.suproj"
    recovery_path = document.autosave_path()
    assert recovery_path is not None
    recovery_path.write_text(
        json.dumps(
            {
                "format": ProjectStore.FORMAT,
                "version": ProjectStore.MANIFEST_VERSION,
                "program": document.program.to_dict(),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    assert document.load_autosave() is True
    assert document.program.name == "恢复项目"
    assert len(document.program.assemblies) == 1


def test_undo_and_redo_track_the_saved_checkpoint(tmp_path):
    document = _document()
    _rename(document, "已保存名称")
    document.save(tmp_path / "历史.suproj")
    assert document.dirty is False

    _rename(document, "未保存名称")
    assert document.dirty is True
    assert document.undo() is True
    assert document.program.name == "已保存名称"
    assert document.dirty is False
    assert document.redo() is True
    assert document.program.name == "未保存名称"
    assert document.dirty is True


def test_undo_to_initial_checkpoint_marks_new_document_clean():
    document = _document()
    _rename(document, "临时名称")

    assert document.undo() is True
    assert document.program.name == "恢复项目"
    assert document.dirty is False


def test_failed_autosave_write_preserves_previous_recovery_and_cleans_temporary(tmp_path, monkeypatch):
    document = _document()
    document.path = tmp_path / "恢复项目.suproj"
    _rename(document, "第一份草稿")
    recovery_path = document.autosave()
    assert recovery_path is not None
    previous = recovery_path.read_bytes()
    _rename(document, "第二份草稿")

    original_replace = Path.replace

    def fail_recovery_replace(source: Path, target: Path):
        if Path(target) == recovery_path:
            raise OSError("模拟恢复副本发布失败")
        return original_replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_recovery_replace)
    with pytest.raises(OSError, match="模拟恢复副本发布失败"):
        document.autosave()

    assert recovery_path.read_bytes() == previous
    assert not list(tmp_path.glob(".*.autosave.tmp-*"))


def test_successful_save_is_not_reported_failed_when_stale_recovery_cannot_be_removed(tmp_path, monkeypatch):
    document = _document()
    target = tmp_path / "恢复项目.suproj"
    document.path = target
    _rename(document, "待保存名称")
    recovery_path = document.autosave()
    assert recovery_path is not None

    original_unlink = Path.unlink

    def fail_recovery_unlink(path: Path, *args, **kwargs):
        if path == recovery_path:
            raise PermissionError("模拟恢复副本被占用")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_recovery_unlink)

    assert document.save() == target
    assert target.is_file()
    assert document.dirty is False
    assert document.has_autosave() is False


def test_save_as_cleans_recovery_from_the_previous_project_path(tmp_path):
    document = _document()
    original = tmp_path / "原项目.suproj"
    destination = tmp_path / "另存项目.suproj"
    document.path = original
    _rename(document, "待另存项目")
    recovery_path = document.autosave()
    assert recovery_path is not None and recovery_path.is_file()

    assert document.save(destination) == destination

    assert destination.is_file()
    assert not recovery_path.exists()
    assert document.path == destination
    assert document.dirty is False
