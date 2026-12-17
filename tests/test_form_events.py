"""窗体（窗口）事件：下拉列全、命名 ``_窗体名_事件名``、绑定与生成器路由。"""

from __future__ import annotations

from pathlib import Path

from compiler.dui_generator import DuiProjectGenerator
from model.ast import Statement
from model.form_events import FORM_EVENT_KEYS, form_event_keys
from model.project_templates import create_project
from model.window_form import WindowForm
from state.document import ProjectDocument
from state.form_editor import FormEditor


def _editor() -> tuple[ProjectDocument, FormEditor]:
    program = create_project("window", "窗体事件")
    program.forms[0].name = "主窗口"
    document = ProjectDocument(program)
    form = document.program.forms[0]
    return document, FormEditor(document, form.id)


def test_form_events_follow_official_table() -> None:
    keys = form_event_keys()
    assert len(keys) == 13
    assert FORM_EVENT_KEYS == frozenset(keys)
    assert keys[0] == "window_create"


def test_form_event_handler_creates_binds_and_reuses(qtbot) -> None:
    from ui.form_property_editor import FormPropertyEditor

    document, editor = _editor()
    form_id = document.program.forms[0].id

    widget = FormPropertyEditor()
    qtbot.addWidget(widget)
    created: list[tuple[str, str, bool]] = []
    widget.event_handler_requested.connect(
        lambda node_id, event_name: created.append(
            editor.create_event_handler(node_id, event_name)
        )
    )

    widget.show_node(document.program, "form", form_id)
    combo = widget.event_binding
    assert combo is not None
    assert combo.count() == 13
    assert combo.isEnabled()
    assert combo.itemData(0) == "window_create"
    assert combo.itemText(0) == "　创建完毕"

    combo.activated[int].emit(0)
    handler_id, handler_name, changed = created[-1]
    assert changed is True
    assert handler_name == "_主窗口_创建完毕"
    current_form = document.program.find_form(form_id)
    assert current_form is not None
    assert current_form.events["window_create"] == handler_id

    # 已绑定的项加勾；再次点选复用同一子程序。
    widget.show_node(document.program, "form", form_id)
    assert combo.itemText(0) == "✔ 创建完毕（_主窗口_创建完毕）"
    combo.activated[int].emit(0)
    assert created[-1][0] == handler_id
    assert created[-1][2] is False

    # 解除绑定并清理自动生成的空子程序。
    assert editor.clear_event_handler(form_id, "window_create")
    assert document.program.find_subroutine(handler_id) is None


def test_form_events_route_into_handle_message(tmp_path: Path) -> None:
    document, editor = _editor()
    form_id = document.program.forms[0].id
    assert editor.create_event_handler(form_id, "window_create")[0]
    assert editor.create_event_handler(form_id, "window_size")[0]
    assert editor.create_event_handler(form_id, "window_close_query")[0]

    project = DuiProjectGenerator().generate(document.program, tmp_path, tmp_path / "gen")
    app_cpp = next(
        item for item in project.files if item.relative_path.endswith("SuDuiApplication.cpp")
    )
    text = app_cpp.content
    assert "_主窗口_创建完毕" in text
    assert "_主窗口_尺寸被改变" in text
    assert "_主窗口_可否被关闭" in text
    assert "if (uMsg == WM_CREATE)" in text
    assert "if (uMsg == WM_SIZE)" in text
    assert "if (uMsg == WM_CLOSE)" in text
    # 注入的是语句行：每条窗体事件调用都必须以分号结尾，否则生成的 C++ 无法编译
    # （曾出现 `su_4fd059::su_556f69()` 后直接跟 `::DestroyWindow` 的 C2143）。
    call_lines = [line.strip() for line in text.splitlines() if "_主窗口_" in line and "::" in line]
    assert call_lines, "未能找到窗体事件调用行"
    for line in call_lines:
        assert line.endswith(";"), f"窗体事件调用缺少分号：{line}"


def test_each_window_creates_its_own_event_assembly() -> None:
    document, first = _editor()
    other_form = WindowForm(name="设置窗口")
    assert document.commit("新建窗口", lambda program: program.forms.append(other_form))
    second = FormEditor(document, other_form.id)
    assert first.event_assembly() is second.event_assembly() is None

    first_id, _, _ = first.create_event_handler(first.form.id, "window_create")
    second_id, _, _ = second.create_event_handler(second.form.id, "window_create")
    size_id, _, _ = first.create_event_handler(first.form.id, "window_size")
    first_assembly = first.event_assembly()
    second_assembly = second.event_assembly()
    assert first_assembly is not None and second_assembly is not None
    assert first_assembly.name == "窗口程序集_主窗口"
    assert second_assembly.name == "窗口程序集_设置窗口"
    assert {item.id for item in first_assembly.subroutines} == {first_id, size_id}
    assert [item.id for item in second_assembly.subroutines] == [second_id]


def test_startup_event_assembly_survives_save_reload_and_undo(qtbot, tmp_path: Path) -> None:
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = ProjectDocument(create_project("window", "窗口项目"))
    window._activate_project_document(document)
    designer = window.current_form_designer()
    assert designer is not None and designer.editor.event_assembly() is None
    assert not document.program.assemblies
    document._mark_clean()
    form_id = designer.form_id
    window._create_form_event_handler(form_id, form_id, "window_create")
    form = document.program.forms[0]
    handler_id = form.events["window_create"]
    assert window.current_page().subroutine_id == handler_id
    assert form.assembly_id and len(document.program.assemblies) == 1
    project = DuiProjectGenerator().generate(document.program)
    app = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    assert app.count("::__启动窗口_创建完毕();") == 1
    assert not project.diagnostics
    assert document.undo() and not document.program.assemblies
    assert not document.program.forms[0].assembly_id
    assert document.redo()
    saved = document.save(tmp_path / "窗口项目.suproj")
    reopened = ProjectDocument.load(saved)
    restored = reopened.program.forms[0]
    assert restored.assembly_id == form.assembly_id
    assert restored.events == form.events
    assert reopened.program.code_file_for_subroutine(handler_id) is not None

    editor = FormEditor(reopened, restored.id)
    reopened.get_subroutine(handler_id).statements = [Statement(text="返回 ()")]
    assert editor.clear_event_handler(restored.id, "window_create")
    assert reopened.program.find_subroutine(handler_id) is not None
    project = DuiProjectGenerator().generate(reopened.program)
    app = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    assert "::__启动窗口_创建完毕();" not in app
