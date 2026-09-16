from __future__ import annotations

import re
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from model.ast import Program, Subroutine
from model.window_form import WindowComponent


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
        control_id = 1000
        for form in program.forms:
            for component in sorted(form.components, key=lambda item: (item.z_order, item.id)):
                control_id += 1
                lines.append(f"#define IDC_{MfcProjectGenerator._token(component.id).upper()} {control_id}")
        return "\n".join(lines) + "\n"

    @staticmethod
    def _render_resource_script(_program: Program) -> str:
        return """// 由 SuLang IDE 生成的 MFC 资源入口。
#include "resource.h"
#include <windows.h>

#if defined(APSTUDIO_INVOKED)
1 TEXTINCLUDE DISCARDABLE BEGIN
    "resource.h\\0"
END
#endif
"""

    def _render_application(self, program: Program) -> str:
        form = program.forms[0]
        components = sorted(form.components, key=lambda item: (item.z_order, item.id))
        declarations, calls = self._event_targets(program, components)
        startup = self.cpp_generator._find_startup(program)
        startup_declaration = ""
        startup_call: list[str] = []
        if startup is not None:
            startup_declaration = self._subroutine_declaration(*startup)
            startup_call = self._subroutine_invocation(startup[0], startup[1], "    ", "startup")
        form_class = f"SuFrame_{self._token(form.id)}"
        member_lines = [f"    {self._member_type(item)} {self._member_name(item)};" for item in components]
        handler_lines = [f"    afx_msg void {handler}();" for handler in calls]
        message_lines = [
            f"    {self._message_macro(item, control_id, handler, form_class)}"
            for item, control_id, handler, _target in calls.values()
        ]
        create_lines = [self._create_component(item, 1000 + index) for index, item in enumerate(components, 1)]
        handler_bodies = [
            "\n".join([
                f"void {form_class}::{handler}() {{",
                *target_call,
                "}",
            ]).replace("\n\n", "\n")
            for handler, (_item, _control_id, _handler, target_call) in calls.items()
        ]
        shared_header = (
            [f'#include "{self.cpp_generator._shared_header_name}"']
            if self.cpp_generator._shared_header_name else []
        )
        return "\n".join([
            "// 由 SuLang IDE 生成；请在窗体设计器中修改组件。",
            "#include <afxwin.h>",
            "#include <afxcmn.h>",
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <functional>",
            "#include <string>",
            "#include <vector>",
            *shared_header,
            "",
            startup_declaration,
            *declarations,
            "",
            f"class {form_class} final : public CFrameWnd {{",
            "public:",
            f"    {form_class}();",
            "",
            "protected:",
            "    afx_msg int OnCreate(LPCREATESTRUCT createStruct);",
            *handler_lines,
            "    DECLARE_MESSAGE_MAP()",
            "",
            "private:",
            *member_lines,
            "};",
            "",
            f"BEGIN_MESSAGE_MAP({form_class}, CFrameWnd)",
            "    ON_WM_CREATE()",
            *message_lines,
            "END_MESSAGE_MAP()",
            "",
            f"{form_class}::{form_class}() {{",
            f"    Create(nullptr, {self._wide(form.title)}, WS_OVERLAPPEDWINDOW, CRect(0, 0, {form.width}, {form.height}));",
            "}",
            "",
            f"int {form_class}::OnCreate(LPCREATESTRUCT createStruct) {{",
            "    if (CFrameWnd::OnCreate(createStruct) == -1) {",
            "        return -1;",
            "    }",
            *create_lines,
            "    return 0;",
            "}",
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

    def _event_targets(
        self,
        program: Program,
        components: list[WindowComponent],
    ) -> tuple[list[str], dict[str, tuple[WindowComponent, int, str, list[str]]]]:
        declarations: list[str] = []
        calls: dict[str, tuple[WindowComponent, int, str, list[str]]] = {}
        declared: set[str] = set()
        for index, component in enumerate(components, 1):
            target_id = self._primary_event_target(component)
            if not target_id:
                continue
            found = program.find_subroutine(target_id)
            if found is None:
                continue
            assembly, subroutine = found
            declaration = self._subroutine_declaration(assembly, subroutine)
            if declaration not in declared:
                declarations.append(declaration)
                declared.add(declaration)
            handler = f"On_{self._token(component.id)}"
            calls[handler] = (
                component,
                1000 + index,
                handler,
                self._subroutine_invocation(assembly, subroutine, "    ", handler),
            )
        return declarations, calls

    @staticmethod
    def _primary_event_target(component: WindowComponent) -> str:
        for event in ("click", "selection_changed", "text_changed"):
            target = component.events.get(event, "").strip()
            if target:
                return target
        return ""

    def _subroutine_declaration(self, assembly, subroutine: Subroutine) -> str:
        namespace = self.cpp_generator._assembly_symbol(assembly)
        name = self.cpp_generator._symbol(subroutine)
        parameters = ", ".join(self.cpp_generator._parameter_type(item) for item in subroutine.parameters)
        return f"namespace {namespace} {{ {self.cpp_generator._data_type(subroutine.return_type)} {name}({parameters}); }}"

    def _subroutine_call(self, assembly, subroutine: Subroutine, arguments: list[str] | None = None) -> str:
        namespace = self.cpp_generator._assembly_symbol(assembly)
        name = self.cpp_generator._symbol(subroutine)
        values = arguments or [self.cpp_generator._default_value(item.type) for item in subroutine.parameters]
        return f"{namespace}::{name}({', '.join(values)})"

    def _subroutine_invocation(
        self,
        assembly,
        subroutine: Subroutine,
        indent: str,
        variable_prefix: str,
    ) -> list[str]:
        declarations: list[str] = []
        arguments: list[str] = []
        for index, parameter in enumerate(subroutine.parameters):
            if parameter.is_by_ref or parameter.is_array:
                argument = f"su_{self._token(variable_prefix)}_arg_{index}"
                base = self.cpp_generator._data_type(parameter.type)
                storage_type = f"std::vector<{base}>" if parameter.is_array else base
                declarations.append(f"{indent}{storage_type} {argument}{{}};")
                arguments.append(argument)
            else:
                arguments.append(self.cpp_generator._default_value(parameter.type))
        declarations.append(f"{indent}{self._subroutine_call(assembly, subroutine, arguments)};")
        return declarations

    def _create_component(self, component: WindowComponent, control_id: int) -> str:
        member = self._member_name(component)
        rectangle = f"CRect({component.x}, {component.y}, {component.x + component.width}, {component.y + component.height})"
        style = self._style(component.kind)
        if component.kind in {"label", "picture", "button", "checkbox", "radio"}:
            return f"    {member}.Create({self._wide(component.text)}, {style}, {rectangle}, this, {control_id});"
        return f"    {member}.Create({style}, {rectangle}, this, {control_id});"

    @staticmethod
    def _member_type(component: WindowComponent) -> str:
        return {
            "label": "CStatic",
            "picture": "CStatic",
            "button": "CButton",
            "checkbox": "CButton",
            "radio": "CButton",
            "edit": "CEdit",
            "multiline_edit": "CEdit",
            "combo": "CComboBox",
            "listbox": "CListBox",
        }[component.kind]

    @staticmethod
    def _style(kind: str) -> str:
        return {
            "label": "WS_CHILD | WS_VISIBLE | SS_LEFT",
            "picture": "WS_CHILD | WS_VISIBLE | WS_BORDER | SS_CENTER",
            "button": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_PUSHBUTTON",
            "checkbox": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_AUTOCHECKBOX",
            "radio": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_AUTORADIOBUTTON",
            "edit": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | ES_AUTOHSCROLL",
            "multiline_edit": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | WS_VSCROLL | ES_MULTILINE | ES_AUTOVSCROLL",
            "combo": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | CBS_DROPDOWNLIST | WS_VSCROLL",
            "listbox": "WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_BORDER | LBS_NOTIFY | WS_VSCROLL",
        }[kind]

    @staticmethod
    def _message_macro(component: WindowComponent, control_id: int, handler: str, form_class: str) -> str:
        if component.kind in {"button", "checkbox", "radio"}:
            return f"ON_BN_CLICKED({control_id}, &{form_class}::{handler})"
        if component.kind == "combo":
            return f"ON_CBN_SELCHANGE({control_id}, &{form_class}::{handler})"
        if component.kind == "listbox":
            return f"ON_LBN_SELCHANGE({control_id}, &{form_class}::{handler})"
        return f"ON_EN_CHANGE({control_id}, &{form_class}::{handler})"

    @staticmethod
    def _token(value: str) -> str:
        return re.sub(r"[^A-Za-z0-9_]", "_", value)

    def _member_name(self, component: WindowComponent) -> str:
        return f"m_{self._token(component.id)}"

    @staticmethod
    def _wide(value: str) -> str:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n")
        return f'L"{escaped}"'
