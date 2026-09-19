from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from compiler.cpp_generator import CppGenerator, CppProject
from compiler.mfc_generator import MfcProjectGenerator
from model.ast import Program
from model.validator import ModelValidator
from storage.source_serializer import SourceSerializer


@dataclass(frozen=True, slots=True)
class ConversionDiagnostic:
    level: str
    code: str
    message: str
    source_id: str = ""


@dataclass(slots=True)
class ConversionResult:
    success: bool
    program: Program | None = None
    project: CppProject | None = None
    diagnostics: list[ConversionDiagnostic] = field(default_factory=list)

    def write_to(self, output_dir: str | Path) -> list[Path]:
        if not self.success or self.project is None:
            raise ValueError("转换未成功，不能写入输出目录")
        return self.project.write_to(output_dir)


class SourceConverter:
    """Stable conversion boundary: text -> AST -> validated C++ project."""

    def __init__(self, serializer: SourceSerializer | None = None, generator: CppGenerator | None = None):
        self.serializer = serializer or SourceSerializer()
        self.generator = generator or CppGenerator()

    def parse(self, source: str) -> ConversionResult:
        if not isinstance(source, str):
            return ConversionResult(False, diagnostics=[ConversionDiagnostic(
                "error", "invalid_source", "源码必须是字符串")])
        try:
            program = self.serializer.deserialize(source)
        except (ValueError, TypeError, UnicodeError) as error:
            return ConversionResult(False, diagnostics=[ConversionDiagnostic("error", "parse_failed", str(error))])
        return self.convert(program)

    def convert_code_file(
        self,
        source: str,
        file_name: str | None = None,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
    ) -> ConversionResult:
        """转换单个易源码文件，仅返回内存中的当前文件 C++ 结果。"""
        if not isinstance(source, str):
            return ConversionResult(False, diagnostics=[ConversionDiagnostic(
                "error", "invalid_source", "源码必须是字符串")])
        try:
            deserialize_code_file = getattr(self.serializer, "deserialize_code_file", None)
            if file_name and callable(deserialize_code_file):
                program = deserialize_code_file(source, file_name)
            else:
                program = self.serializer.deserialize(source)
        except (ValueError, TypeError, UnicodeError) as error:
            return ConversionResult(False, diagnostics=[ConversionDiagnostic("error", "parse_failed", str(error))])
        issues = ModelValidator().validate(program, project_root)
        diagnostics = [ConversionDiagnostic(item.level, item.code, item.message, item.node_id) for item in issues]
        if any(item.level == "error" for item in diagnostics):
            return ConversionResult(False, program, diagnostics=diagnostics)
        program.ensure_code_files()
        code_file = program.code_files[0] if program.code_files else None
        if code_file is None:
            diagnostics.append(ConversionDiagnostic("error", "missing_code_file", "源码没有可转换的代码文件"))
            return ConversionResult(False, program, diagnostics=diagnostics)
        try:
            generated = self.generator.generate_code_file(
                program,
                code_file.id,
                project_root,
                generated_root,
            )
        except (ValueError, TypeError, OSError) as error:
            diagnostics.append(ConversionDiagnostic("error", "generation_failed", str(error)))
            return ConversionResult(False, program, diagnostics=diagnostics)
        return ConversionResult(
            True,
            program,
            CppProject(program.name, [generated]),
            diagnostics,
        )

    def convert(self, program: Program, project_root: str | Path | None = None, generated_root: str | Path | None = None) -> ConversionResult:
        if not isinstance(program, Program):
            return ConversionResult(False, diagnostics=[ConversionDiagnostic(
                "error", "invalid_program", "转换输入必须是 Program 模型")])
        issues = ModelValidator().validate(program, project_root)
        diagnostics = [ConversionDiagnostic(item.level, item.code, item.message, item.node_id) for item in issues]
        if any(item.level == "error" for item in diagnostics):
            return ConversionResult(False, program, diagnostics=diagnostics)
        try:
            if program.metadata.get("ui_framework") == "mfc":
                project = MfcProjectGenerator(self.generator).generate(program, project_root, generated_root)
            else:
                project = self.generator.generate(program, project_root, generated_root)
        except (ValueError, TypeError, OSError) as error:
            diagnostics.append(ConversionDiagnostic("error", "generation_failed", str(error)))
            return ConversionResult(False, program, diagnostics=diagnostics)
        diagnostics.extend(ConversionDiagnostic("warning", "generator", item) for item in project.diagnostics)
        return ConversionResult(True, program, project, diagnostics)
