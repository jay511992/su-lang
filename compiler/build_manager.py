from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import subprocess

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
        generated = project.write_to(source_dir)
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
        suffix = ".exe" if os.name == "nt" or config.cmake_generator.startswith("Visual Studio") else ""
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
        # Keep the user-facing command token stable (usually ``cmake``) while
        # resolving the actual executable only when executing the plan. This
        # preserves readable dry-runs and keeps project files portable.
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
              dry_run: bool = True, operation: str = "build") -> BuildResult:
        config = resolve_toolchain_configuration(configuration or BuildConfiguration(), project_root)
        root = Path(project_root).resolve()
        plan = self.plan(root, config, operation)
        generated = self.generate(program, root, config)[1] if operation != "clean" else []
        if dry_run:
            return BuildResult(True, True, plan.commands[-1], "dry-run 未执行 CMake 配置、编译或清理。", generated, plan.commands)
        cmake = resolve_executable(config.cmake_path, root, plan.environment)
        if not cmake:
            return BuildResult(False, False, plan.commands[-1], "找不到 cmake，请检查构建环境。", generated, plan.commands)
        if operation == "clean" and not (plan.build_dir / "CMakeCache.txt").is_file():
            return BuildResult(False, False, plan.commands[-1], "构建目录尚未配置，无需清理。", generated, plan.commands)
        connector_result = self.connector.execute(
            ConnectorRequest(root, config, operation, dry_run=False, cmake_executable=cmake, validated=True,
                             runner=subprocess.run), plan.commands
        )
        output = connector_result.output
        if connector_result.diagnostics:
            output += "\n" + "\n".join(item.message for item in connector_result.diagnostics)
        return BuildResult(connector_result.success, False, plan.commands[-1], output, generated, plan.commands)
