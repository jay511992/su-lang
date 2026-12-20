"""逐项检查内置组件的源码映射、Windows 属性和方法适配、事件分发。"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QWidget

from compiler.build_manager import BuildManager
from compiler.dui_generator import DuiProjectGenerator
from model.ast import DataType, Parameter, Statement, Subroutine, Variable
from model.build_configuration import BuildConfiguration
from model.component_events import event_definition, is_uievent_source
from model.project_templates import create_project
from model.window_form import component_definitions
from modules.loader import ModuleLoader
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.form_designer import create_component_preview
from ui.form_property_editor import FormPropertyEditor

ROOT = Path(__file__).resolve().parents[1]
# 使用一套固定场景验收返回值。交互命令用受控系统环境单独执行。
METHOD_CASES = {
    "append_text": (["追加", "文本"], "null"),
    "item_count": ([], "2"),
    "item_value": ([0], "0"),
    "set_item_value": ([0, 7], "true"),
    "item_text": ([0], '"甲"'),
    "set_item_text": ([0, "新甲"], "true"),
    "add_item": (["丙", 9], "2"),
    "insert_item": ([0, "乙"], "0"),
    "delete_item": ([0], "true"),
    "select_item_text": (["甲"], "0"),
    "top_index": ([], "0"),
    "set_top_index": ([0], "true"),
    "selected_count": ([], "0"),
    "selected_indices": ([], "[]"),
    "is_item_selected": ([0], "false"),
    "set_item_selected": ([0, True], "true"),
    "caret_index": ([], "0"),
    "set_caret_index": ([0], "true"),
    "is_item_checked": ([0], "false"),
    "set_item_checked": ([0, True], "true"),
    "is_item_allowed": ([0], "true"),
    "set_item_allowed": ([0, False], "true"),
    "set_caret": ([1, 2], "null"),
    "select_cells": ([1, 1, 2, 2], "null"),
    "caret_row": ([], "1"),
    "caret_column": ([], "1"),
    "selected_rows": ([], "2"),
    "selected_columns": ([], "2"),
    "copy_cells": ([1, 1, 2, 2], "null"),
    "paste_cells": ([1, 1], "null"),
    "tab_count": ([], "2"),
    "tab_name": ([1], '"甲"'),
    "set_tab_name": ([1, "新甲"], "true"),
}
INTERACTIVE_METHODS = {"open", "print", "print_preview", "copy_all", "copy_cells", "paste_at_caret", "paste_cells"}
UI_EVENT_TYPES = {
    "buttondown": "BUTTONDOWN", "buttonup": "BUTTONUP", "dblclick": "DBLCLICK",
    "rbuttondown": "RBUTTONDOWN", "contextmenu": "CONTEXTMENU", "mousemove": "MOUSEMOVE",
    "setfocus": "SETFOCUS", "killfocus": "KILLFOCUS", "keydown": "KEYDOWN", "keyup": "KEYUP",
}


def test_all_dui_components_open_in_designer(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "组件属性面板检查")
    form = program.forms[0]
    panel = FormPropertyEditor()
    host = QWidget()
    qtbot.addWidget(panel)
    qtbot.addWidget(host)
    for definition in component_definitions():
        component = form.create_component(definition.key, 0, 0)
        component.properties["remark"] = "组件备注"
        form.components.append(component)
        preview = create_component_preview(component, host)
        assert isinstance(preview, QWidget), definition.key
        panel.show_node(program, "form_component", component.id)
        assert panel._active_event_names == list(definition.events)
        assert panel._component_remark_edit.text() == "组件备注"
        visible_labels = {
            label.text() for key, (label, _) in panel._dynamic_rows.items()
            if not panel.property_table.isRowHidden(panel._row_indices[key])
        }
        for prop in definition.property_interfaces:
            if prop.key in {"font", "font_angle", "font_bold", "font_italic", "font_underline",
                            "font_strike_out", "read_only", "password"}:
                continue
            if prop.runtime_only:
                continue
            assert prop.display_name in visible_labels, (definition.key, prop.key, prop.display_name)


def _matrix_program():
    registry = ModuleLoader().discover([ROOT / "lib"])
    assert not registry.diagnostics
    document = ProjectDocument(create_project("window", "组件接口运行检查"))
    form_id = document.program.forms[0].id
    startup_id, _, _ = FormEditor(document, form_id).create_event_handler(form_id, "window_create")
    program = document.program
    form = program.forms[0]
    assembly = program.assemblies[0]
    routine = Subroutine(name="检查组件源码")
    assembly.subroutines.append(routine)
    for position, definition in enumerate(component_definitions()):
        component = form.create_component(definition.key, position % 5 * 192, position // 5 * 92)
        component.name = f"控件{position}"
        form.components.append(component)
        for prop in definition.property_interfaces:
            if prop.key == "allow_multiline":
                # 多行方式由窗体初值决定，源码可以读取。
                continue
            if prop.type_name in {"文本数组", "文本型数组"}:
                field = f"项目{position}"
                routine.variables.append(Variable(name=field, type=DataType("文本型"), is_array=True))
                routine.statements.append(Statement(text=f"{field} = {component.name}.{prop.display_name}"))
                value = field
            else:
                value = f"{component.name}.{prop.display_name}"
            routine.statements.append(Statement(text=f"{component.name}.{prop.display_name} = {value}"))
        for method in definition.method_interfaces:
            values = METHOD_CASES.get(method.key, ([], "null"))[0]
            assert values or all(p.is_optional for p in method.parameters), (definition.key, method.key)
            arguments = ", ".join(
                ("真" if value else "假") if isinstance(value, bool) else json.dumps(value, ensure_ascii=False)
                for value in values
            )
            routine.statements.append(Statement(text=f"{component.name}.{method.display_name} ({arguments})"))
        for key in definition.events:
            event = event_definition(key)
            assert event is not None
            handler = Subroutine(
                name=f"_{component.name}_{key}",
                return_type=DataType(event.return_type),
                parameters=[Parameter(name=p.name, type=DataType(p.type_name),
                                      is_array=p.is_array, is_by_ref=p.is_by_ref) for p in event.parameters],
                statements=[Statement(text="返回 (假)")] if event.return_type == "逻辑型" else [],
            )
            assembly.subroutines.append(handler)
            component.events[key] = handler.id
    multiline = form.create_component("edit", 20, 540)
    multiline.name = "多行样例"
    multiline.text = "甲\n乙"
    multiline.properties.update(allow_multiline=True, scrollbars=3, selection_start=0, selection_length=1)
    # 从易源码的正常入口验证属性与方法跨过生成桥接，而不只检查 C++ SDK。
    startup = document.get_subroutine(startup_id)
    names = {component.kind: component.name for component in form.components}
    form.components.append(multiline)
    startup.variables.append(Variable(name="测试项目", type=DataType("文本型"), is_array=True))
    startup.statements = [
        Statement(text=text) for text in (
            f'{names["checkbox"]}.选中 = 真',
            f'{names["button"]}.文字颜色 = "#265697"',
            f'{names["picture"]}.提示文本 = {names["button"]}.文字颜色',
            f'{names["edit"]}.只读 = 真',
            f'{names["label"]}.可视 = {multiline.name}.是否允许多行',
            f'{names["combo"]}.清空 ()',
            f'{names["combo"]}.加入项目 ("测试", 7)',
            f'测试项目 = {names["combo"]}.选项',
            f'{names["listbox"]}.项目 = 测试项目',
        )
    ]
    return program


def _literal(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _property_sample(prop, defaults):
    if prop.key == "name":
        return "运行名称"
    if prop.key == "visible":
        return True
    if prop.key == "disabled":
        return False
    if prop.key in {"remark", "tag"}:
        return "中文\u263a"
    if prop.key in {"left", "top"}:
        return 48
    if prop.key in {"width", "height"}:
        return 88
    if prop.key == "font":
        return ["0", "false", "false", "false", "false", "9", "Microsoft YaHei UI"]
    if prop.key == "mouse_pointer":
        return "BAAAAA=="
    if prop.type_name in {"文本数组", "文本型数组"}:
        return ["甲", "乙"]
    if prop.type_name == "日期时间型":
        return {"minimum_date": "2020-01-01", "maximum_date": "2030-01-01"}.get(prop.key, "2024-06-15")
    if prop.key == "alignment":
        return 2 if prop.type_name == "整数型" else "right"
    if prop.key == "selected_text":
        return "选择内容"
    return defaults.get(prop.key, 0)


def _runtime_checks(program):
    *components, multiline = program.forms[0].components
    names = {component.kind: component.name for component in components}
    lines = [
        f'        control = sulang::dui::find_control(L"{names["checkbox"]}");',
        '        const auto* check = dynamic_cast<COptionUI*>(control);',
        '        probe(check && check->IsSelected(), "source.checkbox.checked");',
        f'        control = sulang::dui::find_control(L"{names["picture"]}");',
        '        probe(control && control->GetText() == L"#FF265697", "source.button.color");',
        f'        control = sulang::dui::find_control(L"{names["label"]}");',
        '        probe(control && control->IsVisible(), "source.edit.allow_multiline");',
        f'        control = sulang::dui::find_control(L"{names["edit"]}");',
        '        probe(dynamic_cast<DuiLib::CEditUI*>(control) != nullptr, "edit.single_line");',
        '        auto* options = dynamic_cast<sulang::dui::ExtendedControl*>(control);',
        '        bool flag = true;',
        '        probe(options && options->extended_bool("allow_multiline", flag) && !flag, "edit.single.read");',
        '        probe(options && options->extended_bool("read_only", flag) && flag, "source.edit.read_only");',
        f'        control = sulang::dui::find_control(L"{multiline.name}");',
        '        if (auto* rich = dynamic_cast<DuiLib::CRichEditUI*>(control); probe(rich != nullptr, "edit.multiple_lines")) {',
        '            integer("edit.multiple_lines", "scrollbars", 3);',
        '            probe((rich->GetWinStyle() & (ES_MULTILINE | WS_HSCROLL | WS_VSCROLL))',
        '                      == (ES_MULTILINE | WS_HSCROLL | WS_VSCROLL), "edit.multiple_lines.style");',
        '            probe(rich->GetSelText() == L"甲", "edit.multiple_lines.selection");',
        '            probe(std::wstring(rich->GetText().GetData()).find(L"乙") != std::wstring::npos, "edit.multiple_lines.content");',
        '        }',
        f'        control = sulang::dui::find_control(L"{names["listbox"]}");',
        '        std::vector<std::wstring> items;',
        (
            '        probe(control && sulang::dui::get_component_strings(*control, items)'
            ' && items == std::vector<std::wstring>{L"测试"}, "source.list.items");'
        ),
    ]
    for component, definition in zip(components, component_definitions(), strict=True):
        setup = {
            "combo": {"items": ["甲", "乙"]}, "listbox": {"items": ["甲", "乙"]},
            "checked_list": {"items": ["甲", "乙"]}, "tabs": {"items": ["甲", "乙"]},
            "grid": {"columns": "甲|乙", "rows": "一|二\n三|四"},
        }.get(component.kind, {})
        lines.extend([
            f'        control = sulang::dui::find_control(L"{component.name}");',
            f"        if (probe(control != nullptr, \"{component.kind}.create\")) {{",
        ])
        defaults = dict(DuiProjectGenerator._component_property_values(definition, component))
        defaults.update(definition.property_defaults)
        defaults.update(text=component.text)
        for prop in definition.property_interfaces:
            if prop.key == "allow_multiline":
                continue
            value = json.dumps(_property_sample(prop, defaults), ensure_ascii=False)
            lines.append(f'            property("{component.kind}", "{prop.key}", {_literal(value)});')
            if prop.key in {"left", "top", "width", "height", "tab_order"}:
                lines.append(f'            integer("{component.kind}", "{prop.key}", {value});')
        for key, value in setup.items():
            lines.append(f'            property("{component.kind}", "{key}", {_literal(json.dumps(value, ensure_ascii=False))});')
        if component.kind == "listbox":
            lines.append('            property("listbox", "multi_select", "true");')
        if component.kind in {"combo", "listbox"}:
            lines.append(f'            property("{component.kind}", "disabled", "false");')
        if component.kind == "grid":
            lines.append('            method("grid", "select_cells", "[1,1,2,2]", "null");')
        for method in definition.method_interfaces:
            if method.key in INTERACTIVE_METHODS:
                continue
            if method.key == "hide":
                lines.append(f'            method("{component.kind}", "hide", "[]", "null");')
                lines.append(f'            probe(!control->IsVisible(), "{component.kind}.hide.state");')
                lines.append(f'            method("{component.kind}", "show", "[]", "null");')
                lines.append(f'            probe(control->IsVisible(), "{component.kind}.show.state");')
                continue
            args, result = METHOD_CASES.get(method.key, ([], "null"))
            # 清空与修改条目要从确定的初始内容开始。
            if method.key in {"item_count", "item_value", "set_item_value", "item_text", "set_item_text", "add_item",
                              "insert_item", "delete_item", "select_item_text", "top_index", "set_top_index",
                              "selected_count", "selected_indices", "is_item_selected", "set_item_selected",
                              "caret_index", "set_caret_index",
                              "is_item_checked", "set_item_checked", "is_item_allowed", "set_item_allowed"}:
                lines.append(f'            property("{component.kind}", "items", "[\\"甲\\",\\"乙\\"]");')
                lines.append(f'            property("{component.kind}", "current_index", "-1");')
            expected = "-1" if component.kind == "listbox" and method.key == "select_item_text" else result
            if component.kind == "grid" and method.key in {"caret_column", "selected_rows", "selected_columns"}:
                expected = {"caret_column": "1", "selected_rows": "2", "selected_columns": "2"}[method.key]
            lines.append(f'            method("{component.kind}", "{method.key}", '
                         f'{_literal(json.dumps(args, ensure_ascii=False))}, {_literal(expected)});')
        if component.kind in {"checkbox", "radio"}:
            lines.append(f'            probe(dynamic_cast<COptionUI*>(control)->IsSelected(), "{component.kind}.toggle.state");')
        assert definition.dui is not None
        for key, route in definition.dui.events:
            tag = f"{component.id}_{key}"
            arguments = {"none": "[]", "integer": "[17]", "rectangle": "[2,3,4,5]"}[route.arguments]
            lines.append("            captured_event.clear();")
            if is_uievent_source(route.notify_type):
                lines.append(f"            dispatch(DuiLib::UIEVENT_{UI_EVENT_TYPES[route.notify_type]});")
            else:
                event = event_definition(key)
                assert event is not None
                if event.return_type == "逻辑型":
                    lines.extend([
                        "            allowed = true;",
                        f'            notify(L"{route.notify_type}", 0, reinterpret_cast<LPARAM>(&allowed));',
                        f'            probe(!allowed, "{component.kind}.{key}.return");',
                    ])
                else:
                    param = "reinterpret_cast<LPARAM>(&rect)" if route.arguments == "rectangle" else "0"
                    lines.append(f'            notify(L"{route.notify_type}", 17, {param});')
            lines.append(f'            probe(captured_event == "{tag}" && captured_args == {_literal(arguments)}, '
                         f'"{component.kind}.{key}.event", captured_args);')
        lines.append("        }")
    return "\n".join(lines)


def _edit_native_checks(component):
    tag = f"{component.id}_"
    return f"""
        if (auto* edit = dynamic_cast<DuiLib::CEditUI*>(sulang::dui::find_control(L"{component.name}"))) {{
            edit->SetVisible(true);
            sulang::dui::set_property_json(*edit, "spin_mode", "0");
            ::UpdateWindow(m_hWnd);
            const RECT pos = edit->GetPos();
            m_pm.SetFocus(nullptr);
            m_pm.SetFocus(edit);
            auto native = edit->GetNativeEditHWND();
            if (probe(native != nullptr, "edit.native_window")) {{
                event_counts.clear();
                TEventUI down{{}};
                down.Type = DuiLib::UIEVENT_BUTTONDOWN;
                down.pSender = edit;
                down.ptMouse = {{pos.left + 12, pos.top + 8}};
                edit->Event(down);
                probe(event_counts["{tag}mouse_left_down"] == 1, "edit.native_press_once",
                      std::to_string(event_counts["{tag}mouse_left_down"]));
                const std::pair<UINT, const char*> messages[] = {{
                    {{WM_KEYDOWN, "key_down"}}, {{WM_KEYUP, "key_up"}},
                    {{WM_MOUSEMOVE, "mouse_move"}}, {{WM_RBUTTONUP, "mouse_right_up"}},
                }};
                for (const auto& [message, event] : messages) {{
                    captured_event.clear();
                    // 禁用默认菜单触发，键盘测试使用不改变内容的按键。
                    ::SendMessageW(native, message, message == WM_KEYDOWN || message == WM_KEYUP ? VK_F8 : 0,
                                   message == WM_RBUTTONUP ? MAKELPARAM(-1, -1) : MAKELPARAM(5, 6));
                    probe(captured_event == std::string("{tag}") + event && captured_args == "[]",
                          std::string("edit.native_") + event, captured_event);
                }}
            }}
        }}
"""


def _grid_native_checks(component):
    return rf"""
        control = sulang::dui::find_control(L"{component.name}");
        property("grid", "columns", "\"甲|乙\"");
        property("grid", "rows", "\"一|二\\n三|四\"");
        property("grid", "visible", "true");
        property("grid", "disabled", "false");
        property("grid", "scale", "100");
        property("grid", "show_ruler", "true");
        property("grid", "disable_resize_row", "false");
        property("grid", "width", "240");
        property("grid", "height", "140");
        method("grid", "set_caret", "[1,1]", "null");
        m_pm.SetFocus(nullptr);
        m_pm.SetFocus(control);
        const auto grid = ::GetFocus();
        if (probe(grid && ::IsChild(m_hWnd, grid), "grid.native_window")) {{
            ::SendMessageW(grid, WM_KEYDOWN, VK_F2, 0);
            const auto native_editor = ::FindWindowExW(grid, nullptr, L"EDIT", nullptr);
            if (probe(native_editor != nullptr, "grid.native_editor")) {{
                captured_event.clear();
                ::SendMessageW(native_editor, WM_KEYDOWN, VK_F8, 0);
                probe(captured_event == "{component.id}_key_down", "grid.native_editor_key");
                ::SetWindowTextW(native_editor, L"已更新");
                captured_event.clear();
                ::SendMessageW(native_editor, WM_KEYDOWN, VK_RETURN, 0);
                probe(captured_event == "{component.id}_grid_content_changed" && captured_args == "[1,1,1,1]",
                      "grid.native_content", captured_event + " " + captured_args);
            }}
            const auto resize_event = "{component.id}_grid_row_height_changed";
            const auto before = event_counts[resize_event];
            ::SendMessageW(grid, WM_LBUTTONDOWN, MK_LBUTTON, MAKELPARAM(2, 44));
            ::SendMessageW(grid, WM_MOUSEMOVE, MK_LBUTTON, MAKELPARAM(2, 51));
            ::SendMessageW(grid, WM_LBUTTONUP, 0, MAKELPARAM(2, 51));
            probe(event_counts[resize_event] == before + 1,
                  "grid.native_resize_row");
        }}
"""


def _interactive_checks(program):
    names = {component.kind: component.name for component in program.forms[0].components}
    return r"""
        // 文件对话框可改变工作目录，必须在打开前固定本次测试的输出位置。
        wchar_t pdf_path[MAX_PATH]{};
        const DWORD path_length = ::GetFullPathNameW(L"component-matrix.pdf", MAX_PATH, pdf_path, nullptr);
        if (!path_length || path_length >= MAX_PATH) ::ExitProcess(4);
        control = sulang::dui::find_control(L"@hyperlink@");
        property("hyperlink", "url", "\"\"");
        char ignored[128]{};
        probe(sulang::dui::call_method_json(*control, "open", "[]", ignored, sizeof(ignored))
                  == sulang::dui::kInvalidValue, "hyperlink.open.reject_empty");
        control = sulang::dui::find_control(L"@common_dialog@");
        property("common_dialog", "filter", "\"文本文件|*.txt\"");
        run_modal("common_dialog", "open", "false");
        control = sulang::dui::find_control(L"@color_picker@");
        run_modal("color_picker", "open", "null");
        control = sulang::dui::find_control(L"@grid@");
        property("grid", "columns", "\"甲|乙\"");
        property("grid", "rows", "\"一|二\\n三|四\"");
        run_modal("grid", "print_preview", "null");

        // 使用本进程临时 PDF 输出文件验证打印作业。
        class PrintSource final : public DuiLib::CControlUI, public sulang::dui::GridDataSource {
        public:
            sulang::dui::GridData data{{L"甲", L"乙"}, {{L"一", L"二"}}};
            std::wstring path;
            // 探测和实际作业使用同一设备上下文，所有权交给表格打印流程。
            HDC printer = ::CreateDCW(L"WINSPOOL", L"Microsoft Print to PDF", nullptr, nullptr);
            sulang::dui::GridData& grid_data() override { return data; }
            HDC create_grid_printer_dc() override {
                if (!printer) ::ExitProcess(3);
                const auto dc = printer;
                printer = nullptr;
                return dc;
            }
            const wchar_t* grid_print_output() const override { return path.c_str(); }
        } source;
        source.path = pdf_path;
        if (source.printer) {
            std::fprintf(report, "running grid.print\n");
            // 表格只接受同一窗口管理器的数据源，否则打印会回退到系统默认设备。
            source.SetManager(control->GetManager(), nullptr, false);
            sulang::dui::register_control(&source, L"print_test");
            property("grid", "data_source", "\"print_test\"");
            const auto print_start = ::GetTickCount64();
            std::fprintf(report, "enter grid.print method\n");
            method("grid", "print", "[false,\"接口矩阵\"]", "\"\"");
            probe(source.printer == nullptr, "grid.print.custom_device");
            std::fprintf(report, "finished grid.print in %llu ms\n", ::GetTickCount64() - print_start);
            property("grid", "data_source", "\"\"");
            sulang::dui::unregister_control(&source);
            source.SetManager(nullptr, nullptr, false);
        } else {
            std::fprintf(report, "skip grid.print: Microsoft Print to PDF unavailable\n");
        }
        std::fprintf(report, "running grid clipboard checks\n");
        property("grid", "rows", "\"一|二\\n三|四\"");
        method("grid", "copy_all", "[]", "null");
        probe(su_test_clipboard_text() == L"一\t二\r\n三\t四", "grid.copy_all.tsv");
        method("grid", "copy_cells", "[2,1,1,2]", "null");
        probe(su_test_clipboard_text() == L"三\t四", "grid.copy_cells.tsv");
        property("grid", "auto_extend", "true");
        method("grid", "clear", "[]", "null");
        method("grid", "paste_cells", "[1,1]", "null");
        auto* table = dynamic_cast<sulang::dui::GridDataSource*>(control);
        probe(table && table->grid_data().rows == std::vector<std::vector<std::wstring>>{{L"三", L"四"}},
              "grid.paste_cells.tsv");
        method("grid", "set_caret", "[1,1]", "null");
        property("grid", "rows", "\"零|零\"");
        method("grid", "paste_at_caret", "[]", "null");
        probe(table && table->grid_data().rows == std::vector<std::vector<std::wstring>>{{L"三", L"四"}},
              "grid.paste_at_caret.tsv");
""".replace("@hyperlink@", names["hyperlink"]).replace("@common_dialog@", names["common_dialog"]).replace(
        "@color_picker@", names["color_picker"]
    ).replace("@grid@", names["grid"])


def _instrument_application(monkeypatch, checks):
    application = DuiProjectGenerator._render_application
    render = DuiProjectGenerator._render_handle_message
    main = DuiProjectGenerator._render_main
    invoke = DuiProjectGenerator._event_subroutine_invocation

    def render_application(self, *args, **kwargs):
        # 仅在测试编译单元隔离剪贴板和默认打印机，打印必须使用显式指定的 PDF 设备。
        clipboard = r"""
#include <string>
static HGLOBAL su_test_clipboard = nullptr;
static BOOL su_test_open_clipboard(HWND) { return TRUE; }
static BOOL su_test_close_clipboard() { return TRUE; }
static BOOL su_test_empty_clipboard() {
    if (su_test_clipboard) ::GlobalFree(su_test_clipboard);
    su_test_clipboard = nullptr;
    return TRUE;
}
static HANDLE su_test_set_clipboard(UINT format, HANDLE data) {
    if (format != CF_UNICODETEXT) return nullptr;
    su_test_clipboard = data;
    return data;
}
static HANDLE su_test_get_clipboard(UINT format) {
    return format == CF_UNICODETEXT ? su_test_clipboard : nullptr;
}
static std::wstring su_test_clipboard_text() {
    if (!su_test_clipboard) return {};
    auto* address = static_cast<const wchar_t*>(::GlobalLock(su_test_clipboard));
    std::wstring text = address ? address : L"";
    if (address) ::GlobalUnlock(su_test_clipboard);
    return text;
}
#define OpenClipboard su_test_open_clipboard
#define CloseClipboard su_test_close_clipboard
#define EmptyClipboard su_test_empty_clipboard
#define GetClipboardData su_test_get_clipboard
#define SetClipboardData su_test_set_clipboard
#define PrintDlgW(...) su_test_no_default_printer()
static BOOL su_test_no_default_printer() { return FALSE; }
#include <dui_component_sdk.h>
#undef PrintDlgW
#undef OpenClipboard
#undef CloseClipboard
#undef EmptyClipboard
#undef GetClipboardData
#undef SetClipboardData
"""
        source = application(self, *args, **kwargs)
        return source.replace("#include <dui_component_sdk.h>", clipboard, 1)

    def render_handler(self, *args, **kwargs):
        lines = render(self, *args, **kwargs)
        helpers = """
#include <atomic>
#include <thread>
static std::string captured_event;
static std::string captured_args;
static std::unordered_map<std::string, int> event_counts;
static BOOL CALLBACK find_test_modal(HWND window, LPARAM) {
    wchar_t type[64]{};
    ::GetClassNameW(window, type, static_cast<int>(std::size(type)));
    if (::IsWindowVisible(window) && (std::wcscmp(type, L"#32770") == 0
            || std::wcscmp(type, L"SuLangGridPrintWindow") == 0)) {
        ::PostMessageW(window, WM_CLOSE, 0, 0);
        return FALSE;
    }
    return TRUE;
}
"""
        probe = r"""
    if (uMsg == WM_APP + 41) {
        FILE* report = nullptr;
        fopen_s(&report, "component-matrix.txt", "w");
        if (!report) ::ExitProcess(2);
        std::setvbuf(report, nullptr, _IONBF, 0);
        int failures = 0;
        int count = 0;
        auto probe = [&](bool ok, const std::string& label, const std::string& actual = "") {
            ++count;
            if (!ok) {
                ++failures;
                std::fprintf(report, "%s = %s\n", label.c_str(), actual.c_str());
            }
            return ok;
        };
        CControlUI* control = nullptr;
        RECT rect{2, 3, 4, 5};
        bool allowed = true;
        auto property = [&](const std::string& kind, const char* key, const char* json) {
            const auto status = sulang::dui::set_property_json(*control, key, json);
            probe(status == sulang::dui::kSuccess, kind + "." + key + ".property", std::to_string(status));
        };
        auto integer = [&](const std::string& kind, const char* key, int expected) {
            int actual = 0;
            probe(sulang::dui::get_range_integer(*control, key, actual) && actual == expected,
                  kind + "." + key + ".read", std::to_string(actual));
        };
        auto method = [&](const std::string& kind, const char* key, const char* json, const char* expected) {
            char result[2048]{};
            const auto status = sulang::dui::call_method_json(*control, key, json, result, sizeof(result));
            probe(status == sulang::dui::kSuccess && std::strcmp(result, expected) == 0,
                  kind + "." + key + ".method", std::to_string(status) + " " + result);
        };
        const auto run_modal = [&](const char* kind, const char* key, const char* expected) {
            std::fprintf(report, "running %s.%s\n", kind, key);
            const DWORD owner = ::GetCurrentThreadId();
            std::atomic_bool finished{false};
            std::atomic_bool observed{false};
            // 系统模态循环未必分发线程定时器，由辅助线程向本进程对话框投递关闭消息。
            std::thread closer([&]() {
                for (int attempt = 0; attempt < 100 && !finished; ++attempt) {
                    if (!::EnumThreadWindows(owner, find_test_modal, 0)) observed = true;
                    ::Sleep(20);
                }
            });
            method(kind, key, "[]", expected);
            finished = true;
            closer.join();
            probe(observed, std::string(kind) + "." + key + ".window");
        };
        auto notify = [&](const wchar_t* type, WPARAM wp, LPARAM lp) {
            TNotifyUI event{};
            event.pSender = control;
            event.sType = type;
            event.wParam = wp;
            event.lParam = lp;
            Notify(event);
        };
        auto dispatch = [&](int type) {
            TEventUI event{};
            event.Type = type;
            event.pSender = control;
            // 直接调用 SDK 事件转发，系统手势另由各控件专项测试覆盖。
            control->DoEvent(event);
        };
"""
        end = r"""
        std::fprintf(report, "%d/%d\n", failures, count);
        su_test_empty_clipboard();
        std::fclose(report);
        ::ExitProcess(failures ? 1 : 0);
    }
"""
        return [helpers, lines[0], probe, checks, end, *lines[1:]]

    def render_main(self, *args, **kwargs):
        lines = main(self, *args, **kwargs)
        index = lines.index("    return CPaintManagerUI::MessageLoop();")
        lines.insert(index, "    ::PostMessageW(frame.GetHWND(), WM_APP + 41, 0, 0);")
        return lines

    def record_event(self, component, event_name, *args, **kwargs):
        lines = invoke(self, component, event_name, *args, **kwargs)
        return [
            f'    captured_event = "{component.id}_{event_name}";', "    captured_args = argumentsJson;",
            "    ++event_counts[captured_event];", *lines,
        ]

    monkeypatch.setattr(DuiProjectGenerator, "_render_application", render_application)
    monkeypatch.setattr(DuiProjectGenerator, "_render_handle_message", render_handler)
    monkeypatch.setattr(DuiProjectGenerator, "_render_main", render_main)
    monkeypatch.setattr(DuiProjectGenerator, "_event_subroutine_invocation", record_event)


@pytest.mark.skipif(not (ROOT / "tools/llvm/bin/x86_64-w64-mingw32-clang++.exe").is_file(), reason="需要托管 LLVM")
@pytest.mark.parametrize("platform", ["Win32", "x64"])
def test_all_dui_components_build_and_dispatch_interfaces(tmp_path, monkeypatch, platform):
    program = _matrix_program()
    edit = next(c for c in program.forms[0].components if c.kind == "edit")
    grid = next(c for c in program.forms[0].components if c.kind == "grid")
    _instrument_application(
        monkeypatch, _runtime_checks(program) + _edit_native_checks(edit) + _grid_native_checks(grid)
        + _interactive_checks(program),
    )
    result = BuildManager().build(program, tmp_path, BuildConfiguration(platform=platform, hash_build_symbols=False))
    assert result.success, result.output
    assert result.output_path is not None
    report = tmp_path / "component-matrix.txt"
    try:
        run = subprocess.run([str(result.output_path)], cwd=tmp_path, timeout=30, check=False)
    except subprocess.TimeoutExpired:
        pytest.fail("组件程序未完成，最后验证记录\n" + (report.read_text(encoding="utf-8") if report.exists() else "无"))
    assert report.is_file(), f"组件进程在验证前退出，返回 {run.returncode}"
    print(report.read_text(encoding="utf-8").strip())
    assert run.returncode == 0, report.read_text(encoding="utf-8")
    if "enter grid.print method" in report.read_text(encoding="utf-8"):
        # EndDoc 返回后后台打印服务仍可能正在生成文件，等待完整 PDF 尾标。
        pdf = tmp_path / "component-matrix.pdf"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                data = pdf.read_bytes()
            except (FileNotFoundError, PermissionError):
                data = b""
            if data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"):
                break
            time.sleep(0.1)
        else:
            pytest.fail(f"打印作业未生成完整 PDF，已读 {len(data)} 字节")
