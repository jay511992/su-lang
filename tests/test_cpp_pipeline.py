from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from compiler import BuildConfiguration, BuildManager, CppGenerator
from model import Assembly, CppEmbed, DataType, ModuleReference, Parameter, Program, Statement, Subroutine, TypeDefinition, Variable
from model.validator import ModelValidator
from state.document import ProjectDocument
from storage.project_store import ProjectStore
from storage.source_serializer import SourceSerializer
from model.project_templates import create_project, template_by_id, validate_project_name


class CppPipelineTests(unittest.TestCase):
    def test_module_references_and_embeds_round_trip_through_ast(self):
        program = Program.create_default()
        program.ensure_code_files()
        code_file = program.code_files[0]
        program.module_references.append(ModuleReference(
            name="基础库", kind="static_library", path="modules/base",
            include_dirs=["modules/base/include"], libraries=["base"],
            compile_definitions=["EIDE_BASE=1"],
        ))
        code_file.cpp_embeds.append(CppEmbed(
            name="NativeMath", content="int NativeAdd(int left, int right) { return left + right; }",
        ))
        restored = Program.from_dict(program.to_dict())
        self.assertEqual(restored.module_references[0].libraries, ["base"])
        self.assertEqual(restored.code_files[0].cpp_embeds[0].content, code_file.cpp_embeds[0].content)
        self.assertEqual(restored.to_dict(), program.to_dict())

    def test_aggregate_source_includes_cpp_embed_and_restores_file_scope(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        document.add_cpp_embed(code_file_id, "NativeAggregate", "int aggregate_value = 1;")
        source = document.read_source()
        self.assertIn("#嵌入C开始 NativeAggregate", source)
        self.assertNotIn(".嵌入C++ 开始", source)
        restored = ProjectDocument(SourceSerializer().deserialize(source))
        self.assertEqual(restored.program.code_files[0].cpp_embeds[0].name, "NativeAggregate")

    def test_cpp_embed_source_round_trip_and_missing_end_is_rejected(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        document.add_cpp_embed(code_file_id, "NativeMath", "int NativeAdd() { return 1; }")
        source = document.read_code_file_source(code_file_id)
        self.assertIn("#嵌入C开始 NativeMath", source)
        self.assertIn("#嵌入C结束", source)
        document.write_code_file_source(code_file_id, source)
        self.assertEqual(document.program.code_files[0].cpp_embeds[0].name, "NativeMath")
        broken = source.replace("#嵌入C结束", "", 1)
        with self.assertRaises(ValueError):
            SourceSerializer().deserialize(broken)

    def test_legacy_cpp_embed_markers_are_read_and_normalized_on_write(self):
        source = """.版本 2
.项目 兼容项目

.程序集 程序集1

.子程序 启动, 无返回值
调试输出（“启动”）

.嵌入C++ 开始 LegacyNative
int legacy_value = 1;
.嵌入C++ 结束
"""
        document = ProjectDocument(SourceSerializer().deserialize(source))
        code_file_id = document.program.code_files[0].id
        self.assertEqual(document.program.code_files[0].cpp_embeds[0].name, "LegacyNative")
        normalized = document.read_code_file_source(code_file_id)
        self.assertIn("#嵌入C开始 LegacyNative", normalized)
        self.assertIn("#嵌入C结束", normalized)
        self.assertNotIn(".嵌入C++ 开始", normalized)

    def test_manifest_and_sqlite_preserve_project_extensions(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        document.add_module_reference("图形库", "dynamic_library", "third_party/graphics")
        document.add_cpp_embed(code_file_id, "NativeWindow", "void NativeWindow() {}")
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "扩展项目.eproj"
            document.save(project_path)
            restored = ProjectDocument.load(project_path)
            self.assertEqual(restored.program.module_references[0].name, "图形库")
            self.assertEqual(restored.program.code_files[0].cpp_embeds[0].name, "NativeWindow")
            self.assertTrue((project_path.with_suffix(".eindex.sqlite")).exists())

    def test_cpp_generator_emits_sources_cmake_and_embedded_code(self):
        document = ProjectDocument.create_default()
        code_file_id = document.program.code_files[0].id
        document.add_cpp_embed(code_file_id, "NativeMath", "int NativeAdd(int a, int b) { return a + b; }")
        document.add_module_reference("基础库", "static_library", "modules/base")
        project = CppGenerator().generate(document.program)
        self.assertEqual(len(project.files), 1)
        self.assertIn("NativeAdd", project.files[0].content)
        self.assertIn("add_executable", project.cmake)
        self.assertIn("CMAKE_CXX_STANDARD 20", project.cmake)

    def test_cpp_generator_maps_module_paths_and_msvc_encoding(self):
        program = Program.create_default()
        program.ensure_code_files()
        program.module_references.extend([
            ModuleReference(name="本地头文件", kind="include_directory", path="third_party/include"),
            ModuleReference(name="本地库", kind="static_library", path="third_party/base.lib"),
        ])
        project = CppGenerator().generate(program)
        self.assertIn("add_compile_options(/utf-8)", project.cmake)
        self.assertIn("third_party/include", project.cmake)
        self.assertIn("third_party/base.lib", project.cmake)

    def test_cpp_generator_maps_chinese_symbols_in_expressions(self):
        parameter = Parameter(name="数量", type=DataType("整数型"))
        variable = Variable(name="总价", type=DataType("整数型"))
        routine = Subroutine(
            name="计算总价",
            return_type=DataType("整数型"),
            parameters=[parameter],
            variables=[variable],
            statements=[Statement(text="总价 ＝ 数量"), Statement(text="返回（数量）")],
        )
        program = Program(name="中文符号项目", assemblies=[Assembly(name="主程序集", subroutines=[routine])])
        program.ensure_code_files()

        generator = CppGenerator()
        project = generator.generate(program)

        content = project.files[0].content
        expected_parameter = generator._symbol(parameter)
        expected_variable = generator._symbol(variable)
        self.assertIn(f"{expected_variable} = {expected_parameter};", content)
        self.assertIn(f"return {expected_parameter};", content)
        self.assertNotIn("总价 = 数量", content)
        self.assertNotIn("return 数量", content)

    def test_cpp_generator_passes_defaults_to_startup_parameters(self):
        routine = Subroutine(
            name="启动",
            return_type=DataType("无返回值"),
            parameters=[Parameter(name="数量", type=DataType("整数型"))],
        )
        program = Program(name="启动参数项目", assemblies=[Assembly(name="主程序集", subroutines=[routine])])
        program.ensure_code_files()

        project = CppGenerator().generate(program)

        generator = CppGenerator()
        generated_parameter = generator._symbol(routine.parameters[0])
        self.assertIn("main()", project.files[0].content)
        self.assertIn("::" + generator._symbol(routine) + "(0);", project.files[0].content)
        self.assertNotIn(f"::{generator._symbol(routine)}();", project.files[0].content)

    def test_cpp_generator_shares_cross_file_types_and_function_declarations(self):
        type_definition = TypeDefinition(
            name="人员信息",
            members=[Variable(name="编号", type=DataType("整数型"))],
        )
        type_assembly = Assembly(name="类型程序集", type_definitions=[type_definition])
        business_routine = Subroutine(
            name="启动",
            parameters=[Parameter(name="item", type=DataType("人员信息", "类型程序集.人员信息", True))],
            statements=[Statement(text="返回（）")],
        )
        business_assembly = Assembly(name="业务程序集", subroutines=[business_routine])
        program = Program(name="跨文件类型项目", assemblies=[type_assembly, business_assembly])
        program.ensure_code_files()

        project = CppGenerator().generate(program)

        header = next(item for item in project.files if item.relative_path == "eide_generated_types.hpp")
        business = next(item for item in project.files if item.source_id == program.code_files[1].id)
        self.assertIn("struct", header.content)
        self.assertIn("eide_generated_types.hpp", business.content)
        self.assertIn("void", header.content)
        self.assertNotIn("eide_generated_types.hpp", project.cmake.split("add_executable", 1)[1].split(")", 1)[0])

    def test_cpp_generator_resolves_file_embed_from_project_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            native = root / "native" / "value.hpp"
            native.parent.mkdir(parents=True)
            native.write_text("#pragma once\ninline int native_value() { return 7; }\n", encoding="utf-8")

            program = Program.create_default()
            program.ensure_code_files()
            program.code_files[0].cpp_embeds.append(CppEmbed(mode="file", path="native/value.hpp"))
            generated_root = root / "generated" / "cpp"
            project = CppGenerator().generate(program, root, generated_root)

            generated = next(item for item in project.files if item.source_id == program.code_files[0].id)
            self.assertIn('#include "native/value.hpp"', generated.content)
            self.assertIn("../..", project.cmake)


    def test_build_manager_dry_run_generates_inside_project_root(self):
        document = ProjectDocument.create_default()
        document.add_cpp_embed(document.program.code_files[0].id, "Native", "int native_value = 1;")
        with tempfile.TemporaryDirectory() as directory:
            result = BuildManager().build(
                document.program,
                directory,
                BuildConfiguration(auto_toolchain=False, output_dir="generated/cpp", build_dir="build"),
                dry_run=True,
            )
            root = Path(directory).resolve()
            self.assertTrue(result.success)
            self.assertTrue(result.dry_run)
            self.assertEqual(result.command[:2], ["cmake", "--build"])
            self.assertTrue(all(root in path.resolve().parents for path in result.generated))
            self.assertTrue((root / "generated" / "cpp" / "CMakeLists.txt").exists())

    def test_validator_rejects_invalid_embed_mode(self):
        program = Program.create_default()
        program.ensure_code_files()
        program.code_files[0].cpp_embeds.append(CppEmbed(name="Bad", mode="wat"))
        issues = ModelValidator().validate(program)
        self.assertTrue(any(issue.code == "invalid_embed_mode" for issue in issues))

    def test_project_templates_emit_expected_cmake_targets(self):
        for template_id, expected in (("window", "WIN32"), ("console", "add_executable"),
                                      ("static_library", "add_library(${PROJECT_NAME} STATIC"),
                                      ("dynamic_library", "add_library(${PROJECT_NAME} SHARED"),
                                      ("module", "add_library(${PROJECT_NAME} MODULE")):
            with self.subTest(template_id=template_id):
                program = create_project(template_id, "模板项目")
                project = CppGenerator().generate(program)
                self.assertIn(expected, project.cmake)

    def test_library_templates_have_exportable_sample_and_no_entry_point(self):
        for template_id in ("dynamic_library", "static_library", "module"):
            with self.subTest(template_id=template_id):
                program = create_project(template_id, "库项目")
                project = CppGenerator().generate(program)
                source = "\n".join(item.content for item in project.files)
                self.assertIn("return", source)
                if template_id in {"dynamic_library", "module"}:
                    self.assertIn("_API", source)
                self.assertNotIn("int main()", source)
                self.assertNotIn("WinMain(", source)
                self.assertEqual(project.diagnostics, [])

    def test_window_template_contains_editable_win32_skeleton(self):
        program = create_project("window", "窗口项目")
        source = "\n".join(item.content for item in CppGenerator().generate(program).files)
        self.assertIn("EideWindowProc", source)
        self.assertIn("CreateWindowExW", source)
        self.assertIn("WinMain(", source)

    def test_template_and_project_name_validation_are_explicit(self):
        self.assertEqual(template_by_id("module").target_kind, "module")
        with self.assertRaises(ValueError):
            template_by_id("missing")
        with self.assertRaises(ValueError):
            validate_project_name("bad/name")
        with self.assertRaises(ValueError):
            create_project("console", "CON")


if __name__ == "__main__":
    unittest.main()
