"""从项目外部启动无界面编译器，覆盖参数、诊断与 MSVC 产物导出。"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.environment import resolve_toolchain_configuration
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from state.document import ProjectDocument


def _run(root, *args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "compiler.cli", *args],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
        cwd=root, check=False, capture_output=True, encoding="utf-8", timeout=120,
    )


def _project(root, template="console"):
    directory = root / "测试 工程"
    directory.mkdir()
    return ProjectDocument(create_project(template, "命令行")).save(directory / "项目.suproj")


def test_cli_rejects_invalid_input(tmp_path):
    missing = _run(tmp_path, "缺失.suproj")
    assert missing.returncode == 1 and "缺失.suproj" in missing.stderr
    conflict = _run(tmp_path, "项目.suproj", "--release", "--debug")
    assert conflict.returncode == 2
    project = _project(tmp_path)
    invalid = _run(tmp_path, project, "-o", project)
    assert invalid.returncode == 2
    next(project.parent.rglob("*.su")).write_bytes(b"\xff")
    broken = _run(tmp_path, project)
    assert broken.returncode == 1 and "UTF-8" in broken.stderr


@pytest.mark.parametrize(("flag", "platform"), [("--x64", "x64"), ("--x86", "Win32")])
def test_cli_build_and_export(tmp_path, flag, platform):
    if os.name != "nt" or not Path(resolve_toolchain_configuration(BuildConfiguration(platform=platform)).compiler).is_file():
        pytest.skip("需要 LLVM-MinGW")
    project = _project(tmp_path)
    original = project.read_bytes()
    target = Path("输出 目录") / "中文.exe"
    result = _run(tmp_path, project.relative_to(tmp_path), "--release", flag, "-o", target)
    assert result.returncode == 0, result.stderr
    assert f"Release · {platform}" in result.stdout
    assert project.read_bytes() == original
    output = tmp_path / target
    assert output.is_file() and not BuildManager._binary_platform_error(output, platform)
    assert subprocess.run([output], cwd=output.parent, check=False, timeout=10).returncode == 0
    cached = _run(tmp_path, project, "--release", flag, "--output-dir", "第二次")
    assert cached.returncode == 0, cached.stderr
    assert next((tmp_path / "第二次").glob("*.exe")).read_bytes() == output.read_bytes()


def test_export_keeps_dependencies_and_existing_directories(tmp_path):
    from compiler.build_manager import BuildResult
    from compiler.cli import _export

    source = tmp_path / "demo.exe"
    symbols = source.with_suffix(".pdb")
    dependency = tmp_path / "assets" / "window.xml"
    dependency.parent.mkdir()
    for item in (source, symbols, dependency):
        item.write_bytes(item.name.encode())
    result = BuildResult(True, False, output_path=source, published_files=(source, symbols, dependency))
    target = tmp_path / "导出" / "新名.exe"
    _export(result, source, target)
    assert target.read_bytes() == source.read_bytes()
    assert target.with_suffix(".pdb").read_bytes() == symbols.read_bytes()
    copied = target.parent / "assets" / "window.xml"
    assert copied.read_bytes() == dependency.read_bytes()
    copied.unlink()
    copied.mkdir()
    source.write_bytes(b"changed")
    with pytest.raises(ValueError, match="导出目标无效"):
        _export(result, source, target)
    assert copied.is_dir() and target.read_bytes() == b"demo.exe"
