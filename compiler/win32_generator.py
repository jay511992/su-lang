"""将单窗体项目转换为使用系统控件的 LLVM-MinGW 工程。"""

from dataclasses import replace
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from compiler.environment import ide_application_root
from compiler.picture_assets import picture_resource_files, picture_resource_name
from model import project_metadata
from model.ast import Program
from model.component_events import event_definition
from model.form_events import form_event_definition
from model.window_form import NONVISUAL_COMPONENT_KINDS, component_definition, isolated_component_definitions
from modules.loader import ModuleRegistry
from modules.manifest import ModuleManifest

MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" processorArchitecture="*" name="SuLang.Native" type="win32"/>
  <dependency><dependentAssembly>
    <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0"
                      processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
  </dependentAssembly></dependency>
</assembly>
"""
LIB = ide_application_root() / "lib"
CONTROLS = "sulang-win32-controls"
BASIC = {"button", "edit", "label", "checkbox", "radiobutton", "listbox", "combobox"}
FACTORIES = BASIC | {
    "progress", "slider", "hscrollbar", "vscrollbar", "spin", "tabs", "tree", "listview",
    "date_picker", "calendar", "picture", "hyperlink", "rich_edit",
}


def _registry() -> ModuleRegistry:
    registry = ModuleRegistry(ui_framework="win32")
    for name in ("win32_sdk", "win32_controls"):
        registry.register(ModuleManifest.load(LIB / name / f"{name}.sulib"))
    return registry


def native_program(program: Program) -> Program:
    """直编与导出使用同一组内置源码，不把机器相关路径写回项目。"""
    registry = _registry()
    references = []
    for ref in program.module_references:
        if ref.module_id in registry.modules:
            manifest = registry.modules[ref.module_id]
            if not ref.enabled or ref.module_version != manifest.version:
                raise ValueError(f"{manifest.name} 已禁用或版本不匹配")
            continue
        if ref.enabled and ref.module_component_mode:
            raise ValueError(f"原生窗口暂不支持组件库 {ref.name}")
        references.append(ref)
    # 清单转换默认分配随机 ID，隐式依赖必须稳定，才能复用增量构建结果。
    for ref in registry.modules[CONTROLS].to_reference_tree(registry):
        ref.id = f"builtin_{ref.module_id}"
        references.append(ref)
    return replace(program, module_references=references)


class Win32ProjectGenerator:
    def __init__(self, cpp_generator: CppGenerator | None = None) -> None:
        self.cpp = cpp_generator or CppGenerator()

    def generate(self, program, project_root=None, generated_root=None, *, symbol_mode="readable") -> CppProject:
        if project_metadata.ui_framework(program.metadata) != "win32":
            raise ValueError("原生生成器需要 Win32 窗口项目")
        if project_metadata.target_kind(program.metadata) != "executable":
            raise ValueError("原生窗口仅支持可执行项目")
        with isolated_component_definitions():
            registry = _registry()
            registry.load_components()
            if registry.diagnostics:
                return CppProject(program.name, diagnostics=registry.diagnostics)
            try:
                program = native_program(program)
                project = self.cpp.generate(program, project_root, generated_root, symbol_mode=symbol_mode)
                if project.diagnostics:
                    return project
                source = self._application(program, project_root)
                images = "".join(f'{name} SUIMAGE "{relative}"\n'
                                 for _, relative, name in picture_resource_files(program, project_root))
            except (TypeError, ValueError, OverflowError) as error:
                return CppProject(program.name, diagnostics=[str(error)])
            project.files.append(GeneratedCppFile("SuWin32Application.cpp", source))
            project.files.extend([
                GeneratedCppFile("SuWin32Manifest.xml", MANIFEST),
                GeneratedCppFile("SuWin32Resources.rc", '1 24 "SuWin32Manifest.xml"\n' + images),
            ])
            project.cmake = self.cpp._render_cmake(
                program, project.files, Path(project_root) if project_root else None,
                Path(generated_root) if generated_root else None,
            )
            return project

    def _application(self, program: Program, project_root=None) -> str:
        if len(program.forms) != 1:
            raise ValueError("Win32 项目当前仅支持一个主窗体")
        form = program.forms[0]
        if len(form.components) > 64536:
            raise ValueError("原生窗口控件 ID 已耗尽")
        quote = self.cpp._cpp_string
        declarations = set()
        factories = set()
        creation = []
        bindings = []
        by_id = {item.id: item for item in form.components}

        def handler(target, location, event=None):
            found = program.find_subroutine(target)
            if not found:
                raise ValueError(f"{location} 的事件子程序不存在")
            owner, routine = found
            form_event = form_event_definition(event)
            spec = form_event.event if form_event else event_definition(event)
            parameters = spec.parameters if spec else ()
            result = spec.return_type if spec else "无返回值"
            if (owner.is_class or len(routine.parameters) != len(parameters) or routine.return_type.name != result
                    or any(p.type.name != expected.type_name or p.is_by_ref or p.is_array
                           for p, expected in zip(routine.parameters, parameters, strict=True))):
                raise ValueError(f"{location} 的事件子程序参数或返回类型与声明不匹配")
            namespace = self.cpp._assembly_symbol(owner)
            declarations.add(f"namespace {namespace} {{ {self.cpp._render_subroutine_declaration(routine)} }}")
            args = ", ".join(("first", "second")[:len(parameters)])
            call = f"{namespace}::{self.cpp._symbol(routine)}({args});"
            return call if result == "无返回值" else "return " + call

        for item in sorted(form.components, key=lambda control: control.z_order):
            location = f"{form.name}.{item.name}"
            definition = component_definition(item.kind)
            if not definition or not definition.win32 or item.library_id != definition.module_id:
                raise ValueError(f"{location} 缺少有效的基础组件支持库声明：{item.kind}")
            factory = definition.win32.factory_key
            parent = by_id.get(item.parent_id)
            if item.parent_id and (not parent or parent.kind != "tabs" or parent.parent_id
                                   or factory in NONVISUAL_COMPONENT_KINDS):
                raise ValueError(f"{location} 只支持单层选择夹")
            if factory not in FACTORIES | NONVISUAL_COMPONENT_KINDS:
                raise ValueError(f"{location} 不支持该工厂或父容器")
            factories.add(factory)
            calls = []
            for event, target in item.events.items():
                if not target:
                    continue
                if event not in definition.events:
                    raise ValueError(f"{location} 暂不支持事件 {event}")
                calls.append(f"if (event == {quote(event)}) {handler(target, location, event)}")
            sink = "{}"
            if calls:
                sink = ("[](ComponentHandle, const std::string& event, int first, int second) -> int { "
                        + " ".join(calls) + ' return event == "tab_changing" ? 1 : 0; }')
            bounds = f"{{{item.x}, {item.y}, {item.x + item.width}, {item.y + item.height}}}"
            visible = "true" if item.properties.get("visible", True) else "false"
            disabled = "true" if item.properties.get("disabled", False) else "false"
            props = item.properties
            if factory in NONVISUAL_COMPONENT_KINDS:
                interval = int(props.get("interval", 1000))
                if not 0 <= interval <= 2147483647:
                    raise ValueError(f"{location} 的时钟周期无效")
                file = quote(str(props.get("file_name", "")))
                creation.append(f"    if (!add_service({quote(factory)}, {quote(item.name)}, "
                                f"{interval}, {file}, {sink})) return 4;")
                if factory == "common_dialog":
                    for key in ("title", "filter", "initial_directory", "default_extension"):
                        value = quote(str(props.get(key, "")))
                        creation.append(f"    dialog_field({quote(item.name)}, {quote(key)}) = {value};")
                continue
            if parent:
                page = int(props.get("tab_page", 0))
                bindings.append(f"    bind_named_page({quote(item.name)}, {quote(parent.name)}, {page}, {visible});")
            if props.get("password") and props.get("multiline"):
                raise ValueError(f"{location} 系统密码框不支持多行")
            style = [str(bool(props.get(key))).lower() for key in ("multiline", "password", "number_only", "button_type")]
            align = int(props.get("alignment", 0))
            limit = int(props.get("max_length", 0))
            index = int(props.get("current_index", -1))
            choices = props.get("items", [])
            if (align not in (0, 1, 2) or not 0 <= limit <= 2147483647 or not isinstance(choices, list)
                    or not -1 <= index < len(choices) or not all(isinstance(value, str) for value in choices)):
                raise ValueError(f"{location} 的对齐、长度或列表属性无效")
            style.append(str(align))
            style.append(str(bool(props.get("multi_select"))).lower())
            if factory == "listbox" and props.get("multi_select"):
                index = -1
            style_value = "{" + ", ".join(style) + "}"
            strings = "{" + ", ".join(map(quote, choices)) + "}"
            checked = str(bool(props.get("checked"))).lower()
            readonly = str(bool(props.get("read_only"))).lower()
            font = quote(str(props.get("font_family", "Microsoft YaHei")))
            size = int(props.get("font_size", 9))
            if not 1 <= size <= 1638:
                raise ValueError(f"{location} 字号超出范围")
            bold = str(bool(props.get("font_bold"))).lower()
            italic = str(bool(props.get("font_italic"))).lower()
            low, high, value = (int(props.get(key, default)) for key, default in
                                (("minimum", 0), ("maximum", 100), ("value", 0)))
            if not -2147483648 <= low <= high <= 2147483647 or not -2147483648 <= value <= 2147483647:
                raise ValueError(f"{location} 数值范围无效")
            data = str(props.get("date", ""))
            if factory == "picture" and props.get("image"):
                data = picture_resource_name(props["image"], project_root)
            tag, url, image = (quote(str(props.get(key, ""))) for key in ("tag", "url", "image"))
            pointer = quote(str(props.get("mouse_pointer", "")))
            order = max(0, min(2147483647, int(props.get("tab_order", 0))))
            stop = str(bool(props.get("tab_stop", False))).lower()
            if props.get("focused"):
                bindings.append(f"    SetFocus(named_window({quote(item.name)}));")
            creation.extend([
                "    {",
                (f"        HWND child = add_control({quote(factory)}, {quote(item.name)}, {quote(item.text)}, "
                f"{bounds}, {visible}, {disabled}, {style_value}, {sink});"),
                "        if (!child) return 3;",
                f"        configure_control(child, {quote(factory)}, {checked}, {readonly}, {limit}, {strings}, {index});",
                (f"        configure_properties(child, {quote(factory)}, {tag}, {url}, {image}, "
                 f"{order}, {stop}, {font}, {size}, {bold}, {italic}, {pointer});"),
                f"        configure_extended(child, {low}, {high}, {value}, {quote(data)});",
                "    }",
            ])
        window_calls = []
        for event, target in form.events.items():
            if not target:
                continue
            if not form_event_definition(event):
                raise ValueError(f"{form.name} 暂不支持窗体事件 {event}")
            window_calls.append(f"if (event == {quote(event)}) {handler(target, form.name, event)}")
        setup = []
        if window_calls:
            idle = str(bool(form.events.get("window_idle"))).lower()
            setup = [
                "    bind_window_events([](ComponentHandle, const std::string& event, int first, int second) -> int {",
                *(f"        {call}" for call in window_calls),
                '        return event == "window_close_query" || event == "window_close_request";',
                f"    }}, {idle});",
            ]
        return "\n".join([
            "#include <su_win32_window.h>",
            "using namespace su::win32;",
            *sorted(declarations),
            "namespace su::win32 {",
            *(f"void register_win32_{key}_factory();" for key in sorted(factories & BASIC)),
            "void register_win32_common_factories();",
            "}",
            "int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR, int show) {",
            "    Win32Application app;",
            "    if (app.initialize(instance) != ErrorCode::kOk) return 1;",
            *(f"    register_win32_{key}_factory();" for key in sorted(factories & BASIC)),
            "    register_win32_common_factories();",
            "    app.events().begin_suppress_events();",
            f"    HWND window = create_main_window({quote(form.name)}, {quote(form.title)}, {form.width}, {form.height});",
            "    if (!window) return 2;",
            *creation,
            *bindings,
            "    app.events().end_suppress_events();",
            *setup,
            "    ShowWindow(window, show);",
            "    return app.run();",
            "}", "",
        ])
