from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from compiler import BuildConfiguration, CompilerConnector, ConnectorRequest, CProjectExporter, ExportProjectOptions
from converter import SourceConverter
from model import Assembly, DataType, Parameter, Program, Subroutine, TypeDefinition, Variable
from modules import ModuleLoader
from project_formats import INDEX_SUFFIX, MODULE_SUFFIX, PROJECT_SUFFIX, SOURCE_SUFFIX, index_path, is_module_path, project_path
from storage.recent_projects import RecentProjects
from state.document import ProjectDocument


class ExtensionLayerTests(unittest.TestCase):
    def test_cpp_declarations_round_trip_to_table_ast(self):
        program = Program(name="声明测试", assemblies=[Assembly(
            name="核心",
            global_variables=[Variable(name="计数", type=DataType("整数型"))],
            type_definitions=[TypeDefinition(name="点", members=[Variable(name="x", type=DataType("小数型"))])],
            subroutines=[Subroutine(
                name="计算", return_type=DataType("整数型"), is_public=True,
                parameters=[Parameter(name="值", type=DataType("整数型"), is_by_ref=True)],
                variables=[Variable(name="结果", type=DataType("整数型"))],
            )],
        )])
        program.ensure_code_files()
        program.metadata["source_format"] = "cpp"
        serializer = ProjectDocument.create_default().serializer
        source = serializer.serialize(program)
        restored = serializer.deserialize(source)
        assembly = restored.assemblies[0]
        self.assertIn("namespace 核心", source)
        self.assertIn("int 计算(int& 值)", source)
        self.assertEqual(assembly.global_variables[0].name, "计数")
        self.assertEqual(assembly.type_definitions[0].members[0].type.name, "小数型")
        self.assertTrue(assembly.subroutines[0].parameters[0].is_by_ref)

    def test_cpp_parameter_parser_accepts_reference_and_array_spacing(self):
        serializer = ProjectDocument.create_default().serializer
        source = """// SuLang source v1
namespace Core {
int f(const int& value, double & other, int values[]) {
    return 0;
}
}
"""
        routine = serializer.deserialize_cpp(source).assemblies[0].subroutines[0]
        self.assertEqual([item.name for item in routine.parameters], ["value", "other", "values"])
        self.assertTrue(routine.parameters[0].is_nullable)
        self.assertTrue(routine.parameters[0].is_by_ref)
        self.assertTrue(routine.parameters[1].is_by_ref)
        self.assertTrue(routine.parameters[2].is_array)

    def test_sulang_project_paths_are_canonical(self):
        self.assertEqual(project_path("示例" ).suffix, PROJECT_SUFFIX)
        self.assertEqual(project_path("示例.su").suffix, PROJECT_SUFFIX)
        self.assertEqual(index_path("示例.suproj").name, f"示例{INDEX_SUFFIX}")
        self.assertTrue(is_module_path(f"图形库{MODULE_SUFFIX}"))

    def test_new_sulang_project_writes_suproj_su_and_index(self):
        with tempfile.TemporaryDirectory() as directory:
            document = ProjectDocument.create_default()
            project = document.save(Path(directory) / "速语言项目.suproj")
            self.assertEqual(project.suffix, PROJECT_SUFFIX)
            self.assertTrue(project.exists())
            self.assertTrue((Path(directory) / "速语言项目.su").exists())
            self.assertTrue((Path(directory) / "速语言项目.suindex.sqlite").exists())
            self.assertTrue(all(item.relative_path.endswith(SOURCE_SUFFIX) for item in document.program.code_files))
            loaded = ProjectDocument.load(project)
            self.assertEqual(loaded.read_source(), document.read_source())

    def test_converter_reports_parse_errors_and_converts_valid_source(self):
        failed = SourceConverter().parse(".程序集 未闭合\n.子程序").diagnostics
        self.assertTrue(any(item.code == "parse_failed" for item in failed))
        result = SourceConverter().convert(Program.create_default())
        self.assertTrue(result.success)
        self.assertIsNotNone(result.project)

    def test_converter_returns_structured_diagnostics_for_invalid_inputs(self):
        converter = SourceConverter()
        invalid_source = converter.parse(None)
        self.assertFalse(invalid_source.success)
        self.assertEqual(invalid_source.diagnostics[0].code, "invalid_source")
        invalid_program = converter.convert(None)
        self.assertFalse(invalid_program.success)
        self.assertEqual(invalid_program.diagnostics[0].code, "invalid_program")

    def test_converter_reports_generation_failures(self):
        class BrokenGenerator:
            def generate(self, *args, **kwargs):
                raise OSError("输出目录不可用")

        result = SourceConverter(generator=BrokenGenerator()).convert(Program.create_default())
        self.assertFalse(result.success)
        self.assertEqual(result.diagnostics[-1].code, "generation_failed")

    def test_connector_validates_and_dry_runs_without_compiler(self):
        with tempfile.TemporaryDirectory() as directory:
            config = BuildConfiguration(auto_toolchain=False, cmake_path="missing-cmake", dry_run=True)
            request = ConnectorRequest(Path(directory), config)
            diagnostics = CompilerConnector().validate(request)
            self.assertTrue(any(item.code == "cmake_not_found" for item in diagnostics))

    def test_exporter_writes_cmake_and_build_document(self):
        with tempfile.TemporaryDirectory() as directory:
            result = CProjectExporter().export(
                Program.create_default(),
                ExportProjectOptions(Path(directory) / "cpp", target_kind="static"),
            )
            self.assertTrue((result.output_dir / "CMakeLists.txt").exists())
            self.assertTrue((result.output_dir / "BUILDING.md").exists())
            self.assertIn("add_library(${PROJECT_NAME} STATIC", (result.output_dir / "CMakeLists.txt").read_text(encoding="utf-8"))

    def test_module_loader_discovers_manifest_and_resolves_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "base").mkdir()
            (root / "graphics").mkdir()
            (root / "base" / "基础库.sumod").write_text(json.dumps({"id": "base", "name": "基础库"}), encoding="utf-8")
            (root / "graphics" / "图形库.sumod").write_text(json.dumps({"id": "graphics", "name": "图形库", "dependencies": ["base"]}), encoding="utf-8")
            registry = ModuleLoader().discover([root])
            self.assertEqual([item.id for item in registry.resolve_dependencies("graphics")], ["base", "graphics"])
            reference = registry.get("graphics").to_reference()
            self.assertEqual(reference.kind, "dynamic_library")
            self.assertEqual(reference.name, "图形库")

    def test_recent_projects_preserves_pinned_state(self):
        with tempfile.TemporaryDirectory() as directory:
            history = RecentProjects(Path(directory) / "recent.json")
            project = Path(directory) / "demo.eproj"
            history.add(project)
            history.toggle_pin(project)
            history.add(project)
            entries = history.load()
            self.assertEqual(len(entries), 1)
            self.assertTrue(entries[0]["pinned"])


if __name__ == "__main__":
    unittest.main()
