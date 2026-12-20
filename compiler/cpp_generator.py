from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from itertools import chain
from pathlib import Path
from typing import ClassVar, Protocol

from compiler.debug_output_runtime import RUNTIME_HEADER, debug_output_statement
from compiler.dll_bridge import dll_bridge_name, render_dll_bridges
from model import project_metadata
from model.ast import Assembly, CodeFile, CppEmbed, DataType, Program, Statement, Subroutine, TypeDefinition, Variable
from model.component_cursor import CURSOR_PROPERTY
from model.component_font import FONT_CPP_TYPE, FONT_MEMBERS, FONT_TYPE_NAME
from model.data_types import (
    effective_return_type,
    effective_value_type,
    is_unspecified_type,
    type_label,
)
from model.declarations import named_declarations
from model.dll_commands import dll_signatures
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
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
    validate_package_name,
)
from model.project_entry import (
    entry_issue,
    has_startup_type,
    implicit_startup_zero,
    is_window_project,
    startup_candidates,
)
from model.resources import resource_reference_names
from model.window_form import (
    BUILTIN_COMPONENT_KEYS,
    NONVISUAL_COMPONENT_KINDS,
    RANGE_INTEGER_PROPERTIES,
    ComponentInterfaceDefinition,
    component_definition,
)
from modules.call_validation import CallExpression, extract_calls
from modules.debug_output import DEBUG_OUTPUT_COMMANDS
from modules.header_paths import resolve_reference_header
from modules.library_classes import (
    LibraryClassInfo,
    LibraryClassMethod,
    library_class_map,
    load_library_classes,
)
from modules.symbols import LibraryConstant, LibraryFunction, LibraryType
from modules.system_keywords import translate_system_keywords
from storage.source_serializer import SourceSerializer

# 预编译静态正则，避免代码生成阶段每次调用重复编译。
_RE_STRING_LITERAL = re.compile(r'"(?:\\.|[^"\\])*"')
_RE_FUNCTION_CALL = re.compile(r'([\u4e00-\u9fffA-Za-z_][\u4e00-\u9fffA-Za-z_0-9]*)\s*(\(|（)')
_RE_MISSING_ARGS = re.compile(r'(\()\s*,|,\s*(?=,|\))')
_RE_STRING_CONCAT = re.compile(r'("(?:\\.|[^"\\])*")\s*\+')
_RE_BYTE_SET_LITERAL = re.compile(r'\{(?:\s*\d+\s*,?)*\s*\}')
_RE_IDENTIFIER = re.compile(r'[A-Za-z_]\w*')
_RE_DOUBLE_EQUAL = re.compile(r'(?<![=!<>])=(?!=)')
_RE_DRIVE_PATH = re.compile(r'^[A-Za-z]:[\\/]')
_RE_TOKEN_SANITIZE = re.compile(r'[^0-9A-Za-z_]')


class _NamedNode(Protocol):
    """符号命名阶段只依赖稳定 ID 和源码名称。"""

    id: str
    name: str


@dataclass(slots=True)
class GeneratedSourceMapping:
    """记录生成代码行与易源码语句的对应关系，不写入 C++ 正文。"""

    generated_line: int
    source_file_id: str
    source_line: int
    node_id: str = ""


@dataclass(slots=True)
class GeneratedCppFile:
    relative_path: str
    content: str
    source_id: str = ""
    source_path: str = ""
    source_mappings: list[GeneratedSourceMapping] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class GeneratedSymbol:
    """记录生成符号与易声明名称的对应关系，供调试界面反向显示。"""

    generated_name: str
    source_name: str
    kind: str
    owner: str = ""


@dataclass(slots=True)
class CppProject:
    name: str
    files: list[GeneratedCppFile] = field(default_factory=list)
    cmake: str = ""
    diagnostics: list[str] = field(default_factory=list)
    symbols: dict[str, GeneratedSymbol] = field(default_factory=dict)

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
            # 生成内容没有变化时保留原文件时间戳。这样构建缓存可以准确判断
            # 输入是否变化，也避免调试前每次重写整套生成源码。
            try:
                unchanged = target.is_file() and target.read_text(encoding="utf-8") == generated.content
            except (OSError, UnicodeError):
                unchanged = False
            if not unchanged:
                target.write_text(generated.content, encoding="utf-8")
            written.append(target)
        if include_cmake:
            try:
                unchanged = cmake_path.is_file() and cmake_path.read_text(encoding="utf-8") == self.cmake
            except (OSError, UnicodeError):
                unchanged = False
            if not unchanged:
                cmake_path.write_text(self.cmake, encoding="utf-8")
            written.append(cmake_path)
        return written


class CppGenerator:
    """按预览或构建用途生成结构一致的 C++ 项目。"""

    CPP_KEYWORDS: ClassVar[set[str]] = {
        "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor",
        "bool", "break", "case", "catch", "char", "char8_t", "char16_t", "char32_t",
        "class", "compl", "concept", "const", "consteval", "constexpr", "constinit",
        "const_cast", "continue", "co_await", "co_return", "co_yield", "decltype",
        "default", "delete", "do", "double", "dynamic_cast", "else", "enum", "explicit",
        "export", "extern", "false", "float", "for", "friend", "goto", "if", "inline",
        "int", "long", "mutable", "namespace", "new", "noexcept", "not", "not_eq",
        "nullptr", "operator", "or", "or_eq", "private", "protected", "public", "register",
        "reinterpret_cast", "requires", "return", "short", "signed", "sizeof", "static",
        "static_assert", "static_cast", "struct", "switch", "template", "this", "thread_local",
        "throw", "true", "try", "typedef", "typeid", "typename", "union", "unsigned",
        "using", "virtual", "void", "volatile", "wchar_t", "while", "xor", "xor_eq",
    }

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
        "子程序指针": "CoreSubroutinePointer",
        "通用型": "std::any",
    }

    def __init__(self) -> None:
        self.debug_output = False
        self._custom_type_map: dict[str, str] = {}
        self._assembly_names: dict[str, str] = {}
        self._symbol_names: dict[str, str] = {}
        self._assembly_symbol_maps: dict[str, dict[str, str]] = {}
        self._subroutine_symbol_maps: dict[str, dict[str, str]] = {}
        self._qualified_subroutine_symbols: dict[str, str] = {}
        self._dll_call_symbols: dict[str, str] = {}
        self._dll_call_pattern: re.Pattern[str] | None = None
        self._current_expression_symbols: dict[str, str] = {}
        self._component_properties: dict[str, tuple[str, str]] = {}
        self._component_property_types: dict[str, str] = {}
        self._typed_component_methods: dict[str, ComponentInterfaceDefinition] = {}
        self._component_methods: dict[str, tuple[str, str]] = {}
        self._shared_header_name = ""
        self._current_source_file_id = ""
        self._current_source_lines: dict[str, tuple[int, int]] = {}
        self._target_kind = "executable"
        self._subsystem = "console"
        self._ui_framework = ""
        self._api_macro = ""
        self._building_macro = ""
        self._current_return_type: DataType | None = None
        self._flow_statement_map: dict[str, Statement] = {}
        self._flow_ast_cache: dict[str, FlowAst] = {}
        self._library_symbol_map: dict[str, str] = {}
        self._library_constant_map: dict[str, str] = {}
        self._resource_symbol_map: dict[str, str] = {}
        self._library_type_map: dict[str, str] = {}
        self._library_class_map: dict[str, LibraryClassInfo] = {}
        self._current_library_objects: dict[str, str] = {}
        self._library_header_symbols: dict[str, set[str]] = {}
        self._shared_header_library_includes: set[str] = set()
        self._library_diagnostics: list[str] = []
        self._source_marker_counter = 0
        self._source_marker_data: dict[str, tuple[str, int, str]] = {}
        self._collect_source_mappings = True

    def generate(
        self,
        program: Program,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
        *,
        symbol_mode: str = "readable",
    ) -> CppProject:
        root, output_root = self._prepare_generation(
            program,
            project_root,
            generated_root,
            symbol_mode=symbol_mode,
        )
        diagnostics = self._build_flow_cache(program.assemblies)
        files: list[GeneratedCppFile] = []
        generated_paths: set[str] = set()
        issue = entry_issue(program)
        if issue:
            diagnostics.append(issue[1])
        startup = self._find_startup(program) if not issue else None
        if self._shared_header_name:
            files.append(GeneratedCppFile(self._shared_header_name, self._render_shared_header(program)))
        for code_file in program.code_files:
            if code_file.file_kind != "code":
                continue
            assemblies = [assembly for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
            if not assemblies:
                diagnostics.append(f"代码文件没有对应程序集：{code_file.name}")
                continue
            generated = self._generate_prepared_code_file(
                program,
                code_file,
                assemblies,
                root,
                output_root,
                startup=startup,
            )
            generated.relative_path = self._deduplicate_generated_path(
                generated.relative_path,
                code_file.id,
                generated_paths,
            )
            files.append(generated)
        if any("#include \"eide_debug_output.hpp\"" in item.content for item in files):
            files.append(GeneratedCppFile("eide_debug_output.hpp", RUNTIME_HEADER))
        cmake = self._render_cmake(program, files, root, output_root)
        return CppProject(
            program.name,
            files,
            cmake,
            [*self._library_diagnostics, *diagnostics],
            symbols=self._generated_symbols(program),
        )

    def generate_code_file(
        self,
        program: Program,
        code_file_id: str,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
        *,
        include_source_mappings: bool = True,
    ) -> GeneratedCppFile:
        """只在内存中生成一个 ``.su`` 文件对应的 C++ 预览。"""
        root, output_root = self._prepare_generation(
            program,
            project_root,
            generated_root,
            symbol_mode="readable",
        )
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise ValueError(f"找不到代码文件：{code_file_id}")
        if code_file.file_kind != "code":
            raise ValueError(f"声明文件不能直接生成 C++ 源码：{code_file.name}")
        assemblies = [assembly for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
        if not assemblies:
            raise ValueError(f"代码文件没有对应程序集：{code_file.name}")
        self._build_flow_cache(assemblies)
        return self._generate_prepared_code_file(
            program,
            code_file,
            assemblies,
            root,
            output_root,
            startup=self._find_startup(program),
            include_source_mappings=include_source_mappings,
        )

    def generate_declaration_file(
        self,
        program: Program,
        code_file_id: str,
        project_root: str | Path | None = None,
        generated_root: str | Path | None = None,
    ) -> GeneratedCppFile:
        """生成全局变量或数据类型声明文件的只读 C++ 预览。"""
        root, output_root = self._prepare_generation(
            program,
            project_root,
            generated_root,
            symbol_mode="readable",
        )
        del root, output_root
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise ValueError(f"找不到代码文件：{code_file_id}")
        if code_file.file_kind not in {"globals", "types"}:
            raise ValueError(f"不是工程级声明文件：{code_file.name}")
        assembly_ids = set(code_file.assembly_ids)
        assemblies = [
            assembly for assembly in program.assemblies
            if assembly.id in assembly_ids
        ]
        lines = [
            "// Generated by SuLang IDE. Do not edit generated files directly.",
            f"// Source: {code_file.relative_path}",
            "",
        ]
        for assembly in assemblies:
            namespace = self._assembly_symbol(assembly)
            lines.extend([f"namespace {namespace} {{", ""])
            if code_file.file_kind == "types":
                for definition in named_declarations(assembly.type_definitions):
                    lines.extend(self._render_type_definition(definition))
                    lines.append("")
            else:
                for variable in named_declarations(assembly.global_variables):
                    storage = "static " if variable.is_static else ""
                    lines.append(
                        f"{storage}{self._variable_type(variable)} {self._symbol(variable)}"
                        f"{self._declaration_initializer(variable)};"
                    )
                if assembly.global_variables:
                    lines.append("")
            lines.extend([f"}}  // namespace {namespace}", ""])
        # 数据类型预览本身就是公共类型头内容，不能再次包含自身；
        # 全局变量预览则需要与真实编译单元一致引用公共类型头。
        if code_file.file_kind == "types":
            self._shared_header_name = ""
        content, _mappings = self._finalize_code_file_content(
            "\n".join(lines).rstrip() + "\n"
        )
        suffix = ".hpp" if code_file.file_kind == "types" else ".cpp"
        return GeneratedCppFile(
            f"{Path(code_file.relative_path).stem}{suffix}",
            content,
            code_file.id,
            code_file.relative_path,
        )

    def _prepare_generation(
        self,
        program: Program,
        project_root: str | Path | None,
        generated_root: str | Path | None,
        *,
        symbol_mode: str,
    ) -> tuple[Path | None, Path | None]:
        """初始化生成上下文，并按用途选择可读或哈希符号。"""
        issues = project_metadata.target_metadata_issues(program.metadata)
        if issues:
            raise ValueError(issues[0][1])
        program.ensure_code_files()
        self._program = program
        self._flow_ast_cache = {}
        self._library_diagnostics = []
        self._shared_header_library_includes = set()
        self._target_kind = project_metadata.target_kind(program.metadata)
        self._subsystem = project_metadata.subsystem(program.metadata)
        self._ui_framework = project_metadata.ui_framework(program.metadata)
        self._component_names = {
            component.name: component.kind
            for form in program.forms
            for component in form.components
        } if self._ui_framework in {"dui", "win32"} else {}
        if self._ui_framework == "win32":
            self._component_names.update({form.name: "window" for form in program.forms})
        self._component_properties.clear()
        self._component_methods.clear()
        self._typed_component_methods.clear()
        self._component_property_types.clear()
        for name, kind in self._component_names.items():
            if self._ui_framework == "dui" and kind not in BUILTIN_COMPONENT_KEYS:
                continue
            aliases = [("标题", "get_text"), ("内容", "get_text"), ("文本", "get_text"), ("启用", "get_enabled")]
            if self._ui_framework == "win32" and kind in NONVISUAL_COMPONENT_KINDS:
                aliases = []
            # 「可见」为旧工程别名，「可视」遵守当前组件声明。
            if kind not in NONVISUAL_COMPONENT_KINDS:
                aliases.extend((("可见", "get_visible"), ("可视", "get_visible")))
            for alias, getter in aliases:
                self._component_properties[f"{name}.{alias}"] = (name, getter)
            definition = component_definition(kind)
            if definition is not None:
                for prop in definition.property_interfaces:
                    access = f"{name}.{prop.display_name}"
                    if prop.key in {"text", "visible"}:
                        getter = "get_text" if prop.key == "text" else "get_visible"
                        self._component_properties[access] = (name, getter)
                        continue
                    self._component_properties[access] = (name, prop.key)
                    self._component_property_types[access] = "文本型" if prop.type_name == "字体型" else prop.type_name
                    if kind in {"button", "label"} and prop.key == "alignment":
                        self._component_properties[f"{name}.对齐方式"] = (name, prop.key)
                        self._component_property_types[f"{name}.对齐方式"] = prop.type_name
                    if kind == "edit" and prop.key == "text_color":
                        self._component_properties[f"{name}.文字颜色"] = (name, prop.key)
                        self._component_property_types[f"{name}.文字颜色"] = "颜色型"
                    if prop.type_name == FONT_TYPE_NAME:
                        for label, (_, key, member_type) in FONT_MEMBERS.items():
                            member_access = f"{access}.{label}"
                            self._component_properties[member_access] = (name, key)
                            self._component_property_types[member_access] = member_type
                    if kind in {"combo", "combobox", "listbox"} and prop.key == "current_index":
                        self._component_properties[f"{name}.当前索引"] = (name, prop.key)
                        self._component_property_types[f"{name}.当前索引"] = prop.type_name
                for method in definition.method_interfaces:
                    key = f"{name}.{method.display_name}"
                    if method.parameters or method.return_display_type not in {"", "无返回值"}:
                        self._typed_component_methods[key] = method
                    else:
                        self._component_methods[key] = (name, method.key)
        self._api_macro = f"{self._target_name(program).upper()}_API"
        self._building_macro = f"{self._target_name(program).upper()}_BUILDING"
        if symbol_mode == "readable":
            self._build_readable_symbols(program)
        elif symbol_mode == "hashed":
            self._build_hashed_symbols(program)
        else:
            raise ValueError(f"不支持的 C++ 符号模式：{symbol_mode}")
        from model.class_symbols import class_fields, class_methods

        self._assembly_symbol_maps = {
            assembly.id: {
                variable.name: self._symbol(variable)
                for variable in named_declarations(
                    [field for _owner, field in class_fields(program, assembly)]
                    if assembly.is_class
                    else (*assembly.global_variables, *assembly.assembly_variables)
                )
            }
            for assembly in program.assemblies
        }
        self._subroutine_symbol_maps = {
            assembly.id: {
                subroutine.name: self._symbol(subroutine)
                for _owner, subroutine in (
                    class_methods(program, assembly)
                    if assembly.is_class
                    else [(assembly, item) for item in named_declarations(assembly.subroutines)]
                )
            }
            for assembly in program.assemblies
        }
        self._qualified_subroutine_symbols = {
            f"{assembly.name}.{subroutine.name}": f"{self._assembly_symbol(assembly)}::{self._symbol(subroutine)}"
            for assembly in program.assemblies
            if not assembly.is_class
            for subroutine in named_declarations(assembly.subroutines)
        }
        # 模块内部的跨程序集调用只写函数名，生成时补上命名空间；同名冲突
        # 保留原样，避免把不同程序集的同名函数错误串到一起。
        self._module_subroutine_symbols: dict[str, str] = {}
        ambiguous: set[str] = set()
        for assembly in program.assemblies:
            if assembly.is_class:
                continue
            for subroutine in named_declarations(assembly.subroutines):
                name = subroutine.name.strip()
                if not name:
                    continue
                target = f"{self._assembly_symbol(assembly)}::{self._symbol(subroutine)}"
                existing = self._module_subroutine_symbols.get(name)
                if existing is not None and existing != target:
                    ambiguous.add(name)
                else:
                    self._module_subroutine_symbols[name] = target
        for name in ambiguous:
            self._module_subroutine_symbols.pop(name, None)
        root = Path(project_root).resolve() if project_root else None
        output_root = Path(generated_root).resolve() if generated_root else None
        # 支持库在 SuLang 中以显示名称调用，生成 C++ 时转换为头文件中的代码名称。
        self._library_symbol_map = self._build_library_symbol_map(program, root)
        self._project_constant_map = self._build_project_constant_map(program)
        self._resource_symbol_map = self._build_resource_symbol_map(program)
        self._custom_type_map = self._build_custom_type_map(program)
        commands = dll_signatures(program)
        self._dll_call_symbols = {command.name.casefold(): dll_bridge_name(command) for command in commands}
        self._dll_call_pattern = re.compile(
            r"(?<![\w.:>])(?:" + "|".join(re.escape(name) for name in self._dll_call_symbols)
            + r")(?=\s*\()", re.IGNORECASE,
        ) if commands else None
        self._shared_header_name = (
            "eide_generated_types.hpp"
            if self._target_kind != "executable" or len(program.assemblies) > 1
            or commands
            or any(assembly.type_definitions or assembly.is_class for assembly in program.assemblies)
            else ""
        )
        return root, output_root

    def _build_readable_symbols(self, program: Program) -> None:
        """按 C++ 作用域保留源码名称，仅在同一作用域冲突时追加序号。"""
        self._assembly_names = {}
        self._symbol_names = {}
        assembly_scope: set[str] = set()
        for assembly in program.assemblies:
            self._assembly_names[assembly.id] = self._readable_identifier(
                assembly.name,
                "程序集",
                assembly_scope,
            )
            namespace_scope: set[str] = set()
            namespace_nodes: list[_NamedNode] = [
                *assembly.global_variables,
                *assembly.assembly_variables,
                *assembly.type_definitions,
                *assembly.subroutines,
            ]
            for node in named_declarations(namespace_nodes):
                self._symbol_names[node.id] = self._readable_identifier(
                    node.name,
                    "符号",
                    namespace_scope,
                )
            for type_definition in named_declarations(assembly.type_definitions):
                member_scope: set[str] = set()
                for member in named_declarations(type_definition.members):
                    self._symbol_names[member.id] = self._readable_identifier(
                        member.name,
                        "成员",
                        member_scope,
                    )
            for subroutine in named_declarations(assembly.subroutines):
                local_scope: set[str] = set()
                for parameter in named_declarations(subroutine.parameters):
                    self._symbol_names[parameter.id] = self._readable_identifier(
                        parameter.name,
                        "参数",
                        local_scope,
                    )
                for variable in named_declarations(subroutine.variables):
                    self._symbol_names[variable.id] = self._readable_identifier(
                        variable.name,
                        "变量",
                        local_scope,
                    )

    def _build_hashed_symbols(self, program: Program) -> None:
        """按稳定节点 ID 生成构建符号，避免在二进制中保留源码名称。"""
        used_symbols: set[str] = set()
        self._assembly_names = {
            assembly.id: self._short_symbol(assembly.id, used_symbols)
            for assembly in program.assemblies
        }
        self._symbol_names = {}
        for assembly in program.assemblies:
            namespace_nodes: list[_NamedNode] = [
                *assembly.global_variables,
                *assembly.assembly_variables,
                *assembly.type_definitions,
                *assembly.subroutines,
            ]
            for node in named_declarations(namespace_nodes):
                self._symbol_names[node.id] = self._short_symbol(node.id, used_symbols)
            for type_definition in named_declarations(assembly.type_definitions):
                for member in named_declarations(type_definition.members):
                    self._symbol_names[member.id] = self._short_symbol(member.id, used_symbols)
            for subroutine in named_declarations(assembly.subroutines):
                for parameter in named_declarations(subroutine.parameters):
                    self._symbol_names[parameter.id] = self._short_symbol(parameter.id, used_symbols)
                for variable in named_declarations(subroutine.variables):
                    self._symbol_names[variable.id] = self._short_symbol(variable.id, used_symbols)

    def _generated_symbols(self, program: Program) -> dict[str, GeneratedSymbol]:
        """返回本次生成使用的 C++ 符号到易声明名称的稳定映射。"""
        result: dict[str, GeneratedSymbol] = {}
        ambiguous: set[str] = set()

        def register(generated: str, source: str, kind: str, owner: str = "") -> None:
            if not generated or not source.strip() or generated in ambiguous:
                return
            item = GeneratedSymbol(generated, source, kind, owner)
            existing = result.get(generated)
            if existing is not None and existing != item:
                # 可读符号模式允许不同作用域出现同名 C++ 标识符；不能在
                # 缺少当前帧作用域信息时把它误译成另一条易声明。
                result.pop(generated, None)
                ambiguous.add(generated)
                return
            result[generated] = item

        for assembly in program.assemblies:
            register(
                self._assembly_symbol(assembly),
                assembly.name,
                "类模块" if assembly.is_class else "程序集",
            )
            for variable in named_declarations(assembly.global_variables):
                register(self._symbol(variable), variable.name, "全局变量", assembly.name)
            for variable in named_declarations(assembly.assembly_variables):
                register(
                    self._symbol(variable),
                    variable.name,
                    "类成员" if assembly.is_class else "程序集变量",
                    assembly.name,
                )
            for definition in named_declarations(assembly.type_definitions):
                register(self._symbol(definition), definition.name, "数据类型", assembly.name)
                for member in named_declarations(definition.members):
                    register(self._symbol(member), member.name, "类型成员", definition.name)
            for subroutine in named_declarations(assembly.subroutines):
                register(self._symbol(subroutine), subroutine.name, "子程序", assembly.name)
                for parameter in named_declarations(subroutine.parameters):
                    register(self._symbol(parameter), parameter.name, "参数", subroutine.name)
                for variable in named_declarations(subroutine.variables):
                    register(self._symbol(variable), variable.name, "局部变量", subroutine.name)
        return result

    def _build_flow_cache(self, assemblies: Iterable[Assembly]) -> list[str]:
        """只解析本次生成范围内的流程 AST，并返回诊断。"""
        diagnostics: list[str] = []
        for assembly in assemblies:
            for subroutine in named_declarations(assembly.subroutines):
                flow_statements = [
                    statement for statement in subroutine.statements
                    if self._clean_source_line(statement.text)
                ]
                flow_statements = [
                    replace(statement, text=self._clean_source_line(statement.text))
                    for statement in flow_statements
                ]
                flow = build_flow_ast(flow_statements)
                self._flow_ast_cache[subroutine.id] = flow
                # 易工程解包会保留大量被注释掉的流程块，产生孤立的流程尾。
                # 这些诊断对应的语句已退化为注释，不影响生成代码，编译阶段会
                # 用编译器的真实结果兜底，因此不阻塞构建。
                ignored_codes = {
                    "unexpected_flow_tail",
                    "mismatched_flow_tail",
                    "unexpected_branch",
                    "continue_outside_loop",
                }
                diagnostics.extend(
                    f"流程诊断[{item.code}]：{item.message}"
                    for item in flow.diagnostics
                    if item.code not in ignored_codes
                )
        return diagnostics

    def _generate_prepared_code_file(
        self,
        program: Program,
        code_file: CodeFile,
        assemblies: list[Assembly],
        root: Path | None,
        output_root: Path | None,
        *,
        startup: tuple[Assembly, Subroutine] | None,
        include_source_mappings: bool = True,
    ) -> GeneratedCppFile:
        self._source_marker_counter = 0
        self._source_marker_data = {}
        self._current_source_file_id = code_file.id
        self._current_source_lines = (
            SourceSerializer().statement_line_ranges(program, code_file.id)
            if include_source_mappings
            else {}
        )
        self._collect_source_mappings = include_source_mappings
        content = self._render_code_file(program, code_file, assemblies, root, output_root)
        if startup is not None and self._target_kind == "executable" and startup[0] in assemblies:
            content = content.rstrip() + "\n\n" + self._render_main(*startup)
        content, source_mappings = self._finalize_code_file_content(content)
        return GeneratedCppFile(
            self._safe_generated_path(code_file),
            content,
            code_file.id,
            code_file.relative_path,
            source_mappings,
        )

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
            "// Generated by SuLang IDE. Do not edit generated files directly.",
            f"// Source: {code_file.relative_path}",
            "",
        ]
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

    def _finalize_code_file_content(
        self,
        content: str,
    ) -> tuple[str, list[GeneratedSourceMapping]]:
        """补齐头文件并提取调试映射，避免在 C++ 正文中生成批量注释。"""
        searchable = self._strip_cpp_literals_and_comments(content)
        existing_includes = {
            line.strip()
            for line in content.splitlines()
            if line.strip().startswith("#include ")
        }
        includes: list[str] = []
        if "eide_debug_output::" in content:
            includes.append('#include "eide_debug_output.hpp"')
        uses_component_bridge = "sulang::component_bridge::" in searchable
        if any(symbol in searchable for symbol in (
            FONT_CPP_TYPE, "sulang::component_bridge::get_property_font", "sulang::component_bridge::set_property_font",
        )):
            includes.append('#include "dui_font.h"')
        standard_headers = (
            ("any", ("std::any",)),
            ("chrono", ("std::chrono::",)),
            ("cmath", (
                "std::abs", "std::floor", "std::trunc", "std::pow", "std::sqrt",
                "std::sin", "std::cos", "std::tan", "std::atan", "std::log",
                "std::exp", "std::round", "std::isfinite", "std::fmod",
            )),
            ("cstdint", ("std::uint", "std::int8_t", "std::int16_t", "std::int32_t", "std::int64_t")),
            ("cstdlib", ("std::rand",)),
            ("functional", ("std::function",)),
            ("iostream", ("std::cout", "std::cin", "std::cerr", "std::clog", "std::endl")),
            ("string", ("std::string", "sulang::component_bridge::")),
            ("vector", ("std::vector",)),
        )
        for header, tokens in standard_headers:
            if any(token in searchable for token in tokens):
                includes.append(f"#include <{header}>")
        windows_tokens = (
            "SetConsoleOutputCP", "SetConsoleCP", "WinMain", "HINSTANCE",
        )
        if (
            any(token in searchable for token in windows_tokens)
            and "#include <windows.h>" not in existing_includes
        ):
            includes.extend(["#if defined(_WIN32)", "#include <windows.h>", "#endif"])
        if self._shared_header_name:
            includes.append(f'#include "{self._shared_header_name}"')
        library_includes = self._required_library_includes(content)
        if self._shared_header_name:
            library_includes = [
                item
                for item in library_includes
                if item not in self._shared_header_library_includes
            ]
        includes.extend(library_includes)

        includes = list(dict.fromkeys(item for item in includes if item not in existing_includes))

        lines = content.splitlines()
        insertion = min(2, len(lines))
        if includes:
            lines[insertion:insertion] = [*includes, ""]
            insertion += len(includes) + 1
        if uses_component_bridge:
            bridge_declarations = [
                "#include <cstddef>",
                "#include <cstdint>",
                "#include <initializer_list>",
                "#include <chrono>",
                "#include <vector>",
                "struct SuDuiFont;",
                "namespace sulang { namespace component_bridge {",
                "void set_text(const char* name, const char* text);",
                "inline void set_text(const char* name, const std::string& text) { set_text(name, text.c_str()); }",
                "void set_visible(const char* name, bool visible);",
                "void set_enabled(const char* name, bool enabled);",
                "std::string get_text(const char* name);",
                "bool get_visible(const char* name);",
                "bool get_enabled(const char* name);",
                "int get_range_value(const char* name, const char* property);",
                "void set_range_value(const char* name, const char* property, int value);",
                "std::chrono::system_clock::time_point get_property_date(const char* name, const char* prop);",
                "void set_property_date(const char* name, const char* prop, std::chrono::system_clock::time_point value);",
                "std::string get_property_text(const char* name, const char* prop);",
                "void set_property_text(const char* name, const char* prop, const std::string& value);",
                "std::vector<std::string> get_property_strings(const char* name);",
                "void set_property_strings(const char* name, const std::vector<std::string>& values);",
                "std::vector<std::uint8_t> get_mouse_pointer(const char* name);",
                "void set_mouse_pointer(const char* name, const std::vector<std::uint8_t>& value);",
                "bool get_property_bool(const char* name, const char* prop);",
                "void set_property_bool(const char* name, const char* prop, bool value);",
                "SuDuiFont get_property_font(const char* name);",
                "void set_property_font(const char* name, const SuDuiFont& value);",
                "std::string argument(const std::string& value);",
                "inline std::string argument(const char* value) { return argument(std::string(value)); }",
                "inline std::string argument(std::nullptr_t) { return \"null\"; }",
                "inline std::string argument(int value) { return std::to_string(value); }",
                "inline std::string argument(bool value) { return value ? \"true\" : \"false\"; }",
                "int call_integer(const char* name, const char* method, std::initializer_list<std::string> args);",
                "std::vector<int> call_integer_array(const char* name, const char* method, std::initializer_list<std::string> args);",
                "bool call_boolean(const char* name, const char* method, std::initializer_list<std::string> args);",
                "std::string call_text(const char* name, const char* method, std::initializer_list<std::string> args);",
                "void call_void(const char* name, const char* method, std::initializer_list<std::string> args);",
                "void call_method(const char* name, const char* method);",
                "}}  // namespace sulang::component_bridge",
                "",
            ]
            lines[insertion:insertion] = bridge_declarations
            insertion += len(bridge_declarations)
        if "const SuLangLibraryHandleGuard " in searchable:
            lines[insertion:insertion] = [
                "namespace {",
                "template <typename Handle, typename Release>",
                "struct SuLangLibraryHandleGuard {",
                "    Handle* handle;",
                "    Release release;",
                "    ~SuLangLibraryHandleGuard() { if (*handle) release(*handle); }",
                "};",
                "template <typename Handle, typename Release>",
                "SuLangLibraryHandleGuard(Handle*, Release) -> SuLangLibraryHandleGuard<Handle, Release>;",
                "}",
                "",
            ]
        clean_lines: list[str] = []
        source_mappings: list[GeneratedSourceMapping] = []
        for line in lines:
            marker = line.strip()
            source = self._source_marker_data.get(marker)
            if source is None:
                clean_lines.append(line)
                continue
            source_mappings.append(GeneratedSourceMapping(
                generated_line=len(clean_lines) + 1,
                source_file_id=source[0],
                source_line=source[1],
                node_id=source[2],
            ))
        return "\n".join(clean_lines).rstrip() + "\n", source_mappings

    def _source_marker(self, statement: Statement, indent: str) -> str:
        """生成只在内存渲染阶段存在的源码映射占位行。"""
        if not getattr(self, "_collect_source_mappings", True):
            return ""
        # 调试和诊断使用构建快照对应的易源码行号，避免沿用导入时的旧位置。
        source_line = self._current_source_lines.get(statement.id, (0, 0))[0]
        marker = f"__EIDE_INTERNAL_SOURCE_MARKER_{self._source_marker_counter}__"
        self._source_marker_counter += 1
        self._source_marker_data[marker] = (
            self._current_source_file_id,
            source_line,
            statement.id,
        )
        return f"{indent}{marker}"

    @staticmethod
    def _contains_cpp_symbol(content: str, symbol: str) -> bool:
        return re.search(rf"(?<![\w]){re.escape(symbol)}(?![\w])", content, flags=re.UNICODE) is not None

    @staticmethod
    def _strip_cpp_literals_and_comments(content: str) -> str:
        """清除注释和字面量，避免注释文字误触发自动头文件。"""
        pattern = re.compile(
            r'//[^\n]*|/\*.*?\*/|L?"(?:\\.|[^"\\])*"|L?\'(?:\\.|[^\'\\])*\'',
            flags=re.DOTALL,
        )
        return pattern.sub(" ", content)

    @staticmethod
    def _module_header_include(reference, header: str, project_root: Path | None) -> str:
        """Return a portable include spelling for a project module header."""
        value = str(header).strip().replace("\\", "/")
        if not value:
            return ""
        module_root = CppGenerator._resolve_module_path(reference.path, project_root)
        if module_root is not None and (module_root.is_file() or (not module_root.exists() and module_root.suffix)):
            module_root = module_root.parent
        header_path = Path(value)
        if not header_path.is_absolute() and module_root is not None:
            header_path = module_root / header_path
        if header_path.is_absolute() and module_root is not None:
            for include in reference.include_dirs:
                include_root = CppGenerator._resolve_module_path(include, project_root, module_root)
                if include_root is None:
                    continue
                try:
                    return header_path.resolve().relative_to(
                        include_root.resolve()
                    ).as_posix()
                except (OSError, ValueError):
                    continue
            try:
                return header_path.resolve().relative_to(module_root.resolve()).as_posix()
            except (OSError, ValueError):
                pass
        if header_path.is_absolute():
            return header_path.name
        return value

    @staticmethod
    def _resolve_module_path(
        value: str | Path,
        project_root: Path | None,
        base: Path | None = None,
    ) -> Path | None:
        """按项目目录解析支持库清单中的相对路径。"""
        text = str(value).strip()
        if not text:
            return base
        path = Path(text)
        if path.is_absolute():
            return path
        parent = base or project_root
        return parent / path if parent is not None else path

    @staticmethod
    def _cmake_path(value: str | Path) -> str:
        """将本机路径转换为 CMake 可稳定解析的正斜杠形式。"""
        return (
            str(value)
            .replace("\\", "/")
            .replace('"', '\\"')
            .replace("$", "\\$")
            .replace(";", "\\;")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )

    @staticmethod
    def _cmake_argument(value: str) -> str:
        """把已校验的普通值编码为单个 CMake 引号参数。"""
        escaped = (
            str(value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("$", "\\$")
            .replace(";", "\\;")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return f'"{escaped}"'

    @classmethod
    def _cmake_library(
        cls,
        reference,
        value: str,
        project_root: Path | None = None,
    ) -> str:
        """解析支持库链接项；文件路径相对于支持库根目录。"""
        token = str(value).strip()
        path = Path(token)
        if not is_library_path(token):
            return validate_library_name(token)
        module_root = cls._resolve_module_path(reference.path, project_root)
        if module_root is not None and (module_root.is_file() or (not module_root.exists() and module_root.suffix)):
            module_root = module_root.parent
        if not path.is_absolute() and module_root is not None:
            path = module_root / path
        return f'"{cls._cmake_path(path)}"'

    @classmethod
    def _cmake_module_path(
        cls,
        reference,
        value: str | Path,
        project_root: Path | None,
    ) -> str:
        """解析支持库字段路径，避免相对生成目录导致构建找不到文件。"""
        module_root = cls._resolve_module_path(reference.path, project_root)
        # 支持库根路径本身不能再次拼接到自身；没有项目根时保留清单中的相对写法。
        if str(value).strip() == str(reference.path).strip():
            path = module_root
        else:
            path = cls._resolve_module_path(value, project_root, module_root)
        return cls._cmake_path(path if path is not None else value)

    @staticmethod
    def _any_reference_overload_lines(declaration: str) -> list[str]:
        """为 std::any& 形参补一个按值重载，允许直接传字面量/临时值。"""
        match = re.match(
            r"^\s*([A-Za-z_][\w:<>, ]*?)\s+([A-Za-z_]\w*)\s*\(([^;]*std::any\s*&[^;]*)\);\s*$",
            declaration,
        )
        if match is None:
            return []
        return_type, name, params = match.group(1), match.group(2), match.group(3)
        value_params = params.replace("std::any&", "std::any&&")
        names = []
        for parameter in params.split(","):
            identifiers = _RE_IDENTIFIER.findall(parameter)
            if identifiers:
                names.append(identifiers[-1])
        call = f"{name}({', '.join(names)})"
        body = f"return {call};" if return_type.strip() != "void" else f"{call};"
        return [f"inline {return_type} {name}({value_params}) {{ {body} }}"]

    @staticmethod
    def _any_vector_overload_lines(declaration: str) -> list[str]:
        """通用型数组实参为具体元素类型时，转成 std::any 数组后转发。"""
        match = re.match(
            r"^\s*([A-Za-z_][\w:<>, ]*?)\s+([A-Za-z_]\w*)\s*\(\s*std::vector<std::any>\s*&\s*([A-Za-z_]\w*)\s*\);\s*$",
            declaration,
        )
        if match is None:
            return []
        return_type, name, parameter = match.group(1), match.group(2), match.group(3)
        body = (
            f"std::vector<std::any> converted({parameter}.begin(), {parameter}.end()); "
            f"return {name}(converted);"
        )
        return [f"template <typename T> inline {return_type} {name}(std::vector<T>& {parameter}) {{ {body} }}"]

    def _render_shared_header(self, program: Program) -> str:
        from model.class_symbols import class_dependency_order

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
        lines.extend(self._render_dll_commands(program))
        classes = class_dependency_order(program)
        for assembly in classes:
            lines.append(f"class {self._assembly_symbol(assembly)};")
        for assembly in program.assemblies:
            if not assembly.type_definitions or assembly.is_class:
                continue
            namespace = self._assembly_symbol(assembly)
            lines.extend([f"namespace {namespace} {{", ""])
            for type_definition in named_declarations(assembly.type_definitions):
                lines.extend(self._render_type_definition(type_definition))
                lines.append("")
            lines.extend([f"}}  // namespace {namespace}", ""])
        for assembly in classes:
            lines.extend(self._render_class_declaration(assembly))
        for assembly in program.assemblies:
            if assembly.is_class:
                continue
            namespace = self._assembly_symbol(assembly)
            lines.extend([f"namespace {namespace} {{", ""])
            for variable in named_declarations((
                *assembly.global_variables,
                *assembly.assembly_variables,
            )):
                if not variable.is_static:
                    lines.append(f"extern {self._variable_type(variable)} {self._symbol(variable)};")
            for subroutine in named_declarations(assembly.subroutines):
                # 公开函数写入元数据注释，模块引用页和代码候选可读取中文名称，
                # 而不是只能看到生成后的 ASCII 符号。
                if subroutine.is_public and subroutine.name.strip():
                    lines.append(f"// @name {subroutine.name.strip()}")
                    remark = " ".join(subroutine.remark.split())
                    if remark:
                        lines.append(f"// @description {remark}")
                declaration = self._render_subroutine_declaration(subroutine)
                lines.append(declaration)
                lines.extend(self._any_reference_overload_lines(declaration))
                lines.extend(self._any_vector_overload_lines(declaration))
                lines.extend(self._render_optional_free_overloads(subroutine))
            if assembly.subroutines:
                lines.append("")
            lines.extend([f"}}  // namespace {namespace}", ""])
        content = "\n".join(lines).rstrip() + "\n"
        includes = self._required_library_includes(content)
        if FONT_CPP_TYPE in content:
            includes.append('#include "dui_font.h"')
        self._shared_header_library_includes = set(includes)
        if not includes:
            return content
        header_lines = content.splitlines()
        insertion = next(
            (
                index
                for index, line in enumerate(header_lines)
                if index > 0 and not line.startswith("#include ")
            ),
            len(header_lines),
        )
        header_lines[insertion:insertion] = includes
        return "\n".join(header_lines).rstrip() + "\n"

    def _render_subroutine_declaration(self, subroutine: Subroutine) -> str:
        params = ", ".join(
            self._parameter_type(parameter) + " " + self._symbol(parameter)
            for parameter in named_declarations(subroutine.parameters)
        )
        return f"{self._api_prefix(subroutine)}{self._return_type(subroutine.return_type)} {self._symbol(subroutine)}({params});"

    @staticmethod
    def _optional_parameter_start(parameters: list) -> int:
        """易语言可空参数只能从尾部省略，返回第一个可省参数下标。"""
        start = len(parameters)
        while start > 0 and parameters[start - 1].is_nullable:
            start -= 1
        return start

    def _optional_overload_arguments(self, parameters: list) -> tuple[list[str], list[str]]:
        """为省略的尾部参数生成局部变量/默认值，引用参数必须绑定左值。"""
        declarations: list[str] = []
        arguments: list[str] = []
        for index, parameter in enumerate(parameters):
            if parameter.is_by_ref:
                name = f"su_default_{index}"
                declarations.append(f"{self._parameter_type(parameter).removesuffix('&')} {name}{{}};")
                arguments.append(name)
            else:
                arguments.append(self._default_value(parameter.type))
        return declarations, arguments

    def _optional_overload_body(self, routine: Subroutine, count: int, *, indent: str) -> list[str]:
        parameters = list(named_declarations(routine.parameters))
        declarations, arguments = self._optional_overload_arguments(parameters[count:])
        forwarded = [*(self._symbol(item) for item in parameters[:count]), *arguments]
        call = f"{self._symbol(routine)}({', '.join(forwarded)})"
        lines = [f"{indent}{declaration}" for declaration in declarations]
        if self._return_type(routine.return_type) == "void":
            lines.extend([f"{indent}{call};", f"{indent}return;"])
        else:
            lines.append(f"{indent}return {call};")
        return lines

    def _render_optional_free_overloads(self, subroutine: Subroutine) -> list[str]:
        """模块/工程函数省略可空参数时生成内联重载，避免调用点参数不足。"""
        if "extern \"C\"" in self._api_prefix(subroutine):
            return []
        parameters = list(named_declarations(subroutine.parameters))
        start = self._optional_parameter_start(parameters)
        if start >= len(parameters):
            return []
        lines: list[str] = []
        for count in range(start, len(parameters)):
            params = ", ".join(
                self._parameter_type(item) + " " + self._symbol(item) for item in parameters[:count]
            )
            signature = f"inline {self._return_type(subroutine.return_type)} {self._symbol(subroutine)}({params})"
            lines.append(signature + " {")
            lines.extend(self._optional_overload_body(subroutine, count, indent="    "))
            lines.append("}")
        return lines

    def _render_assembly(self, assembly: Assembly, include_types: bool = True) -> list[str]:
        if assembly.is_class:
            lines: list[str] = []
            for variable in named_declarations(assembly.assembly_variables):
                if variable.is_static:
                    lines.append(f"{self._variable_type(variable)} {self._assembly_symbol(assembly)}::"
                                 f"{self._symbol(variable)}{self._declaration_initializer(variable)};")
            for routine in named_declarations(assembly.subroutines):
                lines.extend(self._render_subroutine(assembly, routine))
                lines.append("")
            return lines
        namespace = self._assembly_symbol(assembly)
        lines = [f"namespace {namespace} {{", ""]
        if include_types:
            for type_definition in named_declarations(assembly.type_definitions):
                lines.extend(self._render_type_definition(type_definition))
                lines.append("")
        if not self._shared_header_name:
            # 单程序集可执行项目没有公共头文件，必须在任何变量初始化和
            # 函数实现之前声明全部子程序，保证源码顺序不影响相互调用。
            for subroutine in named_declarations(assembly.subroutines):
                declaration = self._render_subroutine_declaration(subroutine)
                lines.append(declaration)
                lines.extend(self._any_reference_overload_lines(declaration))
                lines.extend(self._any_vector_overload_lines(declaration))
                lines.extend(self._render_optional_free_overloads(subroutine))
            if assembly.subroutines:
                lines.append("")
        variables = (*assembly.global_variables, *assembly.assembly_variables)
        for variable in named_declarations(variables):
            storage = "static " if variable.is_static else ""
            lines.append(
                f"{storage}{self._variable_type(variable)} {self._symbol(variable)}"
                f"{self._declaration_initializer(variable)};"
            )
        lines.extend(self._library_object_guard_lines(variables, indent=""))
        if any(named_declarations(variables)):
            lines.append("")
        for subroutine in named_declarations(assembly.subroutines):
            lines.extend(self._render_subroutine(assembly, subroutine))
            lines.append("")
        lines.extend([f"}}  // namespace {namespace}", ""])
        return lines

    def _render_type_definition(self, type_definition: TypeDefinition) -> list[str]:
        kind = "class" if type_definition.kind.casefold() == "class" else "struct"
        api_prefix = ""
        if type_definition.is_public and self._target_kind in {"shared", "module"}:
            api_prefix = f"{self._api_macro} "
        lines = [f"{api_prefix}{kind} {self._symbol(type_definition)} {{"]
        if kind == "class":
            lines.append("public:")
        for member in named_declarations(type_definition.members):
            storage = "static " if member.is_static else ""
            lines.append(
                f"    {storage}{self._variable_type(member)} {self._symbol(member)}"
                f"{self._declaration_initializer(member)};"
            )
        lines.append("};")
        return lines

    def _array_variable_ids(self, subroutine: Subroutine) -> set[str]:
        """解包源码可能漏标“数组”，按下标访问反推数组变量。"""
        texts = [statement.text for statement in subroutine.statements]
        result: set[str] = set()
        for variable in named_declarations(subroutine.variables):
            pattern = re.compile(rf"(?<![\w.]){re.escape(variable.name)}\s*\[")
            if any(pattern.search(text) for text in texts):
                result.add(variable.id)
        return result

    def _byte_container_ids(self, subroutine: Subroutine) -> set[str]:
        """被当作字节集参数使用的字节集变量实际是字节集数组。"""
        texts = [statement.text for statement in subroutine.statements]
        result: set[str] = set()
        for variable in named_declarations(subroutine.variables):
            if "字节集" not in type_label(variable.type):
                continue
            name = re.escape(variable.name)
            indexed = re.compile(rf"(?<![\w.]){name}\s*\[")
            whole_assignment = re.compile(rf"(?<![\w.]){name}\s*[=＝](?!=)")
            element_assignment = re.compile(rf"(?<![\w.]){name}\s*\[[^\]]*\]\s*[=＝](?!=)")
            # 整体赋值或给元素赋标量值的字节集仍是字节集本身；
            # 只有从未整体赋值、仅按下标取出的才视为字节集数组。
            has_indexed = any(indexed.search(text) for text in texts)
            has_whole_assignment = any(whole_assignment.search(text) for text in texts)
            has_element_assignment = any(element_assignment.search(text) for text in texts)
            if has_indexed and not has_whole_assignment and not has_element_assignment:
                result.add(variable.id)
        return result

    def _scalar_byte_ids(self, subroutine: Subroutine) -> set[str]:
        """整段代码给变量整体赋过字节集的，即使上游误标数组也按标量字节集生成。"""
        texts = [statement.text for statement in subroutine.statements]
        result: set[str] = set()
        for variable in named_declarations(subroutine.variables):
            if "字节集" not in type_label(variable.type):
                continue
            name = re.escape(variable.name)
            whole_assignment = re.compile(rf"(?<![\w.]){name}\s*[=＝](?!=)")
            if any(whole_assignment.search(text) for text in texts):
                result.add(variable.id)
        return result

    def _variable_declaration_type(
        self, variable: Variable, array_ids: set[str], container_ids: set[str] | None = None,
        scalar_ids: set[str] | None = None,
    ) -> str:
        base = self._data_type(effective_value_type(variable.type))
        container_ids = container_ids or set()
        scalar_ids = scalar_ids or set()
        if variable.id in scalar_ids:
            return base
        inferred_array = variable.id in array_ids and base != "std::vector<std::uint8_t>"
        make_array = variable.is_array or inferred_array or variable.id in container_ids
        return f"std::vector<{base}>" if make_array else base

    def _render_subroutine(self, assembly: Assembly, subroutine: Subroutine) -> list[str]:
        self._current_expression_symbols = {
            **self._assembly_symbol_maps.get(assembly.id, {}),
            **self._subroutine_symbol_maps.get(assembly.id, {}),
            **{
                parameter.name: self._symbol(parameter)
                for parameter in named_declarations(subroutine.parameters)
            },
            **{
                variable.name: self._symbol(variable)
                for variable in named_declarations(subroutine.variables)
            },
        }
        params = ", ".join(self._parameter_type(parameter) + " " + self._symbol(parameter) for parameter in named_declarations(subroutine.parameters))
        name = self._symbol(subroutine)
        self._add_object_expression_symbols(assembly, subroutine)
        if assembly.is_class:
            signature = self._class_method_signature(assembly, subroutine, qualified=True)
        else:
            signature = f"{self._api_prefix(subroutine)}{self._return_type(subroutine.return_type)} {name}({params})"
        lines = [signature + " {"]
        array_ids = self._array_variable_ids(subroutine)
        container_ids = self._byte_container_ids(subroutine)
        scalar_ids = self._scalar_byte_ids(subroutine)
        for variable in named_declarations(subroutine.variables):
            storage = "static " if variable.is_static else ""
            lines.append(
                f"    {storage}{self._variable_declaration_type(variable, array_ids, container_ids, scalar_ids)} {self._symbol(variable)}"
                f"{self._declaration_initializer(variable)};"
            )
        lines.extend(self._library_object_guard_lines(subroutine.variables, indent="    "))
        if subroutine.variables and subroutine.statements:
            lines.append("")
        self._current_return_type = effective_return_type(subroutine.return_type)
        self._flow_statement_map = {statement.id: statement for statement in subroutine.statements}
        flow = self._flow_ast_cache.get(subroutine.id)
        if flow is None:
            flow_statements = [
                statement for statement in subroutine.statements
                if self._clean_source_line(statement.text)
            ]
            flow_statements = [
                replace(statement, text=self._clean_source_line(statement.text))
                for statement in flow_statements
            ]
            flow = build_flow_ast(flow_statements)
        lines.extend(self._render_flow_nodes(flow.nodes, indent=1))
        if (implicit_startup_zero(self._program, assembly, subroutine)
                and (not flow.nodes or not isinstance(flow.nodes[-1], (FlowReturn, FlowEnd)))):
            # 条件分支未覆盖的路径也要有确定的退出码。
            lines.append("    return 0;")
        self._flow_statement_map = {}
        self._current_return_type = None
        lines.append("}")
        self._current_expression_symbols = {}
        return lines

    def _class_method_signature(self, assembly: Assembly, routine: Subroutine, *, qualified: bool = False) -> str:
        owner = self._assembly_symbol(assembly)
        prefix = owner + "::" if qualified else ""
        if routine.name == "_初始化":
            return f"{prefix}{owner}()"
        if routine.name == "_销毁":
            return f"{prefix}~{owner}()"
        params = ", ".join(self._parameter_type(item) + " " + self._symbol(item)
                           for item in named_declarations(routine.parameters))
        return f"{self._return_type(routine.return_type)} {prefix}{self._symbol(routine)}({params})"

    def _render_optional_method_overloads(self, routine: Subroutine) -> list[str]:
        if routine.name in {"_初始化", "_销毁"}:
            return []
        parameters = list(named_declarations(routine.parameters))
        start = self._optional_parameter_start(parameters)
        if start >= len(parameters):
            return []
        lines: list[str] = []
        for count in range(start, len(parameters)):
            params = ", ".join(
                self._parameter_type(item) + " " + self._symbol(item) for item in parameters[:count]
            )
            signature = f"    {self._return_type(routine.return_type)} {self._symbol(routine)}({params})"
            lines.append(signature + " {")
            lines.extend(self._optional_overload_body(routine, count, indent="        "))
            lines.append("    }")
        return lines

    def _render_class_declaration(self, assembly: Assembly) -> list[str]:
        """类字段按值持有，基类用 public 继承保留易语言可见性。"""
        export = f"{self._api_macro} " if self._target_kind in {"shared", "module"} else ""
        from model.class_symbols import base_class_for

        base = base_class_for(self._program, assembly)
        inheritance = f" : public {self._assembly_symbol(base)}" if base is not None else ""
        lines = [f"class {export}{self._assembly_symbol(assembly)}{inheritance} {{", "public:"]
        for definition in named_declarations(assembly.type_definitions):
            lines.extend("    " + line for line in self._render_type_definition(definition))
        for variable in named_declarations(assembly.assembly_variables):
            storage = "static " if variable.is_static else ""
            initializer = "" if variable.is_static else self._declaration_initializer(variable)
            lines.append(f"    {storage}{self._variable_type(variable)} {self._symbol(variable)}{initializer};")
        for routine in named_declarations(assembly.subroutines):
            lines.append("    " + self._class_method_signature(assembly, routine) + ";")
            lines.extend(self._render_optional_method_overloads(routine))
        lines.extend(["};", ""])
        return lines

    def _add_object_expression_symbols(self, assembly: Assembly, routine: Subroutine) -> None:
        """按当前函数的对象类型展开成员路径，避免同名方法串到其他类。"""
        from model.class_symbols import (
            LIFECYCLE_METHODS,
            class_fields,
            class_for_type,
            class_methods,
            scope_variables,
        )

        def expand(path: str, cpp: str, target: Assembly, seen: frozenset[str]) -> None:
            if target.id in seen:
                return
            seen = seen | {target.id}
            for _owner, method in class_methods(self._program, target):
                if method.name not in LIFECYCLE_METHODS:
                    self._current_expression_symbols[f"{path}.{method.name}"] = f"{cpp}.{self._symbol(method)}"
            for _owner, member in class_fields(self._program, target):
                field_path, field_cpp = f"{path}.{member.name}", f"{cpp}.{self._symbol(member)}"
                self._current_expression_symbols[field_path] = field_cpp
                nested = class_for_type(self._program, member.type)
                if nested is not None and not member.is_array:
                    expand(field_path, field_cpp, nested, seen)

        objects: dict[str, str] = {}
        for path, variable in scope_variables(self._program, assembly, routine).items():
            cpp = self._symbol(variable)
            label = type_label(variable.type)
            if not variable.is_array and label in self._library_class_map:
                objects[path] = label
            owner = next((item for item in self._program.assemblies
                          if not item.is_class and any(
                              field.id == variable.id
                              for field in (*item.global_variables, *item.assembly_variables)
                          )), None)
            if owner is not None:
                cpp = f"{self._assembly_symbol(owner)}::{cpp}"
                if owner.id != assembly.id and isinstance(variable, Variable) and variable.is_static:
                    continue
            self._current_expression_symbols[path] = cpp
            if label == FONT_TYPE_NAME and not variable.is_array and self._data_type(variable.type) == FONT_CPP_TYPE:
                for font_member, (field, _, _) in FONT_MEMBERS.items():
                    self._current_expression_symbols[f"{path}.{font_member}"] = f"{cpp}.{field}"
            target = class_for_type(self._program, variable.type)
            if target is not None and not variable.is_array:
                expand(path, cpp, target, frozenset())

        # 易语言允许用基类名限定调用基类成员，如 zyJsonValue.取指针()。
        from model.class_symbols import base_class_for
        current: Assembly | None = assembly
        seen: set[str] = set()
        while current is not None and current.id not in seen:
            seen.add(current.id)
            current = base_class_for(self._program, current)
            if current is None:
                break
            for _owner, method in class_methods(self._program, current):
                if method.name not in LIFECYCLE_METHODS:
                    self._current_expression_symbols.setdefault(
                        f"{current.name}.{method.name}", f"this->{self._symbol(method)}"
                    )
            for _owner, member in class_fields(self._program, current):
                self._current_expression_symbols.setdefault(
                    f"{current.name}.{member.name}", f"this->{self._symbol(member)}"
                )
        self._current_library_objects = objects

    def _rewrite_typed_component_calls(self, value: str) -> str:
        if not self._typed_component_methods:
            return value
        for _ in range(64):
            target = next((
                call for call in reversed(extract_calls(value))
                if call.name in self._typed_component_methods
                and call.name.rpartition(".")[0] not in self._current_expression_symbols
            ), None)
            if target is None:
                break
            owner = target.name.rpartition(".")[0]
            method = self._typed_component_methods[target.name]
            if self._ui_framework == "win32":
                params = method.parameters
                supplied = target.arguments
                if ((not method.repeat_last_parameter and len(supplied) > len(params))
                        or any(not p.is_optional and (i >= len(supplied) or not supplied[i].strip())
                               for i, p in enumerate(params))):
                    self._library_diagnostics.append(f"{target.name} 的参数数量或必填参数不正确")
                    return value
            result = {
                "整数型": "call_integer", "逻辑型": "call_boolean", "文本型": "call_text",
                "整数型数组": "call_integer_array",
            }.get(method.return_display_type, "call_void")
            arguments = []
            for position, item in enumerate(target.arguments):
                parameter = method.parameters[position] if position < len(method.parameters) else (
                    method.parameters[-1] if method.repeat_last_parameter else None
                )
                argument = item.strip() or "nullptr"
                if parameter is not None and argument != "nullptr":
                    if parameter.type_name == "整数型":
                        argument = f"static_cast<int>({argument})"
                    elif parameter.type_name == "逻辑型":
                        argument = f"static_cast<bool>({argument})"
                arguments.append(f"sulang::component_bridge::argument({argument})")
            base = f"{self._cpp_string(owner)}, {self._cpp_string(method.key)}"
            replacement = (
                f"sulang::component_bridge::{result}({base}, "
                f"std::initializer_list<std::string>{{{', '.join(arguments)}}})"
            )
            value = value[:target.start] + replacement + value[target.end:]
        return value

    def _rewrite_library_object_calls(self, value: str) -> str:
        """把 对象.方法(参数) 改写为 C 导出函数(对象, 参数)。

        支持库类模块以句柄承载实例，IDE 侧声明类类型后无需显式传 self；
        这里在符号替换前注入句柄首参，嵌套调用同样按最内层优先处理。
        """
        if not self._current_library_objects:
            return value
        result = value
        # 每次只替换最内层（起始位置最靠后）的对象方法，再重新扫描，
        # 避免嵌套调用替换后外层偏移失效。
        for _ in range(64):
            target: tuple[CallExpression, LibraryClassMethod, str] | None = None
            for call in extract_calls(result):
                owner, dot, method_name = call.name.rpartition(".")
                if not dot:
                    continue
                class_name = self._current_library_objects.get(owner)
                info = self._library_class_map.get(class_name) if class_name else None
                method = info.method(method_name) if info is not None else None
                if method is None:
                    continue
                handle = self._current_expression_symbols.get(owner, owner)
                if target is None or call.start > target[0].start:
                    target = (call, method, handle)
            if target is None:
                return result
            call, method, handle = target
            arguments = ", ".join(call.arguments)
            replacement = (
                f"{method.symbol} ({handle}, {arguments})" if arguments
                else f"{method.symbol} ({handle})"
            )
            result = result[:call.start] + replacement + result[call.end:]
        return result

    def _render_flow_nodes(self, nodes: Iterable[FlowNode], indent: int = 1) -> list[str]:
        """渲染结构化流程，并在内存中记录源码行映射。"""
        result: list[str] = []
        pad = "    " * indent
        for node in nodes:
            statement = self._flow_statement_map.get(node.statement_id)
            if statement is not None:
                marker = self._source_marker(statement, pad)
                if marker:
                    result.append(marker)
            if isinstance(node, FlowInstruction):
                # FlowInstruction keeps the original Statement id/text for
                # source mapping.  Pass the Statement object through so
                # embedded C++ metadata and expression translation are
                # preserved; handing a raw string here used to raise an
                # AttributeError during generation.
                rendered = self._render_statement(statement) if statement is not None else f"// E: {node.text}"
                result.extend(f"{pad}{line}" for line in rendered.splitlines() or [""])
            elif isinstance(node, FlowWhile):
                result.append(f"{pad}while ({self._expression(node.condition, condition=True) or 'true'}) {{")
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                result.append(f"{pad}}}")
            elif isinstance(node, FlowDoWhile):
                result.append(f"{pad}do {{")
                result.extend(self._render_flow_nodes(node.body, indent + 1))
                condition = self._expression(node.condition, condition=True) or "true"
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
                if not node.value:
                    # 空返回：若函数声明了非 void 返回类型则填充默认值。
                    if self._current_return_type and self._current_return_type.name != "无返回值":
                        result.append(f"{pad}return {self._default_value(self._current_return_type)};")
                    else:
                        result.append(f"{pad}return;")
                else:
                    result.append(f"{pad}return {self._expression(node.value, condition=True)};")
            elif isinstance(node, FlowEnd):
                value = self._default_value(self._current_return_type) if self._current_return_type else ""
                result.append(f"{pad}return {value};" if value else f"{pad}return;")
            elif isinstance(node, FlowIf):
                result.extend(self._render_if_chain(node, indent))
            elif isinstance(node, FlowSwitch):
                result.extend(self._render_switch_chain(node, indent))
        return result

    def _render_switch_chain(self, node: FlowSwitch, indent: int) -> list[str]:
        """将判断链及可选默认分支转换为互斥的 C++ 条件分支。"""
        result: list[str] = []
        pad = "    " * indent
        branches = (node, *node.branches)
        for index, branch in enumerate(branches):
            if index:
                statement = self._flow_statement_map.get(branch.statement_id)
                if statement is not None:
                    result.append(self._source_marker(statement, pad))
            condition = self._expression(branch.condition, condition=True) or "true"
            keyword = "if" if index == 0 else "else if"
            result.append(f"{pad}{keyword} ({condition}) {{")
            result.extend(self._render_flow_nodes(branch.body, indent + 1))
            result.append(f"{pad}}}")
        if node.has_default:
            result.append(f"{pad}else {{")
            result.extend(self._render_flow_nodes(node.else_body, indent + 1))
            result.append(f"{pad}}}")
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
            condition = self._expression(current.condition, condition=True) or "true"
            if not first:
                statement = self._flow_statement_map.get(current.statement_id)
                if statement is not None:
                    result.append(self._source_marker(statement, pad))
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
        for index, parameter in enumerate(named_declarations(subroutine.parameters)):
            if parameter.is_by_ref:
                argument = f"su_arg_{index}"
                base = self._data_type(effective_value_type(parameter.type))
                storage_type = f"std::vector<{base}>" if parameter.is_array else base
                declarations.append(f"    {storage_type} {argument}{{}};")
                arguments.append(argument)
            else:
                arguments.append(self._default_value(parameter.type))
        call = f"{namespace}::{name}({', '.join(arguments)});"
        return "\n".join([
            "int main() {",
            "#if defined(_WIN32)",
            "    SetConsoleOutputCP(CP_UTF8);",
            "    SetConsoleCP(CP_UTF8);",
            "#endif",
            *declarations,
            f"    return {call}",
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
            if Path(file.relative_path).suffix.casefold() in {".c", ".cc", ".cpp", ".cxx", ".rc"}
        )
        target_line = "add_executable(${PROJECT_NAME}"
        if self._target_kind in {"static", "shared", "module"}:
            library_kind = {"static": "STATIC", "shared": "SHARED", "module": "SHARED"}[self._target_kind]
            target_line = f"add_library(${{PROJECT_NAME}} {library_kind}"
        elif self._subsystem == "windows":
            target_line = "add_executable(${PROJECT_NAME} WIN32"
        lines = [
            "cmake_minimum_required(VERSION 3.20)",
            f"project({self._target_name(program)} LANGUAGES C CXX RC)" if self._ui_framework == "dui"
            else f"project({self._target_name(program)} LANGUAGES CXX RC)" if self._ui_framework == "win32"
            else f"project({self._target_name(program)} LANGUAGES CXX)",
            "set(CMAKE_CXX_STANDARD 20)",
            "set(CMAKE_CXX_STANDARD_REQUIRED ON)",
            "",
            target_line,
            f"    {source_files}" if source_files else "",
            ")",
            'target_include_directories(${PROJECT_NAME} PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}")',
            'target_compile_options(${PROJECT_NAME} PRIVATE -fms-extensions)',
        ]
        if self._target_kind in {"shared", "module"}:
            lines.append(f"target_compile_definitions(${{PROJECT_NAME}} PRIVATE {self._building_macro})")
        if self._subsystem == "windows":
            lines.extend([
                "if(NOT WIN32)",
                '    message(FATAL_ERROR "This project requires a Windows target toolchain")',
                "endif()",
                "target_link_libraries(${PROJECT_NAME} PRIVATE user32)",
                "target_link_options(${PROJECT_NAME} PRIVATE -municode)",
            ])
        if self._ui_framework == "dui":
            ide_root = Path(__file__).resolve().parents[1]
            duilib_dir = self._cmake_path(ide_root / "third_party" / "duilib" / "DuiLib")
            sdk_include = self._cmake_path(ide_root / "lib" / "dui_sdk" / "include")
            lines.extend([
                "if(NOT MINGW OR NOT CMAKE_CXX_COMPILER_ID STREQUAL \"Clang\")",
                '    message(FATAL_ERROR "DUI projects require LLVM-MinGW")',
                "endif()",
                # 上游源码已统一为 UTF-8，与直接构建共用 LLVM 编译参数。
                f'file(GLOB_RECURSE SULANG_DUILIB_SOURCES CONFIGURE_DEPENDS "{duilib_dir}/*.cpp" "{duilib_dir}/*.c")',
                "add_library(sulang_duilib STATIC ${SULANG_DUILIB_SOURCES})",
                f'target_include_directories(sulang_duilib PUBLIC "{duilib_dir}")',
                "set_property(TARGET sulang_duilib PROPERTY CXX_STANDARD 17)",
                (
                    "target_compile_definitions(sulang_duilib PUBLIC UNICODE _UNICODE UILIB_STATIC "
                    "_HAS_STD_BYTE=0 _CRT_SECURE_NO_WARNINGS _WIN32_WINNT=0x0601)"
                ),
                f'target_include_directories(${{PROJECT_NAME}} PRIVATE "{duilib_dir}" "{sdk_include}")',
                "target_compile_options(sulang_duilib PRIVATE -fms-extensions -Wno-inconsistent-missing-override -Wno-nonportable-include-path -Wno-missing-declarations)",
                "target_compile_definitions(${PROJECT_NAME} PRIVATE UNICODE _UNICODE UILIB_STATIC _HAS_STD_BYTE=0)",
                (
                    "target_link_libraries(${PROJECT_NAME} PRIVATE sulang_duilib user32 gdi32 gdiplus comctl32 "
                    "ole32 oleaut32 uuid advapi32 shell32 shlwapi winmm msimg32 comdlg32 imm32 version)"
                ),
                'add_custom_command(TARGET ${PROJECT_NAME} POST_BUILD',
                '    COMMAND ${CMAKE_COMMAND} -E copy_if_different',
                '    "${CMAKE_CURRENT_SOURCE_DIR}/SuDuiWindow.xml"',
                '    "$<TARGET_FILE_DIR:${PROJECT_NAME}>/SuDuiWindow.xml")',
            ])
        if project_root and generated_root:
            try:
                relative_project_root = Path(
                    os.path.relpath(project_root, generated_root)
                ).as_posix()
            except ValueError:
                # Windows 跨盘符导出无法计算相对路径，使用绝对项目根仍可稳定构建。
                include_root = self._cmake_path(project_root)
            else:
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
                lines.append(f'add_subdirectory("{self._cmake_module_path(reference, reference.path, project_root)}")')
            elif reference.kind == "package" and reference.path:
                package = validate_package_name(reference.path)
                lines.append(f"find_package({package} CONFIG REQUIRED)")
            elif reference.kind == "include_directory" and reference.path:
                lines.append(
                    f'target_include_directories(${{PROJECT_NAME}} PRIVATE '
                    f'"{self._cmake_module_path(reference, reference.path, project_root)}")'
                )
            elif reference.kind == "source_directory" and reference.path:
                source_path = self._cmake_module_path(reference, reference.path, project_root)
                lines.append(f'file(GLOB_RECURSE EIDE_{self._ascii_token(reference.id)}_SOURCES CONFIGURE_DEPENDS "{source_path}/*.cpp")')
                lines.append(f'target_sources(${{PROJECT_NAME}} PRIVATE ${{EIDE_{self._ascii_token(reference.id)}_SOURCES}})')
            elif reference.kind in {
                "static_library", "dynamic_library", "module_library",
            } and reference.path:
                reference_path = Path(reference.path)
                if reference_path.suffix.casefold() in {
                    ".a", ".lib", ".dll", ".so", ".dylib",
                }:
                    lines.append(
                        f'target_link_libraries(${{PROJECT_NAME}} PRIVATE '
                        f'"{self._cmake_module_path(reference, reference.path, project_root)}")'
                    )
            if reference.sources:
                source_paths = "\n    ".join(
                    f'"{self._cmake_module_path(reference, source, project_root)}"'
                    for source in reference.sources
                )
                lines.append(
                    "target_sources(${PROJECT_NAME} PRIVATE\n"
                    f"    {source_paths}\n"
                    ")"
                )
            for include_dir in reference.include_dirs:
                lines.append(
                    f'target_include_directories(${{PROJECT_NAME}} PRIVATE '
                    f'"{self._cmake_module_path(reference, include_dir, project_root)}")'
                )
            for library_dir in reference.library_dirs:
                resolved_library_dir = self._cmake_module_path(reference, library_dir, project_root)
                if resolved_library_dir.replace("\\", "/").rstrip("/").endswith("/llvm-mingw"):
                    # 由目标指针位数选择归档，不能使用宿主系统位数。
                    lines.extend([
                        "if(CMAKE_SIZEOF_VOID_P EQUAL 8)",
                        f'    target_link_directories(${{PROJECT_NAME}} PRIVATE "{resolved_library_dir}/x64")',
                        "else()",
                        f'    target_link_directories(${{PROJECT_NAME}} PRIVATE "{resolved_library_dir}/Win32")',
                        "endif()",
                    ])
                    continue
                lines.append(
                    f'target_link_directories(${{PROJECT_NAME}} PRIVATE '
                    f'"{resolved_library_dir}")'
                )
            for definition in reference.compile_definitions:
                normalized = normalize_compile_definition(definition)
                lines.append(
                    "target_compile_definitions(${PROJECT_NAME} PRIVATE "
                    f"{self._cmake_argument(normalized)})"
                )
            if reference.libraries:
                libraries = " ".join(
                    self._cmake_library(reference, library, project_root)
                    for library in reference.libraries
                )
                lines.append(f"target_link_libraries(${{PROJECT_NAME}} PRIVATE {libraries})")
        return "\n".join(lines).rstrip() + "\n"

    def _data_type(self, data_type: DataType) -> str:
        label = type_label(data_type)
        if label in self.TYPE_MAP:
            return self.TYPE_MAP[label]
        if label in self._custom_type_map:
            return self._custom_type_map[label]
        if label == FONT_TYPE_NAME and self._ui_framework == "dui":
            return FONT_CPP_TYPE
        if label in self._library_type_map:
            return self._library_type_map[label]
        if data_type.is_custom and data_type.qualified_name:
            return self._custom_type_map.get(data_type.qualified_name, f"EideType_{self._ascii_token(data_type.qualified_name)}")
        return data_type.qualified_name or f"EideType_{self._ascii_token(data_type.name)}"

    def _return_type(self, data_type: DataType) -> str:
        """空返回类型按 C++ void 输出。"""
        return self._data_type(effective_return_type(data_type))

    def _api_prefix(self, subroutine: Subroutine) -> str:
        if not subroutine.is_public or self._target_kind not in {"shared", "module"}:
            return ""
        linkage = 'extern "C" ' if self._target_kind == "module" else ""
        return f"{linkage}{self._api_macro} "

    def _variable_type(self, variable: Variable) -> str:
        base = self._data_type(effective_value_type(variable.type))
        return f"std::vector<{base}>" if variable.is_array else base

    def _parameter_type(self, parameter) -> str:
        base = self._data_type(effective_value_type(parameter.type))
        if parameter.is_array:
            base = f"std::vector<{base}>"
        return f"{base}&" if parameter.is_by_ref else base

    def _library_object_guard_lines(self, variables, indent: str = "    ") -> list[str]:
        """声明即创建的库类变量配 RAII 守卫，函数（或程序）退出时自动释放句柄。

        数组变量无自动创建语义、静态变量随进程存活，守卫同样保持对应存储期；
        手动调用过 释放 的句柄由实例表 erase 语义保证二次释放安全。
        """
        lines: list[str] = []
        for variable in named_declarations(variables):
            info = self._library_class_map.get(type_label(variable.type))
            if info is None or not info.release_symbol or variable.is_array:
                continue
            storage = "static " if variable.is_static else ""
            symbol = self._symbol(variable)
            lines.append(
                f"{indent}{storage}const SuLangLibraryHandleGuard {symbol}_guard"
                f"{{ &{symbol}, &{info.release_symbol} }};"
            )
        return lines

    def _declaration_initializer(self, variable: Variable) -> str:
        """空类型声明按整数零初始化；支持库类声明即创建实例，可直接用 对象.方法。"""
        info = self._library_class_map.get(type_label(variable.type))
        if info is not None and info.create_symbol and not variable.is_array:
            return f" = {info.create_symbol}()"
        if not is_unspecified_type(variable.type):
            return ""
        return "{}" if variable.is_array else " = 0"

    def _default_value(self, data_type: DataType) -> str:
        value_type = self._data_type(effective_value_type(data_type))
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

    @staticmethod
    def _clean_source_line(text: str) -> str:
        """去掉易语言行尾注释，返回真正参与流程/代码生成的文本。"""
        value = text.strip()
        if value.startswith("'"):
            return ""
        if value.startswith(".'"):
            return ""
        quoted = False
        for index, character in enumerate(value):
            if character == '"':
                quoted = not quoted
            elif character == "'" and not quoted:
                return value[:index].strip()
        return value

    def _statement(self, text: str) -> str:
        stripped = self._clean_source_line(text)
        if not stripped:
            return f"// E: {text}" if text.strip() else ""
        if stripped.startswith("置入代码"):
            return f"// E: {text}"
        calls = extract_calls(stripped)
        if calls and calls[0].name in DEBUG_OUTPUT_COMMANDS and calls[0].start == 0:
            call = calls[0]
            trailing_comment = self._debug_output_trailing_comment(stripped[call.end:])
            # _clean_source_line 会先剥掉撇号注释，调试命令仍需从原文恢复。
            raw = text.strip()
            raw_calls = extract_calls(raw)
            if raw_calls and raw_calls[0].name == call.name and raw_calls[0].start == 0:
                raw_comment = self._debug_output_trailing_comment(raw[raw_calls[0].end:])
                if raw_comment is not None:
                    trailing_comment = raw_comment
            # 可选分号和行尾备注属于易源码调用的一部分，不能因此把
            # 调试命令降级成同名 C++ 调用；否则生成文件缺少运行时头文件。
            if trailing_comment is not None:
                if not self.debug_output:
                    return ""
                debug_statement = debug_output_statement(
                    call.name, [self._expression(argument) for argument in call.arguments],
                )
                if debug_statement and trailing_comment:
                    debug_statement += f" {trailing_comment}"
                return debug_statement
        if self._has_command_boundary(stripped, "返回"):
            value = self._unwrap_parentheses(stripped[len("返回"):].strip())
            if not value:
                # 返回空值时，若函数声明了非 void 返回类型则填充默认值。
                if self._current_return_type and self._current_return_type.name != "无返回值":
                    return f"return {self._default_value(self._current_return_type)};"
                return "return;"
            return f"return {self._expression(value, condition=True)};"
        if stripped.startswith("//"):
            return stripped
        bridge = self._component_bridge_statement(stripped)
        if bridge is not None:
            return bridge
        if stripped.startswith("#"):
            # 井号是支持库常量引用语法的一部分。单独一行常量虽然通常
            # 没有业务效果，也应生成合法 C++，而不能误当成预处理指令。
            converted_constant = self._expression(stripped)
            if converted_constant != stripped:
                return f"{converted_constant};"
            return stripped
        for prefix, function in (
            ("打印输出", "std::cout"),
            ("输出", "std::cout"),
            ("打印", "std::cout"),
        ):
            if self._has_command_boundary(stripped, prefix):
                value = self._unwrap_parentheses(stripped[len(prefix):].strip())
                return f"{function} << {self._expression(value)} << std::endl;"
        if self._has_command_boundary(stripped, "等待输入"):
            return 'std::cout << "按 Enter 键退出..." << std::endl; std::cin.get();'
        if "＝" in stripped or "=" in stripped:
            value = stripped.replace("＝", "=")
            return f"{self._expression(value)};"
        if self._looks_like_expression_statement(stripped):
            return f"{self._expression(stripped)};"
        # 易项目导入把“控件.属性 ＝ 值”改写成组件桥调用，已是合法 C++，原样输出。
        if stripped.startswith("sulang::component_bridge::") and stripped.endswith(";"):
            return stripped
        return f"// E: {text}"

    def _component_bridge_statement(self, text: str) -> str | None:
        """把易语言 ``控件.属性 ＝ 字面量`` 翻译成运行期组件桥调用。

        导入后的源码保留原句，翻译只发生在生成 C++ 时；控件名在窗口
        初始化时按设计期名称登记，运行期由名称查表。
        """
        match = re.match(
            r"^(?P<name>[^\s.＝=]+)\s*\.\s*(?P<prop>[^\s.＝=]+(?:\s*\.\s*[^\s.＝=]+)?)\s*[＝=](?![＝=])\s*(?P<value>.+?)\s*;?$",
            text,
        )
        if match is None:
            return None
        name = match.group("name")
        if name not in getattr(self, "_component_names", {}) or name in self._current_expression_symbols:
            return None
        raw_value = match.group("value").strip()
        prop = re.sub(r"\s*\.\s*", ".", match.group("prop"))
        quoted_name = self._cpp_string(name)
        interface = self._component_properties.get(f"{name}.{prop}")
        if (self._ui_framework == "win32" and self._component_names[name] in NONVISUAL_COMPONENT_KINDS
                and interface is None):
            self._library_diagnostics.append(f"非可视组件不支持该属性：{name}.{prop}")
            return f"// E: {text}"
        if (prop in {"标题", "内容", "文本"} and self._component_names[name] != "common_dialog"
                or interface == (name, "get_text")):
            # 右侧既可以是字面量，也可以是模块方法、变量等字符串表达式。
            # 字面量继续走 _cpp_string，避免中文引号被 _expression 当普通文本。
            if len(raw_value) >= 2 and raw_value[0] in "“\"" and raw_value[-1] in "”\"":
                text_value = self._cpp_string(raw_value[1:-1])
            else:
                text_value = self._expression(raw_value)
            return f"sulang::component_bridge::set_text({quoted_name}, {text_value});"
        if prop == "启用" or (
            prop in {"可见", "可视"} and self._component_names[name] not in NONVISUAL_COMPONENT_KINDS
        ):
            function = "set_visible" if prop in {"可见", "可视"} else "set_enabled"
            if raw_value in {"真", "假"}:
                bool_value = "true" if raw_value == "真" else "false"
            else:
                bool_value = self._expression(raw_value, condition=True)
            return f"sulang::component_bridge::{function}({quoted_name}, {bool_value});"
        if interface is not None:
            if self._ui_framework == "win32" and not self._native_runtime_property(interface[1]):
                self._library_diagnostics.append(f"{name}.{prop} 仅支持在设计器中设置")
                return f"// E: {text}"
            if interface[1] == "allow_multiline":
                diagnostic = f"{name}.是否允许多行在窗口创建时应用，请在窗体设计器设置"
                if diagnostic not in self._library_diagnostics:
                    self._library_diagnostics.append(diagnostic)
                return f"// E: {text}"
            typ = self._component_property_types.get(f"{name}.{prop}")
            key = self._cpp_string(interface[1])
            if interface[1] == CURSOR_PROPERTY:
                return f"sulang::component_bridge::set_mouse_pointer({quoted_name}, {self._expression(raw_value)});"
            if typ in {"文本型", "颜色型"}:
                value = self._expression(raw_value)
                return f"sulang::component_bridge::set_property_text({quoted_name}, {key}, {value});"
            if typ in {"文本型数组", "文本数组"}:
                return f"sulang::component_bridge::set_property_strings({quoted_name}, {self._expression(raw_value)});"
            if typ == "日期时间型":
                value = self._expression(raw_value)
                return f"sulang::component_bridge::set_property_date({quoted_name}, {key}, {value});"
            if typ == FONT_TYPE_NAME:
                value = self._expression(raw_value)
                return f"sulang::component_bridge::set_property_font({quoted_name}, {value});"
            if typ == "逻辑型":
                value = self._expression(raw_value, condition=True)
                return f"sulang::component_bridge::set_property_bool({quoted_name}, {key}, {value});"
            if interface[1] in RANGE_INTEGER_PROPERTIES or typ == "整数型":
                value = self._expression(raw_value)
                return f"sulang::component_bridge::set_range_value({quoted_name}, {key}, {value});"
        return None

    @staticmethod
    def _cpp_string(value: str) -> str:
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return f'"{escaped}"'

    @staticmethod
    def _has_command_boundary(value: str, command: str) -> bool:
        """只匹配完整系统命令，避免截断同前缀的支持库函数名。"""
        if not value.startswith(command):
            return False
        if len(value) == len(command):
            return True
        next_character = value[len(command)]
        return next_character.isspace() or next_character in "(（"

    @staticmethod
    def _debug_output_trailing_comment(value: str) -> str | None:
        """解析调试命令后的可选分号及易源码行尾备注。"""
        remaining = value
        comments: list[str] = []
        seen_semicolon = False
        while remaining:
            has_leading_space = remaining[:1].isspace()
            remaining = remaining.lstrip()
            if not remaining:
                break
            if remaining.startswith(";") and not seen_semicolon:
                seen_semicolon = True
                remaining = remaining[1:]
                continue
            if remaining.startswith("//"):
                comments.append(remaining)
                remaining = ""
                break
            if remaining.startswith("/*"):
                end = remaining.find("*/", 2)
                if end < 0:
                    return None
                comments.append(remaining[:end + 2])
                remaining = remaining[end + 2:]
                continue
            if remaining[0] not in {"'", "‘"} or not has_leading_space:
                return None
            closing = "’" if remaining[0] == "‘" else "'"
            escaped = False
            for character in remaining[1:]:
                if escaped:
                    escaped = False
                elif character == "\\" and closing == "'":
                    escaped = True
                elif character == closing:
                    return None
            comments.append(f"//{remaining[1:]}")
            remaining = ""
        return " ".join(comments)

    @staticmethod
    def _looks_like_expression_statement(value: str) -> bool:
        """判断一行是否为普通函数调用，避免把支持库调用降级为注释。"""
        return re.match(
            r"^[\u4e00-\u9fffA-Za-z_][\u4e00-\u9fffA-Za-z0-9_.]*\s*[（(]",
            value,
        ) is not None

    def _expression(self, value: str, *, condition: bool = False) -> str:
        # SuLang string literals may use Chinese quotation marks. Normalize
        # only the delimiters so user text such as the welcome message keeps
        # its full-width punctuation and Markdown emphasis unchanged.
        stripped = value.strip()
        if len(stripped) >= 2 and stripped.startswith("“") and stripped.endswith("”"):
            return self._escape_windows_path_literals(
                '"' + stripped[1:-1].replace('"', '\\"') + '"',
            )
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
        converted = self._escape_windows_path_literals(converted)
        # 参数分隔符只在字符串外规范化，保留字符串中的原始中文标点。
        converted = self._normalize_expression_punctuation(converted)
        converted = self._rewrite_library_object_calls(converted)
        converted = self._rewrite_typed_component_calls(converted)
        # 项目与支持库声明优先于旧版内置函数兼容转换，避免用户定义的
        # “相加”“取整”等同名函数被提前改写为 C++ 运算表达式。
        converted = self._replace_expression_symbols(converted)
        converted = self._translate_system_calls(converted)
        converted = self._normalize_empty_arguments(converted)
        converted = self._simplify_boolean_select(converted)
        converted = self._qualify_array_literals(converted)
        converted = self._normalize_empty_array_conditions(converted)
        converted = translate_system_keywords(converted)
        converted = self._simplify_boolean_select(converted)
        converted = self._qualify_array_literals(converted)
        converted = self._wrap_text_concatenation(converted)
        if condition:
            # 易源码条件使用单个“＝”表示比较；赋值语句仍由调用方单独处理。
            converted = self._normalize_condition_equality(converted)
            converted = self._normalize_empty_array_conditions(converted)
        return self._normalize_argument_spacing(converted)

    @staticmethod
    def _escape_windows_path_literals(value: str) -> str:
        """让易源码中的单反斜杠 Windows 绝对路径安全进入 C++ 字符串。"""
        def replace(match: re.Match[str]) -> str:
            content = match.group()[1:-1]
            drive_path = _RE_DRIVE_PATH.match(content) is not None
            unc_path = content.startswith("\\\\")
            if not drive_path and not unc_path:
                return match.group()
            if unc_path:
                # UNC 前缀保留两个分隔符；其余连续反斜杠兼容旧版双写法。
                content = "\\\\" + re.sub(r"\\+", r"\\", content.lstrip("\\"))
            else:
                content = re.sub(r"\\+", r"\\", content)
            return '"' + content.replace("\\", "\\\\") + '"'

        return _RE_STRING_LITERAL.sub(replace, value)

    @staticmethod
    def _normalize_condition_equality(value: str) -> str:
        """只把字符串外的单等号转换为条件比较符。"""
        result: list[str] = []
        quote = ""
        escaped = False
        for index, character in enumerate(value):
            if quote:
                result.append(character)
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == quote:
                    quote = ""
                continue
            if character in {'"', "'"}:
                quote = character
                result.append(character)
                continue
            previous = value[index - 1] if index else ""
            following = value[index + 1] if index + 1 < len(value) else ""
            if character == "=" and previous not in "=!<>" and following != "=":
                result.append("==")
            else:
                result.append(character)
        return "".join(result)

    @staticmethod
    def _normalize_expression_punctuation(value: str) -> str:
        """把表达式中的全角逗号转换为 C++ 逗号，字符串内容保持不变。"""
        result: list[str] = []
        quote: str | None = None
        escaped = False
        for character in value:
            if quote is not None:
                result.append(character)
                if escaped:
                    escaped = False
                elif character == "\\" and quote in {'"', "'"}:
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'"}:
                quote = character
            result.append({
                "，": ",",
                "≤": "<=",
                "≥": ">=",
                "≠": "!=",
                "≡": "==",
                "≈": "==",
                "＜": "<",
                "＞": ">",
                "＋": "+",
                "－": "-",
                "×": "*",
                "÷": "/",
                "％": "%",
            }.get(character, character))
        return "".join(result)

    @staticmethod
    def _normalize_argument_spacing(value: str) -> str:
        """统一生成代码中的逗号空格，字符串字面量内容保持不变。"""
        result: list[str] = []
        quote: str | None = None
        escaped = False
        for index, character in enumerate(value):
            if quote is not None:
                result.append(character)
                if escaped:
                    escaped = False
                elif character == "\\" and quote in {'"', "'"}:
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'"}:
                quote = character
                result.append(character)
                continue
            if character == ",":
                result.append(",")
                tail = value[index + 1:]
                if tail and not tail[0].isspace() and tail[0] not in ")]}":
                    result.append(" ")
                continue
            result.append(character)
        return "".join(result)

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
        array_commands = {"重定义数组", "清除数组"}
        functions = {"取绝对值": "std::abs", "取整": "std::floor", "绝对取整": "std::trunc",
                     "求次方": "std::pow", "求平方根": "std::sqrt",
                     "求正弦": "std::sin", "求余弦": "std::cos", "求正切": "std::tan",
                     "求反正切": "std::atan", "求自然对数": "std::log", "求反对数": "std::exp",
                     "四舍五入": "std::round", "取符号": "((({0}) > 0) - (({0}) < 0))",
                     "是否运算正确": "std::isfinite", "取随机数": "std::rand",
                     "是否为空": "CoreIsEmpty",
                     "整除": "", "合并整数": "", "合并短整数": ""}

        array_commands = {"重定义数组", "清除数组", "加入成员", "取数组成员数"}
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

        pattern = _RE_FUNCTION_CALL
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
                if close is not None and match.group(1) in binary | unary | functions.keys() | array_commands:
                    candidate = (match, close); break
            if candidate is None:
                return value
            match, close = candidate
            name, args = match.group(1), split_args(value[match.end():close])
            if name == "整除" and len(args) >= 2:
                replacement = f"(static_cast<long long>(std::floor(({args[0]}) / ({args[1]}))))"
            elif name == "重定义数组" and len(args) >= 3:
                replacement = f"CoreResizeArray({args[0]}, static_cast<std::size_t>({args[2]}))"
            elif name == "清除数组" and args:
                replacement = f"({args[0]}.clear())"
            elif name == "加入成员" and len(args) >= 2:
                replacement = f"({args[0]}.push_back({args[1]}))"
            elif name == "取数组成员数" and args:
                replacement = f"({args[0]}.size())"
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

    @staticmethod
    def _normalize_empty_arguments(value: str) -> str:
        """易语言允许省略中间参数，C++ 里补 0 占位（跳过字符串）。"""
        pattern = _RE_MISSING_ARGS

        def replace(segment: str) -> str:
            previous = None
            while previous != segment:
                previous = segment
                segment = pattern.sub(
                    lambda match: "(0," if match.group(1) else ", 0", segment
                )
            return segment

        parts = re.split(r'("(?:\\.|[^"\\])*")', value)
        return "".join(part if part.startswith('"') else replace(part) for part in parts)

    @staticmethod
    def _wrap_text_concatenation(value: str) -> str:
        """文本字面量参与 + 连接时转成 std::string，避免指针相加。"""
        return _RE_STRING_CONCAT.sub(lambda match: f"std::string({match.group(1)}) +", value)

    @staticmethod
    def _simplify_boolean_select(value: str) -> str:
        """把选择(条件, 假, 真)还原成 bool 表达式。"""
        pattern = re.compile(
            r"CoreSelect\s*\(([^,()]+(?:\s*\([^()]*\))?)\s*,\s*(true|false)\s*,\s*(true|false)\s*\)"
        )

        def replace(match: re.Match[str]) -> str:
            condition, yes, no = match.group(1), match.group(2), match.group(3)
            condition = _RE_DOUBLE_EQUAL.sub("==", condition)
            if yes == no:
                return yes
            return f"({condition})" if yes == "true" else f"(!({condition}))"

        return pattern.sub(replace, value)

    @staticmethod
    def _qualify_array_literals(value: str) -> str:
        """把 { 1, 2 } 形式的字节集字面量补上 C++ 容器类型。"""
        pattern = _RE_BYTE_SET_LITERAL
        prefix = "std::vector<std::uint8_t>"

        def replace(match: re.Match[str]) -> str:
            before = value[:match.start()]
            if before.endswith((prefix, "std::initializer_list<std::string>")):
                return match.group()
            return prefix + match.group()

        return pattern.sub(replace, value)

    @staticmethod
    def _normalize_empty_array_conditions(value: str) -> str:
        """把“变量 ≠ { }” / “变量 = { }”改写为容器判空。"""
        pattern = re.compile(
            r"([A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\]|\.[A-Za-z_][A-Za-z0-9_]*)*)\s*(==|!=)\s*\{\s*\}"
        )
        def replace(match: re.Match[str]) -> str:
            operand, operator = match.group(1), match.group(2)
            return f"{operand}.empty()" if operator == "==" else f"(!{operand}.empty())"
        return pattern.sub(replace, value)

    @staticmethod
    @lru_cache(maxsize=512)
    def _symbol_pattern(names: frozenset[str]) -> re.Pattern[str]:
        """按符号名集合缓存已排序、已编译的替换正则。

        表达式符号替换在生成过程中对每个表达式都会调用；符号名集合在同一次
        生成里高度稳定，但原实现每次都重新排序并编译正则，占生成耗时相当
        比例。缓存只依赖键集合，替换值仍取自调用时的 ``replacements``，因此
        符号映射值变化不会影响正确性。使用带上限的 LRU 避免跨项目长期运行
        时缓存无界增长。
        """
        pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
        return re.compile(rf"(?<![\w.])(?:{pattern})(?![\w])")

    def _replace_expression_symbols(self, value: str) -> str:
        replacements = {
            **getattr(self, "_library_constant_map", {}),
            **getattr(self, "_project_constant_map", {}),
            **getattr(self, "_resource_symbol_map", {}),
            **getattr(self, "_library_symbol_map", {}),
            **self._qualified_subroutine_symbols,
            **getattr(self, "_module_subroutine_symbols", {}),
            **self._current_expression_symbols,
        }
        if not (replacements or self._component_properties or self._component_methods or self._dll_call_pattern):
            return value
        symbol_regex = self._symbol_pattern(frozenset(replacements)) if replacements else None
        parts: list[str] = []
        buffer: list[str] = []
        quote: str | None = None
        escaped = False

        def flush() -> None:
            if not buffer:
                return
            segment = "".join(buffer)
            if self._dll_call_pattern is not None:
                segment = self._replace_dll_calls(segment, symbol_regex, replacements)
            elif symbol_regex is not None:
                segment = symbol_regex.sub(lambda match: replacements[match.group()], segment)
            if self._component_properties or self._component_methods:
                segment = self._rewrite_component_access(segment)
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

    def _replace_dll_calls(
        self, segment: str, symbol_regex: re.Pattern[str] | None, replacements: dict[str, str],
    ) -> str:
        """仅替换调用名，避免随后替换生成的 DLL 桥命名空间。"""
        pattern = self._dll_call_pattern
        if pattern is None:
            return segment
        parts: list[str] = []
        position = 0
        for match in pattern.finditer(segment):
            name = match.group()
            if name in self._current_expression_symbols or name in self._module_subroutine_symbols:
                continue
            before = segment[position:match.start()]
            if symbol_regex is not None:
                before = symbol_regex.sub(lambda item: replacements[item.group()], before)
            parts.extend((before, self._dll_call_symbols[name.casefold()]))
            position = match.end()
        tail = segment[position:]
        if symbol_regex is not None:
            tail = symbol_regex.sub(lambda item: replacements[item.group()], tail)
        parts.append(tail)
        return "".join(parts)

    @staticmethod
    def _native_runtime_property(key: str) -> bool:
        return key in {
            "get_text", "get_enabled", "get_visible", "left", "top", "width", "height",
            "disabled", "checked", "read_only", "focused", "max_length", "items", "current_index",
            "minimum", "maximum", "value", "date", "image", "file_name", "interval",
            CURSOR_PROPERTY, "tag", "url", "tab_stop", "tab_order", "font_size", "font_family", "font_bold", "font_italic",
            "selection_start", "selection_length", "selected_text", "title", "filter", "initial_directory",
            "default_extension",
        }

    def _rewrite_component_access(self, value: str) -> str:
        """此方法只处理字符串外的片段；同名局部变量优先。"""
        def replace(match: re.Match[str]) -> str:
            owner, member, call = match.groups()
            if owner in self._current_expression_symbols:
                return match.group()
            key = f"{owner}." + re.sub(r"\s*\.\s*", ".", member)
            interface = (self._component_methods if call else self._component_properties).get(key)
            if (self._ui_framework == "win32" and owner in self._component_names
                    and (interface is None or (not call and not self._native_runtime_property(interface[1])))):
                self._library_diagnostics.append(f"原生组件不支持该运行时接口：{key}")
                return match.group()
            if interface is None:
                return match.group()
            name, symbol = interface
            if call:
                return f"sulang::component_bridge::call_method({self._cpp_string(name)}, {self._cpp_string(symbol)})"
            typ = self._component_property_types.get(key)
            if symbol == CURSOR_PROPERTY:
                return f"sulang::component_bridge::get_mouse_pointer({self._cpp_string(name)})"
            if typ == FONT_TYPE_NAME:
                return f"sulang::component_bridge::get_property_font({self._cpp_string(name)})"
            if typ == "日期时间型":
                return f"sulang::component_bridge::get_property_date({self._cpp_string(name)}, {self._cpp_string(symbol)})"
            if typ in {"文本型", "颜色型", "逻辑型"}:
                getter = "get_property_bool" if typ == "逻辑型" else "get_property_text"
                return f"sulang::component_bridge::{getter}({self._cpp_string(name)}, {self._cpp_string(symbol)})"
            if typ in {"文本型数组", "文本数组"}:
                return f"sulang::component_bridge::get_property_strings({self._cpp_string(name)})"
            if symbol in RANGE_INTEGER_PROPERTIES or typ == "整数型":
                return f"sulang::component_bridge::get_range_value({self._cpp_string(name)}, {self._cpp_string(symbol)})"
            return f"sulang::component_bridge::{symbol}({self._cpp_string(name)})"

        return re.sub(
            r"(?<![\w.])([^\W\d]\w*)\s*\.\s*(字体(?:\s*\.\s*[^\W\d]\w*)?|[^\W\d]\w*)"
            r"(\s*\(\s*\))?(?!\w|\s*\()",
            replace, value,
        )

    def _render_dll_commands(self, program: Program) -> list[str]:
        return render_dll_bridges(dll_signatures(program), self._cpp_string, self._library_diagnostics)

    def _build_project_constant_map(self, program: Program) -> dict[str, str]:
        """把 ``#常量名`` 展开为 C++ 字面量；支持库常量优先保留原映射。"""
        result: dict[str, str] = {}
        for constant in named_declarations(program.constants):
            name = constant.name.strip()
            if not name:
                continue
            value = str(constant.value or "").strip()
            if re.fullmatch(r"<文本长度:\s*\d+>", value):
                self._library_diagnostics.append(f"工程常量未还原正文：{name}")
                continue
            alias = f"#{name}"
            literal = self._project_constant_literal(value)
            existing = self._library_constant_map.get(alias)
            if existing is not None and existing != literal:
                self._library_diagnostics.append(
                    f"工程常量与支持库常量同名：{alias} -> {existing}/{literal}"
                )
                continue
            result[alias] = literal
        return result

    def _project_constant_literal(self, value: str) -> str:
        """按易语言常量值的常见形态生成 C++ 字面量。"""
        if not value:
            return '""'
        if re.fullmatch(r"-?\d+", value):
            return f"{value}LL"
        if re.fullmatch(r"-?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?", value):
            return value
        if value in {"真", "假"}:
            return "true" if value == "真" else "false"
        if len(value) >= 2 and value[0] in {'"', "'"} and value[-1] == value[0]:
            return value
        if value.startswith("#"):
            return getattr(self, "_library_constant_map", {}).get(value, value)
        return self._cpp_string(value)

    def _build_resource_symbol_map(self, program: Program) -> dict[str, str]:
        """把井号资源引用转换为资源脚本使用的纯 ID。"""
        result: dict[str, str] = {}
        for resource in named_declarations(program.resources):
            resource_id = str(resource.resource_id).strip().removeprefix("#")
            if not resource_id:
                continue
            for name in resource_reference_names(resource):
                alias = f"#{name}"
                existing = result.get(alias) or self._library_constant_map.get(alias)
                if existing is not None and existing != resource_id:
                    self._library_diagnostics.append(
                        f"井号引用名称冲突：{alias} -> {existing}/{resource_id}"
                    )
                    continue
                result[alias] = resource_id
        return result

    def _build_library_symbol_map(self, program: Program, project_root: Path | None) -> dict[str, str]:
        """将支持库显示名称、限定名称映射到头文件英文代码名称。"""
        result: dict[str, str] = {}
        self._library_constant_map = {}
        self._library_type_map = {}
        self._library_header_symbols = {}
        self._library_class_map = {}
        self._current_library_objects = {}
        from modules.header_parser import HeaderParser
        parser = HeaderParser()
        self._library_class_map = library_class_map(load_library_classes(program, project_root))
        for reference in program.module_references:
            if not reference.enabled:
                continue
            qualifiers = [item for item in (reference.name, reference.module_id) if item]
            for class_name, info in self._library_class_map.items():
                if not info.handle:
                    continue
                self._register_library_type(class_name, info.handle)
                for qualifier in qualifiers:
                    self._register_library_type(f"{qualifier}.{class_name}", info.handle)

        def register(alias: str, symbol: str, *, constant: bool = False) -> None:
            alias = alias.strip()
            if not alias or alias == symbol:
                return
            target = self._library_constant_map if constant else result
            source_alias = f"#{alias}" if constant else alias
            existing = target.get(source_alias)
            if existing is not None and existing != symbol:
                self._library_diagnostics.append(
                    f"支持库符号名称冲突：{source_alias} -> {existing}/{symbol}"
                )
                return
            target[source_alias] = symbol

        for reference in program.module_references:
            if not reference.enabled:
                continue
            qualifiers = [item for item in (reference.name, reference.module_id) if item]
            for header in reference.headers:
                path = resolve_reference_header(reference.path, header, project_root)
                include_name = self._module_header_include(reference, header, project_root)
                if path is None:
                    self._library_diagnostics.append(f"支持库头文件不存在：{header}（{reference.name}）")
                    continue
                try:
                    symbols = parser.parse_file(path)
                except (OSError, ValueError, UnicodeError) as error:
                    self._library_diagnostics.append(
                        f"支持库头文件解析失败：{path}（{reference.name}）：{error}"
                    )
                    continue
                items: Iterable[LibraryFunction | LibraryType | LibraryConstant] = chain(
                    symbols.functions,
                    symbols.types,
                    symbols.constants,
                )
                for item in items:
                    if include_name:
                        self._library_header_symbols.setdefault(include_name, set()).add(item.name)
                    is_constant = isinstance(item, LibraryConstant)
                    is_type = isinstance(item, LibraryType)
                    if item.display_name and item.display_name != item.name:
                        register(item.display_name, item.name, constant=is_constant)
                    if is_type:
                        for alias in (item.name, item.display_name):
                            if alias:
                                self._register_library_type(alias, item.name)
                    if is_constant:
                        # 英文常量名同样必须通过井号引用；注册自身名称用于
                        # 将“#英文名”规范化为合法的 C++ 常量标识符。
                        self._library_constant_map.setdefault(f"#{item.name}", item.name)
                    for qualifier in qualifiers:
                        if item.display_name:
                            register(
                                f"{qualifier}.{item.display_name}",
                                item.name,
                                constant=is_constant,
                            )
                            if is_type:
                                self._register_library_type(
                                    f"{qualifier}.{item.display_name}",
                                    item.name,
                                )
                        register(
                            f"{qualifier}.{item.name}",
                            item.name,
                            constant=is_constant,
                        )
                        if is_type:
                            self._register_library_type(
                                f"{qualifier}.{item.name}",
                                item.name,
                            )
        return result

    def _register_library_type(self, alias: str, symbol: str) -> None:
        """注册支持库类型的源码名称，并报告跨头文件重名。"""
        alias = alias.strip()
        if not alias:
            return
        existing = self._library_type_map.get(alias)
        if existing is not None and existing != symbol:
            self._library_diagnostics.append(
                f"支持库类型名称冲突：{alias} -> {existing}/{symbol}"
            )
            return
        self._library_type_map[alias] = symbol

    def _required_library_includes(self, content: str) -> list[str]:
        """返回当前 C++ 内容实际使用的支持库头文件。"""
        searchable = self._strip_cpp_literals_and_comments(content)
        return [
            f'#include "{include_name}"'
            for include_name, symbols in self._library_header_symbols.items()
            if any(self._contains_cpp_symbol(searchable, symbol) for symbol in symbols)
        ]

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
            if assembly.is_class:
                result[assembly.name] = namespace
            for definition in named_declarations(assembly.type_definitions):
                name = self._symbol(definition)
                result[f"{assembly.name}.{definition.name}"] = f"{namespace}::{name}"
                result.setdefault(definition.name, f"{namespace}::{name}")
        return result

    @staticmethod
    def _find_startup(program: Program) -> tuple[Assembly, Subroutine] | None:
        if is_window_project(program):
            return None
        candidates = startup_candidates(program)
        if len(candidates) != 1 or not has_startup_type(candidates[0][1]):
            return None
        return candidates[0]

    def target_name(self, program: Program) -> str:
        """返回 C++ 符号层的稳定 ASCII 标识（namespace / 宏 / CMake project）。

        构建层、插件与其他调用方应使用本方法，而非私有的 ``_target_name``。
        """
        # 构建产物名继续使用稳定 ASCII 标识，避免 Windows 调试器处理中文路径失败；
        # 预览与构建源码的内部符号策略由生成上下文分别决定。
        return self._short_symbol(program.id)

    @staticmethod
    def artifact_name(program_name: str) -> str:
        """返回构建产物（.exe / .dll / .lib）的安全文件名。

        与 :meth:`target_name` 不同——后者服务于 C++ 符号层（namespace、宏），
        要求稳定 ASCII；本方法服务于最终发布的二进制文件名，直接用项目名，
        但会把 Windows 禁止的字符和控制字符替换为下划线，空值回退到 ``su_project``。

        Args:
            program_name: Program.name，可能是中文或包含特殊字符。

        Returns:
            可直接拼扩展名的安全文件名（不含扩展名）。
        """
        name = str(program_name or "").strip()
        if not name:
            return "su_project"
        # Windows 禁止的字符: \ / : * ? " < > | 以及 0x00-0x1F 控制字符
        forbidden = frozenset('\\/:*?"<>|')
        cleaned = "".join(
            "_" if ch in forbidden or ord(ch) < 32 else ch
            for ch in name
        )
        cleaned = cleaned.rstrip(". ")  # Windows 末尾 . 和空格也不行
        return cleaned or "su_project"

    def _target_name(self, program: Program) -> str:
        """兼容旧调用点；新代码请使用 :meth:`target_name`。"""
        return self.target_name(program)

    @staticmethod
    def _code_file_ids_for_assembly(program: Program, assembly_id: str) -> set[str]:
        return {
            code_file.id
            for code_file in program.code_files
            if code_file.file_kind == "code" and assembly_id in code_file.assembly_ids
        }

    def _assembly_symbol(self, assembly: Assembly) -> str:
        return self._assembly_names.get(assembly.id, self._identifier(assembly.name, "程序集"))

    def _symbol(self, node) -> str:
        return self._symbol_names.get(node.id, self._identifier(node.name, "符号"))

    @staticmethod
    def _ascii_token(value: str) -> str:
        token = _RE_TOKEN_SANITIZE.sub("_", value.strip())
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
        cleaned = "".join(character if (character == "_" or character.isalnum()) else "_" for character in value.strip())
        if not cleaned:
            cleaned = fallback
        if cleaned[0].isdigit():
            cleaned = f"{fallback}_{cleaned}"
        if cleaned in CppGenerator.CPP_KEYWORDS:
            cleaned += "_"
        return cleaned

    @classmethod
    def _readable_identifier(cls, value: str, fallback: str, used: set[str]) -> str:
        """返回可读且唯一的 C++ 标识符，不使用 ID 哈希。"""
        base = cls._identifier(value, fallback)
        candidate = base
        index = 2
        while candidate in used:
            candidate = f"{base}_{index}"
            index += 1
        used.add(candidate)
        return candidate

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
