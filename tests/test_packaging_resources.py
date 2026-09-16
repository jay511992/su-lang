"""发布资源和文档引用的完整性测试。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_resource_directories_are_present():
    assert (ROOT / "系统语法").is_dir()
    assert list((ROOT / "系统语法").glob("*.txt"))
    assert (ROOT / "templates").is_dir()
    assert list((ROOT / "templates").glob("*.json"))
    assert (ROOT / "lib").is_dir()
    assert list((ROOT / "lib").glob("*/*.sulib"))


def test_portable_packaging_script_copies_runtime_resources():
    script = (ROOT / "tools" / "package_windows.ps1").read_text(encoding="utf-8")
    for resource in ("docs", "templates", "lib"):
        assert resource in script
    assert "0x7CFB" in script and "0x6CD5" in script
    for tool in (
        "cmake/bin/cmake.exe",
        "ninja/ninja.exe",
        "mingw64/bin/g++.exe",
        "mingw64/bin/gdb.exe",
    ):
        assert tool in script


def _isolated_packaging_script(tmp_path: Path) -> tuple[Path, Path]:
    """在临时项目中复制打包脚本，避免安全边界测试触碰真实项目。"""
    project = tmp_path / "project"
    tools = project / "tools"
    tools.mkdir(parents=True)
    script = tools / "package_windows.ps1"
    shutil.copy2(ROOT / "tools" / "package_windows.ps1", script)
    return project, script


def test_portable_packaging_script_refuses_project_root(tmp_path):
    """验证错误地把项目根设为输出时，脚本拒绝执行并保留原文件。"""
    project, script = _isolated_packaging_script(tmp_path)
    sentinel = project / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    completed = subprocess.run(
        ["powershell", "-NoProfile", "-File", str(script), "-Output", str(project)],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode != 0
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_portable_packaging_script_preserves_output_when_resource_is_missing(tmp_path):
    """验证运行资源缺失时先失败，不能清空已经存在的输出目录。"""
    project, script = _isolated_packaging_script(tmp_path)
    output = tmp_path / "existing-output"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    completed = subprocess.run(
        ["powershell", "-NoProfile", "-File", str(script), "-Output", str(output)],
        cwd=project,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode != 0
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_portable_packaging_script_refuses_unrecognized_existing_directory(tmp_path):
    """验证便携脚本不会递归替换没有发布标记的普通目录。"""
    output = tmp_path / "ordinary-directory"
    output.mkdir()
    sentinel = output / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    completed = subprocess.run(
        [
            "powershell",
            "-NoProfile",
            "-File",
            str(ROOT / "tools" / "package_windows.ps1"),
            "-Output",
            str(output),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode != 0
    assert "unrecognized directory" in completed.stderr
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_readme_links_only_existing_design_document():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "DESIGN.md" not in readme
    assert (ROOT / "docs" / "ARCHITECTURE.md").is_file()


def test_release_environment_manifest_matches_current_release():
    """验证发布环境清单可重现，且不包含开发机绝对路径。"""
    manifest = ROOT / "docs" / "RELEASE_ENVIRONMENT.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "generate_release_manifest.py"),
            "--require-tools",
            "--check",
            "--output",
            str(manifest),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data["project"]["version"] == "0.1.0"
    assert data["project"]["requires_python"] == ">=3.10"
    assert data["bundled_toolchain"]["ready"] is True
    assert all(item["status"] == "verified" for item in data["bundled_toolchain"]["executables"])
    assert str(ROOT).casefold() not in manifest.read_text(encoding="utf-8").casefold()
