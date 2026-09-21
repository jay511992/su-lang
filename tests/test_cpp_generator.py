import re
from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from compiler.mfc_generator import MfcProjectGenerator
from model.ast import (
    Assembly,
    CodeFile,
    CppEmbed,
    DataType,
    ModuleReference,
    Parameter,
    Program,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.flow_ast import FlowIf, build_flow_ast
from model.project_templates import create_project
from modules.manifest import ModuleManifest


def test_system_operator_calls_translate_to_cpp():
    generator = CppGenerator()
    assert generator._expression("相加（1，相乘（2，3））") == "(1 + (2 * 3))"
    assert generator._expression("等于（相除（10，2），5）") == "((10 / 2) == 5)"
    assert generator._expression("位与（值，255）") == "(值 & 255)"
    assert generator._expression("取反（等于（值，0））") == "(!(值 == 0))"


def test_expression_preserves_chinese_comma_in_strings_and_normalizes_arguments():
    generator = CppGenerator()
    assert generator._expression("自定义（1，2）") == "自定义(1, 2)"
    assert generator._expression("“甲，乙”") == '"甲，乙"'


def test_support_library_calls_render_as_cpp_expressions(tmp_path):
    support = tmp_path / "support"
    header = support / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "// @name 两数相加\nint SuTestAdd(int left, int right);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="测试支持库",
        module_id="testlib",
        path="support",
        headers=["include/sample.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text="打印输出（两数相加（1，2））")],
    )
    program = Program(
        name="demo",
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    project = CppGenerator().generate(program, tmp_path, tmp_path / "generated")
    source = next(item.content for item in project.files if item.source_id)

    assert "std::cout << SuTestAdd(1, 2) << std::endl;" in source
    assert '#include "sample.h"' in source
    assert project.diagnostics == []


def test_support_library_function_starting_with_output_keeps_full_name(tmp_path):
    """“输出”命令不能截断名称以“输出”开头的支持库函数。"""
    support = tmp_path / "support"
    header = support / "include" / "debug.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "#pragma once\n"
        "#include <string>\n"
        "// @name 输出调试文本\n"
        "void CoreDebugOutput(const std::string &value);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="核心支持库",
        module_id="core",
        path="support",
        headers=["include/debug.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text='输出调试文本 ("123456")')],
    )
    program = Program(
        name="demo",
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(
        program,
        program.code_files[0].id,
        tmp_path,
    ).content

    assert '#include "debug.h"' in source
    assert re.search(r'CoreDebugOutput\s*\("123456"\);', source)
    assert "std::cout <<" not in source
    assert "调试文本" not in source


@pytest.mark.parametrize(
    ("display_name", "cpp_name"),
    (
        ("返回值详情", "CoreReturnDetails"),
        ("输出日志", "CoreOutputLog"),
        ("打印日志", "CorePrintLog"),
        ("打印输出日志", "CorePrintOutputLog"),
        ("调试输出日志", "CoreDebugOutputLog"),
        ("等待输入日志", "CoreWaitInputLog"),
    ),
)
def test_all_system_command_prefixes_do_not_truncate_support_library_functions(
    tmp_path, display_name, cpp_name
):
    """所有系统命令前缀都必须保留同前缀支持库函数的完整名称。"""
    support = tmp_path / "support"
    header = support / "include" / "prefixes.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "#pragma once\n"
        "// @name " + display_name + "\n"
        "void " + cpp_name + "(const char *value);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="前缀测试支持库",
        module_id="prefixes",
        path="support",
        headers=["include/prefixes.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text=f'{display_name}("value")')],
    )
    program = Program(
        name="demo",
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(
        program,
        program.code_files[0].id,
        tmp_path,
    ).content

    assert '#include "prefixes.h"' in source
    assert re.search(rf'{cpp_name}\s*\("value"\);', source)
    assert display_name not in source


def test_bundled_core_support_function_mappings_and_headers_are_complete():
    """核心支持库公开函数必须映射到英文实现，并能追踪到所属头文件。"""
    root = Path(__file__).resolve().parents[1]
    manifest = ModuleManifest.load(root / "lib" / "core_support" / "core_support.sulib")
    symbols = manifest.parse_symbols()
    program = Program(
        name="核心支持库映射审计",
        module_references=[manifest.to_reference()],
    )
    generator = CppGenerator()
    generator._library_diagnostics = []

    mapping = generator._build_library_symbol_map(program, root)

    assert symbols.functions
    assert all(item.display_name for item in symbols.functions)
    assert all(mapping.get(item.display_name) == item.name for item in symbols.functions)
    assert all(
        any(item.name in names for names in generator._library_header_symbols.values())
        for item in symbols.functions
    )
    assert generator._library_diagnostics == []


def test_support_library_function_overrides_legacy_builtin_call_name(tmp_path):
    """支持库同名函数优先于已移除系统语法的兼容转换。"""
    support = tmp_path / "support"
    header = support / "include" / "math.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "#pragma once\n"
        "// @name 相加\n"
        "int LibraryAdd(int left, int right);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="数学支持库",
        module_id="math",
        path="support",
        headers=["include/math.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(
        name="_启动子程序",
        statements=[Statement(text="相加 (1, 2)")],
    )
    program = Program(
        name="demo",
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(
        program,
        program.code_files[0].id,
        tmp_path,
    ).content

    assert '#include "math.h"' in source
    assert re.search(r"LibraryAdd\s*\(1, 2\);", source)
    assert "(1 + 2);" not in source


def test_support_library_constant_requires_hash_reference_and_maps_to_cpp(tmp_path):
    """支持库常量以井号中文名引用，生成时去掉井号并映射为 C++ 名称。"""
    support = tmp_path / "support"
    header = support / "include" / "constants.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        '// @name 换行符\n#define CoreConstant004 "\\r\\n"\n',
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="核心支持库",
        module_id="core",
        path="support",
        headers=["include/constants.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(
        name="_启动子程序",
        statements=[
            Statement(text="打印输出（#换行符）"),
            Statement(text="#CoreConstant004"),
        ],
    )
    program = Program(
        name="demo",
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(
        program,
        program.code_files[0].id,
        tmp_path,
    ).content

    assert "std::cout << CoreConstant004 << std::endl;" in source
    assert "CoreConstant004;" in source
    assert "#换行符" not in source
    assert "#CoreConstant004" not in source
    assert '#include "constants.h"' in source


def test_unknown_calls_are_preserved():
    generator = CppGenerator()
    assert generator._expression("自定义函数（参数）") == "自定义函数(参数)"


def test_support_library_header_uses_include_directory_relative_name(tmp_path):
    root = tmp_path / "support"
    header = root / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text("#pragma once", encoding="utf-8")
    reference = ModuleReference(
        name="示例库",
        kind="static_library",
        path=str(root),
        include_dirs=[str(root / "include")],
        headers=[str(header)],
    )

    include_name = CppGenerator._module_header_include(reference, str(header), tmp_path)

    assert include_name == "sample.h"


def test_support_library_directory_is_not_linked_as_binary(tmp_path):
    root = tmp_path / "support"
    root.mkdir()
    reference = ModuleReference(
        name="示例库",
        kind="static_library",
        path=str(root),
        include_dirs=[str(root / "include")],
        library_dirs=[str(root / "lib")],
        libraries=["sample"],
    )
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    project = CppGenerator().generate(program, tmp_path, tmp_path / "generated")
    cmake = project.cmake

    assert f'PRIVATE "{root}"' not in cmake
    assert "target_link_directories(${PROJECT_NAME} PRIVATE" in cmake
    assert "target_link_libraries(${PROJECT_NAME} PRIVATE sample)" in cmake


def test_cmake_support_library_paths_use_forward_slashes(tmp_path):
    root = tmp_path / "support"
    reference = ModuleReference(
        name="示例库",
        kind="static_library",
        path=str(root),
        include_dirs=[str(root / "include")],
        library_dirs=[str(root / "lib")],
        libraries=["lib/sample.lib"],
    )
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    cmake = CppGenerator().generate(program, tmp_path, tmp_path / "generated").cmake

    assert str(root).replace("\\", "/") in cmake
    assert f'"{(root / "lib" / "sample.lib").as_posix()}"' in cmake
    assert str(root).replace("/", "\\") not in cmake


def test_cmake_adds_declared_support_library_sources(tmp_path):
    source = tmp_path / "support" / "src" / "sample.cpp"
    reference = ModuleReference(
        name="示例库",
        kind="static_library",
        path=str(source.parents[1]),
        sources=[str(source)],
    )
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    cmake = CppGenerator().generate(program, tmp_path, tmp_path / "generated").cmake

    assert "target_sources(${PROJECT_NAME} PRIVATE" in cmake
    assert source.as_posix() in cmake


def test_cmake_relative_module_paths_are_not_duplicated(tmp_path):
    reference = ModuleReference(
        name="相对库",
        kind="static_library",
        path="support",
        include_dirs=["include"],
        sources=["src/sample.cpp"],
    )
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    cmake = CppGenerator().generate(program, tmp_path, tmp_path / "generated").cmake

    assert f'"{(tmp_path / "support" / "include").as_posix()}"' in cmake
    assert f'"{(tmp_path / "support" / "src" / "sample.cpp").as_posix()}"' in cmake
    assert '"support/support' not in cmake


def test_cmake_cross_drive_export_uses_absolute_project_include(monkeypatch, tmp_path):
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
    )
    program.ensure_code_files()

    def fail_relpath(_path, _start):
        raise ValueError("cross drive")

    monkeypatch.setattr("compiler.cpp_generator.os.path.relpath", fail_relpath)
    project = CppGenerator().generate(program, tmp_path, tmp_path / "generated")

    assert f'PRIVATE "{tmp_path.as_posix()}"' in project.cmake


def test_cmake_quotes_valid_compile_definition(tmp_path):
    reference = ModuleReference(
        name="示例库",
        compile_definitions=["SAMPLE_VERSION=1.2.0"],
    )
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    cmake = CppGenerator().generate(program, tmp_path, tmp_path / "generated").cmake

    assert 'target_compile_definitions(${PROJECT_NAME} PRIVATE "SAMPLE_VERSION=1.2.0")' in cmake


@pytest.mark.parametrize(
    "reference",
    [
        ModuleReference(name="宏注入", compile_definitions=["VALUE=1\nmessage(FATAL_ERROR injected)"]),
        ModuleReference(name="库注入", libraries=["sample) message(FATAL_ERROR injected)"]),
        ModuleReference(name="包注入", kind="package", path="Pkg) message(FATAL_ERROR injected)"),
    ],
)
def test_cmake_rejects_unsafe_module_build_fields(tmp_path, reference):
    program = Program(
        name="示例",
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[reference],
    )
    program.ensure_code_files()

    with pytest.raises(ValueError, match="编译宏|链接库名|CMake 包名"):
        CppGenerator().generate(program, tmp_path, tmp_path / "generated")


def test_extended_numeric_operators_translate_to_cpp():
    generator = CppGenerator()
    assert "std::floor" in generator._expression("整除（7，2）")
    assert "std::fmod" in generator._expression("求余数（7，2）")
    assert "std::round" in generator._expression("四舍五入（1.25，1）")
    assert "std::isfinite" in generator._expression("是否运算正确（值）")
    assert "std::rand" in generator._expression("取随机数（1，3）")
    assert "0xFFFF" in generator._expression("合并整数（低，高）")
    assert "0xFF" in generator._expression("合并短整数（低，高）")


def test_else_if_renders_as_one_cpp_conditional_chain():
    flow = build_flow_ast([
        Statement(text="如果（第一）"),
        Statement(text="否则如果（第二）"),
        Statement(text="否则（）"),
        Statement(text="如果结束（）"),
    ])
    assert isinstance(flow.nodes[0], FlowIf)

    rendered = CppGenerator()._render_if_chain(flow.nodes[0], 1)

    assert any("} else if (第二) {" in line for line in rendered)
    assert any("} else {" in line for line in rendered)


def test_generate_reuses_flow_ast_for_diagnostics_and_rendering(monkeypatch):
    """流程 AST 在诊断和渲染之间只构建一次，避免大型项目重复解析。"""
    import compiler.cpp_generator as generator_module

    original = generator_module.build_flow_ast
    calls = 0

    def counted(statements):
        nonlocal calls
        calls += 1
        return original(statements)

    monkeypatch.setattr(generator_module, "build_flow_ast", counted)
    program = Program(assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])])
    program.ensure_code_files()

    CppGenerator().generate(program)

    assert calls == 1


def test_cpp_project_rejects_all_invalid_paths_before_writing(tmp_path):
    project = CppProject("demo", [
        GeneratedCppFile("valid.cpp", "valid"),
        GeneratedCppFile("../outside.cpp", "unsafe"),
    ])

    with pytest.raises(ValueError, match="超出输出目录"):
        project.write_to(tmp_path / "generated")

    assert not (tmp_path / "generated" / "valid.cpp").exists()
    assert not (tmp_path / "outside.cpp").exists()


@pytest.mark.parametrize("paths", [("same.cpp", "same.cpp"), ("a/../same.cpp", "same.cpp")])
def test_cpp_project_rejects_duplicate_output_paths(tmp_path, paths):
    project = CppProject("demo", [GeneratedCppFile(path, path) for path in paths])

    with pytest.raises(ValueError, match="重复"):
        project.write_to(tmp_path / "generated")


def test_generated_paths_are_portable_unique_and_cpp_suffixed():
    first = Assembly(name="第一")
    second = Assembly(name="第二")
    program = Program(
        assemblies=[first, second],
        code_files=[
            CodeFile(id="文件一", name="第一", relative_path="中文目录/源码.su", assembly_ids=[first.id]),
            CodeFile(id="文件二", name="第二", relative_path="ascii/main.e", assembly_ids=[second.id]),
        ],
    )

    project = CppGenerator().generate(program)
    source_paths = [item.relative_path for item in project.files if item.source_id]

    assert len(source_paths) == len(set(source_paths)) == 2
    assert all(Path(path).suffix == ".cpp" for path in source_paths)
    assert all(all(ord(character) < 128 for character in path) for path in source_paths)


def test_startup_parameters_use_mutable_default_storage():
    startup = Subroutine(
        name="_启动子程序",
        parameters=[
            Parameter(name="引用", type=DataType("整数型"), is_by_ref=True),
            Parameter(name="数组", type=DataType("文本型"), is_by_ref=True, is_array=True),
        ],
    )
    program = Program(assemblies=[Assembly(subroutines=[startup])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert "int su_arg_0{};" in source
    assert "std::vector<std::string> su_arg_1{};" in source
    assert "(su_arg_0, su_arg_1);" in source


def test_startup_subroutine_maps_to_console_main():
    """控制台可执行项目把唯一的 _启动子程序转换为 main 入口。"""
    startup = Subroutine(name="_启动子程序", statements=[Statement(text="打印输出（“已启动”）")])
    program = Program(
        assemblies=[Assembly(name="主程序集", subroutines=[startup])],
        metadata={"target_kind": "executable", "subsystem": "console"},
    )
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert project.diagnostics == []
    assert "int main() {" in source
    assert "主程序集::_启动子程序();" in source
    assert "SetConsoleOutputCP(CP_UTF8);" in source
    assert "#include <windows.h>" in source


def test_startup_subroutine_maps_to_windows_entry():
    """Windows 窗口项目把唯一的 _启动子程序转换为 WinMain 入口。"""
    startup = Subroutine(name="_启动子程序")
    program = Program(
        assemblies=[Assembly(name="主程序集", subroutines=[startup])],
        metadata={"target_kind": "executable", "subsystem": "windows"},
    )
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert project.diagnostics == []
    assert "int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR, int) {" in source
    assert "主程序集::_启动子程序();" in source
    assert "int main()" not in source
    assert "add_executable(${PROJECT_NAME} WIN32" in project.cmake
    assert "target_link_libraries(${PROJECT_NAME} PRIVATE user32)" in project.cmake


def test_plain_start_function_is_not_treated_as_project_entry():
    """普通“启动”函数不是系统入口，入口名称必须精确为 _启动子程序。"""
    program = Program(assemblies=[Assembly(subroutines=[Subroutine(name="启动")])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert "int main()" not in source
    assert any("_启动子程序" in item for item in project.diagnostics)


def test_multiple_startup_subroutines_block_automatic_entry():
    """多个 _启动子程序 无法确定默认入口，生成诊断且不产生 main。"""
    first = Assembly(name="第一程序集", subroutines=[Subroutine(name="_启动子程序")])
    second = Assembly(name="第二程序集", subroutines=[Subroutine(name="_启动子程序")])
    program = Program(assemblies=[first, second])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    sources = "\n".join(item.content for item in project.files if item.source_id)

    assert "int main()" not in sources
    assert any("多个“_启动子程序”" in item for item in project.diagnostics)


def test_window_template_uses_startup_entry_without_builtin_message_box():
    """窗口模板由 MFC 封装入口，不再把旧 Win32 消息循环嵌入 .su。"""
    from modules.loader import ModuleLoader

    ModuleLoader().discover([Path("lib")])
    program = create_project("window", "窗口示例")

    project = MfcProjectGenerator().generate(program)
    source = next(item.content for item in project.files if item.relative_path == "SuMfcApplication.cpp")

    assert project.diagnostics == []
    assert "class SuApplication final : public CWinApp" in source
    assert "SuFrame_" in source
    assert "信息框(" not in source


def test_structured_flow_combination_renders_clean_cpp_and_source_mappings():
    statements = [
        Statement(text="计次循环首（相加（1，2），计数）"),
        Statement(text="    如果（等于（计数，2））"),
        Statement(text="        到循环尾（）"),
        Statement(text="    否则（）"),
        Statement(text="        打印输出（计数）"),
        Statement(text="    如果结束（）"),
        Statement(text="计次循环尾（）"),
        Statement(text="变量循环首（3，1，-1，计数）"),
        Statement(text="    如果（等于（计数，2））"),
        Statement(text="        跳出循环（）"),
        Statement(text="    如果结束（）"),
        Statement(text="变量循环尾（）"),
        Statement(text="循环判断首（）"),
        Statement(text="    计数 ＝ 计数 - 1"),
        Statement(text="循环判断尾（大于（计数，0））"),
        Statement(text="返回（）"),
    ]
    routine = Subroutine(
        name="_启动子程序",
        variables=[Variable(name="计数", type=DataType("整数型"))],
        statements=statements,
    )
    program = Program(assemblies=[Assembly(subroutines=[routine])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    generated = next(item for item in project.files if item.source_id)
    source = generated.content

    assert project.diagnostics == []
    assert "< ((1 + 2));" in source
    assert "if ((" in source and " == 2)" in source
    assert "continue;" in source
    assert "} else {" in source
    assert "+= (-1))" in source
    assert "break;" in source
    assert "do {" in source
    assert "} while ((" in source and " > 0));" in source
    assert "return;" in source
    assert "EIDE_SOURCE" not in source
    assert "__EIDE_INTERNAL_SOURCE_MARKER" not in source
    mapped = {item.node_id: item for item in generated.source_mappings}
    generated_lines = source.splitlines()
    # 分支与尾部仅控制结构，本身没有可停靠的 C++ 语句；其余可执行节点必须可映射。
    for statement in (statements[index] for index in (0, 1, 2, 4, 7, 8, 9, 12, 13, 15)):
        mapping = mapped[statement.id]
        assert mapping.source_file_id == program.code_files[0].id
        assert generated_lines[mapping.generated_line - 1].strip()


def test_e_source_output_alias_and_equality_condition_generate_cpp():
    """易源码的“输出”和单等号条件应生成可用 C++，字符串内容保持原样。"""
    statements = [
        Statement(text='.如果 (变量1 ＝ “a=b”)'),
        Statement(text='    输出 (“命中”)'),
        Statement(text='.如果结束'),
    ]
    routine = Subroutine(
        name="检查",
        variables=[Variable(name="变量1", type=DataType("文本型"))],
        statements=statements,
    )
    program = Program(assemblies=[Assembly(subroutines=[routine])])
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(program, program.code_files[0].id).content

    assert 'if (变量1 == "a=b") {' in source
    assert 'std::cout << "命中" << std::endl;' in source


def test_embedded_cpp_main_suppresses_generated_main():
    program = Program(assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])])
    program.ensure_code_files()
    program.code_files[0].cpp_embeds = [CppEmbed(content="int main() { return 0; }")]

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert project.diagnostics == []
    assert source.count("int main()") == 1


def test_invalid_flow_is_diagnostic_and_not_silently_buildable():
    statement = Statement(text="跳出循环（）")
    program = Program(assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序", statements=[statement])])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)

    assert any("break_outside_loop" in item for item in project.diagnostics)


def test_judge_flow_generates_if_else_if_without_blocking_build():
    """判断流程生成互斥条件链，不再产生 unsupported_flow 构建诊断。"""
    statements = [
        Statement(text="判断（等于（值，1））"),
        Statement(text="    打印输出（“一”）"),
        Statement(text="判断（等于（值，2））"),
        Statement(text="    打印输出（“二”）"),
        Statement(text="判断尾（）"),
    ]
    startup = Subroutine(
        name="_启动子程序",
        variables=[Variable(name="值", type=DataType("整数型"))],
        statements=statements,
    )
    program = Program(assemblies=[Assembly(subroutines=[startup])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    generated = next(item for item in project.files if item.source_id)

    assert project.diagnostics == []
    assert "if ((值 == 1)) {" in generated.content
    assert "else if ((值 == 2)) {" in generated.content
    assert "unsupported_flow" not in generated.content
    assert "EIDE_FLOW_UNSUPPORTED" not in generated.content
    mapped_ids = {item.node_id for item in generated.source_mappings}
    assert statements[0].id in mapped_ids
    assert statements[2].id in mapped_ids


def test_judge_flow_without_tail_closes_before_following_instruction():
    """省略判断尾不阻止构建，后续同层代码生成在条件链外。"""
    startup = Subroutine(
        name="_启动子程序",
        variables=[Variable(name="值", type=DataType("整数型"))],
        statements=[
            Statement(text="判断（等于（值，1））"),
            Statement(text="    打印输出（“一”）"),
            Statement(text="判断（等于（值，2））"),
            Statement(text="    打印输出（“二”）"),
            Statement(text="打印输出（“完成”）"),
        ],
    )
    program = Program(assemblies=[Assembly(subroutines=[startup])])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    source = next(item.content for item in project.files if item.source_id)

    assert project.diagnostics == []
    assert "if ((值 == 1)) {" in source
    assert "else if ((值 == 2)) {" in source
    assert re.search(r'}\s*\n\s*std::cout << "完成" << std::endl;', source)


def test_generate_code_file_only_builds_selected_file_flow_ast(monkeypatch):
    """C 源码预览只解析当前文件，不遍历项目中的其他 .su。"""
    import compiler.cpp_generator as generator_module

    first_routine = Subroutine(name="第一函数")
    second_routine = Subroutine(name="第二函数")
    first = Assembly(name="第一程序集", subroutines=[first_routine])
    second = Assembly(name="第二程序集", subroutines=[second_routine])
    first_file = CodeFile(name="第一", relative_path="first.su", assembly_ids=[first.id])
    second_file = CodeFile(name="第二", relative_path="second.su", assembly_ids=[second.id])
    program = Program(
        name="示例",
        assemblies=[first, second],
        code_files=[first_file, second_file],
    )
    original = generator_module.build_flow_ast
    calls = 0

    def counted(statements):
        nonlocal calls
        calls += 1
        return original(statements)

    monkeypatch.setattr(generator_module, "build_flow_ast", counted)

    generated = CppGenerator().generate_code_file(program, first_file.id)

    assert calls == 1
    assert "namespace 第一程序集" in generated.content
    assert "第一函数" in generated.content
    assert "第二函数" not in generated.content


def test_generated_cpp_preserves_readable_source_symbol_names():
    """函数、参数、局部变量和全局变量不再转换成哈希短名。"""
    routine = Subroutine(
        name="计算总数",
        parameters=[Parameter(name="输入值", type=DataType("整数型"))],
        variables=[Variable(name="结果", type=DataType("整数型"))],
        statements=[Statement(text="结果 ＝ 输入值"), Statement(text="返回（结果）")],
        return_type=DataType("整数型"),
    )
    assembly = Assembly(
        name="业务逻辑",
        global_variables=[Variable(name="总次数", type=DataType("整数型"))],
        subroutines=[routine],
    )
    program = Program(name="示例", assemblies=[assembly])
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(program, program.code_files[0].id).content

    assert "namespace 业务逻辑" in source
    assert "int 总次数;" in source
    assert "int 计算总数(int 输入值)" in source
    assert "int 结果;" in source
    assert "结果 = 输入值;" in source
    assert "return 结果;" in source
    assert not re.search(r"\bsu_[0-9a-f]{6}\b", source)


def test_readable_symbols_only_add_suffix_for_same_scope_conflicts():
    """不同函数可复用变量名，同一作用域冲突时才追加数字。"""
    first = Subroutine(
        name="处理",
        parameters=[Parameter(name="值"), Parameter(name="值")],
        variables=[Variable(name="结果")],
    )
    second = Subroutine(
        name="处理",
        parameters=[Parameter(name="值")],
        variables=[Variable(name="结果")],
    )
    program = Program(assemblies=[Assembly(name="模块", subroutines=[first, second])])
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(program, program.code_files[0].id).content

    assert "处理(std::any 值, std::any 值_2)" in source
    assert "处理_2(std::any 值)" in source
    assert source.count("std::any 结果;") == 2


def test_full_generation_can_hash_source_symbols_for_build():
    """完整项目生成支持按稳定 ID 哈希程序集、函数、参数和变量。"""
    parameter = Parameter(name="输入值", type=DataType("整数型"))
    local = Variable(name="结果", type=DataType("整数型"))
    global_variable = Variable(name="总次数", type=DataType("整数型"))
    routine = Subroutine(
        name="计算总数",
        parameters=[parameter],
        variables=[local],
        statements=[Statement(text="结果 ＝ 输入值"), Statement(text="返回（结果）")],
        return_type=DataType("整数型"),
    )
    assembly = Assembly(
        name="业务逻辑",
        global_variables=[global_variable],
        subroutines=[routine],
    )
    program = Program(
        name="示例",
        assemblies=[assembly],
        metadata={"target_kind": "static"},
    )
    program.ensure_code_files()
    generator = CppGenerator()

    source = next(
        item.content
        for item in generator.generate(program, symbol_mode="hashed").files
        if item.source_id
    )

    assembly_symbol = generator._short_symbol(assembly.id)
    routine_symbol = generator._short_symbol(routine.id)
    parameter_symbol = generator._short_symbol(parameter.id)
    local_symbol = generator._short_symbol(local.id)
    global_symbol = generator._short_symbol(global_variable.id)
    assert f"namespace {assembly_symbol}" in source
    assert f"int {global_symbol};" in source
    assert f"int {routine_symbol}(int {parameter_symbol})" in source
    assert f"int {local_symbol};" in source
    assert f"{local_symbol} = {parameter_symbol};" in source
    assert f"return {local_symbol};" in source
    assert "计算总数" not in source
    assert "输入值" not in source
    assert "结果" not in source


def test_code_file_only_includes_used_support_library_header(tmp_path):
    """每个 C++ 文件只包含其中实际调用的支持库头文件。"""
    support = tmp_path / "support" / "include"
    support.mkdir(parents=True)
    (support / "math.h").write_text(
        "// @name 两数相加\nint SuAdd(int left, int right);\n",
        encoding="utf-8",
    )
    (support / "text.h").write_text(
        "// @name 转换文本\nconst char* SuText(int value);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="示例库",
        path="support",
        headers=["include/math.h", "include/text.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(name="执行", statements=[Statement(text="两数相加（1，2）")])
    program = Program(
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(
        program,
        program.code_files[0].id,
        tmp_path,
        tmp_path / "generated",
    ).content

    assert '#include "math.h"' in source
    assert '#include "text.h"' not in source


def test_direct_cpp_library_symbol_also_selects_its_header(tmp_path):
    """直接使用头文件导出名时也能自动检测对应头文件。"""
    header = tmp_path / "support" / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text("int SuDirect(int value);\n", encoding="utf-8")
    reference = ModuleReference(
        name="示例库",
        path="support",
        headers=["include/sample.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(name="执行", statements=[Statement(text="SuDirect（1）")])
    program = Program(
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(program, program.code_files[0].id, tmp_path).content

    assert '#include "sample.h"' in source


def test_support_library_type_maps_in_declarations_and_includes_header(tmp_path):
    """支持库中文类型用于变量和成员时应转换为 C++ 类型并自动包含头文件。"""
    header = tmp_path / "support" / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "// @name 测试点\nstruct SuTestPoint { int x; int y; };\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="示例库",
        module_id="sample",
        path="support",
        headers=["include/sample.h"],
        include_dirs=["include"],
    )
    definition = TypeDefinition(
        name="轨迹",
        members=[Variable(name="起点", type=DataType("测试点"))],
    )
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(name="当前位置", type=DataType("测试点"))],
        type_definitions=[definition],
        subroutines=[Subroutine(name="执行")],
    )
    program = Program(assemblies=[assembly], module_references=[reference])
    program.ensure_code_files()

    project = CppGenerator().generate(program, tmp_path, tmp_path / "generated")
    header_source = next(
        item.content for item in project.files
        if item.relative_path == "eide_generated_types.hpp"
    )
    cpp_source = next(item.content for item in project.files if item.source_id)

    assert '#include "sample.h"' in header_source
    assert '#include "sample.h"' not in cpp_source
    assert "SuTestPoint 起点;" in header_source
    assert "SuTestPoint 当前位置;" in cpp_source
    assert "EideType_" not in header_source
    assert "EideType_" not in cpp_source


def test_global_declaration_preview_includes_generated_project_types_header():
    """全局变量预览引用项目自定义类型时应包含公共类型头。"""
    definition = TypeDefinition(name="用户信息")
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(
            name="当前用户",
            type=DataType("用户信息", "主程序集.用户信息", True),
        )],
        type_definitions=[definition],
        subroutines=[Subroutine(name="执行")],
    )
    program = Program(
        assemblies=[assembly],
        metadata={"split_declaration_files": True},
    )
    program.ensure_code_files()
    globals_file = next(item for item in program.code_files if item.file_kind == "globals")
    types_file = next(item for item in program.code_files if item.file_kind == "types")

    globals_source = CppGenerator().generate_declaration_file(
        program,
        globals_file.id,
    ).content
    types_source = CppGenerator().generate_declaration_file(
        program,
        types_file.id,
    ).content

    assert '#include "eide_generated_types.hpp"' in globals_source
    assert "主程序集::用户信息 当前用户;" in globals_source
    assert '#include "eide_generated_types.hpp"' not in types_source


def test_project_type_takes_precedence_over_same_named_support_library_type(tmp_path):
    """项目自定义类型与支持库显示名相同时，应解析为当前项目类型。"""
    header = tmp_path / "support" / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "// @name 记录\nstruct LibraryRecord { int value; };\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="示例库",
        path="support",
        headers=["include/sample.h"],
        include_dirs=["include"],
    )
    definition = TypeDefinition(name="记录")
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(name="当前记录", type=DataType("记录", "主程序集.记录", True))],
        type_definitions=[definition],
        subroutines=[Subroutine(name="执行")],
    )
    program = Program(assemblies=[assembly], module_references=[reference])
    program.ensure_code_files()

    source = next(
        item.content
        for item in CppGenerator().generate(program, tmp_path).files
        if item.source_id
    )

    assert "主程序集::记录 当前记录;" in source
    assert "LibraryRecord 当前记录;" not in source


def test_generator_reuse_does_not_keep_previous_shared_header_includes(tmp_path):
    """同一生成器连续生成项目时，公共头文件依赖不能串到下一个项目。"""
    header = tmp_path / "support" / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "// @name 测试点\nstruct SuTestPoint { int x; };\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="示例库",
        path="support",
        headers=["include/sample.h"],
        include_dirs=["include"],
    )
    first = Program(
        assemblies=[Assembly(
            name="第一程序集",
            type_definitions=[TypeDefinition(
                name="路径",
                members=[Variable(name="点", type=DataType("测试点"))],
            )],
            subroutines=[Subroutine(name="执行")],
        )],
        module_references=[reference],
    )
    second = Program(
        assemblies=[Assembly(
            name="第二程序集",
            type_definitions=[TypeDefinition(name="本地类型")],
            subroutines=[Subroutine(name="执行")],
        )],
    )
    first.ensure_code_files()
    second.ensure_code_files()
    generator = CppGenerator()

    first_header = next(
        item.content for item in generator.generate(first, tmp_path).files
        if item.relative_path == "eide_generated_types.hpp"
    )
    second_header = next(
        item.content for item in generator.generate(second, tmp_path).files
        if item.relative_path == "eide_generated_types.hpp"
    )

    assert '#include "sample.h"' in first_header
    assert '#include "sample.h"' not in second_header


def test_message_box_without_support_library_stays_a_plain_call():
    """未引用支持库时不再为信息框注入内置 Windows 实现。"""
    plain = Program(assemblies=[Assembly(subroutines=[Subroutine(name="空函数")])])
    plain.ensure_code_files()
    plain_source = CppGenerator().generate_code_file(plain, plain.code_files[0].id).content

    assert "#include <iostream>" not in plain_source
    assert "#include <windows.h>" not in plain_source

    routine = Subroutine(
        name="显示",
        statements=[Statement(text="打印输出（“文本”）"), Statement(text="信息框（“提示”）")],
    )
    program = Program(assemblies=[Assembly(subroutines=[routine])])
    program.ensure_code_files()
    source = CppGenerator().generate_code_file(program, program.code_files[0].id).content

    assert "#include <iostream>" in source
    assert '信息框("提示");' in source
    assert "#include <windows.h>" not in source
    assert "suLangMessageBox" not in source
    assert "MessageBoxW" not in source
    assert "HHOOK" not in source


def test_message_box_uses_support_library_export_and_header(tmp_path):
    """引用支持库后，信息框映射为支持库导出函数并按需包含头文件。"""
    header = tmp_path / "support" / "include" / "message_box.h"
    header.parent.mkdir(parents=True)
    header.write_text(
        "// @name 信息框\nint SuMessageBox(const char* text);\n",
        encoding="utf-8",
    )
    reference = ModuleReference(
        name="界面支持库",
        module_id="ui_support",
        path="support",
        headers=["include/message_box.h"],
        include_dirs=["include"],
    )
    routine = Subroutine(name="显示", statements=[Statement(text="信息框（“提示”）")])
    program = Program(
        assemblies=[Assembly(subroutines=[routine])],
        module_references=[reference],
    )
    program.ensure_code_files()

    source = CppGenerator().generate_code_file(program, program.code_files[0].id, tmp_path).content

    assert '#include "message_box.h"' in source
    assert 'SuMessageBox("提示");' in source
    assert "suLangMessageBox" not in source
    assert "MessageBoxW" not in source


def test_empty_types_use_cpp_defaults_only_during_conversion():
    """空参数、变量和成员类型转为 int，空返回类型转为 void。"""
    routine = Subroutine(
        name="处理",
        return_type=DataType(""),
        parameters=[Parameter(name="输入", type=DataType(""))],
        variables=[Variable(name="结果", type=DataType(""))],
    )
    program = Program(assemblies=[Assembly(
        name="主程序集",
        global_variables=[Variable(name="总数", type=DataType(""))],
        type_definitions=[TypeDefinition(
            name="记录",
            members=[Variable(name="编号", type=DataType(""))],
        )],
        subroutines=[routine],
    )])
    program.ensure_code_files()

    project = CppGenerator().generate(program)
    content = "\n".join(item.content for item in project.files)

    assert "int 总数 = 0;" in content
    assert "int 编号 = 0;" in content
    assert "void 处理(int 输入)" in content
    assert "int 结果 = 0;" in content
    assert "return 0;" not in content
