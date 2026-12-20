"""原生控件注册、生成和实际窗口事件的定向验证。"""

import ctypes
import os
import subprocess
import time
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.win32_generator import Win32ProjectGenerator
from model.ast import Assembly, Statement, Subroutine
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from model.window_form import WindowComponent, isolated_component_definitions
from modules.loader import ModuleLoader

ROOT = Path(__file__).resolve().parents[1]


def sample():
    program = create_project("window_win32", "原生窗口测试")
    form = program.forms[0]
    with isolated_component_definitions():
        registry = ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        assert not registry.diagnostics
        edit = form.create_component("edit", 10, 10)
        button = form.create_component("button", 10, 60)
    edit.text = "中文输入验证"
    action = Subroutine(name="更新标题", statements=[Statement(text=f"{form.name}.标题 = {edit.name}.内容")])
    button.events["click"] = action.id
    form.components.extend([edit, button])
    program.assemblies.append(Assembly(name="窗口程序集", subroutines=[action]))
    program.ensure_code_files()
    return program


def add_extended(form):
    result = {}
    kinds = (
        "progress", "slider", "hscrollbar", "vscrollbar", "spin", "tabs", "tree", "listview",
        "date_picker", "calendar", "picture", "hyperlink", "rich_edit", "common_dialog", "timer",
    )
    for i, kind in enumerate(kinds):
        control = form.create_component(kind, 420 + 260 * (i // 8), 4 + 74 * (i % 8))
        if i < 5:
            control.properties.update(minimum=-20, maximum=120, value=37)
        elif i < 8:
            control.properties.update(items=["首项", "次项"], current_index=1)
        elif i < 10:
            control.properties["date"] = "2025-05-06"
        form.components.append(control)
        result[kind] = control
    return result


def interface_sample():
    """生成全部公开接口的编译样例，仅挂接事件，不执行弹窗或导航。"""
    from compiler.cpp_generator import CppGenerator
    from model.ast import DataType, Parameter
    from model.component_events import event_definition

    program = create_project("window_win32")
    form = program.forms[0]
    action = Subroutine(name="检查组件接口")
    assembly = Assembly(name="接口程序集", subroutines=[action])
    program.assemblies.append(assembly)
    handlers = {}
    counts = [0, 0, 0]
    design_only = set()
    with isolated_component_definitions():
        registry = ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        assert not registry.diagnostics
        for definition in registry.component_definitions.values():
            item = form.create_component(definition.key, 10, 10)
            form.components.append(item)
            for prop in definition.property_interfaces:
                key = {"visible": "get_visible", "text": "get_text"}.get(prop.key, prop.key)
                if not CppGenerator._native_runtime_property(key):
                    design_only.add((item.kind, prop.key))
                    continue
                access = f"{item.name}.{prop.display_name}"
                action.statements.append(Statement(text=f"{access} = {access}"))
                counts[0] += 1
            for method in definition.method_interfaces:
                values = {"文本型": "“内测”", "整数型": "0", "逻辑型": "真"}
                args = ", ".join(values[p.type_name] for p in method.parameters)
                action.statements.append(Statement(text=f"{item.name}.{method.display_name} ({args})"))
                counts[1] += 1
            for key in definition.events:
                if key not in handlers:
                    event = event_definition(key)
                    handler = Subroutine(
                        name=f"处理事件{len(handlers)}", return_type=DataType(event.return_type),
                        parameters=[Parameter(name=p.name, type=DataType(p.type_name)) for p in event.parameters],
                    )
                    if event.return_type != "无返回值":
                        value = "真" if event.return_type == "逻辑型" else "0"
                        handler.statements.append(Statement(text=f"返回 ({value})"))
                    assembly.subroutines.append(handler)
                    handlers[key] = handler.id
                item.events[key] = handlers[key]
                counts[2] += 1
    program.ensure_code_files()
    assert design_only == {
        ("button", "button_type"), ("edit", "multiline"), ("edit", "password"), ("edit", "number_only"),
        ("label", "alignment"), ("listbox", "multi_select"),
    }
    assert counts == [349, 143, 210]
    return program


def test_native_interfaces():
    program = interface_sample()
    project = Win32ProjectGenerator().generate(program)
    assert not project.diagnostics
    source = "\n".join(file.content for file in project.files)
    assert source.count("if (event ==") == 210
    assert source.count("sulang::component_bridge::call_") == 143
    assert 'set_property_text("通用对话框1", "title"' in source
    assert "return " in source and 'event == "feedback"' in source
    label = next(item for item in program.forms[0].components if item.kind == "label")
    label.events["feedback"] = label.events["click"]
    assert "不匹配" in Win32ProjectGenerator().generate(program).diagnostics[0]


def test_native_editor_event_signatures():
    from model.form_events import form_event_keys
    from state.document import ProjectDocument
    from state.form_editor import FormEditor

    with isolated_component_definitions():
        ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        document = ProjectDocument(create_project("window_win32"))
        editor = FormEditor(document, document.program.forms[0].id)
        for key, event in (("label", "feedback"), ("tabs", "tab_changing"), ("spin", "spin_pressed")):
            editor.create_event_handler(editor.add_component(key, 10, 10), event)
        for event in form_event_keys():
            editor.create_event_handler(editor.form.id, event)
        project = Win32ProjectGenerator().generate(document.program)
        assert not project.diagnostics
        source = next(file.content for file in project.files if file.relative_path == "SuWin32Application.cpp")
        assert all(f'if (event == "{key}")' in source for key in form_event_keys())


def test_framework_isolation():
    with isolated_component_definitions():
        for framework, title in (("dui", "DUI界面支持库"), ("win32", "基础组件支持库"), ("dui", "DUI界面支持库")):
            registry = ModuleLoader().discover([ROOT / "lib"], ui_framework=framework)
            button = registry.component_definitions["button"]
            assert registry.modules[button.module_id].name == title
            assert (button.win32 is not None) == (framework == "win32")
            assert (button.dui is not None) == (framework == "dui")
            if framework == "win32":
                assert len(registry.component_definitions) == 22
                assert "visible" in button.properties and "click" in button.events
                assert not registry.component_runtime_preparations


def test_native_generation():
    program = sample()
    item = program.forms[0].components[0]
    assert WindowComponent.from_dict(item.to_dict()).to_dict() == item.to_dict()
    project = Win32ProjectGenerator().generate(program)
    assert not project.diagnostics
    assert "SuWin32Application.cpp" in project.cmake and "duilib" not in project.cmake
    assert "window_runtime.cpp" in project.cmake
    assert any("component_bridge::get_text(" in file.content for file in project.files)
    assert not program.module_references
    assert "SuWin32Manifest.xml" in next(f.content for f in project.files if f.relative_path.endswith(".rc"))
    item.library_id = "sulang-dui-controls"
    assert Win32ProjectGenerator().generate(program).diagnostics


@pytest.mark.skipif(not os.environ.get("SULANG_TEST_LLVM_MINGW"), reason="需要独立 LLVM-MinGW")
@pytest.mark.parametrize("arch,platform", [("x86_64", "x64"), ("i686", "Win32")])
def test_native_window(tmp_path, arch, platform):
    compiler = Path(os.environ["SULANG_TEST_LLVM_MINGW"]) / "bin" / f"{arch}-w64-mingw32-clang++.exe"
    config = BuildConfiguration(compiler=str(compiler.resolve()), platform=platform, auto_toolchain=False)
    program = sample()
    form = program.forms[0]
    with isolated_component_definitions():
        native = ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        for i, kind in enumerate(("label", "checkbox", "radiobutton", "listbox", "combobox")):
            control = form.create_component(kind, 260, 10 + 110 * i)
            if kind in {"listbox", "combobox"}:
                control.properties.update(items=["第一项", "第二项"], current_index=1)
            if kind in {"checkbox", "radiobutton"}:
                control.properties["checked"] = True
            form.components.append(control)
        extra = add_extended(form)
        extra["timer"].properties["interval"] = 500
        multiple = form.create_component("listbox", 10, 130)
        multiple.properties.update(multi_select=True, items=["甲", "乙"])
        form.components.append(multiple)
        from model.ast import DataType, Parameter

        feedback = Subroutine(name="标签反馈", parameters=[
            Parameter(name="甲值", type=DataType("整数型")),
            Parameter(name="乙值", type=DataType("整数型")),
        ], return_type=DataType("整数型"), statements=[Statement(text="返回 (甲值 + 乙值)")])
        form.components[2].events["feedback"] = feedback.id
        close = Subroutine(name="允许退出", return_type=DataType("逻辑型"),
                           statements=[Statement(text="返回 (真)")])
        shown = Subroutine(name="窗口显示", statements=[Statement(text="标签1.标记 = “显示”")])
        tray = Subroutine(name="托盘操作", parameters=[Parameter(name="操作", type=DataType("整数型"))],
                          statements=[Statement(text="进度条1.位置 = 操作")])
        form.events.update(window_show=shown.id, window_close_query=close.id, window_tray=tray.id)
        program.assemblies[-1].subroutines.extend([close, shown, tray])
        program.assemblies[-1].subroutines.append(feedback)
        from PySide6.QtGui import QImage

        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(0xFF3478CD)
        assert image.save(str(tmp_path / "测试.png"))
        extra["picture"].properties["image"] = "测试.png"
        extra["rich_edit"].parent_id = extra["tabs"].id
        extra["rich_edit"].properties["tab_page"] = 0
        tick = Subroutine(name="验证时钟", statements=[
            Statement(text="时钟1.停止()"),
            Statement(text="列表框2.选择项目 (0)"),
            Statement(text="列表框2.选择项目 (1, 真)"),
            Statement(text="列表框2.取所有被选择项目()"),
            Statement(text="列表框1.加入项目 (“初值”, 32)"),
            Statement(text="列表框1.置项目文本 (2, “更新值”)"),
            Statement(text="组合框1.插入项目 (0, 列表框1.取项目文本 (2))"),
            Statement(text="标签1.标记 = 组合框1.取项目文本 (0)"),
            Statement(text="选择夹1.置子夹名称 (1, 标签1.标记)"),
            Statement(text="标签1.标题 = 选择夹1.取子夹名称 (1)"),
            Statement(text="标签1.字号 = 12"),
            Statement(text="通用对话框1.标题 = “选取文件”"),
            Statement(text="富文本框1.加入文本 (“测试”, “文本”)"),
            Statement(text="富文本框1.全选()"),
            Statement(text="富文本框1.被选择文本 = “完成”"),
            Statement(text="进度条1.位置 = 标签1.调用反馈事件 (列表框1.取项目数值 (2), 列表框2.取已选择项目数())"),
            Statement(text="通用对话框1.文件名 = 日期框1.日期"),
            Statement(text=f"{form.name}.标题 = 通用对话框1.文件名"),
        ])
        extra["timer"].events["tick"] = tick.id
        scroll = Subroutine(name="验证滚动", statements=[
            Statement(text="进度条1.位置 = 横向滚动条1.位置"),
            Statement(text="选择夹1.当前选中项 = 0"),
        ])
        extra["hscrollbar"].events["value_changed"] = scroll.id
        dialog = Subroutine(name="选择文件", statements=[Statement(text="通用对话框1.打开()")])
        program.assemblies[-1].subroutines.extend([tick, scroll, dialog])
        if platform == "x64":
            from modules.reference_sync import initialize_default_support_libraries

            program, _ = initialize_default_support_libraries(program, native)
            enabled = {ref.module_id for ref in program.module_references if ref.enabled}
            assert {"sulang-win32-controls", "sulang-win32-sdk"} <= enabled
            assert "sulang-dui-controls" not in enabled
    manager = BuildManager()
    result = manager.build(program, tmp_path, config)
    assert result.success, result.output[-2500:]
    cached = manager.build(program, tmp_path, config)
    assert cached.success and cached.cache_stats["top_level_reuse"], cached.output[-500:]
    user = ctypes.windll.user32
    process = subprocess.Popen([result.output_path])
    try:
        for _ in range(100):
            window = user.FindWindowW("SuLangNativeWindow", "原生窗口测试")
            pid = ctypes.c_ulong()
            if window and user.GetWindowThreadProcessId(window, ctypes.byref(pid)) and pid.value == process.pid:
                break
            assert process.poll() is None
            time.sleep(0.05)
        else:
            pytest.fail("没有找到原生主窗体")
        for _ in range(100):
            if user.IsWindowVisible(window):
                break
            time.sleep(0.05)
        assert user.IsWindowVisible(window)
        assert user.FindWindowExW(window, 0, "STATIC", None)
        for kind, message in (("LISTBOX", 0x0188), ("COMBOBOX", 0x0147)):
            child = user.FindWindowExW(window, 0, kind, None)
            assert child and user.SendMessageW(child, message, 0, 0) == 1
        button = user.FindWindowExW(window, 0, "BUTTON", "按钮")
        for offset in (3, 4):
            child = user.GetDlgItem(window, 1000 + offset)
            assert child and user.SendMessageW(child, 0x00F0, 0, 0) == 1
        assert button and user.FindWindowExW(window, 0, "EDIT", None)
        for cls in ("msctls_progress32", "msctls_trackbar32", "ScrollBar", "msctls_updown32",
                    "SysTabControl32", "SysTreeView32", "SysListView32", "SysDateTimePick32",
                    "SysMonthCal32", "SysLink", "RICHEDIT50W"):
            assert user.FindWindowExW(window, 0, cls, None), cls
        assert user.SendMessageW(user.GetDlgItem(window, 1007), 0x0408, 0, 0) == 37
        assert user.SendMessageW(user.GetDlgItem(window, 1012), 0x130B, 0, 0) == 1
        assert user.SendMessageW(user.GetDlgItem(window, 1017), 0x0173, 0, 0)
        assert not user.IsWindowVisible(user.GetDlgItem(window, 1019))
        assert user.GetDlgItem(window, 1020) and not user.GetDlgItem(window, 1021)
        title = ctypes.create_unicode_buffer(128)
        for _ in range(100):
            user.GetWindowTextW(window, title, len(title))
            if title.value == "2025-05-06":
                break
            time.sleep(0.05)
        assert title.value == "2025-05-06"
        assert user.SendMessageW(user.GetDlgItem(window, 1007), 0x0408, 0, 0) == 34
        assert user.SendMessageW(user.GetDlgItem(window, 1020), 0x0190, 0, 0) == 2
        assert user.FindWindowExW(window, 0, "STATIC", "更新值")
        user.SendMessageW(user.GetDlgItem(window, 1019), 0x000D, len(title), ctypes.byref(title))
        assert title.value == "完成"
        user.SendMessageW(window, 0x8000 + 0x535, 0, 0x0205)
        assert user.SendMessageW(user.GetDlgItem(window, 1007), 0x0408, 0, 0) == 3
        user.SendMessageW(window, 0x0114, 1, user.GetDlgItem(window, 1009))
        assert user.SendMessageW(user.GetDlgItem(window, 1007), 0x0408, 0, 0) == 38
        assert user.IsWindowVisible(user.GetDlgItem(window, 1019))
        user.PostMessageW(button, 0xF5, 0, 0)
        title = ctypes.create_unicode_buffer(128)
        for _ in range(100):
            user.GetWindowTextW(window, title, len(title))
            if title.value == "中文输入验证":
                break
            time.sleep(0.05)
        assert title.value == "中文输入验证"
        user.PostMessageW(window, 0x10, 0, 0)
        assert process.wait(timeout=5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()

def test_native_round_trip(tmp_path):
    from state.document import ProjectDocument
    from state.form_editor import FormEditor

    with isolated_component_definitions():
        ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        document = ProjectDocument(sample())
        editor = FormEditor(document, document.program.forms[0].id)
        editor.add_component("label", 210, 40)
        assert document.undo() and len(editor.form.components) == 2
        assert document.redo() and len(editor.form.components) == 3
        path = document.save(tmp_path / "原生窗口.suproj")
        ModuleLoader().discover([ROOT / "lib"], ui_framework="dui")
        loaded = ProjectDocument.load(path)
        from model.window_form import component_definition

        assert component_definition("button").dui is not None
        assert not loaded.load_diagnostics
        assert loaded.program.metadata["ui_framework"] == "win32"
        assert all(c.library_id == "sulang-win32-controls" for c in loaded.program.forms[0].components)
        assert not Win32ProjectGenerator().generate(loaded.program).diagnostics


def test_designer_host(qtbot):
    from PySide6.QtGui import QGuiApplication

    from state.document import ProjectDocument
    from ui.form_designer import FormDesignerPage
    from ui.win32_designer import HOST, encode_native_scene

    if not HOST.is_file():
        pytest.skip("需要先生成原生设计宿主")
    with isolated_component_definitions():
        ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        program = sample()
        form = program.forms[0]
        for i, kind in enumerate(("label", "checkbox", "radiobutton", "listbox", "combobox")):
            form.components.append(form.create_component(kind, 240, 10 + i * 110))
        extra = add_extended(form)
        extra["tree"].properties.update(items=["根", "\t子项"])
        edit = form.components[0]
        edit.properties["password"] = True
        assert edit.text.encode() not in encode_native_scene(form, mapping="test")
        edit.properties["password"] = False
        page = FormDesignerPage(ProjectDocument(program), form.id)
        qtbot.addWidget(page)
        page.move(-4000, -4000)
        page.show()
        bridge = page.canvas.dui
        try:
            qtbot.waitUntil(lambda: not bridge.image.isNull(), timeout=5000)
            assert len(bridge.native_ids) == 20 and page.toolbox.count() == 22
            background = bridge.image.pixelColor(0, 0)
            for item in form.components[:7]:
                assert any(bridge.image.pixelColor(x, y) != background
                           for x in range(item.x, item.x + item.width)
                           for y in range(item.y, item.y + item.height)), item.kind
            process = bridge.process
            page.canvas._begin_interaction(edit.id, "move")
            page.canvas._preview_group_move(edit.id, 40, 0)
            qtbot.waitUntil(lambda: not bridge.pending and not bridge.expected)
            assert bridge.process is process and bridge.image.pixelColor(12, 12) == background
            page.canvas._commit_group_move(edit.id)
            if QGuiApplication.platformName() == "windows":
                page.set_preview_mode(True)
                qtbot.waitUntil(lambda: bridge.surface is not None and bridge.surface.isVisible())
                user = ctypes.windll.user32
                host = user.FindWindowExW(int(bridge.surface.winId()), 0, "SuWin32Designer", None)
                child = user.FindWindowExW(host, 0, "EDIT", None)
                assert host and child
                assert user.PostMessageW(child, 0x0102, ord("中"), 0)
                qtbot.waitUntil(lambda: user.SendMessageW(child, 0x000E, 0, 0) == len(edit.text) + 1)
                page.set_preview_mode(False)
                qtbot.waitUntil(lambda: not bridge.image.isNull())
                assert page.editor.form.components[0].text == edit.text
            bridge.process.kill()
            qtbot.waitUntil(lambda: bridge.failed and bridge.process is None)
            assert not page.canvas.items[edit.id].preview.isHidden()
        finally:
            page.close()


def test_native_form_editor(qtbot, tmp_path):
    from compiler.export_c_project import CProjectExporter, ExportProjectOptions
    from state.document import ProjectDocument
    from state.form_editor import FormEditor
    from ui.form_property_editor import FormPropertyEditor

    with isolated_component_definitions():
        registry = ModuleLoader().discover([ROOT / "lib"], ui_framework="win32")
        document = ProjectDocument(create_project("window_win32"))
        editor = FormEditor(document, document.program.forms[0].id)
        panel = FormPropertyEditor()
        qtbot.addWidget(panel)
        for i, key in enumerate(registry.component_definitions):
            item_id = editor.add_component(key, 10, 40 * i)
            panel.show_node(document.program, "form_component", item_id)
            if key == "button":
                editor.create_event_handler(item_id, "click")
                with pytest.raises(ValueError, match="跨支持库"):
                    editor.paste_components([dict(editor.form.components[0].to_dict(), library_id="sulang-dui-controls")])
        CProjectExporter().export(document.program, ExportProjectOptions(tmp_path))
        assert "SuWin32Resources.rc" in (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
        assert "event ==" in (tmp_path / "SuWin32Application.cpp").read_text(encoding="utf-8")
