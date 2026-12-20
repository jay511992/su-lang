from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from uuid import uuid4

from compiler.cpp_generator import CppGenerator, CppProject
from compiler.dui_generator import DuiProjectGenerator
from compiler.environment import (
    detect_msvc_environment,
    ide_application_root,
    managed_platform_error,
    process_environment,
    resolve_executable,
    resolve_toolchain_configuration,
    tool_environment,
)
from compiler.msvc_cache import (
    CompositeObjectCache,
    DuiBaseObjectCache,
    MsvcObjectBuildCache,
    file_signature,
    tree_signature,
)
from compiler.object_cache import ObjectBuildCache, dependencies_unchanged
from compiler.output_integrity import output_digests
from compiler.picture_assets import materialize_picture_resources
from compiler.process_executor import (
    BuildCancelled,
    CancellationToken,
    ProcessExecutor,
    decode_process_output,
)
from model import project_metadata
from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.declarations import named_declarations
from model.dll_commands import dll_platform_issues
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
    validate_package_name,
)
from model.project_metadata import KEY_AUTHOR, KEY_MODULE_ASSEMBLY_IDS
from modules.call_validation import CallValidationIssue, validate_function_calls
from modules.compatibility import compatibility_issues, detect_toolchain
from modules.header_paths import resolve_reference_header
from modules.reference_sync import refresh_references_from_paths
from storage.atomic_file import atomic_write_text

if TYPE_CHECKING:
    from compiler.connector import ConnectorResult


@dataclass(slots=True)
class BuildPlan:
    commands: list[list[str]]
    source_dir: Path
    build_dir: Path
    environment: dict[str, str]


@dataclass(slots=True)
class BuildResult:
    success: bool
    dry_run: bool
    command: list[str] = field(default_factory=list)
    output: str = ""
    generated: list[Path] = field(default_factory=list)
    commands: list[list[str]] = field(default_factory=list)
    output_path: Path | None = None
    source_files: list[Path] = field(default_factory=list)
    generated_project: CppProject | None = None
    cancelled: bool = False
    # 调用预检的结构化问题；由界面补齐源码文件/行号，避免错误列表只剩
    # 纯文本消息而无法定位和双击打开。
    diagnostics: tuple[object, ...] = ()
    # 主产物及实际发布的依赖文件，供命令行导出使用。
    published_files: tuple[Path, ...] = ()


class BuildCommands(list[list[str]]):
    """编译命令列表，可附带本次构建使用的对象缓存。"""

    cache: object | None = None


def _excluded_module_assemblies(program: Program) -> set[str]:
    """返回模块引用引入的程序集，模块内部调用诊断不阻断当前工程构建。"""
    excluded: set[str] = set()
    mapping = program.metadata.get(KEY_MODULE_ASSEMBLY_IDS)
    if isinstance(mapping, dict):
        for values in mapping.values():
            if isinstance(values, list):
                excluded.update(item for item in values if isinstance(item, str))
    return excluded


class BuildManager:
    # 直接编译参数发生变化时递增，防止更新 IDE 后复用旧参数生成的产物。
    DIRECT_BUILD_RECIPE_VERSION = 8
    _DUI_SDK_INCLUDE = Path(__file__).resolve().parents[1] / "lib" / "dui_sdk" / "include"
    _PE_MACHINES: ClassVar[dict[str, tuple[int, str]]] = {
        "Win32": (0x014C, "x86"),
        "x64": (0x8664, "x64"),
        "ARM64": (0xAA64, "ARM64"),
    }

    def __init__(self, generator: CppGenerator | None = None, executor: ProcessExecutor | None = None):
        self.generator = generator or CppGenerator()
        self.executor = executor or ProcessExecutor()
        # 界面预检和实际构建共享调用校验，支持库签名变化会使结果失效。
        self._call_validation_cache: tuple[str, tuple[CallValidationIssue, ...]] | None = None

    def generate(self, program: Program, project_root: str | Path, configuration: BuildConfiguration | None = None,
                 *, debug_output: bool = False) -> tuple[CppProject, list[Path]]:
        issues = project_metadata.target_metadata_issues(program.metadata)
        if issues:
            raise ValueError(issues[0][1])
        config = resolve_toolchain_configuration(configuration or project_metadata.build_configuration(program.metadata), project_root)
        root = Path(project_root).resolve()
        source_dir, _build_dir = config.resolve_directories(root, debug_build=debug_output)
        for code_file in program.code_files:
            source = (root / code_file.relative_path).resolve()
            if source.is_relative_to(source_dir):
                raise ValueError("生成目录不能包含项目源码")
        # 编译和调试共用项目配置中的符号策略；代码页单文件预览始终保留可读名称。
        symbol_mode = "hashed" if config.hash_build_symbols else "readable"
        self.generator.debug_output = debug_output
        try:
            if project_metadata.ui_framework(program.metadata) == "dui":
                from model.window_form import isolated_component_definitions

                # 单独导出也可以直接调用 generate，不经过 build 的上下文。
                with isolated_component_definitions():
                    self._ensure_dui_component_metadata()
                    project = DuiProjectGenerator(self.generator).generate(
                        program, root, source_dir, symbol_mode=symbol_mode,
                    )
            else:
                project = self.generator.generate(program, root, source_dir, symbol_mode=symbol_mode)
        finally:
            self.generator.debug_output = False
        generated = project.write_to(source_dir, include_cmake=False)
        if project_metadata.ui_framework(program.metadata) == "dui":
            # 图片框的图片要编入 EXE：先落到生成目录，rc.exe 才能以相对路径读取。
            generated.extend(materialize_picture_resources(program, root, source_dir))
        return project, generated

    @staticmethod
    def _ensure_dui_component_metadata() -> None:
        """构建入口未加载支持库时，按内置组件清单补齐 DUI 控件元数据。"""
        from model.window_form import (
            BUILTIN_COMPONENT_KEYS,
            component_definition,
            register_component_definition,
        )

        if all(
            (definition := component_definition(key)) is not None
            and definition.dui is not None
            for key in BUILTIN_COMPONENT_KEYS
        ):
            return
        manifest_path = ide_application_root() / "lib" / "dui_controls" / "dui_controls.sulib"
        if not manifest_path.is_file():
            return
        from modules.component_header import (
            load_component_headers,
            register_component_events,
        )
        from modules.manifest import ModuleManifest

        manifest = ModuleManifest.load(manifest_path)
        result = load_component_headers(manifest)
        register_component_events(result.events)
        for definition in result.definitions:
            current = component_definition(definition.key)
            if current is not None and current.module_id not in {"", manifest.id}:
                continue
            try:
                register_component_definition(definition, replace=current is not None)
            except ValueError:
                continue

    def executable_path(self, program: Program, project_root: str | Path,
                        configuration: BuildConfiguration | None = None, *, debug_build: bool = False) -> Path | None:
        """在不创建文件的情况下返回生成后可执行程序的稳定路径。

        库目标没有自动启动入口；显式启动设置由 :meth:`launch_executable`
        单独解析。
        """
        config = resolve_toolchain_configuration(configuration or project_metadata.build_configuration(program.metadata), project_root)
        if project_metadata.target_kind(program.metadata) != "executable":
            return None
        _source_dir, build_dir = config.resolve_directories(project_root, debug_build=debug_build)
        suffix = ".exe" if os.name == "nt" else ""
        target_name = self.generator.target_name(program)
        # 可执行目标直接发布到 build/<平台>/<配置>（或对应的 Debug 缓存目录），
        # 输出目录保持扁平，避免启动目标产生歧义。
        return build_dir / f"{target_name}{suffix}"

    def launch_executable(self, program: Program, project_root: str | Path,
                          configuration: BuildConfiguration | None = None, *, debug_build: bool = False) -> str:
        """解析显式启动目标，或返回当前平台和配置的精确构建产物。"""
        config = resolve_toolchain_configuration(configuration or project_metadata.build_configuration(program.metadata), project_root)
        config.validate()
        environment = tool_environment(project_root, process_environment(config.environment))
        if config.executable:
            return resolve_executable(config.executable, project_root, environment)
        expected = self.executable_path(program, project_root, config, debug_build=debug_build)
        if expected is None:
            return ""
        resolved = expected.resolve()
        return str(resolved) if resolved.is_file() and not self._binary_platform_error(
            resolved,
            config.platform,
        ) else ""

    def plan(self, project_root: str | Path, configuration: BuildConfiguration | None = None, operation: str = "build") -> BuildPlan:
        requested = configuration or BuildConfiguration()
        config = resolve_toolchain_configuration(requested, project_root)
        if operation not in {"build", "rebuild", "clean"}:
            raise ValueError(f"不支持的构建操作：{operation}")
        source_dir, build_dir = config.resolve_directories(project_root)
        environment = tool_environment(project_root, process_environment(config.environment))
        runtime_dir = build_dir.as_posix()
        # CMake 兼容导出计划：供集成方生成 CMake 项目时使用。
        # 注意：IDE 的普通构建走 _compile 的直编路径，并不执行这里的命令；
        # dry_run 返回的命令仅表示“若使用 CMake 导出后端”会执行的步骤。
        cmake_command = requested.cmake_path
        configure = [cmake_command, "-S", str(source_dir), "-B", str(build_dir),
                     f"-DCMAKE_RUNTIME_OUTPUT_DIRECTORY={runtime_dir}",
                     f"-DCMAKE_RUNTIME_OUTPUT_DIRECTORY_{config.name.upper()}={runtime_dir}",
                     "-G", config.cmake_generator]
        if config.cmake_generator.startswith("Visual Studio"):
            configure.extend(["-A", config.platform])
        else:
            configure.append(f"-DCMAKE_BUILD_TYPE={config.name}")
            if config.compiler:
                compiler = resolve_executable(config.compiler, project_root, environment) or config.compiler
                configure.append(f"-DCMAKE_CXX_COMPILER={compiler}")
        build = [cmake_command, "--build", str(build_dir), "--config", config.name]
        if operation == "clean":
            build.extend(["--target", "clean"])
            commands = [build]
        else:
            if operation == "rebuild":
                build.append("--clean-first")
            commands = [configure, build]
        return BuildPlan(commands, source_dir, build_dir, environment)

    def build(self, program: Program, project_root: str | Path, configuration: BuildConfiguration | None = None,
              dry_run: bool = False, operation: str = "build", *,
              cancellation: CancellationToken | None = None) -> BuildResult:
        """构建项目或返回预演计划。

        参数：
            program: 待生成和编译的项目 AST。
            project_root: 项目根目录。
            configuration: 构建配置；为空时使用默认配置。
            dry_run: 仅生成构建计划，不写入文件、不删除产物、不启动编译器。
            operation: build、rebuild、clean，或仅 IDE 使用的 debug/check。
        返回：
            包含命令、生成文件和输出目标的构建结果。
        """
        token = cancellation or CancellationToken()
        config = resolve_toolchain_configuration(configuration or project_metadata.build_configuration(program.metadata), project_root)
        root = Path(project_root).resolve()
        if operation not in {"build", "rebuild", "clean", "debug", "check"}:
            raise ValueError(f"不支持的构建操作：{operation}")
        if dry_run:
            if token.requested:
                return BuildResult(False, True, output="构建已取消。", cancelled=True)
            plan = self.plan(root, config, "build" if operation in {"check", "debug"} else operation)
            try:
                token.seal()
            except BuildCancelled:
                return BuildResult(False, True, output="构建已取消。", cancelled=True)
            return BuildResult(True, True, plan.commands[-1] if plan.commands else [],
                               "预演模式：未写入、删除或编译任何文件；命令为 CMake 兼容导出计划，"
                               "实际 IDE 构建使用直编后端。", [], plan.commands,
                               output_path=plan.build_dir, source_files=[])
        # 构建入口可能补齐 DUI 组件元数据（_ensure_dui_component_metadata）。
        # 用隔离上下文把这类进程级注册限制在本次构建内，退出时精确还原，
        # 避免构建层永久改变 UI 工具箱/补全所依赖的全局组件注册表。
        from model.window_form import isolated_component_definitions

        with isolated_component_definitions():
            try:
                token.check()
                if operation == "clean":
                    token.seal()
                    return self._clean(root, config)
                if operation == "check":
                    return self._check(program, root, config, token)
                return self._compile(
                    program, root, config,
                    force_rebuild=operation == "rebuild",
                    debug_output=operation == "debug",
                    cancellation=token,
                )
            except BuildCancelled:
                return BuildResult(False, False, output="构建已取消。", cancelled=True)

    def execute_plan(
        self,
        project_root: str | Path,
        configuration: BuildConfiguration | None = None,
        operation: str = "build",
        *,
        dry_run: bool = True,
        cmake_executable: str = "",
        cancellation: CancellationToken | None = None,
        runner: Callable[..., Any] | None = None,
    ) -> ConnectorResult:
        """用 CMake 兼容后端执行 :meth:`plan` 生成的命令计划。

        这是 ``CompilerConnector`` 的生产接线入口：把「计划生成」与「进程
        执行」分层，集成方可替换 ``runner`` 或实现兼容连接器作为后端。
        IDE 普通构建仍走 :meth:`_compile` 的直编路径，不受本方法影响；
        ``dry_run`` 默认开启，不启动任何外部进程。
        """
        from compiler.connector import CompilerConnector, ConnectorRequest

        request = ConnectorRequest(
            project_root=Path(project_root),
            configuration=configuration or BuildConfiguration(),
            operation=operation,
            dry_run=dry_run,
            cmake_executable=cmake_executable,
            cancellation=cancellation,
            runner=runner,
        )
        plan = self.plan(project_root, configuration, operation)
        return CompilerConnector().execute(request, [list(command) for command in plan.commands])

    def _check(
        self,
        program: Program,
        root: Path,
        config: BuildConfiguration,
        cancellation: CancellationToken,
    ) -> BuildResult:
        """在一次性目录编译候选程序，不复用或发布可运行产物。"""
        relative_root = Path(BuildConfiguration.IDE_DIRECTORY) / "agent-check" / uuid4().hex
        check_root = root / relative_root
        check_config = replace(config, output_dir=(relative_root / "generated").as_posix())
        try:
            return self._compile(
                program,
                root,
                check_config,
                force_rebuild=True,
                cancellation=cancellation,
                build_dir_override=check_root / "build",
                publish_output=False,
            )
        finally:
            shutil.rmtree(check_root, ignore_errors=True)
            try:
                check_root.parent.rmdir()
            except OSError:
                pass

    def _clean(self, root: Path, config: BuildConfiguration) -> BuildResult:
        """清理构建产物目录和缓存目录。"""
        _source_dir, build_dir = config.resolve_directories(root)
        directories = [build_dir]
        if config.name != "Debug":
            cache_dir = config.resolve_build_cache_directory(root)
            for path in (_source_dir, (root / config.debug_dir).resolve()):
                if cache_dir == path or cache_dir in path.parents or path in cache_dir.parents:
                    raise ValueError("构建缓存目录与生成或运行目录发生重叠")
            if cache_dir != build_dir:
                directories.append(cache_dir)
        for directory in directories:
            if directory.exists():
                shutil.rmtree(directory)
        return BuildResult(True, False, [], "", [], [], output_path=build_dir, source_files=[])

    def _compile(
        self,
        program: Program,
        root: Path,
        config: BuildConfiguration,
        *,
        force_rebuild: bool = False,
        debug_output: bool = False,
        cancellation: CancellationToken | None = None,
        build_dir_override: Path | None = None,
        publish_output: bool = True,
    ) -> BuildResult:
        """生成 C++ 工程并协调直接编译流程。"""
        if platform_issue := managed_platform_error(config):
            return BuildResult(False, False, output=platform_issue)
        # 支持库的 include、源码和链接参数以当前 .sulib 为准。旧项目可能
        # 保存过不完整快照，构建时必须先刷新，不能要求用户删除后重新添加。
        token = cancellation or CancellationToken()
        token.check()
        metadata_issues = project_metadata.target_metadata_issues(program.metadata)
        if metadata_issues:
            return BuildResult(False, False, output="\n".join(message for _, message in metadata_issues))
        dll_issues = dll_platform_issues(program, config.platform)
        if dll_issues:
            return BuildResult(False, False, output="\n".join(dll_issues))
        source_dir, resolved_build_dir = config.resolve_directories(root, debug_build=debug_output)
        build_dir = build_dir_override or resolved_build_dir
        target_kind = project_metadata.target_kind(program.metadata)
        target_name = self.generator.target_name(program)
        output_path = self._output_path(target_kind, target_name, build_dir)
        program, reference_messages = refresh_references_from_paths(program, root)
        resource_error = self._resource_input_error(program, root)
        if resource_error:
            return BuildResult(
                False,
                False,
                [],
                resource_error,
                [],
                [],
                output_path=output_path,
                source_files=[],
            )
        call_issues = self.validate_calls(program, root)
        if call_issues:
            diagnostics = "\n".join(item.message for item in call_issues)
            return BuildResult(
                False,
                False,
                [],
                f"函数调用检查失败：\n{diagnostics}",
                [],
                [],
                output_path=output_path,
                source_files=[],
                diagnostics=tuple(call_issues),
            )
        compatibility_error = self._module_compatibility_error(program, config)
        if compatibility_error:
            return BuildResult(
                False,
                False,
                [],
                compatibility_error,
                [],
                [],
                output_path=output_path,
                source_files=[],
            )
        token.check()
        project, generated = self.generate(program, root, config, debug_output=debug_output)
        token.check()
        if project.diagnostics:
            # 派生流程 AST 报告语法损坏或不支持的命令时不能发布二进制；否则把
            # 流程命令退化成注释会得到行为不同却显示成功的误导性构建结果。
            diagnostics = "\n".join(str(item) for item in project.diagnostics)
            return BuildResult(False, False, [], f"生成诊断：\n{diagnostics}", generated, [], output_path=output_path)
        runtime_files, runtime_error = self._module_runtime_files(program, root)
        if project_metadata.ui_framework(program.metadata) == "dui":
            # 窗体 XML 以 RCDATA 编入 EXE；同目录仍发布一份，供设计期直接替换布局。
            runtime_files.extend(self._dui_runtime_files(program, root, generated))
        module_sources, source_error = self._module_source_files(program, root)
        dependency_error = runtime_error or source_error
        if dependency_error:
            return BuildResult(
                False, False, [], dependency_error, generated, [],
                output_path=output_path, source_files=[],
            )
        environment = tool_environment(root, process_environment(config.environment))
        uses_msvc = (
            project_metadata.ui_framework(program.metadata) == "dui"
            or Path(config.compiler).name.casefold() == "cl.exe"
            or (os.name == "nt" and config.auto_toolchain and config.platform in {"Win32", "x64"})
        )
        if uses_msvc:
            msvc = detect_msvc_environment(root, config)
            compiler = msvc["compiler"]
            environment = msvc["environment"]
        else:
            msvc = None
            compiler = resolve_executable(config.compiler or "c++", root, environment)
        if msvc is not None and (msvc["error"] or not self._is_msvc_compiler(compiler)):
            fallback = (
                "DUI 项目必须使用安装了 C++ DUI 组件的 cl.exe。"
                if project_metadata.ui_framework(program.metadata) == "dui"
                else "普通 MSVC 项目必须使用完整的 cl.exe、C++ 标准库和 Windows SDK 环境。"
            )
            return BuildResult(
                False,
                False,
                [],
                msvc["error"] or fallback,
                generated,
                [],
                output_path=output_path,
                source_files=[],
            )
        platform_error = self._compiler_platform_error(
            compiler,
            config,
            root,
            environment,
        )
        if platform_error:
            return BuildResult(
                False,
                False,
                [],
                platform_error,
                generated,
                [],
                output_path=output_path,
                source_files=[],
            )
        toolchain_runtime_files, toolchain_runtime_error = self._toolchain_runtime_files(
            compiler,
            target_kind,
            root,
            environment,
        )
        if toolchain_runtime_error:
            return BuildResult(
                False, False, [], toolchain_runtime_error, generated, [],
                output_path=output_path, source_files=[],
            )
        sources = [path for path in generated if path.suffix.lower() in {".cpp", ".cc", ".cxx"}]
        sources.extend(module_sources)
        definitions = self._module_build_flags(program, root)[3]
        if debug_output:
            definitions = [*definitions, "-DEIDE_DEBUG_OUTPUT"]
        fingerprint = self._build_fingerprint(
            program,
            config,
            compiler,
            generated,
            sources,
            runtime_files,
            root,
            debug_output=debug_output,
        )
        token.check()
        needs_debug_symbols = (
            debug_output and msvc is not None and target_kind != "static"
            and config.name in {"Debug", "RelWithDebInfo"}
        )
        has_debug_symbols = not needs_debug_symbols or output_path.with_suffix(".pdb").is_file()
        cached_files: list[Path] = []
        if publish_output and not force_rebuild and has_debug_symbols and self._can_reuse_build(
            build_dir,
            output_path,
            runtime_files,
            fingerprint,
            cached_files=cached_files,
        ):
            token.seal()
            reused = BuildResult(
                True,
                False,
                [],
                "[增量] 构建输入未变化，复用现有产物。",
                generated,
                [],
                output_path=output_path,
                source_files=sources,
                generated_project=project,
                published_files=tuple(cached_files),
            )
            if target_kind == "module":
                try:
                    package_path = self._publish_module_package(
                        program, root, output_path, generated, config, compiler, source_dir=source_dir,
                        result=reused,
                    )
                except (OSError, TypeError, ValueError) as error:
                    reused.success = False
                    reused.output = f"{reused.output}\n模块包生成失败：{error}".strip()
                else:
                    reused.output = f"{reused.output}\n模块包已生成：{package_path}".strip()
            return reused
        compile_root, compile_sources = self._prepare_compile_workspace(
            program, config, root, build_dir, generated, sources,
            source_dir=source_dir, isolated=debug_output or not publish_output,
        )
        try:
            compile_output = compile_root / output_path.name
            commands = self._build_commands(
                program, root, config, source_dir, compiler, target_kind, compile_root,
                compile_sources, compile_output, definitions, environment,
                force_rebuild=force_rebuild,
                object_root=build_dir,
                duilib_cache_root=None if publish_output else build_dir,
            )
            if not compiler:
                shutil.rmtree(compile_root, ignore_errors=True)
                return BuildResult(False, False, commands[-1], "找不到 C++ 编译器，请配置 compiler。", generated, commands, output_path=output_path, source_files=sources)
            object_cache = getattr(commands, "cache", None)
            if object_cache is None and publish_output and msvc is None and target_kind != "static" and len(compile_sources) > 1 and len(commands) == 1:
                # 源码支持库仍按用户源码编译，单文件修改时仅复用依赖未变化的
                # 目标文件。缓存按项目、平台和配置存放，清理构建时一并删除。
                mapping = dict(zip(compile_sources, sources, strict=True))
                mapping.update({
                    compile_root / path.relative_to(source_dir): path
                    for path in generated if path.suffix.lower() in {".hpp", ".h", ".hh", ".hxx"}
                })
                object_cache = ObjectBuildCache(compile_root.parent / "objects", compile_root, mapping)
                commands = object_cache.plan(commands[0], compile_sources, environment, rebuild=force_rebuild)
            result = self._run_compile(
                config,
                root,
                build_dir,
                compile_root,
                commands,
                generated,
                output_path,
                compile_output,
                sources,
                runtime_files,
                toolchain_runtime_files=toolchain_runtime_files,
                environment=environment,
                object_cache=object_cache,
                cancellation=token,
                publish_output=publish_output,
            )
            if object_cache is not None:
                result.output = (f"[增量] 编译 {object_cache.compiled} 个源文件，复用 {object_cache.reused} 个目标文件。\n"
                                 + result.output).strip()
            if reference_messages:
                result.output = "\n".join((*reference_messages, result.output)).strip()
            if result.success and publish_output and target_kind == "module":
                try:
                    package_path = self._publish_module_package(
                        program, root, output_path, generated, config, compiler, source_dir=source_dir,
                        result=result,
                    )
                except (OSError, TypeError, ValueError) as error:
                    result.success = False
                    result.output = f"{result.output}\n模块包生成失败：{error}".strip()
                else:
                    result.output = f"{result.output}\n模块包已生成：{package_path}".strip()
            if result.success and publish_output:
                self._write_build_state(build_dir, fingerprint, output_path, object_cache, runtime_files)
            result.generated_project = project
            return result
        finally:
            # 命令规划、对象缓存或发布异常也必须回收本次工作区。
            shutil.rmtree(compile_root, ignore_errors=True)

    @staticmethod
    def _resource_input_error(program: Program, root: Path) -> str:
        """构建前阻止未完成的资源声明进入生成器。"""
        issues: list[str] = []
        for resource in named_declarations(program.resources):
            if not resource.resource_id.strip():
                issues.append(f"资源“{resource.name}”缺少资源 ID")
            if not resource.path.strip():
                issues.append(f"资源“{resource.name}”尚未选择文件")
            elif not resource.source_path(root).is_file():
                issues.append(f"找不到资源“{resource.name}”的文件：{resource.path}")
        return "资源检查失败：\n" + "\n".join(issues) if issues else ""

    @staticmethod
    def _file_signature(path: Path) -> tuple[str, int, int] | None:
        """返回文件的轻量状态，用于增量构建判断。"""
        try:
            stat = path.stat()
        except OSError:
            return None
        return (str(path.resolve()), stat.st_mtime_ns, stat.st_size)

    @classmethod
    def _call_validation_key(
        cls,
        program: Program,
        root: Path,
        excluded_assembly_ids: set[str] | frozenset[str] | None,
    ) -> str:
        """构造函数调用校验的缓存键。

        校验结果取决于 program 结构、排除集合，以及支持库头文件的函数签名。
        前两者来自内存，头文件签名来自磁盘，必须一并纳入，避免头文件变化后
        仍复用旧诊断。签名计算只做 stat，不读取内容，代价很低。
        """
        header_signatures: list[tuple[str, int, int] | None] = []
        for reference in program.module_references:
            if not reference.enabled:
                continue
            for value in reference.headers:
                header = resolve_reference_header(reference.path, value, root)
                header_signatures.append(cls._file_signature(header) if header is not None else None)
        program_data = program.to_dict()
        for key in (project_metadata.KEY_WORKSPACE_SESSION, project_metadata.KEY_DEBUG_BREAKPOINTS,
                    project_metadata.KEY_BUILD_CONFIGURATION):
            program_data["metadata"].pop(key, None)
        payload = {
            "program": program_data,
            "root": str(root.resolve()),
            "excluded": sorted(excluded_assembly_ids or ()),
            "headers": header_signatures,
            "validator_version": 1,
        }
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    def validate_calls(self, program: Program, root: Path) -> tuple[CallValidationIssue, ...]:
        """复用当前项目的调用诊断，并核对磁盘上的支持库签名。"""
        excluded = _excluded_module_assemblies(program)
        key = self._call_validation_key(program, root, excluded)
        cached = self._call_validation_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        issues = validate_function_calls(program, root, excluded_assembly_ids=excluded)
        self._call_validation_cache = (key, issues)
        return issues

    @classmethod
    def _build_fingerprint(
        cls,
        program: Program,
        config: BuildConfiguration,
        compiler: str,
        generated: list[Path],
        sources: list[Path],
        runtime_files: list[tuple[Path, str]],
        root: Path,
        *,
        debug_output: bool = False,
    ) -> str:
        """收集直接编译输入，避免调试每次都重新编译未变化源码。"""
        generated_inputs = []
        for path in generated:
            try:
                content = path.read_bytes()
            except OSError:
                content = b""
            generated_inputs.append((str(path.resolve()), hashlib.sha256(content).hexdigest()))
        file_inputs = [cls._file_signature(path) for path in sources]
        runtime_inputs = [
            (cls._file_signature(path), target_name)
            for path, target_name in runtime_files
        ]
        header_inputs: list[tuple[str, int, int] | None] = []
        for reference in program.module_references:
            if not reference.enabled:
                continue
            base = Path(reference.path) if reference.path else root
            if not base.is_absolute():
                base = root / base
            if base.is_file() or (not base.exists() and base.suffix):
                base = base.parent
            for value in reference.headers:
                header = Path(value) if Path(value).is_absolute() else base / value
                header_inputs.append(cls._file_signature(header.resolve()))
        if project_metadata.ui_framework(program.metadata) == "dui":
            # DUI 项目即使没有显式 SDK 引用也会编译这个头文件。
            header_inputs.extend(
                cls._file_signature(path) for path in sorted(cls._DUI_SDK_INCLUDE.glob("*.h"))
            )
        resource_inputs = [
            (resource.to_dict(), cls._file_signature(resource.source_path(root)))
            for resource in named_declarations(program.resources)
        ]
        _includes, library_flags, libraries, _definitions = cls._module_build_flags(program, root)
        library_inputs: list[tuple[str, int, int] | None] = []
        search_dirs = [Path(value[2:]) for value in library_flags if value.startswith("-L")]
        for value in (*library_flags, *libraries):
            if value.startswith("-l"):
                name = value[2:]
                for directory in search_dirs:
                    library_inputs.extend(cls._file_signature(directory / candidate) for candidate in (
                        f"lib{name}.a", f"lib{name}.dll.a", f"lib{name}.so", f"{name}.lib",
                    ))
            elif not value.startswith("-L"):
                library_inputs.append(cls._file_signature(Path(value)))
        ignored_metadata = {
            project_metadata.KEY_WORKSPACE_SESSION,
            project_metadata.KEY_DEBUG_BREAKPOINTS,
            project_metadata.KEY_BUILD_CONFIGURATION,
        }
        build_config = config.to_dict()
        for key in ("debugger", "executable", "arguments", "working_directory", "debug_dir",
                    "process_timeout", "autosave_interval"):
            build_config.pop(key, None)
        payload = {
            "build_recipe_version": cls.DIRECT_BUILD_RECIPE_VERSION,
            "debug_output": debug_output,
            "program": program.id,
            "metadata": {key: value for key, value in program.metadata.items() if key not in ignored_metadata},
            "module_references": [reference.to_dict() for reference in program.module_references],
            "configuration": build_config,
            "compiler": cls._file_signature(Path(compiler)) if Path(compiler).is_file() else compiler,
            "generated": generated_inputs,
            "sources": file_inputs,
            "headers": header_inputs,
            "runtime": runtime_inputs,
            "libraries": library_inputs,
            "environment": process_environment(config.environment),
            "resources": resource_inputs,
        }
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()

    @staticmethod
    def _build_state_path(build_dir: Path) -> Path:
        return build_dir / ".sulang-build-state.json"

    @classmethod
    def _can_reuse_build(
        cls,
        build_dir: Path,
        output_path: Path,
        runtime_files: list[tuple[Path, str]],
        fingerprint: str,
        *, cached_files: list[Path] | None = None,
    ) -> bool:
        if not output_path.is_file():
            return False
        state_path = cls._build_state_path(build_dir)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return False
        if not isinstance(state, dict) or state.get("fingerprint") != fingerprint:
            return False
        if state.get("dependencies_complete") is not True:
            return False
        if state.get("dependencies") and not dependencies_unchanged(state["dependencies"]):
            return False
        state_runtime_files = state.get("runtime_files")
        if not isinstance(state_runtime_files, list) or not all(isinstance(item, str) for item in state_runtime_files):
            return False
        if any(name not in state_runtime_files for _, name in runtime_files):
            return False
        try:
            verified = output_digests(output_path.absolute(), state_runtime_files)
            if state.get("outputs") != verified:
                return False
            if cached_files is not None:
                cached_files.extend(output_path.parent / name for name in verified)
            return True
        except (OSError, ValueError):
            return False

    @classmethod
    def _write_build_state(
        cls,
        build_dir: Path,
        fingerprint: str,
        output_path: Path,
        object_cache: ObjectBuildCache | None = None,
        runtime_files: list[tuple[Path, str]] | None = None,
    ) -> None:
        """写入小型构建状态文件，失败不影响已经成功的产物。"""
        try:
            build_dir.mkdir(parents=True, exist_ok=True)
            names = [target for _source, target in (runtime_files or [])]
            atomic_write_text(
                cls._build_state_path(build_dir),
                json.dumps({"fingerprint": fingerprint,
                            "outputs": output_digests(output_path.absolute(), names),
                            "dependencies_complete": (
                                object_cache is None
                                or bool(getattr(object_cache, "dependencies_complete", False))
                            ),
                            "dependencies": list(getattr(object_cache, "dependencies", {}).values()) if object_cache else [],
                            "runtime_files": names},
                           ensure_ascii=False),
                encoding="utf-8",
            )
        except (OSError, ValueError):
            return

    @staticmethod
    def _module_compatibility_error(program: Program, config: BuildConfiguration) -> str:
        """构建前复核项目引用约束，防止切换配置后误用不兼容二进制库。"""
        toolchain = detect_toolchain(
            config.compiler,
            uses_dui=project_metadata.ui_framework(program.metadata) == "dui",
        )
        issues: list[str] = []
        for reference in program.module_references:
            if not reference.enabled or not reference.module_id:
                continue
            reference_issues = compatibility_issues(
                manifest_version=reference.module_manifest_version,
                api_version=reference.module_api_version or "1.0.0",
                ide_version=reference.module_ide_version,
                abi=reference.module_abi,
                systems=tuple(reference.module_systems),
                toolchains=tuple(reference.module_toolchains),
                configurations=tuple(reference.module_configurations),
                target_platform=config.platform,
                configuration=config.name,
                toolchain=toolchain,
            )
            issues.extend(f"{reference.name}：{message}" for message in reference_issues)
        return "支持库与当前构建环境不兼容：\n" + "\n".join(issues) if issues else ""

    def _output_path(self, target_kind: str, target_name: str, build_dir: Path) -> Path:
        """按目标类型推导最终产物路径。"""
        suffix = ".exe" if os.name == "nt" and target_kind == "executable" else ""
        if target_kind == "static":
            return build_dir / "lib" / (f"{target_name}.lib" if os.name == "nt" else f"lib{target_name}.a")
        if target_kind in {"shared", "module"}:
            return build_dir / "lib" / (f"{target_name}.dll" if os.name == "nt" else f"lib{target_name}.so")
        return build_dir / f"{target_name}{suffix}"

    def _prepare_compile_workspace(
        self,
        program: Program,
        config: BuildConfiguration,
        root: Path,
        build_dir: Path,
        generated: list[Path],
        sources: list[Path],
        *,
        source_dir: Path | None = None,
        isolated: bool = False,
    ) -> tuple[Path, list[Path]]:
        """准备 ASCII 编译工作区，并保留生成源码的相对路径身份。

        MinGW 的链接器在最终输出路径包含非 ASCII 字符时会失败，因此先在
        ASCII 临时工作区编译，成功后再发布到配置目录。生成源码必须保留
        相对于输出目录的路径，否则不同目录下的同名文件会失去断点身份。
        """
        if config.name == "Debug" or isolated:
            compile_root = build_dir / ".compile"
        else:
            compile_root = config.resolve_build_cache_directory(root) / ".compile"
        if compile_root.exists():
            shutil.rmtree(compile_root, ignore_errors=True)
        compile_root.mkdir(parents=True, exist_ok=True)
        try:
            if source_dir is None:
                source_dir, _resolved_build_dir = config.resolve_directories(root)
            compile_sources: list[Path] = []
            used_targets: set[str] = set()
            for source in sources:
                resolved_source = source.resolve()
                try:
                    relative = resolved_source.relative_to(source_dir)
                except ValueError:
                    relative = Path("_external") / source.name
                normalized = relative.as_posix().casefold()
                if normalized in used_targets:
                    digest = hashlib.sha1(
                        str(resolved_source).encode("utf-8", "surrogatepass")
                    ).hexdigest()[:8]
                    relative = relative.with_name(f"{relative.stem}_{digest}{relative.suffix}")
                    normalized = relative.as_posix().casefold()
                used_targets.add(normalized)
                target = compile_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if not self._same_file_state(source, target):
                    shutil.copy2(source, target)
                compile_sources.append(target)
            for generated_file in generated:
                # .rc 在编译工作区内由 rc.exe 执行，它引用的窗体 XML 与图片必须同处一地。
                if generated_file.suffix.lower() in {
                    ".hpp", ".h", ".hh", ".hxx", ".rc", ".xml",
                    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".ico", ".bin",
                }:
                    generated_target = compile_root / generated_file.relative_to(source_dir)
                    generated_target.parent.mkdir(parents=True, exist_ok=True)
                    if not self._same_file_state(generated_file, generated_target):
                        shutil.copy2(generated_file, generated_target)
            for resource in getattr(program, "resources", []):
                source = resource.source_path(root)
                if not source.is_file():
                    continue
                target = compile_root / Path(resource.path)
                target.parent.mkdir(parents=True, exist_ok=True)
                if not self._same_file_state(source, target):
                    shutil.copy2(source, target)
            return compile_root, compile_sources
        except BaseException:
            shutil.rmtree(compile_root, ignore_errors=True)
            raise

    @staticmethod
    def _same_file_state(source: Path, target: Path) -> bool:
        try:
            source_stat, target_stat = source.stat(), target.stat()
        except OSError:
            return False
        return source_stat.st_size == target_stat.st_size and source_stat.st_mtime_ns == target_stat.st_mtime_ns

    def _build_commands(self, program: Program, project_root: Path, config: BuildConfiguration, source_dir: Path,
                        compiler: str, target_kind: str, compile_root: Path, compile_sources: list[Path],
                        output_path: Path, definitions: list[str],
                        environment: dict[str, str] | None = None,
                        *, force_rebuild: bool = False, object_root: Path | None = None,
                        duilib_cache_root: Path | None = None) -> list[list[str]]:
        """组装 static/shared/executable 目标的直接编译命令。"""
        if not compiler:
            return [[config.compiler or "c++"]]
        if project_metadata.ui_framework(program.metadata) == "dui":
            return self._build_msvc_dui_commands(
                program, project_root, config, compiler, compile_root, compile_sources, output_path, definitions,
                environment, force_rebuild=force_rebuild, source_dir=source_dir, object_root=object_root,
                duilib_cache_root=duilib_cache_root,
            )
        # 共享库/模块通过 API 宏切换 dllimport 与 dllexport。直接编译不会收到
        # CMake 的目标定义，因此 MSVC/GNU 编译库时都必须显式加入 BUILDING 宏。
        if target_kind in {"shared", "module"}:
            building_macro = getattr(self.generator, "_building_macro", "")
            if building_macro and f"-D{building_macro}" not in definitions:
                definitions = [*definitions, f"-D{building_macro}"]
        if self._is_msvc_compiler(compiler):
            return self._build_msvc_commands(
                program, project_root, config, compiler, compile_root, compile_sources, output_path, definitions,
                environment, force_rebuild=force_rebuild, source_dir=source_dir, object_root=object_root,
            )
        include_dirs, library_dirs, libraries, _module_definitions = self._module_build_flags(program, project_root)
        commands: list[list[str]] = []
        compile_flags, link_flags = self._gnu_configuration_flags(config, compile_root, source_dir)
        if target_kind == "static":
            objects: list[Path] = []
            for index, source in enumerate(compile_sources):
                object_path = compile_root / f"su_obj_{index}.o"
                objects.append(object_path)
                source_argument = self._compile_source_argument(source, compile_root)
                commands.append([
                    compiler,
                    *compile_flags,
                    "-std=c++20",
                    "-finput-charset=UTF-8",
                    "-fexec-charset=UTF-8",
                    *definitions,
                    "-I.",
                    *include_dirs,
                    "-c",
                    source_argument,
                    "-o",
                    object_path.name,
                ])
            # 静态库归档器必须与当前编译器成套；优先使用 IDE 随附的
            # MinGW bin，避免 PATH 中的系统 ar 与 g++ ABI 不匹配。
            compile_environment = environment or tool_environment(
                project_root,
                process_environment(config.environment),
            )
            archive_tool = (
                resolve_executable("ar.exe", project_root, compile_environment)
                or resolve_executable("ar", project_root, compile_environment)
                or "ar"
            )
            commands.append([archive_tool, "rcs", output_path.name, *[item.name for item in objects]])
        else:
            source_arguments = [self._compile_source_argument(path, compile_root) for path in compile_sources]
            command = [compiler, *compile_flags, "-std=c++20", "-finput-charset=UTF-8", "-fexec-charset=UTF-8",
                       *definitions, "-I.", *include_dirs, *source_arguments, "-o", output_path.name]
            # Windows MinGW 可执行文件不能依赖 IDE 启动时临时注入的 DLL 路径。
            # 完全静态链接同时覆盖 libgcc、libstdc++ 和 libwinpthread，保证资源管理器
            # 直接双击构建产物时仍能启动；共享库继续使用同一份动态 C++ ABI。
            if target_kind == "executable" and detect_toolchain(compiler) == "mingw":
                command[1:1] = ["-static", "-static-libgcc", "-static-libstdc++"]
            if target_kind in {"shared", "module"}:
                command.insert(1, "-shared")
                # 模块引用需要导入库才能被宿主链接；MinGW 默认不生成时显式指定。
                # 导入库先落在编译工作区，成功发布时随 DLL 一起复制到构建目录。
                command.append(f"-Wl,--out-implib,{output_path.with_suffix('.lib').name}")
            # 窗口项目的自动入口是 WinMain，直接编译时同步选择 Windows GUI 子系统。
            if target_kind == "executable" and project_metadata.subsystem(program.metadata) == "windows":
                command.append("-mwindows")
                if "-luser32" not in libraries:
                    command.append("-luser32")
            command.extend([*library_dirs, *libraries, *link_flags])
            commands.append(command)
        return commands

    @staticmethod
    def _gnu_configuration_flags(
        config: BuildConfiguration,
        compile_root: Path,
        source_dir: Path,
    ) -> tuple[list[str], list[str]]:
        """返回 GNU 风格工具链的编译参数和仅链接阶段参数。"""
        debug_path = f"-fdebug-prefix-map={compile_root.resolve()}={source_dir.resolve()}"
        if config.name == "Debug":
            # 调试配置关闭优化，保证断点与生成语句保持稳定映射。
            return ["-g", "-O0", debug_path], []
        if config.name == "RelWithDebInfo":
            return ["-g", "-O2", "-DNDEBUG", debug_path], []
        optimization = "-Os" if config.name == "MinSizeRel" else "-O2"
        compile_flags = [optimization, "-DNDEBUG", "-ffunction-sections", "-fdata-sections"]
        # 发布配置不携带 DWARF 和普通符号表，并回收静态运行库中未引用的节。
        return compile_flags, ["-Wl,--gc-sections", "-s"]

    @staticmethod
    def _toolchain_runtime_files(
        compiler: str,
        target_kind: str,
        project_root: Path,
        environment: dict[str, str],
    ) -> tuple[list[tuple[Path, str]], str]:
        """收集 MinGW DLL 目标需要随产物发布的 C++ 运行库。"""
        if target_kind not in {"shared", "module"} or detect_toolchain(compiler) != "mingw":
            return [], ""
        compiler_dir = Path(compiler).resolve().parent
        search_dirs = [compiler_dir]
        path_value = next((value for key, value in environment.items() if key.casefold() == "path"), "")
        search_dirs.extend(
            path if path.is_absolute() else (project_root / path).resolve()
            for value in path_value.split(os.pathsep)
            if value
            for path in (Path(value),)
        )
        patterns = ("libstdc++-6.dll", "libgcc_s_*-1.dll", "libwinpthread-1.dll")
        files: list[tuple[Path, str]] = []
        seen: set[str] = set()
        for directory in search_dirs:
            try:
                candidates = [path for pattern in patterns for path in directory.glob(pattern)]
            except OSError:
                continue
            for path in candidates:
                key = path.name.casefold()
                if key not in seen and path.is_file():
                    files.append((path.resolve(), path.name))
                    seen.add(key)
        if "libstdc++-6.dll" not in seen:
            return files, ""
        return files, ""

    @staticmethod
    def _remove_stale_toolchain_runtime_files(
        build_dir: Path,
        runtime_files: list[tuple[Path, str]],
        toolchain_candidates: list[tuple[Path, str]],
    ) -> None:
        """清理旧版本曾发布、当前目标已不再导入的 MinGW DLL。"""
        state_path = BuildManager._build_state_path(build_dir)
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        previous = state.get("runtime_files") if isinstance(state, dict) else None
        if not isinstance(previous, list) or any(not isinstance(item, str) for item in previous):
            return
        current = {target.casefold() for _source, target in runtime_files}
        candidate_names = {target.casefold() for _source, target in toolchain_candidates}
        for name in previous:
            normalized = name.casefold()
            if normalized in candidate_names and normalized not in current:
                try:
                    (build_dir / "lib" / name).unlink(missing_ok=True)
                except OSError:
                    continue

    @staticmethod
    def _select_toolchain_runtime_files(
        output_path: Path,
        candidates: list[tuple[Path, str]],
        project_root: Path,
        environment: dict[str, str],
    ) -> list[tuple[Path, str]]:
        """按 PE 导入表筛选实际需要发布的 MinGW DLL。"""
        if not candidates:
            return []
        objdump = (
            resolve_executable("objdump.exe", project_root, environment)
            or resolve_executable("objdump", project_root, environment)
        )
        if not objdump:
            # 自定义工具链可能没有 objdump；宁可完整发布候选运行库，也不留下无法启动的 DLL。
            return candidates
        try:
            result = subprocess.run(
                [objdump, "-p", str(output_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            return candidates
        if result.returncode != 0:
            return candidates
        imports = {
            line.split(":", 1)[1].strip().casefold()
            for line in result.stdout.splitlines()
            if "DLL Name:" in line and ":" in line
        }
        return [item for item in candidates if item[1].casefold() in imports]

    @staticmethod
    def _is_msvc_compiler(compiler: str) -> bool:
        return bool(compiler) and Path(compiler).name.casefold() == "cl.exe"

    @classmethod
    def _compiler_platform_error(
        cls,
        compiler: str,
        config: BuildConfiguration,
        project_root: Path,
        environment: dict[str, str],
    ) -> str:
        """在编译前检查 GNU 工具链的真实目标架构。"""
        if not compiler or detect_toolchain(compiler) not in {"mingw", "gcc", "clang"}:
            return ""
        try:
            completed = subprocess.run(
                [compiler, "-dumpmachine"],
                cwd=project_root,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=min(config.process_timeout, 10),
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except (OSError, subprocess.SubprocessError):
            # 自定义编译器不支持探测时交给产物 PE 头复核，避免误拒绝兼容包装器。
            return ""
        if completed.returncode != 0:
            return ""
        target = next((line.strip() for line in completed.stdout.splitlines() if line.strip()), "")
        actual = cls._target_triple_architecture(target)
        expected = cls._PE_MACHINES.get(config.platform)
        if not actual or expected is None or actual == expected[1]:
            return ""
        managed_hint = (
            "IDE 随附 MinGW 当前仅支持 x64；请选择 x64，或关闭自动工具链并配置真正的目标架构编译器。"
            if config.auto_toolchain
            else "请在项目环境中配置与所选平台一致的交叉编译器。"
        )
        return (
            f"目标平台为 {config.platform}（{expected[1]}），但当前编译器实际目标为 "
            f"{actual}（{target}）。{managed_hint}"
        )

    @staticmethod
    def _target_triple_architecture(target: str) -> str:
        """从 GNU 目标三元组提取 IDE 使用的架构名称。"""
        architecture = target.strip().casefold().split("-", 1)[0]
        if architecture in {"x86_64", "amd64"}:
            return "x64"
        if architecture in {"i386", "i486", "i586", "i686", "x86"}:
            return "x86"
        if architecture in {"aarch64", "arm64"}:
            return "ARM64"
        return ""

    @staticmethod
    def _pe_machine(path: Path) -> int | None:
        """读取 PE COFF Machine；非 PE 文件返回空值。"""
        try:
            with path.open("rb") as stream:
                header = stream.read(64)
                if len(header) < 64 or header[:2] != b"MZ":
                    return None
                pe_offset = struct.unpack_from("<I", header, 0x3C)[0]
                stream.seek(pe_offset)
                pe_header = stream.read(6)
        except (OSError, struct.error):
            return None
        if len(pe_header) != 6 or pe_header[:4] != b"PE\0\0":
            return None
        return struct.unpack_from("<H", pe_header, 4)[0]

    @classmethod
    def _binary_platform_error(cls, path: Path, platform: str) -> str:
        """核对最终 PE 架构，阻止错误位数的产物发布或启动。"""
        expected = cls._PE_MACHINES.get(platform)
        machine = cls._pe_machine(path)
        if expected is None:
            return ""
        if machine is None:
            if path.suffix.casefold() not in {".exe", ".dll"}:
                return ""
            return f"无法读取编译产物 {path.name} 的 PE 架构，已停止发布或启动。"
        if machine == expected[0]:
            return ""
        actual = next(
            (label for value, label in cls._PE_MACHINES.values() if value == machine),
            f"未知架构 0x{machine:04X}",
        )
        return (
            f"目标平台为 {platform}（{expected[1]}），但编译器生成了 {actual} PE 文件。"
            "已停止发布，请检查编译器或交叉编译工具链。"
        )

    @staticmethod
    def _dui_runtime_files(program: Program, root: Path, generated: list[Path]) -> list[tuple[Path, str]]:
        """窗体 XML 已编入 EXE 资源；同目录副本仅用于设计期替换布局的兜底加载。"""
        files: list[tuple[Path, str]] = []
        for path in generated:
            if path.name == "SuDuiWindow.xml":
                files.append((path, "SuDuiWindow.xml"))
        for resource in getattr(program, "resources", []):
            source = resource.source_path(root)
            if source.is_file():
                files.append((source, resource.path.replace("\\", "/")))
        return files

    def _build_msvc_dui_commands(
        self,
        program: Program,
        project_root: Path,
        config: BuildConfiguration,
        compiler: str,
        compile_root: Path,
        compile_sources: list[Path],
        output_path: Path,
        definitions: list[str],
        environment: dict[str, str] | None = None,
        *,
        force_rebuild: bool = False,
        source_dir: Path | None = None,
        object_root: Path | None = None,
        duilib_cache_root: Path | None = None,
    ) -> list[list[str]]:
        """构造 duilib 静态链接的 MSVC 编译命令。

        duilib 上游源码是 GBK 编码，必须单独编译且不能加 /utf-8；
        SuLang 生成的 C++ 文件是 UTF-8，使用 /utf-8 编译后与 duilib 对象文件链接。
        """
        if not self._is_msvc_compiler(compiler):
            return [[compiler or "cl.exe"]]
        include_dirs, library_dirs, libraries, _module_definitions = self._module_build_flags(program, project_root)
        translated_definitions = [f"/D{item[2:]}" for item in definitions if item.startswith("-D")]
        translated_includes = [f"/I{item[2:]}" for item in include_dirs if item.startswith("-I")]
        translated_library_dirs = [f"/LIBPATH:{item[2:]}" for item in library_dirs if item.startswith("-L")]
        translated_libraries = [
            f"{item[2:]}.lib" if item.startswith("-l") else item
            for item in libraries
        ]
        sources = [self._compile_source_argument(path, compile_root) for path in compile_sources]
        duilib_source_dir = Path(__file__).resolve().parents[1] / "third_party" / "duilib" / "DuiLib"
        if not duilib_source_dir.is_dir():
            raise ValueError(f"未找到 duilib 源码目录：{duilib_source_dir}")
        # duilib 源码必须位于 ASCII 编译工作区内： cl 以 compile_root 为 cwd，
        # 同时也避免 IDE 安装在非 ASCII 路径时编译器无法解析源文件。
        duilib_workspace = compile_root / "duilib_src"
        shutil.copytree(duilib_source_dir, duilib_workspace, dirs_exist_ok=True)
        duilib_sources = sorted([
            *duilib_workspace.rglob("*.cpp"),
            *duilib_workspace.rglob("*.c"),  # stb_image.c 提供图片解码实现
        ])
        # 内置组件 SDK 是 DUI 项目的默认能力，不依赖项目显式添加模块引用。
        sdk_include = self._DUI_SDK_INCLUDE
        sdk_workspace = compile_root / "dui_sdk_include"
        if sdk_include.is_dir():
            shutil.copytree(sdk_include, sdk_workspace, dirs_exist_ok=True)
        normal_source_dir, normal_build_root = config.resolve_directories(project_root)
        source_dir = source_dir or normal_source_dir
        duilib_object_dir = (
            (duilib_cache_root or normal_build_root) / "objects" / "dui"
            / config.platform_directory() / config.name
        )
        # 基础库对象放在持久目录：源码和编译参数不变时直接复用，避免每次
        # 构建都重新编译 35 个 duilib 源文件。
        duilib_object_dir.mkdir(parents=True, exist_ok=True)
        duilib_objects = [duilib_object_dir / f"{source.stem}.obj" for source in duilib_sources]
        duilib_arguments = [self._compile_source_argument(path, compile_root) for path in duilib_sources]
        common_flags = [
            "/nologo",
            "/EHsc",
            "/MP",
            "/FS",
            # duilib 与 CRT 均为静态链接，生成程序不依赖目标机器预装运行库。
            "/MT",
            "/DUNICODE",
            "/D_UNICODE",
            "/DUILIB_STATIC",
            # C++17 的 std::byte 会与 GDI+ 的 byte 冲突（C2872）。
            "/D_HAS_STD_BYTE=0",
            "/D_CRT_SECURE_NO_WARNINGS",
            "/D_WIN32_WINNT=0x0601",
        ]
        optimization = "/Od" if config.name == "Debug" else ("/O1" if config.name == "MinSizeRel" else "/O2")
        release_definition = [] if config.name == "Debug" else ["/DNDEBUG"]
        duilib_flags = [
            *common_flags,
            "/std:c++17",
            optimization,
            *release_definition,
            "/Gy",
            # 上游头文件保留历史 typedef，且少量源码混用 UTF-8/GBK；
            # 这两类告警不属于项目代码，也不影响生成结果。
            "/wd4091",
            "/wd4819",
        ]
        duilib_key = hashlib.sha256(json.dumps({
            "version": 1,
            "sources": tree_signature(duilib_source_dir),
            "compiler": file_signature(Path(compiler)),
            "flags": duilib_flags,
        }, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        duilib_cache = DuiBaseObjectCache(duilib_object_dir, duilib_key, duilib_objects)
        skip_duilib = duilib_cache.plan(rebuild=force_rebuild)
        duilib_command = [
            compiler,
            *duilib_flags,
            f"/I{duilib_workspace}",
            "/c",
            *duilib_arguments,
            f"/Fo{duilib_object_dir}\\",
        ]
        # 窗体 XML 以 RCDATA 资源编入 EXE：duilib 的 CDialogBuilder 只有收到整数
        # 资源 ID 时才走 FindResource（Core/UIDlgBuilder.cpp:25），字符串形式只当文件路径。
        resource_script = compile_root / "SuDuiResources.rc"
        resource_object = compile_root / "SuDuiResources.res"
        resource_commands: list[list[str]] = []
        if resource_script.is_file():
            rc_tool = resolve_executable("rc.exe", project_root, environment or {}) or "rc.exe"
            resource_commands.append([
                rc_tool,
                "/nologo",
                f"/I{compile_root}",
                f"/fo{resource_object.name}",
                resource_script.name,
            ])
        commands: BuildCommands = BuildCommands()
        if not skip_duilib:
            commands.append(duilib_command)
        su_objects = [compile_root / f"su_obj_{index}.obj" for index, _source in enumerate(sources)]
        su_compile_base = [
            compiler,
            *common_flags,
            "/std:c++20",
            "/utf-8",
            # duilib 头文件为 GBK 编码，包含在 UTF-8 编译单元中会产生 C4828 警告。
            "/wd4828",
            # duilib 公共头文件保留历史 typedef，宿主代码包含时会触发 C4091。
            "/wd4091",
            *translated_definitions,
            "/I.",
            "/Idui_sdk_include",
            f"/I{duilib_workspace}",
            *translated_includes,
        ]
        if config.name in {"Debug", "RelWithDebInfo"}:
            optimization = "/Od" if config.name == "Debug" else "/O2"
            su_compile_base.extend([
                # /Z7 把调试信息写入对象文件，避免逐文件编译时共享 PDB 被覆盖。
                "/Z7",
                optimization,
                *(["/DNDEBUG"] if config.name == "RelWithDebInfo" else []),
                "/Gy",
                "/Gw",
                "/experimental:deterministic",
                f"/pathmap:{compile_root.resolve()}={source_dir}",
            ])
        else:
            optimization = "/O1" if config.name == "MinSizeRel" else "/O2"
            su_compile_base.extend([optimization, "/DNDEBUG", "/Gy", "/Gw"])
        su_compile_commands = [
            [*su_compile_base, "/c", source, f"/Fo{object_path.name}"]
            for source, object_path in zip(sources, su_objects, strict=True)
        ]
        cache_dir = (
            (object_root or normal_build_root) / "objects" / "msvc"
            / config.platform_directory() / config.name / f"dui_{output_path.stem}"
        )
        include_paths = [
            compile_root,
            sdk_workspace,
            duilib_workspace,
            *[Path(item[2:]) for item in translated_includes if item.startswith("/I")],
        ]
        object_cache = MsvcObjectBuildCache(
            cache_dir,
            compile_root,
            dict(zip(compile_sources, compile_sources, strict=True)),
            compiler=compiler,
            environment=environment or {},
            include_dirs=include_paths,
            header_files=[],
        )
        commands.extend(
            object_cache.plan(su_compile_commands, compile_sources, rebuild=force_rebuild)
        )
        commands.extend(resource_commands)
        commands.cache = CompositeObjectCache(duilib_cache, object_cache)
        link_command = [
            compiler,
            "/nologo",
            f"/Fe:{output_path.name}",
            *[path.name for path in su_objects],
            *[str(path) for path in duilib_objects],
            *([resource_object.name] if resource_commands else []),
            "/link",
            "/SUBSYSTEM:WINDOWS",
            "user32.lib",
            "gdi32.lib",
            "gdiplus.lib",
            "comctl32.lib",
            "ole32.lib",
            "oleaut32.lib",
            "uuid.lib",
            "advapi32.lib",
            "shell32.lib",
            "shlwapi.lib",
            "winmm.lib",
            "msimg32.lib",
            "comdlg32.lib",
            "imm32.lib",
            "version.lib",
            *translated_library_dirs,
            *translated_libraries,
        ]
        if config.name in {"Debug", "RelWithDebInfo"}:
            link_command.extend([
                "/DEBUG",
                f"/PDB:{output_path.stem}.pdb",
                "/OPT:REF",
                "/OPT:NOICF",
                "/INCREMENTAL:NO",
            ])
        else:
            link_command.extend(["/OPT:REF", "/OPT:ICF", "/INCREMENTAL:NO"])
        commands.append(link_command)
        return commands

    def _build_msvc_commands(
        self,
        program: Program,
        project_root: Path,
        config: BuildConfiguration,
        compiler: str,
        compile_root: Path,
        compile_sources: list[Path],
        output_path: Path,
        definitions: list[str],
        environment: dict[str, str] | None = None,
        *,
        force_rebuild: bool = False,
        source_dir: Path | None = None,
        object_root: Path | None = None,
    ) -> list[list[str]]:
        """构造普通控制台/窗口项目的 MSVC 直接编译命令。"""
        include_dirs, library_dirs, libraries, _module_definitions = self._module_build_flags(program, project_root)
        translated_definitions = [f"/D{item[2:]}" if item.startswith("-D") else item for item in definitions]
        translated_includes = [f"/I{item[2:]}" for item in include_dirs if item.startswith("-I")]
        translated_library_dirs = [f"/LIBPATH:{item[2:]}" for item in library_dirs if item.startswith("-L")]
        translated_libraries = [
            f"{item[2:]}.lib" if item.startswith("-l") else item
            for item in libraries
        ]
        sources = [self._compile_source_argument(path, compile_root) for path in compile_sources]
        target_kind = project_metadata.target_kind(program.metadata)
        compile_flags, link_flags = self._msvc_configuration_flags(config, output_path)
        if config.name in {"Debug", "RelWithDebInfo"}:
            source_dir = source_dir or project_root.joinpath(config.output_dir).resolve()
            compile_flags.extend([
                "/experimental:deterministic",
                f"/pathmap:{compile_root.resolve()}={source_dir}",
            ])
        if target_kind == "static":
            objects = [f"su_obj_{index}.obj" for index, _source in enumerate(sources)]
            commands = []
            for source, object_name in zip(sources, objects, strict=True):
                commands.append([
                    compiler, "/nologo", "/std:c++20", "/EHsc", "/utf-8", "/c",
                    *compile_flags, *translated_definitions,
                    "/I.", *translated_includes, source, f"/Fo{object_name}",
                ])
            # Windows 创建子进程时不会用子进程的 PATH 查找程序，直接选用同一架构的归档器。
            librarian = Path(compiler).with_name("lib.exe")
            commands.append([str(librarian), "/nologo", f"/OUT:{output_path.name}", *objects])
            return commands
        # Debug 的 /Zi 会让逐文件编译共享 vc140.pdb；改为 /Z7 把调试信息
        # 写进对象文件，最后链接时统一生成目标 PDB。
        per_file_flags = ["/Z7" if item == "/Zi" else item for item in compile_flags]
        compile_base = [
            compiler, "/nologo", "/std:c++20", "/EHsc", "/utf-8", "/MT",
            *per_file_flags, *translated_definitions,
            "/I.", *translated_includes,
        ]
        if target_kind in {"shared", "module"}:
            # 与 cl /LD 保持一致的 DLL 编译宏；链接阶段再传 /DLL。
            compile_base.append("/D_WINDLL")
        if len(sources) > 1:
            object_paths = [compile_root / f"su_obj_{index}.obj" for index, _source in enumerate(sources)]
            compile_commands = [
                [*compile_base, "/c", source, f"/Fo{object_path.name}"]
                for source, object_path in zip(sources, object_paths, strict=True)
            ]
            if object_root is None:
                _source_dir, object_root = config.resolve_directories(project_root)
            cache_dir = (
                object_root / "objects" / "msvc"
                / config.platform_directory() / config.name / f"{target_kind}_{output_path.stem}"
            )
            cache = MsvcObjectBuildCache(
                cache_dir,
                compile_root,
                dict(zip(compile_sources, compile_sources, strict=True)),
                compiler=compiler,
                environment=environment or {},
                include_dirs=[
                    compile_root,
                    *[Path(item[2:]) for item in translated_includes if item.startswith("/I")],
                ],
                header_files=[],
            )
            commands = BuildCommands(cache.plan(compile_commands, compile_sources, rebuild=force_rebuild))
            commands.cache = cache
            link_command = [
                compiler, "/nologo", f"/Fe:{output_path.name}",
                *[path.name for path in object_paths], "/link",
            ]
            if target_kind in {"shared", "module"}:
                link_command.extend([
                    "/DLL", f"/IMPLIB:{output_path.with_suffix('.lib').name}",
                ])
            if target_kind == "executable" and project_metadata.subsystem(program.metadata) == "windows":
                link_command.extend(["/SUBSYSTEM:WINDOWS", "user32.lib"])
            elif target_kind == "executable":
                link_command.append("/SUBSYSTEM:CONSOLE")
            link_command.extend([*translated_library_dirs, *translated_libraries, *link_flags])
            commands.append(link_command)
            return commands
        command = [
            compiler, "/nologo", "/std:c++20", "/EHsc", "/utf-8", "/MT",
            *compile_flags, *translated_definitions,
            "/I.", *translated_includes, *sources, f"/Fe:{output_path.name}", "/link",
        ]
        if target_kind in {"shared", "module"}:
            command.insert(5, "/LD")
            # cl /LD 默认会把导入库写到当前目录；显式指定与 DLL 同名，
            # 发布阶段据此把 .lib 一起复制到 build/lib。
            command.append(f"/IMPLIB:{output_path.with_suffix('.lib').name}")
        if target_kind == "executable" and project_metadata.subsystem(program.metadata) == "windows":
            command.extend(["/SUBSYSTEM:WINDOWS", "user32.lib"])
        elif target_kind == "executable":
            command.append("/SUBSYSTEM:CONSOLE")
        command.extend([*translated_library_dirs, *translated_libraries, *link_flags])
        return [command]

    @staticmethod
    def _msvc_configuration_flags(
        config: BuildConfiguration,
        output_path: Path,
    ) -> tuple[list[str], list[str]]:
        """返回普通 MSVC 目标的编译和链接配置参数。"""
        if config.name == "Debug":
            return ["/Zi", "/Od", "/FS"], [
                "/DEBUG", f"/PDB:{output_path.stem}.pdb", "/OPT:REF", "/OPT:NOICF", "/INCREMENTAL:NO",
            ]
        if config.name == "RelWithDebInfo":
            return ["/Zi", "/O2", "/DNDEBUG", "/FS"], [
                "/DEBUG", f"/PDB:{output_path.stem}.pdb", "/OPT:REF", "/OPT:NOICF", "/INCREMENTAL:NO",
            ]
        return ["/O1" if config.name == "MinSizeRel" else "/O2", "/DNDEBUG"], [
            "/OPT:REF", "/OPT:ICF", "/INCREMENTAL:NO",
        ]

    @staticmethod
    def _compile_source_argument(source: Path, compile_root: Path) -> str:
        """返回编译工作区内的相对源码路径，并兼容调用方传入相对路径。"""
        if not source.is_absolute():
            return source.as_posix()
        try:
            return source.relative_to(compile_root).as_posix()
        except ValueError:
            return source.name

    def _run_compile(self, config: BuildConfiguration, root: Path, build_dir: Path, compile_root: Path,
                     commands: list[list[str]], generated: list[Path], output_path: Path,
                     compile_output: Path, sources: list[Path],
                     runtime_files: list[tuple[Path, str]] | None = None,
                     toolchain_runtime_files: list[tuple[Path, str]] | None = None,
                     environment: dict[str, str] | None = None,
                     object_cache: ObjectBuildCache | None = None,
                     cancellation: CancellationToken | None = None,
                     publish_output: bool = True) -> BuildResult:
        """顺序执行编译命令并处理超时、启动失败与产物发布。"""
        environment = environment or tool_environment(root, process_environment(config.environment))
        if not commands:
            shutil.rmtree(compile_root, ignore_errors=True)
            return BuildResult(
                False, False, [], "没有可执行的编译命令。", generated, [],
                output_path=output_path, source_files=sources,
            )
        token = cancellation or CancellationToken()
        active_command = commands[0]
        outputs: list[str] = []
        try:
            completed = None
            for command in commands:
                token.check()
                active_command = command
                completed = self.executor.run(
                    command, cwd=compile_root, env=environment,
                    timeout=config.process_timeout, cancellation=token,
                )
                command_output = (completed.stdout or "").strip()
                if command_output:
                    outputs.append(command_output)
                token.check()
                if completed.returncode != 0:
                    break
                if object_cache is not None:
                    object_cache.record_success(command)
            assert completed is not None
            token.seal()
        except BuildCancelled:
            shutil.rmtree(compile_root, ignore_errors=True)
            return BuildResult(
                False, False, active_command, "\n".join((*outputs, "构建已取消。")),
                generated, commands, output_path=output_path, source_files=sources, cancelled=True,
            )
        except subprocess.TimeoutExpired as error:
            shutil.rmtree(compile_root, ignore_errors=True)
            partial = decode_process_output(error.output)
            message = "\n".join(part for part in (*outputs, partial, f"直接编译超过 {config.process_timeout} 秒。") if part)
            return BuildResult(False, False, active_command, message, generated, commands, output_path=output_path, source_files=sources)
        except OSError as error:
            shutil.rmtree(compile_root, ignore_errors=True)
            return BuildResult(False, False, active_command, f"无法启动 C++ 编译器：{error}", generated, commands, output_path=output_path, source_files=sources)
        build_output = "\n".join(outputs)
        success = completed.returncode == 0
        if success and not compile_output.is_file():
            success = False
            missing_message = f"编译器返回成功，但未生成预期产物：{compile_output.name}"
            build_output = "\n".join(item for item in (build_output, missing_message) if item)
        elif success:
            platform_error = self._binary_platform_error(compile_output, config.platform)
            if platform_error:
                success = False
                build_output = "\n".join(item for item in (build_output, platform_error) if item)
        publish_files: list[tuple[Path, Path]] = []
        if success and publish_output:
            try:
                selected_toolchain_runtime = self._select_toolchain_runtime_files(
                    compile_output,
                    toolchain_runtime_files or [],
                    root,
                    environment,
                )
                if runtime_files is not None:
                    existing_targets = {target.casefold() for _source, target in runtime_files}
                    for item in selected_toolchain_runtime:
                        if item[1].casefold() not in existing_targets:
                            runtime_files.append(item)
                            existing_targets.add(item[1].casefold())
                publish_files = [
                    (compile_output, output_path),
                    *((source, output_path.parent / target_name) for source, target_name in (runtime_files or [])),
                ]
                # MSVC 的 Debug 构建会在 ASCII 临时目录生成 PDB。PDB 必须和
                # 可执行文件一起发布，否则临时目录清理后 CDB 无法读取调试符号。
                debug_symbols = compile_output.with_suffix(".pdb")
                if debug_symbols.is_file():
                    publish_files.append((debug_symbols, output_path.with_suffix(".pdb")))
                import_library = compile_output.with_suffix(".lib")
                if import_library != compile_output and import_library.is_file():
                    # 模块/动态库的导入库必须先于宿主项目发布，否则引用方链接失败。
                    publish_files.append((import_library, output_path.with_suffix(".lib")))
                self.publish_build_outputs(publish_files)
            except (OSError, ValueError) as error:
                success = False
                publish_message = f"无法发布构建产物或模块运行时文件：{error}"
                build_output = "\n".join(item for item in (build_output, publish_message) if item)
            else:
                legacy_bin = build_dir / "bin"
                if legacy_bin.is_dir():
                    try:
                        legacy_bin.rmdir()
                    except OSError:
                        pass
                self._remove_stale_toolchain_runtime_files(
                    build_dir,
                    runtime_files or [],
                    toolchain_runtime_files or [],
                )
        shutil.rmtree(compile_root, ignore_errors=True)
        return BuildResult(
            success, False, active_command, build_output, generated, commands,
            output_path=output_path, source_files=sources,
            published_files=tuple(target for _, target in publish_files) if success else (),
        )

    @staticmethod
    def _publish_compile_output(compile_output: Path, output_path: Path) -> None:
        """通过同目录临时文件原子发布产物，失败时不留下半成品。"""
        BuildManager.publish_build_outputs([(compile_output, output_path)])

    @staticmethod
    def publish_build_outputs(files: list[tuple[Path, Path]]) -> None:
        """事务式发布构建产物和运行时资源，任一失败时恢复整组旧文件。"""
        normalized_targets: set[str] = set()
        for _source, target in files:
            key = str(target.resolve()).casefold()
            if key in normalized_targets:
                raise ValueError(f"发布目标重复：{target.name}")
            normalized_targets.add(key)

        staged: list[tuple[Path, Path]] = []
        committed: list[tuple[Path, Path | None, bool]] = []
        try:
            for source, target in files:
                target.parent.mkdir(parents=True, exist_ok=True)
                temporary = target.with_name(f".{target.name}.{uuid4().hex}.tmp")
                staged.append((temporary, target))
                shutil.copy2(source, temporary)
            for temporary, target in staged:
                backup: Path | None = None
                if target.exists():
                    backup = target.with_name(f".{target.name}.{uuid4().hex}.bak")
                    target.replace(backup)
                committed.append((target, backup, False))
                temporary.replace(target)
                committed[-1] = (target, backup, True)
        except OSError:
            for target, backup, published in reversed(committed):
                try:
                    if published:
                        target.unlink(missing_ok=True)
                    if backup is not None and backup.exists():
                        backup.replace(target)
                except OSError:
                    continue
            for temporary, _target in staged:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    continue
            raise
        for _target, backup, _published in committed:
            if backup is not None:
                try:
                    backup.unlink(missing_ok=True)
                except OSError:
                    pass

    def _publish_module_package(
        self,
        program: Program,
        project_root: Path,
        output_path: Path,
        generated: list[Path],
        config: BuildConfiguration,
        compiler: str,
        *,
        source_dir: Path | None = None,
        result: BuildResult | None = None,
    ) -> Path:
        """把模块目标打包成可直接引用的 ``.sulib`` 目录。

        模块不只产出 DLL：宿主项目需要公开头文件和导入库才能编译链接。
        这里把生成头文件收进 ``include/``，把 DLL、导入库和清单放在同一目录，
        使清单中的相对路径在复制或移动后仍然有效。
        """
        output_path = output_path.resolve()
        package_dir = output_path.parent
        package_dir.mkdir(parents=True, exist_ok=True)
        if source_dir is None:
            source_dir, _build_dir = config.resolve_directories(project_root)
        include_dir = package_dir / "include"
        headers: list[str] = []
        copied_headers: set[Path] = set()
        for path in generated:
            if path.suffix.casefold() not in {".hpp", ".h", ".hh", ".hxx"} or not path.is_file():
                continue
            try:
                relative = path.resolve().relative_to(source_dir.resolve())
            except ValueError:
                relative = Path(path.name)
            target = include_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if target not in copied_headers:
                shutil.copy2(path, target)
                copied_headers.add(target)
            manifest_relative = target.relative_to(package_dir).as_posix()
            if manifest_relative not in headers:
                headers.append(manifest_relative)
        if not headers:
            raise ValueError("模块没有生成公开头文件，无法供其他项目引用。")

        import_library = output_path.with_suffix(".lib")
        if import_library.is_file():
            libraries = [import_library.name]
        elif os.name != "nt":
            # ELF 共享对象没有独立导入库，直接把 .so 作为链接输入。
            libraries = [output_path.name]
        else:
            raise ValueError(f"模块未生成导入库：{import_library}")

        module_id = self.generator.target_name(program)
        arch = {"Win32": "x86", "x64": "x64", "ARM64": "arm64"}.get(
            config.platform, config.platform.casefold(),
        )
        system = "windows" if os.name == "nt" else "linux"
        files = [*headers, *libraries, output_path.name]
        manifest = {
            "id": module_id,
            "name": program.name,
            "version": "1.0.0",
            "manifest_version": 1,
            "api_version": "1.0.0",
            "kind": "module",
            "abi": "c",
            "systems": [f"{system}-{arch}"],
            "include_dirs": ["include"],
            "library_dirs": ["."],
            "libraries": libraries,
            "runtime_files": [output_path.name],
            "headers": headers,
            "files": sorted(dict.fromkeys(files), key=str.casefold),
            "documentation": program.description,
            "author": str(program.metadata.get(KEY_AUTHOR, "") or ""),
        }
        manifest_path = package_dir / f"{module_id}.sulib"
        atomic_write_text(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        if result is not None:
            result.published_files += (manifest_path, *sorted(copied_headers))
        return manifest_path

    @staticmethod
    def _module_runtime_files(program: Program, project_root: Path) -> tuple[list[tuple[Path, str]], str]:
        """解析启用模块的运行时文件，并拒绝缺失、目录或目标重名。"""
        result: list[tuple[Path, str]] = []
        targets: set[str] = set()
        for reference in program.module_references:
            if not reference.enabled:
                continue
            base = Path(reference.path) if reference.path else project_root
            if not base.is_absolute():
                base = project_root / base
            if base.is_file() or (not base.exists() and base.suffix):
                base = base.parent
            for value in reference.runtime_files:
                runtime = Path(value)
                source = runtime if runtime.is_absolute() else base / runtime
                try:
                    source = source.resolve()
                except OSError as error:
                    return [], f"无法解析模块运行时文件：{value}（{error}）"
                if not source.is_file():
                    return [], f"模块运行时文件不存在或不是文件：{source}"
                target_name = source.name
                key = target_name.casefold()
                if key in targets:
                    return [], f"模块运行时文件目标名称重复：{target_name}"
                targets.add(key)
                result.append((source, target_name))
        return result, ""

    @staticmethod
    def _publish_runtime_files(files: list[tuple[Path, str]], output_dir: Path) -> None:
        """兼容独立发布调用，底层复用整组事务发布。"""
        BuildManager.publish_build_outputs([
            (source, output_dir / target_name)
            for source, target_name in files
        ])

    @staticmethod
    def _module_source_files(program: Program, project_root: Path) -> tuple[list[Path], str]:
        """解析已启用支持库源码，并在编译前报告缺失或非法类型。"""
        result: list[Path] = []
        seen: set[str] = set()
        for reference in program.module_references:
            if not reference.enabled:
                continue
            base = Path(reference.path) if reference.path else project_root
            if not base.is_absolute():
                base = project_root / base
            if base.is_file() or (not base.exists() and base.suffix):
                base = base.parent
            for value in reference.sources:
                source = Path(value)
                source = source if source.is_absolute() else base / source
                try:
                    source = source.resolve()
                except OSError as error:
                    return [], f"无法解析模块源码文件：{value}（{error}）"
                if source.suffix.casefold() not in {".c", ".cc", ".cpp", ".cxx"}:
                    return [], f"模块源码文件类型不受支持：{source}"
                if not source.is_file():
                    return [], f"模块源码文件不存在或不是文件：{source}"
                normalized = str(source).casefold()
                if normalized not in seen:
                    seen.add(normalized)
                    result.append(source)
        return result, ""

    @staticmethod
    def _module_build_flags(program: Program, project_root: Path) -> tuple[list[str], list[str], list[str], list[str]]:
        """把启用的模块引用解析为直接编译参数。"""
        include_flags: list[str] = []
        library_flags: list[str] = []
        libraries: list[str] = []
        definitions: list[str] = []
        seen: set[tuple[str, str]] = set()

        def resolve(value: str, base: Path) -> Path:
            path = Path(value)
            return (base / path).resolve() if not path.is_absolute() else path.resolve()

        for reference in program.module_references:
            if not reference.enabled:
                continue
            if reference.kind == "package" and reference.path:
                validate_package_name(reference.path)
            base = resolve(reference.path, project_root) if reference.path else project_root
            if base.is_file() or (not base.exists() and base.suffix):
                base = base.parent
            if reference.path and (
                reference.headers
                or reference.kind in {
                    "static_library", "dynamic_library", "module_library", "package",
                }
            ):
                if base.is_dir():
                    key = ("I", str(base))
                    if key not in seen:
                        include_flags.append(f"-I{base}")
                        seen.add(key)
                elif base.is_file() and base.suffix.casefold() in {".a", ".lib", ".dll", ".so", ".dylib"}:
                    library_flags.append(str(base))
            for value in reference.include_dirs:
                path = resolve(value, base)
                key = ("I", str(path))
                if key not in seen:
                    include_flags.append(f"-I{path}")
                    seen.add(key)
            for value in reference.library_dirs:
                path = resolve(value, base)
                key = ("L", str(path))
                if key not in seen:
                    library_flags.append(f"-L{path}")
                    seen.add(key)
            for value in reference.libraries:
                token = str(value).strip()
                if token and token not in libraries:
                    library_path = resolve(token, base)
                    if is_library_path(token):
                        libraries.append(str(library_path if not Path(token).is_absolute() else Path(token)))
                    else:
                        libraries.append(f"-l{validate_library_name(token)}")
            for value in reference.compile_definitions:
                token = str(value).strip()
                if token:
                    definitions.append(f"-D{normalize_compile_definition(token)}")
        return include_flags, library_flags, libraries, definitions
