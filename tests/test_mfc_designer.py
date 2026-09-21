"""MFC 窗体模型、设计器事务和代码生成回归测试。"""

import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QDropEvent, QMouseEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFontComboBox,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QToolButton,
    QWidget,
)

import compiler.build_manager as build_manager_module
import compiler.environment as environment_module
import compiler.msvc_bundle as msvc_bundle_module
from compiler.build_manager import BuildManager
from compiler.environment import detect_msvc_environment
from compiler.mfc_generator import MfcProjectGenerator
from compiler.msvc_bundle import inspect_msvc_bundle, portable_msvc_environment
from model.ast import DataType, Parameter
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from model.validator import ModelValidator
from model.window_form import (
    ComponentDefinition,
    ComponentInterfaceDefinition,
    ComponentPreviewDefinition,
    WindowComponent,
    WindowForm,
    register_component_definition,
    reset_component_definitions,
)
from state.document import ProjectDocument
from state.form_editor import FormEditor
from storage.project_store import ProjectStore
from ui.font_controls import FONT_COMBO_VISIBLE_ROWS, LimitedFontComboBox
from ui.form_designer import (
    COMPONENT_ICON_BY_KIND,
    COMPONENT_MIME,
    FORM_FRAME_BORDER,
    FORM_TITLE_BAR_HEIGHT,
    HANDLE_MARGIN,
    HANDLE_SIZE,
    FormDesignerPage,
)
from ui.form_menu_editor import menu_item_lines, menu_items_from_lines


@pytest.fixture(autouse=True)
def _load_bundled_mfc_components():
    """每项设计器测试都使用真实支持库接口，避免依赖测试执行顺序。"""
    from model.component_events import reset_event_definitions
    from modules.loader import ModuleLoader

    ModuleLoader().discover([Path("lib")])
    yield
    reset_component_definitions()
    reset_event_definitions()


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


def test_form_editor_creates_and_reuses_named_component_event_handler():
    """事件首次绑定应创建中文命名、带参数的子程序，重复绑定保持同一目标。"""
    document = ProjectDocument(create_project("window", "事件测试"))
    form = document.program.forms[0]
    editor = FormEditor(document, form.id)
    component_id = editor.add_component("button", 24, 32)

    handler_id, handler_name, changed = editor.create_event_handler(component_id, "click")

    component = document.program.forms[0].find_component(component_id)
    assert component is not None
    assert changed is True
    assert handler_name == "事件_按钮1_被单击"
    assert component.events["click"] == handler_id
    handler = document.program.find_subroutine(handler_id)
    assert handler is not None
    assert handler[1].name == handler_name
    assert [(item.name, item.type.name) for item in handler[1].parameters] == [("发送者", "文本型")]

    same_id, same_name, changed_again = editor.create_event_handler(component_id, "click")
    assert (same_id, same_name, changed_again) == (handler_id, handler_name, False)
    assert len([item for item in document.program.all_subroutines() if item.name == handler_name]) == 1


def test_mfc_event_wrapper_passes_standard_event_arguments():
    """MFC 事件包装器应只读取支持库上报的 JSON 参数。"""
    document = ProjectDocument(create_project("window", "事件参数测试"))
    form = document.program.forms[0]
    editor = FormEditor(document, form.id)
    button_id = editor.add_component("button", 24, 32)
    edit_id = editor.add_component("edit", 24, 72)
    editor.create_event_handler(button_id, "click")
    editor.create_event_handler(edit_id, "text_changed")

    application = next(
        item.content
        for item in MfcProjectGenerator().generate(document.program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert "sulang::mfc::EventArguments" in application
    assert ".string_value(0)" in application
    assert "GetWindowText(su_On_" not in application
    assert "GetCurSel()" not in application


def test_direct_component_construction_uses_independent_component_defaults():
    """直接构造组件也应获得对应类型默认值，且可变选项不能跨组件共享。"""
    first = WindowComponent(kind="combo")
    second = WindowComponent(kind="combo")

    assert "alignment" not in first.properties
    assert first.properties["font_family"] == "Microsoft YaHei UI"
    assert first.properties["font_size"] == 9
    assert first.properties["font_bold"] is False
    assert first.properties["font_italic"] is False
    assert first.properties["font_underline"] is False
    assert first.properties["text_color"] == "#202124"
    assert first.properties["background_color"] == "#ffffff"
    assert "resizable" not in first.properties
    first.properties["items"].append("第一项")
    assert second.properties["items"] == []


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
    assert "set_event_sink(&SuFrame_" in application
    assert 'std::strcmp(eventKey, "click")' in application
    # 基础按钮实现来自 mfc_controls 源码支持库，生成器只使用清单声明的类和头文件。
    assert '#include "button.h"' in application
    assert "CSuButton" in application
    assert "int WINAPI WinMain" not in source
    assert "set(CMAKE_MFC_FLAG 2)" in project.cmake
    assert "if(NOT MSVC)" in project.cmake
    assert "SuMfcApplication.rc" in project.cmake
    assert any(item.relative_path == "resource.h" for item in project.files)


def test_mfc_generator_calls_dynamic_component_library_through_sdk_abi(tmp_path):
    """动态组件应由宿主加载用户 DLL，而不是生成用户 C++ 类成员。"""
    from model.ast import ModuleReference
    program = create_project("window", "动态组件示例")
    runtime = tmp_path / "widgets.dll"
    runtime.write_bytes(b"placeholder")
    program.module_references.append(ModuleReference(
        name="动态组件",
        kind="dynamic_library",
        module_id="sulang-mfc-controls",
        module_component_mode="dynamic",
        module_component_runtime=str(runtime),
        module_component_entry="SuMfcGetComponentApi",
    ))
    button = program.forms[0].create_component("button", 24, 32)
    button.events["click"] = next(program.all_subroutines()).id
    program.forms[0].components.append(button)

    application = next(
        item.content for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert "SuDynamicComponent" in application
    assert "LoadLibraryW" in application
    assert "SuMfcGetComponentApi" in application
    assert 'set_property' in application
    assert 'std::strcmp(eventKey, "click")' in application
    assert "CSuButton" not in application


def test_mfc_generator_emits_component_properties_and_multiple_events():
    """组件基础属性和多个事件应进入 MFC 创建代码与消息映射。"""
    program = create_project("window", "窗口示例")
    startup = next(program.all_subroutines())
    form = program.forms[0]
    edit = form.create_component("edit", 8, 8)
    edit.properties.update({
        "read_only": True,
        "password": True,
        "enabled": False,
        "alignment": "right",
        "font_family": "SimSun",
        "font_size": 14,
        "font_bold": True,
        "font_italic": True,
        "font_underline": True,
        "text_color": "#123456",
        "background_color": "#fedcba",
    })
    edit.events.update({"text_changed": startup.id, "focus_in": startup.id})
    combo = form.create_component("combo", 8, 48)
    combo.properties.update({
        "items": ["一", "二"],
        "current_index": 1,
        "tab_stop": False,
        # 模拟旧项目残留；当前支持库未声明的属性不得进入生成代码。
        "alignment": "right",
    })
    combo.events["selection_changed"] = startup.id
    form.components.extend((edit, combo))

    application = next(
        item.content for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert '.set_property_json("read_only", "true")' in application
    assert '.set_property_json("password", "true")' in application
    assert '.set_property_json("enabled", "false")' in application
    assert '.set_property_json("font_family", "\\"SimSun\\"")' in application
    assert '.set_property_json("font_size", "14")' in application
    assert '.set_property_json("font_bold", "true")' in application
    assert '.set_property_json("font_italic", "true")' in application
    assert '.set_property_json("font_underline", "true")' in application
    assert '.set_property_json("text_color", "\\"#123456\\"")' in application
    assert '.set_property_json("background_color", "\\"#fedcba\\"")' in application
    assert '.set_property_json("items", "[\\\"一\\\",\\\"二\\\"]")' in application
    assert '.set_property_json("current_index", "1")' in application
    assert application.count('.set_property_json("alignment",') == 1
    assert 'std::strcmp(eventKey, "text_changed")' in application
    assert 'std::strcmp(eventKey, "focus_in")' in application
    assert "SetReadOnly(TRUE)" not in application
    assert "AddString(L\"一\")" not in application


def test_mfc_generator_emits_form_properties_and_static_notifications():
    """窗体按钮、缩放、居中和静态组件点击属性应进入生成代码。"""
    program = create_project("window", "窗口示例")
    form = program.forms[0]
    form.properties.update({
        "resizable": False,
        "minimize_button": False,
        "maximize_button": False,
        "start_centered": False,
    })
    label = form.create_component("label", 8, 8)
    label.events["click"] = next(program.all_subroutines()).id
    form.components.append(label)

    application = next(
        item.content for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert "WS_THICKFRAME" not in application
    assert "WS_MINIMIZEBOX" not in application
    assert "WS_MAXIMIZEBOX" not in application
    assert "CenterWindow();" not in application
    assert "SS_NOTIFY" in application
    assert 'std::strcmp(eventKey, "click")' in application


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


def test_mfc_build_uses_static_mfc_and_crt_flags(tmp_path):
    """窗口程序静态链接 MFC/CRT，便携产物不依赖目标机预装运行库。"""
    manager = BuildManager()
    resource = tmp_path / ".compile" / "SuMfcApplication.rc"
    resource.parent.mkdir()
    resource.write_text("", encoding="utf-8")

    compiler = tmp_path / "tools" / "msvc" / "cl.exe"
    compiler.parent.mkdir(parents=True)
    compiler.write_bytes(b"cl")
    resource_compiler = tmp_path / "tools" / "msvc" / "rc.exe"
    resource_compiler.write_bytes(b"rc")
    commands = manager._build_commands(
        create_project("window", "窗口示例"),
        tmp_path,
        BuildConfiguration(auto_toolchain=False, name="Debug"),
        tmp_path / "generated",
        str(compiler),
        "executable",
        resource.parent,
        [Path("main.cpp")],
        resource.parent / "app.exe",
        [],
        {"PATH": str(compiler.parent)},
    )

    command = commands[-1]
    assert "/MT" in command
    assert "/MDd" not in command
    assert "/D_AFXDLL" not in command
    assert "/INCLUDE:wWinMain" in command
    assert "/NODEFAULTLIB:libcmt.lib" in command
    assert "uafxcw.lib" in command
    assert "libcmt.lib" in command
    assert "/MP" in command
    assert "/FS" in command
    assert "/DEBUG" in command
    assert "/PDB:app.pdb" in command


def test_mfc_win32_build_uses_decorated_static_entry_symbol(tmp_path):
    """Win32 静态 MFC 入口带 stdcall 名称修饰，链接参数必须匹配。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    compiler = tmp_path / "cl.exe"
    compiler.write_bytes(b"cl")

    commands = manager._build_commands(
        create_project("window", "窗口示例"),
        tmp_path,
        BuildConfiguration(auto_toolchain=False, name="Release", platform="Win32"),
        tmp_path / "generated",
        str(compiler),
        "executable",
        compile_root,
        [Path("main.cpp")],
        compile_root / "app.exe",
        [],
        {"PATH": str(tmp_path)},
    )

    assert "/INCLUDE:_wWinMain@16" in commands[-1]


def test_manual_non_msvc_configuration_is_rejected_before_visual_studio_probe(tmp_path):
    compiler = tmp_path / "g++.exe"
    compiler.write_text("", encoding="utf-8")
    configuration = BuildConfiguration(auto_toolchain=False, compiler=str(compiler))

    status = detect_msvc_environment(tmp_path, configuration)

    assert status["compiler"] == str(compiler.resolve())
    assert "不是 cl.exe" in status["error"]


def test_msvc_environment_command_keeps_spaces_in_vcvarsall_path(monkeypatch, tmp_path):
    """验证 vcvarsall 路径作为独立参数传给 cmd，不产生反斜杠引号。"""
    installation = tmp_path / "Program Files" / "Microsoft Visual Studio"
    vcvarsall = installation / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
    vcvarsall.parent.mkdir(parents=True)
    vcvarsall.write_text("@echo off", encoding="utf-8")
    calls: list[list[str]] = []

    monkeypatch.setattr(environment_module.os, "name", "nt")
    monkeypatch.setattr(environment_module, "ide_tools_root", lambda: tmp_path / "empty-tools")
    monkeypatch.setattr(environment_module, "_find_vswhere", lambda _environment: "vswhere.exe")
    monkeypatch.setattr(environment_module, "_has_mfc_headers", lambda _environment: True)

    def resolve(command, _root, environment):
        path = next((value for key, value in environment.items() if key.casefold() == "path"), "")
        return "C:/VS/cl.exe" if command == "cl.exe" and "C:\\VS\\bin" in path else ""

    monkeypatch.setattr(environment_module, "resolve_executable", resolve)

    def run(command, **_kwargs):
        calls.append(command)
        if command[0] == "vswhere.exe":
            return subprocess.CompletedProcess(command, 0, str(installation), "")
        return subprocess.CompletedProcess(command, 0, "Path=C:\\VS\\bin\n", "")

    monkeypatch.setattr(environment_module.subprocess, "run", run)
    status = environment_module.detect_msvc_environment(tmp_path, BuildConfiguration(platform="x64"))

    assert status["error"] == ""
    assert calls[1][:6] == ["cmd.exe", "/d", "/s", "/c", "call", str(vcvarsall)]
    assert "\\\"" not in subprocess.list2cmdline(calls[1])
    assert calls[1][-4:] == [">", "nul", "&&", "set"]


def test_msvc_environment_replaces_case_variant_path_after_vcvarsall(monkeypatch, tmp_path):
    """vcvarsall 返回 Path 时必须覆盖进程中的 PATH，确保 cl.exe 从新环境解析。"""
    vcvarsall = tmp_path / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
    vcvarsall.parent.mkdir(parents=True)
    vcvarsall.write_text("@echo off", encoding="utf-8")
    monkeypatch.setattr(environment_module.os, "name", "nt")
    monkeypatch.setattr(environment_module, "ide_tools_root", lambda: tmp_path / "empty-tools")
    monkeypatch.setattr(environment_module, "_find_vswhere", lambda _environment: "vswhere.exe")
    monkeypatch.setattr(environment_module, "_has_mfc_headers", lambda _environment: True)

    def resolve(command, _root, environment):
        if command == "cl.exe":
            path = next(value for key, value in environment.items() if key.casefold() == "path")
            return "C:/VS/bin/cl.exe" if path == r"C:\VS\bin" else ""
        return ""

    monkeypatch.setattr(environment_module, "resolve_executable", resolve)

    def run(command, **_kwargs):
        if command[0] == "vswhere.exe":
            return subprocess.CompletedProcess(command, 0, str(tmp_path), "")
        return subprocess.CompletedProcess(command, 0, "Path=C:\\VS\\bin\n", "")

    monkeypatch.setattr(environment_module.subprocess, "run", run)
    status = environment_module.detect_msvc_environment(
        tmp_path,
        BuildConfiguration(platform="x64", environment={"PATH": r"C:\\old"}),
    )

    assert status["error"] == ""
    assert status["compiler"] == "C:/VS/bin/cl.exe"


def test_find_msvc_compiler_scans_loaded_path_directly(tmp_path):
    """已加载的 MSVC PATH 即使无法调用 shutil.which 也能找到 cl.exe。"""
    compiler_dir = tmp_path / "Visual Studio" / "VC" / "bin"
    compiler_dir.mkdir(parents=True)
    compiler = compiler_dir / "cl.exe"
    compiler.write_bytes(b"cl")

    found = environment_module._find_msvc_compiler({"Path": str(compiler_dir)})

    assert found == str(compiler.resolve())


def test_portable_msvc_environment_is_preferred_over_visual_studio_probe(monkeypatch, tmp_path):
    """IDE 内置 MFC 环境完整时不再依赖本机 Visual Studio。"""
    bundle_root = tmp_path / "tools" / "msvc"
    for relative in (
        "compiler/bin/HostX64/x64/cl.exe",
        "compiler/bin/HostX64/x64/link.exe",
        "compiler/atlmfc/include/afxwin.h",
        "compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
        "compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
        "compiler/include/vector",
        "compiler/lib/x64/libcmt.lib",
        "compiler/lib/x64/libcmtd.lib",
        "windows_sdk/include/um/Windows.h",
        "windows_sdk/include/ucrt/corecrt.h",
        "windows_sdk/include/shared/sdkddkver.h",
        "windows_sdk/include/winrt/windows.foundation.h",
        "windows_sdk/include/cppwinrt/winrt/base.h",
        "windows_sdk/lib/ucrt/x64/ucrt.lib",
        "windows_sdk/lib/um/x64/kernel32.lib",
        "windows_sdk/bin/x64/rc.exe",
        "debuggers/x64/cdb.exe",
        "debuggers/x64/dbgeng.dll",
        "debuggers/x64/breakin.exe",
    ):
        path = bundle_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"tool")
    (bundle_root / "manifest.json").write_text(
        '{"msvc_version":"14.29.30133","windows_sdk_version":"10.0.19041.0"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(environment_module, "ide_tools_root", lambda: tmp_path / "tools")
    monkeypatch.setattr(environment_module, "_find_vswhere", lambda _environment: pytest.fail("不应探测 Visual Studio"))

    status = detect_msvc_environment(tmp_path, BuildConfiguration(platform="x64"))

    assert status["error"] == ""
    assert status["compiler"] == str((bundle_root / "compiler/bin/HostX64/x64/cl.exe").resolve())
    assert status["debugger"].endswith("debuggers\\x64\\cdb.exe")
    assert status["vcvarsall"].endswith("manifest.json")

    repeated = detect_msvc_environment(tmp_path, BuildConfiguration(platform="x64"))

    assert repeated == status
    assert repeated["environment"] is not status["environment"]


def test_portable_msvc_environment_reports_missing_platform_files(tmp_path):
    bundle = tmp_path / "msvc"
    bundle.mkdir()
    (bundle / "manifest.json").write_text(
        '{"msvc_version":"14.29.30133","windows_sdk_version":"10.0.19041.0"}',
        encoding="utf-8",
    )

    environment, error = portable_msvc_environment(bundle, "x64", {"PATH": "C:/old"})

    assert environment["PATH"] == "C:/old"
    assert "不完整" in error
    assert inspect_msvc_bundle(bundle)["ready"] is False


def test_portable_msvc_environment_exposes_cdb_for_debugging(tmp_path, monkeypatch):
    """MFC 环境检测应同时返回随附 CDB 路径。"""
    bundle_root = tmp_path / "tools" / "msvc"
    for relative in (
        "compiler/bin/HostX64/x64/cl.exe",
        "compiler/bin/HostX64/x64/link.exe",
        "compiler/include/vector",
        "compiler/atlmfc/include/afxwin.h",
        "compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
        "compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
        "compiler/lib/x64/libcmt.lib",
        "compiler/lib/x64/libcmtd.lib",
        "windows_sdk/include/um/Windows.h",
        "windows_sdk/include/ucrt/corecrt.h",
        "windows_sdk/include/shared/sdkddkver.h",
        "windows_sdk/include/winrt/windows.foundation.h",
        "windows_sdk/include/cppwinrt/winrt/base.h",
        "windows_sdk/lib/ucrt/x64/ucrt.lib",
        "windows_sdk/lib/um/x64/kernel32.lib",
        "windows_sdk/bin/x64/rc.exe",
        "debuggers/x64/cdb.exe",
        "debuggers/x64/breakin.exe",
        "debuggers/x64/dbgeng.dll",
    ):
        path = bundle_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"tool")
    (bundle_root / "manifest.json").write_text(
        '{"msvc_version":"14.29.30133","windows_sdk_version":"10.0.19041.0"}',
        encoding="utf-8",
    )
    monkeypatch.setattr(environment_module, "ide_tools_root", lambda: tmp_path / "tools")

    status = detect_msvc_environment(tmp_path, BuildConfiguration(platform="x64"))

    assert status["error"] == ""
    assert status["debugger"].endswith("debuggers\\x64\\cdb.exe")


def test_msvc_collector_selects_latest_complete_mfc_toolset(monkeypatch, tmp_path):
    installation = tmp_path / "Visual Studio"
    for version in ("14.29.30133", "14.44.35207"):
        root = installation / "VC" / "Tools" / "MSVC" / version
        for relative in (
            "bin/HostX64/x64/cl.exe",
            "atlmfc/include/afxwin.h",
            "atlmfc/lib/spectre/x64/uafxcw.lib",
            "atlmfc/lib/spectre/x64/uafxcwd.lib",
        ):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"tool")
    monkeypatch.setattr(msvc_bundle_module, "_visual_studio_installations", lambda: [installation])

    source, version, selected_installation = msvc_bundle_module._select_msvc_source()

    assert version == "14.44.35207"
    assert source.name == version
    assert selected_installation == installation


def test_msvc_bundle_manifest_does_not_publish_local_source_paths():
    """便携清单只记录版本，不泄露收集机器的本地安装路径。"""
    source = Path(msvc_bundle_module.__file__).read_text(encoding="utf-8")

    assert '"source_installation"' not in source
    assert '"source_windows_sdk"' not in source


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


@pytest.mark.ui
def test_form_designer_toolbox_click_places_default_size_once(qtbot):
    """工具箱单击后，画布单击只创建一次默认尺寸组件。"""
    document = ProjectDocument(create_project("window", "单击创建测试"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)
    button_item = next(
        page.toolbox.item(index)
        for index in range(page.toolbox.count())
        if page.toolbox.item(index).data(Qt.ItemDataRole.UserRole) == "button"
    )

    qtbot.mouseClick(
        page.toolbox.viewport(),
        Qt.MouseButton.LeftButton,
        pos=page.toolbox.visualItemRect(button_item).center(),
    )
    assert page.canvas.pending_component_kind == "button"

    qtbot.mouseClick(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(120, 88))

    component = document.program.forms[0].components[0]
    assert (component.x, component.y, component.width, component.height) == (120, 88, 96, 32)
    assert page.canvas.pending_component_kind == ""
    assert page.toolbox.currentItem() is None

    qtbot.mouseClick(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(280, 180))
    assert len(document.program.forms[0].components) == 1


@pytest.mark.ui
def test_form_designer_placement_preview_waits_for_drag_threshold(qtbot):
    """按下和轻微移动不显示放置框，超过拖动阈值后才显示。"""
    document = ProjectDocument(create_project("window", "放置预览阈值测试"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)
    button_item = next(
        page.toolbox.item(index)
        for index in range(page.toolbox.count())
        if page.toolbox.item(index).data(Qt.ItemDataRole.UserRole) == "button"
    )

    qtbot.mouseClick(
        page.toolbox.viewport(),
        Qt.MouseButton.LeftButton,
        pos=page.toolbox.visualItemRect(button_item).center(),
    )
    origin = QPoint(120, 88)
    qtbot.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=origin)

    assert page.canvas._placement_band.isVisible() is False
    assert len(form.components) == 0

    qtbot.mouseMove(page.canvas, origin + QPoint(2, 2))
    assert page.canvas._placement_band.isVisible() is False

    qtbot.mouseMove(page.canvas, origin + QPoint(20, 20))
    assert page.canvas._placement_band.isVisible() is True
    assert page.canvas._placement_band.geometry() == QRect(120, 88, 20, 20)

    qtbot.mouseMove(page.canvas, origin + QPoint(60, 24))
    assert page.canvas._placement_band.geometry() == QRect(120, 88, 60, 24)

    qtbot.mouseRelease(
        page.canvas,
        Qt.MouseButton.LeftButton,
        pos=origin + QPoint(60, 24),
    )
    assert page.canvas._placement_band.isVisible() is False
    assert len(form.components) == 1
    component = form.components[0]
    assert (component.x, component.y, component.width, component.height) == (120, 88, 96, 32)


@pytest.mark.ui
def test_form_designer_toolbox_drag_uses_rectangle_and_default_minimum(qtbot):
    """拖动尺寸按网格创建，任一方向小于默认值时只回退该方向。"""
    document = ProjectDocument(create_project("window", "拖动创建测试"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)
    button_item = next(
        page.toolbox.item(index)
        for index in range(page.toolbox.count())
        if page.toolbox.item(index).data(Qt.ItemDataRole.UserRole) == "button"
    )

    qtbot.mouseClick(
        page.toolbox.viewport(),
        Qt.MouseButton.LeftButton,
        pos=page.toolbox.visualItemRect(button_item).center(),
    )
    qtbot.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(40, 48))
    qtbot.mouseMove(page.canvas, QPoint(180, 58), 50)
    assert page.canvas._placement_band.geometry() == QRect(40, 48, 140, 10)
    qtbot.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(180, 58))

    component = document.program.forms[0].components[0]
    assert (component.x, component.y) == (40, 48)
    assert (component.width, component.height) == (144, 32)

    qtbot.mouseClick(
        page.toolbox.viewport(),
        Qt.MouseButton.LeftButton,
        pos=page.toolbox.visualItemRect(button_item).center(),
    )
    qtbot.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(320, 240))
    qtbot.mouseMove(page.canvas, QPoint(190, 160), 50)
    assert page.canvas._placement_band.geometry() == QRect(190, 160, 130, 80)
    qtbot.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(190, 160))

    reverse = document.program.forms[0].components[1]
    assert (reverse.x, reverse.y, reverse.width, reverse.height) == (192, 160, 136, 80)
    assert page.canvas._placement_band.isVisible() is False


@pytest.mark.ui
def test_form_designer_preview_cancels_pending_component_placement(qtbot):
    """进入预览模式时必须清除工具箱和画布的一次性放置状态。"""
    document = ProjectDocument(create_project("window", "预览取消创建测试"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    label_item = next(
        page.toolbox.item(index)
        for index in range(page.toolbox.count())
        if page.toolbox.item(index).data(Qt.ItemDataRole.UserRole) == "label"
    )
    page.toolbox.setCurrentItem(label_item)
    page._select_toolbox_component(label_item)

    page.set_preview_mode(True)

    assert page.canvas.pending_component_kind == ""
    assert page.toolbox.currentItem() is None
    assert page.canvas.cursor().shape() == Qt.CursorShape.ArrowCursor


def test_form_designer_loads_registered_component_and_requests_its_support_library(qtbot):
    """支持库组件进入设计器时应自动请求项目引用，也允许工具栏再次显式加载。"""
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    requests = QSignalSpy(page.support_library_requested)
    register_component_definition(ComponentDefinition(
        key="library_widget",
        display_name="支持库组件",
        name_prefix="支持库组件",
        default_text="组件",
        default_width=120,
        default_height=40,
        module_id="widget_library",
    ))
    try:
        page.reload_components()
        toolbox_keys = {
            page.toolbox.item(index).data(Qt.ItemDataRole.UserRole)
            for index in range(page.toolbox.count())
        }

        page._add_component("library_widget", 96, 64)

        assert "library_widget" in toolbox_keys
        assert requests.count() == 1
        assert requests.at(0) == ["widget_library"]
        assert page.design_actions["load_support_library"].isEnabled() is True

        page.load_selected_component_support_library()

        assert requests.count() == 2
        assert requests.at(1) == ["widget_library"]
    finally:
        page.close()
        reset_component_definitions()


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


def test_form_designer_uses_real_preview_controls_and_preview_mode(qtbot):
    """设计态与预览态共用真实控件，切换后可以直接操作控件。"""
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    button = form.create_component("button", 24, 32)
    button.text = "确定"
    button.properties["font_size"] = 15
    edit = form.create_component("edit", 24, 80)
    edit.text = "初始值"
    form.components.extend((button, edit))

    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)

    button_item = page.canvas.items[button.id]
    edit_item = page.canvas.items[edit.id]
    assert isinstance(button_item.preview, QPushButton)
    assert isinstance(edit_item.preview, QLineEdit)
    assert button_item.preview.text() == "确定"
    assert button_item.preview.font().pointSize() == 15
    assert edit_item.preview.text() == "初始值"

    page.set_preview_mode(True)
    assert page.preview_mode is True
    assert button_item.preview.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is False
    assert page.toolbox.isEnabled() is False

    edit_item.preview.setText("修改后的值")
    assert edit_item.preview.text() == "修改后的值"

    page.set_preview_mode(False)
    assert button_item.preview.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents) is True
    assert page.toolbox.isEnabled() is True


def test_custom_component_can_use_basic_qt_preview_class(qtbot):
    """第三方组件可通过白名单基础 Qt 类获得与内置控件一致的设计预览。"""
    document = ProjectDocument(create_project("window", "窗口示例"))
    form = document.program.forms[0]
    register_component_definition(ComponentDefinition(
        key="preview_button",
        display_name="预览按钮",
        name_prefix="预览按钮",
        default_text="预览",
        default_width=100,
        default_height=32,
        preview=ComponentPreviewDefinition("QPushButton", "预览"),
        module_id="preview-library",
    ))
    try:
        component = form.create_component("preview_button", 24, 24)
        form.components.append(component)
        page = FormDesignerPage(document, form.id)
        qtbot.addWidget(page)

        assert isinstance(page.canvas.items[component.id].preview, QPushButton)
    finally:
        reset_component_definitions()


@pytest.mark.ui
def test_form_canvas_uses_consistent_window_frame_and_component_styles(qtbot):
    """窗体框架和全部组件应在画布内使用同一套浅色 Windows 风格。"""
    document = ProjectDocument(create_project("window", "统一样式窗口"))
    form = document.program.forms[0]
    form.width = 640
    form.height = 400
    expected_types = {
        "label": QLabel,
        "button": QPushButton,
        "edit": QLineEdit,
        "multiline_edit": QPlainTextEdit,
        "checkbox": QCheckBox,
        "radio": QRadioButton,
        "combo": QComboBox,
        "listbox": QListWidget,
        "picture": QLabel,
    }
    for index, kind in enumerate(expected_types):
        component = form.create_component(kind, 16 + index * 8, 16 + index * 8)
        form.components.append(component)

    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)

    assert page.window_frame.form_title == "统一样式窗口"
    assert page.window_frame.width() == form.width + FORM_FRAME_BORDER * 2
    assert page.window_frame.height() == form.height + FORM_TITLE_BAR_HEIGHT + FORM_FRAME_BORDER * 2
    assert page.canvas.geometry().x() == FORM_FRAME_BORDER
    assert page.canvas.geometry().y() == FORM_FRAME_BORDER + FORM_TITLE_BAR_HEIGHT
    assert page.canvas.size().width() == form.width
    assert page.canvas.size().height() == form.height
    assert page.window_frame.caption_button_kinds() == ("minimize", "maximize", "close")

    for component in form.components:
        preview = page.canvas.items[component.id].preview
        assert isinstance(preview, expected_types[component.kind])
        assert preview.property("componentKind") == component.kind
        assert preview.styleSheet()
        expected_color = "#6b6b6b" if component.kind == "picture" else "#202124"
        assert preview.palette().color(preview.foregroundRole()).name() == expected_color

    frame_image = page.window_frame.grab().toImage()
    assert frame_image.pixelColor(200, 12).name() == "#0078d7"
    design_image = page.canvas.grab().toImage()
    assert design_image.pixelColor(8, 8).name() == "#d4d4d4"
    page.set_preview_mode(True)
    preview_image = page.canvas.grab().toImage()
    assert preview_image.pixelColor(8, 8).name() == "#f0f0f0"

    form.properties.update({"minimize_button": False, "maximize_button": False})
    page.refresh_from_document()
    assert page.window_frame.caption_button_kinds() == ("close",)


@pytest.mark.ui
def test_selected_component_overlay_keeps_real_preview_visible(qtbot):
    """选中框只绘制边线和手柄，不能再用白色背景遮住真实控件。"""
    document = ProjectDocument(create_project("window", "选中框测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 24, 24)
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    qtbot.wait(20)
    item = page.canvas.items[component.id]
    sample = (12, 12)
    before = item.grab().toImage().pixelColor(*sample)

    page.select_component(component.id)
    qtbot.wait(20)

    after = item.grab().toImage().pixelColor(*sample)
    assert item.overlay.isVisible() is True
    assert item.preview.isVisible() is True
    assert after == before
    assert after.name() != "#ffffff"


@pytest.mark.ui
def test_property_event_row_is_read_only_and_requests_handler_on_double_click(qtbot):
    """事件绑定只读显示唯一函数，双击负责创建或打开事件函数。"""
    from ui.form_property_editor import FormPropertyEditor

    document = ProjectDocument(create_project("window", "事件属性测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)
    editor.show_node(document.program, "form_component", component.id)

    requests = QSignalSpy(editor.event_handler_requested)
    binding = editor._event_controls[0]
    assert not isinstance(binding, QComboBox)
    assert binding.isReadOnly() is True
    assert binding.property("eventTarget") == ""
    assert binding.placeholderText() == "未绑定（双击创建）"
    binding.double_clicked.emit()
    assert requests.count() == 1
    assert requests.at(0) == [component.id, "click"]

    component.events["click"] = next(document.program.all_subroutines()).id
    editor.show_node(document.program, "form_component", component.id)
    assert editor._event_controls[0].text().endswith("." + next(document.program.all_subroutines()).name)
    assert editor._event_controls[0].property("eventTarget") == component.events["click"]
    editor._event_controls[0].double_clicked.emit()
    assert requests.count() == 2


@pytest.mark.ui
def test_property_panel_uses_chinese_component_interfaces_and_keeps_stable_keys(qtbot):
    """属性面板显示头文件中文名称，提交属性时继续使用稳定英文 key。"""
    from ui.form_property_editor import FormPropertyEditor

    register_component_definition(ComponentDefinition(
        key="localized_widget",
        display_name="中文组件",
        name_prefix="中文组件",
        default_text="",
        default_width=120,
        default_height=32,
        properties=("accent",),
        methods=("set_accent",),
        property_defaults=(("accent", "blue"),),
        property_interfaces=(ComponentInterfaceDefinition("accent", "强调色"),),
        method_interfaces=(ComponentInterfaceDefinition("set_accent", "设置强调色"),),
    ))
    document = ProjectDocument(create_project("window", "中文接口测试"))
    form = document.program.forms[0]
    component = form.create_component("localized_widget", 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)
    changes = QSignalSpy(editor.property_changed)

    editor.show_node(document.program, "form_component", component.id)

    property_label, property_control = editor._dynamic_rows["custom_property:accent"]
    method_label, _method_control = editor._dynamic_rows["method:set_accent"]
    assert property_label.text() == "强调色"
    assert method_label.text() == "方法 · 设置强调色"
    assert isinstance(property_control, QLineEdit)
    property_control.setText("red")
    property_control.editingFinished.emit()
    assert changes.count() == 1
    assert changes.at(0) == [
        "form_component",
        component.id,
        "property:accent",
        "red",
    ]


@pytest.mark.ui
def test_property_panel_uses_library_groups_and_keeps_fields_inside_parent(qtbot):
    """支持库自定义分组应进入独立分组，窄面板中的字段不得越过父容器。"""
    from ui.form_property_editor import FormPropertyEditor

    register_component_definition(ComponentDefinition(
        key="grouped_widget",
        display_name="分组组件",
        name_prefix="分组组件",
        default_text="",
        default_width=120,
        default_height=32,
        properties=("accent",),
        property_defaults=(("accent", "blue"),),
        property_interfaces=(
            ComponentInterfaceDefinition("accent", "强调色", group_name="外观"),
        ),
    ))
    document = ProjectDocument(create_project("window", "属性分组测试"))
    form = document.program.forms[0]
    component = form.create_component("grouped_widget", 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)
    editor.resize(220, 480)
    editor.show()

    editor.show_node(document.program, "form_component", component.id)
    QApplication.processEvents()

    control = editor._dynamic_rows["custom_property:accent"][1]
    assert editor._dynamic_row_groups["custom_property:accent"] == "外观"
    assert editor._group_boxes["外观"].isVisible() is True
    assert editor.position_layout.itemAtPosition(0, 1).widget() is editor.x_spin
    assert editor.position_layout.itemAtPosition(0, 3).widget() is editor.width_spin
    assert editor.position_layout.itemAtPosition(1, 1).widget() is editor.y_spin
    assert editor.position_layout.itemAtPosition(1, 3).widget() is editor.height_spin
    control_right = control.mapTo(editor._scroll_content, control.rect().bottomRight()).x()
    assert control_right <= editor._scroll_content.contentsRect().right()


@pytest.mark.ui
def test_property_panel_uses_header_types_for_custom_font_and_color_selectors(qtbot):
    """第三方支持库的字体型和颜色型属性应使用专用选择器。"""
    from ui.form_property_editor import FormPropertyEditor

    register_component_definition(ComponentDefinition(
        key="typed_widget",
        display_name="类型组件",
        name_prefix="类型组件",
        default_text="",
        default_width=120,
        default_height=32,
        properties=("custom_font", "accent"),
        property_defaults=(("custom_font", "Segoe UI"), ("accent", "#123456")),
        property_interfaces=(
            ComponentInterfaceDefinition("custom_font", "自定义字体", type_name="字体型"),
            ComponentInterfaceDefinition("accent", "强调色", type_name="颜色型"),
        ),
    ))
    document = ProjectDocument(create_project("window", "类型选择器测试"))
    form = document.program.forms[0]
    component = form.create_component("typed_widget", 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)

    editor.show_node(document.program, "form_component", component.id)

    font_control = editor._dynamic_rows["custom_property:custom_font"][1]
    color_control = editor._dynamic_rows["custom_property:accent"][1]
    assert isinstance(font_control, QFontComboBox)
    assert isinstance(font_control, LimitedFontComboBox)
    assert font_control.isEditable() is False
    assert font_control.maxVisibleItems() == FONT_COMBO_VISIBLE_ROWS
    assert "combobox-popup: 0" in font_control.styleSheet()
    assert isinstance(color_control, QPushButton)
    assert color_control.text() == "#123456".upper()


@pytest.mark.ui
def test_property_panel_edits_supported_component_font_properties(qtbot):
    """基础组件字体使用专用选择控件，并提交支持库声明的稳定 key。"""
    from ui.form_property_editor import FormPropertyEditor

    document = ProjectDocument(create_project("window", "组件字体属性测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)
    changes = QSignalSpy(editor.property_changed)

    editor.show_node(document.program, "form_component", component.id)

    assert editor._dynamic_rows["component:font_family"][0].text() == "字体"
    assert editor._dynamic_rows["component:font_size"][0].text() == "字号"
    assert editor._font_family_combo.isHidden() is False
    assert editor._font_family_combo.isEditable() is False
    assert isinstance(editor._font_family_combo, LimitedFontComboBox)
    assert editor._font_family_combo.maxVisibleItems() == FONT_COMBO_VISIBLE_ROWS
    assert "combobox-popup: 0" in editor._font_family_combo.styleSheet()
    assert editor._font_size_spin.isHidden() is False
    assert editor._font_size_spin.value() == 9
    assert editor._component_checks["font_bold"].isHidden() is False
    assert editor._component_checks["font_italic"].isHidden() is False
    assert editor._component_checks["font_underline"].isHidden() is False
    assert editor._text_color_button.isHidden() is False
    assert editor._background_color_button.isHidden() is False
    assert editor._text_color_button.color == "#202124"
    assert editor._background_color_button.color == "#f5f5f5"
    for field in ("font_bold", "font_italic", "font_underline"):
        assert isinstance(editor._component_checks[field], QToolButton)
        assert editor._component_checks[field].text() == ""
        assert editor._component_checks[field].icon().isNull() is False
    assert editor._dynamic_row_groups["component:font_styles"] == "字体"
    assert editor._dynamic_row_groups["component:alignment"] == "字体"
    assert all(button.text() == "" for button in editor._alignment_buttons.values())
    assert all(not button.icon().isNull() for button in editor._alignment_buttons.values())

    editor._font_size_spin.setValue(15)
    editor._font_size_spin.editingFinished.emit()
    assert changes.at(changes.count() - 1) == [
        "form_component",
        component.id,
        "property:font_size",
        15,
    ]

    editor._text_color_button.color_changed.emit("#123456")
    assert changes.at(changes.count() - 1) == [
        "form_component",
        component.id,
        "property:text_color",
        "#123456",
    ]


@pytest.mark.ui
@pytest.mark.parametrize(
    ("kind", "hidden_rows"),
    (
        ("label", ("component:tab_stop",)),
        ("picture", ("component:tab_stop",)),
        ("checkbox", ("component:alignment",)),
        ("radio", ("component:alignment",)),
        ("combo", ("core:text", "component:alignment")),
        ("listbox", ("core:text", "component:alignment")),
    ),
)
def test_property_panel_hides_properties_unsupported_by_component_library(
    qtbot,
    kind,
    hidden_rows,
):
    """属性面板只显示当前组件支持库头文件实际声明的属性。"""
    from ui.form_property_editor import FormPropertyEditor

    document = ProjectDocument(create_project("window", "组件属性能力测试"))
    form = document.program.forms[0]
    component = form.create_component(kind, 24, 24)
    form.components.append(component)
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)

    editor.show_node(document.program, "form_component", component.id)

    for row_key in hidden_rows:
        assert editor._dynamic_rows[row_key][1].isHidden() is True


@pytest.mark.ui
def test_designer_preview_applies_supported_font_styles_and_colors(qtbot):
    """设计预览应使用支持库声明的字体样式、文字颜色和背景颜色。"""
    document = ProjectDocument(create_project("window", "组件外观预览测试"))
    form = document.program.forms[0]
    component = form.create_component("label", 24, 24)
    component.properties.update({
        "font_bold": True,
        "font_italic": True,
        "font_underline": True,
        "text_color": "#123456",
        "background_color": "#fedcba",
    })
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()

    preview = page.canvas.items[component.id].preview
    assert preview.font().bold() is True
    assert preview.font().italic() is True
    assert preview.font().underline() is True
    assert "color: #123456" in preview.styleSheet()
    assert "background: #fedcba" in preview.styleSheet()


@pytest.mark.ui
def test_designer_double_click_requests_supported_component_event(qtbot):
    """设计器双击已选中的支持组件应请求创建双击事件。"""
    document = ProjectDocument(create_project("window", "设计器事件测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 24, 24)
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    page.select_component(component.id)

    requests = QSignalSpy(page.event_handler_requested)
    item = page.canvas.items[component.id]
    QTest.mouseDClick(item.overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, item.overlay.rect().center())

    assert requests.count() == 1
    assert requests.at(0) == [form.id, component.id, "double_click"]


@pytest.mark.ui
def test_resize_handles_are_outside_colored_and_single_selection_has_no_border(qtbot):
    """单选组件只显示组件外侧的蓝色缩放点，不绘制组件选中边框。"""
    document = ProjectDocument(create_project("window", "外侧缩放点测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 48, 48)
    component.width = 80
    component.height = 32
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    page.select_component(component.id)
    qtbot.wait(20)

    item = page.canvas.items[component.id]
    assert item.overlay.parentWidget() is page.canvas
    assert item.overlay.geometry().getRect() == (
        item.x() - HANDLE_MARGIN,
        item.y() - HANDLE_MARGIN,
        item.width() + HANDLE_MARGIN * 2,
        item.height() + HANDLE_MARGIN * 2,
    )
    component_rect = QRect(HANDLE_MARGIN, HANDLE_MARGIN, item.width(), item.height())
    handles = item._handle_rects()
    assert len(handles) == 8
    assert all(not component_rect.intersects(rect) for rect in handles.values())
    assert page.canvas.selection_overlay.isVisible() is False

    overlay_image = item.overlay.grab().toImage()
    handle_color = overlay_image.pixelColor(handles["rb"].center()).name()
    assert handle_color == "#3d9bf2"
    assert HANDLE_SIZE == 7


@pytest.mark.ui
def test_designer_component_and_resize_handles_use_matching_cursors(qtbot):
    """组件本体显示移动指针，八个缩放点显示对应方向的调整指针。"""
    document = ProjectDocument(create_project("window", "设计器鼠标指针测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 48, 48)
    component.width = 80
    component.height = 32
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    page.select_component(component.id)
    qtbot.wait(20)

    item = page.canvas.items[component.id]
    expected_cursors = {
        "lt": Qt.CursorShape.SizeFDiagCursor,
        "t": Qt.CursorShape.SizeVerCursor,
        "rt": Qt.CursorShape.SizeBDiagCursor,
        "l": Qt.CursorShape.SizeHorCursor,
        "r": Qt.CursorShape.SizeHorCursor,
        "lb": Qt.CursorShape.SizeBDiagCursor,
        "b": Qt.CursorShape.SizeVerCursor,
        "rb": Qt.CursorShape.SizeFDiagCursor,
    }
    for handle, cursor in expected_cursors.items():
        position = item._handle_rects()[handle].center()
        move_event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(position),
            QPointF(item.overlay.mapToGlobal(position)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(item.overlay, move_event)
        assert item.overlay.cursor().shape() == cursor

    component_center = QPoint(
        HANDLE_MARGIN + item.width() // 2,
        HANDLE_MARGIN + item.height() // 2,
    )
    move_event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(component_center),
        QPointF(item.overlay.mapToGlobal(component_center)),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(item.overlay, move_event)
    assert item.overlay.cursor().shape() == Qt.CursorShape.SizeAllCursor
    assert item.cursor().shape() == Qt.CursorShape.SizeAllCursor


@pytest.mark.ui
def test_external_resize_handle_updates_component_geometry(qtbot):
    """从组件外侧拖动右下缩放点后应提交吸附后的组件尺寸。"""
    document = ProjectDocument(create_project("window", "外侧缩放交互测试"))
    form = document.program.forms[0]
    component = form.create_component("button", 48, 48)
    component.width = 80
    component.height = 32
    form.components.append(component)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    page.select_component(component.id)
    qtbot.wait(20)

    item = page.canvas.items[component.id]
    handle = item._handle_rects()["rb"].center()
    QTest.mousePress(item.overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, handle)
    target = handle + QPoint(16, 16)
    QTest.mouseMove(item.overlay, target, 50)
    QTest.mouseRelease(item.overlay, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, target)
    qtbot.wait(20)

    updated = document.program.forms[0].find_component(component.id)
    assert updated is not None
    assert (updated.width, updated.height) == (96, 48)


@pytest.mark.ui
def test_form_designer_supports_modifier_multi_selection_and_toolbar_states(qtbot):
    """Ctrl 可切换多选，Shift 可范围选择，工具栏随选区数量更新。"""
    QApplication.clipboard().clear()
    document = ProjectDocument(create_project("window", "多选测试"))
    form = document.program.forms[0]
    components = [form.create_component("button", 24 + index * 120, 32) for index in range(3)]
    form.components.extend(components)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()

    assert page.design_toolbar.objectName() == "FormDesignerToolbar"
    assert page.design_toolbar.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert all(not action.icon().isNull() for action in page.design_actions.values())
    assert page.design_actions["copy"].isEnabled() is False
    assert page.design_actions["select_all"].isEnabled() is True

    page.select_component(components[0].id)
    page.select_component(
        components[2].id,
        int(Qt.KeyboardModifier.ShiftModifier.value),
    )

    assert page.selected_component_ids == [item.id for item in components]
    assert page.active_component_id == components[2].id
    assert all(page.canvas.items[item.id].is_selected for item in components)
    assert page.canvas.items[components[2].id].is_active is True
    assert page.design_actions["align_left"].isEnabled() is True
    assert page.design_actions["space_horizontal"].isEnabled() is True

    # 再按下已选组件时保留整个选区，确保可以直接拖动多选组件。
    page.select_component(components[2].id)
    assert page.selected_component_ids == [item.id for item in components]

    page.select_component(
        components[1].id,
        int(Qt.KeyboardModifier.ControlModifier.value),
    )
    assert page.selected_component_ids == [components[0].id, components[2].id]
    assert page.canvas.items[components[1].id].is_selected is False
    assert page.design_actions["space_horizontal"].isEnabled() is False
    assert page.canvas.selection_overlay.isVisible() is True
    expected_bounds = page.canvas.items[components[0].id].geometry().united(
        page.canvas.items[components[2].id].geometry()
    ).adjusted(-4, -4, 4, 4).intersected(page.canvas.rect())
    assert page.canvas.selection_overlay.bounds_rect == expected_bounds

    page.set_preview_mode(True)
    assert page.design_toolbar.isEnabled() is False
    assert page.canvas.selection_overlay.isVisible() is False


@pytest.mark.ui
def test_form_designer_drag_box_selects_intersecting_components(qtbot):
    """在画布空白处拖动选择框可以一次选中多个相交组件。"""
    document = ProjectDocument(create_project("window", "框选测试"))
    form = document.program.forms[0]
    first = form.create_component("button", 32, 32)
    second = form.create_component("edit", 180, 64)
    third = form.create_component("label", 360, 220)
    form.components.extend((first, second, third))
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.show()
    page.canvas.setFocus()
    qtbot.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(16, 16))
    qtbot.mouseMove(page.canvas, QPoint(340, 180), 50)
    qtbot.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=QPoint(340, 180))

    assert page.selected_component_ids == [first.id, second.id]
    assert page.active_component_id == second.id
    assert page.canvas._selection_band.isVisible() is False
    assert page.design_actions["align_left"].isEnabled() is True


@pytest.mark.ui
def test_form_designer_batch_copy_delete_and_alignment_use_single_history_entries(qtbot):
    """批量布局和剪贴板操作应各自只产生一条可撤销记录。"""
    document = ProjectDocument(create_project("window", "批量操作测试"))
    form = document.program.forms[0]
    first = form.create_component("button", 16, 24)
    second = form.create_component("edit", 160, 72)
    form.components.extend((first, second))
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.select_component(first.id)
    page.select_component(second.id, int(Qt.KeyboardModifier.ControlModifier.value))
    document.history.clear()

    page.align_selected("left")

    current_form = document.program.forms[0]
    assert current_form.find_component(first.id).x == 16
    assert current_form.find_component(second.id).x == 16
    assert len(document.history.past) == 1
    assert document.undo() is True
    page.refresh_from_document()
    assert document.program.forms[0].find_component(second.id).x == 160

    document.history.clear()
    assert page.copy_selected() is True
    page.paste_components()

    assert len(document.program.forms[0].components) == 4
    assert len(page.selected_component_ids) == 2
    assert len(document.history.past) == 1
    pasted = [
        document.program.forms[0].find_component(component_id)
        for component_id in page.selected_component_ids
    ]
    assert [(item.x, item.y) for item in pasted] == [(32, 40), (176, 88)]
    assert len({item.id for item in document.program.forms[0].components}) == 4
    assert len({item.name for item in document.program.forms[0].components}) == 4

    page.delete_selected()
    assert len(document.program.forms[0].components) == 2
    assert len(document.history.past) == 2
    assert document.undo() is True
    assert len(document.program.forms[0].components) == 4
    # Windows 离屏测试退出前释放自定义剪贴板数据，避免 Qt 平台插件析构时继续持有对象。
    QApplication.clipboard().clear()


@pytest.mark.ui
def test_main_window_clipboard_commands_route_to_form_designer(qtbot):
    """主工具栏复制只写剪贴板，粘贴再创建组件。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("window", "主工具栏剪贴板"))
    form = document.program.forms[0]
    component_id = FormEditor(document, form.id).add_component("button", 24, 32)
    window._activate_project_document(document)
    window.open_form_designer(component_id)
    document.history.clear()

    window.copy_current()
    assert len(document.program.forms[0].components) == 1
    assert document.history.can_undo is False

    window.paste_current()
    assert len(document.program.forms[0].components) == 2
    assert len(document.history.past) == 1

    QApplication.clipboard().clear()
    document.dirty = False


@pytest.mark.ui
def test_form_designer_common_layout_commands_and_group_drag(qtbot):
    """等尺寸、等距、层级和多选拖动均保持组内关系并支持批量撤销。"""
    document = ProjectDocument(create_project("window", "布局命令测试"))
    form = document.program.forms[0]
    components = [
        form.create_component("button", 16, 24),
        form.create_component("edit", 144, 80),
        form.create_component("label", 320, 152),
    ]
    components[0].width = 64
    components[1].width = 96
    components[2].width = 120
    form.components.extend(components)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.select_all_components()
    document.history.clear()

    page.match_selected_size("width")
    assert {item.width for item in document.program.forms[0].components} == {120}
    page.align_selected("top")
    assert {item.y for item in document.program.forms[0].components} == {24}
    page.distribute_selected("horizontal")
    ordered = sorted(document.program.forms[0].components, key=lambda item: item.x)
    gaps = [
        ordered[index + 1].x - (ordered[index].x + ordered[index].width)
        for index in range(len(ordered) - 1)
    ]
    assert abs(gaps[0] - gaps[1]) <= 1
    assert len(document.history.past) == 3

    page.clear_selection()
    page.select_component(components[0].id)
    page.reorder_selected(True)
    assert document.program.forms[0].find_component(components[0].id).z_order == 2

    page.select_component(
        components[1].id,
        int(Qt.KeyboardModifier.ControlModifier.value),
    )
    first_before = document.program.forms[0].find_component(components[0].id)
    second_before = document.program.forms[0].find_component(components[1].id)
    starts = {
        components[0].id: (first_before.x, first_before.y),
        components[1].id: (second_before.x, second_before.y),
    }
    document.history.clear()

    page.canvas._begin_interaction(components[1].id, "move")
    page.canvas._preview_group_move(components[1].id, 13, 10)
    page.canvas._commit_group_move(components[1].id)

    moved_form = document.program.forms[0]
    for component_id, (start_x, start_y) in starts.items():
        moved = moved_form.find_component(component_id)
        assert (moved.x, moved.y) == (start_x + 16, start_y + 8)
    assert len(document.history.past) == 1


@pytest.mark.ui
def test_form_designer_context_menu_tracks_selection_and_lock_state(qtbot):
    """右键菜单应提供完整设计命令，并随锁定状态更新可用性。"""
    document = ProjectDocument(create_project("window", "右键菜单测试"))
    form = document.program.forms[0]
    component_id = FormEditor(document, form.id).add_component("button", 24, 32)
    page = FormDesignerPage(document, form.id)
    qtbot.addWidget(page)
    page.select_component(component_id)

    menu = page.build_context_menu()
    actions = {action.text(): action for action in menu.actions() if action.text()}

    assert {
        "查看数据类型定义", "撤销", "重做", "删除", "复制", "剪切", "粘贴",
        "位置及尺寸", "置于顶层", "置于底层", "锁定", "解除锁定",
        "菜单编辑器", "预览", "跳回先前位置", "到对应窗口程序集",
    }.issubset(actions)
    position_menu = actions["位置及尺寸"].menu()
    assert position_menu is not None
    assert {action.text() for action in position_menu.actions()} >= {
        "左对齐", "水平居中", "右对齐", "顶对齐", "垂直居中", "底对齐",
        "等宽", "等高", "横向等距", "纵向等距",
    }
    assert actions["锁定"].isEnabled() is True
    assert actions["解除锁定"].isEnabled() is False

    page.set_selected_locked(True)
    locked = document.program.forms[0].find_component(component_id)
    assert locked is not None and locked.locked is True
    locked_menu = page.build_context_menu()
    locked_actions = {action.text(): action for action in locked_menu.actions() if action.text()}
    assert locked_actions["删除"].isEnabled() is False
    assert locked_actions["剪切"].isEnabled() is False
    assert locked_actions["置于顶层"].isEnabled() is False
    assert locked_actions["锁定"].isEnabled() is False
    assert locked_actions["解除锁定"].isEnabled() is True
    assert page.canvas.items[component_id].locked is True

    page.set_selected_locked(False)
    assert document.program.forms[0].find_component(component_id).locked is False


def test_locked_component_rejects_geometry_layer_and_delete_edits():
    """锁定组件仍可复制查看，但不能移动、调整层级或删除。"""
    document = ProjectDocument(create_project("window", "锁定事务测试"))
    form = document.program.forms[0]
    editor = FormEditor(document, form.id)
    component_id = editor.add_component("button", 24, 32)
    assert editor.set_components_locked((component_id,), True) is True

    with pytest.raises(ValueError, match="已锁定"):
        editor.update_component_geometries({component_id: {"x": 80}})
    with pytest.raises(ValueError, match="已锁定"):
        editor.reorder_components((component_id,), to_front=True)
    with pytest.raises(ValueError, match="已锁定"):
        editor.remove_components((component_id,))

    payload = document.program.forms[0].find_component(component_id).to_dict()
    pasted_id = editor.paste_components((payload,))[0]
    assert document.program.forms[0].find_component(pasted_id).locked is False


def test_form_menu_paths_roundtrip_and_generate_mfc_menu():
    """菜单编辑器保存层级后，MFC 生成器应创建同样的运行时菜单。"""
    lines = ["文件/打开", "文件/退出", "帮助/关于"]
    items = menu_items_from_lines(lines)

    assert menu_item_lines(items) == lines

    program = create_project("window", "菜单生成测试")
    program.forms[0].properties["menu_items"] = items
    source = next(
        item.content
        for item in MfcProjectGenerator().generate(program).files
        if item.relative_path == "SuMfcApplication.cpp"
    )

    assert "suMainMenu.CreateMenu();" in source
    assert 'AppendMenuW(MF_STRING, 40000, L"打开")' in source
    assert 'AppendMenuW(MF_STRING, 40001, L"退出")' in source
    assert 'AppendMenuW(MF_POPUP' in source
    assert 'L"文件"' in source
    assert 'L"帮助"' in source
    assert "SetMenu(&suMainMenu);" in source
    assert "suMainMenu.Detach();" in source
    assert "DrawMenuBar();" in source


@pytest.mark.ui
def test_main_window_previous_location_uses_visit_history(qtbot):
    """设计器的“跳回先前位置”应返回实际访问的上一个标签。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    first = QWidget()
    second = QWidget()
    window.code_tabs.addTab(first, "位置一")
    window.code_tabs.addTab(second, "位置二")
    window.code_tabs.setCurrentWidget(first)
    window._workspace_location_history.clear()
    window._current_workspace_location = first

    window.code_tabs.setCurrentWidget(second)
    window.jump_to_previous_location()

    assert window.code_tabs.currentWidget() is first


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
    editor._component_checks["font_bold"].setChecked(True)
    assert document.program.forms[0].find_component(component_id).properties["font_bold"] is True

    window.undo_current()
    assert document.program.forms[0].find_component(component_id).properties["font_bold"] is False
    assert editor._component_checks["font_bold"].isChecked() is False

    # 这是内存中的临时项目，测试结束时不应触发主窗口的“另存为”对话框。
    # 真实项目仍由 closeEvent 按未保存状态执行保存确认。
    document.dirty = False


@pytest.mark.ui
def test_main_window_creates_event_handler_from_property_panel(qtbot):
    """主窗口接收属性面板请求后应完成创建、绑定并打开代码页。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("window", "自动事件窗口"))
    form = document.program.forms[0]
    component_id = FormEditor(document, form.id).add_component("button", 24, 32)
    window._activate_project_document(document)
    window.open_form_designer(component_id)

    binding = window.property_panel.form_editor._event_controls[0]
    binding.double_clicked.emit()

    component = document.program.forms[0].find_component(component_id)
    assert component is not None
    handler_id = component.events.get("click", "")
    assert handler_id
    handler = document.program.find_subroutine(handler_id)
    assert handler is not None
    assert window.current_page() is not None
    assert window.current_page().document.program.find_subroutine(handler_id) is not None
    document.dirty = False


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
