"""验证 MSVC/MinGW 的平台、发布参数和脱离 IDE 后的运行边界。"""

from __future__ import annotations

import json
import os
import struct
import subprocess
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.environment import detect_msvc_environment, resolve_toolchain_configuration
from compiler.msvc_bundle import _REQUIRED_PATHS
from debug.source_map import SourceMap
from model import project_metadata
from model.ast import DataType, Program, SourcePosition, Statement
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from services.build_service import BuildService

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"
OBJDUMP = ROOT / "tools" / "mingw64" / "bin" / "objdump.exe"
MINGW_RUNTIME_DLLS = {"libgcc_s_seh-1.dll", "libstdc++-6.dll", "libwinpthread-1.dll"}


@pytest.fixture
def portable_msvc_tools(tmp_path: Path, monkeypatch) -> Path:
    """构造完整但不可执行的工具链布局，避免公开仓库测试依赖本机专有组件。"""
    tools = tmp_path / "tools"
    bundle = tools / "msvc"
    for relative in _REQUIRED_PATHS.values():
        target = bundle / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"test-fixture-not-executable")
    (bundle / "compiler" / "include").mkdir(parents=True)
    (bundle / "manifest.json").write_text(
        json.dumps({"schema_version": "1", "msvc_version": "test", "windows_sdk_version": "test"}),
        encoding="utf-8",
    )
    monkeypatch.setattr("compiler.environment.ide_tools_root", lambda: tools)
    monkeypatch.setattr("compiler.environment._MSVC_ENVIRONMENT_CACHE", {})
    return tools


def _commands_for(
    program: Program,
    compiler: Path,
    target_kind: str = "executable",
    configuration: str = "Debug",
    root: Path | None = None,
) -> list[list[str]]:
    """仅提取直接构建命令；DUI 分组编译会返回多条 cl/link 命令。"""
    manager = BuildManager()
    config = BuildConfiguration(name=configuration, compiler=str(compiler), auto_toolchain=False)
    sources = [Path("main.cpp")]
    base = root or ROOT
    return manager._build_commands(
        program,
        base,
        config,
        base,
        str(compiler),
        target_kind,
        base,
        sources,
        Path("standalone.exe"),
        [],
    )


def _command_for(
    program: Program,
    compiler: Path,
    target_kind: str = "executable",
    configuration: str = "Debug",
) -> list[str]:
    """仅提取直接构建的最终命令，避免测试依赖文件系统发布流程。"""
    return _commands_for(program, compiler, target_kind, configuration)[0]


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装 IDE C++ 工具链")
def test_mingw_executable_uses_static_runtime_and_other_targets_do_not():
    program = create_project("console", name="独立运行测试")
    executable = _command_for(program, COMPILER)
    static_runtime = {"-static", "-static-libgcc", "-static-libstdc++"}
    assert static_runtime <= set(executable)

    for target_kind in ("static", "shared", "module"):
        library = _command_for(program, COMPILER, target_kind=target_kind)
        assert not static_runtime & set(library)

    clang_like = _command_for(program, COMPILER.with_name("clang++.exe"))
    assert not static_runtime & set(clang_like)


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装 IDE C++ 工具链")
def test_gnu_build_profiles_distinguish_debug_and_release_flags():
    program = create_project("console", name="构建配置测试")
    debug = _command_for(program, COMPILER, configuration="Debug")
    assert {"-g", "-O0"} <= set(debug)
    assert not {"-s", "-DNDEBUG"} & set(debug)

    release = _command_for(program, COMPILER, configuration="Release")
    assert {"-O2", "-DNDEBUG", "-ffunction-sections", "-fdata-sections",
            "-Wl,--gc-sections", "-s"} <= set(release)
    assert "-g" not in release

    rel_with_debug = _command_for(program, COMPILER, configuration="RelWithDebInfo")
    assert {"-g", "-O2", "-DNDEBUG"} <= set(rel_with_debug)
    assert "-s" not in rel_with_debug

    minimum_size = _command_for(program, COMPILER, configuration="MinSizeRel")
    assert {"-Os", "-DNDEBUG", "-Wl,--gc-sections", "-s"} <= set(minimum_size)

    static_library = _command_for(
        program,
        COMPILER,
        target_kind="static",
        configuration="Release",
    )
    assert {"-O2", "-DNDEBUG", "-ffunction-sections", "-fdata-sections"} <= set(static_library)
    assert not {"-Wl,--gc-sections", "-s"} & set(static_library)


def test_msvc_dui_build_profiles_distinguish_symbols_and_optimization(tmp_path: Path):
    program = create_project("window", name="窗口构建配置测试")
    compiler = Path("cl.exe")
    debug = _commands_for(program, compiler, configuration="Debug", root=tmp_path)
    assert any({"/Z7", "/Od"} <= set(command) for command in debug)
    assert any({"/DEBUG", "/OPT:NOICF"} <= set(command) for command in debug)

    release = _commands_for(program, compiler, configuration="Release", root=tmp_path)
    assert any({"/O2", "/DNDEBUG"} <= set(command) for command in release)
    assert any({"/OPT:REF", "/OPT:ICF"} <= set(command) for command in release)
    assert not any("/DEBUG" in command for command in release)

    rel_with_debug = _commands_for(program, compiler, configuration="RelWithDebInfo", root=tmp_path)
    assert any({"/Z7", "/O2", "/DNDEBUG"} <= set(command) for command in rel_with_debug)
    assert any({"/DEBUG", "/OPT:NOICF"} <= set(command) for command in rel_with_debug)

    minimum_size = _commands_for(program, compiler, configuration="MinSizeRel", root=tmp_path)
    assert any({"/O1", "/DNDEBUG"} <= set(command) for command in minimum_size)
    assert any({"/OPT:REF", "/OPT:ICF"} <= set(command) for command in minimum_size)


def test_msvc_dui_compiles_duilib_and_host_with_separate_encoding_rules(tmp_path: Path):
    """duilib 的 GBK 源码与 SuLang 的 UTF-8 生成代码必须分组编译。"""
    # 生成器会产出资源脚本；这里模拟编译工作区，验证 rc 编译与资源链接步骤。
    (tmp_path / "SuDuiResources.rc").write_text(
        '#include "SuDuiResources.h"\nSU_DUI_WINDOW_XML_ID RCDATA "SuDuiWindow.xml"\n',
        encoding="utf-8",
    )
    program = create_project("window", name="窗口编码测试")
    commands = _commands_for(program, Path("cl.exe"), root=tmp_path)
    duilib = next(command for command in commands if any("duilib_src" in item for item in command))
    assert "/std:c++17" in duilib
    assert "/utf-8" not in duilib
    host = next(command for command in commands if "main.cpp" in command and "/c" in command)
    assert {"/std:c++20", "/utf-8", "/wd4828"} <= set(host)
    # 窗体 XML 以 RCDATA 编入 EXE：rc.exe 产出 .res，链接命令必须把它作为输入。
    resource_command = next(command for command in commands if Path(command[0]).name.casefold() == "rc.exe")
    assert any(item.endswith("SuDuiResources.rc") for item in resource_command)
    assert any(item.endswith("SuDuiResources.res") for item in resource_command)
    link = next(command for command in commands if "/link" in command)
    assert any(item.endswith("SuDuiResources.res") for item in link)
    assert not any("uafxcw" in item or "_AFXDLL" in item for command in commands for item in command)


def test_msvc_console_command_uses_x86_native_flags():
    program = create_project("console", name="MsvcConsoleTest")
    manager = BuildManager()
    command = manager._build_commands(
        program,
        ROOT,
        BuildConfiguration(name="Release", platform="Win32", compiler="cl.exe", auto_toolchain=False),
        ROOT,
        "cl.exe",
        "executable",
        ROOT,
        [Path("main.cpp")],
        Path("console.exe"),
        [],
    )[0]
    assert command[0] == "cl.exe"
    assert "/MT" in command and "/O2" in command and "/DNDEBUG" in command
    assert "/SUBSYSTEM:CONSOLE" in command
    assert {"/OPT:REF", "/OPT:ICF", "/INCREMENTAL:NO"} <= set(command)

    debug = manager._build_commands(
        program,
        ROOT,
        BuildConfiguration(platform="Win32", compiler="cl.exe", auto_toolchain=False),
        ROOT,
        "cl.exe",
        "executable",
        ROOT,
        [Path("main.cpp")],
        Path("console.exe"),
        [],
    )[0]
    assert {"/Zi", "/Od", "/experimental:deterministic", "/DEBUG"} <= set(debug)
    assert any(item.startswith("/pathmap:") for item in debug)
    assert "/PDB:console.pdb" in debug


def test_release_profiles_and_platforms_use_separate_output_directories(tmp_path: Path):
    """不同发布配置不能覆盖同一位数下的已有产物。"""
    _, release = BuildConfiguration(name="Release").resolve_directories(tmp_path)
    _, minimum_size = BuildConfiguration(name="MinSizeRel").resolve_directories(tmp_path)
    _, win32 = BuildConfiguration(name="Release", platform="Win32").resolve_directories(tmp_path)
    _, arm64 = BuildConfiguration(name="Release", platform="ARM64").resolve_directories(tmp_path)

    assert release == tmp_path / "build" / "64" / "Release"
    assert minimum_size == tmp_path / "build" / "64" / "MinSizeRel"
    assert win32 == tmp_path / "build" / "32" / "Release"
    assert arm64 == tmp_path / "build" / "ARM64" / "Release"


def test_target_triple_and_pe_machine_reject_false_win32_output(tmp_path: Path):
    """Win32 目录不能接收 GNU x64 工具链生成的 PE 文件。"""
    manager = BuildManager()
    assert manager._target_triple_architecture("x86_64-w64-mingw32") == "x64"
    assert manager._target_triple_architecture("i686-w64-mingw32") == "x86"
    assert manager._target_triple_architecture("aarch64-w64-mingw32") == "ARM64"

    executable = tmp_path / "wrong.exe"
    content = bytearray(0x88)
    content[:2] = b"MZ"
    struct.pack_into("<I", content, 0x3C, 0x80)
    content[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", content, 0x84, 0x8664)
    executable.write_bytes(content)

    error = manager._binary_platform_error(executable, "Win32")
    assert "Win32" in error and "x64" in error and "停止发布" in error
    assert not manager._binary_platform_error(executable, "x64")

    invalid = tmp_path / "invalid.exe"
    invalid.write_bytes(b"not-pe")
    assert "无法读取" in manager._binary_platform_error(invalid, "x64")


@pytest.mark.parametrize("platform", ["Win32", "x64"])
@pytest.mark.skipif(os.name != "nt", reason="Windows 托管工具链解析")
def test_managed_windows_platform_accepts_portable_msvc(platform: str, portable_msvc_tools: Path):
    """存在对应位数 MSVC 时，Windows 托管配置应直接通过预检。"""
    available, message = BuildService().inspect_toolchain(
        BuildConfiguration(platform=platform),
        program=create_project("console", name="平台预检"),
    )
    assert available, message
    assert not message


@pytest.mark.parametrize(("platform", "architecture"), [("Win32", "x86"), ("x64", "x64")])
@pytest.mark.skipif(os.name != "nt", reason="Windows 托管工具链解析")
def test_managed_windows_report_uses_effective_msvc_without_program(
    platform: str,
    architecture: str,
    portable_msvc_tools: Path,
):
    """环境报告和无项目预检必须识别目标位数对应的 MSVC/CDB。"""
    service = BuildService()
    configuration = BuildConfiguration(platform=platform)

    available, message = service.inspect_toolchain(configuration)
    report = service.environment_report(configuration, ROOT)

    assert available, message
    assert any(f"HostX64\\{architecture}\\cl.exe" in item for item in report)
    assert any(f"debuggers\\{architecture}\\cdb.exe" in item for item in report)
    assert any("断点/单步/变量：CDB/PDB" in item for item in report)
    assert any(item.startswith("MSVC 编译器：") for item in report)


@pytest.mark.parametrize(("platform", "architecture"), [("Win32", "x86"), ("x64", "x64")])
@pytest.mark.skipif(os.name != "nt", reason="Windows 托管工具链解析")
def test_managed_windows_resolves_portable_msvc(
    tmp_path: Path,
    monkeypatch,
    platform: str,
    architecture: str,
):
    """Windows 托管配置运行时解析对应 MSVC，项目无需保存绝对路径。"""
    tools = tmp_path / "tools"
    compiler = tools / "msvc" / "compiler" / "bin" / "HostX64" / architecture / "cl.exe"
    debugger = tools / "msvc" / "debuggers" / architecture / "cdb.exe"
    compiler.parent.mkdir(parents=True)
    debugger.parent.mkdir(parents=True)
    compiler.write_bytes(b"cl")
    debugger.write_bytes(b"cdb")
    monkeypatch.setattr("compiler.environment.ide_tools_root", lambda: tools)

    resolved = resolve_toolchain_configuration(
        BuildConfiguration(platform=platform, auto_toolchain=True),
        tmp_path,
    )

    assert resolved.compiler == str(compiler)
    assert resolved.debugger == str(debugger)
    assert resolved.auto_toolchain


def test_normal_and_debug_build_reuse_separate_msvc_artifacts(tmp_path: Path):
    config = BuildConfiguration()
    status = detect_msvc_environment(tmp_path, config)
    if os.name != "nt" or status["error"]:
        pytest.skip("未安装 MSVC 工具链")
    manager = BuildManager()
    program = create_project("console", name="DebugCache")
    statement = Statement(text='输出调试文本 ("缓存")', source_position=SourcePosition(999, 1))
    next(program.all_subroutines()).statements = [statement]
    normal = manager.build(program, tmp_path, config)
    debug = manager.build(program, tmp_path, config, operation="debug")
    assert normal.success, normal.output
    assert debug.success, debug.output
    assert normal.output_path is not None and debug.output_path is not None
    assert normal.output_path != debug.output_path
    assert normal.output_path.is_file() and debug.output_path.with_suffix(".pdb").is_file()
    assert manager.launch_executable(program, tmp_path, config, debug_build=True) == str(debug.output_path)
    assert debug.generated_project is not None
    mapping = SourceMap.from_generated(debug.generated_project.files)
    entry = mapping.generated_for_breakpoint(program.code_files[0].id, 999, statement.id)[0]
    assert entry.source_line != 999

    program.metadata[project_metadata.KEY_WORKSPACE_SESSION] = {"active_index": 0}
    program.metadata[project_metadata.KEY_DEBUG_BREAKPOINTS] = [{"statement_id": statement.id}]
    config.arguments = ["运行参数"]
    project_metadata.set_build_configuration(program.metadata, config)
    for operation in ("build", "debug"):
        cached = manager.build(program, tmp_path, config, operation=operation)
        assert cached.success and not cached.commands, cached.output
    debug.output_path.with_suffix(".pdb").unlink()
    repaired = manager.build(program, tmp_path, config, operation="debug")
    assert repaired.success and repaired.commands, repaired.output
    assert debug.output_path.with_suffix(".pdb").is_file()
    statement.text = '输出调试文本 ("源码已修改")'
    updated = manager.build(program, tmp_path, config, operation="debug")
    assert updated.success and updated.commands, updated.output
    assert manager.build(program, tmp_path, config, operation="clean").success
    assert not normal.output_path.exists() and not debug.output_path.exists()
    assert all(not path.exists() for path in debug.generated)


def test_launch_only_uses_current_platform_and_configuration_output(tmp_path: Path):
    """默认启动不能回退到可能属于其他发布配置的旧扁平产物。"""
    manager = BuildManager()
    program = create_project("console", name="启动目标测试")
    config = BuildConfiguration(name="Release", platform="x64")
    expected = manager.executable_path(program, tmp_path, config)
    assert expected is not None

    legacy = expected.parent.parent / expected.name
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b"legacy")
    assert not manager.launch_executable(program, tmp_path, config)

    expected.parent.mkdir(parents=True, exist_ok=True)
    content = bytearray(0x88)
    content[:2] = b"MZ"
    struct.pack_into("<I", content, 0x3C, 0x80)
    content[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", content, 0x84, 0x8664)
    expected.write_bytes(content)
    assert manager.launch_executable(program, tmp_path, config) == str(expected.resolve())


@pytest.mark.skipif(not COMPILER.is_file() or not OBJDUMP.is_file(), reason="未安装 IDE C++ 工具链")
def test_release_executable_is_smaller_and_has_no_mingw_runtime_dependency(tmp_path: Path):
    program = create_project("console", name="独立运行测试")
    manager = BuildManager()
    debug = manager.build(
        program,
        tmp_path,
        BuildConfiguration(compiler=str(COMPILER), auto_toolchain=False),
        operation="rebuild",
    )
    assert debug.success, debug.output
    assert debug.output_path is not None
    release = manager.build(
        program,
        tmp_path,
        BuildConfiguration(name="Release", compiler=str(COMPILER), auto_toolchain=False),
        operation="rebuild",
    )
    assert release.success, release.output
    assert release.output_path is not None
    assert release.output_path.stat().st_size < debug.output_path.stat().st_size

    dependencies = {
        line.split(":", 1)[1].strip().casefold()
        for line in subprocess.check_output(
            [str(OBJDUMP), "-p", str(release.output_path)], text=True, encoding="utf-8"
        ).splitlines()
        if "DLL Name:" in line
    }
    assert not dependencies & {item.casefold() for item in MINGW_RUNTIME_DLLS}

    environment = os.environ.copy()
    environment["PATH"] = os.pathsep.join(
        item for item in environment.get("PATH", "").split(os.pathsep)
        if Path(item).resolve() != COMPILER.parent.resolve()
    )
    execution = subprocess.run(
        [str(release.output_path)],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=environment,
        timeout=10,
    )
    assert execution.returncode == 0, execution.stderr


@pytest.mark.skipif(not COMPILER.is_file() or not OBJDUMP.is_file(), reason="未安装 IDE C++ 工具链")
def test_mingw_shared_library_publishes_runtime_dlls(tmp_path: Path):
    program = create_project("dynamic_library", name="动态库发布测试")
    routine = program.assemblies[0].subroutines[0]
    routine.return_type = DataType("文本型")
    routine.statements = [
        Statement(text="打印输出（“运行库”）"),
        Statement(text="返回（“运行库”）"),
    ]
    result = BuildManager().build(
        program,
        tmp_path,
        BuildConfiguration(name="Release", compiler=str(COMPILER), auto_toolchain=False),
        operation="rebuild",
    )
    assert result.success, result.output
    assert result.output_path is not None
    published = {path.name.casefold() for path in result.output_path.parent.iterdir()}

    dependencies = subprocess.check_output(
        [str(OBJDUMP), "-p", str(result.output_path)], text=True, encoding="utf-8"
    )
    assert "DLL Name: libstdc++-6.dll" in dependencies
    required_runtime = {
        item.casefold()
        for item in MINGW_RUNTIME_DLLS
        if f"DLL Name: {item}".casefold() in dependencies.casefold()
    }
    assert required_runtime <= published
    assert {item.casefold() for item in MINGW_RUNTIME_DLLS} & published == required_runtime


@pytest.mark.skipif(not COMPILER.is_file() or not OBJDUMP.is_file(), reason="未安装 IDE C++ 工具链")
def test_mingw_simple_shared_library_does_not_copy_unused_runtime_dlls(tmp_path: Path):
    program = create_project("dynamic_library", name="轻量动态库测试")
    result = BuildManager().build(
        program,
        tmp_path,
        BuildConfiguration(name="Release", compiler=str(COMPILER), auto_toolchain=False),
        operation="rebuild",
    )
    assert result.success, result.output
    assert result.output_path is not None
    published = {path.name.casefold() for path in result.output_path.parent.iterdir()}
    assert not published & {item.casefold() for item in MINGW_RUNTIME_DLLS}


@pytest.mark.parametrize(("platform", "architecture"), [("Win32", "x86"), ("x64", "x64")])
def test_windows_environment_dialog_uses_msvc_pair(qtbot, portable_msvc_tools, platform, architecture):
    from ui.build_environment_dialog import BuildConfigurationDialog

    dialog = BuildConfigurationDialog(BuildConfiguration(platform=platform), tab="environment")
    qtbot.addWidget(dialog)
    dialog.detect_environment()
    report = dialog.detection_output.toPlainText()
    assert "cl.exe" in report and "cdb.exe" in report
    assert "GDB" not in report and "CMake" not in report
    assert not dialog.auto_button.isEnabled()
    assert dialog.values().compiler == dialog.values().debugger == ""
    dialog.managed_toolchain_check.setChecked(False)
    assert dialog.auto_button.isEnabled()
    assert not dialog.detection_output.toPlainText()
    dialog.auto_detect_tools()
    config = dialog.values()
    assert Path(config.compiler).parts[-2:] == (architecture, "cl.exe")
    assert Path(config.debugger).parts[-2:] == (architecture, "cdb.exe")
    dialog.compiler_edit.setText("custom/cl.exe")
    dialog.platform_edit.setCurrentText("Win32" if platform == "x64" else "x64")
    assert dialog.compiler_edit.text() == "custom/cl.exe"
    assert not dialog.debugger_edit.text()
    assert not dialog.detection_output.toPlainText()


def test_project_compatibility_uses_managed_configuration(qtbot, portable_msvc_tools):
    from modules.compatibility import detect_toolchain
    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    assert detect_toolchain("", operating_system="windows") == "msvc"
    window = MainWindow()
    qtbot.addWidget(window)
    document = ProjectDocument.create_default()
    window._activate_project_document(document)
    assert document.program.module_references
    assert not any("mingw" in line.lower() for line in window._support_library_diagnostics())
    assert window._effective_build_configuration().compiler.endswith("cl.exe")
    assert not document.get_build_configuration().compiler


@pytest.mark.skipif(os.name != "nt", reason="Windows 托管平台检查")
def test_unmanaged_platform_keeps_source_generation_available(tmp_path):
    config = BuildConfiguration(platform="ARM64")
    available, message = BuildService().inspect_toolchain(config, project_root=tmp_path)
    assert not available and "ARM64" in message
    program = create_project("console", "生成测试")
    result = BuildManager().build(program, tmp_path, config)
    assert not result.success and message in result.output
    _, paths = BuildManager().generate(program, tmp_path, config)
    assert paths
