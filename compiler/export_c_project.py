from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path

from compiler.cpp_generator import CppGenerator
from model.ast import Program


@dataclass(frozen=True, slots=True)
class ExportProjectOptions:
    output_dir: Path
    target_kind: str | None = None
    include_cmake: bool = True
    include_readme: bool = True
    overwrite: bool = True


@dataclass(frozen=True, slots=True)
class ExportProjectResult:
    output_dir: Path
    files: tuple[Path, ...]
    report: tuple[str, ...]


class CProjectExporter:
    TARGETS = frozenset({"executable", "static", "shared", "module"})

    def export(self, program: Program, options: ExportProjectOptions) -> ExportProjectResult:
        target_kind = options.target_kind or str(program.metadata.get("target_kind", "executable"))
        if target_kind not in self.TARGETS:
            raise ValueError(f"不支持的 C++ 项目类型：{target_kind}")
        output = options.output_dir.resolve()
        output.mkdir(parents=True, exist_ok=True)
        export_program = deepcopy(program)
        export_program.metadata["target_kind"] = target_kind
        project = CppGenerator().generate(export_program, output.parent, output)
        cmake = project.cmake
        written: list[Path] = []
        for generated in project.files:
            target = (output / generated.relative_path).resolve()
            if output not in target.parents:
                raise ValueError(f"导出路径越界：{generated.relative_path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if options.overwrite or not target.exists():
                target.write_text(generated.content, encoding="utf-8")
            written.append(target)
        if options.include_cmake:
            cmake_path = output / "CMakeLists.txt"
            cmake_path.write_text(cmake, encoding="utf-8")
            written.append(cmake_path)
        if options.include_readme:
            readme = output / "BUILDING.md"
            readme.write_text(self._readme(program.name, target_kind), encoding="utf-8")
            written.append(readme)
        report = (f"目标类型：{target_kind}", f"生成文件：{len(written)}", *project.diagnostics)
        return ExportProjectResult(output, tuple(written), tuple(report))

    @staticmethod
    def _readme(name: str, target_kind: str) -> str:
        return f"# {name} C++ 导出工程\n\n目标类型：`{target_kind}`\n\n## 构建\n\n```powershell\ncmake -S . -B build -G Ninja\ncmake --build build\n```\n\n生成文件由 SuLang 转换，请修改 `.su` 源码后重新导出。\n"
