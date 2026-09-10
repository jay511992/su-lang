from __future__ import annotations

import unittest

from compiler.build_manager import BuildConfiguration
from model import Assembly, CodeFile, CppEmbed, DataType, ModuleReference, Parameter, Program, Subroutine, TypeDefinition, Variable
from ui.solution_tree import SolutionNode, build_solution_tree


def make_solution_program() -> Program:
    startup = Subroutine(
        name="启动", parameters=[Parameter(name="标题", type=DataType("文本型"))],
        variables=[Variable(name="计数", type=DataType("整数型"))],
    )
    main = Assembly(
        name="主程序集", subroutines=[startup, Subroutine(name="计算")],
        global_variables=[Variable(name="版本", type=DataType("文本型"))],
        type_definitions=[TypeDefinition(name="配置项", members=[Variable(name="值")])],
    )
    config = Assembly(name="配置程序集", subroutines=[Subroutine(name="读取配置")])
    empty = Assembly(name="空程序集")
    return Program(name="导航测试", assemblies=[main, config, empty], code_files=[
        CodeFile(name="主代码", relative_path="Main.e", assembly_ids=[main.id],
                 cpp_embeds=[CppEmbed(name="NativeBridge", content="int native_value = 1;")]),
        CodeFile(name="配置代码", relative_path="src/config/Config10.e", assembly_ids=[config.id]),
        CodeFile(name="空代码", relative_path="src/config/Config2.e", assembly_ids=[empty.id]),
    ], module_references=[
        ModuleReference(name="基础模块", kind="project", path="modules/base.eproj"),
        ModuleReference(name="图像库", kind="static_library", path="native/image.lib", enabled=False),
    ])


def nodes_in(root: SolutionNode) -> list[SolutionNode]:
    return [root, *(node for child in root.children for node in nodes_in(child))]


class SolutionTreeTests(unittest.TestCase):
    def setUp(self):
        self.program = make_solution_program()

    def test_projection_is_read_only_and_preserves_source_order(self):
        before = self.program.to_dict()
        root = build_solution_tree(self.program)
        self.assertEqual(self.program.to_dict(), before)
        self.assertEqual([node.kind for node in root.children],
                         ["sources_root", "references_root", "generated_root", "build_root"])
        routines = next(node for node in nodes_in(root)
                        if node.key == ("subroutines", self.program.assemblies[0].id))
        self.assertEqual([node.label for node in routines.children], ["启动", "计算"])

    def test_folders_sort_before_files_with_natural_file_order(self):
        root = build_solution_tree(self.program)
        sources = root.children[0]
        self.assertEqual([node.label for node in sources.children], ["src", "Main.e"])
        folder = next(node for node in nodes_in(root) if node.key == ("source_folder", "src/config"))
        self.assertEqual([node.label for node in folder.children], ["Config2.e", "Config10.e"])
        self.assertIn("src/config/Config10.e", folder.children[1].tooltip)
        self.assertNotIn("[", folder.children[1].label)

    def test_windows_paths_share_folders_and_keep_file_ids(self):
        self.program.code_files[2].relative_path = "src\\config\\Config2.e"
        nodes = nodes_in(build_solution_tree(self.program))
        self.assertEqual(sum(node.key == ("source_folder", "src/config") for node in nodes), 1)
        file_node = next(node for node in nodes if node.key == ("code_file", self.program.code_files[2].id))
        self.assertEqual(file_node.label, "Config2.e")
        self.assertIn("src/config/config2.e", file_node.search_text)

    def test_numeric_and_unicode_directory_names_sort_without_type_errors(self):
        for code_file, directory in zip(self.program.code_files, ("１２", "src", "2")):
            code_file.relative_path = f"{directory}/main.e"
        sources = build_solution_tree(self.program).children[0]
        self.assertEqual([node.label for node in sources.children], ["2", "１２", "src"])

    def test_only_nonempty_symbol_groups_and_no_cpp_tree_nodes(self):
        nodes = nodes_in(build_solution_tree(self.program))
        keys = [node.key for node in nodes]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertNotIn(("globals", self.program.assemblies[2].id), keys)
        empty_assembly = next(node for node in nodes if node.key == ("assembly", self.program.assemblies[2].id))
        self.assertEqual(empty_assembly.children, [])
        routine = next(node for node in nodes if node.key == ("subroutine", self.program.assemblies[0].subroutines[0].id))
        self.assertEqual([node.kind for node in routine.children], ["parameters", "variables"])
        file_node = next(node for node in nodes if node.key == ("code_file", self.program.code_files[0].id))
        self.assertNotIn("cpp_embeds", {node.kind for node in nodes})
        self.assertNotIn("cpp_embed", {node.kind for node in nodes})
        self.assertEqual(file_node.children[-1].kind, "assembly")

    def test_references_group_by_kind_with_disabled_state(self):
        root = build_solution_tree(self.program)
        references = root.children[1]
        self.assertEqual([node.node_id for node in references.children], ["project", "static_library"])
        reference = references.children[1].children[0]
        self.assertTrue(reference.muted)
        self.assertIn("禁用", reference.label)
        self.assertIn("native/image.lib", reference.search_text)
        self.program.module_references.append(ModuleReference(name="扩展", kind="future_kind"))
        unknown = build_solution_tree(self.program).children[1].children[-1]
        self.assertEqual(unknown.node_id, "future_kind")
        self.assertEqual(unknown.children[0].label, "扩展")

    def test_default_expansion_stops_at_files(self):
        nodes = nodes_in(build_solution_tree(self.program))
        self.assertTrue(all(node.expanded for node in nodes if node.kind in {"program", "sources_root", "source_folder"}))
        self.assertFalse(any(node.expanded for node in nodes if node.kind not in {"program", "sources_root", "source_folder"}))

    def test_build_nodes_use_supplied_configuration(self):
        configuration = BuildConfiguration(name="Release", platform="ARM64", output_dir="out/cpp")
        root = build_solution_tree(self.program, configuration)
        self.assertEqual(root.children[-2].children[0].label, "out/cpp")
        self.assertEqual(root.children[-1].children[0].label, "Release · ARM64")

    def test_fixed_project_files_are_stable_navigation_entries(self):
        root = __import__("ui.solution_tree", fromlist=["build_modern_solution_tree"]).build_modern_solution_tree(self.program)
        nodes = nodes_in(root)
        fixed = {(node.kind, node.label) for node in nodes if node.kind == "fixed_file"}
        self.assertEqual({label for _kind, label in fixed}, {"资源.su", "全局变量.su", "数据类型.su"})
        self.assertEqual(len(fixed), 3)
        self.assertTrue(all(node.node_id.startswith(self.program.id + ":") for node in nodes if node.kind == "fixed_file"))


if __name__ == "__main__":
    unittest.main()
