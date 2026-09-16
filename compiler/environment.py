from __future__ import annotations

import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

from model.build_configuration import BuildConfiguration

# The IDE ships one shared tool directory for all projects.  Keep the
# canonical relative locations in one place so detection, diagnostics and the
# installer cannot silently drift apart.
_BUNDLED_TOOL_RELATIVE_PATHS = {
    "cmake_path": ("cmake", "bin", "cmake.exe"),
    "compiler": ("mingw64", "bin", "g++.exe"),
    "debugger": ("mingw64", "bin", "gdb.exe"),
    "ninja_path": ("ninja", "ninja.exe"),
}


class ToolchainInspection(TypedDict):
    root: Path
    exists: bool
    ready: bool
    missing: tuple[str, ...]
    paths: dict[str, Path]


class ManagedToolchainStatus(TypedDict):
    root: Path
    exists: bool
    ready: bool
    detected: dict[str, str]
    missing: tuple[str, ...]


def ide_tools_root() -> Path:
    """Portable tools live beside the application, independent of project/CWD."""
    application = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return application / "tools"


def ide_application_root() -> Path:
    """Return the directory containing IDE resources such as lib/."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def bundled_tool_paths(root: str | Path | None = None) -> dict[str, Path]:
    """Return the canonical shared IDE tool paths.

    ``root`` is injectable for diagnostics and tests; by default tools beside
    the IDE executable/source tree are used.  A single mapping is shared by
    the resolver, UI and installer to keep the layout predictable.
    """
    base = Path(root).resolve() if root is not None else ide_tools_root().resolve()
    return {name: base.joinpath(*parts) for name, parts in _BUNDLED_TOOL_RELATIVE_PATHS.items()}


def inspect_bundled_toolchain(root: str | Path | None = None) -> ToolchainInspection:
    """Inspect the designated shared IDE tool directory without executing tools.

    The result is intentionally serialisable so callers can display a concise
    prompt when the directory or one of its required programs is missing.
    """
    base = Path(root).resolve() if root is not None else ide_tools_root().resolve()
    paths = bundled_tool_paths(base)
    missing = tuple(name for name, path in paths.items() if not path.is_file())
    return {
        "root": base,
        "exists": base.is_dir(),
        "ready": not missing,
        "missing": missing,
        "paths": paths,
    }


def ide_tool_directories(project_root: str | Path = ".") -> tuple[Path, ...]:
    roots = (ide_tools_root(), Path(project_root).resolve() / ".sulang" / "tools")
    result: list[Path] = []
    for root in roots:
        # Retain complete distributions: GCC needs headers/libraries/DLLs,
        # and CMake needs its share directory.
        for relative in ("cmake/bin", "ninja", "mingw64/bin", "llvm/bin", "bin", "."):
            directory = (root / relative).resolve()
            if directory.is_dir() and directory not in result:
                result.append(directory)
    return tuple(result)


def process_environment(overrides: dict[str, str]) -> dict[str, str]:
    environment = dict(os.environ)
    for name, value in overrides.items():
        if os.name == "nt":
            environment = {key: current for key, current in environment.items() if key.casefold() != name.casefold()}
        environment[name] = value
    return environment


def tool_environment(project_root: str | Path, environment: dict[str, str]) -> dict[str, str]:
    """Add portable DLL/tool search directories to child processes only."""
    merged = dict(environment)
    path_key = next((key for key in merged if key.casefold() == "path"), "PATH")
    entries = [str(path) for path in ide_tool_directories(project_root)]
    entries.extend(entry for entry in merged.get(path_key, "").split(os.pathsep) if entry)
    seen: set[str] = set()
    unique = []
    for entry in entries:
        key = os.path.normcase(entry)
        if key not in seen:
            unique.append(entry)
            seen.add(key)
    merged[path_key] = os.pathsep.join(unique)
    return merged


def resolve_executable(command: str, project_root: str | Path, environment: dict[str, str]) -> str:
    if not command:
        return ""
    root = Path(project_root).resolve()
    candidate = Path(command)
    if candidate.is_absolute() or candidate.parent != Path("."):
        candidate = candidate if candidate.is_absolute() else root / candidate
        return str(candidate.resolve()) if candidate.is_file() else ""
    path = next((value for key, value in environment.items() if key.casefold() == "path"), "")
    entries = [str((root / entry).resolve()) if not Path(entry).is_absolute() else entry
               for entry in path.split(os.pathsep) if entry]
    return shutil.which(command, path=os.pathsep.join(entries)) or ""


def detect_toolchain(project_root: str | Path = ".", configuration: BuildConfiguration | None = None) -> dict[str, str]:
    config = configuration or BuildConfiguration()
    root = Path(project_root).resolve()
    environment = tool_environment(root, process_environment(config.environment))

    def first_available(candidates: list[str]) -> str:
        return next((resolved for candidate in candidates
                     if (resolved := resolve_executable(candidate, root, environment))), "")

    return {
        "cmake_path": first_available([config.cmake_path, "cmake", "cmake.exe"]),
        "compiler": first_available([config.compiler, "g++", "g++.exe", "clang++", "cl.exe", "c++"]),
        # The regular lldb executable does not implement GDB/MI.
        "debugger": first_available([config.debugger, "gdb", "gdb.exe", "lldb-mi", "lldb-mi.exe"]),
        "ninja_path": first_available(["ninja", "ninja.exe"]),
    }


def managed_toolchain_status(
    project_root: str | Path = ".",
    configuration: BuildConfiguration | None = None,
) -> ManagedToolchainStatus:
    """Describe the shared IDE tool directory and the tools it currently provides.

    The status is intentionally read-only.  Callers use it before build/debug
    to give a useful setup message instead of allowing a process to fail later
    with an opaque "executable not found" error.
    """
    config = configuration or BuildConfiguration()
    root = ide_tools_root().resolve()
    detected = detect_toolchain(project_root, config)
    # Auto-managed mode is intentionally strict: readiness reflects the
    # canonical shared directory, never an unrelated executable on PATH.
    # This keeps builds reproducible on machines with multiple toolchains.
    bundle = inspect_bundled_toolchain(root)
    # Manual profiles are allowed to use user supplied paths; shared bundle
    # readiness is therefore informational and must not mark them unusable.
    missing = tuple(bundle["missing"]) if config.auto_toolchain else ()
    return {"root": root, "exists": root.is_dir(), "ready": not missing,
            "detected": detected, "missing": missing}


def resolve_toolchain_configuration(configuration: BuildConfiguration, project_root: str | Path = ".") -> BuildConfiguration:
    """Resolve machine paths without writing them to project metadata/history."""
    config = replace(configuration, environment=dict(configuration.environment), arguments=list(configuration.arguments))
    config.validate()
    if not config.auto_toolchain:
        return config
    # Bundle GCC and GDB together; do not pair a MSVC build with GDB merely
    # because the debugger is found on PATH.
    for root in (ide_tools_root(), Path(project_root).resolve() / ".sulang/tools"):
        bundled = bundled_tool_paths(root)
        if os.name == "nt" and bundled["compiler"].is_file():
            return replace(config,
                           compiler=str(bundled["compiler"]),
                           debugger=str(bundled["debugger"]) if bundled["debugger"].is_file() else config.debugger)
    detected = detect_toolchain(project_root, config)
    if not config.debugger:
        config.debugger = detected.get("debugger", "")
    if not config.compiler:
        config.compiler = detected.get("compiler", "")
    return config


def environment_report(configuration: BuildConfiguration, project_root: str | Path) -> list[str]:
    config = resolve_toolchain_configuration(configuration, project_root)
    environment = tool_environment(project_root, process_environment(config.environment))
    detected = {key: resolve_executable(getattr(config, key), project_root, environment)
                for key in ("cmake_path", "compiler", "debugger")}
    source, build = config.resolve_directories(project_root)
    status = managed_toolchain_status(project_root, config)
    tools_root = status["root"]
    if not config.auto_toolchain:
        tools_status = "手动配置（共享目录仅供 IDE 自动工具链使用）"
    elif status["ready"]:
        tools_status = "已找到完整工具链"
    elif not status["exists"]:
        tools_status = "目录不存在，请使用“安装 IDE 构建与调试环境”或将完整工具包放入该目录"
    else:
        labels = {"cmake_path": "CMake", "compiler": "C++ 编译器", "debugger": "调试器", "ninja_path": "Ninja"}
        missing = "、".join(labels.get(item, item) for item in status["missing"])
        tools_status = f"缺少 {missing}，请使用“安装 IDE 构建与调试环境”"
    return [f"IDE 工具目录：{tools_root}（{tools_status}）",
            f"工具链模式：{'IDE 自动管理' if config.auto_toolchain else '项目自定义'}",
            f"构建符号：{'稳定 ID 哈希' if config.hash_build_symbols else '可读源码名称'}",
            f"CMake：{detected['cmake_path'] or '未找到'}", f"生成器：{config.cmake_generator}",
            f"目标：{config.name} · {config.platform}",
            f"C++ 编译器：{detected['compiler'] or '由生成器选择'}",
            f"调试器：{detected['debugger'] or '未找到，请使用“安装 IDE 构建与调试环境”'}",
            f"生成目录：{source}", f"构建目录：{build}",
            f"运行工作目录：{config.resolve_working_directory(project_root)}",
            "断点/单步/变量：GDB 或 lldb-mi；环境仅用于子进程，不修改系统 PATH。"]
