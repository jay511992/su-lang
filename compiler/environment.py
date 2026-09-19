from __future__ import annotations

import json
import locale
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import TypedDict

from compiler.msvc_bundle import inspect_msvc_bundle, portable_msvc_environment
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


class MsvcEnvironment(TypedDict):
    compiler: str
    debugger: str
    environment: dict[str, str]
    vcvarsall: str
    error: str


_MSVC_ENVIRONMENT_CACHE: dict[tuple[str, str, str], MsvcEnvironment] = {}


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


def detect_msvc_environment(
    project_root: str | Path,
    configuration: BuildConfiguration,
) -> MsvcEnvironment:
    """返回可复用的 MSVC 环境，避免一次调试重复执行 vcvarsall。"""
    root = Path(project_root).resolve()
    cache_key = (
        str(root),
        json.dumps(configuration.to_dict(), ensure_ascii=False, sort_keys=True),
        str(ide_tools_root().resolve()),
    )
    cached = _MSVC_ENVIRONMENT_CACHE.get(cache_key)
    if cached is not None and _cached_msvc_environment_available(cached):
        return {**cached, "environment": dict(cached["environment"])}
    _MSVC_ENVIRONMENT_CACHE.pop(cache_key, None)
    status = _detect_msvc_environment_uncached(root, configuration)
    if not status["error"] and _cached_msvc_environment_available(status):
        if len(_MSVC_ENVIRONMENT_CACHE) >= 16:
            _MSVC_ENVIRONMENT_CACHE.pop(next(iter(_MSVC_ENVIRONMENT_CACHE)))
        _MSVC_ENVIRONMENT_CACHE[cache_key] = {
            **status,
            "environment": dict(status["environment"]),
        }
    return status


def _cached_msvc_environment_available(status: MsvcEnvironment) -> bool:
    """确认缓存指向的编译器和调试器仍然存在。"""
    compiler = status.get("compiler", "")
    debugger = status.get("debugger", "")
    return bool(compiler and Path(compiler).is_file()) and _has_mfc_headers(status["environment"]) and (
        not debugger or Path(debugger).is_file()
    )


def _detect_msvc_environment_uncached(
    project_root: str | Path,
    configuration: BuildConfiguration,
) -> MsvcEnvironment:
    """定位 MSVC 并加载对应平台的开发人员环境，同时验证 MFC 头文件。"""
    config = replace(configuration, environment=dict(configuration.environment), arguments=list(configuration.arguments))
    base_environment = tool_environment(project_root, process_environment(config.environment))
    configured = resolve_executable(config.compiler, project_root, base_environment) if config.compiler else ""
    # 手动模式必须服从项目明确选择的编译器，不能因为 IDE 自带 MSVC
    # 就静默覆盖配置；自动模式才优先采用 tools/msvc。
    if config.compiler and configured and not config.auto_toolchain:
        if Path(configured).name.casefold() != "cl.exe":
            return {"compiler": configured, "environment": base_environment, "vcvarsall": "",
                    "debugger": "", "error": "MFC 项目配置的编译器不是 cl.exe；请改用 MSVC 工具链。"}
        if _has_mfc_headers(base_environment):
            debugger = resolve_executable(config.debugger or "cdb.exe", project_root, base_environment)
            return {"compiler": configured, "debugger": debugger, "environment": base_environment,
                    "vcvarsall": "", "error": ""}
    portable_root = ide_tools_root() / "msvc"
    portable = inspect_msvc_bundle(portable_root)
    if portable["ready"]:
        portable_environment, portable_error = portable_msvc_environment(
            portable_root,
            config.platform,
            base_environment,
        )
        if not portable_error:
            compiler = _find_msvc_compiler(portable_environment)
            if compiler and _has_mfc_headers(portable_environment):
                return {
                    "compiler": compiler,
                    "debugger": str(portable["paths"]["debugger"]),
                    "environment": portable_environment,
                    "vcvarsall": str(portable_root / "manifest.json"),
                    "error": "",
                }
    compiler = configured or resolve_executable("cl.exe", project_root, base_environment)
    if compiler and Path(compiler).name.casefold() == "cl.exe" and _has_mfc_headers(base_environment):
        debugger = resolve_executable(config.debugger or "cdb.exe", project_root, base_environment)
        return {"compiler": compiler, "debugger": debugger, "environment": base_environment,
                "vcvarsall": "", "error": ""}
    if os.name != "nt":
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": "",
                "error": "MFC 只能在 Windows 上使用 MSVC 构建。"}

    vswhere = _find_vswhere(base_environment)
    if not vswhere:
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": "",
                "error": "未找到 Visual Studio Installer 的 vswhere.exe；请安装 Visual Studio 2022 C++ 桌面开发。"}
    try:
        completed = subprocess.run(
            [
                vswhere, "-latest", "-products", "*",
                "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property", "installationPath",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": "",
                "error": f"无法检测 Visual Studio：{error}"}
    installation = Path((completed.stdout or "").strip().splitlines()[0]) if completed.stdout.strip() else None
    vcvarsall = installation / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat" if installation else None
    if vcvarsall is None or not vcvarsall.is_file():
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": "",
                "error": "Visual Studio 未安装 MSVC C++ 生成工具；请添加“使用 C++ 的桌面开发”工作负载。"}
    architecture = {"Win32": "x86", "ARM64": "amd64_arm64"}.get(config.platform, "amd64")
    # 将 /c 后的命令拆成独立参数。若把整段 `call "路径" ...` 作为一个
    # 参数传入 subprocess，Windows 的命令行重组会把内部引号变成 `\"`，
    # cmd.exe 随后会把它当作路径字符，导致带空格的 VS 安装路径无法执行。
    command = ["cmd.exe", "/d", "/s", "/c", "call", str(vcvarsall), architecture, ">", "nul", "&&", "set"]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding=locale.getpreferredencoding(False),
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": str(vcvarsall),
                "error": f"无法加载 Visual Studio 开发人员环境：{error}"}
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "未知错误").strip()
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": str(vcvarsall),
                "error": f"Visual Studio 开发人员环境初始化失败：{detail}"}
    environment = dict(base_environment)
    for line in completed.stdout.splitlines():
        if "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name:
            # Windows 环境变量名不区分大小写。当前进程可能已有大写 PATH，
            # 而 vcvarsall 输出的是 Path；若直接追加会保留两份变量，后续
            # 解析取到旧 PATH，导致明明已加载 MSVC 仍找不到 cl.exe。
            for existing in tuple(environment):
                if existing.casefold() == name.casefold() and existing != name:
                    del environment[existing]
            environment[name] = value
    # 先按已加载环境的 PATH 逐项检查，避免 shutil.which 在测试隔离环境、
    # PATH 大小写重复或带引号目录时漏掉真实 cl.exe。
    compiler = _find_msvc_compiler(environment) or resolve_executable("cl.exe", project_root, environment)
    if not compiler:
        return {"compiler": "", "debugger": "", "environment": environment, "vcvarsall": str(vcvarsall),
                "error": "Visual Studio 环境已加载，但没有找到 cl.exe。"}
    if not _has_mfc_headers(environment):
        return {"compiler": compiler, "debugger": "", "environment": environment, "vcvarsall": str(vcvarsall),
                "error": "当前 Visual Studio 未安装 MFC。请在安装器中添加“适用于最新 v143 生成工具的 C++ MFC”。"}
    debugger = resolve_executable(config.debugger or "cdb.exe", project_root, environment)
    return {"compiler": compiler, "debugger": debugger, "environment": environment,
            "vcvarsall": str(vcvarsall), "error": ""}


def _find_vswhere(environment: dict[str, str]) -> str:
    def environment_value(name: str) -> str:
        return next((value for key, value in environment.items() if key.casefold() == name.casefold()), "")

    resolved = shutil.which("vswhere.exe", path=environment_value("PATH"))
    if resolved:
        return resolved
    roots = [
        environment_value("ProgramFiles(x86)"),
        environment_value("ProgramFiles"),
    ]
    for root in roots:
        candidate = Path(root) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        if root and candidate.is_file():
            return str(candidate)
    return ""


def _has_mfc_headers(environment: dict[str, str]) -> bool:
    include = next((value for name, value in environment.items() if name.casefold() == "include"), "")
    return any((Path(entry) / "afxwin.h").is_file() for entry in include.split(os.pathsep) if entry)


def _find_msvc_compiler(environment: dict[str, str]) -> str:
    """从已加载的 MSVC PATH 中定位 cl.exe，兼容 PATH/Path 两种大小写。"""
    path = next((value for name, value in environment.items() if name.casefold() == "path"), "")
    for entry in path.split(os.pathsep):
        if not entry:
            continue
        candidate = Path(entry.strip('"')) / "cl.exe"
        if candidate.is_file():
            return str(candidate.resolve())
    return ""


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


def mfc_environment_report(configuration: BuildConfiguration, project_root: str | Path) -> list[str]:
    """返回 MFC/MSVC 专用诊断，供窗口项目环境页显示。"""
    status = detect_msvc_environment(project_root, configuration)
    return [
        f"MFC 编译器：{status['compiler'] or '未找到'}",
        f"MFC 调试器：{status['debugger'] or '未找到 CDB'}",
        f"MSVC 环境来源：{status['vcvarsall'] or '已由当前进程提供/未找到'}",
        f"MFC 组件：{'可用' if not status['error'] else status['error']}",
        "MFC 调试环境：CDB 已随 tools/msvc 提供；IDE 的 CDB/DbgEng 交互后端尚未接入。",
    ]
