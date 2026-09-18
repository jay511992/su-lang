"""生成不含本机绝对路径的 SuLang IDE 发布环境清单。"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata
import json
import platform
import re
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_NAMES = ("PySide6", "pytest", "pytest-qt", "coverage", "ruff", "mypy")
TOOL_EXECUTABLES = (
    ("cmake", "cmake", "tools/cmake/bin/cmake.exe", r"cmake version (?P<version>\d+(?:\.\d+)+)"),
    ("ninja", "ninja", "tools/ninja/ninja.exe", r"(?P<version>\d+(?:\.\d+)+)"),
    ("compiler", "mingw64", "tools/mingw64/bin/g++.exe", r"\) (?P<version>\d+(?:\.\d+)+)"),
    ("debugger", "mingw64", "tools/mingw64/bin/gdb.exe", r"\) (?P<version>\d+(?:\.\d+)+)"),
)
MSVC_EXECUTABLES = (
    ("mfc_compiler", "msvc", "tools/msvc/compiler/bin/HostX64/x64/cl.exe", "msvc_version"),
    ("resource_compiler", "windows_sdk", "tools/msvc/windows_sdk/bin/x64/rc.exe", "windows_sdk_version"),
    ("windows_debugger", "windows_sdk", "tools/msvc/debuggers/x64/cdb.exe", "windows_sdk_version"),
    ("debug_breakin", "windows_sdk", "tools/msvc/debuggers/x64/breakin.exe", "windows_sdk_version"),
)


def _project_metadata(path: Path) -> dict[str, object]:
    """读取发布需要的有限 TOML 字段，并兼容项目支持的 Python 3.10。"""
    sections: dict[str, dict[str, object]] = {}
    current = ""
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections.setdefault(current, {})
            continue
        if "=" not in line or current not in {"project", "project.optional-dependencies"}:
            continue
        name, value = (part.strip() for part in line.split("=", 1))
        try:
            sections[current][name] = ast.literal_eval(value)
        except (SyntaxError, ValueError) as error:
            raise ValueError(f"无法解析 pyproject.toml 字段：{current}.{name}") from error
    project = sections.get("project", {})
    development = sections.get("project.optional-dependencies", {}).get("dev", [])
    required = {"name", "version", "requires-python", "dependencies"}
    if not required.issubset(project) or not isinstance(development, list):
        raise ValueError("pyproject.toml 缺少发布清单所需字段")
    return {
        "name": project["name"],
        "version": project["version"],
        "requires_python": project["requires-python"],
        "runtime_dependencies": project["dependencies"],
        "development_dependencies": development,
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _installed_packages() -> dict[str, str]:
    result: dict[str, str] = {}
    for name in PACKAGE_NAMES:
        try:
            result[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            result[name] = "not-installed"
    return result


def _tool_packages() -> dict[str, dict[str, object]]:
    """从安装器固定规格读取官方归档版本和摘要。"""
    from compiler.toolchain_installer import PACKAGES

    return {
        package.name: {
            "version": package.version,
            "archive_size": package.size,
            "archive_sha256": package.sha256,
        }
        for package in PACKAGES
    }


def _tool_executables(root: Path) -> tuple[list[dict[str, object]], bool]:
    executables: list[dict[str, object]] = []
    ready = True
    for role, package, relative, pattern in TOOL_EXECUTABLES:
        path = root / relative
        item: dict[str, object] = {"role": role, "package": package, "path": relative}
        if not path.is_file():
            item["status"] = "missing"
            ready = False
            executables.append(item)
            continue
        try:
            completed = subprocess.run(
                [str(path), "--version"],
                cwd=root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as error:
            item.update({"status": "unavailable", "error": str(error)})
            ready = False
            executables.append(item)
            continue
        output = (completed.stdout or completed.stderr or "").strip()
        match = re.search(pattern, output, re.IGNORECASE)
        if completed.returncode or match is None:
            item.update({"status": "unrecognized", "returncode": completed.returncode})
            ready = False
        else:
            item.update(
                {
                    "status": "verified",
                    "reported_version": match.group("version"),
                    "size": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )
        executables.append(item)
    return executables, ready


def _msvc_executables(root: Path) -> tuple[list[dict[str, object]], bool, dict[str, str]]:
    """验证 IDE 私有 MSVC/MFC/SDK 环境，并读取不含本机路径的版本清单。"""
    from compiler.msvc_bundle import inspect_msvc_bundle

    inspection = inspect_msvc_bundle(root / "tools" / "msvc")
    manifest = inspection["manifest"]
    executables: list[dict[str, object]] = []
    for role, package, relative, version_key in MSVC_EXECUTABLES:
        path = root / relative
        item: dict[str, object] = {"role": role, "package": package, "path": relative}
        version = manifest.get(version_key, "")
        if not path.is_file() or not version:
            item["status"] = "missing"
        else:
            item.update(
                {
                    "status": "verified",
                    "reported_version": version,
                    "size": path.stat().st_size,
                    "sha256": _sha256(path),
                }
            )
        executables.append(item)
    versions = {
        key: manifest[key]
        for key in ("msvc_version", "windows_sdk_version")
        if key in manifest
    }
    return executables, inspection["ready"] and all(
        item["status"] == "verified" for item in executables
    ), versions


def build_manifest(root: Path = PROJECT_ROOT) -> dict[str, object]:
    """汇总声明依赖、当前验证环境和随附工具链信息。"""
    root = root.resolve()
    executables, ready = _tool_executables(root)
    msvc_executables, msvc_ready, msvc_versions = _msvc_executables(root)
    return {
        "schema_version": 1,
        "project": _project_metadata(root / "pyproject.toml"),
        "verified_environment": {
            "operating_system": platform.platform(),
            "python": platform.python_version(),
            "implementation": platform.python_implementation(),
            "packages": _installed_packages(),
        },
        "bundled_toolchain": {
            "platform": "windows-x86_64",
            "ready": ready and msvc_ready,
            "packages": _tool_packages(),
            "msvc_bundle": msvc_versions,
            "executables": [*executables, *msvc_executables],
        },
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="生成 SuLang IDE 发布环境清单")
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "docs" / "RELEASE_ENVIRONMENT.json",
        help="JSON 清单输出路径",
    )
    parser.add_argument("--require-tools", action="store_true", help="任一随附工具缺失或版本不可识别时失败")
    parser.add_argument("--check", action="store_true", help="验证现有清单与当前环境一致，不写文件")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        manifest = build_manifest()
        if arguments.require_tools and not manifest["bundled_toolchain"]["ready"]:  # type: ignore[index]
            raise RuntimeError("随附工具链不完整或版本无法识别")
        rendered = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        destination = arguments.output.resolve()
        if arguments.check:
            if not destination.is_file() or destination.read_text(encoding="utf-8") != rendered:
                raise RuntimeError(f"发布环境清单需要更新：{destination}")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(rendered, encoding="utf-8")
    except (OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"发布清单生成失败：{error}", file=sys.stderr)
        return 1
    print(f"发布环境清单验证通过：{arguments.output.resolve()}" if arguments.check else rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
