"""核心支持库真实编译、链接和运行回归。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from modules.manifest import ModuleManifest

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_ROOT = ROOT / "lib" / "core_support"
COMPILER = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"


def _compile(
    source: Path,
    output: Path,
    manifest: ModuleManifest,
) -> subprocess.CompletedProcess[str]:
    """使用 IDE 内置 MinGW 编译核心库源码和指定测试入口。"""
    command = [
        str(COMPILER),
        "-std=c++20",
        "-finput-charset=UTF-8",
        "-fexec-charset=UTF-8",
        "-O0",
        f"-I{LIBRARY_ROOT / 'include'}",
        *(str(LIBRARY_ROOT / item) for item in manifest.sources),
        str(source),
        "-o",
        str(output),
        *(f"-l{item}" for item in manifest.libraries),
    ]
    environment = os.environ.copy()
    environment["PATH"] = str(COMPILER.parent) + os.pathsep + environment.get("PATH", "")
    return subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        check=False,
    )


@pytest.mark.integration
def test_core_support_library_links_every_exported_function(tmp_path):
    """每个头文件函数都必须有可链接实现，禁止只提供声明。"""
    if os.name != "nt" or not COMPILER.is_file():
        pytest.skip("需要 Windows 和 IDE 内置 MinGW")
    manifest = ModuleManifest.load(LIBRARY_ROOT / "core_support.sulib")
    symbols = manifest.parse_symbols()
    includes = "\n".join(
        f'#include "{Path(item).name}"'
        for item in manifest.headers
    )
    references = "\n".join(f"    (void)&{item.name};" for item in symbols.functions)
    source = tmp_path / "all_symbols.cpp"
    source.write_text(
        f"{includes}\nint main() {{\n{references}\n    return 0;\n}}\n",
        encoding="utf-8",
    )

    completed = _compile(source, tmp_path / "all_symbols.exe", manifest)

    assert completed.returncode == 0, completed.stdout + completed.stderr


@pytest.mark.integration
def test_core_support_library_runtime_smoke(tmp_path):
    """运行无交互核心能力，验证文本、文件、时间、环境和网络基础行为。"""
    if os.name != "nt" or not COMPILER.is_file():
        pytest.skip("需要 Windows 和 IDE 内置 MinGW")
    manifest = ModuleManifest.load(LIBRARY_ROOT / "core_support.sulib")
    executable = tmp_path / "core_support_smoke.exe"
    completed = _compile(ROOT / "tests" / "cpp" / "core_support_smoke.cpp", executable, manifest)
    assert completed.returncode == 0, completed.stdout + completed.stderr

    environment = os.environ.copy()
    environment["PATH"] = str(COMPILER.parent) + os.pathsep + environment.get("PATH", "")
    executed = subprocess.run(
        [str(executable)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )

    assert executed.returncode == 0, executed.stdout + executed.stderr
    assert "core support runtime tests passed" in executed.stdout
