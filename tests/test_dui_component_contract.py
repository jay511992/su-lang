"""DUI 组件契约审计：声明必须与 duilib 实际能力和 SDK 实现一致。"""

from __future__ import annotations

import re
from pathlib import Path

from compiler.dui_generator import DuiProjectGenerator
from model.project_templates import create_project
from model.window_form import WindowComponent
from modules.loader import ModuleLoader

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ROOT / "lib" / "dui_controls" / "include"
SDK = ROOT / "lib" / "dui_sdk" / "include" / "dui_component_sdk.h"
DUILIB = ROOT / "third_party" / "duilib" / "DuiLib"

# duilib 中确有发送点的通知类型；新增事件前必须先确认上游发送位置。
NOTIFY_EVIDENCE = {
    "click": "DUI_MSGTYPE_CLICK",
    "textchanged": "DUI_MSGTYPE_TEXTCHANGED",
    "itemselect": "DUI_MSGTYPE_ITEMSELECT",
    "setfocus": "DUI_MSGTYPE_SETFOCUS",
    "killfocus": "DUI_MSGTYPE_KILLFOCUS",
    # 以下类型 duilib 不发 Notify，由 SDK 的 ComponentControl::DoEvent 把 TEventUI
    # 转发到事件通道；duilib 侧证据是 UIManager.cpp 里的 TEventUI 类型赋值。
    "buttondown": "UIEVENT_BUTTONDOWN",
    "buttonup": "UIEVENT_BUTTONUP",
    "dblclick": "UIEVENT_DBLCLICK",
    "rbuttondown": "UIEVENT_RBUTTONDOWN",
    "contextmenu": "UIEVENT_CONTEXTMENU",
    "mousemove": "UIEVENT_MOUSEMOVE",
    "keydown": "UIEVENT_KEYDOWN",
    "keyup": "UIEVENT_KEYUP",
}
# TEventUI 转发到 SDK 事件键的映射，必须与 dui_component_sdk.h 的 DoEvent 一致。
UIEVENT_SINKS = {
    "buttondown": "mouse_left_down",
    "buttonup": "mouse_left_up",
    "dblclick": "double_click",
    "rbuttondown": "mouse_right_down",
    "contextmenu": "mouse_right_up",
    "mousemove": "mouse_move",
    "keydown": "key_down",
    "keyup": "key_up",
}
DUILIB_CONTROLS = {
    "Label", "Button", "Edit", "RichEdit", "CheckBox", "Option", "Combo", "List", "Container",
}


def _component_headers() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(HEADERS.glob("*.h")):
        text = path.read_text(encoding="utf-8")
        if "@component " in text:
            result[path.stem] = text
    return result


def _sdk_section(start: str, end: str) -> str:
    text = SDK.read_text(encoding="utf-8")
    begin = text.index(start)
    finish = text.index(end, begin)
    return text[begin:finish]


def _sdk_property_keys() -> set[str]:
    section = _sdk_section("inline int set_property_json", "inline int call_method_json")
    return set(re.findall(r'std::strcmp\(name, "([a-z_]+)"\)', section))


def _sdk_method_keys() -> set[str]:
    section = _sdk_section("inline int call_method_json", "事件参数")
    return set(re.findall(r'std::strcmp\(name, "([a-z_]+)"\)', section))


def test_component_properties_are_implemented_by_sdk() -> None:
    implemented = _sdk_property_keys()
    problems = []
    for name, text in _component_headers().items():
        for prop in re.findall(r"SULANG_DUI_PROPERTY\(([a-z_]+)\)", text):
            if prop not in implemented:
                problems.append(f"{name}: 属性 {prop} 在 SDK 中无实现")
    assert not problems, "\n".join(problems)


def test_component_methods_are_implemented_by_sdk() -> None:
    implemented = _sdk_method_keys()
    problems = []
    for name, text in _component_headers().items():
        for method in re.findall(r"SULANG_DUI_METHOD\(([a-z_]+)\)", text):
            if method not in implemented:
                problems.append(f"{name}: 方法 {method} 在 SDK 中无实现")
    assert not problems, "\n".join(problems)


def test_component_events_match_sdk_and_duilib() -> None:
    duilib_source = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in DUILIB.rglob("*.cpp")
    )
    sdk_source = SDK.read_text(encoding="utf-8")
    problems = []
    for name, text in _component_headers().items():
        declared = set(re.findall(r"SULANG_DUI_EVENT\(([a-z_]+),", text))
        declared_events = {
            item[0]
            for item in re.findall(
                r"@dui_event ([a-z_]+) ([a-z]+) (sender|text|selection|none)", text
            )
        }
        if declared != declared_events:
            problems.append(f"{name}: @dui_event {declared_events} 与 SULANG_DUI_EVENT {declared} 不一致")
        for event_key, notify, arguments in re.findall(
            r"@dui_event ([a-z_]+) ([a-z]+) (sender|text|selection|none)", text
        ):
            if arguments == "sender" and event_key not in declared:
                problems.append(f"{name}: 事件 {event_key} 缺少声明宏")
            marker = NOTIFY_EVIDENCE.get(notify)
            if marker is None:
                problems.append(f"{name}: 通知类型 {notify} 未登记 duilib 证据")
                continue
            if marker not in duilib_source:
                problems.append(f"{name}: duilib 源码中找不到 {marker}")
            sink = UIEVENT_SINKS.get(notify)
            if sink is not None and ("emit_named_event(\"" + sink + "\")") not in sdk_source:
                problems.append(f"{name}: SDK 未把 {notify} 转发为事件 {sink}")
    assert not problems, "\n".join(problems)


def test_component_metadata_is_valid_for_xml_creation() -> None:
    problems = []
    for name, text in _component_headers().items():
        mode = re.search(r"@dui_create (\w+)", text)
        control = re.search(r"@dui_control (\w+)", text)
        if mode is None:
            problems.append(f"{name}: 缺少 @dui_create")
            continue
        if mode.group(1) not in {"xml", "code"}:
            problems.append(f"{name}: 非法创建模式 {mode.group(1)}")
        if mode.group(1) == "xml":
            if control is None:
                problems.append(f"{name}: xml 模式缺少 @dui_control")
            elif control.group(1) not in DUILIB_CONTROLS:
                problems.append(f"{name}: 未知 duilib 控件 {control.group(1)}")
    assert not problems, "\n".join(problems)


def test_removed_interfaces_stay_removed() -> None:
    headers = _component_headers()
    for name in ("label", "picture"):
        assert "SULANG_DUI_EVENT" not in headers[name], f"{name} 不应声明 duilib 无法触发的点击事件"
        assert "@dui_event" not in headers[name]
    for name in ("combo", "listbox"):
        assert "focus_in" not in headers[name] and "focus_out" not in headers[name]
        assert "SULANG_DUI_EVENT(selection_changed" in headers[name]
    for name, text in headers.items():
        if name == "multiline_edit":
            continue
        assert "tab_stop" not in text, f"{name} 声明了 duilib 无法运行时修改的 tab_stop"
    assert "alignment" not in headers["edit"], "CEditUI 不支持 align 属性"
    assert "@dui_control RichEdit" in headers["multiline_edit"], "多行编辑必须使用 RichEdit"


def test_component_library_hides_component_loader_classes() -> None:
    """组件载体类（class CSuXxx）不能作为公开数据类型出现在符号树里。

    组件声明头里的类只是元数据载体，组件本身已在「组件」分组暴露；否则
    支持库树会多出一批与组件同名的「数据类型」，用户看到重复条目。
    """
    from modules.manifest import ModuleManifest

    manifest = ModuleManifest.load(ROOT / "lib" / "dui_controls" / "dui_controls.sulib")
    symbols = manifest.parse_symbols()
    class_names = {
        match.group(1)
        for path in HEADERS.glob("*.h")
        for match in [re.search(r"^class (CSu\w+)", path.read_text(encoding="utf-8"), re.MULTILINE)]
        if match
    }
    assert class_names, "组件头文件里应存在组件载体类"
    exposed = {item.name for item in symbols.types}
    assert exposed.isdisjoint(class_names), f"组件载体类被当成公开数据类型：{sorted(exposed & class_names)}"
    assert all(str(item.kind).casefold() != "class" for item in symbols.types)


def test_duilib_host_factory_priority_patch() -> None:
    """宿主工厂必须先于内置控件创建，否则派生控件无法接管 DoEvent。

    duilib 官方在 _Parse 里直接 `new CButtonUI`，只有内置分支全部落空才会问
    IDialogBuilderCallback；SDK 的 ComponentControl 靠工厂注入，顺序反了的事件
    通道会静默失效（实机上只有 Notify 的 click 有效）。
    """
    source = (DUILIB / "Core" / "UIDlgBuilder.cpp").read_text(encoding="utf-8", errors="ignore")
    factory_index = source.find("pControl = m_pCallback->CreateControl(pstrClass);")
    builtin_index = source.find("pControl = new CButtonUI;")
    assert factory_index != -1, "UIDlgBuilder 中找不到宿主工厂调用"
    assert builtin_index != -1, "UIDlgBuilder 中找不到内置按钮创建"
    assert factory_index < builtin_index, "宿主控件工厂被内置分支挡在后面"


def test_sdk_cleanup_semantics() -> None:
    method = _sdk_section("inline int call_method_json", "事件参数")
    assert "combo->RemoveAll();" in method
    assert "list->RemoveAll();" in method
    assert "CRichEditUI" in method and "SetSelAll()" in method


def test_duilib_edit_notify_reentry_guard() -> None:
    """编辑框事件回调里弹模态窗口时不能在回调栈内销毁 EditWnd。

    官方 CEditWnd::OnEditChanged 在 SendNotify 之后还会访问 m_pOwner。事件处理
    里弹出模态信息框时，模态消息循环会让 EditWnd 失焦并被 OnKillFocus 同步销毁
    （delete this），回调返回后访问 this/m_pOwner 就是访问冲突
    （0xC0000005，用户实测「编辑框文本改变事件后崩溃」）。
    """
    source = (DUILIB / "Control" / "UIEdit.cpp").read_text(encoding="utf-8", errors="ignore")
    assert "m_bInNotify" in source, "缺少事件回调重入标记"
    assert "m_bClosePending" in source, "缺少待关闭标记"
    assert "m_bClosePending = true;" in source, "失焦时未推迟关闭"
    assert "\t\tSendMessage(WM_CLOSE);\n" not in source.replace("\r\n", "\n"), (
        "失焦处仍同步销毁，事件回调返回会访问已释放对象"
    )
    assert "pOwner->m_pWindow == this" in source, "销毁时未校验反向引用归属"


def test_option_components_paint_selection_without_images() -> None:
    """复选框/单选框没有图片皮肤时也必须画出勾选框。

    duilib 的 COptionUI 只在 XML 配了 normalimage/selectedimage/foreimage 时才画框，
    而内置组件的 XML 不带任何皮肤属性，实机上只剩一块背景加文字，选中与未选中
    完全没有差别（用户报「复选框绘制有问题」）。SDK 因此自绘勾选框。
    """
    sdk = SDK.read_text(encoding="utf-8")
    assert "class OptionSkinControl" in sdk, "SDK 缺少复选框/单选框自绘控件"
    assert "void PaintStatusImage(HDC hDC) override" in sdk, "自绘控件未接管勾选框绘制"
    assert "void PaintText(HDC hDC) override" in sdk, "自绘控件未接管文字绘制"
    factory = _sdk_section("class ControlFactory final", "inline bool attach_event_sink")
    assert '_T("CheckBox")' in factory, "工厂未接管 CheckBox"
    assert '_T("Option")' in factory, "工厂未接管 Option"
    assert "OptionSkinControl<DuiLib::CCheckBoxUI, false>" in factory
    assert "OptionSkinControl<DuiLib::COptionUI, true>" in factory


def test_option_components_paint_with_antialiasing() -> None:
    """勾选框与勾选标记必须走 GDI+ 抗锯齿绘制，并保留 GDI 兜底。

    GDI 的 RoundRect/Ellipse 是硬边，圆角与圆形在 100% DPI 下呈锯齿；
    这里锁定抗锯齿开关、半像素对齐与兜底路径，避免后续重构退回纯 GDI。
    """
    sdk = SDK.read_text(encoding="utf-8")
    assert "#include <gdiplus.h>" in sdk, "SDK 未引入 GDI+"
    assert '#pragma comment(lib, "gdiplus.lib")' in sdk, "未声明 gdiplus 链接，单独编译会缺符号"
    antialias = _sdk_section("bool paint_antialiased(HDC hDC", "// GDI 兜底")
    assert "Gdiplus::SmoothingModeAntiAlias" in antialias, "绘制未开启抗锯齿"
    assert "Gdiplus::PixelOffsetModeHalf" in antialias, "描边未做半像素对齐，1px 线会被摊成两列"
    assert "Gdiplus::PenAlignmentCenter" in antialias, "描边对齐方式被改动"
    assert "graphics.DrawEllipse(&pen, box)" in antialias, "单选框圆形未走抗锯齿描边"
    assert "graphics.DrawPath(&pen, &path)" in antialias, "复选框圆角未走抗锯齿描边"
    assert "graphics.DrawLines(&mark_pen, points, 3)" in antialias, "勾选标记未走抗锯齿折线"
    paint = _sdk_section("void PaintStatusImage(HDC hDC) override", "// GDI 兜底")
    assert "paint_antialiased(hDC, box_rect, visual)" in paint
    assert "paint_extent(hDC, box_rect, visual)" in paint, "GDI+ 不可用时缺少 GDI 兜底"
    fallback = _sdk_section("// GDI 兜底", "// 勾选框边长")
    assert "::RoundRect(" in fallback and "::Ellipse(" in fallback, "GDI 兜底绘制被删除"
    assert "::LineTo(" in fallback, "GDI 兜底勾选标记被删除"


def test_option_components_default_background_is_white() -> None:
    """复选框/单选框的默认底色不能是灰块，否则会糊住自绘的勾选框。"""
    for name in ("checkbox", "radio"):
        text = (HEADERS / f"{name}.h").read_text(encoding="utf-8")
        assert '// @default "#FFFFFF"' in text, f"{name} 的默认背景色仍是灰底"
        assert "f0f0f0" not in text.lower(), f"{name} 仍残留灰底默认值"


def test_radio_declares_option_group() -> None:
    """单选框必须声明选项组，否则同组单选不会互斥。"""
    text = (HEADERS / "radio.h").read_text(encoding="utf-8")
    assert "SULANG_DUI_PROPERTY(group)" in text, "单选框未声明选项组属性"
    assert '// @default "选项组1"' in text, "选项组缺少默认组名"
    assert "group" in _sdk_property_keys(), "SDK 未实现选项组属性"


def test_window_component_migrates_legacy_option_background() -> None:
    """旧项目保存的灰底要迁移成白色，用户自定义的颜色保持原样。"""
    legacy = WindowComponent(kind="checkbox", properties={"background_color": "#f0f0f0"})
    assert legacy.properties["background_color"] == "#FFFFFF"
    legacy_radio = WindowComponent(kind="radio", properties={"background_color": "#F0F0F0"})
    assert legacy_radio.properties["background_color"] == "#FFFFFF"
    custom = WindowComponent(kind="checkbox", properties={"background_color": "#FFC107"})
    assert custom.properties["background_color"] == "#FFC107"


def test_generator_injects_control_factory_for_option_components(tmp_path: Path) -> None:
    """含复选框/单选框的窗体必须传宿主工厂，否则拿不到自绘控件。"""
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "工厂注入检查")
    form = program.forms[0]
    form.components = [
        WindowComponent(id="c1", kind="checkbox", name="复选框1", text="选项"),
    ]
    project = DuiProjectGenerator().generate(program, tmp_path, tmp_path / "gen")
    app_cpp = next(
        item for item in project.files if item.relative_path.endswith("SuDuiApplication.cpp")
    )
    assert "sulang::dui::ControlFactory factory;" in app_cpp.content, "未生成宿主工厂"
    assert "&factory" in app_cpp.content, "窗体创建时未传入宿主工厂"


def test_generator_injects_control_factory_for_combo(tmp_path: Path) -> None:
    """含组合框的窗体必须传宿主工厂，否则拿不到自绘下拉箭头。"""
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "组合框工厂注入检查")
    form = program.forms[0]
    form.components = [
        WindowComponent(id="combo1", kind="combo", name="组合框1", properties={"items": ["甲"]}),
    ]
    project = DuiProjectGenerator().generate(program, tmp_path, tmp_path / "gen")
    app_cpp = next(
        item for item in project.files if item.relative_path.endswith("SuDuiApplication.cpp")
    )
    assert "sulang::dui::ControlFactory factory;" in app_cpp.content, "组合框未触发宿主工厂"
    assert "&factory" in app_cpp.content, "窗体创建时未传入宿主工厂"
    xml = next(
        item for item in project.files if item.relative_path.endswith("SuDuiWindow.xml")
    )
    assert 'textpadding="6,2,6,2"' in xml.content, "组合框正文缺少左内边距"
    assert 'itemtextpadding="6,2,6,2"' in xml.content, "组合框下拉项缺少左内边距"


def test_combo_control_paints_drop_arrow_without_images() -> None:
    """组合框没有图片皮肤时也要有下拉箭头，否则与编辑框无法区分。"""
    sdk = SDK.read_text(encoding="utf-8")
    assert "class ComboSkinControl" in sdk, "SDK 缺少组合框自绘控件"
    factory = _sdk_section("class ControlFactory final", "inline bool attach_event_sink")
    assert '_T("Combo")' in factory, "工厂未接管 Combo"
    assert "new ComboSkinControl()" in factory
    arrow = _sdk_section("void paint_drop_arrow(HDC hDC)", "XML 控件工厂与事件挂接")
    assert "Gdiplus::SmoothingModeAntiAlias" in arrow, "下拉箭头未做抗锯齿"
    assert "GetBkImage()" in arrow, "自带皮肤的组合框会被重复画箭头"
    assert "graphics.DrawLines(&pen, points, 3)" in arrow, "下拉箭头未绘制"


def test_listbox_item_rows_skip_duilib_header() -> None:
    """内置列表框不分列，必须把 duilib 内置列表头压成 0 高，否则首行空一格。"""
    items = _sdk_section('strcmp(name, "items")', 'strcmp(name, "current_index")')
    assert "GetHeader()" in items, "未处理 duilib 内置列表头"
    assert "SetFixedHeight(0)" in items, "列表头未压成 0 高"
    assert "GetFontInfo(0)" in items, "条目行高未跟随字体度量，高 DPI 会裁字"
    assert "std::to_wstring(item_height)" in items, "条目行高仍写死像素"


def test_listbox_disable_propagates_to_items() -> None:
    """duilib 的列表条目各自判定 enabled：宿主禁用后条目仍可点选，必须同步。"""
    sdk = SDK.read_text(encoding="utf-8")
    assert "class ListSkinControl" in sdk, "SDK 缺少列表框控件"
    factory = _sdk_section("class ControlFactory final", "inline bool attach_event_sink")
    assert '_T("List")' in factory, "工厂未接管 List"
    assert "new ListSkinControl()" in factory
    skin = _sdk_section("class ListSkinControl final", "XML 控件工厂与事件挂接")
    assert "void SetEnabled(bool bEnable = true) override" in skin, "未同步宿主禁用状态"
    assert "item->SetEnabled(bEnable)" in skin, "宿主状态未下发到条目"
    items = _sdk_section('strcmp(name, "items")', 'strcmp(name, "current_index")')
    assert "item->SetEnabled(list->IsEnabled())" in items, "新建条目未继承宿主的禁用状态"


def test_generator_injects_control_factory_for_listbox(tmp_path: Path) -> None:
    """含列表框的窗体必须传宿主工厂，否则禁用态点选拦不住。"""
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "列表框工厂注入检查")
    form = program.forms[0]
    form.components = [
        WindowComponent(id="list1", kind="listbox", name="列表框1", properties={"items": ["A"]}),
    ]
    project = DuiProjectGenerator().generate(program, tmp_path, tmp_path / "gen")
    app_cpp = next(
        item for item in project.files if item.relative_path.endswith("SuDuiApplication.cpp")
    )
    assert "sulang::dui::ControlFactory factory;" in app_cpp.content, "列表框未触发宿主工厂"
    xml = next(
        item for item in project.files if item.relative_path.endswith("SuDuiWindow.xml")
    )
    assert 'itemdisabledtextcolor="#FF9AA5B1"' in xml.content, "列表框禁用文字颜色未指定"


def test_label_default_background_is_white() -> None:
    """标签不能自带灰底，否则文字像贴在一块灰色方块上。"""
    text = (HEADERS / "label.h").read_text(encoding="utf-8")
    assert '// @default "#ffffff"' in text, "标签默认底色仍是灰底"
    assert "f0f0f0" not in text.lower(), "标签仍残留灰底默认值"
    legacy = WindowComponent(kind="label", properties={"background_color": "#f0f0f0"})
    assert legacy.properties["background_color"] == "#FFFFFF", "旧标签灰底未迁移为白"
    custom = WindowComponent(kind="label", properties={"background_color": "#FFE082"})
    assert custom.properties["background_color"] == "#FFE082", "用户自定义的标签底色被覆盖"


def test_component_headers_have_no_orphan_docs() -> None:
    """头文件里不允许再出现「有文档却没有声明宏」的过期属性/事件说明。"""
    component_markers = ("// @component", "// @dui_create", "// @dui_control", "// @name_prefix")
    problems = []
    for name, text in _component_headers().items():
        lines = text.splitlines()
        for index, line in enumerate(lines):
            match = re.match(r"\s*// @name (.*)", line)
            if not match:
                continue
            end = index + 1
            while end < len(lines) and lines[end].strip().startswith("// @"):
                end += 1
            block = lines[index:end]
            if any(marker in part for part in block for marker in component_markers):
                continue
            following = end
            while following < len(lines) and not lines[following].strip():
                following += 1
            if following < len(lines) and "SULANG_DUI_" not in lines[following]:
                problems.append(f"{name}: {match.group(1).strip()}")
    assert not problems, "存在无声明宏的过期文档：" + "、".join(problems)
