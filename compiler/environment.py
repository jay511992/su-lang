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

# 所有项目共用 IDE 随附工具目录；检测、诊断与安装器依赖这些相对路径，
# 调整布局时须同步安装器、发布脚本和 tools/README.md，不能写入开发机绝对路径。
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
        # MSVC/CDB 是内置托管工具链；GCC/Clang 等仅在用户手动配置或
        # 项目私有工具目录中提供时加入子进程 PATH。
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
        return f"IDE 托管的 MSVC/CDB 不支持 {config.platform}，请选择 Win32 或 x64，或手动指定工具链。"
    return ""


def _windows_tool_paths(platform: str) -> tuple[str, str]:
    """编译器和调试器必须来自同一目标平台。缺少便携工具时由本机环境解析。"""
    architecture = {"Win32": "x86", "x64": "x64"}.get(platform)
    if architecture:
        root = ide_tools_root() / "msvc"
        compiler = root / "compiler" / "bin" / "HostX64" / architecture / "cl.exe"
        debugger = root / "debuggers" / architecture / "cdb.exe"
        if compiler.is_file() and debugger.is_file():
            return str(compiler), str(debugger)
    return "cl.exe", "cdb.exe"


def detect_toolchain(project_root: str | Path = ".", configuration: BuildConfiguration | None = None) -> dict[str, str]:
    config = configuration or BuildConfiguration()
    root = Path(project_root).resolve()
    environment = tool_environment(root, process_environment(config.environment))

    def first_available(candidates: list[str]) -> str:
        return next((resolved for candidate in candidates
                     if (resolved := resolve_executable(candidate, root, environment))), "")

    if os.name == "nt":
        # 托管配置按平台解析，手动填充也只推荐与该位数匹配的 MSVC/CDB。
        compiler_path, debugger_path = _windows_tool_paths(config.platform)
        compiler = resolve_executable(compiler_path, root, environment)
        debugger = resolve_executable(debugger_path, root, environment)
        if not config.auto_toolchain:
            if config.compiler:
                compiler = resolve_executable(config.compiler, root, environment)
            if config.debugger:
                debugger = resolve_executable(config.debugger, root, environment)
            elif Path(config.compiler).name.casefold() not in {"", "cl.exe", "cl"}:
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
        # Windows 普通项目的托管工具链是 MSVC/CDB，不再要求已经移除的
        # CMake、Ninja 和 MinGW 目录存在。
        msvc = inspect_msvc_bundle(root / "msvc")
        missing = tuple(f"msvc:{item}" for item in msvc["missing"])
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
    return bool(compiler and Path(compiler).is_file()) and _has_dui_headers(status["environment"]) and (
        not debugger or Path(debugger).is_file()
    )


def _detect_msvc_environment_uncached(
    project_root: str | Path,
    configuration: BuildConfiguration,
) -> MsvcEnvironment:
    """定位 MSVC 并加载对应平台的开发人员环境，同时验证 DUI 头文件。"""
    config = replace(configuration, environment=dict(configuration.environment), arguments=list(configuration.arguments))
    base_environment = tool_environment(project_root, process_environment(config.environment))
    configured = resolve_executable(config.compiler, project_root, base_environment) if config.compiler else ""
    # 手动模式必须服从项目明确选择的编译器，不能因为 IDE 自带 MSVC
    # 就静默覆盖配置；自动模式才优先采用 tools/msvc。
    if config.compiler and configured and not config.auto_toolchain:
        if Path(configured).name.casefold() != "cl.exe":
            return {"compiler": configured, "environment": base_environment, "vcvarsall": "",
                    "debugger": "", "error": "DUI 项目配置的编译器不是 cl.exe；请改用 MSVC 工具链。"}
        # 手动选择 IDE 随附的 cl.exe 时仍需加载对应平台的 INCLUDE/LIB/PATH；
        # 否则编译器虽然存在，但找不到标准库和 Windows SDK。
        portable_root = ide_tools_root() / "msvc"
        portable = inspect_msvc_bundle(portable_root)
        if portable["ready"] and Path(configured).resolve().is_relative_to(portable_root.resolve()):
            portable_environment, portable_error = portable_msvc_environment(
                portable_root,
                config.platform,
                base_environment,
            )
            if not portable_error and _has_dui_headers(portable_environment):
                debugger = resolve_executable(config.debugger or "cdb.exe", project_root, portable_environment)
                return {"compiler": configured, "debugger": debugger,
                        "environment": portable_environment,
                        "vcvarsall": str(portable_root / "manifest.json"), "error": ""}
        if _has_dui_headers(base_environment):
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
            if compiler and _has_dui_headers(portable_environment):
                debugger_path = portable_root / "debuggers" / ("x86" if config.platform == "Win32" else "x64") / "cdb.exe"
                if not debugger_path.is_file():
                    return {"compiler": compiler, "debugger": "", "environment": portable_environment,
                            "vcvarsall": str(portable_root / "manifest.json"),
                            "error": f"IDE 内置 MSVC 缺少 {config.platform} 平台 CDB。"}
                return {
                    "compiler": compiler,
                    "debugger": str(debugger_path),
                    "environment": portable_environment,
                    "vcvarsall": str(portable_root / "manifest.json"),
                    "error": "",
                }
    compiler = configured or resolve_executable("cl.exe", project_root, base_environment)
    if compiler and Path(compiler).name.casefold() == "cl.exe" and _has_dui_headers(base_environment):
        debugger = resolve_executable(config.debugger or "cdb.exe", project_root, base_environment)
        return {"compiler": compiler, "debugger": debugger, "environment": base_environment,
                "vcvarsall": "", "error": ""}
    if os.name != "nt":
        return {"compiler": "", "debugger": "", "environment": base_environment, "vcvarsall": "",
                "error": "DUI 只能在 Windows 上使用 MSVC 构建。"}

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
    if not _has_dui_headers(environment):
        return {"compiler": compiler, "debugger": "", "environment": environment, "vcvarsall": str(vcvarsall),
                "error": "未找到 IDE 内置的 duilib 源码（third_party/duilib）。请重新安装完整的 SuLang IDE。"}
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


def _has_dui_headers(environment: dict[str, str]) -> bool:
    """DUI 后端使用 IDE 内置 duilib 源码，不再依赖 Visual Studio 的 MFC/ATL。"""
    del environment
    duilib_header = Path(__file__).resolve().parents[1] / "third_party" / "duilib" / "DuiLib" / "UIlib.h"
    return duilib_header.is_file()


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
        tools_status = "目录不存在，请使用“收集本机 MSVC/CDB 环境”或将完整 tools/msvc 放入该目录"
    else:
        labels = {
            "cmake_path": "CMake", "compiler": "C++ 编译器", "debugger": "调试器", "ninja_path": "Ninja",
            "msvc:compiler": "MSVC 编译器", "msvc:linker": "MSVC 链接器",
            "msvc:debugger": "CDB", "msvc:debugger_engine": "DbgEng", "msvc:manifest": "MSVC 清单",
        }
        missing = "、".join(labels.get(item, item) for item in status["missing"])
        tools_status = f"缺少 {missing}，请使用“收集本机 MSVC/CDB 环境”"
    debugger_summary = (
        "断点/单步/变量：CDB/PDB；环境仅用于子进程，不修改系统 PATH。"
        if Path(config.compiler).name.casefold() == "cl.exe"
        else "手动配置请确认编译器与调试器匹配。环境仅用于子进程，不修改系统 PATH。"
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


def dui_environment_report(configuration: BuildConfiguration, project_root: str | Path) -> list[str]:
    """返回 DUI/MSVC 专用诊断，供窗口项目环境页显示。"""
    status = detect_msvc_environment(project_root, configuration)
    return [
        f"MSVC 编译器：{status['compiler'] or '未找到'}",
        f"MSVC 调试器：{status['debugger'] or '未找到 CDB'}",
        f"MSVC 环境来源：{status['vcvarsall'] or '已由当前进程提供/未找到'}",
        f"MSVC/DUI 组件：{'可用' if not status['error'] else status['error']}",
        "MSVC 调试环境：CDB/PDB 后端已启用，可用于普通控制台、窗口和 DUI 项目。",
    ]
