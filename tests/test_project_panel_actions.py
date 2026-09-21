"""解决方案树代码文件操作入口测试。"""

from __future__ import annotations

import pytest

from model.ast import ModuleReference, Program, TypeDefinition, Variable
from model.project_templates import create_project
from model.resources import ProjectResource
from ui.panels import ProjectPanel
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
    """现代解决方案树应保留显式创建但尚未放入文件的源码目录。"""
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
    """项目根节点应集中提供创建、保存、构建、运行和环境命令。"""
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    program = create_project("window", "右键菜单项目")
    panel.refresh(program)

    menu = panel.build_context_menu(panel._nodes[("program", program.id)])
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
        "refresh_solution",
        "show_properties",
        "copy_name",
    } <= set(commands)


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
    """现代解决方案各分类根节点应显示自身常用操作。"""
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
        ("subroutine", routine.id): {"open_code_page", "rename_node", "delete_subroutine"},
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
