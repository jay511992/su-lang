"""C++ 函数声明顺序回归。"""

import subprocess
from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, CodeFile, DataType, Program, Statement, Subroutine


@pytest.mark.parametrize("symbol_mode", ["readable", "hashed"])
def test_function_can_call_later_definition_when_compiled(tmp_path: Path, symbol_mode: str, msvc_tools):
    """单程序集没有公共头文件时，下方函数仍须先获得前置声明。"""
    startup = Subroutine(name="_启动子程序", return_type=DataType("整数型"), statements=[Statement(text="函数1 ()")])
    first = Subroutine(name="函数1", statements=[Statement(text="函数2 ()")])
    second = Subroutine(name="函数2")
    assembly = Assembly(name="application", subroutines=[
        startup,
        first,
        second,
    ])
    program = Program(name="function_order", assemblies=[assembly], code_files=[
        CodeFile(name="application", relative_path="application.su", assembly_ids=[assembly.id]),
    ])

    generator = CppGenerator()
    generated = generator.generate(program, symbol_mode=symbol_mode)
    source = next(item for item in generated.files if item.relative_path.endswith(".cpp"))
    first_symbol = generator._symbol(first)
    second_symbol = generator._symbol(second)

    declaration = f"void {second_symbol}();"
    assert source.content.index(declaration) < source.content.index(f"void {first_symbol}() {{")
    assert source.content.index(declaration) < source.content.index(f"void {second_symbol}() {{")

    assert not generated.diagnostics
    config, environment = msvc_tools
    source_path = tmp_path / source.relative_path
    source_path.write_text(source.content, encoding="utf-8")
    result = subprocess.run(
        [config.compiler, "/nologo", "/std:c++20", "/utf-8", "/EHsc", str(source_path), "/Fe:function_order.exe"],
        cwd=tmp_path, env=environment, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
