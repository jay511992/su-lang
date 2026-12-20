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
TOOL_EXECUTABLES: tuple[tuple[str, str, str, str], ...] = ()
LLVM_EXECUTABLES = (
    ("compiler_x64", "tools/llvm/bin/x86_64-w64-mingw32-clang++.exe"),
    ("compiler_x86", "tools/llvm/bin/i686-w64-mingw32-clang++.exe"),
    ("linker", "tools/llvm/bin/ld.lld.exe"),
    ("archiver", "tools/llvm/bin/llvm-ar.exe"),
    ("resource_x64", "tools/llvm/bin/x86_64-w64-mingw32-windres.exe"),
    ("resource_x86", "tools/llvm/bin/i686-w64-mingw32-windres.exe"),
    ("debugger_x64", "tools/llvm/bin/lldb-mi.exe"),
    ("debugger_x86", "tools/llvm/debuggers/x86/lldb-mi.exe"),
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
    """返回随 IDE 发布的工具包版本；LLVM 版本写入 llvm_bundle。"""
    return {}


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


def _llvm_executables(root: Path) -> tuple[list[dict[str, object]], bool, dict[str, object]]:
    """记录 LLVM 工具完整性与来源版本，不依赖本机注册环境。"""
    manifest_path = root / "tools/llvm-toolchain.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    executables: list[dict[str, object]] = []
    for role, relative in LLVM_EXECUTABLES:
        path = root / relative
        item: dict[str, object] = {"role": role, "package": "llvm-mingw", "path": relative}
        if path.is_file():
            item.update(status="verified", size=path.stat().st_size, sha256=_sha256(path))
        else:
            item["status"] = "missing"
        executables.append(item)
    return executables, bool(manifest) and all(
        item["status"] == "verified" for item in executables
    ), manifest


def build_manifest(root: Path = PROJECT_ROOT) -> dict[str, object]:
    """汇总声明依赖、当前验证环境和随附工具链信息。"""
    root = root.resolve()
    _executables, _ready = _tool_executables(root)
    llvm_executables, llvm_ready, llvm_versions = _llvm_executables(root)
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
            "ready": llvm_ready,
            "packages": _tool_packages(),
            "llvm_bundle": llvm_versions,
            "executables": [*llvm_executables],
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
