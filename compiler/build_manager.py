from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import subprocess

from compiler.cpp_generator import CppGenerator, CppProject
from compiler.connector import CompilerConnector, ConnectorRequest
from compiler.environment import process_environment, resolve_executable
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
        config = configuration or BuildConfiguration()
        root = Path(project_root).resolve()
        source_dir, _build_dir = config.resolve_directories(root)
        for code_file in program.code_files:
            source = (root / code_file.relative_path).resolve()
            if source.is_relative_to(source_dir):
                raise ValueError("生成目录不能包含项目源码")
        project = self.generator.generate(program, root, source_dir)
        generated = project.write_to(source_dir)
        return project, generated

    def plan(self, project_root: str | Path, configuration: BuildConfiguration | None = None, operation: str = "build") -> BuildPlan:
        config = configuration or BuildConfiguration()
        if operation not in {"build", "rebuild", "clean"}:
            raise ValueError(f"不支持的构建操作：{operation}")
        source_dir, build_dir = config.resolve_directories(project_root)
        environment = process_environment(config.environment)
        configure = [config.cmake_path, "-S", str(source_dir), "-B", str(build_dir), "-G", config.cmake_generator]
        if config.cmake_generator.startswith("Visual Studio"):
            configure.extend(["-A", config.platform])
        else:
            configure.append(f"-DCMAKE_BUILD_TYPE={config.name}")
            if config.compiler:
                compiler = resolve_executable(config.compiler, project_root, environment) or config.compiler
                configure.append(f"-DCMAKE_CXX_COMPILER={compiler}")
        build = [config.cmake_path, "--build", str(build_dir), "--config", config.name]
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
        config = configuration or BuildConfiguration()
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
