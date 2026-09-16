from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator, CppProject, GeneratedCppFile
from model.ast import Assembly, CodeFile, CppEmbed, DataType, Parameter, Program, Statement, Subroutine, Variable
from model.flow_ast import FlowIf, build_flow_ast


def test_system_operator_calls_translate_to_cpp():
    generator = CppGenerator()
    assert generator._expression("相加（1，相乘（2，3））") == "(1 + (2 * 3))"
    assert generator._expression("等于（相除（10，2），5）") == "((10 / 2) == 5)"
    assert generator._expression("位与（值，255）") == "(值 & 255)"
    assert generator._expression("取反（等于（值，0））") == "(!(值 == 0))"


def test_unknown_calls_are_preserved():
    generator = CppGenerator()
    assert generator._expression("自定义函数（参数）") == "自定义函数(参数)"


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


def test_structured_flow_combination_renders_valid_cpp_shapes_and_source_markers():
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
    source = next(item.content for item in project.files if item.source_id)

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
    # 分支与尾部仅控制结构，本身没有可停靠的 C++ 语句；其余可执行节点必须可映射。
    for statement in (statements[index] for index in (0, 1, 2, 4, 7, 8, 9, 12, 13, 15)):
        assert f" {statement.id}" in source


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
