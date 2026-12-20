from __future__ import annotations

import os
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

from model.build_configuration import BuildConfiguration

# 所有项目共用 IDE 随附工具目录；检测、诊断与安装器依赖这些相对路径，
# 调整布局时须同步安装器、发布脚本和 tools/README.md，不能写入开发机绝对路径。
_BUNDLED_TOOL_RELATIVE_PATHS = {
    "cmake_path": ("cmake", "bin", "cmake.exe"),
    "compiler": ("llvm", "bin", "x86_64-w64-mingw32-clang++.exe"),
    "debugger": ("llvm", "bin", "lldb-mi.exe"),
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
        # LLVM 是内置托管工具链；额外工具只影响子进程 PATH。
        for relative in ("llvm/bin", "bin", "."):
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


def managed_platform_error(config: BuildConfiguration) -> str:
    """托管平台限制只用于实际编译和环境检测，生成源码仍可跨平台。"""
    if os.name == "nt" and config.auto_toolchain and config.platform not in {"Win32", "x64"}:
        return f"IDE 托管的 LLVM-MinGW 不支持 {config.platform}，请选择 Win32 或 x64，或手动指定工具链。"
    return ""


def _windows_tool_paths(platform: str) -> tuple[str, str]:
    """编译器和调试器必须来自同一目标平台。缺少便携工具时由本机环境解析。"""
    architecture = {"Win32": "x86", "x64": "x64"}.get(platform)
    if architecture:
        root = ide_tools_root() / "llvm/bin"
        triple = "i686" if architecture == "x86" else "x86_64"
        debugger = root.parent / "debuggers/x86/lldb-mi.exe" if architecture == "x86" else root / "lldb-mi.exe"
        return str(root / f"{triple}-w64-mingw32-clang++.exe"), str(debugger)
    return "", ""


def detect_toolchain(project_root: str | Path = ".", configuration: BuildConfiguration | None = None) -> dict[str, str]:
    config = configuration or BuildConfiguration()
    root = Path(project_root).resolve()
    environment = tool_environment(root, process_environment(config.environment))

    def first_available(candidates: list[str]) -> str:
        return next((resolved for candidate in candidates
                     if (resolved := resolve_executable(candidate, root, environment))), "")

    if os.name == "nt":
        # 托管配置按平台解析，编译器和 LLDB 必须与目标位数匹配。
        compiler_path, debugger_path = _windows_tool_paths(config.platform)
        compiler = resolve_executable(compiler_path, root, environment)
        debugger = resolve_executable(debugger_path, root, environment)
        if not config.auto_toolchain:
            if config.compiler:
                compiler = resolve_executable(config.compiler, root, environment)
            if config.debugger:
                debugger = resolve_executable(config.debugger, root, environment)
            elif config.compiler:
                debugger = ""
    else:
        compiler = first_available([config.compiler, "g++", "clang++", "c++"])
        debugger = first_available([config.debugger, "gdb", "lldb-mi"])
    return {
        "cmake_path": first_available([config.cmake_path, "cmake", "cmake.exe"]),
        "compiler": compiler,
        "debugger": debugger,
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
    if config.auto_toolchain and os.name == "nt":
        if error := managed_platform_error(config):
            raise ValueError(error)
        # 直接构建只要求 LLVM 工具；CMake/Ninja 为可选的导出构建入口。
        required = [root / "llvm/bin" / name for name in (
            "x86_64-w64-mingw32-clang++.exe", "i686-w64-mingw32-clang++.exe", "lldb-mi.exe",
            "llvm-ar.exe", "ld.lld.exe", "llvm-windres.exe")]
        required.append(root / "llvm/debuggers/x86/lldb-mi.exe")
        missing = tuple(path.name for path in required if not path.is_file())
        return {
            "root": root,
            "exists": root.is_dir(),
            "ready": not missing,
            "detected": detected,
            "missing": missing,
        }
    # Manual profiles are allowed to use user supplied paths; shared bundle
    # readiness is therefore informational and must not mark them unusable.
    missing = tuple(inspect_bundled_toolchain(root)["missing"]) if config.auto_toolchain else ()
    return {"root": root, "exists": root.is_dir(), "ready": not missing,
            "detected": detected, "missing": missing}


def resolve_toolchain_configuration(configuration: BuildConfiguration, project_root: str | Path = ".") -> BuildConfiguration:
    """Resolve machine paths without writing them to project metadata/history."""
    config = replace(configuration, environment=dict(configuration.environment), arguments=list(configuration.arguments))
    config.validate()
    if not config.auto_toolchain:
        return config
    if os.name == "nt" and config.platform in {"Win32", "x64"}:
        compiler, debugger = _windows_tool_paths(config.platform)
        return replace(config, compiler=compiler, debugger=debugger)
    if os.name == "nt":
        # 非托管目标仍允许生成源码和清理产物，实际编译前由服务检查架构。
        return config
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
        tools_status = "目录不存在，请将完整 LLVM-MinGW 工具包解压到 tools/llvm"
    else:
        labels = {
            "cmake_path": "CMake", "compiler": "C++ 编译器", "debugger": "调试器", "ninja_path": "Ninja",
        }
        missing = "、".join(labels.get(item, item) for item in status["missing"])
        tools_status = f"缺少 {missing}，请检查 tools/llvm 工具包完整性"
    debugger_summary = (
        "断点/单步/变量：LLDB/DWARF；环境仅用于子进程，不修改系统 PATH。"
    )
    export_tools = [] if os.name == "nt" else [
        f"CMake：{detected['cmake_path'] or '未找到'}", f"生成器：{config.cmake_generator}",
    ]
    compiler_label = detected["compiler"] or (f"未找到 {config.compiler}" if config.compiler else "未指定")
    debugger_label = detected["debugger"] or (f"未找到 {config.debugger}" if config.debugger else "未指定")
    return [f"IDE 工具目录：{tools_root}（{tools_status}）",
            f"工具链模式：{'IDE 自动管理' if config.auto_toolchain else '项目自定义'}",
            f"构建符号：{'稳定 ID 哈希' if config.hash_build_symbols else '可读源码名称'}",
            *export_tools,
            f"目标：{config.name} · {config.platform}",
            f"C++ 编译器：{compiler_label}",
            f"调试器：{debugger_label}",
            f"生成目录：{source}", f"构建目录：{build}",
            f"运行工作目录：{config.resolve_working_directory(project_root)}",
            debugger_summary]
