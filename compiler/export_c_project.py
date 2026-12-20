from __future__ import annotations

import os
import tempfile
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from compiler.cpp_generator import CppGenerator
from compiler.dui_generator import DuiProjectGenerator
from model import project_metadata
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
    TARGETS = project_metadata.VALID_TARGET_KINDS

    def export(self, program: Program, options: ExportProjectOptions) -> ExportProjectResult:
        if not options.target_kind:
            issues = project_metadata.target_metadata_issues(program.metadata)
            if issues:
                raise ValueError(issues[0][1])
        target_kind = options.target_kind or project_metadata.target_kind(program.metadata)
        if target_kind not in self.TARGETS:
            raise ValueError(f"不支持的 C++ 项目类型：{target_kind}")
        output = options.output_dir.resolve()
        if output.exists() and not output.is_dir():
            raise ValueError(f"导出目录必须是文件夹：{output}")
        export_program = deepcopy(program)
        export_program.metadata[project_metadata.KEY_TARGET_KIND] = target_kind
        generator = CppGenerator()
        if project_metadata.ui_framework(export_program.metadata) == "dui":
            project = DuiProjectGenerator(generator).generate(export_program, output.parent, output)
        elif project_metadata.ui_framework(export_program.metadata) == "win32":
            from compiler.win32_generator import Win32ProjectGenerator

            project = Win32ProjectGenerator(generator).generate(export_program, output.parent, output)
            if project.diagnostics:
                raise ValueError("\n".join(project.diagnostics))
        else:
            project = generator.generate(export_program, output.parent, output)
        artifacts: list[tuple[Path, str | bytes]] = []
        for generated in project.files:
            relative = self._safe_relative_path(generated.relative_path)
            artifacts.append((relative, generated.content))
        if project_metadata.ui_framework(export_program.metadata) == "win32":
            from compiler.picture_assets import picture_resource_files

            for source, relative, _ in picture_resource_files(export_program, output.parent):
                artifacts.append((self._safe_relative_path(relative), source.read_bytes()))
        if options.include_cmake:
            artifacts.append((Path("CMakeLists.txt"), project.cmake))
        if options.include_readme:
            artifacts.append((Path("BUILDING.md"), self._readme(program.name, target_kind)))
        targets = self._validate_targets(output, artifacts)
        written, preserved = self._commit(output, artifacts, options.overwrite)
        report = (
            f"目标类型：{target_kind}",
            f"生成文件：{written}",
            f"保留文件：{preserved}",
            *project.diagnostics,
        )
        return ExportProjectResult(output, tuple(targets), tuple(report))

    @staticmethod
    def _safe_relative_path(value: object) -> Path:
        """统一检查 Windows/POSIX 路径，防止生成器写出导出目录。"""
        if not isinstance(value, str) or not value or "\0" in value:
            raise ValueError(f"导出路径越界：{value}")
        windows = PureWindowsPath(value)
        normalized = PurePosixPath(value.replace("\\", "/"))
        if (
            windows.anchor
            or normalized.is_absolute()
            or not normalized.parts
            or any(part in {"", ".", ".."} for part in normalized.parts)
        ):
            raise ValueError(f"导出路径越界：{value}")
        return Path(*normalized.parts)

    @staticmethod
    def _validate_targets(output: Path, artifacts: list[tuple[Path, str | bytes]]) -> list[Path]:
        """一次性校验全部目标，确保提交前不产生部分写入。"""
        targets: list[Path] = []
        seen: set[str] = set()
        for relative, _content in artifacts:
            target = (output / relative).resolve()
            if target == output or not target.is_relative_to(output):
                raise ValueError(f"导出路径越界：{relative}")
            key = os.path.normcase(str(target))
            if key in seen:
                raise ValueError(f"导出文件重复：{relative}")
            if (target.exists() or target.is_symlink()) and target.is_dir():
                raise ValueError(f"导出目标不能是文件夹：{target}")
            seen.add(key)
            targets.append(target)
        return targets

    def _commit(self, output: Path, artifacts: list[tuple[Path, str | bytes]], overwrite: bool) -> tuple[int, int]:
        """先完整暂存，再提交文件；提交失败时恢复导出前状态。"""
        output.parent.mkdir(parents=True, exist_ok=True)
        output_existed = output.exists()
        committed: list[tuple[Path, Path | None]] = []
        written = 0
        preserved = 0
        with tempfile.TemporaryDirectory(prefix=".sulang-export-", dir=output.parent) as temporary:
            transaction = Path(temporary)
            stage = transaction / "stage"
            backup = transaction / "backup"
            for relative, content in artifacts:
                target = output / relative
                if not overwrite and (target.exists() or target.is_symlink()):
                    preserved += 1
                    continue
                staged = stage / relative
                staged.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, bytes):
                    staged.write_bytes(content)
                else:
                    staged.write_text(content, encoding="utf-8")
            try:
                output.mkdir(parents=True, exist_ok=True)
                for relative, _content in artifacts:
                    target = output / relative
                    if not overwrite and (target.exists() or target.is_symlink()):
                        continue
                    staged = stage / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    saved: Path | None = None
                    if target.exists() or target.is_symlink():
                        saved = backup / relative
                        saved.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(target, saved)
                    committed.append((target, saved))
                    os.replace(staged, target)
                    written += 1
            except (OSError, ValueError):
                self._rollback(output, committed, output_existed)
                raise
        return written, preserved

    @staticmethod
    def _rollback(output: Path, committed: list[tuple[Path, Path | None]], output_existed: bool) -> None:
        """按相反顺序撤销已经提交的目标，并清理新建的空目录。"""
        for target, saved in reversed(committed):
            if target.exists() or target.is_symlink():
                target.unlink()
            if saved is not None and (saved.exists() or saved.is_symlink()):
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(saved, target)
            parent = target.parent
            while parent != output and parent.is_relative_to(output):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        if not output_existed:
            try:
                output.rmdir()
            except OSError:
                pass

    @staticmethod
    def _readme(name: str, target_kind: str) -> str:
        return f"# {name} C++ 导出工程\n\n目标类型：`{target_kind}`\n\n## 构建\n\n```powershell\ncmake -S . -B build -G Ninja\ncmake --build build\n```\n\n生成文件由 SuLang 转换，请修改 `.su` 源码后重新导出。\n"
