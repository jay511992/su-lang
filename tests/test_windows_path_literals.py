"""Windows 路径文本生成与文件打开回归。"""

import subprocess
from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model.ast import Statement
from model.project_templates import create_project
from modules.manifest import ModuleManifest

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "lib" / "core_support"
COMPILER = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"


def test_windows_absolute_path_escapes_backslashes_for_cpp():
    generator = CppGenerator()

    assert generator._expression(r'"D:\123.txt"') == r'"D:\\123.txt"'
    assert generator._expression(r'打开文件 ("D:\123.txt", 4)') == (
        r'打开文件 ("D:\\123.txt", 4)'
    )
    assert generator._expression(r'"D:\\123.txt"') == r'"D:\\123.txt"'


def test_non_path_text_keeps_existing_escape_sequences():
    generator = CppGenerator()

    assert generator._expression(r'"第一行\n第二行\t"') == r'"第一行\n第二行\t"'


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装随附 MinGW 编译器")
def test_open_file_accepts_single_backslash_windows_path(tmp_path: Path):
    """易源码直接写 ``\123.txt`` 时，运行库应收到原始 Windows 路径。"""
    target = tmp_path / "123.txt"
    source_path_text = str(target).replace("/", "\\")
    program = create_project("console", name="WindowsPath")
    program.module_references = [ModuleManifest.load(LIBRARY / "core_support.sulib").to_reference()]
    startup = program.assemblies[0].subroutines[0]
    startup.statements = [
        Statement(text=f'打印输出（打开文件（"{source_path_text}", 4））'),
    ]
    generated = CppGenerator().generate(program, project_root=tmp_path)
    source = next(item.content for item in generated.files if item.relative_path.endswith(".cpp"))
    assert "\\\\123.txt" in source

    source_path = tmp_path / "windows_path.cpp"
    source_path.write_text(source, encoding="utf-8")
    executable = tmp_path / "windows_path.exe"
    build = subprocess.run(
        [
            str(COMPILER), "-std=c++20", "-O0", "-static", "-static-libgcc", "-static-libstdc++",
            "-DNOMINMAX",
            "-I", str(LIBRARY / "include"), str(source_path),
            str(LIBRARY / "src" / "file.cpp"), "-o", str(executable),
        ],
        capture_output=True,
        check=False,
    )
    assert build.returncode == 0, build.stderr.decode("utf-8", errors="replace")[:4000]
    execution = subprocess.run([str(executable)], capture_output=True, check=False, cwd=tmp_path)
    assert execution.returncode == 0
    assert execution.stdout.decode("utf-8", errors="replace").strip() == "1"
    assert target.is_file()
