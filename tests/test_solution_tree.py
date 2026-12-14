"""易语言风格项目树分类、程序集导航与代码文件定位别名测试。"""

from __future__ import annotations

from model.ast import Assembly, CodeFile, Constant, ModuleReference, Program, Subroutine
from ui.panels import NODE_ROLE, ProjectPanel
from ui.solution_tree import build_modern_solution_tree


def _program() -> Program:
    main = Assembly(name="主程序集", subroutines=[Subroutine(name="启动")])
    helper = Assembly(name="工具类", is_class=True, subroutines=[Subroutine(name="执行")])
    return Program(
        name="分类示例",
        assemblies=[main, helper],
        code_files=[
            CodeFile(name="主程序", relative_path="程序/主程序.su", assembly_ids=[main.id]),
            CodeFile(name="工具类", relative_path="类/工具类.su", assembly_ids=[helper.id]),
        ],
    )


def test_project_categories_follow_e_language_layout() -> None:
    program = _program()
    root = build_modern_solution_tree(program)
    assert [(item.label, item.kind) for item in root.children] == [
        ("窗口 (0)", "windows_root"),
        ("程序集 (1)", "assemblies_root"),
        ("类模块 (1)", "classes_root"),
        ("自定义数据类型 (0)", "types_root"),
        ("全局变量 (0)", "global_variables_root"),
        ("DLL命令 (0)", "dll_commands_root"),
        ("常量表 (0)", "constants_root"),
        ("参考 (0)", "references_root"),
        ("资源表 (0)", "resources_root"),
        ("模块引用表 (0)", "modules_root"),
        ("支持库引用 (0)", "support_libraries_root"),
        ("C++依赖 (0)", "native_dependencies_root"),
    ]

    assemblies, classes = root.children[1], root.children[2]
    assert [item.label for item in assemblies.children] == ["主程序集"]
    assert [item.label for item in assemblies.children[0].children] == ["启动"]
    assert assemblies.children[0].kind == "assembly"
    assert assemblies.children[0].node_id == program.assemblies[0].id
    assert [item.label for item in classes.children] == ["工具类"]
    assert [item.label for item in classes.children[0].children] == ["执行"]
    assert "程序/主程序.su" in assemblies.children[0].tooltip


def test_constants_table_does_not_expand_constant_nodes() -> None:
    program = _program()
    program.constants = [
        Constant(name="最大数量", value="100", is_public=True, remark="数组上限"),
        Constant(name="内部标记", value="1"),
    ]

    root = build_modern_solution_tree(program)
    constants = next(item for item in root.children if item.kind == "constants_root")

    assert constants.label == "常量表 (2)"
    assert constants.children == []
    assert "点击查看常量列表" in constants.tooltip


def test_assembly_tree_only_lists_subroutine_names() -> None:
    """项目树只做名称导航，不再展开程序集变量、类成员和参数。"""
    from model.ast import Variable

    program = _program()
    program.assemblies[0].assembly_variables = [Variable(name="计数")]
    program.assemblies[1].assembly_variables = [Variable(name="名称")]
    root = build_modern_solution_tree(program)

    assembly_node = root.children[1].children[0]
    assert [(item.label, item.kind) for item in assembly_node.children] == [
        ("启动", "subroutine"),
    ]
    class_node = root.children[2].children[0]
    assert [(item.label, item.kind) for item in class_node.children] == [
        ("执行", "subroutine"),
    ]


def test_reference_module_and_native_dependencies_are_separate() -> None:
    """参考只含项目，模块表只含 SuLang 模块，其余进入 C++依赖。"""
    program = _program()
    kinds = (
        "project", "module_library", "include_directory", "source_directory",
        "static_library", "dynamic_library", "package",
    )
    program.module_references = [ModuleReference(name=kind, kind=kind) for kind in kinds]
    program.module_references.append(
        ModuleReference(name="核心支持库", kind="static_library", module_id="sulang-core-support")
    )
    root = build_modern_solution_tree(program)
    by_kind = {item.kind: item for item in root.children}

    references = by_kind["references_root"]
    modules = by_kind["modules_root"]
    support = by_kind["support_libraries_root"]
    native = by_kind["native_dependencies_root"]
    assert references.label == "参考 (1)"
    assert modules.label == "模块引用表 (1)"
    assert support.label == "支持库引用 (1)"
    assert native.label == "C++依赖 (5)"
    assert [group.node_id for group in references.children] == ["project"]
    assert [group.node_id for group in modules.children] == ["module_library"]
    assert [group.node_id for group in support.children] == ["static_library"]
    assert support.children[0].label == "静态支持库 (1)"
    assert [group.node_id for group in native.children] == [
        "static_library", "dynamic_library", "include_directory", "source_directory", "package",
    ]
    assert all(group.kind == "native_dependency_group" for group in native.children)

    # 分类只是投影，旧清单一字不改地往返，生成器消费方式不受影响。
    restored = Program.from_dict(program.to_dict())
    assert [item.kind for item in restored.module_references] == [*kinds, "static_library"]
    assert restored.module_references[-1].module_id == "sulang-core-support"


def test_multiple_code_files_of_one_assembly_are_searchable() -> None:
    program = _program()
    shared = program.assemblies[0]
    program.code_files.append(
        CodeFile(name="主程序补充", relative_path="程序/主程序补充.su", assembly_ids=[shared.id])
    )
    root = build_modern_solution_tree(program)
    tooltip = root.children[1].children[0].tooltip
    assert "程序/主程序.su" in tooltip
    assert "程序/主程序补充.su" in tooltip


def test_code_file_key_aliases_assembly_node(qtbot) -> None:
    program = _program()
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    panel.refresh(program)

    code_file = program.code_files[0]
    assembly_item = panel._nodes[("assembly", program.assemblies[0].id)]
    assert panel._nodes[("code_file", code_file.id)] is assembly_item
    assert assembly_item.data(0, NODE_ROLE) == ("assembly", program.assemblies[0].id)

    panel.select_node("code_file", code_file.id, reveal=True)
    assert panel.tree.currentItem() is assembly_item
    panel.filter_tree("程序/主程序.su")
    assert not assembly_item.isHidden()
