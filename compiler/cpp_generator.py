from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path
from typing import ClassVar

from model.ast import Assembly, CodeFile, CppEmbed, DataType, Program, Statement, Subroutine, TypeDefinition, Variable
from model.data_types import type_label
from model.flow_ast import (
    FlowAst,
    FlowBreak,
    FlowContinue,
    FlowCountLoop,
    FlowDoWhile,
    FlowEnd,
    FlowForLoop,
    FlowIf,
    FlowInstruction,
    FlowNode,
    FlowReturn,
    FlowSwitch,
    FlowWhile,
    build_flow_ast,
)
from modules.symbols import LibraryConstant, LibraryFunction, LibraryType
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
        targets: list[tuple[GeneratedCppFile, Path]] = []
        used_targets: set[str] = set()
        for generated in self.files:
            relative = Path(generated.relative_path)
            target = (root / relative).resolve()
            if not generated.relative_path.strip() or relative.is_absolute() or target == root or root not in target.parents:
                raise ValueError(f"生成文件路径超出输出目录：{generated.relative_path}")
            normalized = str(target).casefold()
            if normalized in used_targets:
                raise ValueError(f"生成文件路径重复：{generated.relative_path}")
            used_targets.add(normalized)
            targets.append((generated, target))
        cmake_path = (root / "CMakeLists.txt").resolve()
        if include_cmake and str(cmake_path).casefold() in used_targets:
            raise ValueError("生成文件路径与 CMakeLists.txt 重复")

        root.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for generated, target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(generated.content, encoding="utf-8")
            written.append(target)
        if include_cmake:
            cmake_path.write_text(self.cmake, encoding="utf-8")
            written.append(cmake_path)
        return written


class CppGenerator:
    """Generate a readable, intentionally conservative C++ project from the E AST."""

    TYPE_MAP: ClassVar[dict[str, str]] = {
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
        self._current_return_type: DataType | None = None
        self._flow_statement_map: dict[str, Statement] = {}
        self._flow_ast_cache: dict[str, FlowAst] = {}

    def generate(
        self,
        program: Program,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
    ) -> CppProject:
        program.ensure_code_files()
        self._flow_ast_cache = {}
        self._target_kind = str(program.metadata.get("target_kind", "executable"))
        self._subsystem = str(program.metadata.get("subsystem", "console"))
        if self._target_kind not in {"executable", "static", "shared", "module"}:
            raise ValueError(f"不支持的 C++ 目标类型：{self._target_kind}")
        self._api_macro = f"{self._target_name(program).upper()}_API"
        self._building_macro = f"{self._target_name(program).upper()}_BUILDING"
        used_symbols: set[str] = set()
        self._assembly_names = {
            assembly.id: self._short_symbol(assembly.id, used_symbols)
            for assembly in program.assemblies
        }
        top_level_nodes: Iterable[Variable | TypeDefinition | Subroutine] = chain.from_iterable(
            (*assembly.global_variables, *assembly.type_definitions, *assembly.subroutines)
            for assembly in program.assemblies
        )
        self._symbol_names = {
            node.id: self._short_symbol(node.id, used_symbols)
            for node in top_level_nodes
        }
        self._symbol_names.update({
            parameter.id: self._short_symbol(parameter.id, used_symbols)
            for assembly in program.assemblies
            for subroutine in assembly.subroutines
            for parameter in subroutine.parameters
        })
        self._symbol_names.update({
            variable.id: self._short_symbol(variable.id, used_symbols)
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
        # 支持库在 SuLang 中以中文显示名称调用，生成 C++ 时转换为头文件中的英文代码名称。
        self._library_symbol_map = self._build_library_symbol_map(program)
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
        generated_paths: set[str] = set()
        diagnostics: list[str] = []
        # Build the derived flow AST up front so malformed/unsupported flow
        # commands are reported even when the source can still be emitted.
        for assembly in program.assemblies:
            for subroutine in assembly.subroutines:
                flow = build_flow_ast(subroutine.statements)
                self._flow_ast_cache[subroutine.id] = flow
                diagnostics.extend(
                    f"流程诊断[{item.code}]：{item.message}"
                    for item in flow.diagnostics
                )
                for node in flow.walk():
                    if isinstance(node, FlowSwitch):
                        diagnostics.append(
                            f"流程诊断[unsupported_flow]：命令“{self._flow_command(node)}”"
                            "缺少可确定的分支边界，已保留为注释"
                        )
        if self._shared_header_name:
            files.append(GeneratedCppFile(self._shared_header_name, self._render_shared_header(program)))
        serializer = SourceSerializer()
        for code_file in program.code_files:
            assemblies = [assembly for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
            if not assemblies:
                diagnostics.append(f"代码文件没有对应程序集：{code_file.name}")
                continue
            relative = self._safe_generated_path(code_file)
            relative = self._deduplicate_generated_path(relative, code_file.id, generated_paths)
            self._current_source_file_id = code_file.id
            self._current_source_lines = serializer.statement_line_ranges(program, code_file.id)
            files.append(GeneratedCppFile(
                relative,
                self._render_code_file(program, code_file, assemblies, root, output_root),
                code_file.id,
                code_file.relative_path,
            ))
        has_embedded_main = self._has_embedded_main(program, root)
        startup = self._find_startup(program)
        if self._target_kind == "executable" and startup is None and not has_embedded_main:
            diagnostics.append("项目没有名为“_启动子程序”的通用入口，也没有嵌入 C++ main() 入口")
        elif self._target_kind == "executable" and startup is not None and not has_embedded_main and files:
            assembly, subroutine = startup
            target_file = next((item for item in files if item.source_id in self._code_file_ids_for_assembly(program, assembly.id)), None)
            target_file = target_file or files[0]
            target_file.content = target_file.content.rstrip() + "\n\n" + self._render_main(assembly, subroutine)
        cmake = self._render_cmake(program, files, root, output_root)
        return CppProject(program.name, files, cmake, diagnostics)

    @staticmethod
    def _deduplicate_generated_path(relative_path: str, source_id: str, used: set[str]) -> str:
        """确保不同源码扩展名或大小写不会映射到同一个 C++ 文件。"""
        key = relative_path.casefold()
        if key not in used:
            used.add(key)
            return relative_path
        path = Path(relative_path)
        digest = hashlib.sha1(source_id.encode("utf-8", "surrogatepass")).hexdigest()[:8]
        candidate = path.with_name(f"{path.stem}_{digest}{path.suffix}").as_posix()
        offset = 1
        while candidate.casefold() in used:
            candidate = path.with_name(f"{path.stem}_{digest}_{offset}{path.suffix}").as_posix()
            offset += 1
        used.add(candidate.casefold())
        return candidate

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
            safe_name = f"su_{hashlib.sha1(code_file.id.encode('utf-8', 'surrogatepass')).hexdigest()[:6]}{suffix}"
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
            "#include <cmath>",
            "#include <cstdint>",
            "#include <cstdlib>",
            "#include <functional>",
            "#include <iostream>",
            "#include <limits>",
            "#if defined(_WIN32)",
            "#include <windows.h>",
            "#endif",
            "#include <string>",
            "#include <vector>",
            "",
        ]
        # MessageBox 使用系统语言显示按钮。通过线程级 CBT 钩子把标准按钮替换为
        # SuLang 中文文案，避免用户看到英文按钮，同时不需要额外资源文件。
        lines.extend([
            "#if defined(_WIN32)",
            "static HHOOK suLangMessageBoxHook = nullptr;",
            "static LRESULT CALLBACK suLangMessageBoxHookProc(int code, WPARAM wParam, LPARAM) {",
            "    if (code == HCBT_ACTIVATE) {",
            "        HWND dialog = reinterpret_cast<HWND>(wParam);",
            "        SetDlgItemTextW(dialog, IDOK, L\"确定\");",
            "        SetDlgItemTextW(dialog, IDCANCEL, L\"取消\");",
            "        SetDlgItemTextW(dialog, IDYES, L\"是\");",
            "        SetDlgItemTextW(dialog, IDNO, L\"否\");",
            "        if (suLangMessageBoxHook) {",
            "            UnhookWindowsHookEx(suLangMessageBoxHook);",
            "            suLangMessageBoxHook = nullptr;",
            "        }",
            "    }",
            "    return CallNextHookEx(nullptr, code, wParam, 0);",
            "}",
            "static int suLangMessageBox(const wchar_t* text, const wchar_t* title) {",
            "    suLangMessageBoxHook = SetWindowsHookExW(WH_CBT, suLangMessageBoxHookProc, nullptr, GetCurrentThreadId());",
            "    int result = MessageBoxW(nullptr, text, title, MB_OK);",
            "    if (suLangMessageBoxHook) { UnhookWindowsHookEx(suLangMessageBoxHook); suLangMessageBoxHook = nullptr; }",
            "    return result;",
            "}",
            "#endif",
            "",
        ])
        if self._shared_header_name:
            lines.insert(8, f'#include "{self._shared_header_name}"')
        for reference in program.module_references:
            if not reference.enabled:
                continue
            for header in reference.headers:
                include_name = self._module_header_include(reference, header, root)
                if include_name:
                    lines.append(f'#include "{include_name}"')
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

    @staticmethod
    def _module_header_include(reference, header: str, project_root: Path | None) -> str:
        """Return a portable include spelling for a project module header."""
        value = str(header).strip().replace("\\", "/")
        if not value:
            return ""
        header_path = Path(value)
        module_root = Path(str(reference.path)) if reference.path else None
        if module_root is not None and project_root is not None and not module_root.is_absolute():
            module_root = project_root / module_root
        if header_path.is_absolute() and module_root is not None:
            try:
                return header_path.resolve().relative_to(module_root.resolve()).as_posix()
            except (OSError, ValueError):
                pass
        if header_path.is_absolute():
            return header_path.name
        return value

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
        self._current_return_type = subroutine.return_type
        self._flow_statement_map = {statement.id: statement for statement in subroutine.statements}
        flow = self._flow_ast_cache.get(subroutine.id)
        if flow is None:
            flow = build_flow_ast(subroutine.statements)
        lines.extend(self._render_flow_nodes(flow.nodes, indent=1))
        self._flow_statement_map = {}
        self._current_return_type = None
        if not subroutine.statements and self._data_type(subroutine.return_type) != "void":
            lines.append(f"    return {self._default_value(subroutine.return_type)};")
        lines.append("}")
        self._current_expression_symbols = {}
        return lines

    def _render_flow_nodes(self, nodes: Iterable[FlowNode], indent: int = 1) -> list[str]:
        """Render structured flow nodes while preserving source trace markers."""
        result: list[str] = []
        pad = "    " * indent
        for node in nodes:
            statement = self._flow_statement_map.get(node.statement_id)
            if statement is not None:
                source_line = (statement.source_position.line if statement.source_position else
                               self._current_source_lines.get(statement.id, (0, 0))[0])
                result.append(f"{pad}// EIDE_SOURCE {self._current_source_file_id} {source_line} {statement.id}")
            if isinstance(node, FlowInstruction):
                # FlowInstruction keeps the original Statement id/text for
                # source mapping.  Pass the Statement object through so
                # embedded C++ metadata and expression translation are
                # preserved; handing a raw string here used to raise an
                # AttributeError during generation.
                rendered = self._render_statement(statement) if statement is not None else f"// E: {node.text}"
                result.extend(f"{pad}{line}" for line in rendered.splitlines() or [""])
            elif isinstance(node, FlowWhile):
                result.append(f"{pad}while ({self._expression(node.condition) or 'true'}) {{")
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                result.append(f"{pad}}}")
            elif isinstance(node, FlowDoWhile):
                result.append(f"{pad}do {{")
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                condition = self._expression(node.condition) or "true"
                result.append(f"{pad}}} while ({condition});")
            elif isinstance(node, FlowCountLoop):
                token = self._loop_token(node.statement_id)
                count = self._expression(node.count) or "0"
                result.append(f"{pad}for (int {token} = 0; {token} < ({count}); ++{token}) {{")
                if node.counter:
                    result.append(f"{pad}    {self._expression(node.counter)} = {token} + 1;")
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                result.append(f"{pad}}}")
            elif isinstance(node, FlowForLoop):
                token = self._expression(node.variable) if node.variable else self._loop_token(node.statement_id)
                declaration = "" if node.variable else "auto "
                start = self._expression(node.start) or "0"
                target = self._expression(node.target) or "0"
                step = self._expression(node.step) or "1"
                result.append(
                    f"{pad}for ({declaration}{token} = {start}; (({step}) >= 0 ? {token} <= ({target}) : {token} >= ({target})); {token} += ({step})) {{"
                )
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                result.append(f"{pad}}}")
            elif isinstance(node, FlowContinue):
                result.append(f"{pad}continue;")
            elif isinstance(node, FlowBreak):
                result.append(f"{pad}break;")
            elif isinstance(node, FlowReturn):
                result.append(f"{pad}return;" if not node.value else f"{pad}return {self._expression(node.value)};")
            elif isinstance(node, FlowEnd):
                value = self._default_value(self._current_return_type) if self._current_return_type else ""
                result.append(f"{pad}return {value};" if value else f"{pad}return;")
            elif isinstance(node, FlowIf):
                result.extend(self._render_if_chain(node, indent))
            elif isinstance(node, FlowSwitch):
                command = self._flow_command(node)
                result.append(f"{pad}// EIDE_FLOW_UNSUPPORTED: {command}（{getattr(node, 'condition', '')}）")
        return result

    def _render_if_chain(self, node: FlowIf, indent: int) -> list[str]:
        """Render ``如果 / 否则如果 / 否则`` as one C++ conditional chain.

        The AST keeps ``否则如果`` as a nested :class:`FlowIf` for simple
        traversal and backwards compatibility.  Flattening that shape while
        rendering avoids an unnecessary nested scope and produces the C++
        spelling users expect: ``if (...) { ... } else if (...) { ... }``.
        """
        result: list[str] = []
        pad = "    " * indent
        current = node
        first = True
        while True:
            condition = self._expression(current.condition) or "true"
            if not first:
                statement = self._flow_statement_map.get(current.statement_id)
                if statement is not None:
                    source_line = (statement.source_position.line if statement.source_position else
                                   self._current_source_lines.get(statement.id, (0, 0))[0])
                    result.append(f"{pad}// EIDE_SOURCE {self._current_source_file_id} {source_line} {statement.id}")
                result.append(f"{pad}}} else if ({condition}) {{")
            else:
                result.append(f"{pad}if ({condition}) {{")
            result.extend(self._render_flow_nodes(current.then_body, indent + 1))
            if not current.has_else:
                result.append(f"{pad}}}")
                break
            if (len(current.else_body) == 1 and isinstance(current.else_body[0], FlowIf)
                    and current.else_body[0].is_else_if):
                current = current.else_body[0]
                first = False
                continue
            result.append(f"{pad}}} else {{")
            result.extend(self._render_flow_nodes(current.else_body, indent + 1))
            result.append(f"{pad}}}")
            break
        return result

    @staticmethod
    def _loop_token(statement_id: str) -> str:
        digest = hashlib.sha1(str(statement_id).encode("utf-8", "surrogatepass")).hexdigest()[:6]
        return f"su_loop_{digest}"

    @staticmethod
    def _flow_command(node: FlowNode) -> str:
        return {
            FlowIf: "如果",
            FlowSwitch: "判断",
        }.get(type(node), type(node).__name__)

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
        declarations: list[str] = []
        arguments: list[str] = []
        for index, parameter in enumerate(subroutine.parameters):
            if parameter.is_by_ref:
                argument = f"su_arg_{index}"
                base = self._data_type(parameter.type)
                storage_type = f"std::vector<{base}>" if parameter.is_array else base
                declarations.append(f"    {storage_type} {argument}{{}};")
                arguments.append(argument)
            else:
                arguments.append(self._default_value(parameter.type))
        call = f"    {namespace}::{name}({', '.join(arguments)});"
        if self._subsystem == "windows":
            return "\n".join([
                "#include <windows.h>",
                "int WINAPI WinMain(HINSTANCE, HINSTANCE, LPSTR, int) {",
                *declarations,
                call,
                "    return 0;",
                "}",
            ])
        return "\n".join([
            "int main() {",
            "#if defined(_WIN32)",
            "    SetConsoleOutputCP(CP_UTF8);",
            "    SetConsoleCP(CP_UTF8);",
            "#endif",
            *declarations,
            call,
            "    return 0;",
            "}",
        ])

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
        if stripped.startswith(("//", "#")):
            return stripped
        for prefix, function in (("打印输出", "std::cout"), ("打印", "std::cout"), ("调试输出", "std::cout")):
            if stripped.startswith(prefix):
                value = self._unwrap_parentheses(stripped[len(prefix):].strip())
                return f"{function} << {self._expression(value)} << std::endl;"
        if stripped.startswith("等待输入"):
            return 'std::cout << "按 Enter 键退出..." << std::endl; std::cin.get();'
        if stripped.startswith("信息框"):
            value = self._unwrap_parentheses(stripped[len("信息框"):].strip())
            expression = self._expression(value)
            if expression.startswith('"') and expression.endswith('"'):
                expression = 'L' + expression
            return (f"#if defined(_WIN32)\n"
                    f"suLangMessageBox({expression}, L\"SuLang\");\n"
                    f"#else\n"
                    f"std::cout << {expression} << std::endl;\n"
                    f"#endif")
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
        converted = self._translate_system_calls(converted)
        return self._replace_expression_symbols(converted)

    @staticmethod
    def _translate_system_calls(value: str) -> str:
        """Translate documented Chinese operator commands to C++ expressions.

        Commands are accepted in both full-width and ASCII parentheses. The
        innermost call is rewritten first so nested expressions remain valid.
        Unknown commands are left untouched for diagnostics instead of being
        silently altered.
        """
        binary = {
            "相加": "+", "相减": "-", "相乘": "*", "相除": "/",
            "求余数": "%", "等于": "==", "不等于": "!=", "小于": "<", "大于": ">",
            "小于或等于": "<=", "大于或等于": ">=", "并且": "&&", "或者": "||",
            "位与": "&", "位或": "|", "位异或": "^", "左移": "<<", "右移": ">>",
        }
        unary = {"负": "-", "取反": "!", "位取反": "~"}
        functions = {"取绝对值": "std::abs", "取整": "std::floor", "绝对取整": "std::trunc",
                     "求次方": "std::pow", "求平方根": "std::sqrt",
                     "求正弦": "std::sin", "求余弦": "std::cos", "求正切": "std::tan",
                     "求反正切": "std::atan", "求自然对数": "std::log", "求反对数": "std::exp",
                     "四舍五入": "std::round", "取符号": "((({0}) > 0) - (({0}) < 0))",
                     "是否运算正确": "std::isfinite", "取随机数": "std::rand",
                     "整除": "", "合并整数": "", "合并短整数": ""}

        def split_args(text: str) -> list[str]:
            result, start, depth, quote = [], 0, 0, None
            for index, char in enumerate(text):
                if quote:
                    if char == quote:
                        quote = None
                elif char in "\"'":
                    quote = char
                elif char in "(（":
                    depth += 1
                elif char in ")）":
                    depth -= 1
                elif char in ",，" and depth == 0:
                    result.append(text[start:index].strip()); start = index + 1
            result.append(text[start:].strip())
            return [item for item in result if item]

        pattern = re.compile(r"([\u4e00-\u9fffA-Za-z_][\u4e00-\u9fffA-Za-z_0-9]*)\s*(\(|（)")
        while True:
            matches = list(pattern.finditer(value))
            candidate = None
            for match in reversed(matches):
                depth, close = 1, None
                for index in range(match.end(), len(value)):
                    if value[index] in "(（": depth += 1
                    elif value[index] in ")）":
                        depth -= 1
                        if depth == 0:
                            close = index; break
                if close is not None and match.group(1) in binary | unary | functions:
                    candidate = (match, close); break
            if candidate is None:
                return value
            match, close = candidate
            name, args = match.group(1), split_args(value[match.end():close])
            if name == "整除" and len(args) >= 2:
                replacement = f"(static_cast<long long>(std::floor(({args[0]}) / ({args[1]}))))"
            elif name == "求余数" and len(args) >= 2:
                replacement = f"(std::fmod(({args[0]}), ({args[1]})))"
            elif name == "合并整数" and len(args) >= 2:
                replacement = f"((({args[1]}) & 0xFFFF) << 16 | (({args[0]}) & 0xFFFF))"
            elif name == "合并短整数" and len(args) >= 2:
                replacement = f"static_cast<std::int16_t>(((({args[1]}) & 0xFF) << 8) | (({args[0]}) & 0xFF))"
            elif name in binary:
                replacement = f"({f' {binary[name]} '.join(args)})" if len(args) >= 2 else value[match.start():close + 1]
            elif name in unary:
                replacement = f"({unary[name]}{args[0]})" if args else value[match.start():close + 1]
            else:
                function = functions[name]
                if name == "取随机数":
                    if len(args) >= 2:
                        replacement = f"(({args[0]}) + std::rand() % ((({args[1]}) - ({args[0]})) + 1))"
                    else:
                        replacement = "std::rand()"
                elif name == "取符号" and args:
                    replacement = function.format(args[0])
                elif name == "四舍五入" and args:
                    replacement = f"std::round({args[0]})" if len(args) == 1 else f"(std::round(({args[0]}) * std::pow(10.0, {args[1]})) / std::pow(10.0, {args[1]}))"
                else:
                    replacement = f"{function}({', '.join(args)})"
            value = value[:match.start()] + replacement + value[close + 1:]

    def _replace_expression_symbols(self, value: str) -> str:
        replacements = {
            **getattr(self, "_library_symbol_map", {}),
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

    def _build_library_symbol_map(self, program: Program) -> dict[str, str]:
        """将支持库中文显示名称映射到头文件英文代码名称。"""
        result: dict[str, str] = {}
        from modules.header_parser import HeaderParser
        parser = HeaderParser()
        for reference in program.module_references:
            if not reference.enabled:
                continue
            for header in reference.headers:
                path = Path(header)
                if not path.is_absolute() and reference.path:
                    path = Path(reference.path) / path
                if not path.is_file():
                    continue
                try:
                    symbols = parser.parse_file(path)
                except (OSError, ValueError):
                    continue
                items: Iterable[LibraryFunction | LibraryType | LibraryConstant] = chain(
                    symbols.functions,
                    symbols.types,
                    symbols.constants,
                )
                for item in items:
                    if item.display_name and item.display_name != item.name:
                        result[item.display_name] = item.name
                    parameters = item.parameters if isinstance(item, LibraryFunction) else ()
                    for parameter in parameters:
                        if parameter.display_name and parameter.display_name != parameter.name:
                            result[parameter.display_name] = parameter.name
        return result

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
                if subroutine.name in {"_启动子程序", "启动"}:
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
        return self._short_symbol(program.id)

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

    @staticmethod
    def _short_symbol(value: str, used: set[str] | None = None) -> str:
        """Return a stable, compact C++ identifier used by generated code."""
        digest = hashlib.sha1(str(value).encode("utf-8", "surrogatepass")).hexdigest()
        token = f"su_{digest[:6]}"
        if used is not None:
            offset = 6
            while token in used:
                token = f"su_{digest[offset:offset + 6]}"
                offset += 6
                if offset + 6 > len(digest):
                    digest = hashlib.sha1((digest + str(offset)).encode("ascii")).hexdigest()
                    offset = 0
            used.add(token)
        return token
