from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import subprocess
import shutil

from compiler.cpp_generator import CppGenerator, CppProject
from compiler.connector import CompilerConnector, ConnectorRequest
from compiler.environment import process_environment, resolve_executable, tool_environment, resolve_toolchain_configuration
from model.ast import Program
from model.build_configuration import BuildConfiguration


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


class BuildManager:
    def __init__(self, generator: CppGenerator | None = None, connector: CompilerConnector | None = None):
        self.generator = generator or CppGenerator()
        self.connector = connector or CompilerConnector()

    def generate(self, program: Program, project_root: str | Path, configuration: BuildConfiguration | None = None) -> tuple[CppProject, list[Path]]:
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        source_dir, _build_dir = config.resolve_directories(root)
        for code_file in program.code_files:
            source = (root / code_file.relative_path).resolve()
            if source.is_relative_to(source_dir):
                raise ValueError("生成目录不能包含项目源码")
        project = self.generator.generate(program, root, source_dir)
        generated = project.write_to(source_dir, include_cmake=False)
        return project, generated

    def executable_path(self, program: Program, project_root: str | Path,
                        configuration: BuildConfiguration | None = None) -> Path | None:
        """Return the generated executable's stable path without creating files.

        Libraries have no automatic launch target. Explicit launch settings
        are resolved separately by :meth:`launch_executable`.
        """
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        if program.metadata.get("target_kind", "executable") != "executable":
            return None
        _source_dir, build_dir = config.resolve_directories(project_root)
        suffix = ".exe" if os.name == "nt" else ""
        target_name = self.generator._target_name(program)
        return build_dir / "bin" / f"{target_name}{suffix}"

    def launch_executable(self, program: Program, project_root: str | Path,
                          configuration: BuildConfiguration | None = None) -> str:
        """Resolve the requested launch target, or this project's exact output.

        Existing projects can retain the older CMake output layout. Never
        search arbitrary executable files: CMake's compiler probes and other
        projects' binaries are not launch targets.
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
        candidates = (expected, build_dir / config.name / expected.name, build_dir / expected.name)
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
        runtime_dir = (build_dir / "bin").as_posix()
        # Retain this legacy plan API for integrations; normal builds use the
        # direct compiler path below and do not invoke CMake.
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
              dry_run: bool = False, operation: str = "build") -> BuildResult:
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        if operation == "clean":
            _source_dir, build_dir = config.resolve_directories(root)
            if build_dir.exists():
                shutil.rmtree(build_dir)
            if config.name != "Debug":
                bitness = "32" if config.platform.casefold() == "win32" else "64"
                cache_dir = root / config.IDE_DIRECTORY / "build" / bitness / config.name
                if cache_dir.exists():
                    shutil.rmtree(cache_dir)
            return BuildResult(True, dry_run, [], "已清理直接编译输出目录。", [], [])
        project, generated = self.generate(program, root, config)
        source_dir, build_dir = config.resolve_directories(root)
        compiler = resolve_executable(config.compiler or "c++", root, tool_environment(root, process_environment(config.environment)))
        target_kind = str(program.metadata.get("target_kind", "executable"))
        target_name = self.generator._target_name(program)
        suffix = ".exe" if os.name == "nt" and target_kind == "executable" else ""
        if target_kind == "static":
            output = build_dir / "lib" / f"lib{target_name}.a"
        elif target_kind in {"shared", "module"}:
            output = build_dir / "lib" / (f"{target_name}.dll" if os.name == "nt" else f"lib{target_name}.so")
        else:
            output = build_dir / "bin" / f"{target_name}{suffix}"
        sources = [path for path in generated if path.suffix.lower() in {".cpp", ".cc", ".cxx"}]
        # MinGW's linker can fail when the final output path contains non-ASCII
        # characters. Compile in an ASCII temporary workspace and publish the
        # result to the configured Debug/Release directory only after success.
        # Release compilation uses a hidden project-local cache; only the
        # final target is published to build/<bitness>.
        if config.name == "Debug":
            compile_root = build_dir / ".compile"
        else:
            bitness = "32" if config.platform.casefold() == "win32" else "64"
            compile_root = root / config.IDE_DIRECTORY / "build" / bitness / config.name / ".compile"
        if compile_root.exists():
            shutil.rmtree(compile_root, ignore_errors=True)
        compile_root.mkdir(parents=True, exist_ok=True)
        compile_sources: list[Path] = []
        for source in sources:
            target = compile_root / source.name
            shutil.copy2(source, target)
            compile_sources.append(target)
        compile_output = compile_root / output.name
        commands: list[list[str]] = []
        if compiler:
            output.parent.mkdir(parents=True, exist_ok=True)
            if target_kind == "static":
                compile_output = compile_root / output.with_suffix(".o").name
                commands.append([compiler, "-std=c++20", "-c", *[path.name for path in compile_sources], "-o", compile_output.name])
            else:
                command = [compiler, "-std=c++20", *[path.name for path in compile_sources], "-o", compile_output.name]
                if target_kind in {"shared", "module"}:
                    command.insert(1, "-shared")
                commands.append(command)
        else:
            commands.append([config.compiler or "c++"])
        if not compiler:
            return BuildResult(False, False, commands[-1], "找不到 C++ 编译器，请配置 compiler。", generated, commands)
        environment = tool_environment(root, process_environment(config.environment))
        try:
            completed = subprocess.run(commands[0], cwd=compile_root, env=environment, capture_output=True,
                                       text=True, encoding="utf-8", errors="replace", timeout=config.process_timeout)
        except subprocess.TimeoutExpired:
            shutil.rmtree(compile_root, ignore_errors=True)
            return BuildResult(False, False, commands[0], f"直接编译超过 {config.process_timeout} 秒。", generated, commands)
        except OSError as error:
            shutil.rmtree(compile_root, ignore_errors=True)
            return BuildResult(False, False, commands[0], f"无法启动 C++ 编译器：{error}", generated, commands)
        connector_result = type("Result", (), {"success": completed.returncode == 0,
            "output": (completed.stdout + "\n" + completed.stderr).strip(), "diagnostics": []})()
        output = connector_result.output
        if completed.returncode == 0 and compile_output.exists():
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(compile_output, output)
        shutil.rmtree(compile_root, ignore_errors=True)
        if connector_result.diagnostics:
            output += "\n" + "\n".join(item.message for item in connector_result.diagnostics)
        return BuildResult(connector_result.success, False, commands[-1], output, generated, commands)
