from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from services import e_project_import as module
from services.e_project_import import (
    E_PROJECT_TEMPLATE_ID,
    EProjectImportError,
    UnpackResult,
    convert_unpacked_project,
    e_packager_hint,
    find_e_packager,
    import_e_project,
    materialize_imported_assets,
    unpack_e_project,
)

ROOT = Path(__file__).resolve().parents[1]


def test_unpack_failure_only_cleans_owned_directory(tmp_path, monkeypatch):
    source = tmp_path / "project.e"
    source.write_bytes(b"test")
    owned = tmp_path / "sulang-estage-auto"
    supplied = tmp_path / "sulang-estage-explicit"
    monkeypatch.setattr(module, "find_e_packager", lambda *_: tmp_path / "example.exe")
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **_: str(owned))

    def fail(args, cwd):
        (Path(args[-1]) / "diagnostic.txt").write_bytes(b"partial")
        raise OSError("模拟解包失败")

    monkeypatch.setattr(module, "_run_hidden", fail)
    for path in (None, supplied):
        with pytest.raises(EProjectImportError, match="模拟解包失败"):
            unpack_e_project(source, path)
    assert not owned.exists()
    assert (supplied / "diagnostic.txt").read_bytes() == b"partial"


def test_import_range_components_and_position_event(tmp_path):
    from modules.loader import ModuleLoader

    ModuleLoader().discover([ROOT / "lib"])
    form_xml = tmp_path / "窗体.xml"
    form_xml.write_text('''<窗口 名称="主窗口">
    <进度条 名称="进度条1" 最小位置="-20" 最大位置="100" 位置="55" 方向="1" 显示方式="0" />
    <滑块条 名称="滑块条1" 行改变值="3" 可视="假">
        <滑块条.事件 名称="位置被改变" 处理器="程序集::滑块改变" />
    </滑块条>
    <横向滚动条 名称="滚动条1" 页改变值="15" 允许拖动跟踪="假" />
    <纵向滚动条 名称="滚动条2" 禁止="真" />
    <分组框 名称="分组框1" 标题="设置" 对齐方式="1" />
    </窗口>''', encoding="utf-8")
    form, warnings, _ = module._parse_form(form_xml, routine_ids={"滑块改变": "slider-handler"})
    assert not warnings and form is not None
    progress, slider, horizontal, vertical, group = form.components
    assert progress.kind == "progress" and progress.properties["value"] == 55
    assert progress.properties["orientation"] == 1
    assert progress.properties["draw_mode"] == 0
    assert slider.events == {"position_changed": "slider-handler"}
    assert slider.properties["line_step"] == 3 and not slider.properties["visible"]
    assert horizontal.properties["page_step"] == 15 and not horizontal.properties["track_drag"]
    assert vertical.kind == "vscrollbar" and not vertical.properties["enabled"]
    assert group.kind == "groupbox" and group.text == "设置" and group.properties["alignment"] == "center"

def test_import_reference_input_and_calendar_properties(tmp_path):
    from modules.loader import ModuleLoader

    ModuleLoader().discover([ROOT / "lib"])
    form_xml = tmp_path / "窗体.xml"
    form_xml.write_text('''<窗口 名称="主窗口">
    <编辑框 名称="密码" 输入方式="2" 最大允许长度="6" 密码遮盖字符="#" />
    <编辑框 名称="多行" 是否允许多行="真" 最大允许长度="0" 输入方式="1" />
    <组合框 行间距="7" 文本颜色="255" />
    <列表框 行间距="9" 文本颜色="65280" />
    <月历 开始星期首日="6" 显示星期序号="真" 滚动月数="3" />
    </窗口>''', encoding="utf-8")
    form, warnings, _ = module._parse_form(form_xml, routine_ids={})
    assert not warnings and form is not None
    edit, multiline, combo, listing, calendar = form.components
    assert edit.properties["max_length"] == 6 and edit.properties["password_char"] == "#" and edit.properties["password"]
    assert not edit.properties["allow_multiline"]
    assert multiline.kind == "edit" and multiline.properties["allow_multiline"]
    assert multiline.properties["max_length"] == 0 and multiline.properties["read_only"]
    assert combo.properties["row_spacing"] == 7 and combo.properties["text_color"] == "#FF0000"
    assert listing.properties["row_spacing"] == 9 and listing.properties["text_color"] == "#00FF00"
    assert calendar.properties["first_day_of_week"] == 6 and calendar.properties["month_step"] == 3
    assert calendar.properties["show_week_numbers"]


CODE_PAGE = """.版本 2

.程序集 窗口程序集1

.子程序 _按钮1_被单击

.参数 参数1, 整数型, 参考

.局部变量 计数, 整数型

标签1.标题 ＝ “祖国，您好！”

.子程序 _启动窗口_将被销毁
"""

TYPES_PAGE = """.版本 2

.数据类型 点, 公开
.成员 横坐标, 整数型
.成员 纵坐标, 整数型
"""

GLOBALS_PAGE = """.版本 2

.全局变量 全局分数, 整数型, , , 累计得分
"""

DLL_PAGE = """.版本 2

.DLL命令 取系统目录, 文本型, "kernel32.dll", "GetSystemDirectoryA", 公开, 系统目录, Windows
    .参数 路径, 文本型, 传址 数组, 输出缓冲区
"""

CONSTANTS_PAGE = """.版本 2

.常量 最大数量, "100", 公开, 数组上限
"""

WINDOW_XML = """<?xml version="1.0" encoding="UTF-8"?>
<窗口 名称="_启动窗口" 备注="在程序启动后自动调入本窗口" 左边="50" 顶边="50" 宽度="380" 高度="250"
 标题="" 边框="2" 最大化按钮="假" 最小化按钮="真" 可否调整大小="真" 启动时居中="真">
  <按钮 名称="按钮1" 左边="119" 顶边="120" 宽度="136" 高度="48" 标题="按钮">
    <按钮.事件 索引="0" 名称="被单击" 处理器="窗口程序集1::_按钮1_被单击" />
  </按钮>
  <标签 名称="标签1" 左边="51" 顶边="24" 宽度="272" 高度="40" 标题="标签"
   文本颜色="-1" 背景颜色="255" 横向对齐方式="1" />
  <超级列表框 名称="列表1" 左边="10" 顶边="10" 宽度="100" 高度="40" />
  <窗口.事件 索引="1" 名称="将被销毁" 处理器="窗口程序集1::_启动窗口_将被销毁" />
</窗口>
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8-sig")


@pytest.fixture
def unpacked(tmp_path: Path) -> Path:
    root = tmp_path / "unpacked"
    src = root / "src"
    _write(root / "info.json", json.dumps({
        "sourceFileKind": "e",
        "sourceFileName": "示例.e",
        "sourceMd5": "0123456789abcdef0123456789abcdef",
        "version": 1,
    }, ensure_ascii=False))
    _write(root / "project" / "_meta.json", json.dumps({
        "formatVersion": 3,
        "projectSubsystem": "windows",
        "sourceFiles": [{"key": "class:窗口程序集1", "logicalName": "窗口程序集1",
                         "relativePath": "src/窗口程序集1.txt"}],
        "formFiles": [{"key": "form:_启动窗口", "logicalName": "_启动窗口",
                       "relativePath": "src/_启动窗口.xml"}],
        "windowBindings": [{"className": "窗口程序集1", "formName": "_启动窗口"}],
    }, ensure_ascii=False))
    _write(src / "窗口程序集1.txt", CODE_PAGE)
    _write(src / ".数据类型.txt", TYPES_PAGE)
    _write(src / ".全局变量.txt", GLOBALS_PAGE)
    _write(src / ".DLL声明.txt", DLL_PAGE)
    _write(src / ".常量.txt", CONSTANTS_PAGE)
    _write(src / "_启动窗口.xml", WINDOW_XML)
    _write(root / "image" / "list.json", json.dumps(
        {"items": [{"name": "背景图", "path": "logo.png"}]}, ensure_ascii=False
    ))
    (root / "image" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return root


def test_edit_content_and_raw_attributes_are_imported(unpacked: Path) -> None:
    xml = WINDOW_XML.replace(
        '<标签 名称="标签1"',
        '<编辑框 名称="编辑框1" 左边="10" 顶边="60" 宽度="200" 高度="48" 内容="123" 背景颜色="16777215" />\n'
        '  <标签 名称="标签1"',
    )
    _write(unpacked / "src" / "_启动窗口.xml", xml)

    form = convert_unpacked_project(unpacked, "示例项目").program.forms[0]
    edit = next(item for item in form.components if item.kind == "edit")

    assert edit.text == "123"
    assert edit.properties["background_color"] == "#FFFFFF"
    assert edit.properties["e_attributes"]["内容"] == "123"
    assert [item.z_order for item in form.components] == list(range(len(form.components)))


def test_resource_index_accepts_logical_name_and_relative_path(unpacked: Path) -> None:
    _write(unpacked / "image" / "list.json", json.dumps({"items": [{
        "key": "image:图片2",
        "logicalName": "图片2",
        "relativePath": "image/logo.png",
        "isPublic": True,
        "order": 0,
    }]}, ensure_ascii=False))
    (unpacked / "image" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    conversion = convert_unpacked_project(unpacked, "示例项目")

    assert [(item.name, item.kind) for item in conversion.assets] == [("图片2", "bitmap")]
    assert conversion.stats["resources"] == 1


def test_default_window_and_component_colors_use_elanguage_sentinel(unpacked: Path) -> None:
    xml = WINDOW_XML.replace(
        '边框="2"', '边框="2" 底色="-16777216"'
    ).replace('背景颜色="255"', '背景颜色="-16777216"')
    _write(unpacked / "src" / "_启动窗口.xml", xml)

    form = convert_unpacked_project(unpacked, "示例项目").program.forms[0]

    assert form.properties["background_color"] == "#FFF0F0F0"
    label = next(item for item in form.components if item.kind == "label")
    assert label.properties["background_color"] == ""


def test_component_assignment_bridge_supports_edit_text() -> None:
    assert module._bridge_statement("编辑框1", "内容", "“222”") == (
        'sulang::component_bridge::set_text("编辑框1", "222");'
    )
    assert module._bridge_statement("按钮1", "可见", "假") == (
        'sulang::component_bridge::set_visible("按钮1", false);'
    )
    assert module._bridge_statement("按钮1", "标题", "“按钮”") == (
        'sulang::component_bridge::set_text("按钮1", "按钮");'
    )
    assert module._bridge_statement("编辑框1", "内容", "json.取文本 (“a”)") == (
        'sulang::component_bridge::set_text("编辑框1", json.取文本 (“a”));'
    )


def test_cpp_generator_translates_component_assignment_without_rewriting_source() -> None:
    from compiler.cpp_generator import CppGenerator

    generator = CppGenerator()
    generator._component_names = {"编辑框1": "edit", "按钮1": "button"}

    assert generator._statement("编辑框1.内容 ＝ “222”") == (
        'sulang::component_bridge::set_text("编辑框1", "222");'
    )
    assert generator._statement("按钮1.可见 ＝ 假") == (
        'sulang::component_bridge::set_visible("按钮1", false);'
    )
    # 右侧为模块方法或普通表达式时，不再要求字面量，直接交给表达式转换。
    assert generator._statement("编辑框1.内容 ＝ json.取文本 (“a”)") == (
        'sulang::component_bridge::set_text("编辑框1", json.取文本 ("a"));'
    )
    assert generator._statement("按钮1.可见 ＝ 全局_可见") == (
        'sulang::component_bridge::set_visible("按钮1", 全局_可见);'
    )
    # 读取属性/方法调用不在支持范围，不会误翻译成组件桥。
    assert generator._component_bridge_statement("编辑框1.内容") is None
    assert generator._component_bridge_statement("编辑框1.取文本 ()") is None


def test_explicit_window_create_event_runs_once(unpacked: Path) -> None:
    page = unpacked / "src" / "窗口程序集1.txt"
    page.write_text(CODE_PAGE.replace("_启动窗口_将被销毁", "__启动窗口_创建完毕"), encoding="utf-8-sig")
    xml = WINDOW_XML.replace("::_启动窗口_将被销毁", "::__启动窗口_创建完毕").replace(
        '名称="将被销毁"', '名称="创建完毕"'
    )
    _write(unpacked / "src" / "_启动窗口.xml", xml)

    conversion = convert_unpacked_project(unpacked, "示例项目")
    program = conversion.program
    names = [item.name for item in program.assemblies[0].subroutines]

    assert names.count("__启动窗口_创建完毕") == 1
    assert "_启动窗口_创建完毕" not in names
    assert "synthesized_startup" not in program.metadata["e_project"]
    assert program.forms[0].events["window_create"] == next(
        item.id for item in program.assemblies[0].subroutines if item.name == "__启动窗口_创建完毕"
    )
    from compiler.dui_generator import DuiProjectGenerator

    assert program.forms[0].assembly_id == program.assemblies[0].id
    project = DuiProjectGenerator().generate(program)
    app = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    assert app.count("::__启动窗口_创建完毕();") == 1


@pytest.mark.parametrize("name", ["_startup", "_window_created", "_启动子程序", "_启动窗口_创建完毕"])
def test_import_does_not_run_unbound_routines(unpacked: Path, name: str) -> None:
    from compiler.dui_generator import DuiProjectGenerator

    _write(unpacked / "src" / "窗口程序集1.txt", CODE_PAGE + f"\n.子程序 {name}\n")
    program = convert_unpacked_project(unpacked, "示例项目").program
    assert "window_create" not in program.forms[0].events
    project = DuiProjectGenerator().generate(program)
    app = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    assert f"::{name}(" not in app


def test_find_e_packager_uses_bundled_tool(tmp_path: Path, monkeypatch) -> None:
    application = tmp_path / "app"
    module_file = application / "services" / "e_project_import.py"
    module_file.parent.mkdir(parents=True)
    module_file.write_text("", encoding="utf-8")
    bundled = application / "tools" / "vendor" / "e-packager" / "e-packager.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"MZ")
    monkeypatch.setattr(module, "__file__", str(module_file))
    monkeypatch.delenv(module.E_PACKAGER_ENV, raising=False)
    monkeypatch.delenv(module.E_PACKAGER_COMPAT_ENV, raising=False)

    assert find_e_packager() == bundled.resolve()


def test_vendored_unpacker_sources_present() -> None:
    upstream = ROOT / "third_party" / "e-packager"
    for relative in ("src/e2txt.cpp", "src/e2txt.h", "elib/lib2.h", "thirdparty/json.hpp", "LICENSE"):
        assert (upstream / relative).is_file(), relative
    assert (ROOT / "tools" / "build_e_packager.py").is_file()
    assert (ROOT / "tools" / "e_packager_unpack_entry.cpp").is_file()


def test_startup_component_literals_become_design_values(unpacked: Path) -> None:
    page = unpacked / "src" / "窗口程序集1.txt"
    page.write_text(
        CODE_PAGE
        + """
.子程序 _启动窗口_创建完毕

标签1.标题 ＝ “开始”
按钮1.可见 ＝ 假
""",
        encoding="utf-8-sig",
    )

    unbound = convert_unpacked_project(unpacked, "示例项目")
    assert not any("设计期初始值" in line for line in unbound.warnings)
    xml = WINDOW_XML.replace("将被销毁", "创建完毕")
    _write(unpacked / "src" / "_启动窗口.xml", xml)
    conversion = convert_unpacked_project(unpacked, "示例项目")
    program = conversion.program
    form = program.forms[0]
    label = next(item for item in form.components if item.kind == "label")
    button = next(item for item in form.components if item.kind == "button")

    assert label.text == "开始"
    assert button.properties["visible"] is False
    startup = next(
        item for item in program.assemblies[0].subroutines
        if item.name == "_启动窗口_创建完毕"
    )
    assert [item.text for item in startup.statements if item.text.strip()] == [
        "标签1.标题 ＝ “开始”",
        "按钮1.可见 ＝ 假",
    ]
    assert "synthesized_startup" not in program.metadata["e_project"]
    assert any("设计期初始值" in line for line in conversion.warnings)


def test_conversion_maps_code_fixed_tables_and_forms(unpacked: Path) -> None:
    conversion = convert_unpacked_project(unpacked, "示例项目")
    program = conversion.program

    assert [item.name for item in program.assemblies] == ["窗口程序集1"]
    assembly = program.assemblies[0]
    assert [item.name for item in assembly.subroutines] == [
        "_按钮1_被单击",
        "_启动窗口_将被销毁",
    ]
    subroutine = assembly.subroutines[0]
    assert [item.name for item in subroutine.parameters] == ["参数1"]
    assert subroutine.parameters[0].is_by_ref is True
    assert [item.name for item in subroutine.variables] == ["计数"]
    assert any("祖国，您好" in statement.text for statement in subroutine.statements)
    assert any(
        statement.text.strip() == "标签1.标题 ＝ “祖国，您好！”"
        for statement in subroutine.statements
    )
    assert not any(
        statement.text.startswith(module.COMPONENT_ACCESS_NOTE)
        for statement in subroutine.statements
    )

    assert [item.name for item in assembly.type_definitions] == ["点"]
    assert [item.name for item in assembly.type_definitions[0].members] == ["横坐标", "纵坐标"]
    assert [item.name for item in assembly.global_variables] == ["全局分数"]
    assert assembly.global_variables[0].remark == "累计得分"

    form = program.forms[0]
    assert (form.name, form.title) == ("_启动窗口", "_启动窗口")
    assert (form.width, form.height) == (380, 250)
    assert [component.kind for component in form.components] == ["button", "label"]
    label = form.components[1]
    assert label.properties["text_color"] == "#FFFFFF"
    assert label.properties["background_color"] == "#FF0000"
    assert label.properties["alignment"] == "center"
    routine_ids = {item.name: item.id for item in assembly.subroutines}
    assert form.components[0].events == {"click": routine_ids["_按钮1_被单击"]}
    assert form.events == {
        "window_destroy": routine_ids["_启动窗口_将被销毁"],
    }
    assert program.metadata["e_project"]["window_bindings"] == {"_启动窗口": "窗口程序集1"}
    assert program.metadata["e_project"]["source_name"] == "示例.e"
    assert program.metadata["subsystem"] == "windows"
    assert "synthesized_startup" not in program.metadata["e_project"]
    assert not any("启动子程序" in line for line in conversion.warnings)

    assert conversion.stats["assemblies"] == 1
    assert conversion.stats["forms"] == 1
    assert conversion.stats["resources"] == 1
    assert conversion.stats["constants"] == 1
    assert [(item.name, item.value, item.is_public, item.remark) for item in program.constants] == [
        ("最大数量", "100", True, "数组上限")
    ]
    assert [item.name for item in program.code_files] == ["窗口程序集1", "全局变量", "数据类型", "资源"]


def test_unsupported_declarations_are_preserved_with_warnings(unpacked: Path) -> None:
    conversion = convert_unpacked_project(unpacked, "示例项目")
    joined = "\n".join(conversion.warnings)
    assert "DLL 命令声明" not in joined
    command, = conversion.program.metadata["dll_commands"]
    assert command["is_public"] and command["remark"] == "系统目录, Windows"
    assert command["parameters"] == [
        {"name": "路径", "type": "文本型", "by_ref": True, "is_array": True, "remark": "输出缓冲区"},
    ]
    assert "常量" not in joined
    assert "超级列表框" in joined
    preserved = {path.name for path in conversion.preserved_files}
    assert {"_启动窗口.xml"} <= preserved
    assert ".常量.txt" not in preserved


def test_materialize_assets_copies_into_project(unpacked: Path, tmp_path: Path) -> None:
    conversion = convert_unpacked_project(unpacked, "示例项目")
    root = tmp_path / "project"
    created = materialize_imported_assets(conversion, root)

    assert [item.name for item in created] == ["背景图"]
    assert created[0].kind == "bitmap"
    assert created[0].resource_id == "2000"
    assert created[0].path == "resources/logo.png"
    assert (root / "resources" / "logo.png").is_file()
    assert conversion.program.resources[0].path == "resources/logo.png"


def test_materialize_assets_assigns_sequential_resource_ids(unpacked: Path, tmp_path: Path) -> None:
    _write(unpacked / "image" / "list.json", json.dumps({"items": [
        {"logicalName": "图片1", "relativePath": "image/a.png", "order": 0},
        {"logicalName": "图片2", "relativePath": "image/b.png", "order": 1},
    ]}, ensure_ascii=False))
    (unpacked / "image" / "a.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (unpacked / "image" / "b.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    conversion = convert_unpacked_project(unpacked, "示例项目")
    created = materialize_imported_assets(conversion, tmp_path / "project")

    assert [item.resource_id for item in created] == ["2000", "2001"]


def test_broken_code_page_and_form_do_not_abort_import(unpacked: Path) -> None:
    src = unpacked / "src"
    _write(src / "坏页.txt", ".版本 2\n\n.程序集\n")
    _write(src / "坏窗体.xml", "<窗口><按钮></窗口>")

    conversion = convert_unpacked_project(unpacked, "示例项目")

    assert [item.name for item in conversion.program.assemblies] == ["窗口程序集1"]
    assert any("坏页.txt" in line for line in conversion.warnings)
    assert any("坏窗体.xml" in line for line in conversion.warnings)
    preserved = {path.name for path in conversion.preserved_files}
    assert {"坏页.txt", "坏窗体.xml"} <= preserved


def test_form_event_definitions_are_not_treated_as_controls(unpacked: Path) -> None:
    xml = WINDOW_XML.replace(
        '<按钮 名称="按钮1"',
        '<窗口.事件定义 控件类型="按钮">\n'
        '    <事件 名称="被单击" 索引="0" 返回类型="">\n    </事件>\n'
        '  </窗口.事件定义>\n  <按钮 名称="按钮1"',
    )
    _write(unpacked / "src" / "_启动窗口.xml", xml)

    conversion = convert_unpacked_project(unpacked, "示例项目")

    form = conversion.program.forms[0]
    assert "暂不支持控件 <窗口>" not in "".join(conversion.warnings)
    assert [component.name for component in form.components] == ["按钮1", "标签1"]
    assert form.components[0].events.get("click")


def test_conversion_requires_src_directory(tmp_path: Path) -> None:
    with pytest.raises(EProjectImportError, match="缺少 src"):
        convert_unpacked_project(tmp_path, "示例项目")


def _isolate_bundled_tool(tmp_path: Path, monkeypatch) -> None:
    """把模块根目录指向空应用，排除仓库里真实内置解包器的干扰。"""
    application = tmp_path / "empty-app"
    module_file = application / "services" / "e_project_import.py"
    module_file.parent.mkdir(parents=True)
    module_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(module, "__file__", str(module_file))


def test_find_e_packager_prefers_explicit_and_environment(tmp_path: Path, monkeypatch) -> None:
    _isolate_bundled_tool(tmp_path, monkeypatch)
    explicit = tmp_path / "custom" / "e-packager.exe"
    explicit.parent.mkdir()
    explicit.write_bytes(b"MZ")
    monkeypatch.setenv("SULANG_E_PACKAGER", str(tmp_path / "missing.exe"))
    assert find_e_packager(explicit) == explicit.resolve()

    monkeypatch.setenv("SULANG_E_PACKAGER", str(explicit))
    assert find_e_packager() == explicit.resolve()

    monkeypatch.delenv("SULANG_E_PACKAGER")
    monkeypatch.delenv("E_PACKAGER", raising=False)
    assert find_e_packager(tmp_path / "missing.exe") is None


def test_missing_packager_reports_install_steps(tmp_path: Path, monkeypatch) -> None:
    _isolate_bundled_tool(tmp_path, monkeypatch)
    monkeypatch.delenv("SULANG_E_PACKAGER", raising=False)
    monkeypatch.delenv("E_PACKAGER", raising=False)
    source = tmp_path / "示例.e"
    source.write_bytes(b"MZ")

    with pytest.raises(EProjectImportError) as error:
        unpack_e_project(source, tmp_path / "out")

    assert "SULANG_E_PACKAGER" in str(error.value)
    assert "e-packager" in e_packager_hint()


@pytest.mark.parametrize(
    ("name", "payload", "message"),
    [
        ("空工程.txt", b"MZ", "只支持"),
        ("空工程.e", b"", "为空"),
    ],
)
def test_unpack_rejects_invalid_source(tmp_path: Path, name: str, payload: bytes, message: str) -> None:
    source = tmp_path / name
    source.write_bytes(payload)
    with pytest.raises(EProjectImportError, match=message):
        unpack_e_project(source, tmp_path / "out")


def test_import_e_project_imports_ecom_dependencies(
    tmp_path: Path,
    unpacked: Path,
    monkeypatch,
) -> None:
    from types import SimpleNamespace

    from model.ast import ModuleReference
    from services import e_module_import

    fake_module = unpacked / "zyJson.ec"
    fake_module.write_bytes(b"ec")
    _write(
        unpacked / "project" / ".module.json",
        json.dumps({
            "sourcePath": str(unpacked / "示例.e"),
            "dependencies": [
                {"kind": "ecom", "name": "zyJsonValue", "path": str(fake_module)},
                {"kind": "elib", "name": "系统核心支持库", "path": ""},
            ],
        }, ensure_ascii=False),
    )
    calls: list[tuple[Path, str]] = []

    def fake_import(source, program, project_root, *, module_name=None, **kwargs):
        calls.append((Path(source), str(module_name)))
        reference = ModuleReference(
            name="zyJsonValue",
            kind="module_library",
            path="modules/zyJsonValue",
            module_id="e-module-zyjsonvalue",
        )
        program.module_references.append(reference)
        return SimpleNamespace(
            program=program,
            files=[("modules/zyJsonValue/zyJsonDocument.su", ".程序集 zyJsonDocument\n")],
            warnings=["模块提示"],
        )

    monkeypatch.setattr(e_module_import, "import_e_module", fake_import)
    monkeypatch.setattr(module, "unpack_e_project", lambda *args, **kwargs: UnpackResult(
        work_dir=unpacked,
        tool=Path("e-packager.exe"),
        log="e-packager v1.2.31",
        version="1.2.31",
        stats={"source_files": 1, "form_files": 1, "resources": 1, "ecom_modules": 0},
    ))
    target = tmp_path / "项目"

    result = import_e_project(tmp_path / "示例.e", target, "示例项目")

    assert calls == [(fake_module, "zyJsonValue")]
    assert [item.module_id for item in result.program.module_references] == ["e-module-zyjsonvalue"]
    assert (target / "modules" / "zyJsonValue" / "zyJsonDocument.su").is_file()
    assert result.stats["ecom_modules"] == 1
    assert result.stats["ecom_files"] == 1
    assert "模块提示" in result.warnings


def test_import_e_project_completes_and_preserves_sources(tmp_path: Path, unpacked: Path, monkeypatch) -> None:
    monkeypatch.setattr(module, "unpack_e_project", lambda *args, **kwargs: UnpackResult(
        work_dir=unpacked,
        tool=Path("e-packager.exe"),
        log="e-packager v1.2.31",
        version="1.2.31",
        stats={"source_files": 1, "form_files": 1, "resources": 1},
    ))
    target = tmp_path / "项目"

    result = import_e_project(tmp_path / "示例.e", target, "示例项目")

    assert result.program.name == "示例项目"
    assert result.stats["source_files"] == 1
    assert result.program.metadata["e_project"]["unpack_tool_version"] == "1.2.31"
    assert (target / "resources" / "logo.png").is_file()
    assert (target / "导入资料" / "src" / ".DLL声明.txt").is_file()
    assert (target / "导入资料" / "src" / "_启动窗口.xml").is_file()
    assert result.warnings


def test_template_dialog_exposes_import_entry(qtbot) -> None:
    from PySide6.QtCore import Qt

    from ui.project_template_dialog import E_PROJECT_TEMPLATE, ProjectTemplateDialog

    assert E_PROJECT_TEMPLATE.id == E_PROJECT_TEMPLATE_ID
    dialog = ProjectTemplateDialog()
    qtbot.addWidget(dialog)
    first = dialog.template_list.item(0)
    assert first.data(Qt.ItemDataRole.UserRole) == E_PROJECT_TEMPLATE_ID
    dialog.template_list.setCurrentItem(first)
    assert dialog.source_row.isHidden() is False
    values = dialog.values()
    assert len(values) == 4
    dialog.template_list.setCurrentRow(1)
    assert dialog.source_row.isHidden() is True
    assert os.sep in values[2]
