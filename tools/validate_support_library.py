from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

# 便携包无需先安装项目，也可以从 tools 目录直接运行校验命令。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from modules.compatibility import detect_toolchain
from modules.component_header import load_component_headers
from modules.loader import ModuleLoader
from modules.manifest import ModuleManifest


def _manifest_paths(target: Path) -> list[Path]:
    """按加载器优先级查找目标目录中的支持库清单。"""
    if target.is_file():
        return [target]
    if not target.is_dir():
        raise FileNotFoundError(f"支持库路径不存在：{target}")
    direct = sorted(target.glob("*.sulib"))
    if direct:
        return direct
    nested = sorted(target.glob("*/*.sulib"))
    if nested:
        return nested
    legacy = sorted((*target.glob("*.sumod"), *target.glob("*/module.sumod")))
    return legacy


def _dependency_directories(
    target: Path,
    dependency_dirs: Sequence[str | Path],
) -> list[Path]:
    """按目标邻近目录、显式目录、用户目录和内置目录收集依赖搜索路径。"""
    roots: list[Path] = []

    def append(path: str | Path) -> None:
        resolved = Path(path).resolve()
        if resolved.is_dir() and resolved not in roots:
            roots.append(resolved)

    # 组件通常位于 modules/<组件目录>，优先从同一 modules 目录解析配套依赖。
    library_root = target.parent if target.is_file() else target
    if target.is_dir():
        append(target)
    append(library_root.parent)
    for directory in dependency_dirs:
        append(directory)
    for directory in ModuleLoader.default_directories(application_root=PROJECT_ROOT):
        append(directory)
    return roots


def validate_target(
    target: str | Path,
    *,
    platform: str = "x64",
    configuration: str = "Debug",
    compiler: str = "cl.exe",
    dependency_dirs: Sequence[str | Path] = (),
) -> list[dict[str, object]]:
    """校验清单、磁盘文件、符号索引和当前构建环境兼容性。"""
    target_path = Path(target).resolve()
    paths = _manifest_paths(target_path)
    if not paths:
        raise ValueError(f"未找到 .sulib 或兼容清单：{target_path}")
    manifests: list[ModuleManifest] = []
    results: list[dict[str, object]] = []
    for path in paths:
        try:
            manifest = ModuleManifest.load(path)
            manifests.append(manifest)
            results.append({"path": str(path), "id": manifest.id, "errors": []})
        except (OSError, TypeError, ValueError) as error:
            results.append({"path": str(path), "id": "", "errors": [str(error)]})
    by_id = {manifest.id: manifest for manifest in manifests}
    dependency_roots = _dependency_directories(target_path, dependency_dirs)
    registry = ModuleLoader().discover(dependency_roots)
    # 待校验清单优先于搜索目录中的同 ID 版本，便于验证尚未安装的新版本。
    registry.modules.update(by_id)
    available_ids = set(registry.modules)
    toolchain = detect_toolchain(compiler)
    for manifest, result in zip(manifests, (item for item in results if item["id"]), strict=True):
        errors = list(manifest.diagnostics(available_ids))
        errors.extend(manifest.compatibility_issues(platform, configuration, toolchain))
        try:
            registry.resolve_dependencies(manifest.id)
        except ValueError as error:
            errors.append(str(error))
        symbol_diagnostics = manifest.parse_symbols().diagnostics
        errors.extend(symbol_diagnostics)
        if manifest.is_component_library:
            errors.extend(load_component_headers(manifest).diagnostics)
        # 同一问题可能同时来自清单完整性和符号解析，输出时只保留一次。
        result["errors"] = list(dict.fromkeys(errors))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="校验 SuLang 第三方支持库清单和构建兼容性")
    parser.add_argument("target", help=".sulib 文件、支持库目录或包含多个支持库的目录")
    parser.add_argument("--platform", default="x64", help="目标平台，例如 x64、Win32、ARM64")
    parser.add_argument("--configuration", default="Debug", help="构建配置，例如 Debug 或 Release")
    parser.add_argument("--compiler", default="x86_64-w64-mingw32-clang++.exe", help="编译器名称或路径，用于推导 ABI 工具链")
    parser.add_argument(
        "--dependency-dir",
        action="append",
        default=[],
        help="额外依赖搜索目录，可重复指定；目标邻近目录、用户目录和 IDE 内置 lib 会自动扫描",
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    arguments = parser.parse_args(argv)
    try:
        results = validate_target(
            arguments.target,
            platform=arguments.platform,
            configuration=arguments.configuration,
            compiler=arguments.compiler,
            dependency_dirs=arguments.dependency_dir,
        )
    except (OSError, ValueError) as error:
        if arguments.json:
            print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        else:
            print(f"校验失败：{error}", file=sys.stderr)
        return 2
    failed = any(item["errors"] for item in results)
    if arguments.json:
        print(json.dumps({"ok": not failed, "libraries": results}, ensure_ascii=False, indent=2))
    else:
        for item in results:
            item_errors = item["errors"]
            print(f"[{('失败' if item_errors else '通过')}] {item['id'] or item['path']}")
            if isinstance(item_errors, list):
                for item_error in item_errors:
                    print(f"  - {item_error}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
