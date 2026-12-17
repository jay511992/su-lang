from __future__ import annotations

import json
import re
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from compiler.picture_assets import (
    PICTURE_PROPERTIES,
    PICTURE_RESOURCE_TYPE,
    picture_resource_expression,
    picture_resource_files,
)
from model import project_metadata
from model.ast import Program, Subroutine
from model.component_cursor import CURSOR_PROPERTY
from model.component_events import event_definition, event_parameters, is_uievent_source
from model.component_font import FONT_MEMBERS, FONT_TYPE_NAME
from model.data_types import effective_value_type
from model.declarations import is_blank_name, named_declarations
from model.form_events import FORM_EVENT_KEYS, form_event_definition
from model.window_form import (
    BUNDLED_COMPONENT_MODULE_ID,
    COMPONENT_ARROW_FOCUS_KINDS,
    COMPONENT_GEOMETRY_PROPERTIES,
    CONTAINER_COMPONENT_KINDS,
    NONVISUAL_COMPONENT_KINDS,
    WindowComponent,
    WindowForm,
    component_definition,
    component_preview_properties,
    resolve_component_directory,
)

EventCall = tuple[WindowComponent, int, str, str, list[str]]

# 由 SDK ControlFactory 接管、可通过 DoEvent 转发鼠标/键盘/焦点事件的 duilib 控件。
# 这些控件在 XML 里由工厂包装成 ComponentControl，才具备 SDK 事件通道。
EVENT_SINK_CLASSES = frozenset({
    "Button", "CheckBox", "Option", "Combo", "List", "Label", "Edit", "RichEdit",
    "Progress", "Slider", "ScrollBar", "SuGroupBox",
})

EXTENDED_CONTROL_CLASSES = frozenset({
    "SuImageButton",
    "SuShape",
    "SuAnimation",
    "SuFileBox",
    "SuDatePicker",
    "SuCalendar",
    "SuCanvas",
    "SuDirectoryBox",
    "SuGrid",
    "SuSpin",
    "SuHyperlink",
    "SuCheckedList",
    "SuTabs",
    "SuColorPicker",
    "SuDriveBox",
    "SuTimer",
    "SuCommonDialog",
})
EVENT_SINK_CLASSES |= EXTENDED_CONTROL_CLASSES

WINDOW_XML_NAME = "SuDuiWindow.xml"
ROOT_CONTAINER_NAME = "su_root_container"
# 窗体 XML 同时以 RCDATA 资源编入 EXE：CDialogBuilder 仅在整数资源 ID 形式下
# 调用 FindResource（Core/UIDlgBuilder.cpp:25），字符串形式会被当作文件路径。
WINDOW_RESOURCE_HEADER_NAME = "SuDuiResources.h"
WINDOW_RESOURCE_SCRIPT_NAME = "SuDuiResources.rc"
WINDOW_XML_RESOURCE_MACRO = "SU_DUI_WINDOW_XML_ID"
WINDOW_XML_RESOURCE_ID = 9001


class DuiProjectGenerator:
    """把稳定窗体模型和 SuLang AST 转换为 duilib（DirectUI）C++ 工程。"""

    def __init__(self, cpp_generator: CppGenerator | None = None):
        self.cpp_generator = cpp_generator or CppGenerator()

    def generate(
        self,
        program: Program,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
        *,
        symbol_mode: str = "readable",
    ) -> CppProject:
        if project_metadata.ui_framework(program.metadata) != "dui":
            raise ValueError("DUI 生成器只能处理 ui_framework=dui 的项目")
        if project_metadata.target_kind(program.metadata) != "executable":
            raise ValueError("DUI 窗体当前只支持可执行项目")
        if not program.forms:
            raise ValueError("DUI 项目至少需要一个窗体")
        if len(program.forms) > 1:
            raise ValueError("当前 DUI 生成器暂只支持一个主窗体")
        project = self.cpp_generator.generate(
            program,
            project_root,
            generated_root,
            symbol_mode=symbol_mode,
        )
        root = Path(project_root).resolve() if project_root is not None else None
        output = Path(generated_root).resolve() if generated_root is not None else None
        project.files.append(
            GeneratedCppFile("SuDuiApplication.cpp", self._render_application(program, root))
        )
        project.files.append(GeneratedCppFile(WINDOW_XML_NAME, self._render_window_xml(program)))
        project.files.append(GeneratedCppFile(WINDOW_RESOURCE_HEADER_NAME, self._render_resource_header()))
        project.files.append(GeneratedCppFile(WINDOW_RESOURCE_SCRIPT_NAME,
                                              self._render_resource_script(program, root)))
        project.cmake = self.cpp_generator._render_cmake(program, project.files, root, output)
        return project

    # ------------------------------------------------------------------ C++ 应用

    def _render_application(
        self,
        program: Program,
        project_root: Path | None = None,
    ) -> str:
        form = program.forms[0]
        components = sorted(form.components, key=lambda item: item.z_order)
        declarations, calls = self._event_targets(program, components)
        form_event_declarations, form_event_calls = self._form_event_targets(program, form)
        startup = self.cpp_generator._find_startup(program)
        startup_declaration = ""
        startup_call: list[str] = []
        if startup is not None:
            startup_declaration = self._subroutine_declaration(*startup)
            startup_call = self._subroutine_invocation(startup[0], startup[1], "    ", "startup")
        form_class = f"SuFrame_{self._token(form.id)}"
        dynamic_ids = {
            item.id for item in components if self._is_dynamic_component(program, item)
        }
        code_ids = {
            item.id for item in components if self._is_code_component(program, item)
        }
        abi_ids = dynamic_ids | code_ids
        sink_ids = self._xml_event_components(components, abi_ids)
        needs_event_sink = bool(abi_ids) or bool(sink_ids)
        # 组件使用工厂包装实现属性、绘制及字体资源释放，事件绑定只决定是否挂接回调。
        needs_factory = bool(sink_ids) or any(
            (definition := component_definition(item.kind)) is not None
            and definition.dui is not None and definition.dui.class_name in EXTENDED_CONTROL_CLASSES
            or item.kind in {
                "label", "button", "picture", "checkbox", "radio", "combo", "listbox", "edit",
                "progress", "slider", "hscrollbar", "vscrollbar", "groupbox",
            }
            for item in components
        )
        boolean_handlers = {
            handler for handler, (_item, _id, _handler, event, _target) in calls.items()
            if (metadata := event_definition(event)) is not None and metadata.return_type == "逻辑型"
        }
        handler_lines = [
            f"    {'bool' if handler in boolean_handlers else 'void'} {handler}(const char* argumentsJson);"
            for _item, _control_id, handler, _event_name, _target in calls.values()
        ]
        handler_bodies = [
            "\n".join([
                f"{'bool' if handler in boolean_handlers else 'void'} {form_class}::{handler}(const char* argumentsJson) {{",
                *target_call,
                *(["    return true;"] if handler in boolean_handlers and not target_call[-1].strip().startswith("return ") else []),
                "}",
            ]).replace("\n\n", "\n")
            for handler, (_item, _control_id, _handler, _event_name, target_call) in calls.items()
        ]
        shared_header = (
            [f'#include "{self.cpp_generator._shared_header_name}"']
            if self.cpp_generator._shared_header_name else []
        )
        component_headers = sorted({
            definition.dui.header
            for item in components
            if (definition := component_definition(item.kind)) is not None
            and definition.dui is not None
            and definition.dui.header
            and item.id in abi_ids
        })
        dynamic_support = self._dynamic_runtime_support()
        member_lines = [
            (
                f"    SuDynamicComponent {self._member_name(item)};"
                if item.id in dynamic_ids else
                f"    {self._component_class_name(item)}* {self._member_name(item)} = nullptr;"
            )
            for item in components if item.id in abi_ids
        ]
        menu_items = self._normalize_menu_items(form.properties.get("menu_items", []))
        return "\n".join([
            "// 由 SuLang IDE 生成；请在窗体设计器中修改组件。",
            "#include <UIlib.h>",
            "#include <dui_component_sdk.h>",
            f'#include "{WINDOW_RESOURCE_HEADER_NAME}"',
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <cstdio>",
            "#include <cstring>",
            "#include <functional>",
            "#include <initializer_list>",
            "#include <string>",
            "#include <vector>",
            *component_headers,
            *shared_header,
            "",
            "using namespace DuiLib;",
            "",
            startup_declaration,
            *declarations,
            *form_event_declarations,
            "",
            *(dynamic_support if dynamic_ids else []),
            *( [""] if dynamic_ids else [] ),
            f"class {form_class} final : public CWindowWnd, public INotifyUI {{",
            "public:",
            "    LPCTSTR GetWindowClassName() const override {",
            f"        return L\"SuLangDui_{self._token(form.id)}\";",
            "    }",
            "    UINT GetClassStyle() const override { return CS_DBLCLKS; }",
            "    void Notify(TNotifyUI& msg) override;",
            "    LRESULT HandleMessage(UINT uMsg, WPARAM wParam, LPARAM lParam) override;",
            "    void OnFinalMessage(HWND hWnd) override;",
            "",
            "private:",
            "    void InitializeComponents();",
            *(
                [
                    "    static void SULANG_DUI_CALL OnComponentEvent(",
                    "        SuDuiComponentHandle instance, const char* eventKey,",
                    "        const char* argumentsJson, void* userData);",
                ]
                if needs_event_sink else []
            ),
            *handler_lines,
            "",
            "    CPaintManagerUI m_pm;",
            *(
                ["    ULONGLONG m_idle_since = 0;", "    bool m_idle_requested = true;"]
                if "window_idle" in form_event_calls else []
            ),
            *( ["    HMENU m_mainMenu = nullptr;"] if menu_items else [] ),
            *member_lines,
            "};",
            "",
            *self._render_handle_message(
                form_class,
                menu_items,
                form_event_calls,
                needs_factory=needs_factory,
            ),
            "",
            *self._render_initialize(
                program, components, dynamic_ids, code_ids, menu_items, sink_ids,
                project_root,
            ),
            "",
            *self._render_notify(calls, form_class),
            "",
            *(
                self._abi_event_routes(calls, form_class, dynamic_ids, code_ids, sink_ids)
                if needs_event_sink else []
            ),
            "",
            *handler_bodies,
            "",
            *self._render_component_bridge(),
            "",
            *self._render_final_message(form_class, components, dynamic_ids),
            "",
            *self._render_main(program, form, form_class, startup_call),
            "",
        ]).replace("\n\n\n", "\n\n")

    @staticmethod
    def _render_component_bridge() -> list[str]:
        """供易源码“组件名.属性”和无参方法使用的运行期桥。

        生成子程序是命名空间内的自由函数，没有窗口对象；桥按控件名查登记表。
        """
        return [
            "namespace sulang { namespace component_bridge {",
            "void set_text(const char* name, const char* text) {",
            "    DuiLib::CControlUI* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control == nullptr) { return; }",
            "    const std::wstring value = sulang::dui::utf8_to_wide(text);",
            "    control->SetText(value.c_str());",
            "    control->Invalidate();",
            "}",
            "std::string get_text(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    return control ? sulang::dui::wide_to_utf8(control->GetText().GetData()) : std::string{};",
            "}",
            "bool get_visible(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    return control && control->IsVisible();",
            "}",
            "bool get_enabled(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    return control && control->IsEnabled();",
            "}",
            "int get_range_value(const char* name, const char* property) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    int value = 0;",
            "    if (control) sulang::dui::get_range_integer(*control, property, value);",
            "    return value;",
            "}",
            "void set_range_value(const char* name, const char* property, int value) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control) sulang::dui::set_property_json(*control, property, std::to_string(value).c_str());",
            "}",
            "std::string get_property_text(const char* name, const char* prop) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (!control) return {};",
            "    std::wstring value;",
            "    if (auto* extended = dynamic_cast<sulang::dui::ExtendedControl*>(control)) {",
            "        if (extended->extended_text(prop, value)) return sulang::dui::wide_to_utf8(value.c_str());",
            "    }",
            '    if (std::strcmp(prop, "text") == 0) return sulang::dui::wide_to_utf8(control->GetText().GetData());',
            '    if (std::strcmp(prop, "font_family") == 0) return sulang::dui::component_font(*control).family;',
            '    if (std::strcmp(prop, "image") == 0) return sulang::dui::wide_to_utf8(control->GetCustomAttribute(_T("su_image")));',
            '    if (std::strcmp(prop, "group") == 0) {',
            "        if (auto* option = dynamic_cast<COptionUI*>(control)) return sulang::dui::wide_to_utf8(option->GetGroup());",
            "    }",
            '    if (std::strcmp(prop, "alignment") == 0) {',
            "        int value = 0;",
            "        sulang::dui::get_range_integer(*control, prop, value);",
            '        return value == 1 ? "center" : value == 2 ? "right" : "left";',
            "    }",
            '    if (control && std::strcmp(prop, "tag") == 0) return sulang::dui::wide_to_utf8(control->GetUserData().GetData());',
            '    if (control && std::strcmp(prop, "name") == 0) {',
            '        const auto* value = control->GetCustomAttribute(_T("su_component_name"));',
            '        return value ? sulang::dui::wide_to_utf8(value) : name;',
            '    }',
            '    if (control && std::strcmp(prop, "remark") == 0) {',
            '        return sulang::dui::wide_to_utf8(control->GetCustomAttribute(_T("su_remark")));',
            '    }',
            "    const auto color = sulang::dui::component_color(*control, prop);",
            "    return color ? sulang::dui::wide_to_utf8(sulang::dui::color_text(color).c_str()) : std::string{};",
            "}",
            "void set_property_text(const char* name, const char* prop, const std::string& value) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control) {",
            '        const std::string json = "\\"" + sulang::dui::json_escape(value) + "\\"";',
            "        sulang::dui::set_property_json(*control, prop, json.c_str());",
            "    }",
            "}",
            "std::vector<std::string> get_property_strings(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    std::vector<std::wstring> items;",
            "    std::vector<std::string> values;",
            "    if (control && sulang::dui::get_component_strings(*control, items)) {",
            "        values.reserve(items.size());",
            "        for (const auto& item : items) values.push_back(sulang::dui::wide_to_utf8(item.c_str()));",
            "    }",
            "    return values;",
            "}",
            "void set_property_strings(const char* name, const std::vector<std::string>& values) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (!control) return;",
            '    std::string json = "[";',
            "    for (const auto& value : values) {",
            "        if (json.size() > 1) json += ',';",
            "        json += sulang::dui::json_string_value(sulang::dui::utf8_to_wide(value.c_str()));",
            "    }",
            "    json += ']';",
            '    sulang::dui::set_property_json(*control, "items", json.c_str());',
            "}",
            "std::vector<std::uint8_t> get_mouse_pointer(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    auto* source = dynamic_cast<sulang::dui::ComponentCursorSource*>(control);",
            "    if (source) return source->component_cursor().bytes();",
            "    return {};",
            "}",
            "void set_mouse_pointer(const char* name, const std::vector<std::uint8_t>& value) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (auto* source = dynamic_cast<sulang::dui::ComponentCursorSource*>(control)) {",
            "        source->component_cursor().assign(value);",
            "    }",
            "}",
            "std::chrono::system_clock::time_point get_property_date(const char* name, const char* prop) {",
            "    const auto text = sulang::dui::utf8_to_wide(get_property_text(name, prop).c_str());",
            "    SYSTEMTIME date{};",
            "    if (!sulang::dui::component_date(text, date)) return {};",
            "    using namespace std::chrono;",
            "    return time_point_cast<system_clock::duration>(sys_days{year{date.wYear}/date.wMonth/date.wDay});",
            "}",
            "void set_property_date(const char* name, const char* prop, std::chrono::system_clock::time_point value) {",
            "    using namespace std::chrono;",
            "    const year_month_day date{floor<days>(value)};",
            "    if (!date.ok()) return;",
            "    char text[16]{};",
            '    sprintf_s(text, "%04d-%02u-%02u", int(date.year()), unsigned(date.month()), unsigned(date.day()));',
            "    set_property_text(name, prop, text);",
            "}",
            "bool get_property_bool(const char* name, const char* prop) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            '    if (control && std::strcmp(prop, "track_drag") == 0) {',
            "        if (auto* range = dynamic_cast<sulang::dui::RangeState*>(control)) return range->track_drag;",
            "    }",
            '    if (control && std::strcmp(prop, "disabled") == 0) return !control->IsEnabled();',
            '    if (control && std::strcmp(prop, "tab_stop") == 0) return (control->GetControlFlags() & UIFLAG_TABSTOP) != 0;',
            '    if (std::strcmp(prop, "checked") == 0) {',
            "        auto* option = dynamic_cast<COptionUI*>(control);",
            "        return option && option->IsSelected();",
            "    }",
            '    if (control && std::strcmp(prop, "word_wrap") == 0) {',
            "        const auto* label = dynamic_cast<DuiLib::CLabelUI*>(control);",
            "        return label && (label->GetTextStyle() & DT_WORDBREAK) != 0;",
            "    }",
            "    bool value = false;",
            "    if (auto* extended = dynamic_cast<sulang::dui::ExtendedControl*>(control)) {",
            "        if (extended->extended_bool(prop, value)) return value;",
            "    }",
            "    if (control && sulang::dui::is_font_property(prop)) {",
            "        const auto font = sulang::dui::component_font(*control);",
            '        if (std::strcmp(prop, "font_bold") == 0) return font.bold;',
            '        if (std::strcmp(prop, "font_italic") == 0) return font.italic;',
            '        if (std::strcmp(prop, "font_underline") == 0) return font.underline;',
            '        if (std::strcmp(prop, "font_strike_out") == 0) return font.strike_out;',
            "    }",
            "    return value;",
            "}",
            "void set_property_bool(const char* name, const char* prop, bool value) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            '    if (control) sulang::dui::set_property_json(*control, prop, value ? "true" : "false");',
            "}",
            "SuDuiFont get_property_font(const char* name) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    return control ? sulang::dui::component_font(*control) : SuDuiFont{};",
            "}",
            "void set_property_font(const char* name, const SuDuiFont& value) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control) sulang::dui::apply_font(*control, value);",
            "}",
            "std::string argument(const std::string& value) {",
            '    return "\\"" + sulang::dui::json_escape(value) + "\\"";',
            "}",
            "static std::string invoke_method(const char* name, const char* method, std::initializer_list<std::string> args) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (!control) return {};",
            '    std::string json = "[";',
            "    for (const auto& value : args) {",
            "        if (json.size() > 1) json += ',';",
            "        json += value;",
            "    }",
            "    json += ']';",
            "    std::string output;",
            "    if (auto* extended = dynamic_cast<sulang::dui::ExtendedControl*>(control)) {",
            "        if (extended->call_extended_method(method, json.c_str(), output) == sulang::dui::kSuccess) return output;",
            "    }",
            "    return {};",
            "}",
            "int call_integer(const char* name, const char* method, std::initializer_list<std::string> args) {",
            "    return std::atoi(invoke_method(name, method, args).c_str());",
            "}",
            "std::vector<int> call_integer_array(const char* name, const char* method, std::initializer_list<std::string> args) {",
            "    const auto json = invoke_method(name, method, args);",
            "    std::vector<int> values;",
            "    if (!sulang::dui::json_integer_array(json.c_str(), values)) values.clear();",
            "    return values;",
            "}",
            "bool call_boolean(const char* name, const char* method, std::initializer_list<std::string> args) {",
            '    return invoke_method(name, method, args) == "true";',
            "}",
            "std::string call_text(const char* name, const char* method, std::initializer_list<std::string> args) {",
            "    std::wstring output;",
            "    const auto json = invoke_method(name, method, args);",
            "    if (sulang::dui::json_string(json.c_str(), output)) return sulang::dui::wide_to_utf8(output.c_str());",
            "    return {};",
            "}",
            "void call_void(const char* name, const char* method, std::initializer_list<std::string> args) {",
            "    invoke_method(name, method, args);",
            "}",
            "void call_method(const char* name, const char* method) {",
            "    auto* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control) {",
            "        char result[8]{};",
            "        sulang::dui::call_method_json(*control, method, \"[]\", result, sizeof(result));",
            "    }",
            "}",
            "void set_visible(const char* name, bool visible) {",
            "    DuiLib::CControlUI* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control == nullptr) { return; }",
            "    control->SetVisible(visible);",
            "}",
            "void set_enabled(const char* name, bool enabled) {",
            "    DuiLib::CControlUI* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control == nullptr) { return; }",
            "    control->SetEnabled(enabled);",
            "}",
            "}}  // namespace sulang::component_bridge",
        ]

    def _render_handle_message(
        self,
        form_class: str,
        menu_items: list[dict],
        form_events: dict[str, str] | None = None,
        *,
        needs_factory: bool = False,
    ) -> list[str]:
        calls = dict(form_events or {})
        factory_argument = "&factory" if needs_factory else "nullptr"
        lines = [
            f"LRESULT {form_class}::HandleMessage(UINT uMsg, WPARAM wParam, LPARAM lParam) {{",
            "    if (uMsg == WM_CREATE) {",
            "        m_pm.Init(m_hWnd);",
            "        CDialogBuilder builder;",
        ]
        if needs_factory:
            lines.extend([
                "        // 由 SDK 工厂创建按钮，才能把鼠标/键盘事件转发到事件通道。",
                "        sulang::dui::ControlFactory factory;",
            ])
        lines.extend([
            "        // 窗体 XML 以 RCDATA 资源编入 EXE，单文件即可运行。资源类型必须是",
            "        // RT_RCDATA（数值 10）：rc.exe 的 RCDATA 关键字生成的就是数值类型，",
            "        // 传字符串 \"RCDATA\" 会查不到资源。",
            (
                "        CControlUI* root = builder.Create(STRINGorID(MAKEINTRESOURCE("
                f"SU_DUI_WINDOW_XML_ID)), RT_RCDATA, {factory_argument}, &m_pm);"
            ),
            "        if (root == nullptr) {",
            "            // 资源缺失时（设计期单独替换布局）退回同目录 XML。",
            (
                f"            root = builder.Create(_T(\"{WINDOW_XML_NAME}\"), nullptr, "
                f"{factory_argument}, &m_pm);"
            ),
            "        }",
            "        if (root == nullptr) { return -1; }",
            "        m_pm.AttachDialog(root);",
            "        RECT rcClient = { 0, 0, 0, 0 };",
            "        ::GetClientRect(m_hWnd, &rcClient);",
            "        root->SetPos(rcClient);",
            "        CControlUI* container = m_pm.FindControl(_T(\"su_root_container\"));",
            "        if (container != nullptr) { container->SetPos(rcClient); }",
            "        m_pm.AddNotifier(this);",
            "        InitializeComponents();",
        ])
        if "window_idle" in calls:
            lines.append("        ::SetTimer(m_hWnd, 0x5355, 50, nullptr);")
        if "window_create" in calls:
            lines.append(f"        {calls['window_create']}")
        lines += [
            "        return 0;",
            "    }",
            "    if (uMsg == WM_CLOSE) {",
        ]
        for key in ("window_close_request", "window_close_query"):
            if key in calls:
                lines.append(f"        {calls[key]}")
        lines += [
            "        ::DestroyWindow(m_hWnd);",
            "        return 0;",
            "    }",
            "    if (uMsg == WM_DESTROY) {",
        ]
        if "window_destroy" in calls:
            lines.append(f"        {calls['window_destroy']}")
        lines += [
            "        ::PostQuitMessage(0);",
            "        return 0;",
            "    }",
        ]
        if "window_idle" in calls:
            lines += [
                "    if ((uMsg >= WM_KEYFIRST && uMsg <= WM_KEYLAST) || (uMsg >= WM_MOUSEFIRST && uMsg <= WM_MOUSELAST)) {",
                "        m_idle_since = 0;",
                "        m_idle_requested = true;",
                "    }",
                "    if (uMsg == WM_TIMER && wParam == 0x5355) {",
                "        MSG pending{};",
                "        if (m_idle_requested && !::PeekMessageW(&pending, nullptr, 0, 0, PM_NOREMOVE)) {",
                "            const ULONGLONG now = ::GetTickCount64();",
                "            if (m_idle_since == 0) m_idle_since = now;",
                "            const int su_idle_ms = static_cast<int>((std::min)(now - m_idle_since, 2147483647ULL));",
                f"            {calls['window_idle']}",
                "        }",
                "        return 0;",
                "    }",
            ]
        if "window_tray" in calls:
            lines += [
                "    if (uMsg == WM_APP + 0x535) {",
                "        const UINT su_event = LOWORD(lParam);",
                "        const int su_tray_action = su_event == WM_LBUTTONUP ? 1 : su_event == WM_LBUTTONDBLCLK ? 2 : su_event == WM_RBUTTONUP ? 3 : 0;",
                f"        if (su_tray_action != 0) {{ {calls['window_tray']} }}",
                "        return 0;",
                "    }",
            ]
        if "window_move" in calls:
            lines += [
                "    if (uMsg == WM_MOVE) {",
                f"        {calls['window_move']}",
                "    }",
            ]
        lines += [
            "    if (uMsg == WM_SIZE) {",
            "        if (m_pm.GetRoot() != nullptr) {",
            "            RECT rcRoot = { 0, 0, LOWORD(lParam), HIWORD(lParam) };",
            "            m_pm.GetRoot()->SetPos(rcRoot);",
            "            CControlUI* container = m_pm.FindControl(_T(\"su_root_container\"));",
            "            if (container != nullptr) { container->SetPos(rcRoot); }",
            "        }",
        ]
        if "window_size" in calls:
            lines.append(f"        {calls['window_size']}")
        lines += ["    }"]
        if "window_activate" in calls or "window_deactivate" in calls:
            lines += [
                "    if (uMsg == WM_ACTIVATE) {",
                "        if (LOWORD(wParam) == WA_INACTIVE) {",
            ]
            if "window_deactivate" in calls:
                lines.append(f"            {calls['window_deactivate']}")
            lines += [
                "        } else {",
            ]
            if "window_activate" in calls:
                lines.append(f"            {calls['window_activate']}")
            lines += ["        }", "    }"]
        if "window_first_activate" in calls:
            lines += [
                "    if (uMsg == WM_ACTIVATE) {",
                "        static bool su_first_activate = true;",
                "        if (su_first_activate && LOWORD(wParam) != WA_INACTIVE) {",
                "            su_first_activate = false;",
                f"            {calls['window_first_activate']}",
                "        }",
                "    }",
            ]
        if "window_show" in calls or "window_hide" in calls:
            lines += [
                "    if (uMsg == WM_SHOWWINDOW) {",
                "        if (wParam != FALSE) {",
            ]
            if "window_show" in calls:
                lines.append(f"            {calls['window_show']}")
            lines += ["        } else {"]
            if "window_hide" in calls:
                lines.append(f"            {calls['window_hide']}")
            lines += ["        }", "    }"]
        if menu_items:
            lines.append("    if (uMsg == WM_COMMAND && lParam == 0) { return 0; }")
        lines += [
            "    LRESULT lResult = 0;",
            "    if (m_pm.MessageHandler(uMsg, wParam, lParam, lResult)) { return lResult; }",
            "    return CWindowWnd::HandleMessage(uMsg, wParam, lParam);",
            "}",
        ]
        return lines

    def _render_initialize(
        self,
        program: Program,
        components: list[WindowComponent],
        dynamic_ids: set[str],
        code_ids: set[str],
        menu_items: list[dict],
        sink_ids: set[str] | None = None,
        project_root: Path | None = None,
    ) -> list[str]:
        form_class = self._frame_class(program)
        sink_ids = sink_ids or set()
        lines = [f"void {form_class}::InitializeComponents() {{", "    CControlUI* control = nullptr;"]
        positions = {item.id: index for index, item in enumerate(components)}
        parents = self._component_parents(program, components)
        ordered: list[WindowComponent] = []
        children: dict[str, list[WindowComponent]] = {}
        for item in components:
            parent = parents.get(item.id)
            children.setdefault(parent.id if parent is not None else "", []).append(item)
        branch = list(reversed(children.get("", ())))
        while branch:
            item = branch.pop()
            ordered.append(item)
            branch.extend(reversed(children.get(item.id, ())))
        for item in ordered:
            name = self._control_name(item)
            definition = component_definition(item.kind)
            if item.id in dynamic_ids:
                member = self._member_name(item)
                reference = self._component_reference(program, item)
                runtime_path = reference.module_component_runtime if reference is not None else ""
                entry = reference.module_component_entry if reference is not None else "SuDuiGetComponentApi"
                lines.extend([
                    (
                        f"    {member} = SuCreateDynamicComponent({self._wide(runtime_path)}, "
                        f"\"{self._narrow(entry)}\", \"{self._narrow(item.kind)}\", &m_pm);"
                    ),
                    f"    if ({member}.instance == nullptr) {{ return; }}",
                    (
                        f"    {member}.api->set_bounds({member}.instance, {item.x}, {item.y}, "
                        f"{item.width}, {item.height});"
                    ),
                ])
                if definition is not None:
                    lines.extend(
                        f'    {member}.api->set_property({member}.instance, '
                        f'"{self._narrow(property_name)}", "{self._json_literal(value)}");'
                        for property_name, value in self._component_property_values(
                            definition, item, project_root
                        )
                    )
                lines.append(
                    f"    {member}.api->set_event_sink({member}.instance, "
                    f"&{form_class}::OnComponentEvent, this);"
                )
                lines.append(
                    f"    sulang::dui::register_control({member}.instance, "
                    f"sulang::dui::utf8_to_wide(\"{self._narrow(item.name)}\"));"
                )
                continue
            if item.id in code_ids:
                # 源码模式自定义控件由支持库 C++ 类创建，duilib 无法识别其 XML 标签。
                member = self._member_name(item)
                class_name = self._component_class_name(item)
                lines.extend([
                    f"    {member} = new {class_name}();",
                    f"    {member}->SetName(_T(\"{name}\"));",
                    f"    static_cast<CContainerUI*>(m_pm.GetRoot())->Add({member});",
                    (
                        f"    {member}->SetPos(RECT{{{item.x}, {item.y}, "
                        f"{item.x + item.width}, {item.y + item.height}}});"
                    ),
                    (
                        f"    {member}->set_event_sink("
                        f"&{form_class}::OnComponentEvent, this);"
                    ),
                ])
                lines.extend(
                    f'    {member}->set_property_json('
                    f'"{self._narrow(property_name)}", "{self._json_literal(value)}");'
                    for property_name, value in self._component_property_values(
                        definition, item, project_root
                    )
                )
                lines.append(
                    f"    sulang::dui::register_control({member}, "
                    f"sulang::dui::utf8_to_wide(\"{self._narrow(item.name)}\"));"
                )
                continue
            parent = parents.get(item.id)
            x = item.x - parent.x if parent is not None else item.x
            y = item.y - parent.y if parent is not None else item.y
            lines.append(f"    control = m_pm.FindControl(_T(\"{name}\"));")
            lines.append("    if (control != nullptr) {")
            lines.append(
                f"        control->SetPos(RECT{{ {x}, {y}, {x + item.width}, {y + item.height} }});"
            )
            if definition is not None:
                lines.extend(
                    f'        sulang::dui::set_property_json(*control, '
                    f'"{self._narrow(property_name)}", {self._component_property_argument(property_name, value)});'
                    for property_name, value in self._component_property_values(
                        definition, item, project_root
                    )
                )
                if definition.module_id == BUNDLED_COMPONENT_MODULE_ID:
                    if "tab_stop" in definition.properties:
                        lines.append(
                            f'        sulang::dui::set_property_json(*control, "tab_sequence", "{positions[item.id]}");'
                        )
                    if item.kind in COMPONENT_ARROW_FOCUS_KINDS:
                        lines.append('        sulang::dui::set_property_json(*control, "arrow_focus", "true");')
            if item.kind in NONVISUAL_COMPONENT_KINDS and not item.properties.get("enabled", True):
                lines.append('        control->SetEnabled(false);')
            if item.id in sink_ids:
                lines.append(
                    "        sulang::dui::attach_event_sink(control, "
                    f"&{form_class}::OnComponentEvent, this"
                    + (", false);" if definition is not None and definition.module_id == BUNDLED_COMPONENT_MODULE_ID else ");")
                )
            lines.append(
                f"        sulang::dui::register_control(control, "
                f"sulang::dui::utf8_to_wide(\"{self._narrow(item.name)}\"));"
            )
            if parent is not None and parent.kind == "tabs":
                try:
                    page = max(0, min(2147483647, int(item.properties.get("tab_page", 0))))
                except (ValueError, TypeError, OverflowError):
                    page = 0
                lines.extend([
                    f'        if (auto* tabs = dynamic_cast<sulang::dui::ChoiceControl*>(m_pm.FindControl(L"{self._control_name(parent)}"))) {{',
                    f"            tabs->bind_page(control, {page});",
                    "        }",
                ])
            lines.append("    }")
        # 表格的数据源可能在当前组件之后创建。注册全部组件后再应用绑定和初始选区。
        for item in ordered:
            if item.kind != "grid" or not item.properties.get("data_source"):
                continue
            name = self._control_name(item)
            source = self._json_literal(item.properties["data_source"])
            index = self._json_literal(item.properties.get("current_index", -1))
            lines.extend([
                f'    if (auto* grid = m_pm.FindControl(L"{name}")) {{',
                f'        sulang::dui::set_property_json(*grid, "data_source", "{source}");',
                # 旧版「现行选中项」沿用从 0 开始的整行选择。
                f'        sulang::dui::set_property_json(*grid, "current_index", "{index}");',
                "    }",
            ])
        if menu_items:
            lines.extend(self._menu_create_lines(menu_items))
        if any(item.kind == "edit" and item.properties.get("data_source") for item in ordered):
            lines.append("    sulang::dui::refresh_grid_bindings();")
        lines.append("}")
        return lines

    def _render_notify(
        self,
        calls: dict[str, EventCall],
        form_class: str,
    ) -> list[str]:
        lines = [
            f"void {form_class}::Notify(TNotifyUI& msg) {{",
            "    if (msg.pSender != nullptr) {",
            "        const CDuiString sender = msg.pSender->GetName();",
            "        const CDuiString type = msg.sType;",
        ]
        for item, _control_id, handler, event_name, _target in calls.values():
            definition = component_definition(item.kind)
            route = definition.dui.event(event_name) if definition is not None and definition.dui is not None else None
            notify_type = route.notify_type if route is not None else event_name
            arguments = route.arguments if route is not None else "none"
            if is_uievent_source(notify_type):
                # 这些事件没有 Notify，由控件 DoEvent → OnComponentEvent 转发。
                continue
            metadata = event_definition(event_name)
            call = f"{handler}(argumentsJson.c_str())"
            if metadata is not None and metadata.return_type == "逻辑型":
                call = f"if (msg.lParam != 0) *reinterpret_cast<bool*>(msg.lParam) = {call}"
            lines.extend([
                f"        if (sender == _T(\"{self._control_name(item)}\") && type == _T(\"{notify_type}\")) {{",
                f"            const std::string argumentsJson = sulang::dui::event_arguments_json(msg, \"{arguments}\");",
                f"            {call};",
                "            return;",
                "        }",
            ])
        lines.extend([
            "    }",
            "}",
        ])
        return lines

    def _abi_event_routes(
        self,
        calls: dict[str, EventCall],
        form_class: str,
        dynamic_ids: set[str],
        code_ids: set[str],
        sink_ids: set[str] | None = None,
    ) -> list[str]:
        """源码/动态/XML 控件事件入口，按实例与事件键分发到已绑定子程序。"""
        sink_ids = sink_ids or set()
        lines = [
            f"void SULANG_DUI_CALL {form_class}::OnComponentEvent(",
            "    SuDuiComponentHandle instance, const char* eventKey,",
            "    const char* argumentsJson, void* userData) {",
            f"    auto* self = static_cast<{form_class}*>(userData);",
            "    if (self == nullptr || eventKey == nullptr) { return; }",
        ]
        for item, _control_id, handler, event_name, _target in calls.values():
            if item.id in sink_ids:
                definition = component_definition(item.kind)
                route = (
                    definition.dui.event(event_name)
                    if definition is not None and definition.dui is not None else None
                )
                if route is None or not is_uievent_source(route.notify_type):
                    continue
                lines.extend([
                    (
                        "    if (instance == self->m_pm.FindControl("
                        f"_T(\"{self._control_name(item)}\")) && std::strcmp(eventKey, "
                        f"\"{self._narrow(event_name)}\") == 0) {{"
                    ),
                    f"        self->{handler}(argumentsJson);",
                    "        return;",
                    "    }",
                ])
                continue
            if item.id not in dynamic_ids and item.id not in code_ids:
                continue
            member = f"self->{self._member_name(item)}"
            instance_expression = f"{member}.instance" if item.id in dynamic_ids else member
            lines.extend([
                (
                    f"    if (instance == {instance_expression} && std::strcmp(eventKey, "
                    f"\"{self._narrow(event_name)}\") == 0) {{"
                ),
                f"        self->{handler}(argumentsJson);",
                "        return;",
                "    }",
            ])
        lines.extend(["}", ""])
        return lines

    def _render_final_message(
        self,
        form_class: str,
        components: list[WindowComponent],
        dynamic_ids: set[str],
    ) -> list[str]:
        lines = [f"void {form_class}::OnFinalMessage(HWND hWnd) {{"]
        lines.extend(
            f"    SuDestroyDynamicComponent({self._member_name(item)});"
            for item in components if item.id in dynamic_ids
        )
        lines.extend(["    CWindowWnd::OnFinalMessage(hWnd);", "}"])
        return lines

    def _render_main(
        self,
        program: Program,
        form,
        form_class: str,
        startup_call: list[str],
    ) -> list[str]:
        del program
        return [
            "int APIENTRY wWinMain(HINSTANCE hInstance, HINSTANCE, LPWSTR, int) {",
            "    CPaintManagerUI::SetInstance(hInstance);",
            "    CPaintManagerUI::SetResourcePath(CPaintManagerUI::GetInstancePath());",
            f"    {form_class} frame;",
            (
                f"    frame.Create(nullptr, {self._wide(form.title)}, "
                f"{self._form_style(form.properties)}, WS_EX_APPWINDOW, "
                f"CW_USEDEFAULT, CW_USEDEFAULT, {form.width}, {form.height});"
            ),
            *( ["    frame.CenterWindow();"] if form.properties.get("start_centered", True) else [] ),
            "    frame.ShowWindow(true, true);",
            *startup_call,
            "    return CPaintManagerUI::MessageLoop();",
            "}",
        ]

    # ------------------------------------------------------------------ XML 布局

    def _render_resource_header(self) -> str:
        """资源 ID 常量：C++ 与 rc.exe 共用同一份定义。"""
        return "\n".join([
            "// 由 SuLang IDE 生成；窗体 XML 的 RCDATA 资源 ID。",
            "#pragma once",
            "",
            f"#define {WINDOW_XML_RESOURCE_MACRO} {WINDOW_XML_RESOURCE_ID}",
            "",
        ])

    def _render_resource_script(self, program: Program, project_root: Path | None) -> str:
        """把窗体 XML 与图片编入 EXE；rc.exe 以脚本所在目录解析相对路径。"""
        lines = [
            "// 由 SuLang IDE 生成；rc.exe 将窗体 XML 与图片框用到的图片编入 EXE。",
            f'#include "{WINDOW_RESOURCE_HEADER_NAME}"',
            "",
            f'{WINDOW_XML_RESOURCE_MACRO} RCDATA "{WINDOW_XML_NAME}"',
        ]
        # 图片用自定义字符串类型：duilib 的 bkimage 以 res='名字' restype='类型' 查找，
        # FindResource 的类型参数是字符串，numeric RCDATA 反而匹配不到。
        # 类型名不能加引号：rc.exe 会把引号当成类型名的一部分写进资源表。
        for _source, relative, name in picture_resource_files(program, project_root):
            lines.append(f'{name} {PICTURE_RESOURCE_TYPE} "{relative}"')
        lines.append("")
        return "\n".join(lines)

    def _component_parents(self, program: Program, components: list[WindowComponent]) -> dict[str, WindowComponent]:
        """只挂接有真实容器实现的组件，并保留旧工程中的窗体绝对坐标。"""
        by_id = {item.id: item for item in components}
        parents: dict[str, WindowComponent] = {}
        for child in components:
            parent = by_id.get(child.parent_id)
            if parent is None or parent.kind not in CONTAINER_COMPONENT_KINDS:
                continue
            if child.kind in NONVISUAL_COMPONENT_KINDS or self._is_dynamic_component(program, child):
                continue
            if self._is_code_component(program, child):
                continue
            seen = {child.id}
            current: WindowComponent | None = parent
            while current is not None and current.id not in seen:
                seen.add(current.id)
                current = by_id.get(current.parent_id)
            if current is None:
                parents[child.id] = parent
        return parents

    def _render_window_xml(self, program: Program) -> str:
        form = program.forms[0]
        components = sorted(form.components, key=lambda item: item.z_order)
        # duilib 的 CDialogBuilder::_Parse 只把第一个子控件作为根返回；pParent 为空时其余子控件不会被
    # 挂载，因此必须用一个容器包住全部控件，再由 CPaintManagerUI 在 WM_SIZE 时把它铺满客户区。
        background = str(form.properties.get("background_color") or "#FFFFFFFF")
        lines = [
            '<?xml version="1.0" encoding="utf-8"?>',
            "<!-- 由 SuLang IDE 生成；控件位置来自窗体设计器。 -->",
            (
                f'<Window size="{form.width},{form.height}" caption="0,0,0,0" sizebox="4,4,4,4" '
                f'mininfo="240,160" maxinfo="0,0">'
            ),
            f'  <Container name="{ROOT_CONTAINER_NAME}" bkcolor="{background}">',
        ]
        parents = self._component_parents(program, components)
        groups: dict[str, list[WindowComponent]] = {}
        for item in components:
            parent = parents.get(item.id)
            groups.setdefault(parent.id if parent is not None else "", []).append(item)

        def append_components(parent_id: str, indent: str) -> None:
            for child in groups.get(parent_id, ()):
                xml = self._xml_component(program, child, parents.get(child.id))
                if not xml:
                    continue
                tag = self._component_class_name(child)
                if groups.get(child.id):
                    lines.append(f"{indent}{xml[0][:-2]}>")
                    append_components(child.id, indent + "  ")
                    lines.append(f"{indent}</{tag}>")
                else:
                    lines.append(indent + xml[0])

        append_components("", "    ")
        lines.extend(["  </Container>", "</Window>", ""])
        return "\n".join(lines)

    def _xml_component(
        self, program: Program, item: WindowComponent, parent: WindowComponent | None = None,
    ) -> list[str]:
        definition = component_definition(item.kind)
        dui = definition.dui if definition is not None else None
        if dui is None:
            raise ValueError(f"组件支持库未声明 DUI 控件类型：{item.kind}")
        if self._is_dynamic_component(program, item) or dui.create_mode == "code":
            # 动态/源码组件由支持库在 InitializeComponents 中创建并挂到客户区容器。
            return []
        x = item.x - parent.x if parent is not None else item.x
        y = item.y - parent.y if parent is not None else item.y
        attributes = [
            f'name="{self._control_name(item)}"',
            'float="true"',
            f'pos="{x},{y},{x + item.width},{y + item.height}"',
            f'text="{self._xml_escape(item.text)}"',
        ]
        if dui.style:
            attributes.append(dui.style)
        if item.kind in {"button", "image_button", "color_picker"}:
            attributes.extend([
                'bkcolor="#FFF5F5F5"',
                'hotbkcolor="#FFE3ECF7"',
                'pushedbkcolor="#FFCFE0F2"',
                'bordercolor="#FF9AA5B1"',
                'bordersize="1"',
                'round="3,3"',
            ])
        elif item.kind == "edit":
            attributes.extend(['bkcolor="#FFFFFFFF"', 'bordercolor="#FF9AA5B1"', 'bordersize="1"', 'textpadding="4,2,4,2"'])
        elif item.kind == "combo":
            attributes.extend([
                'bkcolor="#FFFFFFFF"', 'bordercolor="#FF9AA5B1"', 'bordersize="1"',
                # 组合框正文与下拉列表都留出左内边距，避免文字贴住边框；本身靠 SDK 自绘下箭头。
                'textpadding="6,2,6,2"', 'itemtextpadding="6,2,6,2"',
            ])
        elif item.kind == "listbox":
            attributes.extend([
                'bkcolor="#FFFFFFFF"', 'bordercolor="#FF9AA5B1"', 'bordersize="1"',
                'itemtextpadding="6,2,6,2"',
                # 禁用态文字不能沿用 duilib 默认的 #CCCCCC（白底上几乎不可见）。
                'itemdisabledtextcolor="#FF9AA5B1"',
            ])
        tag = "RichEdit" if item.kind == "edit" and item.properties.get("allow_multiline") else dui.class_name
        return [f'<{tag} {" ".join(attributes)}/>']

    @staticmethod
    def _xml_escape(value: str) -> str:
        return (
            value.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
            .replace("\r", "&#13;")
            .replace("\n", "&#10;")
        )

    # ------------------------------------------------------------------ 菜单（Win32 菜单栏）

    @staticmethod
    def _normalize_menu_items(value: object) -> list[dict[str, object]]:
        if not isinstance(value, list):
            return []
        result: list[dict[str, object]] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            if not title:
                continue
            result.append({
                "title": title,
                "children": DuiProjectGenerator._normalize_menu_items(item.get("children", [])),
            })
        return result

    def _menu_create_lines(self, menu_items: list[dict]) -> list[str]:
        lines = ["    m_mainMenu = ::CreateMenu();", "    HMENU submenu = nullptr;"]
        command_id = 40000

        def append_items(items: list[dict], parent: str) -> None:
            nonlocal command_id
            for item in items:
                children = item["children"]
                title = self._wide(str(item["title"]))
                if children:
                    lines.append("    submenu = ::CreatePopupMenu();")
                    append_items(children, "submenu")
                    lines.append(
                        f"    ::AppendMenuW({parent}, MF_POPUP, reinterpret_cast<UINT_PTR>(submenu), {title});"
                    )
                    continue
                lines.append(f"    ::AppendMenuW({parent}, MF_STRING, {command_id}, {title});")
                command_id += 1

        for item in menu_items:
            children = item["children"]
            title = self._wide(str(item["title"]))
            if children:
                lines.append("    submenu = ::CreatePopupMenu();")
                append_items(children, "submenu")
                lines.append(
                    f"    ::AppendMenuW(m_mainMenu, MF_POPUP, reinterpret_cast<UINT_PTR>(submenu), {title});"
                )
            else:
                lines.append(f"    ::AppendMenuW(m_mainMenu, MF_STRING, {command_id}, {title});")
                command_id += 1
        lines.extend(["    ::SetMenu(m_hWnd, m_mainMenu);", "    ::DrawMenuBar(m_hWnd);"])
        return lines

    # ------------------------------------------------------------------ 事件目标与子程序调用（与后端无关）

    def _event_targets(
        self,
        program: Program,
        components: list[WindowComponent],
    ) -> tuple[list[str], dict[str, EventCall]]:
        declarations: list[str] = []
        calls: dict[str, EventCall] = {}
        declared: set[str] = set()
        for index, component in enumerate(components, 1):
            for event_name, target_id in component.events.items():
                target_id = str(target_id).strip()
                if not target_id:
                    continue
                found = program.find_subroutine(target_id)
                if found is None:
                    continue
                assembly, subroutine = found
                if is_blank_name(subroutine.name):
                    continue
                declaration = self._subroutine_declaration(assembly, subroutine)
                if declaration not in declared:
                    declarations.append(declaration)
                    declared.add(declaration)
                handler = f"On_{self._token(component.id)}_{self._token(event_name)}"
                calls[handler] = (
                    component,
                    1000 + index,
                    handler,
                    event_name,
                    self._event_subroutine_invocation(
                        component,
                        event_name,
                        assembly,
                        subroutine,
                        "    ",
                        handler,
                    ),
                )
        return declarations, calls

    def _form_event_targets(
        self,
        program: Program,
        form: WindowForm,
    ) -> tuple[list[str], dict[str, str]]:
        """收集窗体事件：返回子程序声明与 key → C++ 调用表达式。"""
        declarations: list[str] = []
        calls: dict[str, str] = {}
        declared: set[str] = set()
        for event_key, target_id in form.events.items():
            target_id = str(target_id).strip()
            if not target_id or event_key not in FORM_EVENT_KEYS:
                continue
            found = program.find_subroutine(target_id)
            if found is None:
                continue
            assembly, subroutine = found
            if is_blank_name(subroutine.name):
                continue
            declaration = self._subroutine_declaration(assembly, subroutine)
            if declaration not in declared:
                declarations.append(declaration)
                declared.add(declaration)
            parameters = list(named_declarations(subroutine.parameters))
            arguments = None
            if event_key == "window_idle" and len(parameters) == 1 and parameters[0].type.name == "整数型":
                arguments = ["su_idle_ms"]
            if event_key == "window_tray" and len(parameters) == 1 and parameters[0].type.name == "整数型":
                arguments = ["su_tray_action"]
            call = self._subroutine_call(assembly, subroutine, arguments)
            metadata = form_event_definition(event_key)
            if subroutine.return_type.name == "逻辑型" and metadata is not None:
                if event_key in {"window_close_query", "window_close_request"}:
                    calls[event_key] = f"if (!{call}) return 0;"
                elif event_key == "window_idle":
                    calls[event_key] = f"m_idle_requested = {call};"
                else:
                    calls[event_key] = f"{call};"
            elif event_key == "window_idle":
                calls[event_key] = f"{call}; m_idle_requested = false;"
            else:
                calls[event_key] = f"{call};"
        return declarations, calls

    def _subroutine_declaration(self, assembly, subroutine: Subroutine) -> str:
        namespace = self.cpp_generator._assembly_symbol(assembly)
        name = self.cpp_generator._symbol(subroutine)
        parameters = ", ".join(self.cpp_generator._parameter_type(item) for item in named_declarations(subroutine.parameters))
        return f"namespace {namespace} {{ {self.cpp_generator._return_type(subroutine.return_type)} {name}({parameters}); }}"

    def _subroutine_call(self, assembly, subroutine: Subroutine, arguments: list[str] | None = None) -> str:
        namespace = self.cpp_generator._assembly_symbol(assembly)
        name = self.cpp_generator._symbol(subroutine)
        values = arguments if arguments is not None else [
            self.cpp_generator._default_value(item.type)
            for item in named_declarations(subroutine.parameters)
        ]
        return f"{namespace}::{name}({', '.join(values)})"

    def _subroutine_invocation(
        self,
        assembly,
        subroutine: Subroutine,
        indent: str,
        variable_prefix: str,
        argument_values: list[str | None] | None = None,
    ) -> list[str]:
        declarations: list[str] = []
        arguments: list[str] = []
        for index, parameter in enumerate(named_declarations(subroutine.parameters)):
            explicit_value = (
                argument_values[index]
                if argument_values is not None and index < len(argument_values)
                else None
            )
            if parameter.is_by_ref or parameter.is_array:
                argument = f"su_{self._token(variable_prefix)}_arg_{index}"
                base = self.cpp_generator._data_type(effective_value_type(parameter.type))
                storage_type = f"std::vector<{base}>" if parameter.is_array else base
                initializer = f"{{{explicit_value}}}" if explicit_value is not None and not parameter.is_array else "{}"
                declarations.append(f"{indent}{storage_type} {argument}{initializer};")
                arguments.append(argument)
            else:
                arguments.append(
                    explicit_value
                    if explicit_value is not None
                    else self.cpp_generator._default_value(parameter.type)
                )
        declarations.append(f"{indent}{self._subroutine_call(assembly, subroutine, arguments)};")
        return declarations

    def _event_subroutine_invocation(
        self,
        component: WindowComponent,
        event_name: str,
        assembly,
        subroutine: Subroutine,
        indent: str,
        variable_prefix: str,
    ) -> list[str]:
        del component
        expected = event_parameters(event_name)
        parameters = list(named_declarations(subroutine.parameters))
        argument_values: list[str | None] = [None] * len(parameters)
        prefix = f"su_{self._token(variable_prefix)}"
        reader = f"{prefix}_arguments"
        for index, parameter in enumerate(parameters):
            if index >= len(expected):
                break
            definition = expected[index]
            if (
                parameter.type.name == definition.type_name
                and parameter.is_by_ref == definition.is_by_ref
                and parameter.is_array == definition.is_array
            ):
                argument_values[index] = self._event_argument_expression(definition.type_name, reader, index)
        declarations = (
            [f"{indent}const sulang::dui::EventArguments {reader}(argumentsJson);"]
            if any(value is not None for value in argument_values) else []
        )
        invocation = self._subroutine_invocation(assembly, subroutine, indent, variable_prefix, argument_values)
        metadata = event_definition(event_name)
        if metadata is not None and metadata.return_type == "逻辑型" and subroutine.return_type.name == "逻辑型":
            invocation[-1] = f"{indent}return {invocation[-1].strip()}"
        declarations.extend(invocation)
        return declarations

    @staticmethod
    def _event_argument_expression(type_name: str, arguments: str, index: int) -> str | None:
        if type_name == "文本型":
            return f"{arguments}.string_value({index})"
        if type_name == "逻辑型":
            return f"{arguments}.boolean_value({index})"
        if type_name in {"小数型", "双精度小数型"}:
            return f"static_cast<{DuiProjectGenerator._event_cpp_type(type_name)}>({arguments}.number_value({index}))"
        if type_name in {"字节型", "短整数型", "整数型", "长整数型"}:
            return f"static_cast<{DuiProjectGenerator._event_cpp_type(type_name)}>({arguments}.integer_value({index}))"
        return None

    @staticmethod
    def _event_cpp_type(type_name: str) -> str:
        return {
            "字节型": "std::uint8_t",
            "短整数型": "std::int16_t",
            "整数型": "int",
            "长整数型": "long long",
            "小数型": "double",
            "双精度小数型": "long double",
        }[type_name]

    # ------------------------------------------------------------------ 组件辅助

    @staticmethod
    def _component_property_values(
        definition,
        component: WindowComponent,
        project_root: Path | None = None,
    ) -> list[tuple[str, object]]:
        properties = component_preview_properties(component.kind, component.properties)
        # 图片框的 image 在项目里存相对路径；生成时换成 EXE 内的资源引用
        # （res='SU_PIC_x' restype='SUIMAGE'，见 compiler.picture_assets）。
        # 文件缺失时交给运行态按 EXE 旁边的相对路径兜底。
        image_value = str(properties.get("image", "") or "").strip()
        image_expression = picture_resource_expression(image_value, project_root) if component.kind == "picture" else ""
        values: list[tuple[str, object]] = []
        font_interface = definition.property_interface("font")
        font_keys = (
            {key for _, key, _ in FONT_MEMBERS.values()}
            if font_interface is not None and font_interface.type_name == FONT_TYPE_NAME else set()
        )
        value: object
        for property_name in definition.properties:
            if property_name in COMPONENT_GEOMETRY_PROPERTIES or property_name in {"name", "disabled"}:
                continue
            if component.kind == "edit":
                # 多行标志已用于选取 XML 控件，旧布尔初值已折算为输入方式。
                if property_name in {"allow_multiline", "read_only", "password"}:
                    continue
                if properties["allow_multiline"] and property_name in {"spin_mode", "spin_minimum", "spin_maximum", "password_char"}:
                    continue
            if component.kind == "grid" and property_name == "data_source":
                continue
            interface = definition.property_interface(property_name)
            if interface is not None and interface.runtime_only:
                continue
            if property_name in font_keys:
                continue
            if property_name == "font" and font_keys:
                value = [
                    str(bool(properties[key])).lower() if field_type == "逻辑型" else str(properties[key])
                    for _, key, field_type in FONT_MEMBERS.values()
                ]
            elif property_name == "text":
                # 标签文字会画在背景图之上：图片框有图时必须清掉默认占位文字。
                value = "" if component.kind == "picture" and image_expression else component.text
            elif property_name in PICTURE_PROPERTIES.get(component.kind, ()):
                raw_image = properties.get(property_name, "")
                value = picture_resource_expression(raw_image, project_root) or raw_image
            elif property_name in properties:
                value = properties[property_name]
            else:
                continue
            if property_name in {"background_color", "text_color"} and str(value).strip().lower() in {
                "", "transparent", "none",
            }:
                # 易语言“默认底色”透出窗体背景，不能写成实际颜色。
                continue
            if (
                project_root is not None and component.kind in {"image_button", "animation"} and value
                and (property_name == "file_path" or property_name.endswith("image"))
            ):
                path = Path(str(value))
                if not path.is_absolute() and (project_root / path).is_file():
                    value = str((project_root / path).resolve())
            values.append((property_name, value))
        if definition.module_id == BUNDLED_COMPONENT_MODULE_ID:
            if "tab_stop" not in definition.properties:
                values.append(("tab_stop", False))
            if "disabled" in definition.properties:
                values.append(("enabled", bool(properties.get("enabled", True))))
        if component.kind in {"file_box", "directory_box"}:
            values = [
                (key, resolve_component_directory(value, project_root) if key in {"directory", "selected_path"} else value)
                for key, value in values
            ]
        if component.kind == "color_picker":
            values.sort(key=lambda item: item[0] == "color")
        elif component.kind in {"date_picker", "calendar"}:
            values.sort(key=lambda item: item[0] == "date")
        elif component.kind in {"combo", "listbox"}:
            # 禁用列表后其子项拒绝被选中，先恢复初值再禁用。
            values.sort(key=lambda item: {"multi_select": -1, "enabled": 1}.get(item[0], 0))
        elif component.kind in {"edit", "slider"}:
            # 设置内容后再恢复光标及选区，先定位起点再展开选区。
            selection_order = {"input_mode": 1, "selection_start": 2, "selection_length": 3}
            values.sort(key=lambda item: selection_order.get(item[0], 0))
        elif component.kind == "animation":
            # 先设置打开 AVI 时读取的样式，再提交文件和播放状态。
            playback_order = {"file_path": 1, "repeat_count": 2, "playing": 3}
            values.sort(key=lambda item: playback_order.get(item[0], 0))
        elif component.kind == "grid":
            values.sort(key=lambda item: item[0] == "current_index")
        return values

    @classmethod
    def _json_literal(cls, value: object) -> str:
        return cls._narrow(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    @classmethod
    def _component_property_argument(cls, key: str, value: object) -> str:
        if key != CURSOR_PROPERTY or not isinstance(value, str) or len(value) <= 8192:
            return f'"{cls._json_literal(value)}"'
        # 大尺寸光标可超过 MSVC 的字符串字面量长度限制。
        encoded = json.dumps(value, ensure_ascii=True)
        chunks = [f'"{cls._narrow(encoded[start:start + 8192])}"' for start in range(0, len(encoded), 8192)]
        return f'(std::string({chunks[0]})\n            + ' + "\n            + ".join(chunks[1:]) + ').c_str()'

    @staticmethod
    def _component_reference(program: Program, component: WindowComponent):
        definition = component_definition(component.kind)
        if definition is None or not definition.module_id:
            return None
        return next((
            item for item in program.module_references
            if item.enabled and item.module_id == definition.module_id
        ), None)

    def _is_dynamic_component(self, program: Program, component: WindowComponent) -> bool:
        reference = self._component_reference(program, component)
        return reference is not None and reference.module_component_mode == "dynamic"

    def _is_code_component(self, program: Program, component: WindowComponent) -> bool:
        definition = component_definition(component.kind)
        return (
            definition is not None
            and definition.dui is not None
            and definition.dui.create_mode == "code"
            and not self._is_dynamic_component(program, component)
        )

    @staticmethod
    def _xml_event_components(
        components: list[WindowComponent],
        abi_ids: set[str],
    ) -> set[str]:
        """需要挂接 SDK 事件通道的 XML 控件：由工厂创建且绑定了控件级事件。"""
        result: set[str] = set()
        for item in components:
            if item.id in abi_ids:
                continue
            definition = component_definition(item.kind)
            if definition is None or definition.dui is None:
                continue
            if definition.dui.class_name not in EVENT_SINK_CLASSES:
                continue
            for event_name in item.events:
                route = definition.dui.event(event_name)
                if route is not None and is_uievent_source(route.notify_type):
                    result.add(item.id)
                    break
        return result

    @staticmethod
    def _frame_class(program: Program) -> str:
        return f"SuFrame_{DuiProjectGenerator._token(program.forms[0].id)}"

    @staticmethod
    def _dynamic_runtime_support() -> list[str]:
        return [
            "struct SuDynamicComponent final {",
            "    HMODULE module = nullptr;",
            "    const SuDuiComponentApiV1* api = nullptr;",
            "    SuDuiComponentHandle instance = nullptr;",
            "};",
            "",
            "static SuDynamicComponent SuCreateDynamicComponent(",
            "    const wchar_t* runtimePath, const char* entryName, const char* componentKey,",
            "    CPaintManagerUI* manager) {",
            "    SuDynamicComponent result{};",
            "    result.module = ::LoadLibraryW(runtimePath);",
            "    if (result.module == nullptr) { return result; }",
            "    auto entry = reinterpret_cast<SuDuiGetComponentApiV1>(",
            "        ::GetProcAddress(result.module, entryName));",
            "    if (entry == nullptr) { ::FreeLibrary(result.module); return {}; }",
            "    result.api = entry();",
            "    if (result.api == nullptr || result.api->abi_version != SULANG_DUI_COMPONENT_ABI_VERSION) {",
            "        ::FreeLibrary(result.module);",
            "        return {};",
            "    }",
            "    result.instance = result.api->create(componentKey, manager);",
            "    if (result.instance == nullptr) { ::FreeLibrary(result.module); return {}; }",
            "    return result;",
            "}",
            "",
            "static void SuDestroyDynamicComponent(SuDynamicComponent& component) {",
            "    if (component.api != nullptr && component.instance != nullptr) {",
            "        component.api->destroy(component.instance);",
            "    }",
            "    if (component.module != nullptr) { ::FreeLibrary(component.module); }",
            "    component = {};",
            "}",
        ]

    @staticmethod
    def _form_style(properties: dict) -> str:
        """窗体使用系统非客户区，duilib 只负责客户区自绘。"""
        parts = ["WS_OVERLAPPED", "WS_CAPTION", "WS_SYSMENU", "WS_CLIPCHILDREN"]
        if properties.get("resizable", True):
            parts.extend(("WS_THICKFRAME", "WS_MAXIMIZEBOX"))
        elif properties.get("maximize_button", True):
            parts.append("WS_MAXIMIZEBOX")
        if properties.get("minimize_button", True):
            parts.append("WS_MINIMIZEBOX")
        if not properties.get("maximize_button", True) and "WS_MAXIMIZEBOX" in parts:
            parts.remove("WS_MAXIMIZEBOX")
        return " | ".join(parts)

    @staticmethod
    def _token(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", value)

    @staticmethod
    def _component_class_name(component: WindowComponent) -> str:
        definition = component_definition(component.kind)
        if definition is None or definition.dui is None or not definition.dui.class_name:
            raise ValueError(f"组件支持库未声明 DUI 控件类型：{component.kind}")
        return definition.dui.class_name

    def _control_name(self, component: WindowComponent) -> str:
        return f"su_{self._token(component.id)}"

    def _member_name(self, component: WindowComponent) -> str:
        return f"m_{self._token(component.id)}"

    @staticmethod
    def _narrow(value: str) -> str:
        return (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )

    @staticmethod
    def _wide(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n")
        return f'L"{escaped}"'


