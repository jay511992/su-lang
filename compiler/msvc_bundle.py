from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict
from uuid import uuid4

Progress = Callable[[str], None]


class MsvcBundleInspection(TypedDict):
    root: Path
    exists: bool
    ready: bool
    missing: tuple[str, ...]
    paths: dict[str, Path]
    manifest: dict[str, str]


_REQUIRED_PATHS = {
    "compiler": "compiler/bin/HostX64/x64/cl.exe",
    "compiler_x86": "compiler/bin/HostX64/x86/cl.exe",
    "linker": "compiler/bin/HostX64/x64/link.exe",
    "linker_x86": "compiler/bin/HostX64/x86/link.exe",
    "mfc_header": "compiler/atlmfc/include/afxwin.h",
    "mfc_release_library": "compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
    "mfc_debug_library": "compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
    "mfc_release_library_x86": "compiler/atlmfc/lib/spectre/x86/uafxcw.lib",
    "mfc_debug_library_x86": "compiler/atlmfc/lib/spectre/x86/uafxcwd.lib",
    "crt_release_library": "compiler/lib/x64/libcmt.lib",
    "crt_debug_library": "compiler/lib/x64/libcmtd.lib",
    "crt_release_library_x86": "compiler/lib/x86/libcmt.lib",
    "crt_debug_library_x86": "compiler/lib/x86/libcmtd.lib",
    "sdk_header": "windows_sdk/include/um/Windows.h",
    "sdk_ucrt_library": "windows_sdk/lib/ucrt/x64/ucrt.lib",
    "sdk_system_library": "windows_sdk/lib/um/x64/kernel32.lib",
    "sdk_ucrt_library_x86": "windows_sdk/lib/ucrt/x86/ucrt.lib",
    "sdk_system_library_x86": "windows_sdk/lib/um/x86/kernel32.lib",
    "resource_compiler": "windows_sdk/bin/x64/rc.exe",
    "debugger": "debuggers/x64/cdb.exe",
    "debugger_engine": "debuggers/x64/dbgeng.dll",
    "debugger_breakin": "debuggers/x64/breakin.exe",
    "resource_compiler_x86": "windows_sdk/bin/x86/rc.exe",
    "debugger_x86": "debuggers/x86/cdb.exe",
    "debugger_engine_x86": "debuggers/x86/dbgeng.dll",
    "debugger_breakin_x86": "debuggers/x86/breakin.exe",
}


def inspect_msvc_bundle(root: str | Path) -> MsvcBundleInspection:
    """检查 IDE 内置的 MSVC、MFC、Windows SDK 和 CDB 是否完整。"""
    bundle_root = Path(root).resolve()
    paths = {name: bundle_root / relative for name, relative in _REQUIRED_PATHS.items()}
    missing = tuple(name for name, path in paths.items() if not path.is_file())
    manifest: dict[str, str] = {}
    try:
        loaded = json.loads((bundle_root / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            manifest = {str(name): str(value) for name, value in loaded.items() if isinstance(value, (str, int))}
    except (OSError, UnicodeError, json.JSONDecodeError):
        pass
    if not manifest:
        missing = (*missing, "manifest")
    return {
        "root": bundle_root,
        "exists": bundle_root.is_dir(),
        "ready": not missing,
        "missing": missing,
        "paths": paths,
        "manifest": manifest,
    }


def portable_msvc_environment(
    root: str | Path,
    platform: str,
    base_environment: dict[str, str],
) -> tuple[dict[str, str], str]:
    """为 IDE 内置 MSVC 环境构造独立的 PATH、INCLUDE 和 LIB。"""
    bundle = inspect_msvc_bundle(root)
    if not bundle["ready"]:
        return dict(base_environment), "IDE 内置 MSVC/MFC 环境不完整"
    architecture = {"x64": "x64", "Win32": "x86"}.get(platform)
    if architecture is None:
        return dict(base_environment), f"IDE 内置 MSVC/MFC 环境暂不支持平台：{platform}"

    bundle_root = bundle["root"]
    compiler_root = bundle_root / "compiler"
    sdk_root = bundle_root / "windows_sdk"
    compiler_bin = compiler_root / "bin" / "HostX64" / architecture
    mfc_library = compiler_root / "atlmfc" / "lib" / "spectre" / architecture
    compiler_library = compiler_root / "lib" / architecture
    compiler_spectre_library = compiler_root / "lib" / "spectre" / architecture
    sdk_bin = sdk_root / "bin" / architecture
    sdk_ucrt_library = sdk_root / "lib" / "ucrt" / architecture
    sdk_um_library = sdk_root / "lib" / "um" / architecture
    compiler_library_entries = [mfc_library]
    if compiler_spectre_library.is_dir():
        compiler_library_entries.append(compiler_spectre_library)
    compiler_library_entries.append(compiler_library)

    required = (
        compiler_bin / "cl.exe",
        compiler_root / "include",
        compiler_root / "atlmfc" / "include" / "afxwin.h",
        mfc_library,
        sdk_root / "include" / "um" / "Windows.h",
        sdk_bin / "rc.exe",
        sdk_ucrt_library,
        sdk_um_library,
    )
    if any(not path.exists() for path in required):
        return dict(base_environment), f"IDE 内置 MSVC/MFC 缺少 {platform} 平台文件"

    environment = dict(base_environment)

    def set_value(name: str, value: str) -> None:
        for current in tuple(environment):
            if current.casefold() == name.casefold() and current != name:
                del environment[current]
        environment[name] = value

    old_path = next((value for name, value in environment.items() if name.casefold() == "path"), "")
    path_entries = [compiler_bin, sdk_bin, bundle_root / "debuggers" / architecture]
    path_entries.extend(Path(entry) for entry in old_path.split(os.pathsep) if entry)
    set_value("PATH", os.pathsep.join(str(path) for path in path_entries))
    set_value("INCLUDE", os.pathsep.join(str(path) for path in (
        compiler_root / "include",
        compiler_root / "atlmfc" / "include",
        sdk_root / "include" / "ucrt",
        sdk_root / "include" / "um",
        sdk_root / "include" / "shared",
        sdk_root / "include" / "winrt",
        sdk_root / "include" / "cppwinrt",
    )))
    set_value("LIB", os.pathsep.join(str(path) for path in (
        *compiler_library_entries,
        sdk_ucrt_library,
        sdk_um_library,
    )))
    set_value("LIBPATH", environment["LIB"])
    set_value("VCToolsInstallDir", str(compiler_root) + os.sep)
    set_value("VCINSTALLDIR", str(bundle_root / "VC") + os.sep)
    set_value("WindowsSdkDir", str(sdk_root) + os.sep)
    set_value("WindowsSDKVersion", bundle["manifest"].get("windows_sdk_version", "portable") + os.sep)
    return environment, ""


def _version_key(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("."))
    except ValueError:
        return ()


def _visual_studio_installations() -> list[Path]:
    roots = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe",
    ]
    vswhere = next((path for path in roots if path.is_file()), None)
    if vswhere is None:
        raise FileNotFoundError("未找到 Visual Studio Installer 的 vswhere.exe")
    completed = subprocess.run(
        [str(vswhere), "-products", "*", "-format", "json", "-utf8"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if completed.returncode:
        raise OSError((completed.stderr or completed.stdout or "Visual Studio 检测失败").strip())
    data = json.loads(completed.stdout)
    return [Path(str(item["installationPath"])) for item in data if isinstance(item, dict) and item.get("installationPath")]


def _select_msvc_source() -> tuple[Path, str, Path]:
    candidates: list[tuple[tuple[int, ...], Path, str, Path]] = []
    for installation in _visual_studio_installations():
        tools_root = installation / "VC" / "Tools" / "MSVC"
        if not tools_root.is_dir():
            continue
        for version_root in tools_root.iterdir():
            version = version_root.name
            if not (version_root / "bin" / "HostX64" / "x64" / "cl.exe").is_file():
                continue
            if not (version_root / "atlmfc" / "include" / "afxwin.h").is_file():
                continue
            mfc_library = version_root / "atlmfc" / "lib" / "spectre" / "x64"
            if not all((mfc_library / name).is_file() for name in ("uafxcw.lib", "uafxcwd.lib")):
                continue
            candidates.append((_version_key(version), version_root, version, installation))
    if not candidates:
        raise FileNotFoundError("本机没有找到同时包含 x64 编译器和 MFC 的 MSVC 环境")
    _key, source, version, installation = max(candidates, key=lambda item: item[0])
    return source, version, installation


def _windows_sdk_roots() -> list[Path]:
    result: list[Path] = []
    try:
        import winreg

        for registry_path in (
            r"SOFTWARE\Microsoft\Windows Kits\Installed Roots",
            r"SOFTWARE\WOW6432Node\Microsoft\Windows Kits\Installed Roots",
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, registry_path) as key:
                    value = Path(str(winreg.QueryValueEx(key, "KitsRoot10")[0]))
                    if value.is_dir() and value not in result:
                        result.append(value)
            except OSError:
                continue
    except ImportError:
        pass
    for program_files in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        candidate = Path(program_files) / "Windows Kits" / "10"
        if candidate.is_dir() and candidate not in result:
            result.append(candidate)
    return result


def _select_windows_sdk() -> tuple[Path, str]:
    candidates: list[tuple[tuple[int, ...], Path, str]] = []
    for root in _windows_sdk_roots():
        include_root = root / "Include"
        if not include_root.is_dir():
            continue
        for version_root in include_root.iterdir():
            version = version_root.name
            if not (version_root / "um" / "Windows.h").is_file():
                continue
            if not (root / "Lib" / version / "um" / "x64" / "kernel32.lib").is_file():
                continue
            if not (root / "bin" / version / "x64" / "rc.exe").is_file():
                continue
            candidates.append((_version_key(version), root, version))
    if not candidates:
        raise FileNotFoundError("本机没有找到完整的 Windows 10/11 SDK")
    _key, root, version = max(candidates, key=lambda item: item[0])
    return root, version


def _copy_directory(source: Path, destination: Path, progress: Progress | None) -> None:
    if progress is not None:
        progress(f"正在复制：{source}")
    shutil.copytree(source, destination)


def collect_msvc_bundle(destination: str | Path, progress: Progress | None = None) -> Path:
    """从本机 Visual Studio 与 Windows SDK 收集 IDE 私有的便携开发环境。"""
    target = Path(destination).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    msvc_source, msvc_version, installation = _select_msvc_source()
    sdk_source, sdk_version = _select_windows_sdk()
    debugger_source = sdk_source / "Debuggers"
    redist_source = installation / "VC" / "Redist" / "MSVC" / msvc_version
    if not debugger_source.is_dir():
        raise FileNotFoundError("Windows SDK 未安装 Debugging Tools for Windows")

    stage = target.parent / f".{target.name}-stage-{uuid4().hex}"
    previous = target.parent / f".{target.name}-previous-{uuid4().hex}"
    stage.mkdir()
    try:
        _copy_directory(msvc_source, stage / "compiler", progress)
        for name in ("Include", "Lib"):
            _copy_directory(sdk_source / name / sdk_version, stage / "windows_sdk" / name.lower(), progress)
        _copy_directory(sdk_source / "bin" / sdk_version, stage / "windows_sdk" / "bin", progress)
        sdk_redist = sdk_source / "Redist" / sdk_version
        if sdk_redist.is_dir():
            _copy_directory(sdk_redist, stage / "windows_sdk" / "redist", progress)
        _copy_directory(debugger_source, stage / "debuggers", progress)
        if redist_source.is_dir():
            _copy_directory(redist_source, stage / "redist", progress)
        license_source = installation / "Licenses"
        if license_source.is_dir():
            _copy_directory(license_source, stage / "licenses" / "visual_studio", progress)
        manifest = {
            "schema_version": "1",
            "msvc_version": msvc_version,
            "windows_sdk_version": sdk_version,
        }
        (stage / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        inspection = inspect_msvc_bundle(stage)
        if not inspection["ready"]:
            raise ValueError(f"收集后的 MSVC/MFC 环境不完整：{', '.join(inspection['missing'])}")
        if target.exists():
            target.rename(previous)
        try:
            stage.rename(target)
        except OSError:
            if previous.exists():
                previous.rename(target)
            raise
        if previous.exists():
            shutil.rmtree(previous)
    except BaseException:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)
        raise
    if progress is not None:
        progress(f"MSVC/MFC 便携环境已安装：{target}")
    return target
