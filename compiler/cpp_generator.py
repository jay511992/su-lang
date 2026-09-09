from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Iterable

from model.ast import Assembly, CodeFile, CppEmbed, DataType, ModuleReference, Program, Statement, Subroutine, TypeDefinition, Variable
from model.data_types import type_label


@dataclass(slots=True)
class GeneratedCppFile:
    relative_path: str
    content: str
    source_id: str = ""


@dataclass(slots=True)
class CppProject:
    name: str
    files: list[GeneratedCppFile] = field(default_factory=list)
    cmake: str = ""
    diagnostics: list[str] = field(default_factory=list)

    def write_to(self, output_dir: str | Path) -> list[Path]:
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

    def generate(self, program: Program, project_root: str | Path | None = None) -> CppProject:
        program.ensure_code_files()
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
        files: list[GeneratedCppFile] = []
        diagnostics: list[str] = []
        for code_file in program.code_files:
            assemblies = [assembly for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
            if not assemblies:
                diagnostics.append(f"代码文件没有对应程序集：{code_file.name}")
                continue
            relative = Path(code_file.relative_path).with_suffix(".cpp").as_posix()
            files.append(GeneratedCppFile(relative, self._render_code_file(program, code_file, assemblies, root), code_file.id))
        has_embedded_main = self._has_embedded_main(program, root)
        startup = self._find_startup(program)
        if startup is None and not has_embedded_main:
            diagnostics.append("项目没有名为“启动”的子程序，也没有嵌入 C++ main() 入口")
        elif startup is not None and not has_embedded_main and files:
            assembly, subroutine = startup
            target_file = next((item for item in files if item.source_id in self._code_file_ids_for_assembly(program, assembly.id)), None)
            target_file = target_file or files[0]
            target_file.content = target_file.content.rstrip() + "\n\n" + self._render_main(assembly, subroutine)
        cmake = self._render_cmake(program, files)
        return CppProject(program.name, files, cmake, diagnostics)

    def _render_code_file(self, program: Program, code_file: CodeFile, assemblies: list[Assembly], root: Path | None) -> str:
        lines = [
            "// Generated by EIDE. Do not edit generated files directly.",
            f"// Source: {code_file.relative_path}",
            "#include <any>",
            "#include <chrono>",
            "#include <cstdint>",
            "#include <functional>",
            "#include <string>",
            "#include <vector>",
            "",
        ]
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
                lines.append(f'#include "{self._include_path(embed.path, root)}"')
            elif embed.content:
                lines.extend(embed.content.splitlines())
            lines.append("")
        for assembly in assemblies:
            lines.extend(self._render_assembly(assembly))
        return "\n".join(lines).rstrip() + "\n"

    def _render_assembly(self, assembly: Assembly) -> list[str]:
        namespace = self._assembly_symbol(assembly)
        lines = [f"namespace {namespace} {{", ""]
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
        lines = [f"{self._data_type(subroutine.return_type)} {name}({params}) {{"]
        for variable in subroutine.variables:
            storage = "static " if variable.is_static else ""
            lines.append(f"    {storage}{self._variable_type(variable)} {self._symbol(variable)};")
        if subroutine.variables and subroutine.statements:
            lines.append("")
        for statement in subroutine.statements:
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
        return "\n".join([
            "int main() {",
            f"    {namespace}::{name}();",
            "    return 0;",
            "}",
        ])

    def _render_cmake(self, program: Program, files: Iterable[GeneratedCppFile]) -> str:
        source_files = "\n    ".join(file.relative_path.replace("\\", "/") for file in files)
        lines = [
            "cmake_minimum_required(VERSION 3.20)",
            f"project({self._target_name(program)} LANGUAGES CXX)",
            "set(CMAKE_CXX_STANDARD 20)",
            "set(CMAKE_CXX_STANDARD_REQUIRED ON)",
            "if(MSVC)",
            "    add_compile_options(/utf-8)",
            "endif()",
            "",
            "add_executable(${PROJECT_NAME}",
            f"    {source_files}" if source_files else "",
            ")",
        ]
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
        if "＝" in stripped or "=" in stripped:
            value = stripped.replace("＝", "=")
            return f"{self._expression(value)};"
        return f"// E: {text}"

    def _expression(self, value: str) -> str:
        converted = value.replace("＝", "=").replace("×", "*").replace("（", "(").replace("）", ")")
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
                buffer.append(character)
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
            if character == chr(0x201c):
                flush()
                parts.append(character)
                quote = chr(0x201d)
                continue
            if character == chr(0x2018):
                flush()
                parts.append(character)
                quote = chr(0x2019)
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
            embed.enabled and re.search(r"\bmain\s*\(", CppGenerator._embed_content(embed, project_root))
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
    def _include_path(value: str, project_root: Path | None) -> str:
        path = Path(value)
        if path.is_absolute() or project_root is None:
            return value
        try:
            return path.as_posix()
        except (OSError, ValueError):
            return value

    @staticmethod
    def _identifier(value: str, fallback: str) -> str:
        cleaned = re.sub(r"[^0-9A-Za-z_]", "_", value.strip())
        if not cleaned or cleaned[0].isdigit():
            cleaned = f"{fallback}_{cleaned}"
        return cleaned
