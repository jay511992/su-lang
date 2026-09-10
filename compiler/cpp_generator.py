from __future__ import annotations

from dataclasses import dataclass, field
import os
import hashlib
from pathlib import Path
import re
from typing import Iterable

from model.ast import Assembly, CodeFile, CppEmbed, DataType, Program, Statement, Subroutine, TypeDefinition, Variable
from model.data_types import type_label
from storage.source_serializer import SourceSerializer


@dataclass(slots=True)
class GeneratedCppFile:
    relative_path: str
    content: str
    source_id: str = ""
    source_path: str = ""


@dataclass(slots=True)
class CppProject:
    name: str
    files: list[GeneratedCppFile] = field(default_factory=list)
    cmake: str = ""
    diagnostics: list[str] = field(default_factory=list)

    def write_to(self, output_dir: str | Path, include_cmake: bool = True) -> list[Path]:
        root = Path(output_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for generated in self.files:
            target = (root / generated.relative_path).resolve()
            if root not in target.parents and target != root:
                raise ValueError(f"生成文件路径超出输出目录：{generated.relative_path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(generated.content, encoding="utf-8")
            written.append(target)
        if include_cmake:
            cmake_path = root / "CMakeLists.txt"
            cmake_path.write_text(self.cmake, encoding="utf-8")
            written.append(cmake_path)
        return written


class CppGenerator:
    """Generate a readable, intentionally conservative C++ project from the E AST."""

    TYPE_MAP = {
        "无返回值": "void",
        "字节型": "std::uint8_t",
        "短整数型": "std::int16_t",
        "整数型": "int",
        "长整数型": "long long",
        "小数型": "double",
        "双精度小数型": "long double",
        "文本型": "std::string",
        "逻辑型": "bool",
        "日期时间型": "std::chrono::system_clock::time_point",
        "字节集": "std::vector<std::uint8_t>",
        "子程序指针": "std::function<void()>",
        "通用型": "std::any",
    }

    def __init__(self) -> None:
        self._custom_type_map: dict[str, str] = {}
        self._assembly_names: dict[str, str] = {}
        self._symbol_names: dict[str, str] = {}
        self._assembly_symbol_maps: dict[str, dict[str, str]] = {}
        self._subroutine_symbol_maps: dict[str, dict[str, str]] = {}
        self._qualified_subroutine_symbols: dict[str, str] = {}
        self._current_expression_symbols: dict[str, str] = {}
        self._shared_header_name = ""
        self._current_source_file_id = ""
        self._current_source_lines: dict[str, tuple[int, int]] = {}
        self._target_kind = "executable"
        self._subsystem = "console"
        self._api_macro = ""
        self._building_macro = ""

    def generate(
        self,
        program: Program,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
    ) -> CppProject:
        program.ensure_code_files()
        self._target_kind = str(program.metadata.get("target_kind", "executable"))
        self._subsystem = str(program.metadata.get("subsystem", "console"))
        if self._target_kind not in {"executable", "static", "shared", "module"}:
            raise ValueError(f"不支持的 C++ 目标类型：{self._target_kind}")
        self._api_macro = f"{self._target_name(program).upper()}_API"
        self._building_macro = f"{self._target_name(program).upper()}_BUILDING"
        self._assembly_names = {
            assembly.id: self._identifier(assembly.id, "assembly")
            for assembly in program.assemblies
        }
        self._symbol_names = {
            node.id: self._identifier(node.id, "symbol")
            for assembly in program.assemblies
            for node in [*assembly.global_variables, *assembly.type_definitions, *assembly.subroutines]
        }
        self._symbol_names.update({
            parameter.id: self._identifier(parameter.id, "param")
            for assembly in program.assemblies
            for subroutine in assembly.subroutines
            for parameter in subroutine.parameters
        })
        self._symbol_names.update({
            variable.id: self._identifier(variable.id, "local")
            for assembly in program.assemblies
            for subroutine in assembly.subroutines
            for variable in subroutine.variables
        })
        self._assembly_symbol_maps = {
            assembly.id: {
                variable.name: self._symbol(variable)
                for variable in assembly.global_variables
            }
            for assembly in program.assemblies
        }
        self._subroutine_symbol_maps = {
            assembly.id: {
                subroutine.name: self._symbol(subroutine)
                for subroutine in assembly.subroutines
            }
            for assembly in program.assemblies
        }
        self._qualified_subroutine_symbols = {
            f"{assembly.name}.{subroutine.name}": f"{self._assembly_symbol(assembly)}::{self._symbol(subroutine)}"
            for assembly in program.assemblies
            for subroutine in assembly.subroutines
        }
        self._custom_type_map = self._build_custom_type_map(program)
        root = Path(project_root).resolve() if project_root else None
        output_root = Path(generated_root).resolve() if generated_root else None
        self._shared_header_name = (
            "eide_generated_types.hpp"
            if self._target_kind != "executable" or len(program.assemblies) > 1
            or any(assembly.type_definitions for assembly in program.assemblies)
            else ""
        )
        files: list[GeneratedCppFile] = []
        diagnostics: list[str] = []
        if self._shared_header_name:
            files.append(GeneratedCppFile(self._shared_header_name, self._render_shared_header(program)))
        for code_file in program.code_files:
            assemblies = [assembly for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
            if not assemblies:
                diagnostics.append(f"代码文件没有对应程序集：{code_file.name}")
                continue
            relative = self._safe_generated_path(code_file)
            self._current_source_file_id = code_file.id
            self._current_source_lines = SourceSerializer().statement_line_ranges(program, code_file.id)
            files.append(GeneratedCppFile(
                relative,
                self._render_code_file(program, code_file, assemblies, root, output_root),
                code_file.id,
                code_file.relative_path,
            ))
        has_embedded_main = self._has_embedded_main(program, root)
        startup = self._find_startup(program)
        if self._target_kind == "executable" and startup is None and not has_embedded_main:
            diagnostics.append("项目没有名为“启动”的子程序，也没有嵌入 C++ main() 入口")
        elif self._target_kind == "executable" and startup is not None and not has_embedded_main and files:
            assembly, subroutine = startup
            target_file = next((item for item in files if item.source_id in self._code_file_ids_for_assembly(program, assembly.id)), None)
            target_file = target_file or files[0]
            target_file.content = target_file.content.rstrip() + "\n\n" + self._render_main(assembly, subroutine)
        cmake = self._render_cmake(program, files, root, output_root)
        return CppProject(program.name, files, cmake, diagnostics)

    @staticmethod
    def _safe_generated_path(code_file: CodeFile) -> str:
        """Return a debugger-safe generated path while preserving ASCII paths.

        MinGW GDB bundled with the IDE can abort while reading breakpoints for
        DWARF entries whose source filename contains non-ASCII characters. The
        generated source remains mapped to its AST ``source_id``; only the
        physical output filename is normalized. Existing ASCII project paths
        remain byte-for-byte compatible.
        """
        original = Path(code_file.relative_path)
        parts = list(original.parts)
        safe_parts: list[str] = []
        for part in parts[:-1]:
            if re.fullmatch(r"[A-Za-z0-9_-]+", part):
                safe_parts.append(part)
            else:
                digest = hashlib.sha1(part.encode("utf-8", "surrogatepass")).hexdigest()[:10]
                safe_parts.append(f"dir_{digest}")
        filename = parts[-1] if parts else "source"
        stem = Path(filename).stem
        suffix = ".cpp"
        if re.fullmatch(r"[A-Za-z0-9_.-]+", stem):
            safe_name = f"{stem}{suffix}"
        else:
            identifier = re.sub(r"[^A-Za-z0-9_]", "_", code_file.id)
            if not identifier or identifier != code_file.id:
                identifier += "_" + hashlib.sha1(code_file.id.encode("utf-8", "surrogatepass")).hexdigest()[:10]
            safe_name = f"file_{identifier}{suffix}"
        safe_parts.append(safe_name)
        return Path(*safe_parts).as_posix()

    def _render_code_file(
        self,
        program: Program,
        code_file: CodeFile,
        assemblies: list[Assembly],
        root: Path | None,
        output_root: Path | None,
    ) -> str:
        lines = [
            "// Generated by EIDE. Do not edit generated files directly.",
            f"// Source: {code_file.relative_path}",
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <functional>",
            "#include <iostream>",
            "#include <string>",
            "#include <vector>",
            "",
        ]
        if self._shared_header_name:
            lines.insert(8, f'#include "{self._shared_header_name}"')
        for reference in program.module_references:
            if not reference.enabled:
                continue
            for include in reference.include_dirs:
                lines.append(f'// include directory: {include}')
            for library in reference.libraries:
                lines.append(f'// library: {library}')
        for embed in code_file.cpp_embeds:
            if not embed.enabled:
                continue
            lines.append(f"// Embedded C++: {embed.name}")
            if embed.mode == "file":
                lines.append(f'#include "{self._include_path(embed.path, root, output_root)}"')
            elif embed.content:
                lines.extend(embed.content.splitlines())
            lines.append("")
        for assembly in assemblies:
            lines.extend(self._render_assembly(assembly, include_types=not bool(self._shared_header_name)))
        return "\n".join(lines).rstrip() + "\n"

    def _render_shared_header(self, program: Program) -> str:
        lines = [
            "#pragma once",
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <functional>",
            "#include <string>",
            "#include <vector>",
            "",
        ]
        if self._target_kind in {"shared", "module"}:
            lines.extend([
                "#if defined(_WIN32)",
                f"#if defined({self._building_macro})",
                f"#define {self._api_macro} __declspec(dllexport)",
                "#else",
                f"#define {self._api_macro} __declspec(dllimport)",
                "#endif",
                "#else",
                f'#define {self._api_macro} __attribute__((visibility("default")))',
                "#endif",
                "",
            ])
        for assembly in program.assemblies:
            if not assembly.type_definitions:
                continue
            namespace = self._assembly_symbol(assembly)
            lines.extend([f"namespace {namespace} {{", ""])
            for type_definition in assembly.type_definitions:
                lines.extend(self._render_type_definition(type_definition))
                lines.append("")
            lines.extend([f"}}  // namespace {namespace}", ""])
        for assembly in program.assemblies:
            if not assembly.subroutines:
                continue
            namespace = self._assembly_symbol(assembly)
            lines.extend([f"namespace {namespace} {{", ""])
            for subroutine in assembly.subroutines:
                lines.append(self._render_subroutine_declaration(subroutine))
            if assembly.subroutines:
                lines.append("")
            lines.extend([f"}}  // namespace {namespace}", ""])
        return "\n".join(lines).rstrip() + "\n"

    def _render_subroutine_declaration(self, subroutine: Subroutine) -> str:
        params = ", ".join(
            self._parameter_type(parameter) + " " + self._symbol(parameter)
            for parameter in subroutine.parameters
        )
        return f"{self._api_prefix(subroutine)}{self._data_type(subroutine.return_type)} {self._symbol(subroutine)}({params});"

    def _render_assembly(self, assembly: Assembly, include_types: bool = True) -> list[str]:
        namespace = self._assembly_symbol(assembly)
        lines = [f"namespace {namespace} {{", ""]
        if include_types:
            for type_definition in assembly.type_definitions:
                lines.extend(self._render_type_definition(type_definition))
                lines.append("")
        for variable in assembly.global_variables:
            storage = "static " if variable.is_static else ""
            lines.append(f"{storage}{self._variable_type(variable)} {self._symbol(variable)};")
        if assembly.global_variables:
            lines.append("")
        for subroutine in assembly.subroutines:
            lines.extend(self._render_subroutine(assembly, subroutine))
            lines.append("")
        lines.extend([f"}}  // namespace {namespace}", ""])
        return lines

    def _render_type_definition(self, type_definition: TypeDefinition) -> list[str]:
        kind = "class" if type_definition.kind.casefold() == "class" else "struct"
        lines = [f"{kind} {self._symbol(type_definition)} {{"]
        if kind == "class":
            lines.append("public:")
        for member in type_definition.members:
            storage = "static " if member.is_static else ""
            lines.append(f"    {storage}{self._variable_type(member)} {self._symbol(member)};")
        lines.append("};")
        return lines

    def _render_subroutine(self, assembly: Assembly, subroutine: Subroutine) -> list[str]:
        self._current_expression_symbols = {
            **self._assembly_symbol_maps.get(assembly.id, {}),
            **self._subroutine_symbol_maps.get(assembly.id, {}),
            **{
                parameter.name: self._symbol(parameter)
                for parameter in subroutine.parameters
            },
            **{
                variable.name: self._symbol(variable)
                for variable in subroutine.variables
            },
        }
        params = ", ".join(self._parameter_type(parameter) + " " + self._symbol(parameter) for parameter in subroutine.parameters)
        name = self._symbol(subroutine)
        lines = [f"{self._api_prefix(subroutine)}{self._data_type(subroutine.return_type)} {name}({params}) {{"]
        for variable in subroutine.variables:
            storage = "static " if variable.is_static else ""
            lines.append(f"    {storage}{self._variable_type(variable)} {self._symbol(variable)};")
        if subroutine.variables and subroutine.statements:
            lines.append("")
        for statement in subroutine.statements:
            source_line = (statement.source_position.line if statement.source_position else
                           self._current_source_lines[statement.id][0])
            lines.append(f"    // EIDE_SOURCE {self._current_source_file_id} {source_line} {statement.id}")
            rendered = self._render_statement(statement)
            lines.extend(f"    {line}" for line in rendered.splitlines() or [""])
        if not subroutine.statements and self._data_type(subroutine.return_type) != "void":
            lines.append(f"    return {self._default_value(subroutine.return_type)};")
        lines.append("}")
        self._current_expression_symbols = {}
        return lines

    def _render_statement(self, statement: Statement) -> str:
        if statement.kind == "cpp_embed":
            embed_data = statement.metadata.get("cpp_embed")
            if not isinstance(embed_data, dict):
                return "// Invalid embedded C++ statement"
            embed = CppEmbed.from_dict(embed_data)
            if not embed.enabled:
                return ""
            return embed.content
        return self._statement(statement.text)

    def _render_main(self, assembly: Assembly, subroutine: Subroutine) -> str:
        namespace = self._assembly_symbol(assembly)
        name = self._symbol(subroutine)
        arguments = ", ".join(self._default_value(parameter.type) for parameter in subroutine.parameters)
        if self._subsystem == "windows":
            return "\n".join([
                "#include <windows.h>",
                "int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR, int) {",
                f"    {namespace}::{name}({arguments});",
                "    return 0;",
                "}",
            ])
        return "\n".join(["int main() {", f"    {namespace}::{name}({arguments});", "    return 0;", "}"])

    def _render_cmake(
        self,
        program: Program,
        files: Iterable[GeneratedCppFile],
        project_root: Path | None = None,
        generated_root: Path | None = None,
    ) -> str:
        source_files = "\n    ".join(
            file.relative_path.replace("\\", "/")
            for file in files
            if Path(file.relative_path).suffix.casefold() in {".c", ".cc", ".cpp", ".cxx"}
        )
        target_line = "add_executable(${PROJECT_NAME}"
        if self._target_kind in {"static", "shared", "module"}:
            library_kind = {"static": "STATIC", "shared": "SHARED", "module": "MODULE"}[self._target_kind]
            target_line = f"add_library(${{PROJECT_NAME}} {library_kind}"
        elif self._subsystem == "windows":
            target_line = "add_executable(${PROJECT_NAME} WIN32"
        lines = [
            "cmake_minimum_required(VERSION 3.20)",
            f"project({self._target_name(program)} LANGUAGES CXX)",
            "set(CMAKE_CXX_STANDARD 20)",
            "set(CMAKE_CXX_STANDARD_REQUIRED ON)",
            "if(MSVC)",
            "    add_compile_options(/utf-8)",
            "endif()",
            "",
            target_line,
            f"    {source_files}" if source_files else "",
            ")",
            'target_include_directories(${PROJECT_NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")',
        ]
        if self._target_kind in {"shared", "module"}:
            lines.append(f"target_compile_definitions(${{PROJECT_NAME}} PRIVATE {self._building_macro})")
        if self._subsystem == "windows":
            lines.extend([
                "if(NOT WIN32)",
                '    message(FATAL_ERROR "This project requires a Windows target toolchain")',
                "endif()",
                "target_link_libraries(${PROJECT_NAME} PRIVATE user32)",
            ])
        if project_root and generated_root:
            relative_project_root = Path(os.path.relpath(project_root, generated_root)).as_posix()
            include_root = "${CMAKE_CURRENT_SOURCE_DIR}"
            if relative_project_root != ".":
                include_root += f"/{relative_project_root}"
            lines.append(
                f'target_include_directories(${{PROJECT_NAME}} PRIVATE "{include_root}")'
            )
        for reference in program.module_references:
            if not reference.enabled:
                continue
            if reference.kind == "project" and reference.path:
                lines.append(f'add_subdirectory("{reference.path}")')
            elif reference.kind == "package" and reference.path:
                lines.append(f"find_package({self._ascii_token(reference.path)} CONFIG REQUIRED)")
            elif reference.kind == "include_directory" and reference.path:
                lines.append(f'target_include_directories(${{PROJECT_NAME}} PRIVATE "{reference.path}")')
            elif reference.kind == "source_directory" and reference.path:
                lines.append(f'file(GLOB_RECURSE EIDE_{self._ascii_token(reference.id)}_SOURCES CONFIGURE_DEPENDS "{reference.path}/*.cpp")')
                lines.append(f'target_sources(${{PROJECT_NAME}} PRIVATE ${{EIDE_{self._ascii_token(reference.id)}_SOURCES}})')
            elif reference.kind in {"static_library", "dynamic_library"} and reference.path:
                lines.append(f'target_link_libraries(${{PROJECT_NAME}} PRIVATE "{reference.path}")')
            for include_dir in reference.include_dirs:
                lines.append(f'target_include_directories(${{PROJECT_NAME}} PRIVATE "{include_dir}")')
            for library_dir in reference.library_dirs:
                lines.append(f'link_directories("{library_dir}")')
            for definition in reference.compile_definitions:
                lines.append(f'target_compile_definitions(${{PROJECT_NAME}} PRIVATE {definition})')
            if reference.libraries:
                libraries = " ".join(reference.libraries)
                lines.append(f"target_link_libraries(${{PROJECT_NAME}} PRIVATE {libraries})")
        return "\n".join(lines).rstrip() + "\n"

    def _data_type(self, data_type: DataType) -> str:
        label = type_label(data_type)
        if label in self.TYPE_MAP:
            return self.TYPE_MAP[label]
        if label in self._custom_type_map:
            return self._custom_type_map[label]
        if data_type.is_custom and data_type.qualified_name:
            return self._custom_type_map.get(data_type.qualified_name, f"EideType_{self._ascii_token(data_type.qualified_name)}")
        return data_type.qualified_name or f"EideType_{self._ascii_token(data_type.name)}"

    def _api_prefix(self, subroutine: Subroutine) -> str:
        if not subroutine.is_public or self._target_kind not in {"shared", "module"}:
            return ""
        linkage = 'extern "C" ' if self._target_kind == "module" else ""
        return f"{linkage}{self._api_macro} "

    def _variable_type(self, variable: Variable) -> str:
        base = self._data_type(variable.type)
        return f"std::vector<{base}>" if variable.is_array else base

    def _parameter_type(self, parameter) -> str:
        base = self._data_type(parameter.type)
        if parameter.is_array:
            base = f"std::vector<{base}>"
        return f"{base}&" if parameter.is_by_ref else base

    def _default_value(self, data_type: DataType) -> str:
        value_type = self._data_type(data_type)
        return {
            "int": "0",
            "long long": "0",
            "double": "0.0",
            "long double": "0.0L",
            "bool": "false",
            "std::string": '{}',
            "std::any": "{}",
            "std::uint8_t": "0",
            "std::int16_t": "0",
        }.get(value_type, "{}")

    def _statement(self, text: str) -> str:
        stripped = text.strip()
        if not stripped:
            return ""
        if stripped.startswith("返回"):
            value = self._unwrap_parentheses(stripped[len("返回"):].strip())
            return "return;" if not value else f"return {self._expression(value)};"
        if stripped.startswith("//") or stripped.startswith("#"):
            return stripped
        for prefix, function in (("打印输出", "std::cout"), ("打印", "std::cout"), ("调试输出", "std::cout")):
            if stripped.startswith(prefix):
                value = self._unwrap_parentheses(stripped[len(prefix):].strip())
                return f"{function} << {self._expression(value)} << std::endl;"
        if stripped.startswith("信息框"):
            value = self._unwrap_parentheses(stripped[len("信息框"):].strip())
            expression = self._expression(value)
            if expression.startswith('"') and expression.endswith('"'):
                expression = 'L' + expression
            return f'MessageBoxW(nullptr, {expression}, L"SuLang", MB_OK);'
        if "＝" in stripped or "=" in stripped:
            value = stripped.replace("＝", "=")
            return f"{self._expression(value)};"
        return f"// E: {text}"

    def _expression(self, value: str) -> str:
        # SuLang string literals may use Chinese quotation marks. Normalize
        # only the delimiters so user text such as the welcome message keeps
        # its full-width punctuation and Markdown emphasis unchanged.
        stripped = value.strip()
        if len(stripped) >= 2 and stripped.startswith("“") and stripped.endswith("”"):
            return '"' + stripped[1:-1].replace('"', '\\"') + '"'
        converted = (
            value.replace("＝", "=")
            .replace("×", "*")
            .replace("（", "(")
            .replace("）", ")")
            .replace(chr(0x201c), '"')
            .replace(chr(0x201d), '"')
            .replace(chr(0x2018), "'")
            .replace(chr(0x2019), "'")
        )
        return self._replace_expression_symbols(converted)

    def _replace_expression_symbols(self, value: str) -> str:
        replacements = {
            **self._qualified_subroutine_symbols,
            **self._current_expression_symbols,
        }
        if not replacements:
            return value
        parts: list[str] = []
        buffer: list[str] = []
        quote: str | None = None
        escaped = False

        def flush() -> None:
            if not buffer:
                return
            segment = "".join(buffer)
            for name in sorted(replacements, key=len, reverse=True):
                segment = re.sub(
                    rf"(?<![\w]){re.escape(name)}(?![\w])",
                    replacements[name],
                    segment,
                    flags=re.UNICODE,
                )
            parts.append(segment)
            buffer.clear()

        for character in value:
            if quote is not None:
                parts.append(character)
                if escaped:
                    escaped = False
                elif character == "\\" and quote in {'"', "'"}:
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'"}:
                flush()
                parts.append(character)
                quote = character
                continue
            buffer.append(character)
        flush()
        return "".join(parts)

    @staticmethod
    def _unwrap_parentheses(value: str) -> str:
        value = value.strip()
        pairs = {"(": ")", "（": "）"}
        while len(value) >= 2 and value[0] in pairs and value[-1] == pairs[value[0]]:
            depth = 0
            enclosed = True
            opening = value[0]
            closing = pairs[opening]
            for index, character in enumerate(value):
                if character == opening:
                    depth += 1
                elif character == closing:
                    depth -= 1
                    if depth == 0 and index != len(value) - 1:
                        enclosed = False
                        break
            if not enclosed or depth != 0:
                break
            value = value[1:-1].strip()
        return value

    def _build_custom_type_map(self, program: Program) -> dict[str, str]:
        result: dict[str, str] = {}
        for assembly in program.assemblies:
            namespace = self._assembly_symbol(assembly)
            for definition in assembly.type_definitions:
                name = self._symbol(definition)
                result[f"{assembly.name}.{definition.name}"] = f"{namespace}::{name}"
                result.setdefault(definition.name, f"{namespace}::{name}")
        return result

    @staticmethod
    def _find_startup(program: Program) -> tuple[Assembly, Subroutine] | None:
        for assembly in program.assemblies:
            for subroutine in assembly.subroutines:
                if subroutine.name == "启动":
                    return assembly, subroutine
        return None

    @staticmethod
    def _has_embedded_main(program: Program, project_root: Path | None = None) -> bool:
        return any(
            embed.enabled and re.search(r"\b(?:main|wmain|WinMain|wWinMain)\s*\(", CppGenerator._embed_content(embed, project_root))
            for code_file in program.code_files
            for embed in code_file.cpp_embeds
        )

    @staticmethod
    def _embed_content(embed: CppEmbed, project_root: Path | None) -> str:
        if embed.mode == "inline":
            return embed.content
        if not project_root or not embed.path.strip():
            return ""
        candidate = Path(embed.path)
        if not candidate.is_absolute():
            candidate = project_root / candidate
        try:
            return candidate.resolve().read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return ""

    def _target_name(self, program: Program) -> str:
        suffix = re.sub(r"[^0-9A-Za-z_]", "_", program.id)
        return f"EideProject_{suffix or 'program'}"

    @staticmethod
    def _code_file_ids_for_assembly(program: Program, assembly_id: str) -> set[str]:
        return {
            code_file.id
            for code_file in program.code_files
            if assembly_id in code_file.assembly_ids
        }

    def _assembly_symbol(self, assembly: Assembly) -> str:
        return self._assembly_names.get(assembly.id, self._identifier(assembly.id, "assembly"))

    def _symbol(self, node) -> str:
        return self._symbol_names.get(node.id, self._identifier(node.id, "symbol"))

    @staticmethod
    def _ascii_token(value: str) -> str:
        token = re.sub(r"[^0-9A-Za-z_]", "_", value.strip())
        return token or "value"

    @staticmethod
    def _include_path(value: str, project_root: Path | None, generated_root: Path | None) -> str:
        path = Path(value)
        if not path.is_absolute():
            return path.as_posix()
        if project_root is not None:
            try:
                return path.resolve().relative_to(project_root.resolve()).as_posix()
            except ValueError:
                pass
        return path.as_posix()

    @staticmethod
    def _identifier(value: str, fallback: str) -> str:
        cleaned = re.sub(r"[^0-9A-Za-z_]", "_", value.strip())
        if not cleaned or cleaned[0].isdigit():
            cleaned = f"{fallback}_{cleaned}"
        return cleaned
