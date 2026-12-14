from __future__ import annotations

import csv
import re
from collections.abc import Sequence
from copy import copy
from typing import ClassVar, Literal, TypeAlias, overload

from model.ast import (
    Assembly,
    Constant,
    CppEmbed,
    DataType,
    Parameter,
    Program,
    SourcePosition,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.data_types import (
    effective_return_type,
    effective_value_type,
    type_label,
)
from model.declarations import named_declarations
from model.flow_commands import (
    flow_command_key,
    flow_command_spec,
)
from model.resources import (
    RESOURCE_DIRECTIVE_KINDS,
    ProjectResource,
    normalize_resource_kind,
)
from modules.code_punctuation import normalize_code_spacing
from modules.core_syntax import (
    canonical_flow_command,
    normalize_flow_command_line,
)

TableRow: TypeAlias = Assembly | Subroutine | Parameter | Variable | TypeDefinition | Statement | ProjectResource | Constant

# 易模块解包后会在声明末尾追加内部定位标记，例如
# ``_-@M<程序集_Json>``、``_-@S<JsonDoc_Create>``。它不是用户备注，
# 解析时必须忽略，否则真实模块会被判为“不支持的程序集标志”。
_INTERNAL_DECLARATION_MARKER = re.compile(r"^_-@[A-Za-z]+<.*>$")


def _is_internal_declaration_marker(value: str) -> bool:
    return bool(_INTERNAL_DECLARATION_MARKER.match(re.sub(r"\s+", "", value)))


def _parse_assembly_flags(flags: list[str], is_class: bool) -> tuple[bool, str, list[str]]:
    """分离易工程声明中的类身份、基类和保留标志。"""
    base_class = ""
    extra_flags: list[str] = []
    for flag in flags:
        if not flag or flag in {"类", "公开", "文档"}:
            continue
        if _is_internal_declaration_marker(flag):
            continue
        if flag.startswith("<") and flag.endswith(">"):
            is_class = True
            continue
        if not base_class:
            base_class = flag
            is_class = True
        else:
            extra_flags.append(flag)
    return is_class, base_class, extra_flags


class SourceSerializer:
    """Serialize and parse the stable, human-readable SuLang source format."""

    VERSION_LINE = ".版本 2"
    CPP_BEGIN = "#嵌入C开始"
    CPP_END = "#嵌入C结束"
    LEGACY_CPP_BEGIN = ".嵌入C++ 开始"
    LEGACY_CPP_END = ".嵌入C++ 结束"
    CPP_BEGIN_MARKERS = (CPP_BEGIN, LEGACY_CPP_BEGIN)
    CPP_END_MARKERS = (CPP_END, LEGACY_CPP_END)
    LEGACY_STATEMENT_DIRECTIVE_PREFIXES = (
        ".判断尾", ".选择", ".数组循环", ".继续循环",
    )
    CPP_HEADER = "// SuLang source v1"
    CPP_TO_SULANG_TYPES: ClassVar[dict[str, str]] = {
        "void": "无返回值", "bool": "逻辑型", "char": "字节型", "std::uint8_t": "字节型",
        "short": "短整数型", "int16_t": "短整数型", "int": "整数型", "long": "长整数型",
        "long long": "长整数型", "float": "小数型", "double": "小数型",
        "long double": "双精度小数型", "std::string": "文本型", "string": "文本型",
        "std::vector<std::uint8_t>": "字节集",
    }
    SULANG_TO_CPP_TYPES: ClassVar[dict[str, str]] = {
        value: key for key, value in CPP_TO_SULANG_TYPES.items()
        if key not in {"char", "int16_t", "float", "long", "string"}
    }

    def deserialize_code_file(self, source: str, file_name: str | None = None) -> Program:
        parsed = self.deserialize(source)
        if file_name:
            parsed.metadata["source_file"] = file_name
        return parsed

    def serialize(self, program: Program) -> str:
        """按当前易源码格式序列化完整项目。

        ``source_format=cpp`` 是早期 ``// SuLang source v1`` 存储格式留下的
        兼容标记，只能用于识别旧输入，不能再改变 IDE 的易源码输出。
        """
        lines = [self.VERSION_LINE, f".项目 {program.name}"]
        if program.description:
            lines.append(f".说明 {program.description}")
        embed_by_first_assembly: dict[str, list[CppEmbed]] = {}
        for code_file in program.code_files:
            if code_file.assembly_ids:
                embed_by_first_assembly[code_file.assembly_ids[0]] = code_file.cpp_embeds
        for assembly in program.assemblies:
            lines.extend(self._serialize_assembly_lines(assembly))
            embeds = embed_by_first_assembly.get(assembly.id, [])
            if embeds:
                lines.append("")
                lines.extend(self._serialize_cpp_embeds(embeds))
        return "\n".join(lines) + "\n"

    def serialize_code_file(self, program: Program, code_file_id: str) -> str:
        """按当前易源码格式序列化一个代码文件。"""
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        if code_file.file_kind == "resources":
            return self.serialize_resource_file(program)
        assembly_ids = set(code_file.assembly_ids)
        assemblies = [assembly for assembly in program.assemblies if assembly.id in assembly_ids]
        if not assemblies:
            if code_file.file_kind in {"globals", "types"}:
                return f"{self.VERSION_LINE}\n"
            raise ValueError(f"代码文件没有可序列化的程序集：{code_file.name}")
        # 项目名称由 .suproj 清单保存；函数文件保留程序集归属，工程级
        # 声明文件只保存对应声明，避免重复写入项目结构信息。
        lines = [self.VERSION_LINE]
        if code_file.file_kind == "globals":
            declarations = [
                line
                for assembly in assemblies
                for line in self._serialize_global_file_lines(assembly)
            ]
            if declarations:
                lines.extend(("", *declarations))
        elif code_file.file_kind == "types":
            declarations = [
                line
                for assembly in assemblies
                for line in self._serialize_type_file_lines(assembly)
            ]
            if declarations:
                lines.extend(("", *declarations))
        else:
            for assembly in assemblies:
                if program.metadata.get("split_declaration_files"):
                    lines.extend(self._serialize_code_file_lines(assembly))
                else:
                    lines.extend(self._serialize_assembly_lines(assembly))
        if code_file.cpp_embeds:
            lines.append("")
            lines.extend(self._serialize_cpp_embeds(code_file.cpp_embeds))
        return "\n".join(lines) + "\n"

    def serialize_resource_file(self, program: Program) -> str:
        """序列化独立资源源码文件。"""
        lines = [self.VERSION_LINE]
        if program.resources:
            lines.append("")
        for resource in program.resources:
            lines.append(self._resource_line(resource))
        return "\n".join(lines) + "\n"

    def _serialize_global_file_lines(self, assembly: Assembly) -> list[str]:
        return [self._global_variable_line(variable) for variable in assembly.global_variables]

    def _serialize_type_file_lines(self, assembly: Assembly) -> list[str]:
        lines: list[str] = []
        for definition in assembly.type_definitions:
            lines.append(self._type_definition_line(definition))
            for member in definition.members:
                lines.append(self._variable_line(".成员", member))
        return lines

    def _serialize_code_file_lines(self, assembly: Assembly) -> list[str]:
        """序列化拆分项目中的函数文件，不重复写入声明文件内容。"""
        lines = ["", self._assembly_line(assembly)]
        for variable in assembly.assembly_variables:
            lines.append(self._variable_line(
                ".类成员" if assembly.is_class else ".程序集变量", variable,
            ))
        for routine in assembly.subroutines:
            lines.append("")
            lines.extend(self.serialize_subroutine_lines(routine))
        return lines

    def statement_line_ranges(self, program: Program, code_file_id: str) -> dict[str, tuple[int, int]]:
        """Return serialized source line ranges for statements in one code file.

        The mapping is calculated from the same serializer output used for the
        editor/build pipeline, so it stays correct after table edits and does
        not depend on stale ``Statement.source_position`` metadata.
        """
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        # 只有代码文件包含可执行语句。全局变量、数据类型和资源文件可能
        # 复用同一程序集 ID，但不能把其中的语句行范围当作断点源码位置。
        if code_file.file_kind != "code":
            return {}
        assembly_ids = set(code_file.assembly_ids)
        assembly_lines = (
            self._serialize_code_file_lines
            if code_file.file_kind == "code" and program.metadata.get("split_declaration_files")
            else self._serialize_assembly_lines
        )
        routine_lines = self.serialize_subroutine_lines
        ranges: dict[str, tuple[int, int]] = {}
        next_line = 2
        for assembly in program.assemblies:
            if assembly.id not in assembly_ids:
                continue
            header = copy(assembly)
            header.subroutines = []
            next_line += len(assembly_lines(header))
            for routine in assembly.subroutines:
                next_line += 1  # Blank separator before each routine.
                declaration = copy(routine)
                declaration.statements = []
                next_line += len(routine_lines(declaration))
                if routine.statements:
                    next_line += 1  # 声明区与第一条正文之间的固定空行。
                for statement in routine.statements:
                    count = self.statement_source(statement).count("\n") + 1
                    ranges[statement.id] = (next_line, next_line + count - 1)
                    next_line += count
        return ranges

    def serialize_cpp(self, program: Program) -> str:
        """仅用于导入兼容测试的旧版伪 C++ 存储格式。"""
        lines = [self.CPP_HEADER, f"// project: {program.name}"]
        embeds_by_assembly = {
            assembly_id: code_file.cpp_embeds
            for code_file in program.code_files
            for assembly_id in code_file.assembly_ids
        }
        for assembly in program.assemblies:
            lines.extend(self._serialize_cpp_assembly_lines(assembly))
            embeds = embeds_by_assembly.get(assembly.id, [])
            if embeds:
                lines.append("")
                lines.extend(self._serialize_cpp_embeds(embeds))
        return "\n".join(lines) + "\n"

    def serialize_cpp_code_file(self, program: Program, code_file_id: str) -> str:
        """显式生成旧版单文件格式；IDE 页面和项目保存不得调用。"""
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        assembly_ids = set(code_file.assembly_ids)
        assemblies = [assembly for assembly in program.assemblies if assembly.id in assembly_ids]
        if not assemblies:
            raise ValueError(f"代码文件没有可序列化的程序集：{code_file.name}")
        lines = [self.CPP_HEADER, f"// project: {program.name}"]
        for assembly in assemblies:
            lines.extend(self._serialize_cpp_assembly_lines(assembly))
        if code_file.cpp_embeds:
            lines.append("")
            lines.extend(self._serialize_cpp_embeds(code_file.cpp_embeds))
        return "\n".join(lines) + "\n"

    def _serialize_cpp_assembly_lines(self, assembly: Assembly) -> list[str]:
        lines = ["", f"namespace {assembly.name} {{"]
        for variable in named_declarations(assembly.global_variables):
            lines.append(f"    {self._cpp_variable_declaration(variable)};" + self._remark(variable.remark))
        for definition in named_declarations(assembly.type_definitions):
            lines.append("")
            lines.append(f"    {('class' if definition.kind == 'class' else 'struct')} {definition.name} {{")
            for member in named_declarations(definition.members):
                lines.append(f"        {self._cpp_variable_declaration(member)};" + self._remark(member.remark))
            lines.append("    };")
        for routine in named_declarations(assembly.subroutines):
            lines.append("")
            lines.extend(self._serialize_cpp_subroutine_lines(routine))
        lines.append("}")
        return lines

    def _serialize_cpp_subroutine_lines(self, subroutine: Subroutine) -> list[str]:
        parameters = ", ".join(self._cpp_parameter(parameter) for parameter in named_declarations(subroutine.parameters))
        comment = self._cpp_subroutine_comment(subroutine)
        lines = [f"    {self._cpp_type(effective_return_type(subroutine.return_type))} {subroutine.name}({parameters}) {{{comment}"]
        for variable in named_declarations(subroutine.variables):
            lines.append(f"        {self._cpp_variable_declaration(variable)};" + self._remark(variable.remark))
        for statement in subroutine.statements:
            for source_line in self._statement_lines(statement):
                lines.append(f"        {source_line}")
        lines.append("    }")
        return lines

    def _cpp_parameter(self, parameter: Parameter) -> str:
        prefix = "const " if parameter.is_nullable else ""
        reference = "&" if parameter.is_by_ref else ""
        array = "[]" if parameter.is_array else ""
        return f"{prefix}{self._cpp_type(effective_value_type(parameter.type))}{reference} {parameter.name}{array}"

    def _cpp_variable_declaration(self, variable: Variable) -> str:
        prefix = "static " if variable.is_static else ""
        array = "[]" if variable.is_array else ""
        return f"{prefix}{self._cpp_type(effective_value_type(variable.type))} {variable.name}{array}"

    def _cpp_subroutine_comment(self, subroutine: Subroutine) -> str:
        values = (["公开"] if subroutine.is_public else []) + ([subroutine.remark] if subroutine.remark else [])
        return f"  // {'；'.join(values)}" if values else ""

    def _cpp_type(self, data_type: DataType) -> str:
        return self.SULANG_TO_CPP_TYPES.get(type_label(data_type), type_label(data_type))

    def _serialize_cpp_embeds(self, embeds: list[CppEmbed]) -> list[str]:
        lines: list[str] = []
        for embed in embeds:
            if embed.mode == "file":
                line = f".嵌入C++文件 {embed.path}"
                if embed.name:
                    line += f"  // {embed.name}"
                lines.append(line)
                continue
            title = f" {embed.name}" if embed.name else ""
            lines.append(f"{self.CPP_BEGIN}{title}".rstrip())
            if embed.content:
                lines.extend(embed.content.splitlines())
            lines.append(self.CPP_END)
        return lines

    def _serialize_assembly_lines(self, assembly: Assembly) -> list[str]:
        lines = ["", self._assembly_line(assembly)]
        for variable in assembly.assembly_variables:
            lines.append(self._variable_line(
                ".类成员" if assembly.is_class else ".程序集变量", variable,
            ))
        for variable in assembly.global_variables:
            lines.append(self._global_variable_line(variable))
        for type_definition in assembly.type_definitions:
            lines.append(self._type_definition_line(type_definition, include_default_kind=True))
            for member in type_definition.members:
                lines.append(self._variable_line(".成员", member))
        for subroutine in assembly.subroutines:
            lines.append("")
            lines.extend(self.serialize_subroutine_lines(subroutine))
        return lines

    def _assembly_line(self, assembly: Assembly) -> str:
        """类标记与基类显式保存，删除生命周期方法后仍保留继承语义。"""
        directive = ".类模块" if assembly.is_class else ".程序集"
        base = f", {assembly.base_class.strip()}" if assembly.is_class and assembly.base_class.strip() else ""
        return f"{directive} {assembly.name}{base}" + self._remark(assembly.remark)

    def serialize_subroutine(
        self,
        subroutine: Subroutine,
        assembly_name: str | None = None,
        *,
        is_class: bool = False,
    ) -> str:
        lines = []
        if assembly_name:
            directive = ".类模块" if is_class else ".程序集"
            lines.append(f"{directive} {assembly_name}")
            lines.append("")
        lines.extend(self.serialize_subroutine_lines(subroutine))
        return "\n".join(lines) + "\n"

    def serialize_subroutine_lines(self, subroutine: Subroutine) -> list[str]:
        signature = [subroutine.name]
        return_type = type_label(subroutine.return_type)
        if return_type:
            signature.append(return_type)
        if subroutine.is_public:
            signature.append("公开")
        lines = [f".子程序 {', '.join(signature)}" + self._remark(subroutine.remark)]
        for parameter in subroutine.parameters:
            flags = [type_label(parameter.type)] if type_label(parameter.type) else []
            if parameter.is_by_ref:
                flags.append("参考")
            if parameter.is_nullable:
                flags.append("可空")
            if parameter.is_array:
                flags.append("数组")
            suffix = f", {', '.join(flags)}" if flags else ""
            lines.append(f".参数 {parameter.name}{suffix}" + self._remark(parameter.remark))
        for variable in subroutine.variables:
            lines.append(self._variable_line(".局部变量", variable))
        if subroutine.statements:
            lines.append("")
            lines.extend(self._serialize_body_lines(subroutine.statements))
        return lines

    def serialize_table_rows(
        self, section: str, rows: Sequence[object], *, is_class: bool = False,
    ) -> str:
        """把表格选中行序列化为可再次粘贴的易源码。"""
        lines: list[str] = []
        for row in rows:
            if section == "assembly" and isinstance(row, Assembly):
                lines.append(self._assembly_line(row))
            elif section == "declaration" and isinstance(row, Subroutine):
                signature = [row.name]
                return_type = type_label(row.return_type)
                if return_type:
                    signature.append(return_type)
                if row.is_public:
                    signature.append("公开")
                lines.append(f".子程序 {', '.join(signature)}" + self._remark(row.remark))
            elif section == "parameters" and isinstance(row, Parameter):
                flags = [type_label(row.type)] if type_label(row.type) else []
                if row.is_by_ref:
                    flags.append("参考")
                if row.is_nullable:
                    flags.append("可空")
                if row.is_array:
                    flags.append("数组")
                suffix = f", {', '.join(flags)}" if flags else ""
                lines.append(f".参数 {row.name}{suffix}" + self._remark(row.remark))
            elif section == "variables" and isinstance(row, Variable):
                lines.append(self._variable_line(".局部变量", row))
            elif section == "global_variables" and isinstance(row, Variable):
                lines.append(self._global_variable_line(row))
            elif section == "assembly_variables" and isinstance(row, Variable):
                lines.append(self._variable_line(".类成员" if is_class else ".程序集变量", row))
            elif section == "members" and isinstance(row, Variable):
                lines.append(self._variable_line(".成员", row))
            elif section == "type_definitions" and isinstance(row, TypeDefinition):
                lines.append(self._type_definition_line(row))
                lines.extend(self.serialize_table_rows("members", row.members).splitlines())
            elif section == "resources" and isinstance(row, ProjectResource):
                lines.append(self._resource_line(row))
            elif section == "constants" and isinstance(row, Constant):
                value = row.value.strip()
                if not (
                    len(value) >= 2
                    and value[0] in {'"', "“"}
                    and value[-1] in {'"', "”"}
                ):
                    value = f'"{value}"'
                slots = [row.name, value]
                if row.is_public:
                    slots.append("公开")
                if row.remark:
                    slots.append(row.remark)
                lines.append(".常量 " + ", ".join(slots))
            elif section == "statements" and isinstance(row, Statement):
                lines.extend(self.statement_source(row).split("\n"))
            else:
                raise ValueError(f"表格区域 {section} 包含不兼容的行")
        return "\n".join(lines)

    @overload
    def deserialize_table_rows(
        self, section: Literal["type_definitions"], source: str, *, is_class: bool = False,
    ) -> list[TypeDefinition]: ...

    @overload
    def deserialize_table_rows(
        self, section: str, source: str, *, is_class: bool = False,
    ) -> Sequence[TableRow]: ...

    def deserialize_table_rows(
        self, section: str, source: str, *, is_class: bool = False,
    ) -> Sequence[TableRow]:
        """按目标表格解析易源码，禁止把其他声明误写入当前区域。"""
        lines = self._source_lines(source)
        if section == "statements":
            source_lines = [
                raw_line for raw_line in lines
                if raw_line.strip() != self.VERSION_LINE
            ]
            if not source_lines or not any(line.strip() for line in source_lines):
                raise ValueError("粘贴内容中没有可用的代码行")
            return self.deserialize_statements("\n".join(source_lines))
        meaningful = [
            (line_number, raw_line.strip())
            for line_number, raw_line in enumerate(lines, 1)
            if raw_line.strip() and raw_line.strip() != self.VERSION_LINE
        ]
        if not meaningful:
            raise ValueError("粘贴内容中没有可用的易源码行")

        directives = {
            "assembly": (".程序集", ".类模块"),
            "declaration": ".子程序",
            "parameters": ".参数",
            "variables": ".局部变量",
            "global_variables": ".全局变量",
            "assembly_variables": ".类成员" if is_class else ".程序集变量",
            "type_definitions": ".数据类型",
            "members": ".成员",
            "constants": ".常量",
        }
        if section == "resources":
            parsed_resources: list[ProjectResource] = []
            for line_number, stripped in meaningful:
                value, remark = self._split_remark(stripped)
                directive, _, content = value.partition(" ")
                if directive == ".资源":
                    parsed_resources.append(self._parse_resource_declaration(
                        content.strip(), remark, line_number, directive
                    ))
                    continue
                kind = RESOURCE_DIRECTIVE_KINDS.get(directive[1:] if directive.startswith(".") else "")
                if kind is None:
                    raise ValueError(f"第 {line_number} 行：当前资源表不能粘贴 {directive or '普通代码'}")
                parsed_resources.append(self._parse_resource_declaration(
                    content.strip(), remark, line_number, directive, kind
                ))
            return parsed_resources
        allowed = directives.get(section)
        if allowed is None:
            raise ValueError(f"不支持的表格区域：{section}")
        expected = allowed[0] if isinstance(allowed, tuple) else allowed
        allowed_directives = set(allowed) if isinstance(allowed, tuple) else {allowed}

        parsed: list[TableRow] = []
        current_type: TypeDefinition | None = None
        for line_number, stripped in meaningful:
            value, remark = self._split_remark(stripped)
            directive = value.split(maxsplit=1)[0]
            content = value[len(directive):].strip()
            if section == "type_definitions" and directive == ".成员":
                if current_type is None:
                    raise ValueError(f"第 {line_number} 行：.成员 前缺少 .数据类型 声明")
                current_type.members.append(
                    self._parse_member_declaration(content, remark, line_number)
                )
                continue
            if directive not in allowed_directives:
                raise ValueError(
                    f"第 {line_number} 行：当前{expected[1:]}表不能粘贴 {directive or '普通代码'}"
                )
            if section == "assembly":
                if not content:
                    raise ValueError(f"第 {line_number} 行：程序集名称不能为空")
                fields = [value.strip() for value in content.split(",")]
                is_class = directive == ".类模块" or "类" in fields[1:]
                is_class, base_class, _extra = _parse_assembly_flags(fields[1:], is_class)
                node: TableRow = Assembly(
                    name=fields[0],
                    remark=remark,
                    is_class=is_class,
                    base_class=base_class,
                )
            elif section == "declaration":
                node = self._parse_subroutine_declaration(content, remark, line_number)
            elif section == "parameters":
                node = self._parse_parameter_declaration(content, remark, line_number)
            elif section == "variables":
                node = self._parse_variable_declaration(content, remark, line_number)
            elif section == "global_variables":
                node = self._parse_optional_variable_declaration(
                    content, remark, line_number, ".全局变量"
                )
            elif section == "assembly_variables":
                node = self._parse_optional_typed_declaration(
                    ".成员", content, remark, line_number
                )
            elif section == "members":
                node = self._parse_member_declaration(content, remark, line_number)
            elif section == "constants":
                node = self._parse_constant_declaration(content, remark, line_number)
            else:
                node = self._parse_type_definition(content, remark, line_number)
                current_type = node
            parsed.append(node)
        if section in {"assembly", "declaration"} and len(parsed) != 1:
            raise ValueError(f"{expected[1:]}表一次只能粘贴一条声明")
        return parsed

    def deserialize(self, source: str) -> Program:
        if self._looks_like_cpp_source(source):
            return self.deserialize_cpp(source)
        program = Program(name="未命名项目")
        current_assembly: Assembly | None = None
        current_subroutine: Subroutine | None = None
        current_type: TypeDefinition | None = None
        cpp_embeds: list[CppEmbed] = []
        cpp_embeds_by_assembly: dict[str, list[CppEmbed]] = {}
        current_cpp: CppEmbed | None = None
        current_cpp_assembly_id: str | None = None
        current_cpp_subroutine: Subroutine | None = None
        current_cpp_file_scope = False
        resources: list[ProjectResource] = []
        subroutine_body_started = False
        subroutine_variable_started = False
        subroutine_separator_consumed = False
        source_lines = self._source_lines(source)

        for line_index, raw_line in enumerate(source_lines):
            preserved = raw_line.rstrip("\r\n")
            line = preserved.strip()
            if current_cpp is not None:
                if line in self.CPP_END_MARKERS:
                    owner_subroutine = current_cpp_subroutine
                    file_scope_embed = current_cpp_file_scope
                    if owner_subroutine is not None and not file_scope_embed:
                        owner_subroutine.statements.append(
                            Statement(
                                kind="cpp_embed",
                                text=f"{self.CPP_BEGIN} {current_cpp.name}".rstrip(),
                                metadata={"cpp_embed": current_cpp.to_dict()},
                            )
                        )
                    else:
                        cpp_embeds.append(current_cpp)
                        if current_cpp_assembly_id:
                            cpp_embeds_by_assembly.setdefault(current_cpp_assembly_id, []).append(current_cpp)
                    current_cpp = None
                    current_cpp_assembly_id = None
                    current_cpp_subroutine = None
                    current_cpp_file_scope = False
                    if owner_subroutine is not None and not file_scope_embed:
                        subroutine_body_started = True
                else:
                    current_cpp.content += ("\n" if current_cpp.content else "") + preserved
                continue
            if not line:
                # 序列化只在下一个结构声明前插入一行分隔。仅消费紧邻
                # 声明的这一行，其前面的连续空行仍属于当前子程序正文。
                next_line = source_lines[line_index + 1].strip() if line_index + 1 < len(source_lines) else ""
                if current_subroutine is not None:
                    if not subroutine_body_started and not subroutine_separator_consumed:
                        subroutine_separator_consumed = True
                        continue
                    if self._is_structural_separator(next_line):
                        continue
                if current_subroutine is not None:
                    current_subroutine.statements.append(Statement(kind="raw", text=preserved,
                                                                   source_position=SourcePosition(line_index + 1, 1)))
                continue
            if line == self.VERSION_LINE:
                continue
            if line.startswith(".'"):
                # e-packager 会把部分原生流程指令保留为「.' 判断循环首…」
                # 形式的注释行；按整行注释接收，避免整页导入失败。
                if current_subroutine is not None:
                    current_subroutine.statements.append(Statement(
                        kind="raw",
                        text=preserved,
                        source_position=SourcePosition(line_index + 1, 1),
                    ))
                    subroutine_body_started = True
                continue
            cpp_begin = next((marker for marker in self.CPP_BEGIN_MARKERS if line.startswith(marker)), None)
            if cpp_begin is not None:
                name = line[len(cpp_begin):].strip()
                current_cpp = CppEmbed(name=name or "NativeCode")
                current_cpp_assembly_id = current_assembly.id if current_assembly is not None else None
                current_cpp_subroutine = current_subroutine
                current_cpp_file_scope = current_subroutine is not None and line_index > 0 and not source_lines[line_index - 1].strip()
                current_type = None
                continue
            if line.startswith(".嵌入C++文件 "):
                path, remark = self._split_remark(line[len(".嵌入C++文件 "):].strip())
                embed = CppEmbed(name=remark or path, mode="file", path=path)
                cpp_embeds.append(embed)
                if current_assembly is not None:
                    cpp_embeds_by_assembly.setdefault(current_assembly.id, []).append(embed)
                current_subroutine = None
                current_type = None
                continue
            line, remark = self._split_remark(line)
            if line.startswith(".项目 "):
                program.name = line[4:].strip()
                continue
            if line.startswith(".说明 "):
                program.description = line[4:].strip()
                continue
            resource_directive = next((
                name for name in RESOURCE_DIRECTIVE_KINDS
                if line == f".{name}" or line.startswith(f".{name} ")
            ), None)
            if resource_directive is not None:
                value = line[len(resource_directive) + 2:].strip()
                resources.append(self._parse_resource_declaration(
                    value, remark, line_index + 1, f".{resource_directive}",
                    RESOURCE_DIRECTIVE_KINDS[resource_directive],
                ))
                current_assembly = None
                current_subroutine = None
                current_type = None
                continue
            if line.startswith(".资源 "):
                resources.append(self._parse_resource_declaration(
                    line[4:].strip(), remark, line_index + 1, ".资源"
                ))
                current_assembly = None
                current_subroutine = None
                current_type = None
                continue
            if line.startswith((".程序集 ", ".类模块 ")):
                is_class_directive = line.startswith(".类模块 ")
                prefix_length = len(".类模块") if is_class_directive else len(".程序集")
                fields = [value.strip() for value in line[prefix_length:].split(",")]
                name = fields[0]
                if not name:
                    raise ValueError(f"第 {line_index + 1} 行：名称不能为空")
                flags = fields[1:]
                is_class = is_class_directive or any(
                    flag in {"类", "<对象>", "公开", "文档"} for flag in flags
                )
                is_class, base_class, extra_flags = _parse_assembly_flags(flags, is_class)
                if extra_flags:
                    note = "程序集标志：" + "、".join(extra_flags)
                    remark = f"{remark}；{note}" if remark else note
                current_assembly = Assembly(
                    name=name,
                    remark=remark,
                    is_class=is_class,
                    base_class=base_class,
                )
                program.assemblies.append(current_assembly)
                current_subroutine = None
                current_type = None
                subroutine_body_started = False
                subroutine_variable_started = False
                subroutine_separator_consumed = False
                continue
            if line == ".数据类型" or line.startswith(".数据类型 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                value = line[6:].strip()
                current_type = self._parse_type_definition(value, remark, line_index + 1)
                current_assembly.type_definitions.append(current_type)
                current_subroutine = None
                subroutine_body_started = False
                subroutine_variable_started = False
                continue
            if (line == ".成员" or line.startswith(".成员 ")) and current_type is not None:
                current_type.members.append(self._parse_member_declaration(line[4:].strip(), remark, line_index + 1))
                continue
            if line == ".程序集变量" or line.startswith(".程序集变量 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                # 兼容类功能初版：旧类文件使用“.程序集 类名, 类”并把
                # 实例成员写成“.程序集变量”。重新保存时统一迁移为“.类成员”。
                current_assembly.assembly_variables.append(self._parse_optional_typed_declaration(
                    ".成员", line[len(".程序集变量"):].strip(), remark, line_index + 1,
                ))
                current_subroutine = None
                current_type = None
                continue
            if line == ".类成员" or line.startswith(".类成员 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                if not current_assembly.is_class:
                    raise ValueError(f"第 {line_index + 1} 行：.类成员 只能写在 .类模块 中")
                current_assembly.assembly_variables.append(self._parse_optional_typed_declaration(
                    ".成员", line[len(".类成员"):].strip(), remark, line_index + 1,
                ))
                current_subroutine = None
                current_type = None
                continue
            if line == ".全局变量" or line.startswith(".全局变量 "):
                current_assembly = self._ensure_assembly(program, current_assembly)
                current_assembly.global_variables.append(
                    self._parse_optional_variable_declaration(
                        line[6:].strip(), remark, line_index + 1, ".全局变量",
                    )
                )
                current_subroutine = None
                current_type = None
                subroutine_body_started = False
                subroutine_variable_started = False
                subroutine_separator_consumed = False
                continue
            if line == ".子程序" or line.startswith(".子程序 "):
                if current_subroutine is not None and line_index > 0 and source_lines[line_index - 1].strip():
                    raise ValueError("子程序声明之间必须使用空行分隔")
                current_assembly = self._ensure_assembly(program, current_assembly)
                current_subroutine = self._parse_subroutine_declaration(line[4:].strip(), remark, line_index + 1)
                current_assembly.subroutines.append(current_subroutine)
                current_type = None
                subroutine_body_started = False
                subroutine_variable_started = False
                subroutine_separator_consumed = False
                continue
            if (line == ".参数" or line.startswith(".参数 ")) and current_subroutine:
                if subroutine_body_started or subroutine_variable_started:
                    raise ValueError(f"第 {line_index + 1} 行：声明顺序应为子程序、参数、局部变量、代码")
                current_subroutine.parameters.append(self._parse_parameter_declaration(line[4:].strip(), remark, line_index + 1))
                continue
            if (line == ".局部变量" or line.startswith(".局部变量 ")) and current_subroutine:
                if subroutine_body_started:
                    raise ValueError(f"第 {line_index + 1} 行：声明顺序应为子程序、参数、局部变量、代码")
                current_subroutine.variables.append(self._parse_variable_declaration(line[6:].strip(), remark, line_index + 1))
                subroutine_variable_started = True
                continue
            if current_subroutine:
                if line.startswith(".") and not self._is_statement_directive(line):
                    raise ValueError(f"不支持的子程序指令：{line}")
                current_subroutine.statements.append(Statement(kind=self._statement_kind(line), text=preserved,
                                                               source_position=SourcePosition(line_index + 1, 1)))
                subroutine_body_started = True
                continue
            raise ValueError(f"不支持或位置错误的源码内容：{line}")

        if current_cpp is not None:
            raise ValueError("C++ 嵌入区块缺少 #嵌入C结束")
        if not program.assemblies:
            program.assemblies.append(Assembly())
        program.metadata["cpp_embeds"] = [item.to_dict() for item in cpp_embeds]
        program.resources = resources
        program.ensure_code_files()
        for code_file in program.code_files:
            embeds: list[CppEmbed] = []
            for assembly_id in code_file.assembly_ids:
                embeds.extend(cpp_embeds_by_assembly.get(assembly_id, []))
            if embeds:
                code_file.cpp_embeds = embeds
        if cpp_embeds and program.code_files and not any(item.cpp_embeds for item in program.code_files):
            program.code_files[0].cpp_embeds = cpp_embeds
        return program

    def deserialize_cpp(self, source: str) -> Program:
        program = Program(name="未命名项目")
        current_assembly: Assembly | None = None
        current_type: TypeDefinition | None = None
        current_subroutine: Subroutine | None = None
        current_cpp: CppEmbed | None = None
        current_cpp_subroutine: Subroutine | None = None
        body_started = False
        brace_depth = 0
        source_lines = source.replace("\r\n", "\n").replace("\r", "\n").splitlines()
        for line_number, raw_line in enumerate(source_lines, 1):
            preserved = raw_line
            stripped = preserved.strip()
            if current_cpp is not None:
                if stripped in self.CPP_END_MARKERS:
                    if current_cpp_subroutine is not None:
                        current_cpp_subroutine.statements.append(Statement(
                            kind="cpp_embed",
                            text=f"{self.CPP_BEGIN} {current_cpp.name}".rstrip(),
                            metadata={"cpp_embed": current_cpp.to_dict()},
                            source_position=SourcePosition(line_number, 1),
                        ))
                    else:
                        program.metadata.setdefault("cpp_embeds", []).append(current_cpp.to_dict())
                    current_cpp = None
                    current_cpp_subroutine = None
                else:
                    current_cpp.content += ("\n" if current_cpp.content else "") + preserved
                continue
            if not stripped or stripped.startswith("//"):
                if current_subroutine is not None:
                    # 正文的空行和整行注释是用户内容；只移除序列化添加的
                    # 八个空格，保留原有缩进和行尾空白，也不统计注释里的括号。
                    body_text = preserved.removeprefix("        ")
                    current_subroutine.statements.append(Statement(
                        kind="raw", text=body_text,
                        source_position=SourcePosition(line_number, 1),
                    ))
                elif stripped.startswith("// project:"):
                    program.name = stripped.split(":", 1)[1].strip() or program.name
                continue
            cpp_begin = next((marker for marker in self.CPP_BEGIN_MARKERS if stripped.startswith(marker)), None)
            if cpp_begin is not None:
                current_cpp = CppEmbed(name=stripped[len(cpp_begin):].strip() or "NativeCode")
                current_cpp_subroutine = current_subroutine
                continue
            if current_subroutine is not None:
                if self._is_cpp_closing_line(stripped) and brace_depth == 1:
                    current_subroutine = None
                    body_started = False
                    brace_depth = 1
                    continue
                if not body_started:
                    declaration = self._parse_cpp_variable_line(stripped, line_number)
                    if declaration is not None:
                        current_subroutine.variables.append(declaration)
                        continue
                body_started = True
                body_text = preserved.removeprefix("        ")
                current_subroutine.statements.append(Statement(
                    kind=self._statement_kind(stripped), text=body_text,
                    source_position=SourcePosition(line_number, 1),
                ))
                brace_depth += self._cpp_brace_delta(preserved)
                continue
            if current_type is not None:
                if self._is_cpp_closing_line(stripped, allow_semicolon=True):
                    current_type = None
                    continue
                member = self._parse_cpp_variable_line(stripped, line_number)
                if member is None:
                    raise ValueError(f"第 {line_number} 行：结构体成员声明无效")
                current_type.members.append(member)
                continue
            namespace_match = re.fullmatch(r"namespace\s+([^\s{]+)\s*\{", stripped)
            if namespace_match:
                current_assembly = Assembly(name=namespace_match.group(1))
                program.assemblies.append(current_assembly)
                brace_depth = 1
                continue
            if self._is_cpp_closing_line(stripped) and current_assembly is not None:
                current_assembly = None
                continue
            if current_assembly is None:
                continue
            type_match = re.fullmatch(r"(struct|class)\s+([^\s{]+)\s*\{", stripped)
            if type_match:
                current_type = TypeDefinition(name=type_match.group(2), kind=type_match.group(1))
                current_assembly.type_definitions.append(current_type)
                continue
            function_match = re.fullmatch(
                r"(.+?)\s+([^\s(]+)\s*\((.*?)\)\s*\{(?:\s*//\s*(.*))?", stripped
            )
            if function_match:
                return_type = self._cpp_data_type(function_match.group(1).strip(), True)
                is_public, remark = self._parse_cpp_subroutine_comment(function_match.group(4) or "")
                routine = Subroutine(
                    name=function_match.group(2), return_type=return_type,
                    is_public=is_public,
                    remark=remark,
                )
                routine.parameters = self._parse_cpp_parameters(function_match.group(3), line_number)
                current_assembly.subroutines.append(routine)
                current_subroutine = routine
                body_started = False
                brace_depth = 1
                continue
            variable = self._parse_cpp_variable_line(stripped, line_number)
            if variable is not None:
                current_assembly.global_variables.append(variable)
                continue
            raise ValueError(f"第 {line_number} 行：无法解析 C++ 声明：{stripped}")
        if current_cpp is not None:
            raise ValueError("C++ 嵌入区块缺少 #嵌入C结束")
        if current_subroutine is not None or current_type is not None or current_assembly is not None:
            raise ValueError("C++ 源码存在未闭合的函数、类型或命名空间")
        if not program.assemblies:
            raise ValueError("C++ 源码中没有 namespace 程序集")
        program.metadata["source_format"] = "cpp"
        program.ensure_code_files()
        embeds = program.metadata.get("cpp_embeds", [])
        if embeds and program.code_files:
            program.code_files[0].cpp_embeds = [CppEmbed.from_dict(item) for item in embeds]
        return program

    def _parse_cpp_parameters(self, value: str, line_number: int) -> list[Parameter]:
        if not value.strip():
            return []
        result = []
        for item in self._split_cpp_parameters(value, line_number):
            declaration = item.strip()
            is_array = declaration.endswith("[]")
            if is_array:
                declaration = declaration[:-2].rstrip()
            match = re.fullmatch(r"(.+?)\s+([^\s]+)", declaration)
            if not match:
                raise ValueError(f"第 {line_number} 行：参数声明无效：{item.strip()}")
            type_part, name = match.groups()
            is_by_ref = False
            if name.startswith("&"):
                is_by_ref = True
                name = name[1:]
            if type_part.rstrip().endswith("&"):
                is_by_ref = True
                type_part = type_part.rstrip()[:-1].rstrip()
            is_nullable = False
            if type_part.startswith("const "):
                is_nullable = True
                type_part = type_part[6:].strip()
            if not name or not type_part:
                raise ValueError(f"第 {line_number} 行：参数声明无效：{item.strip()}")
            data_type = self._cpp_data_type(type_part, False)
            result.append(Parameter(name=name, type=data_type,
                                    is_by_ref=is_by_ref, is_nullable=is_nullable,
                                    is_array=is_array))
        return result

    @staticmethod
    def _split_cpp_parameters(value: str, line_number: int) -> list[str]:
        """按顶层逗号拆分参数，保留模板、函数类型和字符串内的逗号。"""
        result: list[str] = []
        start = 0
        stack: list[str] = []
        pairs = {")": "(", "]": "[", "}": "{", ">": "<"}
        quote: str | None = None
        escaped = False
        for index, character in enumerate(value):
            if quote is not None:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'"}:
                quote = character
            elif character in "([{<":
                stack.append(character)
            elif character in ")]}>":
                if not stack or stack[-1] != pairs[character]:
                    raise ValueError(f"第 {line_number} 行：参数声明括号不匹配")
                stack.pop()
            elif character == "," and not stack:
                result.append(value[start:index].strip())
                start = index + 1
        if quote is not None or stack:
            raise ValueError(f"第 {line_number} 行：参数声明括号或引号未闭合")
        result.append(value[start:].strip())
        if any(not item for item in result):
            raise ValueError(f"第 {line_number} 行：参数声明不能为空")
        return result

    @staticmethod
    def _parse_cpp_subroutine_comment(value: str) -> tuple[bool, str]:
        """解析生成格式，并兼容旧版重复 ``//`` 的公开接口备注。"""
        normalized = value.strip()
        if not normalized.startswith("公开"):
            return False, normalized
        remainder = normalized[len("公开"):].lstrip(" ；;:/")
        return True, remainder.strip()

    @staticmethod
    def _is_cpp_closing_line(value: str, *, allow_semicolon: bool = False) -> bool:
        suffix = r";?" if allow_semicolon else ""
        return re.fullmatch(rf"\}}{suffix}\s*(?://.*)?", value) is not None

    @staticmethod
    def _cpp_brace_delta(value: str) -> int:
        """统计 C++ 结构括号，忽略字符串、字符和行尾注释中的括号。"""
        delta = 0
        quote: str | None = None
        escaped = False
        index = 0
        while index < len(value):
            character = value[index]
            if quote is not None:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == quote:
                    quote = None
                index += 1
                continue
            if character in {'"', "'"}:
                quote = character
            elif character == "/" and index + 1 < len(value) and value[index + 1] == "/":
                break
            elif character == "{":
                delta += 1
            elif character == "}":
                delta -= 1
            index += 1
        return delta

    def _parse_cpp_variable_line(self, value: str, line_number: int) -> Variable | None:
        match = re.fullmatch(r"(?:(static)\s+)?(.+?)\s+([^\W\d][\w]*)(\[\])?;(?:\s*//\s*(.*))?", value, re.UNICODE)
        if not match:
            return None
        data_type = self._cpp_data_type(match.group(2).strip(), False)
        return Variable(name=match.group(3), type=data_type, is_static=bool(match.group(1)),
                        is_array=bool(match.group(4)), remark=(match.group(5) or "").strip())

    def _cpp_data_type(self, value: str, allow_void: bool) -> DataType:
        normalized = " ".join(value.split())
        name = self.CPP_TO_SULANG_TYPES.get(normalized, normalized)
        if name == "无返回值" and not allow_void:
            raise ValueError("参数和变量不能使用 void 类型")
        return DataType(name)

    def _looks_like_cpp_source(self, source: str) -> bool:
        first_lines = [line.strip() for line in source.splitlines() if line.strip()][:8]
        return self.CPP_HEADER in first_lines or any(line.startswith("namespace ") for line in first_lines)

    def deserialize_subroutine(self, source: str, assembly_name: str | None = None) -> Subroutine:
        """Parse one routine without silently discarding declarations or blank code lines."""
        if self._looks_like_cpp_source(source):
            parsed = self.deserialize_cpp(source)
            if assembly_name and (len(parsed.assemblies) != 1 or parsed.assemblies[0].name != assembly_name):
                raise ValueError("子程序所属程序集与当前代码页不一致")
            if len(parsed.assemblies[0].subroutines) != 1:
                raise ValueError("单个代码页只能编辑一个子程序")
            return parsed.assemblies[0].subroutines[0]
        subroutine = None
        assembly_seen = False
        body_started = False
        variable_started = False
        current_cpp: CppEmbed | None = None
        forbidden = {
            ".版本", ".项目", ".说明", ".全局变量", ".程序集变量", ".类成员",
            ".数据类型", ".成员", ".资源",
            *(f".{name}" for name in RESOURCE_DIRECTIVE_KINDS),
        }
        for line_number, preserved in enumerate(source.splitlines(), 1):
            stripped = preserved.strip()
            if current_cpp is not None:
                if stripped in self.CPP_END_MARKERS:
                    if subroutine is None:
                        raise ValueError(f"第 {line_number} 行：C++ 嵌入缺少所属子程序")
                    subroutine.statements.append(Statement(
                        kind="cpp_embed",
                        text=f"{self.CPP_BEGIN} {current_cpp.name}".rstrip(),
                        metadata={"cpp_embed": current_cpp.to_dict()},
                        source_position=SourcePosition(line_number, 1),
                    ))
                    current_cpp = None
                else:
                    current_cpp.content += ("\n" if current_cpp.content else "") + preserved
                continue
            if not stripped and subroutine is None:
                continue
            directive = stripped.split(maxsplit=1)[0] if stripped else ""
            if directive in forbidden:
                raise ValueError(f"第 {line_number} 行：单子程序页不支持 {directive} 声明，请使用项目接口")
            value, remark = self._split_remark(stripped)
            cpp_begin = next((marker for marker in self.CPP_BEGIN_MARKERS if stripped.startswith(marker)), None)
            if cpp_begin is not None:
                if subroutine is None:
                    raise ValueError(f"第 {line_number} 行：C++ 嵌入必须位于子程序代码之后")
                current_cpp = CppEmbed(name=stripped[len(cpp_begin):].strip() or "NativeCode")
                body_started = True
                continue
            if directive in {".程序集", ".类模块"}:
                name = value[len(directive):].strip()
                if assembly_seen or subroutine is not None or not name or remark:
                    raise ValueError(f"第 {line_number} 行：程序集声明无效或位置不正确")
                if assembly_name is not None and name != assembly_name:
                    raise ValueError("请通过项目接口修改程序集，不能在单子程序页中重命名程序集")
                assembly_seen = True
                continue
            if directive in {".子程序", ".参数", ".局部变量"}:
                declaration = self._parse_declaration(directive, value[len(directive):].strip(), remark, line_number)
                if directive == ".子程序":
                    if subroutine is not None:
                        raise ValueError("单个代码页只能编辑一个子程序；请新建代码页后编辑其他子程序")
                    subroutine = declaration
                elif subroutine is None or body_started or (directive == ".参数" and variable_started):
                    raise ValueError(f"第 {line_number} 行：声明顺序应为子程序、参数、局部变量、代码")
                elif directive == ".参数":
                    subroutine.parameters.append(declaration)
                else:
                    subroutine.variables.append(declaration)
                    variable_started = True
                continue
            if subroutine is None:
                raise ValueError(f"第 {line_number} 行：子程序定义之前存在无法归属的内容")
            body_started = True
            subroutine.statements.append(Statement(kind=self._statement_kind(stripped), text=preserved,
                                                   source_position=SourcePosition(line_number, 1)))
        if subroutine is None:
            raise ValueError("源码中没有 .子程序 定义")
        if current_cpp is not None:
            raise ValueError("C++ 嵌入区块缺少 #嵌入C结束")
        return subroutine

    def _ensure_assembly(self, program: Program, current: Assembly | None) -> Assembly:
        if current is not None:
            return current
        current = Assembly()
        program.assemblies.append(current)
        return current

    def _parse_parameter_parts(self, parts: list[str], remark: str) -> Parameter:
        return Parameter(
            name=parts[0] if parts else "参数",
            type=DataType(parts[1] if len(parts) > 1 else "通用型"),
            is_by_ref="参考" in parts[2:],
            is_nullable="可空" in parts[2:],
            is_array="数组" in parts[2:],
            remark=remark,
        )

    def _parse_parameter_declaration(self, value: str, remark: str, line_number: int) -> Parameter:
        return self._parse_optional_typed_declaration(
            ".参数", value, remark, line_number
        )

    def _parse_variable_parts(self, parts: list[str], remark: str) -> Variable:
        return Variable(
            name=parts[0] if parts else "变量",
            type=DataType(parts[1] if len(parts) > 1 else "通用型"),
            is_static="静态" in parts[2:],
            is_array="数组" in parts[2:],
            remark=remark,
        )

    def _parse_variable_declaration(self, value: str, remark: str, line_number: int) -> Variable:
        return self._parse_optional_typed_declaration(
            ".局部变量", value, remark, line_number
        )

    def _parse_optional_variable_declaration(
        self,
        value: str,
        remark: str,
        line_number: int,
        directive: str,
    ) -> Variable:
        """解析允许省略类型的工程级变量声明。"""
        parts = [part.strip() for part in value.split(",")]
        if len(parts) == 1:
            return Variable(name=parts[0], type=DataType(""), remark=remark)
        return self._parse_optional_typed_declaration(
            ".局部变量", value, remark, line_number
        )

    @overload
    def _parse_optional_typed_declaration(
        self, directive: Literal[".参数"], value: str, remark: str, line_number: int,
    ) -> Parameter: ...

    @overload
    def _parse_optional_typed_declaration(
        self, directive: Literal[".局部变量", ".成员"], value: str, remark: str, line_number: int,
    ) -> Variable: ...

    @overload
    def _parse_optional_typed_declaration(
        self, directive: Literal[".子程序"], value: str, remark: str, line_number: int,
    ) -> Subroutine: ...

    @overload
    def _parse_optional_typed_declaration(
        self, directive: str, value: str, remark: str, line_number: int,
    ) -> Parameter | Variable | Subroutine: ...

    def _parse_optional_typed_declaration(
        self,
        directive: str,
        value: str,
        remark: str,
        line_number: int,
    ) -> Parameter | Variable | Subroutine:
        """保留空名称占位行；填写名称后才校验声明类型及标志。"""
        parts = [part.strip() for part in value.split(",")]
        if directive == ".子程序" and len(parts) >= 4:
            extra_parts = [
                part for part in parts[3:]
                if part and not _is_internal_declaration_marker(part)
            ]
            if extra_parts:
                remark = remark or ", ".join(extra_parts)
            parts = parts[:3]
        allowed = {
            ".子程序": {"公开", "易包"},
            ".参数": {"参考", "可空", "数组"},
            ".局部变量": {"静态", "数组"},
            ".成员": {"静态", "数组"},
        }[directive]
        has_second_field = len(parts) > 1
        type_name = (
            parts[1]
            if has_second_field and parts[1] and parts[1] not in allowed
            else ""
        )
        flag_start = 2 if has_second_field and parts[1] not in allowed else 1
        flags: list[str] = []
        extra_remarks: list[str] = []
        for part in parts[flag_start:]:
            tokens = part.split()
            if not tokens:
                continue
            if all(token in allowed for token in tokens):
                flags.extend(tokens)
            else:
                # 易工程导出的声明没有 // 备注分隔符，第四段起通常是
                # 参数说明或局部变量初值（如 "0"），按备注保留而不是报错。
                extra_remarks.append(part)
        if extra_remarks:
            extra_text = "，".join(extra_remarks)
            remark = f"{remark}；{extra_text}" if remark else extra_text
        if parts[0] and len(set(flags)) != len(flags):
            raise ValueError(f"第 {line_number} 行：声明标志重复")
        if parts[0] and type_name == "无返回值" and directive != ".子程序":
            raise ValueError(f"第 {line_number} 行：参数和变量不能使用无返回值类型")
        if directive == ".子程序":
            return Subroutine(
                name=parts[0],
                return_type=DataType(type_name),
                is_public="公开" in flags,
                remark=remark,
            )
        if directive == ".参数":
            return Parameter(
                name=parts[0],
                type=DataType(type_name),
                is_by_ref="参考" in flags,
                is_nullable="可空" in flags,
                is_array="数组" in flags,
                remark=remark,
            )
        return Variable(
            name=parts[0],
            type=DataType(type_name),
            is_static="静态" in flags,
            is_array="数组" in flags,
            remark=remark,
        )

    def _parse_member_declaration(self, value: str, remark: str, line_number: int) -> Variable:
        return self._parse_optional_typed_declaration(
            ".成员", value, remark, line_number
        )

    def _parse_subroutine_declaration(self, value: str, remark: str, line_number: int) -> Subroutine:
        return self._parse_optional_typed_declaration(
            ".子程序", value, remark, line_number
        )

    def _parse_declaration(self, directive: str, value: str, remark: str, line_number: int):
        return self._parse_optional_typed_declaration(
            directive, value, remark, line_number
        )

    def _variable_flags(self, type_name: str, is_static: bool, is_array: bool) -> str:
        flags = [type_name]
        if is_static:
            flags.append("静态")
        if is_array:
            flags.append("数组")
        return ", ".join(flags)

    def classify_statement(self, text: str) -> str:
        return self._statement_kind(text)

    def deserialize_statements(self, source: str) -> list[Statement]:
        statements: list[Statement] = []
        current_cpp: CppEmbed | None = None
        for line_number, line in enumerate(self._source_lines(source, preserve_final_empty=True), 1):
            stripped = line.strip()
            if current_cpp is not None:
                if stripped in self.CPP_END_MARKERS:
                    statements.append(Statement(
                        kind="cpp_embed",
                        text=f"{self.CPP_BEGIN} {current_cpp.name}".rstrip(),
                        metadata={"cpp_embed": current_cpp.to_dict()},
                        source_position=SourcePosition(line_number, 1),
                    ))
                    current_cpp = None
                else:
                    current_cpp.content += ("\n" if current_cpp.content else "") + line
                continue
            cpp_begin = next((marker for marker in self.CPP_BEGIN_MARKERS if stripped.startswith(marker)), None)
            if cpp_begin is not None:
                current_cpp = CppEmbed(name=stripped[len(cpp_begin):].strip() or "NativeCode")
                continue
            if stripped.startswith(".") and not self._is_statement_directive(stripped):
                raise ValueError(f"不支持的子程序指令：{stripped}")
            statements.append(Statement(kind=self._statement_kind(stripped), text=line,
                                        source_position=SourcePosition(line_number, 1)))
        if current_cpp is not None:
            raise ValueError("C++ 嵌入区块缺少 #嵌入C结束")
        return statements

    def _is_statement_directive(self, text: str) -> bool:
        match = re.match(r"^\s*\.\s*([^\s（(]+)", text)
        if match and flow_command_spec(match.group(1)) is not None:
            return True
        return any(text.startswith(prefix) for prefix in self.LEGACY_STATEMENT_DIRECTIVE_PREFIXES)

    def statement_source(self, statement: Statement) -> str:
        return "\n".join(self._statement_lines(statement))

    def _statement_kind(self, text: str) -> str:
        match = re.match(
            r"^\s*\.?\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)",
            text,
        )
        command = canonical_flow_command(match.group(1)) if match else ""
        command_key = flow_command_key(command)
        if command_key in {"if_end", "if_true_end", "judge_finish"}:
            return "if_end"
        if command_key in {"if_start", "if_true", "switch", "judge_start"}:
            return "if"
        if command_key in {"else", "else_if", "judge_default"}:
            return "if_branch"
        if command_key in {
            "while_start", "while_end", "do_start", "do_end",
            "count_start", "count_end", "for_start", "for_end",
        }:
            return "loop"
        if command_key == "return":
            return "return"
        if command_key == "break":
            return "break"
        if command_key == "continue":
            return "continue"
        if command_key == "end":
            return "end"
        return "raw"

    def _statement_line(self, statement: Statement) -> str:
        return self._normalize_statement_line(statement.text)

    @classmethod
    def _normalize_statement_line(cls, line: str) -> str:
        """统一一行易源码的流程命令、调用括号和普通缩进。"""
        if not str(line).strip():
            return ""
        punctuated = normalize_code_spacing(str(line))
        normalized = normalize_flow_command_line(punctuated)
        if normalized != punctuated:
            return normalized
        return cls._normalize_regular_command_line(punctuated)

    def normalize_table_flow_source(self, source: str) -> str:
        """把表格编辑中的流程命令补回易语言前导点。"""
        return "\n".join(self._normalize_statement_line(line) for line in source.split("\n"))

    def _statement_lines(self, statement: Statement) -> list[str]:
        embed_data = statement.metadata.get("cpp_embed") if statement.kind == "cpp_embed" else None
        if not isinstance(embed_data, dict):
            return [self._statement_line(statement)]
        embed = CppEmbed.from_dict(embed_data)
        title = f" {embed.name}" if embed.name else ""
        lines = [f"{self.CPP_BEGIN}{title}".rstrip()]
        if embed.content:
            lines.extend(embed.content.splitlines())
        lines.append(self.CPP_END)
        return lines

    def _serialize_body_lines(self, statements: list[Statement]) -> list[str]:
        """按显式流程结构输出稳定的四空格缩进。"""
        lines: list[str] = []
        stack: list[tuple[str, int]] = []
        for statement in statements:
            embed_data = statement.metadata.get("cpp_embed") if statement.kind == "cpp_embed" else None
            if isinstance(embed_data, dict):
                lines.extend(self._statement_lines(statement))
                continue
            line = self._statement_line(statement)
            if not line.strip():
                lines.append("")
                continue
            match = re.match(
                r"^\s*\.?\s*([A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*)",
                line,
            )
            command = canonical_flow_command(match.group(1)) if match else ""
            spec = flow_command_spec(command) if command else None
            source_indent = len(line) - len(line.lstrip())
            # 判断在新判断链中是分支，不是又一个流程头；否则每追加一次
            # 都会多压一层，默认、结束和块外代码的缩进也随之漂移。
            # 旧判断/判断尾仍按同层分支、更深缩进嵌套的规则兼容。
            judge_branch = bool(
                spec and spec.key == "switch" and stack
                and (stack[-1][0] == "judge_start"
                     or stack[-1] == ("switch", source_indent))
            )
            if spec and spec.closes_block:
                if stack:
                    stack.pop()
                depth = len(stack)
            elif spec and (spec.is_branch or judge_branch):
                depth = max(0, len(stack) - 1)
            else:
                depth = len(stack)
            lines.append("    " * depth + line.lstrip())
            if spec and spec.starts_block and not judge_branch:
                stack.append((spec.key, source_indent))
        return lines

    @staticmethod
    def _normalize_regular_command_line(line: str) -> str:
        """统一普通命令最外层调用括号，保留赋值和原始表达式。"""
        line = normalize_code_spacing(str(line))
        match = re.match(
            r"^(?P<indent>\s*)(?P<name>[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff.]*)"
            r"\s*\((?P<arguments>.*?)\)(?P<comment>\s*(?://|').*)?$",
            line,
        )
        if match is None:
            return line
        comment = match.group("comment") or ""
        return (
            match.group("indent")
            + match.group("name")
            + f" ({match.group('arguments')})"
            + comment
        )

    @staticmethod
    def _source_lines(source: str, *, preserve_final_empty: bool = False) -> list[str]:
        """按物理行读取源码，按调用方选择是否保留末尾空语句。"""
        normalized = str(source).replace("\r\n", "\n").replace("\r", "\n")
        if not normalized:
            return []
        lines = normalized.split("\n")
        if normalized.endswith("\n") and not preserve_final_empty:
            lines.pop()
        return lines

    def _is_structural_separator(self, line: str) -> bool:
        directive = line.split(maxsplit=1)[0] if line.strip() else ""
        return (
            directive in {".程序集", ".程序集变量", ".类模块", ".类成员", ".子程序", ".数据类型", ".全局变量", ".参数", ".局部变量", ".成员", ".资源", ".嵌入C++文件"}
            or directive in {f".{name}" for name in RESOURCE_DIRECTIVE_KINDS}
            or any(line.startswith(marker) for marker in self.CPP_BEGIN_MARKERS)
        )

    def _global_variable_line(self, variable: Variable) -> str:
        variable_type = type_label(variable.type)
        flags = ""
        if variable_type and (
            variable_type != "通用型" or variable.is_static or variable.is_array
        ):
            flags = ", " + self._variable_flags(variable_type, variable.is_static, variable.is_array)
        elif variable.is_static or variable.is_array:
            flags = ", " + ", ".join(
                flag for flag, enabled in (
                    ("静态", variable.is_static),
                    ("数组", variable.is_array),
                ) if enabled
            )
        return f".全局变量 {variable.name}{flags}" + self._remark(variable.remark)

    def _variable_line(self, directive: str, variable: Variable) -> str:
        """序列化允许暂时省略类型的变量或成员声明。"""
        variable_type = type_label(variable.type)
        flags = [variable_type] if variable_type else []
        if variable.is_static:
            flags.append("静态")
        if variable.is_array:
            flags.append("数组")
        suffix = f", {', '.join(flags)}" if flags else ""
        return f"{directive} {variable.name}{suffix}" + self._remark(variable.remark)

    def _parts(self, value: str) -> list[str]:
        return [item.strip() for item in value.split(",") if item.strip()]

    def _resource_line(self, resource: ProjectResource) -> str:
        """输出统一的五字段资源声明；资源编号由项目清单和构建模型维护。"""
        kind = resource.kind_name or resource.kind
        visible = "公开" if resource.is_public else ""
        fields = [resource.name, kind, resource.path, visible, resource.remark]
        return f".资源 {', '.join(fields)}"

    @staticmethod
    def _parse_public(value: str, line_number: int) -> bool:
        normalized = value.strip().casefold()
        if normalized in {"", "否", "不公开", "false", "0", "no"}:
            return False
        if normalized in {"公开", "是", "true", "1", "yes"}:
            return True
        raise ValueError(f"第 {line_number} 行：资源公开字段只能是公开/是/否")

    def _parse_resource_declaration(
        self,
        value: str,
        remark: str,
        line_number: int,
        directive: str,
        legacy_kind: str | None = None,
    ) -> ProjectResource:
        """解析新五字段资源格式，并兼容旧资源指令和旧四字段格式。"""
        raw_parts = [part.strip() for part in value.split(",", 4)]
        if not raw_parts or not raw_parts[0]:
            raise ValueError(f"第 {line_number} 行：资源名称不能为空")
        if legacy_kind is not None:
            return ProjectResource(
                name=raw_parts[0],
                kind=legacy_kind,
                resource_id=raw_parts[1] if len(raw_parts) > 1 else "",
                path=",".join(raw_parts[2:]).strip() if len(raw_parts) > 2 else "",
                remark=remark,
            )
        public_value = raw_parts[3] if len(raw_parts) >= 5 else ""
        public_token = public_value.strip().casefold()
        if len(raw_parts) >= 5 and public_token in {
            "", "否", "不公开", "false", "0", "no", "公开", "是", "true", "1", "yes",
        }:
            return ProjectResource(
                name=raw_parts[0],
                kind=normalize_resource_kind(raw_parts[1]),
                path=raw_parts[2],
                is_public=self._parse_public(public_value, line_number),
                remark=", ".join(raw_parts[4:]).strip() or remark,
            )
        if len(raw_parts) >= 4:
            # 旧版 .资源 名称, 类型, 资源 ID, 路径
            return ProjectResource(
                name=raw_parts[0],
                kind=normalize_resource_kind(raw_parts[1]),
                resource_id=raw_parts[2],
                path=", ".join(raw_parts[3:]).strip(),
                remark=remark,
            )
        if len(raw_parts) >= 2:
            return ProjectResource(
                name=raw_parts[0],
                kind=normalize_resource_kind(raw_parts[1]),
                remark=remark,
            )
        raise ValueError(f"第 {line_number} 行：{directive} 需要名称和类型")

    def _remark(self, remark: str) -> str:
        return f"  // {remark}" if remark else ""

    def _type_definition_line(
        self,
        definition: TypeDefinition,
        *,
        include_default_kind: bool = False,
    ) -> str:
        """序列化数据类型声明，保留类别和公开标记。"""
        fields = [definition.name]
        if definition.kind and (include_default_kind or definition.kind != "struct"):
            fields.append(definition.kind)
        if definition.is_public:
            fields.append("公开")
        return f".数据类型 {', '.join(fields)}" + self._remark(definition.remark)

    @staticmethod
    def _parse_type_definition(value: str, remark: str, line_number: int) -> TypeDefinition:
        """解析数据类型名称、类别和公开标记，兼容旧版两字段格式。"""
        parts = [part.strip() for part in value.split(",")]
        if not parts or not parts[0]:
            raise ValueError(f"第 {line_number} 行：数据类型名称不能为空")
        kind = "struct"
        is_public = False
        for field in parts[1:]:
            if not field:
                continue
            if field == "公开":
                is_public = True
            else:
                # 旧版本允许自定义类别名称；保留该兼容行为，表格不再暴露类别编辑列。
                kind = field
        return TypeDefinition(name=parts[0], kind=kind, is_public=is_public, remark=remark)

    @staticmethod
    def _parse_constant_declaration(
        value: str, remark: str, line_number: int
    ) -> Constant:
        """.常量 名称, 值, 公开, 备注；值允许带英文引号。"""
        try:
            slots = [part.strip() for part in next(csv.reader([value]))]
        except csv.Error as error:
            raise ValueError(f"第 {line_number} 行：常量声明无法解析：{error}") from error
        if not slots or not slots[0]:
            raise ValueError(f"第 {line_number} 行：常量名称不能为空")
        raw_value = slots[1] if len(slots) > 1 else ""
        if len(raw_value) >= 2 and raw_value[0] in {'"', "“"} and raw_value[-1] in {'"', "”"}:
            raw_value = raw_value[1:-1]
        public_flag = slots[2] if len(slots) > 2 else ""
        constant_remark = slots[3] if len(slots) > 3 else remark
        return Constant(
            name=slots[0],
            value=raw_value,
            is_public=public_flag in {"公开", "是", "1", "true", "True"},
            remark=constant_remark,
        )

    def _split_remark(self, line: str) -> tuple[str, str]:
        match = re.search(r"\s+//\s*", line)
        if match is None:
            return line, ""
        return line[:match.start()].rstrip(), line[match.end():].strip()
