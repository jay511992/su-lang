"""普通保存只发布本项目拥有且未发生外部冲突的源码。"""

import pytest

from services.project_service import ProjectService
from state.document import ProjectDocument
from storage.project_staging import staged_new_project


def test_independent_source_survives_conversion(tmp_path):
    source = tmp_path / "demo.su"
    source.write_text(ProjectDocument.create_default().read_source(), encoding="utf-8")
    original = source.read_bytes()
    ProjectService().open(source).save()
    assert source.read_bytes() == original


def test_export_does_not_replace_managed_source(tmp_path):
    document = ProjectDocument.create_default()
    document.save(tmp_path / "demo.suproj")
    target = tmp_path / document.program.code_files[0].relative_path
    before = target.read_bytes()
    with pytest.raises(ValueError, match="汇总源码"):
        document.save_source(target)
    assert target.read_bytes() == before


@pytest.mark.parametrize("change", ["edit", "delete", "manifest"])
def test_external_change_blocks_whole_save(tmp_path, change):
    project = ProjectDocument.create_default().save(tmp_path / "demo.suproj")
    document = ProjectDocument.load(project)
    document.commit("改名", lambda program: setattr(program, "name", "新版"))
    path = project if change == "manifest" else tmp_path / document.program.code_files[0].relative_path
    if change == "delete":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b"\nexternal")
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match="外部"):
        document.save()
    assert document.dirty
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}
    document.save(tmp_path / "copy" / "demo.suproj")


def test_first_save_preserves_unmanaged_file(tmp_path):
    document = ProjectDocument.create_default()
    path = tmp_path / document.program.code_files[0].relative_path
    path.write_bytes(b"unmanaged")
    with pytest.raises(ValueError, match="外部"):
        document.save(tmp_path / "demo.suproj")
    assert path.read_bytes() == b"unmanaged"


def test_two_documents_cannot_overwrite_each_other(tmp_path):
    first = ProjectDocument.create_default()
    project = first.save(tmp_path / "demo.suproj")
    second = ProjectDocument.load(project)
    first.program.name = "更新"
    first.save()
    with pytest.raises(ValueError, match="外部"):
        second.save()
    assert ProjectDocument.load(project).program.name == "更新"


def test_module_import_respects_external_edits(tmp_path):
    document = ProjectDocument.create_default()
    document.save(tmp_path / "demo.suproj")
    path = tmp_path / document.code_file_for_kind("globals").relative_path
    path.write_bytes(b"external")
    with pytest.raises(ValueError, match="外部"):
        document.publish_module_sources(tmp_path, [("new.su", "new"), (path.name, "imported")])
    assert not (tmp_path / "new.su").exists()
    assert path.read_bytes() == b"external"


def test_undo_cleans_own_draft_only(tmp_path):
    first = ProjectDocument.create_default()
    project = first.save(tmp_path / "demo.suproj")
    first.commit("修改", lambda p: setattr(p, "name", "草稿"))
    path = first.autosave()
    assert first.undo() and not path.exists()
    assert first.redo()
    first.autosave()
    other = ProjectDocument.load(project)
    other.commit("修改", lambda p: setattr(p, "name", "另一个窗口"))
    other_path = other.autosave()
    assert other_path != path
    original = other_path.read_bytes()
    assert first.undo()
    assert not path.exists()
    assert other_path.read_bytes() == original


def test_reverting_changes_ignores_session_and_clears_draft(tmp_path):
    document = ProjectDocument.create_default()
    document.save(tmp_path / "demo.suproj")
    original = document.program.name
    document.set_workspace_session({"active": "main"})
    document.commit("改名", lambda p: setattr(p, "name", "草稿"))
    path = document.autosave()
    document.commit("改回", lambda p: setattr(p, "name", original))
    assert not document.dirty and not path.exists()


@pytest.mark.parametrize("existing", [False, True])
def test_failed_import_can_retry_and_publish(tmp_path, existing):
    target = tmp_path / "demo" / "demo.suproj"
    if existing:
        target.parent.mkdir()
    with pytest.raises(OSError, match="模拟"), staged_new_project(target) as staged:
        (staged.parent / "asset").write_bytes(b"resource")
        raise OSError("模拟清单失败")
    assert target.parent.exists() == existing
    assert not list(tmp_path.glob(".sulang-import-*"))
    with staged_new_project(target) as staged:
        ProjectDocument.create_default().save(staged)
        assert not target.exists()
    document = ProjectDocument.load(target)
    document.save()


def test_staged_import_preserves_files_created_during_import(tmp_path):
    target = tmp_path / "demo" / "demo.suproj"
    with pytest.raises(OSError), staged_new_project(target) as staged:
        ProjectDocument.create_default().save(staged)
        target.parent.mkdir()
        (target.parent / "other").write_bytes(b"user")
    assert (target.parent / "other").read_bytes() == b"user"
    assert not target.exists()


def test_external_change_while_staging_rolls_back(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    project = document.save(tmp_path / "demo.suproj")
    source = tmp_path / document.program.code_files[0].relative_path
    original = source.read_bytes()
    document.program.assemblies[0].subroutines[0].remark = "本地修改"
    replace = type(project).replace

    def edit_manifest(path, destination):
        result = replace(path, destination)
        if destination == source:
            project.write_bytes(b"external")
        return result

    monkeypatch.setattr(type(project), "replace", edit_manifest)
    with pytest.raises(ValueError, match="外部"):
        document.save()
    assert source.read_bytes() == original
    assert project.read_bytes() == b"external"


def test_unchanged_source_modified_during_manifest_write(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    target = document.save(tmp_path / "demo.suproj")
    manifest = target.read_bytes()
    source = tmp_path / document.program.code_files[0].relative_path
    save = document.store.save_manifest

    def change_source(program, path):
        source.write_bytes(b"external")
        return save(program, path)

    document.program.name = "改名"
    monkeypatch.setattr(document.store, "save_manifest", change_source)
    with pytest.raises(ValueError, match="外部"):
        document.save()
    assert target.read_bytes() == manifest
    assert source.read_bytes() == b"external"
