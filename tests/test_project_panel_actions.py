"""项目树代码文件操作与项目菜单入口测试。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from model.ast import ModuleReference, Program, TypeDefinition, Variable
from model.project_templates import create_project
from model.resources import ProjectResource
from ui.panels import NODE_ROLE, ProjectPanel
from ui.solution_tree import build_modern_solution_tree


@pytest.mark.ui
def test_code_file_context_menu_exposes_move_action(qtbot):
    """代码文件右键菜单必须提供已接入文档事务的目录移动入口。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = Program.create_default()
    panel.refresh(program)
    code_file = program.code_files[0]
    item = panel._nodes[("code_file", code_file.id)]

    menu = panel.build_context_menu(item)

    assert "move_code_file" in [action.data() for action in menu.actions()]


@pytest.mark.ui
def test_source_folder_context_menu_contains_maintenance_commands(qtbot):
    """源码目录应支持新增、重命名、移除空目录和复制路径。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = Program.create_default()
    program.metadata["source_folders"] = ["业务"]
    program.code_files[0].relative_path = "业务/入口.su"
    panel.refresh(program)
    item = panel._nodes[("source_folder", "业务")]

    commands = set(_commands(panel.build_context_menu(item)))

    assert {
        "new_code_file",
        "new_source_folder",
        "rename_source_folder",
        "remove_source_folder",
        "copy_path",
    } <= commands


def test_modern_solution_tree_keeps_explicit_empty_source_folder():
    """项目树应保留显式创建但尚未放入文件的源码目录。"""
    program = Program.create_default()
    program.metadata["source_folders"] = ["空目录"]

    tree = build_modern_solution_tree(program)

    code_root = next(node for node in tree.children if node.kind == "sources_root")
    assert ("source_folder", "空目录") in [
        (node.kind, node.node_id) for node in code_root.children
    ]


def _commands(menu):
    return [action.data() for action in menu.actions() if action.data()]


@pytest.mark.ui
def test_program_context_menu_contains_project_build_and_run_commands(qtbot):
    """树空白区域应集中提供创建、保存、构建、运行和环境命令。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = create_project("window", "右键菜单项目")
    panel.refresh(program)

    menu = panel.build_context_menu()
    commands = _commands(menu)

    assert {
        "new_code_file",
        "new_source_folder",
        "new_subroutine",
        "new_form",
        "add_module_reference",
        "save_project",
        "check_project",
        "build_cpp",
        "rebuild_cpp",
        "clean_cpp",
        "run_project",
        "start_without_debug",
        "configure_environment",
        "refresh_project",
        "show_properties",
        "copy_name",
    } <= set(commands)

    actions = {action.data(): action for action in menu.actions() if action.data()}
    with qtbot.waitSignal(panel.node_action_requested) as signal:
        actions["save_project"].trigger()
    assert signal.args == ["save_project", "program", program.id]
    actions["copy_name"].trigger()
    assert QApplication.clipboard().text() == program.name


@pytest.mark.ui
def test_blank_area_context_menu_selects_current_project(qtbot, monkeypatch):
    """已有文件选中时，空白处右键仍以项目为上下文且不触发文件导航。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = Program.create_default()
    panel.refresh(program)
    panel.resize(360, 600)
    panel.show()
    panel.collapse_all()
    panel.select_node("sources_root", program.id)
    selected = []
    panel.node_selected.connect(lambda *args: selected.append(args))
    menu = panel.build_context_menu()
    position = panel.tree.viewport().rect().bottomRight()
    assert panel.tree.itemAt(position) is None

    with monkeypatch.context() as patch:
        patch.setattr(panel, "build_context_menu", lambda _item: menu)
        # 使用真实菜单事件循环，避免 Qt 对 exec 的绑定绕过类方法替身。
        QTimer.singleShot(0, menu.close)
        with qtbot.waitSignal(panel.context_node_selected) as signal:
            panel._show_context_menu(position)

    assert signal.args == ["program", program.id]
    assert panel.tree.currentItem() is None
    assert selected == []
    assert "save_project" in _commands(menu)
    panel.clear_project()
    assert not panel.build_context_menu().actions()


@pytest.mark.ui
def test_project_categories_are_top_level_and_support_filter_collapse_and_reveal(qtbot):
    """去掉项目父节点后，分类筛选、全部折叠和定位仍作用于正确的层级。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = Program.create_default()
    code_file = program.code_files[0]
    code_file.relative_path = "业务/入口.su"
    panel.refresh(program)
    roots = [panel.tree.topLevelItem(index) for index in range(panel.tree.topLevelItemCount())]
    assert [item.data(0, NODE_ROLE)[0] for item in roots] == [
        "windows_root", "sources_root", "resources_root", "references_root",
        "global_variables_root", "types_root", "modules_root",
    ]
    assert all(item.parent() is None for item in roots)
    assert ("program", program.id) not in panel._nodes

    panel.search.setText("业务/入口.su")
    assert [item.data(0, NODE_ROLE)[0] for item in roots if not item.isHidden()] == ["sources_root"]
    panel.collapse_action.trigger()
    assert panel.search.text() == ""
    assert all(not item.isExpanded() and not item.isHidden() for item in roots)

    panel.search.setText("没有匹配的文件")
    assert not panel.filter_hint.isHidden()
    panel.show_support_libraries()
    panel.select_node("code_file", code_file.id, reveal=True)
    assert panel.search.text() == ""
    assert panel.filter_hint.isHidden()
    assert panel.tabs.currentIndex() == panel.project_tab_index
    assert panel.tree.currentItem().data(0, NODE_ROLE) == ("code_file", code_file.id)
    assert panel._nodes[("source_folder", "业务")].isExpanded()
    assert panel._nodes[("sources_root", program.id)].isExpanded()


@pytest.mark.ui
def test_switching_project_replaces_categories_and_clears_filter(qtbot):
    """切换项目后仅保留新项目分类、文件和默认筛选状态。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    first = Program.create_default()
    second = Program.create_default()
    panel.refresh(first)
    panel.search.setText("不存在的文件")
    panel.refresh(second)

    assert panel.tree.topLevelItemCount() == 7
    assert panel.search.text() == ""
    assert panel.filter_hint.isHidden()
    assert ("sources_root", first.id) not in panel._nodes
    assert ("code_file", first.code_files[0].id) not in panel._nodes
    assert ("code_file", second.code_files[0].id) in panel._nodes
    assert not panel._nodes[("sources_root", second.id)].isExpanded()
    panel.clear_project()
    assert panel.tree.topLevelItemCount() == 0
    assert not panel._nodes


@pytest.mark.ui
@pytest.mark.parametrize(
    ("kind", "expected"),
    (
        ("windows_root", {"new_form"}),
        ("global_variables_root", {"open_declaration_file", "add_global_variable"}),
        ("types_root", {"open_declaration_file", "add_type_definition"}),
        ("resources_root", {"open_resource_editor", "add_resource"}),
        ("modules_root", {"add_module_reference"}),
    ),
)
def test_modern_solution_root_context_menus_expose_matching_commands(
    qtbot, kind, expected
):
    """项目各分类根节点应显示自身常用操作。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = create_project("window", "分类菜单项目")
    panel.refresh(program)

    commands = set(_commands(panel.build_context_menu(panel._nodes[(kind, program.id)])))

    assert expected <= commands


@pytest.mark.ui
def test_solution_leaf_context_menus_support_open_rename_delete_and_copy_path(qtbot):
    """函数、声明、窗口、资源和模块叶节点应提供常用维护命令。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = create_project("window", "叶节点菜单")
    assembly = program.assemblies[0]
    routine = assembly.subroutines[0]
    global_variable = Variable(name="标题")
    definition = TypeDefinition(name="用户信息")
    resource = ProjectResource(name="图标", path="resources/app.ico")
    reference = ModuleReference(name="公共库", path="lib/common.lib")
    assembly.global_variables.append(global_variable)
    assembly.type_definitions.append(definition)
    program.resources.append(resource)
    program.module_references.append(reference)
    panel.refresh(program)

    expected = {
        ("subroutine", routine.id): {
            "open_code_page", "new_subroutine", "rename_node", "delete_subroutine",
        },
        ("global_variable", global_variable.id): {"open_symbol", "rename_node", "delete_node"},
        ("type_definition", definition.id): {"open_symbol", "add_type_member", "rename_node", "delete_node"},
        ("form", program.forms[0].id): {"open_form_designer", "rename_node", "delete_node"},
        ("resource", resource.id): {"open_resource_editor", "rename_node", "delete_node", "copy_path"},
        ("module_reference", reference.id): {
            "configure_module_reference",
            "toggle_module_reference",
            "remove_module_reference",
            "copy_path",
        },
    }
    for key, required in expected.items():
        commands = set(_commands(panel.build_context_menu(panel._nodes[key])))
        assert required <= commands

    form_menu = panel.build_context_menu(panel._nodes[("form", program.forms[0].id)])
    delete_form = next(
        action for action in form_menu.actions() if action.data() == "delete_node"
    )
    assert not delete_form.isEnabled()
