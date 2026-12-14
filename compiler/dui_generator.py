from __future__ import annotations

import json
import re
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from compiler.picture_assets import (
    PICTURE_RESOURCE_TYPE,
    picture_resource_expression,
    picture_resource_files,
)
from model.ast import Program, Subroutine
from model.component_events import event_parameters, is_uievent_source
from model.data_types import effective_value_type
from model.declarations import is_blank_name, named_declarations
from model.form_events import FORM_EVENT_KEYS
from model.window_form import (
    WindowComponent,
    WindowForm,
    component_definition,
)

EventCall = tuple[WindowComponent, int, str, str, list[str]]

# 由 SDK ControlFactory 接管、可通过 DoEvent 转发鼠标/键盘/焦点事件的 duilib 控件。
# 这些控件在 XML 里由工厂包装成 ComponentControl，才具备 SDK 事件通道。
EVENT_SINK_CLASSES = frozenset({
    "Button", "CheckBox", "Option", "Combo", "List", "Label", "Edit", "RichEdit",
})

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
        if program.metadata.get("ui_framework") != "dui":
            raise ValueError("DUI 生成器只能处理 ui_framework=dui 的项目")
        if program.metadata.get("target_kind", "executable") != "executable":
            raise ValueError("DUI 窗体当前只支持可执行项目")
        if not program.forms:
            raise ValueError("DUI 项目至少需要一个窗体")
        if len(program.forms) > 1:
            raise ValueError("当前 DUI 生成器暂只支持一个主窗体")
        if len(self.cpp_generator._find_startups(program)) != 1:
            return self.cpp_generator.generate(
                program,
                project_root,
                generated_root,
                symbol_mode=symbol_mode,
            )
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
        components = sorted(form.components, key=lambda item: (item.z_order, item.id))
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
        # 按钮、复选框、单选框、组合框和列表框都可能由 SDK 的 ControlFactory 创建：按钮需要
        # 把鼠标/键盘事件转发到事件通道（有转发事件才需要）；复选框/单选框必须走工厂才能拿到
        # SDK 自绘的勾选框（duilib 原生实现没有图片资源时不画框）；组合框必须走工厂才能拿到
        # SDK 自绘的下拉箭头；列表框必须走工厂才能让「禁用」真正禁用条目（原生实现禁用后仍可
        # 点选、文字也不变灰）。这几类都与是否绑定事件无关。
        needs_factory = bool(sink_ids) or any(
            item.kind in {"checkbox", "radio", "combo", "listbox"} for item in components
        )
        handler_lines = [
            f"    void {handler}(const char* argumentsJson);"
            for _item, _control_id, handler, _event_name, _target in calls.values()
        ]
        handler_bodies = [
            "\n".join([
                f"void {form_class}::{handler}(const char* argumentsJson) {{",
                *target_call,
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
            "#include <cstring>",
            "#include <functional>",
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
            *self._render_notify(calls, form_class, dynamic_ids),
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
        """供导入的易语言“组件名.属性”语句调用的运行期桥。

        生成子程序是命名空间内的自由函数，没有窗口对象；桥按控件名查登记表。
        """
        return [
            "namespace sulang { namespace component_bridge {",
            "void set_text(const char* name, const char* text) {",
            "    DuiLib::CControlUI* control = sulang::dui::find_control(sulang::dui::utf8_to_wide(name));",
            "    if (control == nullptr) { return; }",
            "    const std::wstring value = sulang::dui::utf8_to_wide(text);",
            "    if (auto* edit = dynamic_cast<DuiLib::CEditUI*>(control)) {",
            "        edit->SetText(value.c_str());",
            "    } else {",
            "        control->SetAttribute(_T(\"text\"), value.c_str());",
            "    }",
            "    control->Invalidate();",
            "}",
            "inline void set_text(const char* name, const std::string& text) { set_text(name, text.c_str()); }",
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
        if "window_create" in calls:
            lines.append(f"        {calls['window_create']}")
        lines += [
            "        return 0;",
            "    }",
            "    if (uMsg == WM_CLOSE) {",
        ]
        if "window_close_query" in calls:
            lines.append(f"        {calls['window_close_query']}")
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
            lines.append("    if (uMsg == WM_COMMAND) { return 0; }")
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
        for item in components:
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
            lines.append(f"    control = m_pm.FindControl(_T(\"{name}\"));")
            lines.append("    if (control != nullptr) {")
            lines.append(
                f"        control->SetPos(RECT{{ {item.x}, {item.y}, "
                f"{item.x + item.width}, {item.y + item.height} }});"
            )
            if definition is not None:
                lines.extend(
                    f'        sulang::dui::set_property_json(*control, '
                    f'"{self._narrow(property_name)}", "{self._json_literal(value)}");'
                    for property_name, value in self._component_property_values(
                        definition, item, project_root
                    )
                )
            if item.id in sink_ids:
                lines.append(
                    "        sulang::dui::attach_event_sink(control, "
                    f"&{form_class}::OnComponentEvent, this);"
                )
            lines.append(
                f"        sulang::dui::register_control(control, "
                f"sulang::dui::utf8_to_wide(\"{self._narrow(item.name)}\"));"
            )
            lines.append("    }")
        if menu_items:
            lines.extend(self._menu_create_lines(menu_items))
        lines.append("}")
        return lines

    def _render_notify(
        self,
        calls: dict[str, EventCall],
        form_class: str,
        dynamic_ids: set[str],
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
            arguments = route.arguments if route is not None else "sender"
            if is_uievent_source(notify_type):
                # 这些事件没有 Notify，由控件 DoEvent → OnComponentEvent 转发。
                continue
            lines.extend([
                f"        if (sender == _T(\"{self._control_name(item)}\") && type == _T(\"{notify_type}\")) {{",
                f"            const std::string argumentsJson = sulang::dui::event_arguments_json(msg, \"{arguments}\");",
                f"            {handler}(argumentsJson.c_str());",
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

    def _render_window_xml(self, program: Program) -> str:
        form = program.forms[0]
        components = sorted(form.components, key=lambda item: (item.z_order, item.id))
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
        for item in components:
            lines.extend(self._xml_component(program, item))
        lines.extend(["  </Container>", "</Window>", ""])
        return "\n".join(lines)

    def _xml_component(self, program: Program, item: WindowComponent) -> list[str]:
        definition = component_definition(item.kind)
        dui = definition.dui if definition is not None else None
        if dui is None:
            raise ValueError(f"组件支持库未声明 DUI 控件类型：{item.kind}")
        if self._is_dynamic_component(program, item) or dui.create_mode == "code":
            # 动态/源码组件由支持库在 InitializeComponents 中创建并挂到客户区容器。
            return []
        attributes = [
            f'name="{self._control_name(item)}"',
            'float="true"',
            f'pos="{item.x},{item.y},{item.x + item.width},{item.y + item.height}"',
            f'text="{self._xml_escape(item.text)}"',
        ]
        if dui.style:
            attributes.append(dui.style)
        if item.kind == "button":
            attributes.extend([
                'bkcolor="#FFF5F5F5"',
                'hotbkcolor="#FFE3ECF7"',
                'pushedbkcolor="#FFCFE0F2"',
                'bordercolor="#FF9AA5B1"',
                'bordersize="1"',
                'round="3,3"',
            ])
        elif item.kind in {"edit", "multiline_edit"}:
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
        tag = dui.class_name
        return [f'    <{tag} {" ".join(attributes)}/>']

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
                        dynamic=self._is_dynamic_component(program, component),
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
            # 注入点是语句行，必须自带分号，否则 WM_CLOSE/WM_MOVE 等分支语法错误。
            calls[event_key] = f"{self._subroutine_call(assembly, subroutine)};"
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
        *,
        dynamic: bool = False,
    ) -> list[str]:
        del component, dynamic
        expected = event_parameters(event_name)
        argument_values: list[str | None] = [None] * len(named_declarations(subroutine.parameters))
        prefix = f"su_{self._token(variable_prefix)}"
        declarations = [
            f"{indent}const sulang::dui::EventArguments {prefix}_arguments(argumentsJson);"
        ]
        for index, parameter in enumerate(named_declarations(subroutine.parameters)):
            if index >= len(expected):
                break
            definition = expected[index]
            if (
                parameter.name != definition.name
                or parameter.type.name != definition.type_name
                or parameter.is_by_ref != definition.is_by_ref
                or parameter.is_array != definition.is_array
            ):
                continue
            argument_values[index] = self._event_argument_expression(
                definition.type_name,
                f"{prefix}_arguments",
                index,
            )
        declarations.extend(
            self._subroutine_invocation(assembly, subroutine, indent, variable_prefix, argument_values)
        )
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
        defaults = dict(definition.property_defaults)
        # 图片框的 image 在项目里存相对路径；生成时换成 EXE 内的资源引用
        # （res='SU_PIC_x' restype='SUIMAGE'，见 compiler.picture_assets）。
        # 文件缺失时交给运行态按 EXE 旁边的相对路径兜底。
        image_value = ""
        if component.kind == "picture":
            image_value = str(component.properties.get("image", "") or "").strip()
        image_expression = picture_resource_expression(image_value, project_root)
        image_property = image_expression or image_value
        values: list[tuple[str, object]] = []
        for property_name in definition.properties:
            if property_name == "text":
                # 标签文字会画在背景图之上：图片框有图时必须清掉默认占位文字。
                value = "" if image_value else component.text
            elif property_name == "image":
                value = image_property
            elif property_name in component.properties:
                value = component.properties[property_name]
            elif property_name in defaults:
                value = defaults[property_name]
            else:
                continue
            if property_name in {"background_color", "text_color"} and str(value).strip().lower() in {
                "", "transparent", "none",
            }:
                # 易语言“默认底色”透出窗体背景，不能写成实际颜色。
                continue
            values.append((property_name, value))
        return values

    @classmethod
    def _json_literal(cls, value: object) -> str:
        return cls._narrow(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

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


