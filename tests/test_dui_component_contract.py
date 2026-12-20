"""DUI 组件契约审计：声明必须与 duilib 实际能力和 SDK 实现一致。"""

from __future__ import annotations

import base64
import re
import struct
from pathlib import Path
from xml.etree import ElementTree

import pytest
from PySide6.QtCore import QMimeData, QPoint, Qt
from PySide6.QtGui import QColor, QImage, QPalette, QTextCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QGroupBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QScrollBar,
    QSlider,
    QSpinBox,
    QToolButton,
    QWidget,
)

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from compiler.dui_generator import EXTENDED_CONTROL_CLASSES, DuiProjectGenerator
from model.ast import DataType, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.component_cursor import CURSOR_PROPERTY, CUSTOM_CURSOR_INDEX, cursor_preview_image, decode_cursor_data
from model.component_font import FONT_MEMBERS
from model.project_templates import create_project
from model.window_form import BUILTIN_COMPONENT_KEYS, COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm
from modules.call_validation import validate_function_calls
from modules.component_header import load_component_headers
from modules.header_parser import HeaderParser
from modules.loader import ModuleLoader
from modules.manifest import ModuleManifest
from services.e_project_import import _flag_component_access, _parse_form
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.designer_controls import DesignerComboBox, DesignerMultilineEdit
from ui.extended_component_preview import AnimationPreview, GridPreview, ShapePreview
from ui.form_designer import ComponentToolbox, DesignerSlider, FormCanvas, create_component_preview
from ui.form_property_editor import FormPropertyEditor

ROOT = Path(__file__).resolve().parents[1]
HEADERS = ROOT / "lib" / "dui_controls" / "include"
SDK = ROOT / "lib" / "dui_sdk" / "include" / "dui_component_sdk.h"
DUILIB = ROOT / "third_party" / "duilib" / "DuiLib"


def _edit_component_program():
    document, routine = _window_with_code("组件读写")
    program = document.program
    form = program.forms[0]
    form.components.append(form.create_component("edit", 20, 30))
    routine.variables = [Variable(name="结果", type=DataType("文本型"))]
    routine.statements = [Statement(text=text) for text in (
        '编辑框1.内容 = "中文"', '结果 = 编辑框1 . 内容', '编辑框1.可见 = 编辑框1.启用',
        '编辑框1.清空 ()', '结果 = "编辑框1.内容"',
    )]
    return program


def _window_with_code(name):
    document = ProjectDocument(create_project("window", name))
    form = document.program.forms[0]
    routine_id, _, _ = FormEditor(document, form.id).create_event_handler(form.id, "window_create")
    return document, document.get_subroutine(routine_id)


def test_edit_component_access_is_translated_in_file_preview_and_build():
    ModuleLoader().discover([ROOT / "lib"])
    program = _edit_component_program()
    generator = CppGenerator()
    preview = generator.generate_code_file(program, program.code_files[0].id)
    project = DuiProjectGenerator(generator).generate(program)
    source = project.files[0]
    app = next(file.content for file in project.files if file.relative_path == "SuDuiApplication.cpp")
    assert "ControlFactory factory;" in app
    for content in (preview.content, source.content):
        assert 'sulang::component_bridge::set_text("编辑框1", "中文");' in content
        assert 'sulang::component_bridge::get_text("编辑框1")' in content
        assert 'sulang::component_bridge::get_enabled("编辑框1")' in content
        assert 'sulang::component_bridge::call_method("编辑框1", "clear")' in content
        assert '结果 = "编辑框1.内容";' in content


def test_reference_font_type_and_component_assignments(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    source = (ROOT / "支持库" / "界面组件支持库" / "字体.txt").read_text(encoding="gb18030")
    expected = dict(re.findall(r'成员<\d+>的中文名称为“([^”]+)”，英文名称为“[^”]+”，类型为“([^”（]+)', source))
    (font_type,) = HeaderParser().parse_file(SDK.with_name("dui_font.h")).types
    assert font_type.display_name == "字体"
    assert {member.display_name: member.display_type for member in font_type.members} == expected
    assert {member.display_name: member.name for member in font_type.members} == {
        label: field for label, (field, _, _) in FONT_MEMBERS.items()
    }
    for kind in ("button", "label", "edit", "checkbox", "radio", "groupbox"):
        interface = COMPONENT_DEFINITION_BY_KEY[kind].property_interface("font")
        assert interface is not None and interface.display_name == interface.type_name == "字体"
    program = _edit_component_program()
    component = program.forms[0].components[0]
    component.properties.update(font_size=17, font_bold=True, font_strike_out=True)
    parent = QWidget()
    qtbot.addWidget(parent)
    rendered = create_component_preview(component, parent)
    assert rendered.font().pointSize() == 17 and rendered.font().bold() and rendered.font().strikeOut()
    values = dict(DuiProjectGenerator._component_property_values(COMPONENT_DEFINITION_BY_KEY["edit"], component))
    assert values["font"] == ["0", "true", "false", "true", "false", "17", "Microsoft YaHei UI"]
    assert "font_size" not in values
    routine = next(program.all_subroutines())
    routine.variables = [Variable(name="设置", type=DataType("字体"))]
    routine.statements = [Statement(text=text) for text in (
        '设置.字体名称 = "Arial"', "设置 = 编辑框1.字体", "编辑框1.字体 = 设置", "编辑框1.字体.角度 = 180",
    )]
    generated = DuiProjectGenerator().generate(program).files[0].content
    assert '#include "dui_font.h"' in generated and "SuDuiFont 设置" in generated
    assert '设置.family = "Arial"' in generated
    assert 'get_property_font("编辑框1")' in generated
    assert 'set_property_font("编辑框1", 设置)' in generated
    assert 'set_range_value("编辑框1", "font_angle", 180)' in generated


def test_reference_component_text_layout(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    form = create_project("window", "标签文字").forms[0]
    label = form.create_component("label", 0, 0)
    label.properties.update(alignment=2, vertical_alignment=2, word_wrap=True, text_color=0x0000FF)
    container = QWidget()
    qtbot.addWidget(container)
    widget = create_component_preview(label, container)
    assert isinstance(widget, QLabel)
    assert widget.wordWrap()
    assert widget.alignment() == Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
    assert "#ff0000" in widget.styleSheet()
    label.properties["word_wrap"] = False
    widget = create_component_preview(label, container)
    assert isinstance(widget, QLabel)
    assert not widget.wordWrap()
    assert widget.alignment() == Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
    for kind in ("checkbox", "radio"):
        option = form.create_component(kind, 0, 0)
        option.properties.update(alignment=2, vertical_alignment=2, text_color=0x0000FF)
        preview = create_component_preview(option, container)
        assert preview._preview_alignment == Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom
        assert preview._preview_text_color.name() == "#ff0000"


@pytest.mark.skipif(not (ROOT / "tools/llvm/bin/x86_64-w64-mingw32-clang++.exe").is_file(), reason="需要托管 LLVM")
@pytest.mark.parametrize("platform", ["Win32", "x64"])
def test_edit_component_access_builds_with_llvm(tmp_path, platform):
    program = _edit_component_program()
    built = BuildManager().build(program, tmp_path, BuildConfiguration(platform=platform, hash_build_symbols=False))
    assert built.success, built.output
    assert built.output_path is not None and built.output_path.is_file()


@pytest.mark.parametrize(("kind", "reference"), [
    ("combo", "组合框"), ("listbox", "列表框"), ("checked_list", "选择列表框"),
])
def test_list_commands_match_documented_signatures(kind, reference):
    ModuleLoader().discover([ROOT / "lib"])
    source = (ROOT / "支持库" / "界面组件支持库" / f"{reference}.txt").read_bytes().decode("gb18030")
    signatures = {}
    for result, name, args in re.findall(r"调用格式：\s*〈([^〉]+)〉\s*对象．([^\s（]+)\s*（([^）]*)）", source):
        parameters = []
        for argument in filter(None, map(str.strip, args.split("，"))):
            datatype, label = argument.strip("［］ ").split(maxsplit=1)
            parameters.append((label, datatype, argument.startswith("［")))
        signatures[name] = (result, parameters)
    methods = {
        method.display_name: method for method in COMPONENT_DEFINITION_BY_KEY[kind].method_interfaces
    }
    names = [
        "取项目数", "取项目数值", "置项目数值", "取项目文本", "置项目文本",
        "加入项目", "插入项目", "删除项目", "选择",
        "取顶端可见项目", "置顶端可见项目",
    ]
    if kind == "listbox":
        names += [
            "取已选择项目数", "取所有被选择项目",
            "是否被选择", "选择项目", "取焦点项目", "置焦点项目",
        ]
    elif kind == "checked_list":
        # 选择列表框的“选中”指勾选状态，“允许”控制用户能否改变勾选；无返回值方法由审计工具比对。
        names += ["是否被选中", "选中项目", "是否被允许", "允许"]
    for name in names:
        method = methods[name]
        assert (method.return_display_type, [
            (parameter.name, parameter.type_name, parameter.is_optional) for parameter in method.parameters
        ]) == signatures[name]


@pytest.mark.parametrize(("kind", "reference", "labels"), [
    ("edit", "编辑框", ("最大允许长度", "密码遮盖字符", "是否允许多行")),
    ("combo", "组合框", ("行间距", "文本颜色")),
    ("listbox", "列表框", ("行间距", "文本颜色")),
    ("calendar", "月历", ("开始星期首日", "显示星期序号", "滚动月数", "今天", "不显示今天", "不圈注今天")),
])
def test_input_and_calendar_properties_match_reference(kind, reference, labels):
    ModuleLoader().discover([ROOT / "lib"])
    source = (ROOT / "支持库" / "界面组件支持库" / f"{reference}.txt").read_text(encoding="gb18030")
    expected = dict(re.findall(r'成员属性<\d+>的中文名称为“([^”]+)”，英文名称为“[^”]+”，类型为“([^”（]+)', source))
    actual = {p.display_name: p.type_name for p in COMPONENT_DEFINITION_BY_KEY[kind].property_interfaces}
    assert {label: actual[label] for label in labels} == {label: expected[label] for label in labels}


def test_input_and_calendar_properties_apply_to_interactive_preview(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    parent = QWidget()
    qtbot.addWidget(parent)

    def preview(kind, *, text="", **props):
        return create_component_preview(WindowComponent(id=kind, name=kind, kind=kind, text=text, properties=props), parent)

    edit = preview("edit", max_length=3, password=True, password_char="#")
    assert isinstance(edit, QLineEdit)
    qtbot.keyClicks(edit, "abcde")
    assert edit.text() == "abc" and edit.displayText() == "###"
    long_edit = preview("edit", text="历史内容", max_length=3)
    assert isinstance(long_edit, QLineEdit)
    qtbot.keyClicks(long_edit, "a")
    assert long_edit.text() == "历史内容"
    multiline = preview("edit", max_length=5, allow_multiline=True)
    assert isinstance(multiline, DesignerMultilineEdit)
    qtbot.keyClicks(multiline, "abcd")
    multiline.moveCursor(QTextCursor.MoveOperation.Start)
    paste = QMimeData()
    paste.setText("xyz")
    multiline.insertFromMimeData(paste)
    assert multiline.toPlainText() == "xabcd"
    multiline.undo()
    assert multiline.toPlainText() == "abcd"
    combo = preview("combo", items=["甲", "乙"], row_spacing=5, text_color=255)
    listing = preview("listbox", items=["甲", "乙"], row_spacing=5, text_color=255)
    assert isinstance(combo, DesignerComboBox)
    assert isinstance(listing, QListWidget)
    for style in (combo.view().styleSheet(), listing.styleSheet()):
        assert "#ff0000" in style and "margin-bottom: 5px;" in style
    calendar = preview("calendar", date="2026-01-01", first_day_of_week=6, show_week_numbers=True, month_step=3)
    assert isinstance(calendar, QCalendarWidget)
    assert calendar.firstDayOfWeek() == Qt.DayOfWeek.Sunday
    assert calendar.verticalHeaderFormat() == QCalendarWidget.VerticalHeaderFormat.ISOWeekNumbers
    next_month = calendar.findChild(QToolButton, "qt_calendar_nextmonth")
    assert next_month is not None
    next_month.click()
    assert calendar.monthShown() == 4

    today_calendar = preview("calendar", today="2026-02-05", date="2026-01-01", hide_today_circle=True)
    assert isinstance(today_calendar, QCalendarWidget)
    today_button = today_calendar.findChild(QToolButton, "calendar_today")
    assert today_button is not None and not today_button.isHidden()
    today_button.click()
    assert today_calendar.selectedDate().toString("yyyy-MM-dd") == "2026-02-05"
    hidden = preview("calendar", hide_today=True)
    assert hidden.findChild(QToolButton, "calendar_today").isHidden()


@pytest.mark.parametrize("multiline", [False, True])
def test_editor_selection_and_append_match_reference(qtbot, multiline):
    ModuleLoader().discover([ROOT / "lib"])
    source = (ROOT / "支持库" / "界面组件支持库" / "编辑框.txt").read_text(encoding="gb18030")
    expected = dict(re.findall(r'成员属性<\d+>的中文名称为“([^”]+)”，英文名称为“[^”]+”，类型为“([^”（]+)', source))
    definition = COMPONENT_DEFINITION_BY_KEY["edit"]
    for label in ("起始选择位置", "被选择字符数", "被选择文本"):
        interface = next(item for item in definition.property_interfaces if item.display_name == label)
        assert interface.type_name == expected[label]
        assert interface.runtime_only == (label == "被选择文本")
    method = definition.method_interface("append_text")
    assert method is not None and method.repeat_last_parameter
    (parameter,) = method.parameters
    assert f"〈{method.return_display_type}〉 对象．{method.display_name} （{parameter.type_name} {parameter.name}，..." in source
    assert not parameter.is_optional
    document, caller = _window_with_code("编辑框选区")
    program = document.program
    form = program.forms[0]
    component = form.create_component("edit", 20, 30)
    component.text = "甲乙丙丁"
    component.properties.update(allow_multiline=multiline, selection_length=2, selection_start=1, selected_text="运行期")
    form.components.append(component)
    parent = QWidget()
    qtbot.addWidget(parent)
    widget = create_component_preview(component, parent)
    selection = widget.selectedText() if isinstance(widget, QLineEdit) else widget.textCursor().selectedText()
    assert selection == "乙丙"
    panel = FormPropertyEditor()
    qtbot.addWidget(panel)
    panel.show_node(program, "form_component", component.id)
    assert not any(key[0] == "selected_text" for key in panel._custom_property_controls)
    values = DuiProjectGenerator._component_property_values(definition, component)
    assert values[-2:] == [("selection_start", 1), ("selection_length", 2)]
    assert "selected_text" not in dict(values)
    caller.statements = [Statement(text=f"{component.name}.加入文本({args})") for args in ('"一"', '"二", "三"', "", '"四", 5')]
    issues = validate_function_calls(program)
    assert [item.code for item in issues] == ["call_argument_count", "call_argument_type"]
    assert "欲加入文本" in issues[1].message and "第 2 个" in issues[1].message


def test_edit_modes_share_toolbox_entry_and_preserve_layout(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    toolbox = ComponentToolbox()
    qtbot.addWidget(toolbox)
    for mode in ("list", "icon"):
        toolbox.set_display_mode(mode)
        assert [toolbox.item(i).text() for i in range(toolbox.count()) if "编辑框" in toolbox.item(i).text()] == ["编辑框"]

    document, handler = _window_with_code("编辑框模式")
    program = document.program
    form = program.forms[0]
    single = form.create_component("edit", 0, 0)
    data = {
        "kind": "edit", "id": "多行组件", "name": "编辑框2", "text": "甲\n乙",
        "x": 20, "y": 40, "width": 220, "height": 96, "events": {"text_changed": handler.id},
        "properties": {"allow_multiline": True, "scrollbars": 3},
    }
    with pytest.raises(ValueError, match="是否允许多行"):
        WindowComponent.from_dict({**data, "kind": "multiline_edit"})
    multi = WindowComponent.from_dict(data)
    assert multi.kind == "edit" and multi.properties["allow_multiline"]
    persisted = multi.to_dict()
    assert {key: persisted[key] for key in data if key != "properties"} == {
        key: value for key, value in data.items() if key != "properties"
    }
    assert WindowComponent.from_dict(persisted) == multi
    form.components = [single, multi]
    xml = ElementTree.fromstring(DuiProjectGenerator()._render_window_xml(program))
    assert len(xml.findall(".//Edit")) == len(xml.findall(".//RichEdit")) == 1

    canvas = FormCanvas()
    qtbot.addWidget(canvas)
    canvas.show()
    canvas.set_components([single, multi], multi.id)
    item = canvas.items[multi.id]
    assert isinstance(item.preview, DesignerMultilineEdit)
    assert item.preview.toPlainText() == "甲\n乙"
    multi.properties["allow_multiline"] = False
    canvas.set_components([single, multi], multi.id)
    assert canvas.items[multi.id] is item and item.is_selected
    assert isinstance(item.preview, QLineEdit) and item.preview.isVisible()
    multi.properties["allow_multiline"] = True
    canvas.set_components([single, multi], multi.id)
    assert isinstance(item.preview, DesignerMultilineEdit) and item.preview.isVisible()

    handler.statements = [Statement(text=f"{single.name}.是否允许多行 = 真")]
    project = DuiProjectGenerator().generate(program)
    assert project.diagnostics == [f"{single.name}.是否允许多行在窗口创建时应用，请在窗体设计器设置"]


def test_listbox_multiple_selection_preview_and_array_result(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    document, routine = _window_with_code("多选列表")
    program = document.program
    form = program.forms[0]
    component = form.create_component("listbox", 12, 12)
    component.properties.update(items=["甲", "乙", "丙"], current_index=1, multi_select=True)
    form.components.append(component)
    parent = QWidget()
    qtbot.addWidget(parent)
    widget = create_component_preview(component, parent)
    assert isinstance(widget, QListWidget)
    assert widget.selectionMode() == QAbstractItemView.SelectionMode.ExtendedSelection
    assert not widget.selectedItems()
    widget.resize(160, 100)
    for index, modifiers in ((0, Qt.KeyboardModifier.NoModifier), (2, Qt.KeyboardModifier.ControlModifier)):
        qtbot.mouseClick(widget.viewport(), Qt.MouseButton.LeftButton, modifiers, widget.visualItemRect(widget.item(index)).center())
    assert [widget.row(item) for item in widget.selectedItems()] == [0, 2]

    routine.variables = [Variable(name="选项", type=DataType("整数型"), is_array=True)]
    routine.statements = [Statement(text=f"选项 = {component.name}.取所有被选择项目()")]
    assert not validate_function_calls(program)
    source = DuiProjectGenerator().generate(program).files[0].content
    assert '选项 = sulang::component_bridge::call_integer_array("列表框1", "selected_indices"' in source


def test_combo_popup_events_match_reference_and_generate_parameterless_handlers():
    ModuleLoader().discover([ROOT / "lib"])
    source = (ROOT / "支持库" / "界面组件支持库" / "组合框.txt").read_text(encoding="gb18030")
    document = ProjectDocument(create_project("window", "下拉事件"))
    editor = FormEditor(document, document.program.forms[0].id)
    component = editor.add_component("combo", 20, 30)
    for key, label, notify in (("combo_opening", "将弹出列表", "dropdown"), ("combo_closed", "列表被关闭", "dropclosed")):
        assert re.search(rf"事件名称：{label}\n[^\n]+\n\s*此事件的用户处理子程序不需要返回数据。", source)
        routine_id, _, _ = editor.create_event_handler(component, key)
        routine = document.get_subroutine(routine_id)
        assert routine.name.endswith(label) and not routine.parameters
        route = COMPONENT_DEFINITION_BY_KEY["combo"].dui.event(key)
        assert route is not None and route.notify_type == notify and route.arguments == "none"
    app = next(file.content for file in DuiProjectGenerator().generate(document.program).files
               if file.relative_path == "SuDuiApplication.cpp")
    for notification in ("dropdown", "dropclosed"):
        assert f'type == _T("{notification}")' in app


def test_reference_common_members_share_geometry_and_status_with_designer(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "参考通用属性")
    form = program.forms[0]
    button = form.create_component("button", 20, 30)
    form.components.append(button)
    definition = COMPONENT_DEFINITION_BY_KEY["button"]
    assert {
        interface.display_name: interface.type_name
        for interface in definition.property_interfaces
        if interface.key in {"left", "top", "width", "height", "visible", "disabled", "tag"}
    } == {
        "左边": "整数型", "顶边": "整数型", "宽度": "整数型", "高度": "整数型",
        "可视": "逻辑型", "禁止": "逻辑型", "标记": "文本型",
    }
    document = ProjectDocument(program)
    panel = FormPropertyEditor()
    qtbot.addWidget(panel)
    panel.show_node(document.program, "form_component", button.id)
    with qtbot.waitSignal(panel.property_changed) as changed:
        panel._component_checks["disabled"].toggled.emit(True)
    assert changed.args[-2:] == ["property:enabled", False]
    properties = dict(DuiProjectGenerator._component_property_values(definition, button))
    assert not ({"left", "top", "width", "height", "disabled"} & properties.keys())


def test_common_component_properties_follow_document_and_focus_capability(qtbot, tmp_path):
    ModuleLoader().discover([ROOT / "lib"])
    document = (ROOT / "支持库" / "界面组件支持库-通用属性.txt").read_text(encoding="utf-8-sig")
    common = dict(re.findall(r"^([^:：]+)[:：]\s*数据类型为[:：]\s*([^。]+)", document, re.MULTILINE))
    nonvisual = {"timer", "common_dialog"}
    nonfocus = nonvisual | {"label", "groupbox", "progress", "picture", "shape", "animation", "image_button",
                            "hyperlink", "spin", "tabs", "calendar"}
    for key in BUILTIN_COMPONENT_KEYS:
        definition = COMPONENT_DEFINITION_BY_KEY[key]
        expected = dict(common)
        if key in nonvisual:
            expected.pop("可视")
            expected.pop("禁止")
        if key in nonfocus:
            expected.pop("可停留焦点")
            expected.pop("停留顺序")
        actual = {p.display_name: p.type_name for p in definition.property_interfaces if p.display_name in common}
        assert actual == expected
        assert "enabled" not in definition.properties

    xml = tmp_path / "通用属性.xml"
    xml.write_text(
        '<窗口><按钮 名称="按钮甲" 备注="操作提示" 鼠标指针="4. 沙漏型" 停留顺序="20" />'
        '<按钮 名称="按钮乙" 停留顺序="10"/><按钮 名称="按钮丙" 可停留焦点="假" 停留顺序="15"/>'
        '<分组框 停留顺序="1" 可停留焦点="真"/><时钟 可视="真" 禁止="真"/></窗口>', encoding="utf-8",
    )
    form, warnings, _ = _parse_form(xml, routine_ids={})
    assert not warnings and form is not None
    program = create_project("window", "通用属性")
    program.forms[0].components = WindowForm.from_dict(form.to_dict()).components
    first, second, skipped, group, timer = program.forms[0].components
    assert first.properties["remark"] == "操作提示"
    assert first.properties["tab_order"] == 20
    assert decode_cursor_data(first.properties[CURSOR_PROPERTY]) == struct.pack("<i", 4)
    assert not skipped.properties["tab_stop"] and "tab_stop" not in group.properties
    panel = FormPropertyEditor()
    qtbot.addWidget(panel)
    for component in (first, group, timer):
        panel.show_node(program, "form_component", component.id)
        for key in ("visible", "disabled", "tab_stop", "tab_order", "remark", "tag"):
            assert panel.property_table.isRowHidden(panel._row_indices[f"component:{key}"]) == (
                key not in COMPONENT_DEFINITION_BY_KEY[component.kind].properties
            )

    for n, component in enumerate((first, second, skipped, group, timer)):
        component.x = 12
        component.y = 16 + n * 40
    canvas = FormCanvas()
    qtbot.addWidget(canvas)
    canvas.resize(640, 360)
    canvas.set_components(program.forms[0].components)
    canvas.set_preview_mode(True)
    canvas.show()
    canvas.activateWindow()
    start, target = (canvas.items[item.id].preview for item in (second, first))
    start.setFocus()
    qtbot.waitUntil(start.hasFocus)
    assert target.cursor().shape() == Qt.CursorShape.WaitCursor
    assert canvas.items[skipped.id].preview.focusPolicy() == Qt.FocusPolicy.ClickFocus
    qtbot.keyClick(start, Qt.Key.Key_Tab)
    assert target.hasFocus()
    qtbot.keyClick(target, Qt.Key.Key_Tab)
    assert start.hasFocus()
    qtbot.keyClick(start, Qt.Key.Key_Backtab)
    assert target.hasFocus()
    qtbot.keyClick(target, Qt.Key.Key_Left)
    assert start.hasFocus()
    assert canvas.items[timer.id].isHidden()


def test_grid_reference_declarations_and_designer_state(qtbot):
    grid_entries = _reference_report().split("## 表格\n", 1)[1].split("\n## ", 1)[0]
    assert grid_entries.count("| 声明签名相同 |") == 42
    program = create_project("window", "表格参考")
    form = program.forms[0]
    target = form.create_component("grid", 10, 15)
    form.components.append(target)
    source = form.create_component("grid", 20, 25)
    form.components.append(source)
    target.properties.update(
        data_source=source.name, scale=150, background_color=0x0000FF, show_ruler=False,
        disable_resize_column=True, show_empty_lines=False,
    )
    source.properties.update(columns="甲|乙", rows="一|二\n三|四")
    canvas = FormCanvas()
    qtbot.addWidget(canvas)
    canvas.set_components(form.components)
    canvas.set_preview_mode(True)
    grid = canvas.items[target.id].preview
    assert isinstance(grid, GridPreview)
    assert grid.rowCount() == grid.columnCount() == 2
    assert grid.item(1, 1).text() == "四"
    assert grid.columnWidth(0) == 174 and grid.rowHeight(0) == 33
    assert grid.horizontalHeader().isHidden() and grid.verticalHeader().isHidden()
    assert grid.horizontalHeader().sectionResizeMode(0) == QHeaderView.ResizeMode.Fixed
    assert grid.palette().color(QPalette.ColorRole.Base) == QColor("#ff0000")
    assert not grid.show_empty_lines

    editor = FormEditor(ProjectDocument(program), form.id)
    routine_id, _, _ = editor.create_event_handler(target.id, "grid_content_changed")
    routine = next(item for item in editor.document.program.all_subroutines() if item.id == routine_id)
    assert [(param.name, param.type.name) for param in routine.parameters] == [
        ("行号", "整数型"), ("列号", "整数型"), ("行数", "整数型"), ("列数", "整数型"),
    ]


def _reference_report() -> str:
    from tools.audit_dui_reference import COMMON_REFERENCE, REFERENCE, report

    if not COMMON_REFERENCE.is_file() or not REFERENCE.is_dir():
        pytest.skip("缺少本地易语言组件参考文档")
    return report()


def test_range_shape_and_animation_reference_appearance(qtbot, tmp_path):
    from PySide6.QtMultimedia import QVideoFrame
    from PySide6.QtWidgets import QComboBox

    reference = _reference_report()
    for name in ("外形框", "影像框", "进度条", "滑块条"):
        entries = reference.split(f"## {name}\n", 1)[1].split("\n## ", 1)[0]
        assert "缺参考声明" not in entries and "声明签名差异" not in entries
    xml = tmp_path / "外观.xml"
    xml.write_text(
        '<窗口><外形框 背景颜色="16711680" 填充颜色="255" 外形="2" 线型="0" />'
        '<进度条 边框="2" /><滑块条 最小位置="-100" 最大位置="-10" 边框="3" '
        '刻度类型="3" 单位刻度值="4" 允许选择="真" 首选择位置="-80" 选择长度="200" />'
        '<影像框 居中播放="假" 透明背景="假" /></窗口>',
        encoding="utf-8",
    )
    form, warnings, _ = _parse_form(xml, routine_ids={})
    assert form is not None and not warnings
    shape, progress, slider, animation = form.components
    parent = QWidget()
    qtbot.addWidget(parent)
    shape_preview = create_component_preview(shape, parent)
    assert isinstance(shape_preview, ShapePreview)
    shape_preview.resize(80, 60)
    image = shape_preview.grab().toImage()
    assert image.pixelColor(40, 30) == QColor("#ff0000")
    assert image.pixelColor(0, 0) == QColor("#0000ff")
    progress_preview = create_component_preview(progress, parent)
    assert "border: 2px outset" in progress_preview.styleSheet()

    slider_preview = create_component_preview(slider, parent)
    assert isinstance(slider_preview, DesignerSlider)
    assert slider_preview.minimum() == -100 and slider_preview.maximum() == -10
    assert slider_preview.tick_style == 3 and slider_preview.tickInterval() == 4
    assert slider_preview.selection_enabled and slider_preview.selection_start == -80
    assert slider_preview.selection_length == 70
    slider_preview.grab()
    preview = create_component_preview(animation, parent)
    assert isinstance(preview, AnimationPreview)
    assert preview.alignment() == Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
    assert not preview._transparent_background
    media_frame = QImage(4, 3, QImage.Format.Format_RGB32)
    media_frame.fill(QColor("#0000ff"))
    media_frame.setPixelColor(1, 1, QColor("#ff0000"))
    preview._file = tmp_path / "sample.avi"
    preview._show_frame(QVideoFrame(media_frame))
    assert preview.pixmap().toImage().pixelColor(0, 0) == QColor("#0000ff")
    preview.configure(preview._file, "sample.avi", {"transparent_background": True})
    preview._show_frame(QVideoFrame(media_frame))
    transparent_frame = preview.pixmap().toImage()
    assert transparent_frame.pixelColor(0, 0).alpha() == 0
    assert transparent_frame.pixelColor(1, 1) == QColor("#ff0000")

    values = dict(DuiProjectGenerator._component_property_values(COMPONENT_DEFINITION_BY_KEY["slider"], slider))
    assert values["selection_length"] == 70 and values["tick_style"] == 3
    program = create_project("window", "组件外观")
    program.forms[0].components = form.components
    editor = FormPropertyEditor()
    qtbot.addWidget(editor)
    editor.show_node(program, "form_component", slider.id)
    tick_editor = editor._custom_property_controls["tick_style", "选项"]
    assert isinstance(tick_editor, QComboBox)
    assert tick_editor.currentText() == "双向"


def test_editor_input_modes_and_reference_styles_in_preview(qtbot, tmp_path):
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtWidgets import QLineEdit

    entries = _reference_report().split("## 编辑框\n", 1)[1].split("\n## ", 1)[0]
    assert "| 属性或成员 | 是否允许多行 | 逻辑型 | 逻辑型 | 声明签名相同 |" in entries
    assert "| 缺参考声明 |" not in entries
    path = tmp_path / "编辑框.xml"
    path.write_text(
        '<窗口><编辑框 输入方式="5" 对齐方式="2" 文本颜色="255" 隐藏选择="假" 边框="2" />'
        '<编辑框 是否允许多行="真" 输入方式="7" 滚动条="3" 对齐方式="1" />'
        '<编辑框 输入方式="0" 转换方式="2" 调节器方式="1" 调节器底限值="1" 调节器上限值="2" 内容="1" /></窗口>',
        encoding="utf-8",
    )
    form, warnings, _ = _parse_form(path, routine_ids={})
    assert form is not None and not warnings
    parent = QWidget()
    qtbot.addWidget(parent)
    single, multi, spin = (create_component_preview(item, parent) for item in form.components)
    assert isinstance(single, QLineEdit)
    assert single.alignment() & Qt.AlignmentFlag.AlignRight
    assert "border: 2px outset" in single.styleSheet()
    assert "color: #ff0000" in single.styleSheet() and ":!focus" not in single.styleSheet()
    qtbot.keyClicks(single, "2556")
    assert single.text() == "255"
    single.selectAll()
    qtbot.keyClicks(single, "-12")
    assert single.text() == "12"

    assert isinstance(multi, DesignerMultilineEdit)
    assert multi.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert multi.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert multi.textCursor().blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter
    invalid = QInputMethodEvent()
    invalid.setCommitString("中文")
    multi.inputMethodEvent(invalid)
    assert multi.toPlainText() == ""
    valid = QInputMethodEvent()
    valid.setCommitString("-42")
    multi.inputMethodEvent(valid)
    assert multi.toPlainText() == "-42"

    assert isinstance(spin, QLineEdit)
    qtbot.keyClick(spin, Qt.Key.Key_Up)
    qtbot.keyClick(spin, Qt.Key.Key_Up)
    assert spin.text() == "2"
    spin.clear()
    qtbot.keyClicks(spin, "abc")
    assert spin.text() == "ABC"

    source = form.create_component("grid", 8, 85)
    source.properties.update(columns="编号|金额", rows="1|10\n2|20")
    form.components[0].properties.update(data_source=source.name, data_column="金额")
    form.components[1].properties.update(data_source=source.name, data_column="2")
    canvas = FormCanvas()
    qtbot.addWidget(canvas)
    canvas.set_components([*form.components, source])
    canvas.set_preview_mode(True)
    grid = canvas.items[source.id].preview
    assert isinstance(grid, GridPreview)
    grid.setCurrentCell(1, 0)
    bound_single = canvas.items[form.components[0].id].preview
    bound_multi = canvas.items[form.components[1].id].preview
    assert isinstance(bound_single, QLineEdit) and bound_single.text() == "20"
    assert isinstance(bound_multi, DesignerMultilineEdit) and bound_multi.toPlainText() == "20"


def test_cursor_resource_import_preview_and_source(qtbot, tmp_path, monkeypatch):
    ModuleLoader().discover([ROOT / "lib"])
    # 原始光标图像、AND 掩码与目录均按 Win32 格式构造。
    dib = struct.pack("<IiiHH6I", 40, 16, 32, 1, 32, 0, 1024, 0, 0, 0, 0)
    dib += b"\x00\x00\xff\xff" * 256 + b"\x00" * 64
    resource = struct.pack("<HH", 3, 5) + dib
    cursor = struct.pack("<HHHBBBBHHII", 0, 2, 1, 16, 16, 0, 0, 3, 5, len(dib), 22) + dib
    assert cursor_preview_image(resource)[1:] == cursor_preview_image(cursor)[1:] == (3, 5)
    encoded = base64.b64encode(resource).decode("ascii")
    xml = tmp_path / "窗体.xml"
    xml.write_text(f'<窗口 名称="窗口1"><编辑框 鼠标指针="{encoded}"/><时钟 标记="导入"/></窗口>', encoding="utf-8")
    imported, warnings, _ = _parse_form(xml, routine_ids={})
    assert not warnings and imported is not None
    form = WindowForm.from_dict(imported.to_dict())
    component, timer = form.components
    assert decode_cursor_data(component.properties[CURSOR_PROPERTY]) == resource
    assert timer.properties["tag"] == "导入"

    document, routine = _window_with_code("光标属性")
    program = document.program
    program.forms[0].components = form.components
    canvas = FormCanvas()
    qtbot.addWidget(canvas)
    canvas.set_components(form.components)
    widget = canvas.items[component.id].preview
    canvas.set_preview_mode(True)
    assert widget.cursor().shape() == Qt.CursorShape.BitmapCursor
    assert widget.cursor().hotSpot() == QPoint(3, 5)
    assert canvas.items[timer.id].isHidden()
    canvas.set_preview_mode(False)
    assert not canvas.items[timer.id].preview.isHidden()
    component.properties[CURSOR_PROPERTY] = ""
    canvas.set_components(form.components)
    canvas.set_preview_mode(True)
    assert widget.cursor().shape() == Qt.CursorShape.IBeamCursor

    panel = FormPropertyEditor()
    qtbot.addWidget(panel)
    panel.show_node(program, "form_component", component.id)
    assert panel._cursor_combo.count() == 16
    assert panel._cursor_combo.itemText(4) == "4. 沙漏型"
    assert panel._cursor_combo.itemText(15) == "15. 自定义型"
    with qtbot.waitSignal(panel.property_changed) as standard:
        panel._cursor_combo.activated[int].emit(4)
    assert decode_cursor_data(standard.args[-1]) == struct.pack("<i", 4)
    resource_file = tmp_path / "resource.cur"
    resource_file.write_bytes(cursor)
    monkeypatch.setattr("ui.form_property_editor.QFileDialog.getOpenFileName", lambda *_: (str(resource_file), ""))
    with qtbot.waitSignal(panel.property_changed) as changed:
        panel._cursor_combo.activated[int].emit(CUSTOM_CURSOR_INDEX)
    key, value = changed.args[-2:]
    assert key == f"property:{CURSOR_PROPERTY}" and decode_cursor_data(value) == cursor
    component.properties[CURSOR_PROPERTY] = value
    panel.show_node(program, "form_component", component.id)
    assert panel._cursor_combo.currentIndex() == CUSTOM_CURSOR_INDEX
    with qtbot.waitSignal(panel.property_changed) as changed:
        panel._cursor_combo.activated[int].emit(0)
    assert changed.args[-2:] == [key, ""]

    routine.variables = [Variable(name="光标数据", type=DataType("字节集"))]
    routine.statements = [Statement(text=text) for text in (
        f"光标数据 = {component.name}.鼠标指针", f"{component.name}.鼠标指针 = 光标数据",
    )]
    _flag_component_access(program, warnings)
    assert not warnings
    project = DuiProjectGenerator().generate(program)
    assert "get_mouse_pointer(" in project.files[0].content and "set_mouse_pointer(" in project.files[0].content
    assert dict(DuiProjectGenerator._component_property_values(
        COMPONENT_DEFINITION_BY_KEY["edit"], component,
    ))[CURSOR_PROPERTY] == value


def test_extended_component_reference_signatures():
    from model.component_events import event_definition
    from model.form_events import form_event_definition

    registry = ModuleLoader().discover([ROOT / "lib"])
    assert not registry.diagnostics
    references = ROOT / "支持库" / "界面组件支持库"
    for filename, event_key, event_name in (
        ("图形按钮", "image_click", "被单击"),
        ("画板", "draw", "绘画"),
        ("调节器", "spin_pressed", "调节钮被按下"),
        ("选择夹", "tab_changing", "将改变子夹"),
    ):
        source = (references / f"{filename}.txt").read_bytes().decode("gb18030")
        block = source.split("事件名称：" + event_name, 1)[1].split("事件名称：", 1)[0]
        block = re.split(r"(?m)^事件 \d+", block, maxsplit=1)[0]
        expected = re.findall(r'事件参数<\d+>的名称为“([^”]+)”，类型为“([^（]+)', block)
        event = event_definition(event_key)
        assert event is not None and event.display_name == event_name
        assert [(p.name, p.type_name) for p in event.parameters] == expected
        result = re.search(r'所需返回数据的类型为“([^（]+)', block)
        assert event.return_type == (result[1] if result else "无返回值")
    tabs = COMPONENT_DEFINITION_BY_KEY["tabs"]
    method = tabs.method_interface("set_tab_name")
    assert method is not None and method.return_display_type == "逻辑型"
    assert [(p.name, p.type_name) for p in method.parameters] == [
        ("子夹索引", "整数型"), ("欲置入的子夹名称", "文本型"),
    ]
    idle = form_event_definition("window_idle")
    assert idle is not None and idle.event.return_type == "逻辑型"
    assert [(p.name, p.type_name) for p in idle.event.parameters] == [("已空闲时间", "整数型")]
    assert COMPONENT_DEFINITION_BY_KEY["date_picker"].property_interface("date").type_name == "日期时间型"
    assert COMPONENT_DEFINITION_BY_KEY["color_picker"].property_interface("color").type_name == "整数型"


def test_bundled_events_only_expose_reference_parameters():
    from model.component_events import event_definition
    from model.window_form import BUNDLED_COMPONENT_MODULE_ID

    registry = ModuleLoader().discover([ROOT / "lib"])
    assert not registry.diagnostics
    definitions = [
        definition for definition in COMPONENT_DEFINITION_BY_KEY.values()
        if definition.module_id == BUNDLED_COMPONENT_MODULE_ID
    ]
    assert definitions
    parameterized = {}
    for definition in definitions:
        for key in definition.events:
            event = event_definition(key)
            assert event is not None
            if event.parameters:
                parameterized[definition.key, key] = tuple(
                    (parameter.name, parameter.type_name) for parameter in event.parameters
                )
    assert parameterized == {
        ("canvas", "draw"): tuple(
            (name, "整数型") for name in ("重画区左边", "重画区上边", "重画区右边", "重画区下边")
        ),
        ("spin", "spin_pressed"): (("按钮值", "整数型"),),
        ("edit", "edit_spin_pressed"): (("按钮值", "整数型"),),
        ("grid", "grid_content_changed"): tuple(
            (name, "整数型") for name in ("行号", "列号", "行数", "列数")
        ),
        ("grid", "grid_row_height_changed"): (("行号", "整数型"),),
        ("grid", "grid_column_width_changed"): (("列号", "整数型"),),
    }


def test_parameterless_component_events_dispatch_empty_arguments():
    ModuleLoader().discover([ROOT / "lib"])
    document = ProjectDocument(create_project("window", "事件参数"))
    editor = FormEditor(document, document.program.forms[0].id)
    for kind, key in (
        ("button", "click"),
        ("button", "mouse_left_down"),
        ("edit", "text_changed"),
        ("listbox", "selection_changed"),
    ):
        component = editor.add_component(kind, 20, 30)
        routine_id, _, _ = editor.create_event_handler(component, key)
        routine = document.get_subroutine(routine_id)
        assert not routine.parameters
    component = editor.add_component("label", 40, 60)
    routine_id, _, _ = editor.create_event_handler(component, "mouse_left_down")
    assert not document.get_subroutine(routine_id).parameters

    app = next(
        file.content for file in DuiProjectGenerator().generate(document.program).files
        if file.relative_path == "SuDuiApplication.cpp"
    )
    assert app.count('event_arguments_json(msg, "none")') == 3
    assert 'event_arguments_json(msg, "sender")' not in app
    assert 'event_arguments_json(msg, "text")' not in app
    assert 'event_arguments_json(msg, "selection")' not in app
    assert "::OnComponentEvent, this, false);" in app


def test_preview_and_generator_share_initial_component_state(qtbot, tmp_path):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QComboBox, QDateEdit, QLabel, QListWidget

    ModuleLoader().discover([ROOT / "lib"])
    document = ProjectDocument(create_project("window", "预览初值"))
    editor = FormEditor(document, document.program.forms[0].id)
    view = QWidget()
    qtbot.addWidget(view)
    (tmp_path / "a.txt").write_text("内容", encoding="utf-8")
    (tmp_path / "b.bin").write_bytes(b"")
    (tmp_path / "folder").mkdir()

    def component(kind, **properties):
        obj = editor.form.create_component(kind, 0, 0)
        obj.properties.update(properties)
        widget = create_component_preview(obj, view, tmp_path)
        definition = COMPONENT_DEFINITION_BY_KEY[kind]
        runtime = dict(DuiProjectGenerator._component_property_values(definition, obj, tmp_path))
        return widget, runtime

    combo, runtime = component("combo", items=["一", "二"], current_index=-1)
    assert isinstance(combo, QComboBox) and combo.currentIndex() == runtime["current_index"] == -1
    listing, runtime = component("listbox", items=["一", "二"], current_index=1, enabled=False)
    assert isinstance(listing, QListWidget) and listing.currentRow() == runtime["current_index"] == 1
    assert not listing.isEnabled() and not runtime["enabled"]
    spin, runtime = component("spin", minimum=30, maximum=10, value=0)
    assert (runtime["minimum"], runtime["maximum"], runtime["value"]) == (30, 30, 30)
    assert len(spin.findChildren(QWidget)) == 2
    picker, runtime = component("date_picker", date="2024-01-01", minimum_date="2024-02-29")
    assert isinstance(picker, QDateEdit)
    assert picker.date() == QDate(2024, 2, 29) and runtime["date"] == "2024-02-29"
    files, runtime = component("file_box", directory=".", pattern="*.txt", selected_path="a.txt")
    assert isinstance(files, QListWidget)
    assert files.count() == 1 and files.currentItem().text() == "a.txt"
    assert Path(runtime["directory"]).resolve() == tmp_path
    folders, _ = component("directory_box", directory=".")
    assert isinstance(folders, QListWidget) and folders.item(0).text() == "folder"
    label = editor.form.create_component("label", 0, 0)
    label.text = ""
    projected = create_component_preview(label, view, tmp_path)
    assert isinstance(projected, QLabel) and not projected.text()


def test_graphic_button_state_images_are_embedded(tmp_path):
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "图片状态")
    form = program.forms[0]
    button = form.create_component("image_button", 20, 20)
    form.components.append(button)
    for prop in ("image", "hot_image", "pushed_image", "disabled_image"):
        path = tmp_path / f"{prop}.png"
        # 资源采集只依赖实际路径，渲染检查由预览专项覆盖。
        path.write_bytes(b"asset")
        button.properties[prop] = path.name
    project = DuiProjectGenerator().generate(program, tmp_path, tmp_path / "gen")
    resource = next(file.content for file in project.files if file.relative_path.endswith(".rc"))
    app = next(file.content for file in project.files if file.relative_path == "SuDuiApplication.cpp")
    assert resource.count(" SUIMAGE ") == 4
    assert app.count("res='SU_PIC_") == 4


def test_tab_container_preserves_positions_and_selection(qtbot):
    from xml.etree import ElementTree

    from ui.form_designer import FormDesignerPage

    ModuleLoader().discover([ROOT / "lib"])
    document = ProjectDocument(create_project("window", "选择夹"))
    editor = FormEditor(document, document.program.forms[0].id)
    tabs = editor.add_component("tabs", 30, 20)
    label = editor.add_component("label", 50, 62, parent_id=tabs)
    assert editor.update_component_geometries({tabs: {"x": 38, "y": 28}})
    child = editor.form.find_component(label)
    assert child is not None and (child.x, child.y) == (58, 70)
    layout = ElementTree.fromstring(DuiProjectGenerator()._render_window_xml(document.program))
    node = layout.find("Container/SuTabs/Label")
    assert node is not None and node.attrib["pos"] == "20,42,108,66"
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    item = page.canvas.items[label]
    tab_widget = page.canvas.items[tabs].preview
    tab_widget.setCurrentIndex(1)
    assert item.isHidden()
    tab_widget.setCurrentIndex(0)
    assert not item.isHidden()
    assert editor.remove_component(tabs)
    child = editor.form.find_component(label)
    assert child is not None and not child.parent_id and (child.x, child.y) == (58, 70)


def test_preview_clips_container_children_and_restarts_interactive_state(qtbot):
    from PySide6.QtCore import QPoint

    from ui.extended_component_preview import CanvasPreview
    from ui.form_designer import FormDesignerPage

    ModuleLoader().discover([ROOT / "lib"])
    document = ProjectDocument(create_project("window", "预览容器"))
    editor = FormEditor(document, document.program.forms[0].id)
    group = editor.add_component("groupbox", 20, 20, 90, 90)
    child = editor.add_component("edit", 70, 60, 90, 30, parent_id=group)
    canvas_id = editor.add_component("canvas", 20, 150, 160, 100)
    page = FormDesignerPage(document, editor.form.id)
    qtbot.addWidget(page)
    page.show()
    item = page.canvas.items[child]
    canvas = page.canvas.items[canvas_id].preview
    assert isinstance(canvas, CanvasPreview)
    page.canvas.set_preview_mode(True)
    assert item.mask().boundingRect().width() == 40
    item.preview.setText("预览临时输入")
    qtbot.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    qtbot.mouseMove(canvas, QPoint(24, 24))
    qtbot.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(24, 24))
    assert canvas._strokes and canvas._strokes[0][1].count() > 1
    page.canvas.set_preview_mode(False)
    assert item.mask().isEmpty() and not canvas._strokes
    page.canvas.set_preview_mode(True)
    assert item.preview.text() == ""


def test_range_components_share_preview_properties_and_generated_bindings(qtbot):
    ModuleLoader().discover([ROOT / "lib"])
    document, _ = _window_with_code("新增组件")
    form_id = document.program.forms[0].id
    editor = FormEditor(document, form_id)
    parent = QWidget()
    qtbot.addWidget(parent)
    for kind, control_type, vertical in (
        ("progress", QProgressBar, False), ("slider", QSlider, True),
        ("hscrollbar", QScrollBar, False), ("vscrollbar", QScrollBar, True),
        ("groupbox", QGroupBox, False),
    ):
        component_id = editor.add_component(kind, 20, 30)
        component = editor.form.find_component(component_id)
        if kind != "groupbox":
            assert editor.update_component(component_id, properties={
                **component.properties, "minimum": -10, "maximum": 50, "value": 35,
                **({"orientation": 1} if kind == "slider" else {}),
            })
            component = editor.form.find_component(component_id)
        widget = create_component_preview(component, parent)
        assert isinstance(widget, control_type)
        if kind != "groupbox":
            assert (widget.minimum(), widget.maximum(), widget.value()) == (-10, 50, 35)
            assert widget.orientation() == (Qt.Orientation.Vertical if vertical else Qt.Orientation.Horizontal)
        else:
            assert widget.title() == "分组框"
        if kind in {"slider", "hscrollbar", "vscrollbar"}:
            routine_id, _, _ = editor.create_event_handler(component_id, "position_changed")
            assert not document.get_subroutine(routine_id).parameters

    progress = next(item for item in editor.form.components if item.kind == "progress")
    panel = FormPropertyEditor()
    qtbot.addWidget(panel)
    panel.show_node(document.program, "form_component", progress.id)
    spin = panel._custom_property_controls["value", "整数型"]
    assert isinstance(spin, QSpinBox) and spin.value() == 35
    with qtbot.waitSignal(panel.property_changed) as changed:
        spin.setValue(40)
        spin.editingFinished.emit()
    assert changed.args[-2:] == ["property:value", 40]

    startup = next(document.program.all_subroutines())
    startup.statements = [Statement(text="进度条1.位置 = 滑块条1.位置")]
    project = DuiProjectGenerator(CppGenerator()).generate(document.program)
    source = "\n".join(item.content for item in project.files if item.relative_path.endswith(".cpp"))
    assert 'set_range_value("进度条1", "value", sulang::component_bridge::get_range_value("滑块条1", "value"))' in source
    assert 'type == _T("valuechanged")' in source and 'type == _T("scroll")' in source
    layout = next(item.content for item in project.files if item.relative_path == "SuDuiWindow.xml")
    assert all(f"<{tag} " in layout for tag in ("Progress", "Slider", "ScrollBar", "SuGroupBox"))
    assert 'hor="true"' in layout and 'hor="false"' in layout


# duilib 中确有发送点的通知类型；新增事件前必须先确认上游发送位置。
NOTIFY_EVIDENCE = {
    "click": "DUI_MSGTYPE_CLICK",
    "textchanged": "DUI_MSGTYPE_TEXTCHANGED",
    "itemselect": "DUI_MSGTYPE_ITEMSELECT",
    "dropdown": "DUI_MSGTYPE_DROPDOWN",
    "dropclosed": "_T(\"dropclosed\")",
    "valuechanged": "DUI_MSGTYPE_VALUECHANGED",
    "scroll": "DUI_MSGTYPE_SCROLL",
    # duilib 的 CControlUI 只更新焦点状态，从不发 setfocus/killfocus 通知；焦点事件
    # 与鼠标/键盘一样由 SDK 的 ComponentControl::DoEvent 转发 TEventUI。
    "setfocus": "UIEVENT_SETFOCUS",
    "killfocus": "UIEVENT_KILLFOCUS",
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
    "setfocus": "focus_in",
    "killfocus": "focus_out",
    "keydown": "key_down",
    "keyup": "key_up",
}
# 所有内置组件共用的交互事件：duilib 的 Notify 不覆盖这些动作，全部由 SDK 转发。
UNIFIED_INTERACTION_EVENTS = {
    "mouse_left_down", "mouse_left_up", "double_click", "mouse_right_down",
    "mouse_right_up", "mouse_move", "focus_in", "focus_out", "key_down", "key_up",
}
SDK_EXTENDED = ("dui_extended_controls.h", "dui_native_controls.h", "dui_grid.h")
DUILIB_CONTROLS = EXTENDED_CONTROL_CLASSES | {
    "Label", "Button", "Edit", "RichEdit", "CheckBox", "Option", "Combo", "List", "Container",
    "Progress", "Slider", "ScrollBar", "SuGroupBox",
}


def _component_headers() -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted(HEADERS.glob("*.h")):
        text = path.read_text(encoding="utf-8")
        if "@component " in text:
            result[path.stem] = text
    return result


def _registered_components():
    manifest = ModuleManifest.load(HEADERS.parent / "dui_controls.sulib")
    result = load_component_headers(manifest)
    assert not result.diagnostics
    return result


def test_component_interface_inheritance_resolves_ancestors_and_validates_contracts(tmp_path):
    base_header = tmp_path / "base.h"
    leaf_header = tmp_path / "controls.h"
    base_header.write_text(
        "// @component_base base\n"
        "class Base {\npublic:\n"
        "    // @name 标记\n    // @type 文本型\n    // @default \"初始值\"\n    SULANG_DUI_PROPERTY(tag);\n"
        "};\n\n"
        "// @component_base first\n"
        "// @dui_event changed textchanged none\n"
        "class First : public virtual Base {\npublic:\n"
        "    // @name 内容被改变\n    SULANG_DUI_EVENT(changed);\n};\n\n"
        "// @component_base second\n"
        "class Second : public virtual Base {\npublic:\n"
        "    // @name 清空\n    SULANG_DUI_METHOD(clear);\n};\n",
        encoding="utf-8",
    )
    source = (
        "// @component leaf\n// @name 子组件\n// @dui_control Edit\n// @dui_event clicked click none\n"
        "// @default_event changed\n"
        "class Leaf final : public First, public Second {\npublic:\n"
        "    // @name 被单击\n    SULANG_DUI_EVENT(clicked);\n};\n"
    )
    leaf_header.write_text(source, encoding="utf-8")
    manifest = ModuleManifest(id="test-inheritance", name="组件继承验证", root=tmp_path,
                              kind="component", headers=("controls.h", "base.h"))
    result = load_component_headers(manifest)
    assert not result.diagnostics
    (component,) = result.definitions
    assert component.properties == ("tag",) and dict(component.property_defaults) == {"tag": "初始值"}
    assert component.methods == ("clear",) and component.events == ("changed", "clicked")
    assert component.dui is not None
    route = component.dui.event("changed")
    assert route is not None and route.notify_type == "textchanged"

    leaf_header.write_text(source.replace(
        "    SULANG_DUI_EVENT(clicked);", "    SULANG_DUI_EVENT(clicked);\n    // @name 标记\n    SULANG_DUI_PROPERTY(tag);",
    ), encoding="utf-8")
    assert any("属性 key 重复：tag" in item for item in load_component_headers(manifest).diagnostics)
    leaf_header.write_text(source, encoding="utf-8")
    base_header.write_text(base_header.read_text(encoding="utf-8").replace("class Base {", "class Base : public First {"),
                           encoding="utf-8")
    assert any("循环引用" in item for item in load_component_headers(manifest).diagnostics)


def _sdk_section(start: str, end: str) -> str:
    text = SDK.read_text(encoding="utf-8")
    begin = text.index(start)
    finish = text.index(end, begin)
    return text[begin:finish]


def _extended_source() -> str:
    return "\n".join(SDK.with_name(name).read_text(encoding="utf-8") for name in SDK_EXTENDED)


def _sdk_property_keys() -> set[str]:
    section = _sdk_section("inline int set_property_json", "inline int call_method_json")
    source = section + SDK.read_text(encoding="utf-8") + _extended_source()
    return (
        set(re.findall(r'std::strcmp\(name, "([a-z_]+)"\)', source))
        | set(re.findall(r'\b(?:key|name) == "([a-z_]+)"', source))
    )


def _sdk_method_keys() -> set[str]:
    source = SDK.read_text(encoding="utf-8") + _extended_source()
    return set(re.findall(r'std::strcmp\(name, "([a-z_]+)"\)', source)) | set(re.findall(r'\bmethod == "([a-z_]+)"', source))


def test_build_manager_restores_bundled_component_metadata() -> None:
    from model.window_form import component_definition, reset_component_definitions

    reset_component_definitions()
    try:
        button = component_definition("button")
        assert button is not None and button.dui is None
        BuildManager._ensure_dui_component_metadata()
        button = component_definition("button")
        assert button is not None and button.dui is not None
    finally:
        ModuleLoader().discover([ROOT / "lib"])


def test_component_properties_are_implemented_by_sdk() -> None:
    implemented = _sdk_property_keys()
    problems = []
    # 几何由 SDK 的坐标映射函数统一处理。
    implemented.update({"left", "top", "width", "height"})
    for component in _registered_components().definitions:
        for prop in component.properties:
            if prop not in implemented:
                problems.append(f"{component.key}: 属性 {prop} 在 SDK 中无实现")
    assert not problems, "\n".join(problems)


def test_component_methods_are_implemented_by_sdk() -> None:
    implemented = _sdk_method_keys()
    problems = []
    for component in _registered_components().definitions:
        for method in component.methods:
            if method not in implemented:
                problems.append(f"{component.key}: 方法 {method} 在 SDK 中无实现")
    assert not problems, "\n".join(problems)


def test_component_events_match_sdk_and_duilib() -> None:
    duilib_source = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in DUILIB.rglob("*.cpp")
    )
    sdk_source = SDK.read_text(encoding="utf-8")
    problems = []
    for component in _registered_components().definitions:
        name = component.key
        declared = set(component.events)
        assert component.dui is not None
        declared_events = {key for key, _ in component.dui.events}
        if declared != declared_events:
            problems.append(f"{name}: @dui_event {declared_events} 与 SULANG_DUI_EVENT {declared} 不一致")
        for _, route in component.dui.events:
            notify = route.notify_type
            marker = NOTIFY_EVIDENCE.get(notify)
            if marker is None:
                if f'L"{notify}"' not in sdk_source + _extended_source():
                    problems.append(f"{name}: 通知类型 {notify} 未找到发送点")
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


def test_unused_properties_stay_removed() -> None:
    """组合框与列表框的字体需接入条目绘制后才能声明。"""
    headers = _component_headers()
    definitions = {item.key: item for item in _registered_components().definitions}
    for name in ("combo", "listbox"):
        component = definitions[name]
        assert not {"font_family", "font_size", "font_bold", "font_italic", "font_underline"}.intersection(component.properties)
        assert component.events[0] == "selection_changed"
        assert "items" in component.properties
    assert "SULANG_DUI_PROPERTY(alignment)" in headers["edit"], "编辑框应声明参考对齐方式"
    assert "multiline_edit" not in headers


def test_all_components_declare_unified_interaction_events() -> None:
    """可视组件继承同一组鼠标、焦点和键盘事件。"""
    headers = _component_headers()
    registered = _registered_components()
    assert not any(UNIFIED_INTERACTION_EVENTS & set(re.findall(r"SULANG_DUI_EVENT\((\w+)", text))
                   for text in headers.values())
    assert len({event.key for event in registered.events}) == len(registered.events)
    for component in registered.definitions:
        if component.key in {"timer", "common_dialog"}:
            assert not (set(component.events) & UNIFIED_INTERACTION_EVENTS)
            assert not ({"show", "hide", "set_focus"} & set(component.methods))
            continue
        assert UNIFIED_INTERACTION_EVENTS <= set(component.events)
        assert {"show", "hide"} <= set(component.methods)
        assert component.dui is not None
        assert UNIFIED_INTERACTION_EVENTS <= {key for key, route in component.dui.events if route.arguments == "none"}
    for name in ("label", "picture"):
        # CLabelUI 从不 SendNotify(DUI_MSGTYPE_CLICK)，声明 click 只会得到死事件。
        assert "SULANG_DUI_EVENT(click" not in headers[name], f"{name} 不应声明 click"


def test_generator_routes_events_for_every_xml_component() -> None:
    """凡是 XML 创建的组件，生成器都必须按控件事件通道挂接事件。"""
    from compiler.dui_generator import EVENT_SINK_CLASSES

    problems = []
    for component in _registered_components().definitions:
        assert component.dui is not None
        if (UNIFIED_INTERACTION_EVENTS & set(component.events)
                and component.dui.class_name not in EVENT_SINK_CLASSES | EXTENDED_CONTROL_CLASSES):
            problems.append(f"{component.key}: 控件 {component.dui.class_name} 未纳入事件通道")
    assert not problems, "\n".join(problems)


def test_sdk_attaches_event_sink_to_all_wrapped_controls() -> None:
    """事件挂接必须覆盖工厂包装的所有控件，而不只是按钮。

    以前 attach_event_sink 只 dynamic_cast 到 ComponentControl<CButtonUI>，
    复选框/单选框/组合框/列表框虽然已被包装也挂不上；编辑框、多行编辑、标签、
    图片框则根本没有工厂分支。
    """
    sdk = SDK.read_text(encoding="utf-8")
    assert "class ComponentEventSource" in sdk, "缺少统一的挂接基类"
    assert "public ComponentEventSource" in sdk, "ComponentControl 未继承挂接基类"
    attach = _sdk_section("inline bool attach_event_sink", "}  // namespace")
    assert "dynamic_cast<ComponentEventSource*>" in attach, "挂接仍限制在单一控件类型"
    factory = _sdk_section("class ControlFactory final", "inline bool attach_event_sink")
    for control in ("Label", "Edit", "RichEdit", "CheckBox", "Option", "Combo", "List", "Button"):
        assert f'_T("{control}")' in factory, f"工厂未接管 {control}"
    assert "new ComponentControl<DuiLib::CLabelUI>()" in factory, "标签未包装成事件源"
    assert "new EditComponentControl<DuiLib::CEditUI>()" in factory, "编辑框未包装成事件源"
    assert "new EditComponentControl<DuiLib::CRichEditUI>()" in factory, "多行编辑未包装成事件源"


def test_component_library_hides_component_loader_classes() -> None:
    """组件载体类（class CSuXxx）不能作为公开数据类型出现在符号树里。

    组件声明头里的类只是元数据载体，组件本身已在「组件」分组暴露；否则
    支持库树会多出一批与组件同名的「数据类型」，用户看到重复条目。
    """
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
    definitions = {item.key: item for item in _registered_components().definitions}
    for name in ("checkbox", "radio"):
        assert dict(definitions[name].property_defaults)["background_color"] == "#FFFFFF"


def test_radio_declares_option_group() -> None:
    """单选框必须声明选项组，否则同组单选不会互斥。"""
    text = (HEADERS / "radio.h").read_text(encoding="utf-8")
    assert "SULANG_DUI_PROPERTY(group)" in text, "单选框未声明选项组属性"
    assert '// @default "选项组1"' in text, "选项组缺少默认组名"
    assert "group" in _sdk_property_keys(), "SDK 未实现选项组属性"


def test_window_component_preserves_explicit_background() -> None:
    for kind in ("checkbox", "radio", "label"):
        component = WindowComponent(kind=kind, properties={"background_color": "#F0F0F0"})
        assert component.properties["background_color"] == "#F0F0F0"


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


def _picture_component(image: str) -> WindowComponent:
    return WindowComponent(
        id="pic1",
        kind="picture",
        name="图片框1",
        text="图片",
        properties={"image": image},
    )


def test_picture_image_property_becomes_exe_resource_reference(tmp_path: Path) -> None:
    """图片框的 image 生成成 EXE 内资源引用，不再传任何磁盘路径。"""
    ModuleLoader().discover([ROOT / "lib"])
    image = tmp_path / "resources" / "dot.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    values = dict(
        DuiProjectGenerator._component_property_values(
            COMPONENT_DEFINITION_BY_KEY["picture"], _picture_component("resources/dot.png"), tmp_path
        )
    )
    reference = str(values["image"])
    assert reference.startswith("res='SU_PIC_"), f"图片未改用 EXE 资源引用：{reference}"
    assert "restype='SUIMAGE'" in reference, f"资源类型缺失：{reference}"
    assert "resources/dot.png" not in reference, "生成值仍带磁盘路径"
    # duilib 的标签文字画在背景图之上，有图时占位文字必须清空。
    assert values["text"] == "", "图片框有图仍保留占位文字"


def test_picture_image_property_outside_project_uses_resource_name(tmp_path: Path) -> None:
    """项目外的绝对路径图片同样走资源名，不写任何项目/绝对路径。"""
    ModuleLoader().discover([ROOT / "lib"])
    external = tmp_path / "外部素材" / "标记.png"
    external.parent.mkdir(parents=True)
    external.write_bytes(b"\x89PNG\r\n\x1a\n")
    project = tmp_path / "项目"
    project.mkdir()
    values = dict(
        DuiProjectGenerator._component_property_values(
            COMPONENT_DEFINITION_BY_KEY["picture"], _picture_component(str(external)), project
        )
    )
    reference = str(values["image"])
    assert re.fullmatch(r"res='SU_PIC_[0-9A-F]{10}' restype='SUIMAGE'", reference), reference
    assert str(project) not in reference, "项目外图片仍写入项目内路径"
    assert "外部素材" not in reference, "资源名混入非 ASCII 路径"


def test_picture_image_property_without_image_keeps_text() -> None:
    """没有图片时保持占位文本，图片属性为空串。"""
    ModuleLoader().discover([ROOT / "lib"])
    values = dict(
        DuiProjectGenerator._component_property_values(
            COMPONENT_DEFINITION_BY_KEY["picture"], _picture_component(""), None
        )
    )
    assert values["image"] == ""
    assert values["text"] == "图片"


def test_generated_application_uses_exe_resource_reference(tmp_path: Path) -> None:
    """生成代码用 EXE 资源引用，.rc 里有对应的图片资源行。"""
    ModuleLoader().discover([ROOT / "lib"])
    program = create_project("window", "图片框生成检查")
    image = tmp_path / "resources" / "dot.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    program.forms[0].components = [_picture_component("resources/dot.png")]
    project = DuiProjectGenerator().generate(program, tmp_path, tmp_path / "gen")
    application = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    assert "restype='SUIMAGE'" in application, "生成代码没有传出 EXE 资源引用"
    assert "res='SU_PIC_" in application, "生成代码没有传出资源名"
    resource_script = next(
        item.content for item in project.files if item.relative_path.endswith(".rc")
    )
    match = re.search(r'(SU_PIC_[0-9A-F]{10}) SUIMAGE "(images/su_pic_[0-9a-f]{10}\.png)"', resource_script)
    assert match, f"资源脚本缺少图片资源行：{resource_script}"
    assert '"SUIMAGE"' not in resource_script, "资源类型不能加引号，否则引号会进入类型名"
    assert match.group(1).lower() in match.group(2), "资源名与落地文件名不一致"
    absolute = str(tmp_path.resolve())
    assert absolute.replace("\\", "\\\\") not in application, "生成代码仍写入项目绝对路径"
    assert absolute not in application, "生成代码仍写入项目绝对路径"
    assert absolute not in resource_script, "资源脚本仍写入项目绝对路径"


def test_sdk_resolves_picture_image_against_executable_directory() -> None:
    """代码里赋相对图片路径时，SDK 也要换成 EXE 目录下的绝对路径。"""
    sdk = SDK.read_text(encoding="utf-8")
    assert "inline std::wstring resolve_image_path" in sdk, "SDK 缺少图片路径解析"
    assert "GetModuleFileNameW" in sdk, "相对路径未按 EXE 目录解析"
    section = _sdk_section('strcmp(name, "image")', 'strcmp(name, "items")')
    assert "resolve_image_path(value)" in section, "image 属性未使用路径解析"



def test_isolated_component_definitions_restores_state_on_error() -> None:
    """组件注册表隔离上下文在异常时也能精确还原。"""
    from model.window_form import (
        ComponentDefinition,
        component_definitions,
        isolated_component_definitions,
        register_component_definition,
    )

    before = tuple(component_definitions())
    try:
        with isolated_component_definitions():
            register_component_definition(ComponentDefinition(
                key="__隔离测试临时组件__",
                display_name="临时",
                description="",
                name_prefix="临时",
                default_text="",
                default_width=1,
                default_height=1,
            ))
            assert any(item.key == "__隔离测试临时组件__" for item in component_definitions())
            raise RuntimeError("模拟异常")
    except RuntimeError:
        pass
    assert tuple(component_definitions()) == before
