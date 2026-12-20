"""验证事务序列化优化后的撤销、脏标记与失败回滚。"""

import pytest

from state.document import ProjectDocument


def test_save_reuses_isolated_published_snapshot(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    snapshots = []
    snapshot = document.snapshot

    def capture():
        snapshots.append(snapshot())
        return snapshots[-1]

    monkeypatch.setattr(document, "snapshot", capture)
    document.save(tmp_path / "demo.suproj")
    assert len(snapshots) == 1
    assert document._clean_program is snapshots[0]
    document.program.assemblies[0].name = "未保存"
    assert document._clean_program.assemblies[0].name != "未保存"


def test_build_configuration_preserves_extensions_through_save_and_undo(tmp_path):
    program = ProjectDocument.create_default().program
    raw_config = {
        "platform": "x64", "compiler": "custom.exe", "auto_toolchain": False, "output_dir": ".sulang/generated/cpp",
        "environment": {"EXAMPLE": "old"}, "arguments": ["old"], "future_field": {"version": 2},
    }
    program.metadata.update(build_configuration=raw_config, plugin_extension={"value": 3})
    project = ProjectDocument(program).save(tmp_path / "current.suproj")
    document = ProjectDocument.load(project)
    config = document.get_build_configuration()
    assert (config.platform, config.output_dir, config.auto_toolchain) == ("x64", ".sulang/generated/cpp", False)

    config.environment["EXAMPLE"] = "updated"
    config.arguments.append("updated")
    assert document.program.metadata["build_configuration"] == raw_config
    assert document.set_build_configuration(config)
    assert document.undo()
    assert document.program.metadata["build_configuration"] == raw_config
    assert document.redo()
    saved = document.save(tmp_path / "updated.suproj")
    reloaded = ProjectDocument.load(saved)
    assert reloaded.get_build_configuration() == config
    assert reloaded.program.metadata["build_configuration"]["future_field"] == {"version": 2}
    assert reloaded.program.metadata["plugin_extension"] == {"value": 3}


def test_commit_preserves_history_and_clean_checkpoint():
    document = ProjectDocument.create_default()
    document._mark_clean()
    original = document.program.name
    before = document.program
    assert document.commit("改名", lambda program: setattr(program, "name", "changed"))
    assert before.name == original
    assert document.dirty
    assert not document.commit("重复改名", lambda program: setattr(program, "name", "changed"))
    assert len(document.history.past) == 1
    assert document.undo()
    assert document.program.name == original
    assert not document.dirty
    assert document.redo()
    assert document.program.name == "changed"
    assert document.dirty
    assert document.commit("恢复名称", lambda program: setattr(program, "name", original))
    assert not document.dirty


def test_failed_commit_keeps_document_and_history():
    document = ProjectDocument.create_default()
    before = document.program
    dirty = document.dirty

    def fail(program):
        program.name = "failed"
        raise ValueError("拒绝提交")

    with pytest.raises(ValueError, match="拒绝提交"):
        document.commit("失败操作", fail)
    assert document.program is before
    assert document.dirty == dirty
    assert not document.history.past


def test_history_isolated_from_direct_metadata_and_snapshot_mutations():
    document = ProjectDocument.create_default()
    document.commit("名称", lambda program: setattr(program, "name", "changed"))
    document.program.metadata["nested"] = {"items": [1]}
    entry = document.history.past[-1]
    exposed = entry.after
    exposed.name = "corrupted"
    assert entry.after.name == "changed"
    assert document.undo()
    assert "nested" not in document.program.metadata
    assert document.redo()
    assert document.program.metadata["nested"] == {"items": [1]}


def test_history_shares_only_unchanged_serialized_subtrees():
    document = ProjectDocument.create_default()
    document.commit("名称", lambda program: setattr(program, "name", "changed"))
    document.commit("描述", lambda program: setattr(program, "description", "description"))
    first, second = document.history.past
    assert first._after is second._before
    assert first._before["assemblies"] is second._after["assemblies"]


def test_workspace_session_does_not_mark_document_dirty():
    """切换工作区标签只更新会话，不应把项目标记为未保存。"""
    document = ProjectDocument.create_default()
    assert not document.dirty
    assert document.set_workspace_session({"active": "主.su"})
    assert not document.dirty
    # 真实项目改动仍需触发脏标记。
    document.program.name = "改名"
    document._refresh_dirty_state()
    assert document.dirty
