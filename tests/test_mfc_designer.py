"""MFC 窗体模型、设计器事务和代码生成回归测试。"""

import pytest
import subprocess
from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QListView

import compiler.build_manager as build_manager_module
import compiler.environment as environment_module
from compiler.build_manager import BuildManager
from compiler.environment import detect_msvc_environment
from compiler.mfc_generator import MfcProjectGenerator
from model.ast import DataType, Parameter
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from model.validator import ModelValidator
from model.window_form import WindowForm
from state.document import ProjectDocument
from state.form_editor import FormEditor
from storage.project_store import ProjectStore
from ui.form_designer import COMPONENT_ICON_BY_KIND, COMPONENT_MIME, FormDesignerPage


def test_window_template_creates_mfc_form_without_embedded_win32_source():
    program = create_project("window", "窗口示例")

    assert program.metadata["ui_framework"] == "mfc"
    assert program.forms[0].title == "窗口示例"
    assert program.code_files[0].cpp_embeds == []


def test_form_editor_changes_participate_in_document_history():
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    editor = FormEditor(document, form.id)

    component_id = editor.add_component("button", 24, 32)
    editor.update_component(component_id, text="确定", x=40, y=48)

    assert editor.form.find_component(component_id).text == "确定"
    assert document.dirty is True
    assert document.undo() is True
    assert document.program.forms[0].find_component(component_id).text == "按钮"
    assert document.redo() is True
    assert document.program.forms[0].find_component(component_id).x == 40


def test_project_manifest_roundtrip_preserves_forms(tmp_path):
    program = create_project("window", "窗口示例")
    form = program.forms[0]
    form.components.append(form.create_component("edit", 16, 24))
    path = tmp_path / "窗口示例.suproj"

    ProjectStore().save_manifest(program, path)
    restored, is_manifest = ProjectStore().load_manifest(path)

    assert is_manifest is True
    assert restored.forms[0].components[0].kind == "edit"
    assert restored.forms[0].components[0].x == 16


def test_mfc_generator_emits_application_controls_events_and_cmake():
    program = create_project("window", "窗口示例")
    form = program.forms[0]
    button = form.create_component("button", 24, 32)
    startup = next(program.all_subroutines())
    button.events["click"] = startup.id
    form.components.append(button)

    project = MfcProjectGenerator().generate(program)
    application = next(item.content for item in project.files if item.relative_path == "SuMfcApplication.cpp")
    source = next(item.content for item in project.files if item.source_id)

    assert "class SuApplication final : public CWinApp" in application
    assert "BEGIN_MESSAGE_MAP(SuFrame_" in application
    assert "ON_BN_CLICKED" in application
    assert "CButton" in application
    assert "int WINAPI WinMain" not in source
    assert "set(CMAKE_MFC_FLAG 2)" in project.cmake
    assert "if(NOT MSVC)" in project.cmake
    assert "SuMfcApplication.rc" in project.cmake
    assert any(item.relative_path == "resource.h" for item in project.files)


def test_mfc_event_binding_supports_reference_array_parameters():
    program = create_project("window", "窗口示例")
    startup = next(program.all_subroutines())
    startup.parameters.append(Parameter(name="数据", type=DataType("整数型"), is_by_ref=True, is_array=True))
    button = program.forms[0].create_component("button", 8, 8)
    button.events["click"] = startup.id
    program.forms[0].components.append(button)

    application = next(
        item.content for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert "#include <vector>" in application
    assert "std::vector<int> su_On_" in application


def test_mfc_validator_rejects_multiple_main_forms():
    program = create_project("window", "窗口示例")
    program.forms.append(WindowForm(name="第二窗口"))

    issues = ModelValidator().validate(program)

    assert any(item.code == "multiple_forms" for item in issues)


def test_mfc_build_rejects_non_msvc_toolchain_with_clear_diagnostic(tmp_path, monkeypatch):
    program = create_project("window", "窗口示例")
    configuration = BuildConfiguration(auto_toolchain=False, compiler="g++.exe")
    monkeypatch.setattr(
        build_manager_module,
        "detect_msvc_environment",
        lambda *_args: {
            "compiler": "C:/tools/g++.exe",
            "environment": {},
            "vcvarsall": "",
            "error": "当前 Visual Studio 未安装 MFC。",
        },
    )

    result = BuildManager().build(program, tmp_path, configuration)

    assert result.success is False
    assert "未安装 MFC" in result.output


def test_manual_non_msvc_configuration_is_rejected_before_visual_studio_probe(tmp_path):
    compiler = tmp_path / "g++.exe"
    compiler.write_text("", encoding="utf-8")
    configuration = BuildConfiguration(auto_toolchain=False, compiler=str(compiler))

    status = detect_msvc_environment(tmp_path, configuration)

    assert status["compiler"] == str(compiler.resolve())
    assert "不是 cl.exe" in status["error"]


def test_msvc_environment_command_keeps_spaces_in_vcvarsall_path(monkeypatch, tmp_path):
    """验证 vcvarsall 路径作为独立参数传给 cmd，不产生反斜杠引号。"""
    vcvarsall = tmp_path / "Program Files" / "Microsoft Visual Studio" / "vcvarsall.bat"
    vcvarsall.parent.mkdir(parents=True)
    vcvarsall.write_text("@echo off", encoding="utf-8")
    calls: list[list[str]] = []

    monkeypatch.setattr(environment_module.os, "name", "nt")
    monkeypatch.setattr(environment_module, "_find_vswhere", lambda _environment: "vswhere.exe")
    monkeypatch.setattr(environment_module, "_has_mfc_headers", lambda _environment: True)
    monkeypatch.setattr(environment_module, "resolve_executable", lambda command, *_args: "C:/VS/cl.exe" if command == "cl.exe" else "")

    def run(command, **_kwargs):
        calls.append(command)
        if command[0] == "vswhere.exe":
            return subprocess.CompletedProcess(command, 0, str(vcvarsall), "")
        return subprocess.CompletedProcess(command, 0, "Path=C:\\VS\\bin\n", "")

    monkeypatch.setattr(environment_module.subprocess, "run", run)
    status = environment_module.detect_msvc_environment(tmp_path, BuildConfiguration(platform="x64"))

    assert status["error"] == ""
    assert calls[1][:6] == ["cmd.exe", "/d", "/s", "/c", "call", str(vcvarsall)]
    assert "\\\"" not in subprocess.list2cmdline(calls[1])
    assert calls[1][-4:] == [">", "nul", "&&", "set"]


def test_form_designer_accepts_toolbox_drop_and_refreshes_model(qtbot):
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    mime = QMimeData()
    mime.setData(COMPONENT_MIME, b"label")
    event = QDropEvent(QPointF(80, 64), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)

    page.canvas.dropEvent(event)

    assert len(document.program.forms[0].components) == 1
    assert page.selected_component_id == document.program.forms[0].components[0].id


def test_form_designer_toolbox_switches_between_list_and_icon_modes(qtbot):
    """验证两种显示方式共用组件条目，设计页只保留工具箱和画布。"""
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    component_keys = [
        page.toolbox.item(index).data(Qt.ItemDataRole.UserRole)
        for index in range(page.toolbox.count())
    ]

    assert page.splitter.count() == 2
    assert page.toolbox.viewMode() == QListView.ViewMode.ListMode

    icon_button = next(button for button in page.toolbox_mode_group.buttons() if button.text() == "图标")
    qtbot.mouseClick(icon_button, Qt.MouseButton.LeftButton)

    assert page.toolbox.viewMode() == QListView.ViewMode.IconMode
    assert [
        page.toolbox.item(index).data(Qt.ItemDataRole.UserRole)
        for index in range(page.toolbox.count())
    ] == component_keys


def test_component_types_have_distinct_icon_mapping():
    """验证每种组件均使用自己的工具箱图标。"""
    assert set(COMPONENT_ICON_BY_KIND) == {
        "label", "button", "edit", "multiline_edit", "checkbox",
        "radio", "combo", "listbox", "picture",
    }
    assert len(set(COMPONENT_ICON_BY_KIND.values())) == len(COMPONENT_ICON_BY_KIND)


@pytest.mark.ui
def test_existing_property_panel_edits_designer_selection_with_history(qtbot):
    """验证设计器复用 IDE 属性面板，并通过文档事务支持撤销。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    component_id = FormEditor(document, form.id).add_component("button", 24, 32)
    window._activate_project_document(document)
    window.open_form_designer(component_id)

    editor = window.property_panel.form_editor
    assert window.property_panel.content.currentWidget() is editor
    assert editor.selection == ("form_component", component_id)

    editor.text_edit.setText("确定")
    editor.text_edit.editingFinished.emit()

    assert document.program.forms[0].find_component(component_id).text == "确定"
    startup = next(document.program.all_subroutines())
    editor.event_combo.setCurrentIndex(editor.event_combo.findData(startup.id))
    assert document.program.forms[0].find_component(component_id).events == {"click": startup.id}

    window.undo_current()
    assert document.program.forms[0].find_component(component_id).events == {}


@pytest.mark.parametrize("kind", ["label", "button", "edit", "multiline_edit", "checkbox", "radio", "combo", "listbox", "picture"])
def test_mfc_generator_supports_all_initial_component_types(kind):
    program = create_project("window", "窗口示例")
    form = program.forms[0]
    form.components.append(form.create_component(kind, 8, 8))

    application = next(
        item.content for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert ".Create(" in application
