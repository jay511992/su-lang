"""窗体设计链路回归：拖入组件、改属性、绑事件、生成 DUI 并往返序列化。

这些断言不依赖 MSVC 工具链，只校验窗体模型、事务和 DUI 文本生成；
真实编译仍由 ``tests/test_standalone_executable.py`` 在工具链可用时覆盖。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from compiler.dui_generator import DuiProjectGenerator
from model.ast import Program, Subroutine
from model.component_events import (
    ComponentEventDefinition,
    register_event_definition,
    reset_event_definitions,
)
from model.project_templates import create_project
from model.window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    ComponentDuiDefinition,
    ComponentDuiEventDefinition,
    register_component_definition,
)
from state.document import ProjectDocument
from state.form_editor import FormEditor


@pytest.fixture
def dui_button_definition():
    """模拟支持库清单注册的按钮：声明 DUI 类型和单击事件。"""
    original = COMPONENT_DEFINITION_BY_KEY["button"]
    definition = replace(
        original,
        events=("click",),
        properties=("text",),
        property_defaults=(("text", "按钮"),),
        dui=ComponentDuiDefinition(
            class_name="Button",
            create_mode="xml",
            events=(
                ("click", ComponentDuiEventDefinition(notify_type="click", arguments="sender")),
            ),
        ),
    )
    register_component_definition(definition, replace=True)
    # 支持库扫描会把头文件里的中文事件名注册到事件表；这里按同样口径补齐。
    register_event_definition(
        ComponentEventDefinition(key="click", display_name="被单击"),
        replace=True,
    )
    try:
        yield definition
    finally:
        register_component_definition(original, replace=True)
        reset_event_definitions()


def _editor() -> tuple[ProjectDocument, FormEditor]:
    program = create_project("window", "窗体链路")
    document = ProjectDocument(program)
    form = document.program.forms[0]
    return document, FormEditor(document, form.id)


def test_window_template_uses_startup_form_name() -> None:
    program = create_project("window", "窗口标题")
    form, = program.forms
    assert form.name == "_启动窗口"
    assert form.title == "窗口标题"
    assert not form.assembly_id and not form.events
    assert not program.assemblies and all(item.file_kind != "code" for item in program.code_files)
    project = DuiProjectGenerator().generate(program)
    assert not project.diagnostics
    assert any(item.relative_path == "SuDuiApplication.cpp" for item in project.files)
    assert Program.from_dict(program.to_dict()).forms[0].name == "_启动窗口"


def test_design_flow_roundtrip(dui_button_definition) -> None:
    document, editor = _editor()

    component_id = editor.add_component("button", 40, 80, width=120, height=36)
    assert editor.form.find_component(component_id) is not None

    assert editor.update_component(component_id, text="确定", name="按钮确定")
    assert editor.update_component_geometries(
        {component_id: {"x": 48, "y": 96, "width": 132, "height": 40}},
    )
    assert editor.update_form(title="链路窗口")

    handler_id, handler_name, changed = editor.create_event_handler(component_id, "click")
    assert changed is True
    # 事件处理函数按易语言习惯用“_组件名_事件名”命名。
    assert handler_name == "_按钮确定_被单击"
    assert document.program.find_subroutine(handler_id) is not None

    snapshot = Program.from_dict(document.program.to_dict())
    form = snapshot.forms[0]
    assert form.title == "链路窗口"
    component = form.find_component(component_id)
    assert component is not None
    assert component.text == "确定"
    assert component.name == "按钮确定"
    assert (component.x, component.y, component.width, component.height) == (48, 96, 132, 40)
    assert component.events["click"] == handler_id

    again = FormEditor(ProjectDocument(snapshot), form.id)
    assert again.form.find_component(component_id) is not None


def test_geometry_commit_keeps_code_objects_and_undo(dui_button_definition, monkeypatch) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 40, 80)
    document._mark_clean()
    original = document.program
    snapshot_count = 0
    serialize = Program.to_dict

    def count_snapshot(program):
        nonlocal snapshot_count
        snapshot_count += 1
        return serialize(program)

    with monkeypatch.context() as patch:
        patch.setattr(Program, "to_dict", count_snapshot)
        assert editor.update_component_geometries({component_id: {"x": 56}})
        assert not editor.update_component_geometries({component_id: {"x": 56}})
        assert snapshot_count == 1
    assert document.program.assemblies is original.assemblies
    assert original.forms[0].find_component(component_id).x == 40
    assert editor.form.find_component(component_id).x == 56
    assert document.dirty
    assert document.undo() and not document.dirty
    assert editor.form.find_component(component_id).x == 40
    assert document.redo() and document.dirty
    assert editor.form.find_component(component_id).x == 56


def test_first_event_keeps_existing_code_objects_and_undo(dui_button_definition, monkeypatch) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 40, 80)
    code_id = document.create_code_file("公共代码")
    assembly_id, = document.get_code_file(code_id).assembly_ids
    document.program.assemblies[0].subroutines.append(Subroutine(name="辅助函数"))
    document._mark_clean()
    previous = document.program
    first_routine = previous.assemblies[0].subroutines[0]

    def unexpected_commit(*args, **kwargs):
        pytest.fail("创建事件不应走全项目复制与校验")

    monkeypatch.setattr(document, "commit_validated", unexpected_commit)
    handler_id, _, changed = editor.create_event_handler(component_id, "click")
    assert changed
    assert document.program.assemblies[0].subroutines[0] is first_routine
    assert editor.form.assembly_id != assembly_id
    assert document.program.find_subroutine(handler_id)[0].id == editor.form.assembly_id
    assert previous.forms[0].find_component(component_id).events == {}
    assert editor.form.find_component(component_id).events["click"] == handler_id
    assert document.undo() and not document.dirty
    assert document.program.find_subroutine(handler_id) is None
    assert not editor.form.assembly_id and len(document.program.assemblies) == 1
    assert document.redo() and document.dirty
    assert editor.form.find_component(component_id).events["click"] == handler_id
    assert document.program.find_subroutine(handler_id)


def test_design_flow_generates_dui_application(
    tmp_path: Path,
    dui_button_definition,
) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 40, 80)
    assert editor.update_component(component_id, text="确定")
    editor.create_event_handler(component_id, "click")

    project = DuiProjectGenerator().generate(
        document.program,
        tmp_path,
        tmp_path / "generated",
    )
    files = {item.relative_path: item.content for item in project.files}
    assert "SuDuiApplication.cpp" in files
    assert "SuDuiWindow.xml" in files
    assert "resource.h" not in files
    assert "SuDuiApplication.rc" not in files
    # 窗体 XML 以 RCDATA 资源编入 EXE：CDialogBuilder 只在整数资源 ID 形式下走
    # FindResource（Core/UIDlgBuilder.cpp:25），字符串形式会被当成文件路径。
    assert "SuDuiResources.h" in files
    assert "SuDuiResources.rc" in files
    assert "#define SU_DUI_WINDOW_XML_ID 9001" in files["SuDuiResources.h"]
    assert 'SU_DUI_WINDOW_XML_ID RCDATA "SuDuiWindow.xml"' in files["SuDuiResources.rc"]
    application = files["SuDuiApplication.cpp"]
    assert '#include "SuDuiResources.h"' in application
    # rc.exe 的 RCDATA 关键字生成数值类型 10，字符串 "RCDATA" 查不到该资源。
    assert 'builder.Create(STRINGorID(MAKEINTRESOURCE(SU_DUI_WINDOW_XML_ID)), RT_RCDATA, &factory, &m_pm)' in application
    # 资源缺失时必须还能退回同目录 XML，否则设计期替换布局会直接启动失败。
    assert 'builder.Create(_T("SuDuiWindow.xml"), nullptr, &factory, &m_pm)' in application
    # duilib 使用 CWindowWnd + INotifyUI，Notify 按控件名和通知类型路由到子程序。
    assert "INotifyUI" in application
    assert "::Notify(TNotifyUI& msg)" in application
    assert 'type == _T("click")' in application
    assert 'event_arguments_json(msg, "sender")' in application
    assert "_click(const char* argumentsJson)" in application
    layout = files["SuDuiWindow.xml"]
    assert "<Button" in layout
    assert 'text="确定"' in layout
    # CContainerUI::SetPos 会把非 float 子控件拉伸到父区域，XML 的 pos 只写布局参数，
    # 因此控件必须声明 float 才能按设计器坐标绝对定位。
    assert 'float="true"' in layout
    assert 'pos="40,80,' in layout
    assert "<Container" in layout
    # 根控件尺寸由窗口类自己同步：duilib 的 WM_SIZE 只标记重绘，不设置 root 布局。
    assert "::GetClientRect(m_hWnd, &rcClient)" in application
    assert "root->SetPos(rcClient)" in application
    assert "if (uMsg == WM_SIZE)" in application
    assert "m_pm.GetRoot()->SetPos(rcRoot)" in application
    # CWindowWnd::ShowWindow(true) 走 SW_SHOWNOACTIVATE，界面不会真正可见。
    assert "frame.ShowWindow(true, true)" in application
