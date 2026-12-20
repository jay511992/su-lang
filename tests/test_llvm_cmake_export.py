"""LLVM 支持库的 CMake 导出必须按目标位数选择归档。"""

from pathlib import Path

from compiler.cpp_generator import CppGenerator
from model.project_templates import create_project
from modules.manifest import ModuleManifest


def test_cmake_library_paths_select_target_architecture(tmp_path):
    root = Path(__file__).resolve().parents[1]
    program = create_project("console", name="Export")
    program.module_references = [
        ModuleManifest.load(root / "lib/testlib/testlib.sulib").to_reference(),
    ]
    cmake = CppGenerator().generate(program, tmp_path).cmake
    assert "if(CMAKE_SIZEOF_VOID_P EQUAL 8)" in cmake
    assert "llvm-mingw/x64" in cmake
    assert "llvm-mingw/Win32" in cmake
