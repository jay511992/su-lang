from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import shutil
import sys

from model.build_configuration import BuildConfiguration


def ide_tools_root() -> Path:
    """Portable tools live beside the application, independent of project/CWD."""
    application = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return application / "tools"


def ide_tool_directories(project_root: str | Path = ".") -> tuple[Path, ...]:
    roots = (ide_tools_root(), Path(project_root).resolve() / ".eide" / "tools")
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


def resolve_toolchain_configuration(configuration: BuildConfiguration, project_root: str | Path = ".") -> BuildConfiguration:
    """Resolve machine paths without writing them to project metadata/history."""
    config = replace(configuration, environment=dict(configuration.environment), arguments=list(configuration.arguments))
    config.validate()
    if not config.auto_toolchain:
        return config
    # Bundle GCC and GDB together; do not pair a MSVC build with GDB merely
    # because the debugger is found on PATH.
    for root in (ide_tools_root(), Path(project_root).resolve() / ".eide/tools"):
        bundled = {"cmake_path": root / "cmake/bin/cmake.exe", "compiler": root / "mingw64/bin/g++.exe",
                   "debugger": root / "mingw64/bin/gdb.exe", "ninja_path": root / "ninja/ninja.exe"}
        if os.name == "nt" and all(path.is_file() for path in bundled.values()):
            return replace(config, cmake_generator="Ninja", platform="native",
                           cmake_path=str(bundled["cmake_path"]), compiler=str(bundled["compiler"]),
                           debugger=str(bundled["debugger"]))
    detected = detect_toolchain(project_root, config)
    if detected.get("cmake_path"):
        config.cmake_path = detected["cmake_path"]
    if not config.debugger and config.cmake_generator.startswith("Ninja"):
        config.debugger = detected.get("debugger", "")
    if config.cmake_generator.startswith("Ninja") and not config.compiler:
        config.compiler = detected.get("compiler", "")
    return config


def environment_report(configuration: BuildConfiguration, project_root: str | Path) -> list[str]:
    config = resolve_toolchain_configuration(configuration, project_root)
    environment = tool_environment(project_root, process_environment(config.environment))
    detected = {key: resolve_executable(getattr(config, key), project_root, environment)
                for key in ("cmake_path", "compiler", "debugger")}
    source, build = config.resolve_directories(project_root)
    return [f"IDE 工具目录：{ide_tools_root()}",
            f"工具链模式：{'IDE 自动管理' if config.auto_toolchain else '项目自定义'}",
            f"CMake：{detected['cmake_path'] or '未找到'}", f"生成器：{config.cmake_generator}",
            f"目标：{config.name} · {config.platform}",
            f"C++ 编译器：{detected['compiler'] or '由生成器选择'}",
            f"调试器：{detected['debugger'] or '未找到，请使用“安装 IDE 构建与调试环境”'}",
            f"生成目录：{source}", f"构建目录：{build}",
            f"运行工作目录：{config.resolve_working_directory(project_root)}",
            "断点/单步/变量：GDB 或 lldb-mi；环境仅用于子进程，不修改系统 PATH。"]
