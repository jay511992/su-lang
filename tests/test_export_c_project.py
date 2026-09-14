"""C++ 工程导出的路径、安全和事务边界测试。"""

from pathlib import Path

import pytest

import compiler.export_c_project as export_module
from compiler.cpp_generator import CppProject, GeneratedCppFile
from compiler.export_c_project import CProjectExporter, ExportProjectOptions
from model.ast import Program


class StaticGenerator:
    """返回指定生成结果的轻量测试生成器。"""

    def __init__(self, project):
        self.project = project

    def generate(self, *_args, **_kwargs):
        return self.project


def _use_project(monkeypatch, files, *, cmake="cmake-content", diagnostics=()):
    project = CppProject("demo", list(files), cmake, list(diagnostics))
    monkeypatch.setattr(export_module, "CppGenerator", lambda: StaticGenerator(project))


@pytest.mark.parametrize("target_kind", ["executable", "static", "shared", "module"])
def test_export_accepts_all_target_kinds_without_mutating_program(tmp_path, target_kind):
    """验证全部公开目标类型可导出，且不会修改原项目元数据。"""
    program = Program(name="demo", metadata={"target_kind": "executable"})
    output = tmp_path / target_kind

    result = CProjectExporter().export(
        program,
        ExportProjectOptions(output, target_kind=target_kind),
    )

    assert result.output_dir == output.resolve()
    assert (output / "CMakeLists.txt").is_file()
    assert (output / "BUILDING.md").is_file()
    assert program.metadata["target_kind"] == "executable"
    assert result.report[0] == f"目标类型：{target_kind}"


def test_export_rejects_unknown_target_without_creating_output(tmp_path):
    """验证未知目标类型在产生文件副作用前失败。"""
    output = tmp_path / "export"

    with pytest.raises(ValueError, match=r"不支持的 C\+\+ 项目类型"):
        CProjectExporter().export(Program(), ExportProjectOptions(output, target_kind="unknown"))

    assert not output.exists()


@pytest.mark.parametrize("relative", ["../outside.cpp", "C:/outside.cpp", "/outside.cpp"])
def test_export_rejects_escaping_generated_path_before_writing(tmp_path, monkeypatch, relative):
    """验证不同平台形式的越界路径均不会创建输出或外部文件。"""
    output = tmp_path / "export"
    _use_project(monkeypatch, [GeneratedCppFile(relative, "unsafe")])

    with pytest.raises(ValueError, match="导出路径越界"):
        CProjectExporter().export(Program(), ExportProjectOptions(output))

    assert not output.exists()
    assert not (tmp_path / "outside.cpp").exists()


def test_export_honors_no_overwrite_for_all_optional_files(tmp_path, monkeypatch):
    """验证禁止覆盖同时适用于源码、CMake 文件和构建说明。"""
    output = tmp_path / "export"
    output.mkdir()
    existing = {
        "main.cpp": "old-source",
        "CMakeLists.txt": "old-cmake",
        "BUILDING.md": "old-readme",
    }
    for name, content in existing.items():
        (output / name).write_text(content, encoding="utf-8")
    _use_project(monkeypatch, [GeneratedCppFile("main.cpp", "new-source")], cmake="new-cmake")

    result = CProjectExporter().export(
        Program(name="demo"),
        ExportProjectOptions(output, overwrite=False),
    )

    assert {name: (output / name).read_text(encoding="utf-8") for name in existing} == existing
    assert set(result.files) == {output.resolve() / name for name in existing}
    assert "保留文件：3" in result.report


def test_export_can_omit_cmake_and_readme(tmp_path, monkeypatch):
    """验证可选发布文件关闭后不会被生成。"""
    output = tmp_path / "export"
    _use_project(monkeypatch, [GeneratedCppFile("src/main.cpp", "source")])

    result = CProjectExporter().export(
        Program(),
        ExportProjectOptions(output, include_cmake=False, include_readme=False),
    )

    assert result.files == (output.resolve() / "src" / "main.cpp",)
    assert not (output / "CMakeLists.txt").exists()
    assert not (output / "BUILDING.md").exists()


def test_export_write_failure_leaves_existing_output_unchanged(tmp_path, monkeypatch):
    """验证准备阶段写入失败时不留下半成品，也不修改既有导出。"""
    output = tmp_path / "export"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    _use_project(
        monkeypatch,
        [GeneratedCppFile("first.cpp", "first"), GeneratedCppFile("second.cpp", "second")],
    )
    original_write_text = Path.write_text

    def fail_second(path, content, **kwargs):
        if path.name == "second.cpp":
            raise OSError("disk full")
        return original_write_text(path, content, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_second)

    with pytest.raises(OSError, match="disk full"):
        CProjectExporter().export(Program(), ExportProjectOptions(output))

    assert {path.name for path in output.iterdir()} == {"keep.txt"}
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_export_rejects_file_as_output_without_modifying_it(tmp_path):
    """验证输出路径是普通文件时给出明确错误并保留内容。"""
    output = tmp_path / "export"
    output.write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="导出目录必须是文件夹"):
        CProjectExporter().export(Program(), ExportProjectOptions(output))

    assert output.read_text(encoding="utf-8") == "keep"
