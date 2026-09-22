from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from compiler.build_manager import BuildManager
from compiler.mfc_generator import MfcProjectGenerator
from model.ast import ModuleReference, Parameter, Subroutine, TypeDefinition, Variable
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from model.resources import ProjectResource
from state.document import ProjectDocument
from ui.solution_tree import build_modern_solution_tree, build_solution_tree


def test_modern_solution_tree_shows_windows_resources_and_functions_only():
    program = create_project("window", "窗口项目")
    assembly = program.assemblies[0]
    routine = next(program.all_subroutines())
    global_variable = Variable(name="应用名称")
    type_member = Variable(name="编号")
    type_definition = TypeDefinition(name="用户信息", members=[type_member])
    assembly.global_variables.append(global_variable)
    assembly.type_definitions.append(type_definition)
    program.module_references.extend([
        ModuleReference(name="公共包含目录", kind="include_directory"),
        ModuleReference(name="基础静态库", kind="static_library"),
    ])
    program.resources.append(ProjectResource(name="程序图标", kind="icon", path="resources/app.ico", resource_id="2000"))

    tree = build_modern_solution_tree(program)

    assert [node.kind for node in tree.children] == [
        "windows_root", "sources_root", "resources_root", "references_root",
        "global_variables_root", "types_root", "modules_root",
    ]
    assert tree.children[0].children[0].kind == "form"
    code_file = tree.children[1].children[0]
    assert [(node.kind, node.node_id) for node in code_file.children] == [("subroutine", routine.id)]
    assert [node.kind for node in tree.children[2].children] == ["resource"]
    assert tree.children[3].label == "引用 (1)"
    assert [(node.kind, node.node_id) for node in tree.children[4].children] == [
        ("global_variable", global_variable.id),
    ]
    assert [(node.kind, node.node_id) for node in tree.children[5].children] == [
        ("type_definition", type_definition.id),
    ]
    assert tree.children[5].children[0].children == []
    assert not any(
        node.label.endswith(".su")
        for root in (tree.children[2], tree.children[4], tree.children[5])
        for node in root.children
    )
    assert all(node.label != assembly.name for root in tree.children for node in root.children)
    assert tree.children[6].label == "模块 (1)"


def test_solution_trees_hide_blank_declaration_names_without_changing_ast():
    """空名称声明保留在表格数据中，但不投影到左侧树形。"""
    program = create_project("window", "空名称树形项目")
    assembly = program.assemblies[0]
    routine = next(program.all_subroutines())
    assembly.global_variables.extend([
        Variable(name=""),
        Variable(name="   "),
        Variable(name="有效全局变量"),
    ])
    definition = TypeDefinition(name="有效数据类型", members=[
        Variable(name=""),
        Variable(name="有效成员"),
    ])
    assembly.type_definitions.extend([
        TypeDefinition(name=""),
        TypeDefinition(name="   "),
        definition,
    ])
    routine.parameters.extend([Parameter(name=""), Parameter(name="有效参数")])
    routine.variables.extend([Variable(name=""), Variable(name="有效局部变量")])
    assembly.subroutines.extend([
        Subroutine(name=""),
        Subroutine(name="   "),
    ])
    program.resources.extend([
        ProjectResource(name=""),
        ProjectResource(name="有效资源"),
    ])
    program.module_references.extend([
        ModuleReference(name="", kind="static_library"),
        ModuleReference(name="有效模块", kind="static_library"),
    ])

    modern = build_modern_solution_tree(program)
    roots = {node.kind: node for node in modern.children}
    assert roots["global_variables_root"].label == "全局变量 (1)"
    assert [node.label for node in roots["global_variables_root"].children] == ["有效全局变量"]
    assert roots["types_root"].label == "数据类型 (1)"
    assert [node.label for node in roots["types_root"].children] == ["有效数据类型"]
    assert [node.label for node in roots["resources_root"].children] == ["有效资源"]
    assert [node.label for node in roots["modules_root"].children[0].children] == ["有效模块"]
    code_file = next(node for node in _walk_solution_nodes(roots["sources_root"])
                     if node.kind == "code_file")
    assert [node.label for node in code_file.children] == [routine.name]

    classic = build_solution_tree(program)
    classic_routine = next(node for node in _walk_solution_nodes(classic)
                           if node.kind == "subroutine" and node.node_id == routine.id)
    assert [node.label for node in classic_routine.children] == ["参数 (1)", "局部变量 (1)"]
    type_node = next(node for node in _walk_solution_nodes(classic)
                     if node.kind == "type_definition" and node.node_id == definition.id)
    assert [node.label for node in type_node.children] == ["有效成员"]
    assert len(assembly.global_variables) == 3
    assert len(assembly.type_definitions) == 3
    assert len(assembly.subroutines) == 3


def _walk_solution_nodes(root):
    for child in root.children:
        yield child
        yield from _walk_solution_nodes(child)


@pytest.mark.ui
def test_declaration_files_open_as_table_pages(qtbot, monkeypatch):
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    document = window.project_service.create(create_project("console", "声明表格项目"))
    window._activate_project_document(document)

    globals_file = document.code_file_for_kind("globals")
    types_file = document.code_file_for_kind("types")
    resources_file = document.code_file_for_kind("resources")
    assert globals_file is not None and types_file is not None and resources_file is not None

    window.open_code_file(globals_file.id)
    assert isinstance(window.code_tabs.currentWidget(), DeclarationFilePage)
    globals_page = window.code_tabs.currentWidget()
    globals_table = globals_page.tables[0]
    assert globals_table.model().section == "global_variables"
    assert globals_table.model().rowCount() == 0
    assert globals_table.accessibleName() == "全局变量表"
    assert document.program.assemblies[0].name not in [
        item.text() for item in globals_page.findChildren(QLabel)
    ]

    globals_table.setFocus()
    QTest.keyClick(globals_table, Qt.Key.Key_Return)

    assert globals_table.model().rowCount() == 1
    assert len(document.program.assemblies[0].global_variables) == 1

    editor = globals_table.cell_delegate.active_editor
    assert editor is not None
    editor.setText("标题")
    QTest.keyClick(editor, Qt.Key.Key_Return)
    qtbot.waitUntil(lambda: len(document.program.assemblies[0].global_variables) == 2)

    window.open_code_file(types_file.id)
    assert isinstance(window.code_tabs.currentWidget(), DeclarationFilePage)
    type_page = window.code_tabs.currentWidget()
    assert any(table.model().section == "type_definitions" for table in type_page.tables)
    assert document.program.assemblies[0].name not in [
        item.text() for item in type_page.findChildren(QLabel)
    ]
    type_table = next(table for table in type_page.tables if table.model().section == "type_definitions")
    assert type_table.accessibleName() == "数据类型声明表"
    assert type_table.model().rowCount() == 0

    type_table.setFocus()
    QTest.keyClick(type_table, Qt.Key.Key_Return)

    assert type_table.model().rowCount() == 1
    assert len(document.program.assemblies[0].type_definitions) == 1
    type_page.add_member()
    assert document.program.assemblies[0].type_definitions[0].members

    window.open_code_file(resources_file.id)
    assert isinstance(window.code_tabs.currentWidget(), ResourceEditorPage)
    document.dirty = False


@pytest.mark.ui
def test_data_type_declaration_page_shows_table_e_source_and_cpp_source(qtbot):
    """数据类型文件应与代码页一致提供表格、易源码和 C++ 源码视图。"""
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "数据类型三视图")
    definition = TypeDefinition(
        name="用户信息",
        members=[Variable(name="编号")],
    )
    program.assemblies[0].type_definitions.append(definition)
    document = window.project_service.create(program)
    window._activate_project_document(document)
    types_file = document.code_file_for_kind("types")
    assert types_file is not None

    window._on_node_selected("type_definition", definition.id)
    page = window.code_tabs.currentWidget()
    assert isinstance(page, DeclarationFilePage)
    assert page.mode == "table"
    assert page.table_button.isChecked()

    assert page.set_mode("e_source")
    assert page.source_editor.isReadOnly()
    assert ".数据类型 用户信息" in page.source_editor.toPlainText()
    assert ".成员 编号" in page.source_editor.toPlainText()
    assert page.source_button.isChecked()

    assert page.set_mode("cpp_source")
    assert page.cpp_source_editor.isReadOnly()
    cpp_source = page.cpp_source_editor.toPlainText()
    assert "struct 用户信息" in cpp_source
    assert "编号;" in cpp_source
    assert ".子程序" not in cpp_source
    assert page.cpp_source_button.isChecked()

    assert page.set_mode("table")
    assert page.table_button.isChecked()
    assert page.stack.currentWidget() is page.content
    document.dirty = False


@pytest.mark.ui
def test_declaration_type_dropdown_contains_enabled_support_library_types(qtbot):
    """数据类型成员下拉应显示项目已启用支持库公开的中文类型。"""
    from modules.loader import ModuleLoader
    from modules.syntax_registry import build_syntax_registry
    from ui.declaration_file_page import DeclarationFilePage

    registry = ModuleLoader().discover([Path("lib")])
    syntax_registry = build_syntax_registry(registry, ("testlib",))
    program = create_project("console", "支持库类型下拉")
    program.module_references.append(registry.get("testlib").to_reference())
    definition = TypeDefinition(name="路径", members=[Variable(name="起点")])
    program.assemblies[0].type_definitions.append(definition)
    document = ProjectDocument(program)
    types_file = document.code_file_for_kind("types")
    assert types_file is not None
    page = DeclarationFilePage(
        document,
        types_file.id,
        syntax_registry=syntax_registry,
    )
    qtbot.addWidget(page)

    member_table = next(
        table for table in page.tables if table.model().section == "members"
    )
    type_column = next(
        index
        for index, column in enumerate(member_table.model().columns)
        if column.field == "type"
    )

    assert "测试点" in member_table.model().available_types(type_column)
    assert "SuTestPoint" not in member_table.model().available_types(type_column)
    document.dirty = False


@pytest.mark.ui
def test_main_window_actions_follow_declaration_and_resource_page_capabilities(qtbot):
    """通用命令状态应与声明源码、声明表格和资源页的实际能力一致。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "页面命令状态"))
    window._activate_project_document(document)
    types_file = document.code_file_for_kind("types")
    resources_file = document.code_file_for_kind("resources")
    assert types_file is not None and resources_file is not None

    window.open_code_file(types_file.id)
    declaration = window.current_declaration_page()
    assert declaration is not None
    assert window.close_page_action.isEnabled()
    assert window.project_panel.locate_action.isEnabled()
    assert window.copy_action.isEnabled()
    assert window.cut_action.isEnabled()
    assert window.paste_action.isEnabled()
    assert not window.rename_action.isEnabled()
    assert not window.format_action.isEnabled()

    assert declaration.set_mode("cpp_source")
    assert window.close_page_action.isEnabled()
    assert window.copy_action.isEnabled()
    assert not window.cut_action.isEnabled()
    assert not window.paste_action.isEnabled()
    assert not window.rename_action.isEnabled()
    assert not window.format_action.isEnabled()

    window.open_code_file(resources_file.id)
    assert window.current_resource_editor() is not None
    resource_page = window.current_resource_editor()
    assert resource_page is not None
    assert window.close_page_action.isEnabled()
    assert window.copy_action.isEnabled()
    assert not window.cut_action.isEnabled()
    assert not window.paste_action.isEnabled()
    assert not window.rename_action.isEnabled()
    assert not window.format_action.isEnabled()
    program_resource = ProjectResource(
        name="程序图标", kind="icon", path="resources/app.ico", resource_id="2000",
    )
    document.commit("添加测试资源", lambda program: program.resources.append(program_resource))
    resource_page.refresh_from_document()
    resource_page.table.selectRow(0)
    window.copy_current()
    assert QApplication.clipboard().text() == "程序图标\t图标\t2000\tresources/app.ico\t"
    document.dirty = False


@pytest.mark.ui
def test_resource_context_menu_hides_code_only_commands(qtbot):
    """资源声明页右键菜单只保留资源和基础编辑命令。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "资源菜单测试"))
    window._activate_project_document(document)
    resources_file = document.code_file_for_kind("resources")
    assert resources_file is not None
    window.open_code_file(resources_file.id)
    page = window.current_resource_editor()
    assert page is not None

    menu = page.build_context_menu(page.table.viewport().rect().center())
    labels = [action.text() for action in menu.actions()]

    assert labels[0] == "N.新建资源\tCtrl+N"
    assert "K.编辑当前行\tShift+Enter" in labels
    assert "L.加到当前块首尾" not in labels
    assert "H.转换为 ->" not in labels
    assert "R.相对双击移动" not in labels
    assert "A.收缩" not in labels
    menu.deleteLater()
    document.dirty = False


@pytest.mark.ui
def test_solution_tree_opens_tables_parsed_from_minimal_source_files(qtbot, tmp_path):
    """项目树应显示从三个独立源码文件解析出的表格数据。"""
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("blank", "源码声明表格"))
    sources = {
        "globals": ".版本 2\n\n.全局变量 全局变量1\n",
        "types": ".版本 2\n\n.数据类型 数据类型1\n",
        "resources": ".版本 2\n\n.图片 图片1\n",
    }
    for file_kind, source in sources.items():
        code_file = document.code_file_for_kind(file_kind)
        assert code_file is not None
        path = tmp_path / code_file.relative_path
        path.write_text(source, encoding="utf-8")
        assert document.load_code_file_source(code_file.id, path)
    window._activate_project_document(document)

    window._on_node_selected("global_variables_root", document.program.id)
    globals_page = window.code_tabs.currentWidget()
    assert isinstance(globals_page, DeclarationFilePage)
    globals_table = next(table for table in globals_page.tables if table.model().section == "global_variables")
    assert globals_table.model().rowCount() == 1
    assert globals_table.model().data(globals_table.model().index(0, 0)) == "全局变量1"

    window._on_node_selected("types_root", document.program.id)
    types_page = window.code_tabs.currentWidget()
    assert isinstance(types_page, DeclarationFilePage)
    types_table = next(table for table in types_page.tables if table.model().section == "type_definitions")
    assert types_table.model().rowCount() == 1
    assert types_table.model().data(types_table.model().index(0, 0)) == "数据类型1"

    window._on_node_selected("resources_root", document.program.id)
    resources_page = window.code_tabs.currentWidget()
    assert isinstance(resources_page, ResourceEditorPage)
    assert resources_page.table.rowCount() == 1
    assert resources_page.table.item(0, 0).text() == "图片1"
    document.dirty = False


@pytest.mark.ui
def test_solution_root_nodes_open_their_own_editors(qtbot):
    from ui.code_page import CodePage
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("console", "树形路由项目"))
    window._activate_project_document(document)

    window._on_node_selected("global_variables_root", document.program.id)
    page = window.code_tabs.currentWidget()
    assert isinstance(page, DeclarationFilePage)
    assert page.code_file.file_kind == "globals"

    window._on_node_selected("types_root", document.program.id)
    page = window.code_tabs.currentWidget()
    assert isinstance(page, DeclarationFilePage)
    assert page.code_file.file_kind == "types"

    window._on_node_selected("resources_root", document.program.id)
    assert isinstance(window.code_tabs.currentWidget(), ResourceEditorPage)

    code_file = next(item for item in document.program.code_files if item.file_kind == "code")
    window._on_node_selected("code_file", code_file.id)
    assert isinstance(window.code_tabs.currentWidget(), CodePage)
    document.dirty = False


@pytest.mark.ui
def test_solution_non_editor_nodes_do_not_open_default_code_page(qtbot):
    """项目、目录和引用分组只显示信息，单击或双击都不切换编辑页。"""
    from model.ast import ModuleReference
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "树形分类项目")
    reference = ModuleReference(name="公共库", kind="static_library")
    program.module_references.append(reference)
    document = window.project_service.create(program)
    window._activate_project_document(document)
    initial_count = window.code_tabs.count()

    nodes = (
        ("program", program.id),
        ("sources_root", program.id),
        ("references_root", program.id),
        ("reference_group", "static_library"),
        ("windows_root", program.id),
        ("modules_root", program.id),
        ("module_group", "static_library"),
        ("module_reference", reference.id),
    )
    for activated in (False, True):
        for kind, node_id in nodes:
            handler = window._on_node_activated if activated else window._on_node_selected
            handler(kind, node_id)
            assert window.code_tabs.count() == initial_count
            assert window.property_panel.selection == (kind, node_id)
    document.dirty = False


@pytest.mark.ui
def test_solution_editable_nodes_use_same_single_and_double_click_routes(qtbot):
    """可编辑节点在单击和双击时都打开自身编辑器。"""
    from ui.code_page import CodePage
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("window", "树形编辑项目"))
    window._activate_project_document(document)
    program = document.program
    routine = next(program.all_subroutines())
    form = program.forms[0]
    globals_file = document.code_file_for_kind("globals")
    assert globals_file is not None

    for handler in (window._on_node_selected, window._on_node_activated):
        handler("subroutine", routine.id)
        assert isinstance(window.code_tabs.currentWidget(), CodePage)
        handler("code_file", globals_file.id)
        assert isinstance(window.code_tabs.currentWidget(), DeclarationFilePage)
        handler("resources_root", program.id)
        assert isinstance(window.code_tabs.currentWidget(), ResourceEditorPage)
        handler("form", form.id)
        assert window.current_form_designer() is not None
    document.dirty = False


@pytest.mark.ui
def test_solution_declaration_resource_and_module_items_open_without_table_selection(qtbot):
    """左侧树形点击声明和资源叶节点只打开页面，不强制选中表格行。"""
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow
    from ui.resource_editor import ResourceEditorPage

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "树形叶节点项目")
    assembly = program.assemblies[0]
    global_variable = Variable(name="应用名称")
    member = Variable(name="编号")
    definition = TypeDefinition(name="用户信息", members=[member])
    resource = ProjectResource(
        name="程序图标", kind="icon", path="resources/app.ico", resource_id="IDI_APP",
    )
    reference = ModuleReference(name="基础静态库", kind="static_library")
    assembly.global_variables.append(global_variable)
    assembly.type_definitions.append(definition)
    program.resources.append(resource)
    program.module_references.append(reference)
    document = window.project_service.create(program)
    window._activate_project_document(document)

    for kind, node_id, file_kind in (
        ("global_variable", global_variable.id, "globals"),
        ("type_definition", definition.id, "types"),
        ("type_member", member.id, "types"),
    ):
        window._on_node_selected(kind, node_id)
        page = window.code_tabs.currentWidget()
        assert isinstance(page, DeclarationFilePage)
        assert page.code_file.file_kind == file_kind
        assert page.active_table() is None

    window._on_node_selected("resource", resource.id)
    resource_page = window.code_tabs.currentWidget()
    assert isinstance(resource_page, ResourceEditorPage)
    assert resource_page.selected_resource_id() == ""

    current_widget = window.code_tabs.currentWidget()
    window._on_node_selected("module_reference", reference.id)
    assert window.code_tabs.currentWidget() is current_widget
    assert window.property_panel.selection == ("module_reference", reference.id)
    document.dirty = False


@pytest.mark.ui
@pytest.mark.parametrize(
    ("file_kind", "section", "collection"),
    (
        ("globals", "global_variables", "global_variables"),
        ("types", "type_definitions", "type_definitions"),
    ),
)
def test_blank_project_declaration_table_enter_creates_first_row(
    qtbot, file_kind, section, collection,
):
    from ui.declaration_file_page import DeclarationFilePage
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = window.project_service.create(create_project("blank", f"空白{file_kind}项目"))
    window._activate_project_document(document)
    declaration_file = document.code_file_for_kind(file_kind)
    assert declaration_file is not None

    window.open_code_file(declaration_file.id)
    page = window.code_tabs.currentWidget()
    assert isinstance(page, DeclarationFilePage)
    assert len(page.tables) == 1
    table = page.tables[0]
    assert table.model().section == section
    assert table.model().rowCount() == 0

    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Return)

    assert len(document.program.assemblies) == 1
    assert len(getattr(document.program.assemblies[0], collection)) == 1
    assert not [item for item in document.program.code_files if item.file_kind == "code"]
    assert table.model().rowCount() == 1
    document.dirty = False


def test_mfc_resource_script_and_workspace_copy_project_resources(tmp_path):
    program = create_project("window", "资源项目")
    resource_file = tmp_path / "resources" / "app.ico"
    resource_file.parent.mkdir()
    resource_file.write_bytes(b"icon")
    program.resources.append(ProjectResource(
        name="程序图标", kind="icon", path="resources/app.ico", resource_id="IDI_APP",
    ))
    generator = MfcProjectGenerator()

    header = generator._render_resource_header(program)
    script = generator._render_resource_script(program)
    manager = BuildManager()
    config = BuildConfiguration(auto_toolchain=False)
    _source_dir, build_dir = config.resolve_directories(tmp_path)
    generated = tmp_path / "generated" / "main.cpp"
    generated.parent.mkdir()
    generated.write_text("int main() {}", encoding="utf-8")
    compile_root, _sources = manager._prepare_compile_workspace(
        program, config, tmp_path, build_dir, [generated], [generated],
    )

    assert "#define IDI_APP 2000" in header
    assert 'IDI_APP ICON "resources/app.ico"' in script
    assert (compile_root / "resources" / "app.ico").read_bytes() == b"icon"


@pytest.mark.ui
def test_project_panel_refresh_restores_default_expansion_instead_of_previous_state(qtbot):
    from ui.panels import ProjectPanel

    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = create_project("console", "示例")
    panel.refresh(program)
    code_root = panel._nodes[("sources_root", program.id)]
    code_root.setExpanded(False)

    panel.refresh(program)

    assert panel._nodes[("sources_root", program.id)].isExpanded() is False
