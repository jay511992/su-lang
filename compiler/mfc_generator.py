from __future__ import annotations

import json
import re
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from model.ast import Program, Subroutine
from model.component_events import event_parameters
from model.data_types import effective_value_type
from model.declarations import is_blank_name, named_declarations
from model.window_form import WindowComponent, component_definition

EventCall = tuple[WindowComponent, int, str, str, list[str]]


class MfcProjectGenerator:
    """把稳定窗体模型和 SuLang AST 转换为不依赖 Qt 的 MFC C++ 工程。"""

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
        if program.metadata.get("ui_framework") != "mfc":
            raise ValueError("MFC 生成器只能处理 ui_framework=mfc 的项目")
        if program.metadata.get("target_kind", "executable") != "executable":
            raise ValueError("MFC 窗体当前只支持可执行项目")
        if not program.forms:
            raise ValueError("MFC 项目至少需要一个窗体")
        if len(program.forms) > 1:
            raise ValueError("当前 MFC 生成器暂只支持一个主窗体")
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
        project.files.append(GeneratedCppFile("SuMfcApplication.cpp", self._render_application(program)))
        project.files.append(GeneratedCppFile("resource.h", self._render_resource_header(program)))
        project.files.append(GeneratedCppFile("SuMfcApplication.rc", self._render_resource_script(program)))
        root = Path(project_root).resolve() if project_root is not None else None
        output = Path(generated_root).resolve() if generated_root is not None else None
        project.cmake = self.cpp_generator._render_cmake(program, project.files, root, output)
        return project

    @staticmethod
    def _render_resource_header(program: Program) -> str:
        lines = [
            "#pragma once",
            "",
            "#define IDR_MAINFRAME 128",
        ]
        next_resource_id = 2000
        for resource in named_declarations(program.resources):
            if resource.resource_id and not resource.resource_id.isdecimal():
                lines.append(f"#define {resource.resource_id} {next_resource_id}")
                next_resource_id += 1
        control_id = 1000
        for form in program.forms:
            for component in sorted(form.components, key=lambda item: (item.z_order, item.id)):
                control_id += 1
                lines.append(f"#define IDC_{MfcProjectGenerator._token(component.id).upper()} {control_id}")
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_resource_script(program: Program) -> str:
        lines = ["// 由 SuLang IDE 生成的 MFC 资源入口。", '#include "resource.h"', "#include <windows.h>", ""]
        for resource in named_declarations(program.resources):
            resource_path = resource.path.replace("\\", "/")
            identifier = resource.resource_id
            kind = resource.kind
            directive = {
                "icon": "ICON",
                "bitmap": "BITMAP",
                "cursor": "CURSOR",
                "rcdata": "RCDATA",
            }.get(kind)
            if directive and resource_path and identifier:
                lines.append(f'{identifier} {directive} "{resource_path}"')
        lines.extend(["", "#if defined(APSTUDIO_INVOKED)", '1 TEXTINCLUDE DISCARDABLE BEGIN', '    "resource.h\\0"', "END", "#endif", ""])
        return "\n".join(lines)

    def _render_application(self, program: Program) -> str:
        form = program.forms[0]
        components = sorted(form.components, key=lambda item: (item.z_order, item.id))
        menu_items = self._normalize_menu_items(form.properties.get("menu_items", []))
        declarations, calls = self._event_targets(program, components)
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
        member_lines = [
            f"    {'SuDynamicComponent' if item.id in dynamic_ids else self._member_type(item)} "
            f"{self._member_name(item)};"
            for item in components
        ]
        handler_lines = [
            f"    void {handler}(const char* argumentsJson);"
            for _item, _control_id, handler, _event_name, _target in calls.values()
        ]
        create_lines = [
            line
            for index, item in enumerate(components, 1)
            for line in self._create_component(program, item, 1000 + index)
        ]
        handler_bodies = []
        for handler, (item, _control_id, _handler, event_name, target_call) in calls.items():
            handler_bodies.append("\n".join([
                f"void {form_class}::{handler}(const char* argumentsJson) {{",
                *target_call,
                "}",
            ]).replace("\n\n", "\n"))
        shared_header = (
            [f'#include "{self.cpp_generator._shared_header_name}"']
            if self.cpp_generator._shared_header_name else []
        )
        component_headers = sorted({
            definition.mfc.header
            for item in components
            if (definition := component_definition(item.kind)) is not None
            and definition.mfc is not None
            and definition.mfc.header
            and item.id not in dynamic_ids
        })
        dynamic_support = self._dynamic_runtime_support()
        component_routes = self._component_event_routes(
            calls,
            form_class,
            dynamic_ids,
            has_components=bool(components),
        )
        return "\n".join([
            "// 由 SuLang IDE 生成；请在窗体设计器中修改组件。",
            "#include <afxwin.h>",
            "#include <afxcmn.h>",
            "#include <atlconv.h>",
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <cstring>",
            "#include <functional>",
            "#include <string>",
            "#include <vector>",
            *( ["#include <mfc_component_sdk.h>"] if components else [] ),
            *[f'#include "{header}"' for header in component_headers],
            *shared_header,
            "",
            startup_declaration,
            *declarations,
            "",
            *(dynamic_support if dynamic_ids else []),
            *( [""] if dynamic_ids else [] ),
            f"class {form_class} final : public CFrameWnd {{",
            "public:",
            f"    {form_class}();",
            *( [f"    ~{form_class}() override;"] if dynamic_ids else [] ),
            "",
            "protected:",
            "    afx_msg int OnCreate(LPCREATESTRUCT createStruct);",
            *(
                [
                    "    static void SULANG_MFC_CALL OnComponentEvent(",
                    "        SuMfcComponentHandle instance, const char* eventKey,",
                    "        const char* argumentsJson, void* userData);",
                ]
                if components else []
            ),
            *handler_lines,
            "    DECLARE_MESSAGE_MAP()",
            "",
            "private:",
            *( ["    CMenu suMainMenu;", *self._menu_member_lines(menu_items)] if menu_items else [] ),
            *member_lines,
            "};",
            "",
            f"BEGIN_MESSAGE_MAP({form_class}, CFrameWnd)",
            "    ON_WM_CREATE()",
            "END_MESSAGE_MAP()",
            "",
            f"{form_class}::{form_class}() {{",
            f"    Create(nullptr, {self._wide(form.title)}, {self._form_style(form.properties)}, CRect(0, 0, {form.width}, {form.height}));",
            *self._menu_create_lines(menu_items),
            *( ["    CenterWindow();"] if form.properties.get("start_centered", True) else [] ),
            "}",
            *(
                [
                    "",
                    f"{form_class}::~{form_class}() {{",
                    *[
                        f"    SuDestroyDynamicComponent({self._member_name(item)});"
                        for item in components if item.id in dynamic_ids
                    ],
                    "}",
                ]
                if dynamic_ids else []
            ),
            "",
            f"int {form_class}::OnCreate(LPCREATESTRUCT createStruct) {{",
            "    if (CFrameWnd::OnCreate(createStruct) == -1) {",
            "        return -1;",
            "    }",
            *create_lines,
            "    return 0;",
            "}",
            *component_routes,
            "",
            *handler_bodies,
            "",
            "class SuApplication final : public CWinApp {",
            "public:",
            "    BOOL InitInstance() override {",
            "        CWinApp::InitInstance();",
            f"        auto* frame = new {form_class}();",
            "        m_pMainWnd = frame;",
            "        frame->ShowWindow(SW_SHOW);",
            "        frame->UpdateWindow();",
            *startup_call,
            "        return TRUE;",
            "    }",
            "};",
            "",
            "SuApplication suApplication;",
            "",
        ]).replace("\n\n\n", "\n\n")

    @staticmethod
    def _normalize_menu_items(value: object) -> list[dict[str, object]]:
        """清理窗体菜单树，忽略无标题和无效子节点。"""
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
                "children": MfcProjectGenerator._normalize_menu_items(item.get("children", [])),
            })
        return result

    def _menu_member_lines(self, menu_items: list[dict[str, object]]) -> list[str]:
        """为包含子项的菜单节点生成稳定的 CMenu 成员。"""
        lines: list[str] = []

        def visit(items: list[dict[str, object]], path: tuple[int, ...]) -> None:
            for index, item in enumerate(items):
                child_path = (*path, index)
                children = item.get("children", [])
                if not isinstance(children, list) or not children:
                    continue
                token = "_".join(map(str, child_path))
                lines.append(f"    CMenu suMenu_{token};")
                visit(children, child_path)

        visit(menu_items, ())
        return lines

    def _menu_create_lines(self, menu_items: list[dict[str, object]]) -> list[str]:
        """生成运行时 MFC 菜单，叶子项使用稳定命令 ID。"""
        if not menu_items:
            return []
        lines = ["    suMainMenu.CreateMenu();"]
        command_id = 40000

        def append_items(
            items: list[dict[str, object]],
            parent: str,
            path: tuple[int, ...],
        ) -> None:
            nonlocal command_id
            for index, item in enumerate(items):
                child_path = (*path, index)
                children = item.get("children", [])
                title = self._wide(str(item.get("title", "")))
                if isinstance(children, list) and children:
                    token = "_".join(map(str, child_path))
                    member = f"suMenu_{token}"
                    lines.append(f"    {member}.CreatePopupMenu();")
                    append_items(children, member, child_path)
                    lines.append(
                        f"    {parent}.AppendMenuW(MF_POPUP, "
                        f"reinterpret_cast<UINT_PTR>({member}.GetSafeHmenu()), {title});"
                    )
                    lines.append(f"    {member}.Detach();")
                    continue
                lines.append(f"    {parent}.AppendMenuW(MF_STRING, {command_id}, {title});")
                command_id += 1

        append_items(menu_items, "suMainMenu", ())
        lines.extend((
            "    SetMenu(&suMainMenu);",
            "    suMainMenu.Detach();",
            "    DrawMenuBar();",
        ))
        return lines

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
                base = self.cpp_generator._data_type(
                    effective_value_type(parameter.type)
                )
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
        """按支持库声明的参数顺序读取 JSON，不解释具体组件事件。"""
        del component, dynamic
        expected = event_parameters(event_name)
        argument_values: list[str | None] = [None] * len(named_declarations(subroutine.parameters))
        prefix = f"su_{self._token(variable_prefix)}"
        declarations = [
            f"{indent}const sulang::mfc::EventArguments {prefix}_arguments(argumentsJson);"
        ]

        for index, parameter in enumerate(named_declarations(subroutine.parameters)):
            if index >= len(expected):
                break
            definition = expected[index]
            # 仅按清单声明匹配参数，兼容用户绑定的其他子程序签名。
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
            self._subroutine_invocation(
                assembly,
                subroutine,
                indent,
                variable_prefix,
                argument_values,
            )
        )
        return declarations

    @staticmethod
    def _event_argument_expression(type_name: str, arguments: str, index: int) -> str | None:
        """把清单中的 SuLang 基础类型映射到 SDK JSON 参数读取器。"""
        if type_name == "文本型":
            return f"{arguments}.string_value({index})"
        if type_name == "逻辑型":
            return f"{arguments}.boolean_value({index})"
        if type_name in {"小数型", "双精度小数型"}:
            return f"static_cast<{MfcProjectGenerator._event_cpp_type(type_name)}>({arguments}.number_value({index}))"
        if type_name in {"字节型", "短整数型", "整数型", "长整数型"}:
            return f"static_cast<{MfcProjectGenerator._event_cpp_type(type_name)}>({arguments}.integer_value({index}))"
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

    def _create_component(self, program: Program, component: WindowComponent, control_id: int) -> list[str]:
        member = self._member_name(component)
        rectangle = f"CRect({component.x}, {component.y}, {component.x + component.width}, {component.y + component.height})"
        style = self._style(component.kind, component.properties)
        definition = component_definition(component.kind)
        if definition is not None and self._is_dynamic_component(program, component):
            reference = self._component_reference(program, component)
            runtime_path = reference.module_component_runtime if reference is not None else ""
            entry = reference.module_component_entry if reference is not None else "SuMfcGetComponentApi"
            lines = [
                (
                    f'    {member} = SuCreateDynamicComponent({self._wide(runtime_path)}, '
                    f'"{self._narrow(entry)}", "{self._narrow(definition.key)}", '
                    f"this->GetSafeHwnd(), {control_id});"
                ),
                f"    if ({member}.instance == nullptr) {{ return -1; }}",
                (
                    f"    {member}.api->set_bounds({member}.instance, {component.x}, {component.y}, "
                    f"{component.width}, {component.height});"
                ),
            ]
            lines.extend(
                f'    {member}.api->set_property({member}.instance, '
                f'"{self._narrow(property_name)}", "{self._json_literal(value)}");'
                for property_name, value in self._component_property_values(
                    definition,
                    component,
                )
            )
            lines.append(
                f"    {member}.api->set_event_sink({member}.instance, "
                f"&{self._frame_class(program)}::OnComponentEvent, this);"
            )
            return lines
        mfc = definition.mfc if definition is not None else None
        if mfc is not None and mfc.create_mode in {"plain", "resource"}:
            lines = [f"    {member}.Create({style}, {rectangle}, this, {control_id});"]
        elif component.kind not in {"edit", "multiline_edit", "combo", "listbox"} and not (mfc is not None and mfc.create_mode == "plain"):
            lines = [f"    {member}.Create({self._wide(component.text)}, {style}, {rectangle}, this, {control_id});"]
        else:
            lines = [f"    {member}.Create({style}, {rectangle}, this, {control_id});"]
        if definition is not None:
            lines.extend(
                f'    {member}.set_property_json('
                f'"{self._narrow(property_name)}", "{self._json_literal(value)}");'
                for property_name, value in self._component_property_values(
                    definition,
                    component,
                )
            )
        lines.append(
            f"    {member}.set_event_sink(&{self._frame_class(program)}::OnComponentEvent, this);"
        )
        return lines

    @staticmethod
    def _component_property_values(definition, component: WindowComponent) -> list[tuple[str, object]]:
        """只输出支持库清单声明的属性，拒绝由生成器推断组件业务。"""
        defaults = dict(definition.property_defaults)
        values: list[tuple[str, object]] = []
        for property_name in definition.properties:
            if property_name == "text":
                value = component.text
            elif property_name in component.properties:
                value = component.properties[property_name]
            elif property_name in defaults:
                value = defaults[property_name]
            else:
                continue
            values.append((property_name, value))
        return values

    @classmethod
    def _json_literal(cls, value: object) -> str:
        return cls._narrow(
            json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        )

    def _member_type(self, component: WindowComponent) -> str:
        definition = component_definition(component.kind)
        if definition is not None and definition.mfc is not None:
            return definition.mfc.class_name
        raise ValueError(f"组件支持库未声明 MFC 类型：{component.kind}")

    def _style(self, kind: str, properties: dict | None = None) -> str:
        del properties
        definition = component_definition(kind)
        if definition is not None and definition.mfc is not None and definition.mfc.style:
            return definition.mfc.style
        raise ValueError(f"组件支持库未声明 MFC 创建样式：{kind}")

    @staticmethod
    def _form_style(properties: dict) -> str:
        """把窗体基础属性转换为 MFC 窗口样式。"""
        parts = ["WS_OVERLAPPED", "WS_CAPTION", "WS_SYSMENU"]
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

    @staticmethod
    def _frame_class(program: Program) -> str:
        return f"SuFrame_{MfcProjectGenerator._token(program.forms[0].id)}"

    @staticmethod
    def _dynamic_runtime_support() -> list[str]:
        """生成动态组件 C ABI 的最小宿主，组件对象始终由支持库自行管理。"""
        return [
            "struct SuDynamicComponent final {",
            "    HMODULE module = nullptr;",
            "    const SuMfcComponentApiV1* api = nullptr;",
            "    SuMfcComponentHandle instance = nullptr;",
            "};",
            "",
            "static SuDynamicComponent SuCreateDynamicComponent(",
            "    const wchar_t* runtimePath, const char* entryName, const char* componentKey,",
            "    HWND parent, int controlId) {",
            "    SuDynamicComponent result{};",
            "    result.module = ::LoadLibraryW(runtimePath);",
            "    if (result.module == nullptr) { return result; }",
            "    auto entry = reinterpret_cast<SuMfcGetComponentApiV1>(",
            "        ::GetProcAddress(result.module, entryName));",
            "    if (entry == nullptr) { ::FreeLibrary(result.module); return {}; }",
            "    result.api = entry();",
            "    if (result.api == nullptr || result.api->abi_version != SULANG_MFC_COMPONENT_ABI_VERSION) {",
            "        ::FreeLibrary(result.module);",
            "        return {};",
            "    }",
            "    result.instance = result.api->create(componentKey, parent, controlId);",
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
    def _component_event_routes(
        calls: dict[str, EventCall],
        form_class: str,
        dynamic_ids: set[str],
        *,
        has_components: bool,
    ) -> list[str]:
        if not has_components:
            return []
        lines = [
            "",
            f"void SULANG_MFC_CALL {form_class}::OnComponentEvent(",
            "    SuMfcComponentHandle instance, const char* eventKey,",
            "    const char* argumentsJson, void* userData) {",
            f"    auto* self = static_cast<{form_class}*>(userData);",
            "    if (self == nullptr || eventKey == nullptr) { return; }",
        ]
        for item, _control_id, handler, event_name, _target in calls.values():
            member = f"self->{MfcProjectGenerator._member_name_static(item)}"
            instance_expression = (
                f"{member}.instance"
                if item.id in dynamic_ids
                else f"static_cast<SuMfcComponentHandle>(&{member})"
            )
            lines.extend([
                (
                    f"    if (instance == {instance_expression} && std::strcmp(eventKey, "
                    f'"{MfcProjectGenerator._narrow(event_name)}") == 0) {{'
                ),
                f"        self->{handler}(argumentsJson);",
                "        return;",
                "    }",
            ])
        lines.extend(["}", ""])
        return lines

    @staticmethod
    def _token(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", value)

    def _member_name(self, component: WindowComponent) -> str:
        return f"m_{self._token(component.id)}"

    @staticmethod
    def _member_name_static(component: WindowComponent) -> str:
        return f"m_{MfcProjectGenerator._token(component.id)}"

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
