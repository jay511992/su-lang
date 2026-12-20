"""项目目录互斥与多窗口恢复的行为约束。"""

import subprocess
import sys

import pytest

from state.document import ProjectDocument
from storage.project_lock import project_write_lock


@pytest.mark.parametrize("case", ["正文", "错误指令", "并发修改", "清空"])
def test_pending_body_recovery_keeps_active_editor_unchanged(qtbot, tmp_path, case):
    from PySide6.QtWidgets import QTabWidget, QWidget

    from services.recovery_service import RecoveryService
    from state.structure_editor import SubroutineEditor
    from ui.recovery_inputs import pending_edits
    from ui.subroutine_body_editor import PlainBodyEditor

    document = ProjectDocument.create_default()
    path = document.save(tmp_path / "demo.suproj")
    routine = document.program.assemblies[0].subroutines[0]
    tabs = QTabWidget()
    qtbot.addWidget(tabs)
    page = QWidget()
    tabs.addTab(page, "代码")
    editor = PlainBodyEditor(SubroutineEditor(document, routine.id))
    editor.setParent(page)
    source = {"错误指令": ".不存在的指令", "清空": ""}.get(case, "输出调试文本 (42)")
    editor.setPlainText(source)
    if case == "并发修改":
        routine.statements[0].text = "返回 (10)"
    before = document.program.to_dict()
    RecoveryService().save(document, pending_edits(tabs))
    assert document.program.to_dict() == before
    assert not document.history.past and not document.dirty
    assert editor.pending_source() == source
    recovered = ProjectDocument.load(path)
    assert recovered.load_autosave()
    restored = SubroutineEditor(recovered, routine.id).read_body()
    if case in {"并发修改", "错误指令"}:
        assert source in recovered.recovered_inputs[0]
        assert restored == editor.commands.read_body()
    else:
        assert not recovered.recovered_inputs
        assert restored == source
    editor.stop_deferred_updates()


@pytest.mark.parametrize("action", ["保存", "放弃", "删除原稿"])
def test_recovery_is_durable_before_next_timer(tmp_path, action):
    author = ProjectDocument.create_default()
    path = author.save(tmp_path / "demo.suproj")
    author.commit("改名", lambda p: setattr(p, "name", "待恢复"))
    original = author.autosave(pending=("手动修正",))
    first, second = ProjectDocument.load(path), ProjectDocument.load(path)
    selected = first.recovery_candidates()[0]
    assert first.load_autosave(selected) and second.load_autosave(selected)
    if action == "保存":
        first.save()
    elif action == "放弃":
        first.discard_owned_draft()
    else:
        author.clear_autosave(selected)
    assert not original.exists()
    reopened = ProjectDocument.load(path)
    copy = next(item for item in reopened.recovery_candidates() if item.path == second.autosave_path())
    assert reopened.load_autosave(copy)
    assert reopened.program.name == "待恢复"
    assert reopened.recovered_inputs == ["手动修正"]


def test_undo_to_clean_state_keeps_unmerged_recovery_text(tmp_path):
    author = ProjectDocument.create_default()
    path = author.save(tmp_path / "demo.suproj")
    # 从磁盘载入相同的源码位置和规范化字段，确保正文与保存点完全一致。
    ProjectDocument.load(path).autosave(pending=("未提交正文",))
    opened = ProjectDocument.load(path)
    assert opened.load_autosave()
    opened.commit("改名", lambda p: setattr(p, "name", "临时名称"))
    assert opened.undo() and not opened.dirty
    assert opened.recovered_inputs == ["未提交正文"]
    assert opened.autosave().is_file()
    opened.save()
    assert not opened.has_autosave()


def test_failed_recovery_copy_preserves_state_and_original(tmp_path, monkeypatch):
    author = ProjectDocument.create_default()
    path = author.save(tmp_path / "demo.suproj")
    author.commit("改名", lambda p: setattr(p, "name", "未保存"))
    original = author.autosave()
    opened = ProjectDocument.load(path)
    selected = opened.recovery_candidates()[0]
    before = opened.program.to_dict()

    def fail(*_):
        raise OSError("磁盘已满")

    monkeypatch.setattr(opened, "_atomic_write", fail)
    with pytest.raises(OSError, match="磁盘已满"):
        opened.load_autosave(selected)
    assert opened.program.to_dict() == before and not opened.dirty
    assert original.is_file() and not opened.autosave_path().exists()
    author.clear_autosave(selected)
    with pytest.raises(ValueError, match="更新"):
        opened.load_autosave(selected)


@pytest.mark.parametrize("invalid", ["", ".非法指令", "返回 (42)"])
def test_batch_body_validation_isolates_invalid_input(tmp_path, monkeypatch, invalid):
    from model.ast import Subroutine
    from services.recovery_service import BodyDraft, RecoveryService
    from state.structure_editor import SubroutineEditor

    document = ProjectDocument.create_default()
    routines = [Subroutine(name=f"过程{i}") for i in range(4)]
    document.program.assemblies[0].subroutines.extend(routines)
    path = document.save(tmp_path / "demo.suproj")
    edits = tuple(BodyDraft("代码", routine.id, "", invalid if invalid and i == 1 else f"' 正文{i}", True)
                  for i, routine in enumerate(routines))
    validations = []
    original = ProjectDocument.validate_edit

    def capture(self, previous, candidate):
        validations.append(candidate)
        return original(self, previous, candidate)

    monkeypatch.setattr(ProjectDocument, "validate_edit", capture)
    monkeypatch.setattr(document, "snapshot", lambda: pytest.fail("纯正文恢复不应重建整个项目"))
    RecoveryService().save(document, edits)
    assert len(validations) == 1
    assert not document.dirty and not document.history.past
    opened = ProjectDocument.load(path)
    assert opened.load_autosave()
    for i, routine in enumerate(routines):
        assert not routine.statements
        expected = "" if invalid and i == 1 else f"' 正文{i}"
        assert SubroutineEditor(opened, routine.id).read_body() == expected
    assert len(opened.recovered_inputs) == int(bool(invalid))
    if invalid:
        assert invalid in opened.recovered_inputs[0]


def test_body_recovery_migrates_line_breakpoint_only_in_copy(tmp_path):
    from services.recovery_service import BodyDraft, RecoveryService
    from state.structure_editor import SubroutineEditor

    document = ProjectDocument.create_default()
    path = document.save(tmp_path / "demo.suproj")
    routine = document.program.assemblies[0].subroutines[0]
    statement = routine.statements[0]
    file_id = document.program.code_files[0].id
    line = document.get_statement_line_ranges(file_id)[statement.id][0]
    document.program.metadata["debug_breakpoints"] = [{"file_id": file_id, "line": line}]
    before = document.program.to_dict()
    baseline = SubroutineEditor(document, routine.id).read_body()
    edit = BodyDraft("代码", routine.id, baseline, "' 新增一行\n" + baseline, True)
    RecoveryService().save(document, (edit,))
    assert document.program.to_dict() == before
    opened = ProjectDocument.load(path)
    assert opened.load_autosave()
    point, = opened.get_debug_breakpoints()
    assert point["statement_id"] == statement.id and point["line"] == line + 1
    assert opened.get_subroutine(routine.id).statements[1].id == statement.id
    opened.save()
    reopened = ProjectDocument.load(path)
    assert reopened.get_subroutine(routine.id).statements[1].id == statement.id
    assert reopened.debug_breakpoint_line(point) == line + 1


def test_mixed_recovery_preserves_order_and_uses_latest_body(tmp_path):
    from services.recovery_service import BodyDraft, RecoveryService
    from state.structure_editor import SubroutineEditor

    document = ProjectDocument.create_default()
    path = document.save(tmp_path / "demo.suproj")
    node = document.program.assemblies[0].subroutines[0].id
    baseline = SubroutineEditor(document, node).read_body()
    first = BodyDraft("代码", node, baseline, "' 第一份", True)
    last = BodyDraft("代码", node, baseline, "' 最后一份", True)

    def change(draft):
        assert SubroutineEditor(draft, node).read_body() == first.source
        draft.commit("改名", lambda p: setattr(p, "name", "修改后的名称"))

    RecoveryService().save(document, (first, change, last))
    assert not document.history.past and not document.dirty
    opened = ProjectDocument.load(path)
    assert opened.load_autosave()
    assert opened.program.name == "修改后的名称"
    assert SubroutineEditor(opened, node).read_body() == first.source
    assert last.source in opened.recovered_inputs[0]


def test_second_process_cannot_enter_same_project(tmp_path):
    code = """
import sys
from pathlib import Path
from storage.project_lock import project_write_lock
try:
    with project_write_lock(Path(sys.argv[1])):
        sys.exit(1)
except BlockingIOError:
    sys.exit(0)
"""
    with project_write_lock(tmp_path):
        result = subprocess.run([sys.executable, "-B", "-c", code, str(tmp_path)], timeout=15, check=False)
        assert result.returncode == 0
    with project_write_lock(tmp_path):
        assert not list(tmp_path.iterdir())


def test_busy_save_can_retry_without_losing_document(tmp_path):
    document = ProjectDocument.create_default()
    project = document.save(tmp_path / "demo.suproj")
    document.commit("改名", lambda p: setattr(p, "name", "修改"))
    with project_write_lock(tmp_path), pytest.raises(BlockingIOError):
        document.save()
    with project_write_lock(tmp_path), pytest.raises(BlockingIOError):
        ProjectDocument.load(project)
    assert document.dirty
    document.save()
    assert ProjectDocument.load(project).program.name == "修改"


def test_new_source_failure_preserves_redo(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    document.save(tmp_path / "demo.suproj")
    document.commit("改名", lambda p: setattr(p, "name", "重做"))
    assert document.undo()
    original = document.program.to_dict()

    def fail(*_):
        raise PermissionError("文件占用")

    monkeypatch.setattr(document.source_store, "write", fail)
    with pytest.raises(PermissionError):
        document.create_source_on_disk(tmp_path, "example.su")
    assert not document.dirty and document.program.to_dict() == original
    assert document.redo() and document.program.name == "重做"


def test_restore_older_window_does_not_overwrite_newer_save(tmp_path):
    first = ProjectDocument.create_default()
    project = first.save(tmp_path / "demo.suproj")
    second = ProjectDocument.load(project)
    first.commit("改名", lambda p: setattr(p, "name", "草稿"))
    first.autosave()
    second.commit("改名", lambda p: setattr(p, "name", "已保存"))
    second.save()
    opened = ProjectDocument.load(project)
    assert opened.load_autosave() and opened.program.name == "草稿"
    with pytest.raises(ValueError, match="另存"):
        opened.save()
    copied = opened.save(tmp_path / "copy" / "demo.suproj")
    assert ProjectDocument.load(copied).program.name == "草稿"
    assert ProjectDocument.load(project).program.name == "已保存"


def test_selecting_draft_checks_version_and_keeps_sibling(tmp_path):
    first = ProjectDocument.create_default()
    project = first.save(tmp_path / "demo.suproj")
    second = ProjectDocument.load(project)
    for doc, name in [(first, "甲"), (second, "乙")]:
        doc.commit("改名", lambda p, name=name: setattr(p, "name", name))
        doc.autosave()
    opened = ProjectDocument.load(project)
    versions = {item.path: item for item in opened.recovery_candidates()}
    assert len(versions) == 2
    selected = versions[first.autosave_path()]
    first.autosave()
    with pytest.raises(ValueError, match="更新"):
        opened.clear_autosave(selected)
    assert opened.load_autosave(versions[second.autosave_path()])
    assert opened.program.name == "乙"
    opened.save()
    assert first.autosave_path().is_file()
    assert not second.autosave_path().exists()


@pytest.mark.parametrize("name", ["未提交名称", "已存在"])
def test_timer_captures_uncommitted_cell_without_touching_editor(qtbot, tmp_path, name):
    from model.ast import Constant
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    document.program.constants = [Constant(name="常量甲", value="1"), Constant(name="已存在", value="2")]
    project = document.save(tmp_path / "demo.suproj")
    window.document = document
    window.current_file = project
    page = window._open_constant_table()
    index = page.model.index(0, 0)
    page.table.edit(index)
    editor = page.table.cell_delegate.active_editor
    assert editor is not None
    editor.setText(name)
    window._autosave_document()
    assert page.table.cell_delegate.active_editor is editor and editor.text() == name
    assert not document.dirty and not document.history.past
    assert document.program.constants[0].name == "常量甲"
    recovered = ProjectDocument.load(project)
    assert recovered.load_autosave()
    if name == "已存在":
        assert recovered.program.constants[0].name == "常量甲"
        assert name in recovered.recovered_inputs[0]
    else:
        assert recovered.program.constants[0].name == name
    page.table.cell_delegate.cancel()
    window._autosave_document()
    assert not document.autosave_path().exists()
    assert recovered.autosave_path().is_file()
    recovered.discard_owned_draft()
    assert not document.has_autosave()


def test_legacy_draft_still_recoverable(tmp_path):
    import json
    import os

    document = ProjectDocument.create_default()
    path = document.save(tmp_path / "demo.suproj")
    document.commit("改名", lambda p: setattr(p, "name", "草稿"))
    legacy = tmp_path / ".demo.suproj.autosave"
    legacy.write_text(json.dumps({
        "format": document.store.FORMAT, "version": document.store.VERSION,
        "program": document.program.to_dict(),
    }), encoding="utf-8")
    os.utime(path, (1, 1))
    reopened = ProjectDocument.load(path)
    assert reopened.load_autosave() and reopened.program.name == "草稿"


@pytest.mark.parametrize("component", [False, True])
def test_uncommitted_form_properties_round_trip(qtbot, tmp_path, component):
    from model.project_templates import create_project
    from state.form_editor import FormEditor
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    doc = ProjectDocument(create_project("window", "原文"))
    form = doc.program.forms[0]
    node = FormEditor(doc, form.id).add_component("button", 40, 80) if component else form.id
    project = doc.save(tmp_path / "demo.suproj")
    window.document, window.current_file = doc, project
    panel = window.property_panel
    panel.show_node(doc.program, "form_component" if component else "form", node)
    editor = panel.form_editor
    editor.text_edit.setText("未提交标题")
    editor.width_spin.setValue(456)
    editor.name_edit.setText("非法 名称")
    editor.height_spin.clear()
    old = doc.program.to_dict()
    window._autosave_document()
    assert doc.program.to_dict() == old and not doc.dirty
    recovered = ProjectDocument.load(project)
    assert recovered.load_autosave()
    restored = recovered.program.forms[0]
    target = restored.find_component(node) if component else restored
    assert (target.text if component else target.title) == "未提交标题"
    assert target.width == 456
    assert "非法 名称" in recovered.recovered_inputs[0]
    assert "数字尚未输入完整" in recovered.recovered_inputs[1]
