from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import uuid4

from compiler.cpp_generator import CppGenerator, CppProject
from compiler.environment import (
    detect_msvc_environment,
    process_environment,
    resolve_executable,
    resolve_toolchain_configuration,
    tool_environment,
)
from compiler.mfc_generator import MfcProjectGenerator
from compiler.object_cache import ObjectBuildCache, dependencies_unchanged
from compiler.process_executor import BuildCancelled, CancellationToken, ProcessExecutor
from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.declarations import named_declarations
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
    validate_package_name,
)
from modules.call_validation import validate_function_calls
from modules.compatibility import compatibility_issues, detect_toolchain
from modules.reference_sync import refresh_references_from_paths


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


class BuildManager:
    # 直接编译参数发生变化时递增，防止更新 IDE 后复用旧参数生成的产物。
    DIRECT_BUILD_RECIPE_VERSION = 4

    def __init__(self, generator: CppGenerator | None = None, executor: ProcessExecutor | None = None):
        self.generator = generator or CppGenerator()
        self.executor = executor or ProcessExecutor()

    def generate(self, program: Program, project_root: str | Path, configuration: BuildConfiguration | None = None,
                 *, debug_output: bool = False) -> tuple[CppProject, list[Path]]:
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        source_dir, _build_dir = config.resolve_directories(root)
        for code_file in program.code_files:
            source = (root / code_file.relative_path).resolve()
            if source.is_relative_to(source_dir):
                raise ValueError("生成目录不能包含项目源码")
        # 编译和调试共用项目配置中的符号策略；代码页单文件预览始终保留可读名称。
        symbol_mode = "hashed" if config.hash_build_symbols else "readable"
        self.generator.debug_output = debug_output
        try:
            if program.metadata.get("ui_framework") == "mfc":
                project = MfcProjectGenerator(self.generator).generate(
                    program, root, source_dir, symbol_mode=symbol_mode,
                )
            else:
                project = self.generator.generate(program, root, source_dir, symbol_mode=symbol_mode)
        finally:
            self.generator.debug_output = False
        generated = project.write_to(source_dir, include_cmake=False)
        return project, generated

    def executable_path(self, program: Program, project_root: str | Path,
                        configuration: BuildConfiguration | None = None) -> Path | None:
        """在不创建文件的情况下返回生成后可执行程序的稳定路径。

        库目标没有自动启动入口；显式启动设置由 :meth:`launch_executable`
        单独解析。
        """
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        if program.metadata.get("target_kind", "executable") != "executable":
            return None
        _source_dir, build_dir = config.resolve_directories(project_root)
        suffix = ".exe" if os.name == "nt" else ""
        target_name = self.generator._target_name(program)
        # 可执行目标直接发布到 build/<位数>（或对应的 Debug 缓存目录），
        # 输出目录保持扁平，避免启动目标产生歧义。
        return build_dir / f"{target_name}{suffix}"

    def launch_executable(self, program: Program, project_root: str | Path,
                          configuration: BuildConfiguration | None = None) -> str:
        """解析显式启动目标，或返回当前项目的精确构建产物。

        旧项目可以保留原 CMake 输出布局，但不能搜索任意可执行文件；CMake
        探测程序和其他项目产物都不是当前项目的启动目标。
        """
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        config.validate()
        environment = tool_environment(project_root, process_environment(config.environment))
        if config.executable:
            return resolve_executable(config.executable, project_root, environment)
        expected = self.executable_path(program, project_root, config)
        if expected is None:
            return ""
        _source_dir, build_dir = config.resolve_directories(project_root)
        candidates = (expected, build_dir / config.name / expected.name)
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved.is_relative_to(build_dir) and resolved.is_file():
                return str(resolved)
        return ""

    def plan(self, project_root: str | Path, configuration: BuildConfiguration | None = None, operation: str = "build") -> BuildPlan:
        requested = configuration or BuildConfiguration()
        config = resolve_toolchain_configuration(requested, project_root)
        if operation not in {"build", "rebuild", "clean"}:
            raise ValueError(f"不支持的构建操作：{operation}")
        source_dir, build_dir = config.resolve_directories(project_root)
        environment = tool_environment(project_root, process_environment(config.environment))
        runtime_dir = build_dir.as_posix()
        # 为集成方保留旧版计划接口；普通构建走下方直接编译路径，不调用 CMake。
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
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        if operation not in {"build", "rebuild", "clean", "debug", "check"}:
            raise ValueError(f"不支持的构建操作：{operation}")
        if dry_run:
            if token.requested:
                return BuildResult(False, True, output="构建已取消。", cancelled=True)
            plan = self.plan(root, config, "build" if operation == "check" else operation)
            try:
                token.seal()
            except BuildCancelled:
                return BuildResult(False, True, output="构建已取消。", cancelled=True)
            return BuildResult(True, True, plan.commands[-1] if plan.commands else [],
                               "预演模式：未写入、删除或编译任何文件。", [], plan.commands,
                               output_path=plan.build_dir, source_files=[])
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
        if build_dir.exists():
            shutil.rmtree(build_dir)
        if config.name != "Debug":
            bitness = "32" if config.platform.casefold() == "win32" else "64"
            cache_dir = root / config.IDE_DIRECTORY / "build" / bitness / config.name
            if cache_dir.exists():
                shutil.rmtree(cache_dir)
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
        # 支持库的 include、源码和链接参数以当前 .sulib 为准。旧项目可能
        # 保存过不完整快照，构建时必须先刷新，不能要求用户删除后重新添加。
        token = cancellation or CancellationToken()
        token.check()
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
                output_path=self.executable_path(program, root, config),
                source_files=[],
            )
        call_issues = validate_function_calls(program, root)
        if call_issues:
            diagnostics = "\n".join(item.message for item in call_issues)
            return BuildResult(
                False,
                False,
                [],
                f"函数调用检查失败：\n{diagnostics}",
                [],
                [],
                output_path=self.executable_path(program, root, config),
                source_files=[],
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
                output_path=self.executable_path(program, root, config),
                source_files=[],
            )
        token.check()
        project, generated = self.generate(program, root, config, debug_output=debug_output)
        token.check()
        source_dir, resolved_build_dir = config.resolve_directories(root)
        build_dir = build_dir_override or resolved_build_dir
        if project.diagnostics:
            # 派生流程 AST 报告语法损坏或不支持的命令时不能发布二进制；否则把
            # 流程命令退化成注释会得到行为不同却显示成功的误导性构建结果。
            diagnostics = "\n".join(str(item) for item in project.diagnostics)
            return BuildResult(False, False, [], f"生成诊断：\n{diagnostics}", generated, [], output_path=self.executable_path(program, root, config), source_files=[])
        runtime_files, runtime_error = self._module_runtime_files(program, root)
        module_sources, source_error = self._module_source_files(program, root)
        dependency_error = runtime_error or source_error
        if dependency_error:
            return BuildResult(
                False, False, [], dependency_error, generated, [],
                output_path=self.executable_path(program, root, config), source_files=[],
            )
        environment = tool_environment(root, process_environment(config.environment))
        if program.metadata.get("ui_framework") == "mfc":
            msvc = detect_msvc_environment(root, config)
            compiler = msvc["compiler"]
            environment = msvc["environment"]
        else:
            msvc = None
            compiler = resolve_executable(config.compiler or "c++", root, environment)
        if msvc is not None and (msvc["error"] or not self._is_msvc_compiler(compiler)):
            return BuildResult(
                False,
                False,
                [],
                msvc["error"] or "MFC 项目必须使用安装了 C++ MFC 组件的 cl.exe。",
                generated,
                [],
                output_path=self.executable_path(program, root, config),
                source_files=[],
            )
        target_kind = str(program.metadata.get("target_kind", "executable"))
        target_name = self.generator._target_name(program)
        output_path = self._output_path(target_kind, target_name, build_dir)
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
        if publish_output and not force_rebuild and self._can_reuse_build(
            build_dir,
            output_path,
            runtime_files,
            fingerprint,
        ):
            token.seal()
            return BuildResult(
                True,
                False,
                [],
                "[增量] 构建输入未变化，复用现有产物。",
                generated,
                [],
                output_path=output_path,
                source_files=sources,
                generated_project=project,
            )
        compile_root, compile_sources = self._prepare_compile_workspace(
            program, config, root, build_dir, generated, sources,
        )
        try:
            compile_output = compile_root / output_path.name
            commands = self._build_commands(
                program, root, config, source_dir, compiler, target_kind, compile_root,
                compile_sources, compile_output, definitions, environment,
            )
            if not compiler:
                shutil.rmtree(compile_root, ignore_errors=True)
                return BuildResult(False, False, commands[-1], "找不到 C++ 编译器，请配置 compiler。", generated, commands, output_path=output_path, source_files=sources)
            object_cache = None
            if publish_output and msvc is None and target_kind != "static" and len(compile_sources) > 1 and len(commands) == 1:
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
            if result.success and publish_output:
                self._write_build_state(build_dir, fingerprint, object_cache)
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
        payload = {
            "build_recipe_version": cls.DIRECT_BUILD_RECIPE_VERSION,
            "debug_output": debug_output,
            "program": program.id,
            "metadata": program.metadata,
            "module_references": [reference.to_dict() for reference in program.module_references],
            "configuration": config.to_dict(),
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
        if state.get("dependencies_complete") is False:
            return False
        if state.get("dependencies") and not dependencies_unchanged(state["dependencies"]):
            return False
        return all((output_path.parent / target_name).is_file() for _source, target_name in runtime_files)

    @classmethod
    def _write_build_state(cls, build_dir: Path, fingerprint: str, object_cache: ObjectBuildCache | None = None) -> None:
        """写入小型构建状态文件，失败不影响已经成功的产物。"""
        try:
            build_dir.mkdir(parents=True, exist_ok=True)
            cls._build_state_path(build_dir).write_text(
                json.dumps({"fingerprint": fingerprint,
                            "dependencies_complete": object_cache is None or object_cache.recorded == object_cache.compiled,
                            "dependencies": list(object_cache.dependencies.values()) if object_cache else []},
                           ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            return

    @staticmethod
    def _module_compatibility_error(program: Program, config: BuildConfiguration) -> str:
        """构建前复核项目引用约束，防止切换配置后误用不兼容二进制库。"""
        toolchain = detect_toolchain(
            config.compiler,
            uses_mfc=program.metadata.get("ui_framework") == "mfc",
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
            return build_dir / "lib" / f"lib{target_name}.a"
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
    ) -> tuple[Path, list[Path]]:
        """准备 ASCII 编译工作区，并保留生成源码的相对路径身份。

        MinGW 的链接器在最终输出路径包含非 ASCII 字符时会失败，因此先在
        ASCII 临时工作区编译，成功后再发布到配置目录。生成源码必须保留
        相对于输出目录的路径，否则不同目录下的同名文件会失去断点身份。
        """
        if config.name == "Debug":
            compile_root = build_dir / ".compile"
        else:
            bitness = "32" if config.platform.casefold() == "win32" else "64"
            compile_root = root / config.IDE_DIRECTORY / "build" / bitness / config.name / ".compile"
        if compile_root.exists():
            shutil.rmtree(compile_root, ignore_errors=True)
        compile_root.mkdir(parents=True, exist_ok=True)
        try:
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
                if generated_file.suffix.lower() in {".hpp", ".h", ".hh", ".hxx", ".rc"}:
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
                        environment: dict[str, str] | None = None) -> list[list[str]]:
        """组装 static/shared/executable 目标的直接编译命令。"""
        if not compiler:
            return [[config.compiler or "c++"]]
        if program.metadata.get("ui_framework") == "mfc":
            return self._build_msvc_mfc_commands(
                program, project_root, config, compiler, compile_root, compile_sources, output_path, definitions,
                environment,
            )
        include_dirs, library_dirs, libraries, _module_definitions = self._module_build_flags(program, project_root)
        # 共享库/模块通过 API 宏切换 dllimport 与 dllexport。直接编译不会收到
        # CMake 的目标定义，因此编译库时显式加入 BUILDING 宏。
        if target_kind in {"shared", "module"}:
            building_macro = getattr(self.generator, "_building_macro", "")
            if building_macro and f"-D{building_macro}" not in definitions:
                definitions = [*definitions, f"-D{building_macro}"]
        commands: list[list[str]] = []
        if target_kind == "static":
            objects: list[Path] = []
            for index, source in enumerate(compile_sources):
                object_path = compile_root / f"su_obj_{index}.o"
                objects.append(object_path)
                source_argument = self._compile_source_argument(source, compile_root)
                commands.append([compiler, "-std=c++20", *definitions, "-I.", *include_dirs,
                                 "-c", source_argument, "-o", object_path.name])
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
            command = [compiler, "-std=c++20", "-finput-charset=UTF-8", "-fexec-charset=UTF-8",
                       *definitions, "-I.", *include_dirs, *source_arguments, "-o", output_path.name]
            # Debug 构建必须保留 DWARF 符号并关闭激进优化，否则 GDB 无法把
            # 源码断点稳定映射到生成语句。
            if config.name == "Debug":
                command[1:1] = ["-g", "-O0", f"-fdebug-prefix-map={compile_root.resolve()}={source_dir.resolve()}"]
            elif config.name == "RelWithDebInfo":
                command[1:1] = ["-g", "-O2", f"-fdebug-prefix-map={compile_root.resolve()}={source_dir.resolve()}"]
            elif config.name == "MinSizeRel":
                command[1:1] = ["-Os"]
            else:
                command[1:1] = ["-O2"]
            if target_kind in {"shared", "module"}:
                command.insert(1, "-shared")
            # 窗口项目的自动入口是 WinMain，直接编译时同步选择 Windows GUI 子系统。
            if target_kind == "executable" and program.metadata.get("subsystem", "console") == "windows":
                command.append("-mwindows")
                if "-luser32" not in libraries:
                    command.append("-luser32")
            command.extend([*library_dirs, *libraries])
            commands.append(command)
        return commands

    @staticmethod
    def _is_msvc_compiler(compiler: str) -> bool:
        return bool(compiler) and Path(compiler).name.casefold() == "cl.exe"

    def _build_msvc_mfc_commands(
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
    ) -> list[list[str]]:
        """构造 MFC 共享 DLL 模式的 MSVC 单步编译链接命令。"""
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
        resource_source = compile_root / "SuMfcApplication.rc"
        resource_object = compile_root / "SuMfcApplication.res"
        commands: list[list[str]] = []
        if resource_source.is_file():
            compile_environment = environment or tool_environment(project_root, process_environment(config.environment))
            rc_executable = resolve_executable("rc.exe", project_root, compile_environment) or shutil.which("rc.exe") or "rc.exe"
            commands.append([
                rc_executable,
                "/nologo",
                "/dUNICODE",
                "/d_UNICODE",
                f"/fo{resource_object.name}",
                resource_source.name,
            ])
        # 调试信息由 /Zi、/Od 和外置 PDB 提供，不依赖调试版 MFC/CRT。
        # 统一链接发布版静态运行库可避免 uafxcwd/libcmtd 将大量诊断实现
        # 写入 EXE；全部源码仍在同一条命令中使用 /MT 编译，ABI 保持一致。
        static_mfc_library = "uafxcw.lib"
        static_crt_library = "libcmt.lib"
        mfc_entry_symbol = "_wWinMain@16" if config.platform == "Win32" else "wWinMain"
        command = [
            compiler,
            "/nologo",
            "/std:c++20",
            "/EHsc",
            "/utf-8",
            "/MP",
            "/FS",
            # MFC 与 CRT 使用静态库，生成程序不依赖目标机器预装
            # mfc140u.dll、vcruntime140.dll 或调试版运行库。
            "/MT",
            "/DUNICODE",
            "/D_UNICODE",
            *translated_definitions,
            "/I.",
            *translated_includes,
            *sources,
            f"/Fe:{output_path.name}",
            "/link",
            "/SUBSYSTEM:WINDOWS",
            # 静态 MFC 的 WinMain 位于归档成员中，必须显式包含入口符号；
            # 同时让 MFC 的 operator new/delete 实现优先于 CRT 默认成员。
            f"/INCLUDE:{mfc_entry_symbol}",
            f"/NODEFAULTLIB:{static_crt_library}",
            static_mfc_library,
            static_crt_library,
            *([resource_object.name] if resource_source.is_file() else []),
            *translated_library_dirs,
            *translated_libraries,
        ]
        if config.name == "Debug":
            # PDB 中的源码路径必须指向持久化的生成目录，不能保留构建结束后
            # 会删除的 .compile 路径，否则 CDB 无法稳定设置和回映源码断点。
            command[1:1] = [
                "/Zi",
                "/Od",
                # 允许链接器移除没有被引用的支持库函数和只读数据。
                # 禁止 ICF 合并不同函数，保持源码断点和函数地址一一对应。
                "/Gy",
                "/Gw",
                "/experimental:deterministic",
                f"/pathmap:{compile_root.resolve()}={project_root.joinpath(config.output_dir).resolve()}",
            ]
            command.extend([
                "/DEBUG",
                f"/PDB:{output_path.stem}.pdb",
                "/OPT:REF",
                "/OPT:NOICF",
                "/INCREMENTAL:NO",
            ])
        else:
            command[1:1] = ["/O2"]
        commands.append(command)
        return commands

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
            partial = error.output.decode("utf-8", errors="replace") if isinstance(error.output, bytes) else error.output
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
        elif success and publish_output:
            try:
                publish_files = [
                    (compile_output, output_path),
                    *((source, output_path.parent / target_name) for source, target_name in (runtime_files or [])),
                ]
                # MSVC 的 Debug 构建会在 ASCII 临时目录生成 PDB。PDB 必须和
                # 可执行文件一起发布，否则临时目录清理后 CDB 无法读取调试符号。
                debug_symbols = compile_output.with_suffix(".pdb")
                if debug_symbols.is_file():
                    publish_files.append((debug_symbols, output_path.with_suffix(".pdb")))
                self._publish_build_outputs(publish_files)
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
        shutil.rmtree(compile_root, ignore_errors=True)
        return BuildResult(success, False, active_command, build_output, generated, commands, output_path=output_path, source_files=sources)

    @staticmethod
    def _publish_compile_output(compile_output: Path, output_path: Path) -> None:
        """通过同目录临时文件原子发布产物，失败时不留下半成品。"""
        BuildManager._publish_build_outputs([(compile_output, output_path)])

    @staticmethod
    def _publish_build_outputs(files: list[tuple[Path, Path]]) -> None:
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
        BuildManager._publish_build_outputs([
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
