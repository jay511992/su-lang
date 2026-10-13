"""C++ 函数声明顺序回归。"""

import subprocess
from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, CodeFile, Program, Statement, Subroutine


@pytest.mark.parametrize("symbol_mode", ["readable", "hashed"])
def test_function_can_call_later_definition_when_compiled(tmp_path: Path, symbol_mode: str):
    """单程序集没有公共头文件时，下方函数仍须先获得前置声明。"""
    startup = Subroutine(name="_startup", statements=[Statement(text="函数1 ()")])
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

    compiler = Path("tools/mingw64/bin/g++.exe").resolve()
    if not compiler.is_file():
        return
    source_path = tmp_path / source.relative_path
    source_path.write_text(source.content, encoding="utf-8")
    result = subprocess.run(
        [str(compiler), "-std=c++17", str(source_path), "-o", str(tmp_path / "function_order.exe")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
