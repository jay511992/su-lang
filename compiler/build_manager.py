from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shutil
import subprocess

from compiler.cpp_generator import CppGenerator, CppProject
from model.ast import Program


@dataclass(slots=True)
class BuildConfiguration:
    name: str = "Debug"
    generator: str = "cmake"
    compiler: str = ""
    platform: str = "x64"
    build_dir: str = "build"
    output_dir: str = "generated/cpp"


@dataclass(slots=True)
class BuildResult:
    success: bool
    dry_run: bool
    command: list[str] = field(default_factory=list)
    output: str = ""
    generated: list[Path] = field(default_factory=list)


class BuildManager:
    def __init__(self, generator: CppGenerator | None = None):
        self.generator = generator or CppGenerator()

    def generate(self, program: Program, project_root: str | Path, configuration: BuildConfiguration | None = None) -> tuple[CppProject, list[Path]]:
        config = configuration or BuildConfiguration()
        root = Path(project_root).resolve()
        project = self.generator.generate(program, root)
        generated = project.write_to(root / config.output_dir)
        return project, generated

    def build(
        self,
        program: Program,
        project_root: str | Path,
        configuration: BuildConfiguration | None = None,
        dry_run: bool = True,
    ) -> BuildResult:
        config = configuration or BuildConfiguration()
        root = Path(project_root).resolve()
        project, generated = self.generate(program, root, config)
        source_dir = (root / config.output_dir).resolve()
        build_dir = (root / config.build_dir).resolve()
        configure_command = ["cmake", "-S", str(source_dir), "-B", str(build_dir)]
        build_command = ["cmake", "--build", str(build_dir), "--config", config.name]
        if dry_run:
            output = "生成 C++ 工程完成；dry-run 未执行 CMake 配置或编译。"
            return BuildResult(True, True, build_command, output, generated)
        cmake = shutil.which("cmake")
        if not cmake:
            return BuildResult(False, False, build_command, "找不到 cmake，请安装 CMake 或使用 dry-run。", generated)
        configure = subprocess.run(
            [cmake, *configure_command[1:]],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        configure_output = (configure.stdout + "\n" + configure.stderr).strip()
        if configure.returncode != 0:
            return BuildResult(False, False, build_command, configure_output, generated)
        completed = subprocess.run(
            [cmake, *build_command[1:]],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        output = (configure_output + "\n" + completed.stdout + "\n" + completed.stderr).strip()
        return BuildResult(completed.returncode == 0, False, build_command, output, generated)
