"""发布资源和文档引用的完整性测试。"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_resource_directories_are_present():
    assert (ROOT / "templates").is_dir()
    assert list((ROOT / "templates").glob("*.json"))
    assert (ROOT / "lib").is_dir()
    assert list((ROOT / "lib").glob("*/*.sulib"))
    assert not (ROOT / "lib" / "mfc_controls" / "components.json").exists()
    assert (ROOT / "lib" / "mfc_controls" / "include" / "button.h").is_file()
    assert (ROOT / "lib" / "mfc_controls" / "src" / "button.cpp").is_file()
    assert (ROOT / "lib" / "mfc_sdk" / "include" / "mfc_component_sdk.h").is_file()
    assert (ROOT / "lib" / "core_support" / "core_support.sulib").is_file()
    assert (ROOT / "lib" / "core_support" / "include" / "text.h").is_file()
    assert (ROOT / "lib" / "core_support" / "src" / "text.cpp").is_file()
    assert (ROOT / "templates" / "mfc_component_library" / "my_component" / "my_component.sulib").is_file()
    assert not (
        ROOT / "templates" / "mfc_component_library" / "my_component" / "components.json"
    ).exists()


def test_builtin_support_library_headers_are_flat():
    """内置支持库的头文件和清单路径都直接位于 include 根目录。"""
    libraries = (
        ROOT / "lib" / "core_support",
        ROOT / "lib" / "mfc_controls",
        ROOT / "lib" / "mfc_sdk",
        ROOT / "lib" / "testlib",
        ROOT / "templates" / "mfc_component_library" / "my_component",
    )
    for library in libraries:
        include_dir = library / "include"
        assert include_dir.is_dir()
        assert all(path.parent == include_dir for path in include_dir.rglob("*.h"))
        manifest_path = next(library.glob("*.sulib"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for relative in (*manifest.get("headers", []),):
            assert Path(relative).parent == Path("include")


def test_portable_packaging_script_copies_runtime_resources():
    script = (ROOT / "tools" / "package_windows.ps1").read_text(encoding="utf-8")
    for resource in ("docs", "templates", "lib"):
        assert resource in script
    for tool in (
        "cmake/bin/cmake.exe",
        "ninja/ninja.exe",
        "mingw64/bin/g++.exe",
        "mingw64/bin/gdb.exe",
        "msvc/compiler/bin/HostX64/x64/cl.exe",
        "msvc/compiler/atlmfc/include/afxwin.h",
        "msvc/compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
        "msvc/compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
        "msvc/compiler/lib/x64/libcmt.lib",
        "msvc/compiler/lib/x64/libcmtd.lib",
        "msvc/windows_sdk/lib/ucrt/x64/ucrt.lib",
        "msvc/windows_sdk/lib/um/x64/kernel32.lib",
        "msvc/windows_sdk/bin/x64/rc.exe",
        "msvc/debuggers/x64/cdb.exe",
        "msvc/debuggers/x64/dbgeng.dll",
        "msvc/debuggers/x64/breakin.exe",
        "msvc/manifest.json",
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


def _complete_isolated_package_project(tmp_path: Path) -> tuple[Path, Path]:
    """创建最小但完整的便携发布源，用于低磁盘占用的替换测试。"""
    project, script = _isolated_packaging_script(tmp_path)
    for name in ("app.py", "requirements.txt", "requirements-dev.txt", "README.md", "pyproject.toml"):
        (project / name).write_text(name, encoding="utf-8")
    for name in (
        "compiler", "converter", "debug", "model", "modules", "services", "state", "storage",
        "ui", "docs", "templates", "lib",
    ):
        directory = project / name
        directory.mkdir()
        (directory / "keep.txt").write_text(name, encoding="utf-8")
    for relative in (
        "cmake/bin/cmake.exe",
        "ninja/ninja.exe",
        "mingw64/bin/g++.exe",
        "mingw64/bin/gdb.exe",
        "msvc/compiler/bin/HostX64/x64/cl.exe",
        "msvc/compiler/atlmfc/include/afxwin.h",
        "msvc/compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
        "msvc/compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
        "msvc/compiler/lib/x64/libcmt.lib",
        "msvc/compiler/lib/x64/libcmtd.lib",
        "msvc/windows_sdk/lib/ucrt/x64/ucrt.lib",
        "msvc/windows_sdk/lib/um/x64/kernel32.lib",
        "msvc/windows_sdk/bin/x64/rc.exe",
        "msvc/debuggers/x64/cdb.exe",
        "msvc/debuggers/x64/dbgeng.dll",
        "msvc/debuggers/x64/breakin.exe",
        "msvc/manifest.json",
    ):
        path = project / "tools" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"tool")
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


def test_portable_packaging_script_replaces_recognized_package(tmp_path):
    """使用最小工具树验证已有便携包被事务替换并清除旧文件。"""
    project, script = _complete_isolated_package_project(tmp_path)
    output = tmp_path / "portable"
    output.mkdir()
    (output / ".sulang-portable-package").write_text("旧包", encoding="utf-8")
    stale = output / "stale.txt"
    stale.write_text("stale", encoding="utf-8")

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

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (output / ".sulang-portable-package").is_file()
    assert (output / "tools/msvc/debuggers/x64/cdb.exe").is_file()
    assert not stale.exists()


def test_readme_links_only_existing_design_document():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "DESIGN.md" not in readme
    assert (ROOT / "docs" / "架构设计.md").is_file()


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
    assert data["bundled_toolchain"]["msvc_bundle"] == {
        "msvc_version": "14.29.30133",
        "windows_sdk_version": "10.0.26100.0",
    }
    assert all(item["status"] == "verified" for item in data["bundled_toolchain"]["executables"])
    assert {item["role"] for item in data["bundled_toolchain"]["executables"]} >= {
        "mfc_compiler", "resource_compiler", "windows_debugger",
    }
    assert str(ROOT).casefold() not in manifest.read_text(encoding="utf-8").casefold()
