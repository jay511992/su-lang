"""验证事务序列化优化后的撤销、脏标记与失败回滚。"""

import pytest

from state.document import ProjectDocument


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
