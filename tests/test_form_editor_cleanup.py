"""窗体设计器清理链路：解绑事件、删除组件、清空属性和事件下拉一致性。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPalette

from compiler.dui_generator import DuiProjectGenerator
from model.ast import DataType, Statement, Subroutine
from model.project_templates import create_project
from model.window_form import WindowComponent, component_definition
from modules.loader import ModuleLoader
from state.document import ProjectDocument
from state.form_editor import FormEditor

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def builtin_components():
    """从内置支持库注册九类组件，测试结束后恢复占位定义。"""
    registry = ModuleLoader().discover([ROOT / "lib"])
    assert not registry.diagnostics
    try:
        yield registry
    finally:
        ModuleLoader().discover([])


def _editor() -> tuple[ProjectDocument, FormEditor]:
    program = create_project("window", "清理链路")
    document = ProjectDocument(program)
    return document, FormEditor(document, document.program.forms[0].id)


INTERACTION_EVENTS = (
    "mouse_left_down",
    "mouse_left_up",
    "double_click",
    "mouse_right_down",
    "mouse_right_up",
    "mouse_move",
    "focus_in",
    "focus_out",
    "key_down",
    "key_up",
)


def test_builtin_definition_matches_header_contract(builtin_components) -> None:
    label = component_definition("label")
    # 标签不发 click，但与其他组件一样提供交互十项。
    assert label is not None and tuple(label.events) == INTERACTION_EVENTS
    button = component_definition("button")
    # 按钮对齐易语言事件表：单击 + 交互十项。
    assert button is not None and tuple(button.events) == ("click", *INTERACTION_EVENTS)
    edit = component_definition("edit")
    assert edit is not None and "alignment" in edit.properties
    assert tuple(edit.events) == ("edit_spin_pressed", "text_changed", *INTERACTION_EVENTS)
    combo = component_definition("combo")
    assert combo is not None and "font_family" not in combo.properties
    assert tuple(combo.events) == ("selection_changed", "combo_opening", "combo_closed", *INTERACTION_EVENTS)
    assert component_definition("multiline_edit") is None
    assert edit.dui is not None and edit.dui.class_name == "Edit"
    assert "allow_multiline" in edit.properties


def test_label_rejects_event_binding(builtin_components) -> None:
    _document, editor = _editor()
    component_id = editor.add_component("label", 20, 20)
    with pytest.raises(ValueError):
        editor.create_event_handler(component_id, "click")


def test_clear_event_handler_prunes_auto_subroutine(builtin_components) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    handler_id, _name, changed = editor.create_event_handler(component_id, "click")
    assert changed

    assert editor.clear_event_handler(component_id, "click")
    component = editor.form.find_component(component_id)
    assert component is not None and "click" not in component.events
    assert document.program.find_subroutine(handler_id) is None


def test_clear_event_handler_keeps_user_subroutine(builtin_components) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    user_routine = Subroutine(name="业务处理", return_type=DataType("无返回值"))
    document.create_code_file("业务代码")
    document.program.assemblies[0].subroutines.append(user_routine)
    assert editor.update_component(component_id, events={"click": user_routine.id})

    assert editor.clear_event_handler(component_id, "click")
    assert document.program.find_subroutine(user_routine.id) is not None


def test_remove_component_prunes_orphan_handlers(builtin_components) -> None:
    document, editor = _editor()
    first = editor.add_component("button", 20, 20)
    second = editor.add_component("checkbox", 20, 80)
    first_handler, _a, _b = editor.create_event_handler(first, "click")
    second_handler, _c, _d = editor.create_event_handler(second, "click")

    assert editor.remove_component(first)
    assert document.program.find_subroutine(first_handler) is None
    assert document.program.find_subroutine(second_handler) is not None


def test_remove_component_keeps_shared_handler(builtin_components) -> None:
    document, editor = _editor()
    first = editor.add_component("button", 20, 20)
    second = editor.add_component("button", 20, 80)
    handler_id, _name, _changed = editor.create_event_handler(first, "click")
    assert editor.update_component(second, events={"click": handler_id})

    assert editor.remove_component(first)
    assert document.program.find_subroutine(handler_id) is not None


def test_clear_component_properties_round_trip(builtin_components) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    assert editor.update_component(component_id, text="确认", properties={"background_color": "#FF0000"})
    assert editor.update_component(component_id, text="", properties={})

    snapshot = document.program.to_dict()
    component = next(item for item in snapshot["forms"][0]["components"] if item["id"] == component_id)
    assert component["text"] == ""
    assert component["properties"] == {}


def test_generated_output_has_no_route_for_removed_binding(builtin_components, tmp_path: Path) -> None:
    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    editor.create_event_handler(component_id, "click")
    assert editor.clear_event_handler(component_id, "click")

    project = DuiProjectGenerator().generate(document.program, tmp_path, tmp_path / "generated")
    application = next(item.content for item in project.files if item.relative_path == "SuDuiApplication.cpp")
    layout = next(item.content for item in project.files if item.relative_path == "SuDuiWindow.xml")
    assert "::Notify" in application
    assert "m_pm.MessageHandler(uMsg, wParam, lParam, lResult)" in application
    assert 'type == _T("click")' not in application
    assert "<Button" in layout
    assert 'name="su_' in layout


def test_window_xml_wraps_controls_in_container(builtin_components, tmp_path: Path) -> None:
    """CDialogBuilder 只把第一个子控件当根，控件必须由容器包住才能全部挂载。"""
    document, editor = _editor()
    editor.add_component("button", 20, 20)
    editor.add_component("edit", 20, 80)

    project = DuiProjectGenerator().generate(document.program, tmp_path, tmp_path / "generated")
    layout = next(item.content for item in project.files if item.relative_path == "SuDuiWindow.xml")
    assert layout.count("<Container") == 1
    assert layout.index("<Container") < layout.index("<Button")
    assert layout.index("</Container>") > layout.index("<Button")


def test_property_editor_reflects_trimmed_contract(qtbot, builtin_components) -> None:
    """属性面板按组件显示焦点属性和可派发的事件。"""
    from ui.form_property_editor import FormPropertyEditor

    program = create_project("window", "属性面板")
    form = program.forms[0]
    form.components.append(
        WindowComponent(
            id="label_1", kind="label", name="label_1", text="标题", x=8, y=8, width=120, height=24
        )
    )
    form.components.append(
        WindowComponent(
            id="edit_1", kind="edit", name="edit_1", text="", x=8, y=40, width=160, height=28
        )
    )
    widget = FormPropertyEditor()
    qtbot.addWidget(widget)

    widget.show_node(program, "form_component", "label_1")
    assert widget.property_table.isRowHidden(widget._row_indices["component:tab_stop"])
    assert widget._active_event_names == list(INTERACTION_EVENTS)

    widget.show_node(program, "form_component", "edit_1")
    assert not widget.property_table.isRowHidden(widget._row_indices["component:tab_stop"])
    assert widget._active_event_names == ["edit_spin_pressed", "text_changed", *INTERACTION_EVENTS]


def test_button_event_dropdown_creates_and_reuses_handler(builtin_components, qtbot, monkeypatch) -> None:
    """按钮事件下拉列出 11 项，选中即创建 _组件名_事件名 并可重复跳转。"""
    from ui.form_property_editor import FormPropertyEditor

    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    assert editor.update_component(component_id, text="按钮3", name="按钮3")

    widget = FormPropertyEditor()
    qtbot.addWidget(widget)
    created: list[tuple[str, str, bool]] = []

    def on_requested(comp_id: str, event_name: str) -> None:
        created.append(editor.create_event_handler(comp_id, event_name))

    widget.event_handler_requested.connect(on_requested)

    widget.show_node(document.program, "form_component", component_id)
    combo = widget.event_binding
    assert combo is not None
    assert combo.count() == 11
    assert combo.itemText(0) == "　被单击"
    assert combo.itemData(0) == "click"
    assert combo.itemText(1) == "　鼠标左键被按下"
    assert combo.itemData(1) == "mouse_left_down"

    combo.activated[int].emit(0)
    handler_id, handler_name, changed = created[-1]
    assert changed is True
    assert handler_name == "_按钮3_被单击"
    assert document.program.find_subroutine(handler_id) is not None

    # 鼠标事件同样创建易语言风格命名的子程序。
    combo.activated[int].emit(1)
    mouse_handler_id, mouse_name, mouse_changed = created[-1]
    assert mouse_changed is True
    assert mouse_name == "_按钮3_鼠标左键被按下"
    assert document.program.find_subroutine(mouse_handler_id) is not None

    # 刷新后已绑定的项加勾，并带上对应的处理函数名。
    widget.show_node(document.program, "form_component", component_id)
    assert combo.itemText(0) == "✔ 被单击（_按钮3_被单击）"
    assert combo.itemText(1) == "✔ 鼠标左键被按下（_按钮3_鼠标左键被按下）"

    # 已绑定后再次点选同一项：复用同一子程序，不重复创建。
    with monkeypatch.context() as patch:
        def unexpected_commit(*args, **kwargs):
            pytest.fail("打开已绑定事件不应执行文档事务")

        patch.setattr(document, "commit_validated", unexpected_commit)
        combo.activated[int].emit(0)
    assert created[-1][0] == handler_id
    assert created[-1][2] is False

    # 事件下拉常驻面板底部（无标签、无分组框，不挂在滚动内容里）。
    assert combo.parent() is widget
    assert not combo.isHidden()

    # 选中窗体时列出全部窗口事件（13 项），事件下拉仍然常驻可用。
    widget.show_node(document.program, "form", document.program.forms[0].id)
    assert combo.count() == 13
    assert combo.itemData(0) == "window_create"
    assert not combo.isHidden()
    assert combo.isEnabled()


def test_picture_property_row_offers_browse_and_clear(qtbot, builtin_components) -> None:
    """图片框的「图片」属性要给路径输入框 + 浏览…/清除，而不是只能手打路径。"""
    from ui.form_property_editor import FormPropertyEditor

    program = create_project("window", "图片框图片属性")
    form = program.forms[0]
    form.components.append(
        WindowComponent(
            id="pic_1", kind="picture", name="图片框1", text="图片", x=8, y=8, width=180, height=120
        )
    )
    widget = FormPropertyEditor()
    qtbot.addWidget(widget)

    widget.show_node(program, "form_component", "pic_1")
    assert not widget._dynamic_rows["component:image"][0].isHidden()
    assert widget._image_edit.text() == ""
    assert widget._image_edit.placeholderText()

    picked: list[bool] = []
    changed: list[tuple[str, str, str, object]] = []
    widget.image_pick_requested.connect(lambda: picked.append(True))
    widget.property_changed.connect(
        lambda kind, node_id, field, value: changed.append((kind, node_id, field, value))
    )

    widget._image_pick_button.click()
    assert picked == [True], "浏览按钮没有请求选择图片"

    widget._image_edit.setText("resources/old.png")
    widget._image_clear_button.click()
    assert widget._image_edit.text() == ""
    assert changed[-1] == ("form_component", "pic_1", "property:image", "")

    # 手工输入路径仍然提交相对路径，由生成器换成绝对路径。
    widget._image_edit.setText("resources/new.png")
    widget._image_edit.editingFinished.emit()
    assert changed[-1] == ("form_component", "pic_1", "property:image", "resources/new.png")


def test_classic_property_grid_and_target_selector(qtbot, builtin_components) -> None:
    """窗体组件属性使用易语言式双列网格，顶部可切换窗体与组件。"""
    from ui.form_property_editor import FormPropertyEditor

    program = create_project("window", "经典属性栏")
    form = program.forms[0]
    form.components.append(WindowComponent(
        id="button_1", kind="button", name="按钮1", text="按钮1",
        x=12, y=16, width=120, height=88,
    ))
    widget = FormPropertyEditor()
    qtbot.addWidget(widget)
    widget.show_node(program, "form_component", "button_1")

    table = widget.property_table
    assert table.columnCount() == 2
    assert table.horizontalHeader().isHidden()
    assert table.verticalHeader().isHidden()
    assert table.cellWidget(widget._row_indices["core:name"], 1) is widget.name_edit
    assert table.cellWidget(widget._row_indices["core:x"], 1) is widget.x_spin
    assert widget._dynamic_rows["core:x"][0].text() == "左边"
    assert widget._dynamic_rows["core:y"][0].text() == "顶边"
    assert widget._component_checks["visible"].text() == "真"
    assert widget.target.count() == 2
    assert tuple(widget.target.currentData()) == ("form_component", "button_1")
    assert "按钮1" in widget.target.currentText()
    assert widget.event_binding is not None
    assert widget.event_binding.currentIndex() == -1
    assert widget.event_binding.placeholderText() == "在此处选择加入事件处理子程序"

    combos = (
        widget.target,
        widget.event_binding,
        widget._component_checks["visible"],
        widget._font_family_combo,
        *widget._form_checks.values(),
    )
    for combo in combos:
        assert "combobox-popup: 0" in combo.styleSheet()
        assert "QComboBox QAbstractItemView::item:hover:!selected" in combo.styleSheet()
        expected_bg = (
            widget._editor_settings.table_header_background
            if combo is widget.target else widget._editor_settings.table_background
        )
        expected_fg = (
            widget._editor_settings.table_header_foreground
            if combo is widget.target else widget._editor_settings.table_foreground
        )
        palette = combo.view().palette()
        assert palette.color(QPalette.ColorRole.Base).name() == expected_bg
        assert palette.color(QPalette.ColorRole.Text).name() == expected_fg
        assert palette.color(QPalette.ColorRole.Highlight).name() == widget._editor_settings.table_selection_background
        assert palette.color(QPalette.ColorRole.HighlightedText).name() == widget._editor_settings.table_selection_foreground

    selected: list[tuple[str, str]] = []
    widget.target_selected.connect(lambda kind, node_id: selected.append((kind, node_id)))
    widget.target.activated[int].emit(0)
    assert selected == [("form", form.id)]


def test_property_target_selector_synchronizes_main_window(qtbot, builtin_components) -> None:
    """属性栏对象下拉会同步打开设计器并切换项目树/属性页目标。"""
    from ui.main_window import MainWindow

    program = create_project("window", "属性栏对象切换")
    form = program.forms[0]
    form.components.append(WindowComponent(
        id="button_1", kind="button", name="按钮1", text="按钮1",
        x=12, y=16, width=120, height=32,
    ))
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument(program)
    window.refresh_project_tree()
    window.property_panel.show_node(program, "form_component", "button_1")

    window.property_panel.form_editor.target.activated[int].emit(0)

    assert window.property_panel.selection == ("form", form.id)
    assert window.property_panel.form_editor.selection == ("form", form.id)
    assert window.code_tabs.currentWidget().form_id == form.id
    window.close()


def test_button_event_opens_only_target_code(qtbot, builtin_components, monkeypatch, tmp_path) -> None:
    from ui.code_page import CodePage
    from ui.main_window import MainWindow

    document, editor = _editor()
    component = editor.add_component("button", 20, 20)
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = document
    window.current_file = tmp_path / "事件.suproj"
    window.refresh_project_tree()
    window.open_form_designer(editor.form.id)
    window.show()
    designer = window.current_form_designer()

    def unexpected_refresh():
        pytest.fail("打开事件时不应重绘窗体设计页")

    monkeypatch.setattr(designer, "refresh_from_document", unexpected_refresh)
    item = designer.canvas.items[component]
    qtbot.mouseClick(item, Qt.MouseButton.LeftButton)
    qtbot.mouseDClick(item, Qt.MouseButton.LeftButton)
    handler_id = editor.form.find_component(component).events["click"]
    page = window.code_tabs.currentWidget()
    assert isinstance(page, CodePage)
    assert page.subroutine_id == handler_id
    assert set(page.structured.blocks) == {handler_id}
    assert ("subroutine", handler_id) in window.project_panel._nodes
    body = page.structured.blocks[handler_id].body
    qtbot.waitUntil(body.hasFocus)
    assert body.textCursor().position() == 0
    qtbot.keyClicks(body, "123")
    assert body.toPlainText() == "123"
    window.open_form_designer(editor.form.id)
    designer.select_component(component)
    window.property_panel.form_editor.event_binding.activated[int].emit(0)
    qtbot.waitUntil(body.hasFocus)
    assert window.current_page().subroutine_id == handler_id
    assert editor.form.find_component(component).events["click"] == handler_id
    window.close()


def test_event_focus_scrolls_past_existing_functions(qtbot, builtin_components, tmp_path):
    from ui.main_window import MainWindow

    document, editor = _editor()
    component_id = editor.add_component("button", 20, 20)
    editor.create_event_handler(editor.form.id, "window_create")
    assembly = editor.event_assembly()
    assert assembly is not None
    assembly.subroutines.extend(
        Subroutine(name=f"Worker{i}", statements=[Statement(text="") for _ in range(25)]) for i in range(16)
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = document
    window.current_file = tmp_path / "事件.suproj"
    window.resize(1000, 800)
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.open_form_designer(editor.form.id)
    window.show()
    designer = window.current_form_designer()
    canvas = designer.canvas
    item = canvas.items[component_id]
    qtbot.mouseClick(item, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    qtbot.mouseDClick(item, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    page = window.current_page()
    body = page.structured.blocks[page.subroutine_id].body
    viewport = page.structured.viewport()
    qtbot.waitUntil(lambda: body.hasFocus() and viewport.rect().contains(
        body.viewport().mapTo(viewport, body.cursorRect().center())
    ))
    window.close()


def test_readonly_property_panel_uses_same_classic_grid(qtbot) -> None:
    """普通项目属性也使用易语言属性表标题与属性项配色。"""
    from ui.panels import PropertyPanel

    panel = PropertyPanel()
    qtbot.addWidget(panel)
    panel.display("项目", [("名称", "示例项目"), ("程序集", 2)])
    style = panel._editor_settings
    assert panel.table.horizontalHeader().isHidden()
    assert panel.table.item(0, 0).background().color().name() == style.table_header_background
    assert panel.table.item(0, 0).foreground().color().name() == style.table_header_foreground
    assert panel.table.item(0, 1).background().color().name() == style.table_background
    assert panel.table.item(0, 1).foreground().color().name() == style.table_foreground
    assert panel.table.item(0, 0).text() == "名称"
    assert panel.table.item(0, 1).text() == "示例项目"


def test_property_panel_matches_real_e_language_property_grid_colors(qtbot, builtin_components) -> None:
    """真实 5.71 黑色 CLR 的属性表标题/属性项同时驱动两种属性表。"""
    from model.e_language_colors import e_language_property_grid_colors
    from model.editor_styles import load_editor_style
    from ui.panels import PropertyPanel

    settings = load_editor_style(ROOT / "5.71黑色.clr").to_settings()
    expected = e_language_property_grid_colors(settings)
    assert expected.table_grid == "#606060"
    assert expected.table_header_foreground == "#008080"
    assert expected.table_header_background == "#1b1b1b"
    assert expected.table_foreground == "#c0c0c0"
    assert expected.table_background == "#1b1b1b"
    assert expected.table_selection_foreground == "#ff8000"
    assert expected.table_selection_background == "#606060"
    assert expected.disabled_foreground == "#606060"
    assert expected.selection_disabled_foreground == "#ff8000"
    program = create_project("window", "CLR属性栏")
    program.forms[0].components.append(WindowComponent(
        id="button_1", kind="button", name="按钮1", text="按钮1",
        x=12, y=16, width=120, height=32,
    ))
    panel = PropertyPanel()
    qtbot.addWidget(panel)
    panel.show_node(program, "form_component", "button_1")
    panel.apply_editor_settings(settings)

    editor = panel.form_editor
    assert editor._editor_settings == expected
    assert editor.target.view().palette().color(QPalette.ColorRole.Base).name() == expected.table_header_background
    assert editor.target.view().palette().color(QPalette.ColorRole.Text).name() == expected.table_header_foreground
    boolean = editor._component_checks["visible"]
    assert boolean.view().palette().color(QPalette.ColorRole.Base).name() == expected.table_background
    assert boolean.view().palette().color(QPalette.ColorRole.Text).name() == expected.table_foreground
    assert expected.table_header_background in editor._dynamic_rows["core:name"][0].styleSheet()
    assert expected.table_grid in editor.property_table.styleSheet()
    assert expected.table_selection_background in editor.property_table.styleSheet()

    name_row = editor._row_indices["core:name"]
    editor.property_table.setCurrentCell(name_row, 0)
    assert expected.table_selection_background in editor._dynamic_rows["core:name"][0].styleSheet()
    assert expected.table_selection_foreground in editor._dynamic_rows["core:name"][0].styleSheet()
    editor.x_spin.setEnabled(False)
    editor._update_row_colors()
    assert expected.disabled_foreground in editor._dynamic_rows["core:x"][0].styleSheet()
    disabled_text = boolean.view().palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
    assert disabled_text.name() == expected.disabled_foreground

    panel.display("项目", [("名称", "CLR属性栏")])
    assert panel.table.item(0, 0).background().color().name() == expected.table_header_background
    assert panel.table.item(0, 0).foreground().color().name() == expected.table_header_foreground
    assert panel.table.item(0, 1).background().color().name() == expected.table_background
    assert panel.table.item(0, 1).foreground().color().name() == expected.table_foreground
