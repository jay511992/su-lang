import os
import subprocess
from pathlib import Path

import pytest

import compiler.build_manager as build_manager_module
from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppProject
from model.ast import Assembly, CodeFile, DataType, ModuleReference, Parameter, Program, Statement, Subroutine, Variable
from model.build_configuration import BuildConfiguration
from model.resources import ProjectResource


def test_build_dry_run_has_no_file_system_side_effects(tmp_path):
    """验证 build 预演只返回命令计划，不创建生成或构建目录。"""
    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="missing-compiler")

    result = manager.build(Program(name="预演项目"), tmp_path, configuration, dry_run=True)

    assert result.success is True
    assert result.dry_run is True
    assert result.commands
    assert not (tmp_path / ".sulang").exists()
    assert not (tmp_path / "build").exists()


def test_clean_dry_run_does_not_delete_build_directory(tmp_path):
    """验证 clean 预演保留现有构建产物。"""
    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False)
    _source_dir, build_dir = configuration.resolve_directories(tmp_path)
    build_dir.mkdir(parents=True)
    artifact = build_dir / "existing.exe"
    artifact.write_text("binary", encoding="utf-8")

    result = manager.build(Program(name="预演项目"), tmp_path, configuration, dry_run=True, operation="clean")

    assert result.success is True
    assert result.dry_run is True
    assert artifact.read_text(encoding="utf-8") == "binary"


def test_build_rejects_unknown_operation_before_writing(tmp_path):
    """验证未知构建操作在产生文件副作用前失败。"""
    manager = BuildManager()

    try:
        manager.build(Program(), tmp_path, operation="publish")
    except ValueError as error:
        assert "不支持的构建操作" in str(error)
    else:
        raise AssertionError("未知构建操作必须失败")

    assert not (tmp_path / ".sulang").exists()


def test_build_reports_incomplete_resource_before_generation(tmp_path):
    """最简资源声明可编辑，但实际构建必须明确指出缺少的字段。"""
    program = Program(name="资源待完善", resources=[ProjectResource(name="图片1", kind="bitmap")])
    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="missing-compiler")

    result = manager.build(program, tmp_path, configuration)

    assert result.success is False
    assert "资源检查失败" in result.output
    assert "图片1" in result.output
    assert "缺少资源 ID" in result.output
    assert "尚未选择文件" in result.output
    assert not (tmp_path / ".sulang").exists()


def test_generate_writes_all_code_files_only_for_build_workspace(tmp_path):
    """构建生成阶段仍会写出项目内全部 .su 对应的 C++ 文件。"""
    first = Assembly(name="第一", subroutines=[Subroutine(name="入口")])
    second = Assembly(name="第二", subroutines=[Subroutine(name="辅助")])
    program = Program(
        name="示例",
        assemblies=[first, second],
        code_files=[
            CodeFile(name="第一", relative_path="first.su", assembly_ids=[first.id]),
            CodeFile(name="第二", relative_path="second.su", assembly_ids=[second.id]),
        ],
        metadata={"target_kind": "static"},
    )
    configuration = BuildConfiguration(auto_toolchain=False)

    project, written = BuildManager().generate(program, tmp_path, configuration)

    assert {item.source_id for item in project.files if item.source_id} == {
        program.code_files[0].id,
        program.code_files[1].id,
    }
    assert {path.name for path in written if path.suffix == ".cpp"} == {"first.cpp", "second.cpp"}


def test_build_generation_hashes_functions_parameters_and_variables(tmp_path):
    """IDE 编译和调试共用的生成入口必须使用稳定哈希符号。"""
    parameter = Parameter(name="输入值", type=DataType("整数型"))
    local = Variable(name="结果", type=DataType("整数型"))
    global_variable = Variable(name="总次数", type=DataType("整数型"))
    routine = Subroutine(
        name="计算总数",
        parameters=[parameter],
        variables=[local],
        statements=[Statement(text="结果 ＝ 输入值"), Statement(text="返回（结果）")],
        return_type=DataType("整数型"),
    )
    assembly = Assembly(
        name="业务逻辑",
        global_variables=[global_variable],
        subroutines=[routine],
    )
    program = Program(
        name="示例",
        assemblies=[assembly],
        metadata={"target_kind": "static"},
    )
    program.ensure_code_files()
    manager = BuildManager()

    project, _written = manager.generate(
        program,
        tmp_path,
        BuildConfiguration(auto_toolchain=False),
    )
    source = next(item.content for item in project.files if item.source_id)
    repeated, _repeated_written = manager.generate(
        program,
        tmp_path,
        BuildConfiguration(auto_toolchain=False),
    )
    repeated_source = next(item.content for item in repeated.files if item.source_id)

    assert f"namespace {manager.generator._short_symbol(assembly.id)}" in source
    assert manager.generator._short_symbol(routine.id) in source
    assert manager.generator._short_symbol(parameter.id) in source
    assert manager.generator._short_symbol(local.id) in source
    assert manager.generator._short_symbol(global_variable.id) in source
    assert "计算总数" not in source
    assert "输入值" not in source
    assert "结果" not in source
    assert repeated_source == source


def test_build_generation_can_keep_readable_symbols_when_hashing_is_disabled(tmp_path):
    """项目关闭符号哈希后，编译和调试生成入口使用可读源码名称。"""
    parameter = Parameter(name="输入值", type=DataType("整数型"))
    local = Variable(name="结果", type=DataType("整数型"))
    routine = Subroutine(
        name="计算总数",
        parameters=[parameter],
        variables=[local],
        statements=[Statement(text="结果 ＝ 输入值"), Statement(text="返回（结果）")],
        return_type=DataType("整数型"),
    )
    assembly = Assembly(name="业务逻辑", subroutines=[routine])
    program = Program(
        name="示例",
        assemblies=[assembly],
        metadata={"target_kind": "static"},
    )
    program.ensure_code_files()

    project, _written = BuildManager().generate(
        program,
        tmp_path,
        BuildConfiguration(auto_toolchain=False, hash_build_symbols=False),
    )
    source = next(item.content for item in project.files if item.source_id)

    assert "namespace 业务逻辑" in source
    assert "int 计算总数(int 输入值)" in source
    assert "int 结果;" in source
    assert "结果 = 输入值;" in source
    assert "return 结果;" in source


def test_output_path_for_executable_static_and_shared(tmp_path):
    """验证三种目标类型推导出正确的最终产物路径。"""
    manager = BuildManager()
    build_dir = tmp_path / "build"
    assert manager._output_path("executable", "demo", build_dir) == build_dir / ("demo.exe" if os.name == "nt" else "demo")
    assert manager._output_path("static", "demo", build_dir) == build_dir / "lib" / "libdemo.a"
    shared = manager._output_path("shared", "demo", build_dir)
    assert shared.name in {"demo.dll", "libdemo.so"}


def test_build_commands_for_executable_uses_cpp20_and_optimization(tmp_path):
    """验证可执行目标生成符合 C++20 与配置优化级别的编译命令。"""
    manager = BuildManager()
    program = Program(name="demo")
    config = BuildConfiguration(auto_toolchain=False, name="Release")
    commands = manager._build_commands(
        program,
        tmp_path,
        config,
        tmp_path / "generated",
        "g++",
        "executable",
        tmp_path / ".compile",
        [Path("main.cpp")],
        tmp_path / ".compile" / "demo",
        [],
    )
    assert len(commands) == 1
    command = commands[0]
    assert command[0] == "g++"
    assert "-std=c++20" in command
    assert "-O2" in command
    assert "main.cpp" in command
    assert command[command.index("-o") + 1] == "demo"


def test_build_commands_for_windows_entry_select_gui_subsystem(tmp_path):
    """窗口项目直接构建时为 WinMain 选择 GUI 子系统并链接 user32。"""
    manager = BuildManager()
    program = Program(
        name="demo",
        metadata={"target_kind": "executable", "subsystem": "windows"},
    )
    config = BuildConfiguration(auto_toolchain=False, name="Release")

    commands = manager._build_commands(
        program,
        tmp_path,
        config,
        tmp_path / "generated",
        "g++",
        "executable",
        tmp_path / ".compile",
        [Path("main.cpp")],
        tmp_path / ".compile" / "demo.exe",
        [],
    )

    assert "-mwindows" in commands[0]
    assert "-luser32" in commands[0]


def test_build_commands_for_console_entry_does_not_select_gui_subsystem(tmp_path):
    """控制台 main 入口不使用 Windows GUI 子系统参数。"""
    manager = BuildManager()
    program = Program(
        name="demo",
        metadata={"target_kind": "executable", "subsystem": "console"},
    )
    config = BuildConfiguration(auto_toolchain=False, name="Release")

    commands = manager._build_commands(
        program,
        tmp_path,
        config,
        tmp_path / "generated",
        "g++",
        "executable",
        tmp_path / ".compile",
        [Path("main.cpp")],
        tmp_path / ".compile" / "demo.exe",
        [],
    )

    assert "-mwindows" not in commands[0]
    assert "-luser32" not in commands[0]


def test_static_build_uses_archive_tool_from_compile_environment(tmp_path, monkeypatch):
    """静态库应从 IDE 工具环境解析与 g++ 配套的归档器。"""
    manager = BuildManager()
    program = Program(name="demo", metadata={"target_kind": "static"})
    config = BuildConfiguration(auto_toolchain=False, name="Release")
    bundled_ar = str(tmp_path / "tools" / "mingw64" / "bin" / "ar.exe")

    def resolve(command, *_args):
        return bundled_ar if command in {"ar", "ar.exe"} else ""

    monkeypatch.setattr(build_manager_module, "resolve_executable", resolve)
    commands = manager._build_commands(
        program,
        tmp_path,
        config,
        tmp_path / "generated",
        "g++",
        "static",
        tmp_path / ".compile",
        [Path("main.cpp")],
        tmp_path / ".compile" / "libdemo.a",
        [],
        {"PATH": ""},
    )

    assert commands[-1][0] == bundled_ar


def test_missing_compiler_cleans_prepared_workspace(tmp_path, monkeypatch):
    """验证找不到编译器时不会遗留已复制的编译工作区。"""
    manager = BuildManager()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="missing-cxx")
    source = tmp_path / "generated" / "main.cpp"
    source.parent.mkdir()
    source.write_text("int main() {}", encoding="utf-8")
    project = CppProject("demo", {}, "", [])
    monkeypatch.setattr(manager, "generate", lambda *_args: (project, [source]))
    monkeypatch.setattr(build_manager_module, "resolve_executable", lambda *_args: "")

    result = manager.build(Program(name="demo"), tmp_path, configuration)
    _source_dir, build_dir = configuration.resolve_directories(tmp_path)

    assert result.success is False
    assert "找不到 C++ 编译器" in result.output
    assert not (build_dir / ".compile").exists()


def test_unchanged_build_reuses_existing_artifact(tmp_path, monkeypatch):
    """相同输入的第二次构建只复用产物，不再次启动编译器。"""
    manager = BuildManager()
    program = Program(name="增量项目")
    program.ensure_code_files()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="g++")
    generated = tmp_path / ".sulang" / "generated" / "cpp" / "main.cpp"
    generated.parent.mkdir(parents=True)
    generated.write_text("int main() { return 0; }\n", encoding="utf-8")
    project = CppProject("增量项目", [], "", [])
    monkeypatch.setattr(manager, "generate", lambda *_args: (project, [generated]))
    monkeypatch.setattr(build_manager_module, "resolve_executable", lambda *_args: "g++")
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        output_name = command[command.index("-o") + 1]
        output = Path(_kwargs["cwd"]) / output_name
        output.write_bytes(b"binary")
        return subprocess.CompletedProcess(command, 0, "完成", "")

    monkeypatch.setattr(build_manager_module.subprocess, "run", run)
    first = manager.build(program, tmp_path, configuration)
    second = manager.build(program, tmp_path, configuration)

    assert first.success is True
    assert second.success is True
    assert "复用现有产物" in second.output
    assert len(calls) == 1
    assert first.generated_project is project
    assert second.generated_project is project


def test_run_compile_rejects_success_without_expected_artifact(tmp_path, monkeypatch):
    """验证编译器返回零但没有产物时不能报告构建成功。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    monkeypatch.setattr(
        build_manager_module.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(["c++"], 0, "完成", ""),
    )

    result = manager._run_compile(
        BuildConfiguration(auto_toolchain=False),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [["c++", "main.cpp"]],
        [],
        tmp_path / "build" / "app.exe",
        compile_root / "app.exe",
        [],
    )

    assert result.success is False
    assert "未生成预期产物" in result.output
    assert not compile_root.exists()


def test_run_compile_preserves_all_command_output_and_publishes_atomically(tmp_path, monkeypatch):
    """验证多步构建保留全部输出，并通过临时文件发布最终产物。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    compile_output = compile_root / "libdemo.a"
    calls = []

    def run(command, **_kwargs):
        calls.append(command)
        if len(calls) == 2:
            compile_output.write_bytes(b"new-binary")
        return subprocess.CompletedProcess(command, 0, f"步骤{len(calls)}", None)

    monkeypatch.setattr(build_manager_module.subprocess, "run", run)
    output_path = tmp_path / "build" / "lib" / "libdemo.a"
    result = manager._run_compile(
        BuildConfiguration(auto_toolchain=False),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [["c++", "-c", "main.cpp"], ["ar", "rcs", "libdemo.a"]],
        [],
        output_path,
        compile_output,
        [],
    )

    assert result.success is True
    assert result.command == calls[-1]
    assert result.output == "步骤1\n步骤2"
    assert output_path.read_bytes() == b"new-binary"
    assert not list(output_path.parent.glob(".libdemo.a.*.tmp"))
    assert not compile_root.exists()


def test_run_compile_publishes_msvc_debug_symbols_before_cleaning_workspace(tmp_path, monkeypatch):
    """MSVC 调试符号应随 EXE 发布，不能被临时工作区清理。"""
    manager = BuildManager()
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()
    compile_output = compile_root / "app.exe"
    compile_pdb = compile_root / "app.pdb"

    def run(command, **_kwargs):
        compile_output.write_bytes(b"exe")
        compile_pdb.write_bytes(b"pdb")
        return subprocess.CompletedProcess(command, 0, "完成", "")

    monkeypatch.setattr(build_manager_module.subprocess, "run", run)
    output_path = tmp_path / "build" / "app.exe"
    result = manager._run_compile(
        BuildConfiguration(auto_toolchain=False, name="Debug"),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [["cl.exe", "main.cpp"]],
        [],
        output_path,
        compile_output,
        [],
    )

    assert result.success is True
    assert output_path.read_bytes() == b"exe"
    assert output_path.with_suffix(".pdb").read_bytes() == b"pdb"
    assert not compile_root.exists()


def test_publish_failure_preserves_existing_target_and_removes_temporary(tmp_path, monkeypatch):
    """验证产物复制中断时保留旧目标并清理部分临时文件。"""
    compile_output = tmp_path / "compiled.exe"
    compile_output.write_bytes(b"new")
    output_path = tmp_path / "release" / "app.exe"
    output_path.parent.mkdir()
    output_path.write_bytes(b"old")

    def fail_copy(_source, target):
        Path(target).write_bytes(b"partial")
        raise OSError("磁盘已满")

    monkeypatch.setattr(build_manager_module.shutil, "copy2", fail_copy)
    with pytest.raises(OSError, match="磁盘已满"):
        BuildManager._publish_compile_output(compile_output, output_path)

    assert output_path.read_bytes() == b"old"
    assert not list(output_path.parent.glob(".app.exe.*.tmp"))


def test_run_compile_without_commands_returns_structured_failure(tmp_path):
    """验证空命令不会触发断言或越界异常。"""
    compile_root = tmp_path / ".compile"
    compile_root.mkdir()

    result = BuildManager()._run_compile(
        BuildConfiguration(auto_toolchain=False),
        tmp_path,
        tmp_path / "build",
        compile_root,
        [],
        [],
        tmp_path / "build" / "app.exe",
        compile_root / "app.exe",
        [],
    )

    assert result.success is False
    assert result.command == []
    assert "没有可执行" in result.output
    assert not compile_root.exists()


def test_module_runtime_files_resolve_relative_to_reference_and_reject_duplicates(tmp_path):
    """验证运行时资源按模块根解析，且扁平发布时不允许名称冲突。"""
    first = tmp_path / "first" / "runtime" / "shared.dll"
    second = tmp_path / "second" / "shared.dll"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    program = Program(module_references=[
        ModuleReference(name="一", path="first", runtime_files=["runtime/shared.dll"]),
        ModuleReference(name="二", path="second", runtime_files=["shared.dll"]),
    ])

    files, error = BuildManager._module_runtime_files(program, tmp_path)

    assert files == []
    assert "目标名称重复" in error


def test_build_rejects_support_library_incompatible_with_current_configuration(tmp_path, monkeypatch):
    """切换到清单未声明的构建配置时，应在生成和编译前停止。"""
    program = Program(
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[ModuleReference(
            name="MSVC 发布库",
            module_id="release-lib",
            module_manifest_version=2,
            module_api_version="1.0.0",
            module_abi="msvc",
            module_systems=["windows-x64"],
            module_toolchains=["msvc"],
            module_configurations=["Release"],
        )],
    )
    program.ensure_code_files()
    called = False

    def generate(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("兼容性校验失败后不应生成 C++ 工程")

    monkeypatch.setattr(BuildManager, "generate", generate)

    result = BuildManager().build(
        program,
        tmp_path,
        BuildConfiguration(name="Debug", compiler="g++", auto_toolchain=False),
    )

    assert result.success is False
    assert "不支持工具链 mingw" in result.output
    assert "不支持构建配置 Debug" in result.output
    assert called is False


def test_missing_module_runtime_file_blocks_build_before_compiler(tmp_path, monkeypatch):
    """验证配置的运行时文件缺失时不会继续启动编译器。"""
    program = Program(
        assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])],
        module_references=[ModuleReference(name="运行库", path="lib", runtime_files=["missing.dll"])],
    )
    program.ensure_code_files()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="g++")
    called = False

    def run(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("运行时资源校验失败后不应启动编译器")

    monkeypatch.setattr(build_manager_module.subprocess, "run", run)

    result = BuildManager().build(program, tmp_path, configuration)

    assert result.success is False
    assert "运行时文件不存在" in result.output
    assert called is False


def test_mfc_component_sdk_and_source_library_feed_direct_msvc_build_flags(tmp_path):
    """SDK 头文件、组件源码和编译宏应进入宿主 MFC 的直接构建链。"""
    from modules.loader import ModuleLoader

    registry = ModuleLoader().discover([Path("lib")])
    sdk = registry.get("sulang-mfc-sdk")
    assert sdk is not None
    template = Path("templates/mfc_component_library/my_component").resolve()
    component = ModuleReference(
        name="示例组件",
        kind="dynamic_library",
        path=str(template),
        sources=[str(template / "src" / "sample_component.cpp")],
        include_dirs=[str(template / "include")],
        module_id="my-mfc-component",
    )
    program = Program(module_references=[sdk.to_reference(), component])

    sources, error = BuildManager._module_source_files(program, tmp_path)
    include_flags, _library_flags, _libraries, definitions = BuildManager._module_build_flags(
        program,
        tmp_path,
    )

    assert error == ""
    assert template / "src" / "sample_component.cpp" in sources
    assert f"-I{sdk.resolved_include_dirs()[0]}" in include_flags
    assert f"-I{template / 'include'}" in include_flags
    assert "-DSULANG_MFC_COMPONENT_SDK=1" in definitions


def test_mfc_debug_uses_compact_runtime_and_keeps_external_symbols(tmp_path):
    """MFC Debug 保留 PDB 调试能力，同时避免链接大体积调试运行库。"""
    manager = BuildManager()
    program = Program(metadata={"ui_framework": "mfc", "target_kind": "executable"})
    config = BuildConfiguration(name="Debug", platform="x64", auto_toolchain=False)
    compile_root = tmp_path / "compile"
    compile_root.mkdir()
    source = compile_root / "main.cpp"
    source.write_text("int main() { return 0; }", encoding="utf-8")

    commands = manager._build_msvc_mfc_commands(
        program,
        tmp_path,
        config,
        "cl.exe",
        compile_root,
        [source],
        compile_root / "sample.exe",
        [],
    )
    command = commands[-1]

    assert "/MT" in command
    assert "/MTd" not in command
    assert "uafxcw.lib" in command
    assert "uafxcwd.lib" not in command
    assert "libcmt.lib" in command
    assert "libcmtd.lib" not in command
    assert all(option in command for option in ("/Zi", "/Od", "/DEBUG", "/Gy", "/Gw"))
    assert all(option in command for option in ("/MP", "/FS"))
    assert all(option in command for option in ("/OPT:REF", "/OPT:NOICF", "/INCREMENTAL:NO"))
    assert "/PDB:sample.pdb" in command


def test_build_fingerprint_includes_direct_build_recipe_version(tmp_path, monkeypatch):
    """编译参数更新后必须使旧产物失效，不能继续复用历史 Debug EXE。"""
    program = Program()
    config = BuildConfiguration(auto_toolchain=False)
    source = tmp_path / "main.cpp"
    source.write_text("int main() { return 0; }", encoding="utf-8")

    original = BuildManager._build_fingerprint(
        program,
        config,
        "missing-compiler",
        [source],
        [source],
        [],
        tmp_path,
    )
    monkeypatch.setattr(
        BuildManager,
        "DIRECT_BUILD_RECIPE_VERSION",
        BuildManager.DIRECT_BUILD_RECIPE_VERSION + 1,
    )
    updated = BuildManager._build_fingerprint(
        program,
        config,
        "missing-compiler",
        [source],
        [source],
        [],
        tmp_path,
    )

    assert updated != original


def test_build_refreshes_stale_component_reference_from_manifest(tmp_path, monkeypatch):
    """旧项目缺少组件目录和源码字段时，构建应读取当前支持库清单。"""
    from modules.loader import ModuleLoader
    from modules.reference_sync import refresh_references_from_paths

    registry = ModuleLoader().discover([Path("lib")])
    manifest = registry.get("sulang-mfc-controls")
    assert manifest is not None
    stale = ModuleReference(
        name="旧组件引用",
        kind="dynamic_library",
        path=str(manifest.root),
        module_id=manifest.id,
        module_version="0.1.0",
        module_api_version=manifest.api_version,
        module_ide_version=manifest.ide_version,
        module_manifest_version=manifest.manifest_version,
        module_abi=manifest.abi,
        module_systems=list(manifest.systems),
        module_toolchains=list(manifest.toolchains),
        module_configurations=list(manifest.configurations),
    )
    program = Program(module_references=[stale])

    refreshed, messages = refresh_references_from_paths(program, tmp_path)
    reference = refreshed.module_references[0]
    sources, error = BuildManager._module_source_files(refreshed, tmp_path)
    include_flags, _library_flags, _libraries, _definitions = BuildManager._module_build_flags(
        refreshed,
        tmp_path,
    )

    assert reference.id == stale.id
    assert reference.name == "旧组件引用"
    assert reference.module_version == manifest.version
    assert reference.module_component_mode == "source"
    assert reference.include_dirs == [str(manifest.resolved_include_dirs()[0])]
    assert len(sources) == 9
    assert error == ""
    assert f"-I{manifest.resolved_include_dirs()[0]}" in include_flags
    assert messages == (f"已按当前清单刷新支持库：{manifest.id} {manifest.version}",)


def test_module_source_files_are_resolved_and_missing_file_blocks_build(tmp_path):
    source = tmp_path / "support" / "src" / "sample.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("int sample() { return 1; }", encoding="utf-8")
    program = Program(module_references=[ModuleReference(
        name="源码库",
        path="support",
        sources=["src/sample.cpp"],
    )])

    files, error = BuildManager._module_source_files(program, tmp_path)

    assert files == [source]
    assert error == ""
    program.module_references[0].sources = ["src/missing.cpp"]
    files, error = BuildManager._module_source_files(program, tmp_path)
    assert files == []
    assert "模块源码文件不存在" in error


def test_compile_workspace_keeps_support_sources_with_duplicate_names(tmp_path):
    manager = BuildManager()
    generated = tmp_path / "generated" / "main.cpp"
    support = tmp_path / "support" / "main.cpp"
    generated.parent.mkdir()
    support.parent.mkdir()
    generated.write_text("int main() {}", encoding="utf-8")
    support.write_text("int helper() {}", encoding="utf-8")
    config = BuildConfiguration(auto_toolchain=False)
    _source_dir, build_dir = config.resolve_directories(tmp_path)

    compile_root, sources = manager._prepare_compile_workspace(
        Program(),
        config,
        tmp_path,
        build_dir,
        [generated],
        [generated, support],
    )

    assert len(sources) == 2
    assert sources[0].relative_to(compile_root).as_posix() == "_external/main.cpp"
    assert sources[1].relative_to(compile_root).as_posix().startswith("_external/main_")
    assert all(path.is_file() for path in sources)
    import shutil
    shutil.rmtree(compile_root)


def test_compile_workspace_preserves_generated_relative_paths(tmp_path):
    """不同目录的同名生成文件必须保留路径，供 DWARF 和断点映射识别。"""
    manager = BuildManager()
    config = BuildConfiguration(auto_toolchain=False)
    source_dir, build_dir = config.resolve_directories(tmp_path)
    first = source_dir / "a" / "main.cpp"
    second = source_dir / "b" / "main.cpp"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text("int first() {}", encoding="utf-8")
    second.write_text("int second() {}", encoding="utf-8")

    compile_root, sources = manager._prepare_compile_workspace(
        Program(),
        config,
        tmp_path,
        build_dir,
        [first, second],
        [first, second],
    )

    assert [path.relative_to(compile_root).as_posix() for path in sources] == [
        "a/main.cpp",
        "b/main.cpp",
    ]
    import shutil
    shutil.rmtree(compile_root)


def test_failed_compile_preserves_existing_published_artifact(tmp_path, monkeypatch):
    """验证重新构建失败时保留上次成功产物，界面仍以本次失败结果为准。"""
    manager = BuildManager()
    program = Program(assemblies=[Assembly(subroutines=[Subroutine(name="_启动子程序")])])
    program.ensure_code_files()
    configuration = BuildConfiguration(auto_toolchain=False, compiler="g++")
    expected = manager.executable_path(program, tmp_path, configuration)
    assert expected is not None
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"old-binary")
    monkeypatch.setattr(build_manager_module, "resolve_executable", lambda *_args: "g++")
    monkeypatch.setattr(
        build_manager_module.subprocess,
        "run",
        lambda command, **_kwargs: subprocess.CompletedProcess(command, 1, "", "编译失败"),
    )

    result = manager.build(program, tmp_path, configuration)

    assert result.success is False
    assert expected.read_bytes() == b"old-binary"


def test_publish_runtime_files_is_atomic_per_file_and_cleans_temporary(tmp_path, monkeypatch):
    """验证复制失败不会覆盖已有资源，也不会残留临时文件。"""
    source = tmp_path / "source.dll"
    source.write_bytes(b"new")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    target = output_dir / "runtime.dll"
    target.write_bytes(b"old")

    def fail_copy(_source, temporary):
        Path(temporary).write_bytes(b"partial")
        raise OSError("复制失败")

    monkeypatch.setattr(build_manager_module.shutil, "copy2", fail_copy)
    with pytest.raises(OSError, match="复制失败"):
        BuildManager._publish_runtime_files([(source, "runtime.dll")], output_dir)

    assert target.read_bytes() == b"old"
    assert not list(output_dir.glob(".runtime.dll.*.tmp"))


def test_publish_build_outputs_rejects_runtime_collision_before_writing(tmp_path):
    """验证运行时资源不能覆盖同名主构建产物。"""
    executable = tmp_path / "compiled.exe"
    runtime = tmp_path / "runtime.exe"
    executable.write_bytes(b"binary")
    runtime.write_bytes(b"runtime")
    output = tmp_path / "output" / "app.exe"

    with pytest.raises(ValueError, match="发布目标重复"):
        BuildManager._publish_build_outputs([
            (executable, output),
            (runtime, output),
        ])

    assert not output.exists()


def test_publish_build_outputs_rolls_back_all_targets_when_commit_fails(tmp_path, monkeypatch):
    """验证第二个目标替换失败时恢复主产物和所有旧运行时资源。"""
    first_source = tmp_path / "first.new"
    second_source = tmp_path / "second.new"
    first_source.write_bytes(b"new-first")
    second_source.write_bytes(b"new-second")
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    first_target = output_dir / "app.exe"
    second_target = output_dir / "runtime.dll"
    first_target.write_bytes(b"old-first")
    second_target.write_bytes(b"old-second")
    original_replace = Path.replace

    def replace(path, target):
        if Path(path).suffix == ".tmp" and Path(target) == second_target:
            raise OSError("第二个目标失败")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", replace)
    with pytest.raises(OSError, match="第二个目标失败"):
        BuildManager._publish_build_outputs([
            (first_source, first_target),
            (second_source, second_target),
        ])

    assert first_target.read_bytes() == b"old-first"
    assert second_target.read_bytes() == b"old-second"
    assert not list(output_dir.glob(".*.tmp"))
    assert not list(output_dir.glob(".*.bak"))
