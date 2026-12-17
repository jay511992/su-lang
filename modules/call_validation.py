"""协调易源码语法与函数签名校验，每次调用合并为一条定位诊断。"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from model.ast import Assembly, DataType, Program, Subroutine
from model.declarations import named_declarations
from model.dll_commands import dll_signatures
from model.flow_commands import canonical_flow_command, flow_command_key
from model.resources import resource_reference_names
from modules.debug_output import DEBUG_OUTPUT_ANY, DEBUG_OUTPUT_TEXT
from modules.header_parser import HeaderParser
from modules.header_paths import resolve_reference_header
from modules.source_syntax import SourceSyntaxValidator
from modules.symbols import LibraryConstant, LibraryFunction, LibraryParameter
from modules.system_keywords import translate_system_keywords

_IDENTIFIER = r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*"
_QUALIFIED_IDENTIFIER = re.compile(rf"{_IDENTIFIER}(?:\.{_IDENTIFIER})*")
_INTEGER_LITERAL = re.compile(r"^[+-]?(?:0[xX][0-9a-fA-F]+|\d+)$")
_FLOAT_LITERAL = re.compile(
    r"^[+-]?(?:(?:\d+\.\d*|\d*\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)[fFlL]?$"
)
_NUMERIC_RANK = {
    "字节型": 0,
    "短整数型": 1,
    "整数型": 2,
    "长整数型": 3,
    "小数型": 4,
    "双精度小数型": 5,
}
_ASSIGNMENT = re.compile(r"(?<![<>=!！])(?:=|＝)(?!=)")


@dataclass(frozen=True, slots=True)
class CallValidationIssue:
    """函数调用语义问题。"""

    code: str
    message: str
    statement_id: str
    # 从语句文本起点计算的 1-based Unicode 字符列，包含源码缩进。
    column: int = 1


@dataclass(frozen=True, slots=True)
class ValueType:
    """表达式能够可靠推断出的类型。"""

    name: str
    is_array: bool = False
    is_nullable: bool = False
    is_lvalue: bool = False

    @property
    def label(self) -> str:
        suffix = "数组" if self.is_array else ""
        return f"{self.name}{suffix}"


@dataclass(frozen=True, slots=True)
class ParameterSpec:
    name: str
    type_name: str
    is_array: bool = False
    is_by_ref: bool = False
    is_nullable: bool = False
    has_default: bool = False

    @property
    def label(self) -> str:
        return self.name or "未命名参数"


@dataclass(frozen=True, slots=True)
class FunctionSpec:
    name: str
    display_name: str
    parameters: tuple[ParameterSpec, ...]
    return_type: str = "无返回值"
    return_is_array: bool = False
    source: str = "project"
    repeat_last_parameter: bool = False

    @property
    def minimum_arguments(self) -> int:
        """返回必须传入的实参个数。

        易语言里标记为“可空”的参数可以省略，等价于带默认值；可空参数
        若出现在中间，也必须把它之前的必填参数全部传入，因此取最后一个
        必填参数的位置，而不是简单统计必填参数数量。
        """
        required = [
            index + 1
            for index, item in enumerate(self.parameters)
            if not item.has_default and not item.is_nullable
        ]
        return max(required, default=0)

    @property
    def maximum_arguments(self) -> int | None:
        return None if self.repeat_last_parameter else len(self.parameters)


@dataclass(frozen=True, slots=True)
class CallExpression:
    name: str
    arguments: tuple[str, ...]
    start: int
    end: int
    argument_starts: tuple[int, ...] = ()


class _FunctionResolver:
    def __init__(self) -> None:
        self._items: dict[str, list[FunctionSpec]] = {}

    def register(self, aliases: tuple[str, ...], spec: FunctionSpec) -> None:
        for alias in aliases:
            key = alias.strip().casefold()
            if not key:
                continue
            bucket = self._items.setdefault(key, [])
            signature = (
                spec.name,
                tuple((item.type_name, item.is_array, item.is_by_ref) for item in spec.parameters),
                spec.source,
                tuple(item.has_default for item in spec.parameters),
                spec.repeat_last_parameter,
            )
            if all(
                (
                    existing.name,
                    tuple(
                        (item.type_name, item.is_array, item.is_by_ref)
                        for item in existing.parameters
                    ),
                    existing.source,
                    tuple(item.has_default for item in existing.parameters),
                    existing.repeat_last_parameter,
                )
                != signature
                for existing in bucket
            ):
                bucket.append(spec)

    def lookup(self, name: str) -> tuple[FunctionSpec, ...]:
        items = tuple(self._items.get(name.strip().casefold(), ()))
        project_items = tuple(item for item in items if item.source == "project")
        dll_items = tuple(item for item in items if item.source == "dll")
        return project_items or dll_items or items

    def extend(self, other: _FunctionResolver) -> None:
        """复制另一解析器中的别名和签名。"""
        for alias, specs in other._items.items():
            for spec in specs:
                self.register((alias,), spec)


def validate_function_calls(
    program: Program,
    project_root: str | Path | None = None,
    *,
    excluded_assembly_ids: set[str] | frozenset[str] | None = None,
) -> tuple[CallValidationIssue, ...]:
    """校验项目函数及已启用支持库函数的调用参数。

    ``excluded_assembly_ids`` 用于跳过模块引用引入的外部程序集；模块代码
    仍参与符号解析与编译，只是不把模块内部的调用诊断抛给当前项目。
    """
    from model.class_symbols import (
        LIFECYCLE_METHODS,
        class_ancestors,
        find_class_method,
        object_class,
        resolve_method,
    )

    excluded = frozenset(excluded_assembly_ids or ())
    # 支持库类模块以只读虚拟程序集参与对象方法解析，不进入项目序列化与诊断范围。
    from modules.library_classes import is_library_class_assembly, program_with_library_classes

    program = program_with_library_classes(program, project_root)
    excluded |= frozenset(item.id for item in program.assemblies if is_library_class_assembly(item))
    library_resolver, constant_types = _library_symbols(program, project_root)
    qualified_project = _FunctionResolver()
    for assembly in program.assemblies:
        if assembly.is_class:
            continue
        for routine in named_declarations(assembly.subroutines):
            spec = _project_function_spec(routine)
            qualified_project.register((f"{assembly.name}.{routine.name}",), spec)

    from model.window_form import BUILTIN_COMPONENT_KEYS, component_definition

    component_specs: dict[str, FunctionSpec] = {}
    for form in program.forms:
        for component in form.components:
            definition = component_definition(component.kind)
            if definition is None or component.kind not in BUILTIN_COMPONENT_KEYS:
                continue
            for method in definition.method_interfaces:
                name = f"{component.name}.{method.display_name}"
                return_type, return_is_array = _normalize_type(method.return_display_type or "无返回值")
                component_specs[name] = FunctionSpec(
                    name, name,
                    tuple(ParameterSpec(p.name, p.type_name, p.is_array, p.is_by_ref, p.is_optional)
                          for p in method.parameters),
                    return_type, return_is_array,
                    source="component",
                    repeat_last_parameter=method.repeat_last_parameter,
                )

    issues: list[CallValidationIssue] = []
    for assembly in program.assemblies:
        if assembly.id in excluded:
            continue
        assembly_resolver = _FunctionResolver()
        if not assembly.is_class:
            for routine in named_declarations(assembly.subroutines):
                spec = _project_function_spec(routine)
                assembly_resolver.register((routine.name, f"{assembly.name}.{routine.name}"), spec)
        else:
            # 类模块内部允许直接调用本类及基类方法（隐式 this）。此前未注册
            # 类内方法，工厂方法如“_创建自值类型 (...)”会被误判成必须
            # 通过对象调用；生命周期方法仍由运行时自动调用，不参与解析。
            for owner in (assembly, *class_ancestors(program, assembly)):
                for routine in named_declarations(owner.subroutines):
                    if routine.name in LIFECYCLE_METHODS:
                        continue
                    spec = _project_function_spec(routine)
                    assembly_resolver.register(
                        (routine.name, f"{owner.name}.{routine.name}"), spec
                    )
        assembly_resolver.extend(qualified_project)
        assembly_resolver.extend(library_resolver)
        for routine in named_declarations(assembly.subroutines):
            resolver = _FunctionResolver()
            resolver.extend(assembly_resolver)
            for statement in routine.statements:
                for call in extract_calls(statement.text):
                    resolved = resolve_method(program, assembly, routine, call.name)
                    if resolved is not None:
                        resolver.register((call.name,), _project_function_spec(resolved[1]))
            symbols = _routine_symbols(program, assembly, routine)
            for name, spec in component_specs.items():
                if name.rpartition(".")[0] not in symbols:
                    resolver.register((name,), spec)
            syntax_validator = SourceSyntaxValidator()
            # 先扫描整个子程序，确认块备注是否闭合，再与调用诊断合并。
            # 这样未结束的备注不会同时触发括号缺失和参数错误。
            statements = [(statement, syntax_validator.analyze(statement.text, statement.id))
                          for statement in routine.statements if statement.kind != "cpp_embed"]
            unfinished_comment = syntax_validator.finish()
            for statement, syntax in statements:
                if (unfinished_comment is not None and unfinished_comment[0] == statement.id
                        and (syntax.issue is None or syntax.issue.code == "syntax_unclosed_bracket")):
                    syntax = replace(syntax, issue=unfinished_comment[1])
                text = syntax.text
                syntax_issue = CallValidationIssue(
                    syntax.issue.code, syntax.issue.message, statement.id, syntax.issue.column,
                ) if syntax.issue is not None else None
                if syntax_issue is not None and (
                    not syntax.complete or syntax_issue.code == "syntax_unknown_statement"
                ):
                    issues.append(syntax_issue)
                    continue
                ignored_outer = _flow_outer_call_key(text)
                expression_text, expression_offset = _statement_expression(text)
                calls = extract_calls(expression_text)
                syntax_call = _syntax_issue_call(calls, syntax_issue, expression_offset)
                for call in calls:
                    if (
                        call.start + expression_offset == ignored_outer[0]
                        and call.end + expression_offset == ignored_outer[1]
                    ):
                        call_issues = []
                    elif call.name in {DEBUG_OUTPUT_TEXT, DEBUG_OUTPUT_ANY}:
                        call_issues = _validate_debug_output_call(
                            call, resolver, symbols, constant_types, statement.id,
                        )
                    else:
                        specs = resolver.lookup(call.name)
                        call_issues = _validate_call(
                            call, specs, resolver, symbols, constant_types, statement.id,
                        ) if specs else []
                        owner_name, dot, member = call.name.rpartition(".")
                        target = object_class(program, assembly, routine, owner_name) if dot else None
                        static_class = next((item for item in program.assemblies if item.is_class and item.name == owner_name), None)
                        local_class_method = (
                            not dot and assembly.is_class
                            and find_class_method(program, assembly, call.name) is not None
                        )
                        if not specs and (target is not None or static_class is not None
                                          or local_class_method
                                          or (assembly.is_class and call.name in LIFECYCLE_METHODS)):
                            reason = "生命周期方法由对象自动调用" if (member or call.name) in LIFECYCLE_METHODS else (
                                "类方法必须通过对象调用" if target is None and (static_class is not None or local_class_method)
                                else "类中不存在此方法")
                            call_issues = [CallValidationIssue("class_method_call", reason, statement.id, call.start + 1)]
                    if call is syntax_call and syntax_issue is not None:
                        prefix = f"调用“{call.name}”"
                        message = (
                            prefix + syntax_issue.message.removeprefix("语句")
                            if syntax_issue.code == "syntax_trailing_text"
                            else prefix + "的语法错误：" + syntax_issue.message
                        )
                        call_issues.append(replace(
                            syntax_issue, message=message, column=syntax_issue.column - expression_offset,
                        ))
                    if call_issues:
                        # 每次调用只产生一条诊断，保留所有原因并定位最先出错的字符。
                        first = min(call_issues, key=lambda issue: issue.column)
                        prefix = f"调用“{call.name}”"
                        details = dict.fromkeys(issue.message.removeprefix(prefix) for issue in call_issues)
                        issues.append(replace(
                            first, message=prefix + "；".join(details),
                            column=first.column + expression_offset,
                        ))
                if syntax_issue is not None and syntax_call is None:
                    issues.append(syntax_issue)
    return tuple(issues)


def _syntax_issue_call(
    calls: tuple[CallExpression, ...], issue: CallValidationIssue | None, offset: int,
) -> CallExpression | None:
    """把语法问题归入最内层调用；调用外的尾随内容归入刚结束的调用。"""
    if issue is None:
        return None
    position = issue.column - 1 - offset
    containing = [call for call in calls if call.start <= position < call.end]
    if containing:
        return max(containing, key=lambda call: call.start)
    preceding = [call for call in calls if call.end <= position]
    return max(preceding, key=lambda call: call.end) if preceding else None


def _validate_debug_output_call(
    call: CallExpression,
    resolver: _FunctionResolver,
    symbols: dict[str, ValueType],
    constant_types: dict[str, ValueType],
    statement_id: str,
) -> list[CallValidationIssue]:
    """校验调试输出的可变参数数量及文本专用命令的类型。"""
    if not call.arguments:
        return [CallValidationIssue(
            "call_argument_count", f"调用“{call.name}”至少需要 1 个参数", statement_id,
            call.end,
        )]
    issues: list[CallValidationIssue] = []
    for index, argument in enumerate(call.arguments, 1):
        if not argument.strip():
            issues.append(CallValidationIssue(
                "call_argument_empty", f"调用“{call.name}”的第 {index} 个参数不能为空", statement_id,
                call.argument_starts[index - 1] + 1,
            ))
            continue
        if call.name != DEBUG_OUTPUT_TEXT:
            continue
        actual = _infer_expression_type(argument, resolver, symbols, constant_types)
        if actual is not None and actual.is_array:
            issues.append(CallValidationIssue(
                "call_argument_type",
                f"调用“{call.name}”的第 {index} 个参数不支持数组",
                statement_id,
                call.argument_starts[index - 1] + 1,
            ))
    return issues


def _statement_expression(text: str) -> tuple[str, int]:
    """去除赋值目标和返回命令，只分析实际计算表达式。"""
    leading = len(text) - len(text.lstrip())
    value = text[leading:]
    offset = leading
    if value.startswith("."):
        offset += 1 + len(value[1:]) - len(value[1:].lstrip())
        value = value[1:].lstrip()
    return_match = re.match(r"(?:返回|return)\b", value, re.IGNORECASE)
    if return_match:
        remainder = value[return_match.end():]
        spaces = len(remainder) - len(remainder.lstrip())
        value = remainder.lstrip()
        offset += return_match.end() + spaces
        if value.startswith(("（", "(")) and _matching_bracket(value, 0, len(value)) == len(value) - 1:
            inner = value[1:-1]
            return inner.strip(), offset + 1 + len(inner) - len(inner.lstrip())
        return value, offset
    assignment = _find_top_level_assignment(value)
    if assignment < 0:
        return value, offset
    remainder = value[assignment + 1:]
    spaces = len(remainder) - len(remainder.lstrip())
    return remainder.lstrip(), offset + assignment + 1 + spaces


def _find_top_level_assignment(value: str) -> int:
    """查找顶层赋值等号，忽略字符串、括号和比较运算。"""
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
    for index, character in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\" and quote in {'"', "'"}:
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'", "“", "‘"}:
            quote = {"“": "”", "‘": "’"}.get(character, character)
            continue
        if character in "（([【{":
            stack.append(character)
            continue
        if character in ")）]】}":
            if stack and stack[-1] == pairs[character]:
                stack.pop()
            continue
        if not stack and _ASSIGNMENT.match(value, index):
            return index
    return -1


def _flow_outer_call_key(text: str) -> tuple[int, int]:
    """返回流程命令自身调用范围，保留其参数中的嵌套业务调用。"""
    stripped = text.strip()
    if stripped.startswith("."):
        stripped = stripped[1:].lstrip()
    call = _exact_call(stripped)
    if call is None:
        return -1, -1
    command = canonical_flow_command(call.name)
    if not flow_command_key(command):
        return -1, -1
    offset = text.find(call.name)
    return offset + call.start, offset + call.end


def extract_calls(text: str) -> tuple[CallExpression, ...]:
    """提取一行中的所有函数调用，包含嵌套调用。"""
    calls: list[CallExpression] = []

    def scan(start: int, end: int) -> None:
        index = start
        quote = ""
        escaped = False
        while index < end:
            character = text[index]
            if quote:
                if escaped:
                    escaped = False
                elif character == "\\" and quote in {'"', "'"}:
                    escaped = True
                elif character == quote:
                    quote = ""
                index += 1
                continue
            if character in {'"', "'", "“", "‘"}:
                quote = {"“": "”", "‘": "’"}.get(character, character)
                index += 1
                continue
            match = _QUALIFIED_IDENTIFIER.match(text, index)
            if match is None:
                index += 1
                continue
            name = match.group(0)
            opening_index = match.end()
            while opening_index < end and text[opening_index].isspace():
                opening_index += 1
            if opening_index >= end or text[opening_index] not in "（(":
                index = match.end()
                continue
            closing_index = _matching_bracket(text, opening_index, end)
            if closing_index < 0:
                index = match.end()
                continue
            argument_text = text[opening_index + 1:closing_index]
            spans = _argument_spans(argument_text) if argument_text.strip() else []
            arguments = tuple(argument_text[start:end] for start, end in spans)
            calls.append(CallExpression(
                name, arguments, match.start(), closing_index + 1,
                tuple(opening_index + 1 + start for start, _end in spans),
            ))
            scan(opening_index + 1, closing_index)
            index = closing_index + 1

    scan(0, len(text))
    return tuple(calls)


def _validate_call(
    call: CallExpression,
    specs: tuple[FunctionSpec, ...],
    resolver: _FunctionResolver,
    symbols: dict[str, ValueType],
    constant_types: dict[str, ValueType],
    statement_id: str,
) -> list[CallValidationIssue]:
    matching_counts = [
        spec
        for spec in specs
        if spec.minimum_arguments <= len(call.arguments)
        and (spec.maximum_arguments is None or len(call.arguments) <= spec.maximum_arguments)
    ]
    if not matching_counts:
        ranges = sorted({
            f"至少 {spec.minimum_arguments}"
            if spec.repeat_last_parameter
            else str(spec.minimum_arguments)
            if spec.minimum_arguments == len(spec.parameters)
            else f"{spec.minimum_arguments} 至 {len(spec.parameters)}"
            for spec in specs
        })
        maximum = max(len(spec.parameters) for spec in specs)
        extra_argument = not any(spec.repeat_last_parameter for spec in specs) and len(call.arguments) > maximum
        return [CallValidationIssue(
            "call_argument_count",
            f"调用“{call.name}”的参数数量错误：需要 {' 或 '.join(ranges)} 个，实际 {len(call.arguments)} 个",
            statement_id,
            call.argument_starts[maximum] + 1 if extra_argument else call.end,
        )]

    candidates: list[tuple[int, list[CallValidationIssue]]] = []
    # 同一次调用的实参类型与候选签名无关，只推断一遍。
    actual_types = [_infer_expression_type(argument, resolver, symbols, constant_types)
                    for argument in call.arguments]
    for spec in matching_counts:
        candidate_issues: list[CallValidationIssue] = []
        for index, argument in enumerate(call.arguments):
            parameter = spec.parameters[min(index, len(spec.parameters) - 1)]
            actual = actual_types[index]
            if not argument.strip():
                # 可空参数留空等价于省略，不应报“参数不能为空”。
                if parameter.is_nullable:
                    continue
                candidate_issues.append(CallValidationIssue(
                    "call_argument_empty",
                    f"调用“{call.name}”的第 {index + 1} 个参数“{parameter.label}”不能为空",
                    statement_id,
                    call.argument_starts[index] + 1,
                ))
                continue
            if actual is None:
                continue
            if actual.is_nullable and not parameter.is_nullable:
                candidate_issues.append(CallValidationIssue(
                    "call_argument_null",
                    f"调用“{call.name}”的第 {index + 1} 个参数“{parameter.label}”不允许为空",
                    statement_id,
                    call.argument_starts[index] + 1,
                ))
            if parameter.is_by_ref and not actual.is_lvalue:
                candidate_issues.append(CallValidationIssue(
                    "call_argument_reference",
                    f"调用“{call.name}”的第 {index + 1} 个参数“{parameter.label}”必须传入可写变量",
                    statement_id,
                    call.argument_starts[index] + 1,
                ))
            if actual.is_nullable and actual.name == "通用型":
                continue
            if not _types_compatible(parameter, actual):
                expected = ValueType(parameter.type_name, parameter.is_array).label
                candidate_issues.append(CallValidationIssue(
                    "call_argument_type",
                    f"调用“{call.name}”的第 {index + 1} 个参数“{parameter.label}”类型不匹配：需要 {expected}，实际 {actual.label}",
                    statement_id,
                    call.argument_starts[index] + 1,
                ))
        candidates.append((len(candidate_issues), candidate_issues))
    return min(candidates, key=lambda item: item[0])[1]


def _infer_expression_type(
    expression: str,
    resolver: _FunctionResolver,
    symbols: dict[str, ValueType],
    constant_types: dict[str, ValueType],
) -> ValueType | None:
    value = _strip_outer_parentheses(expression.strip())
    if not value:
        return None
    value = translate_system_keywords(value)
    if value in {"空", "空指针", "nullptr", "NULL", "null"}:
        return ValueType("通用型", is_nullable=True)
    if (
        len(value) >= 2
        and value[0] in {'"', "“"}
        and value[-1] == ({'"': '"', "“": "”"}[value[0]])
    ):
        return ValueType("文本型")
    if len(value) >= 3 and value[0] == "'" and value[-1] == "'":
        return ValueType("字节型")
    if value.casefold() in {"true", "false"}:
        return ValueType("逻辑型")
    if _INTEGER_LITERAL.fullmatch(value):
        return ValueType(_integer_literal_type(value))
    if _FLOAT_LITERAL.fullmatch(value):
        return ValueType("双精度小数型" if value[-1:].casefold() == "l" else "小数型")
    if value.startswith("#"):
        return constant_types.get(value.casefold())
    direct = symbols.get(value.casefold())
    if direct is not None:
        return direct
    call = _exact_call(value)
    if call is not None:
        specs = resolver.lookup(call.name)
        return_types = {
            (spec.return_type, spec.return_is_array)
            for spec in specs
            if spec.return_type
        }
        if len(return_types) == 1:
            name, is_array = next(iter(return_types))
            return ValueType(name, is_array=is_array)
    comparison = _find_top_level_operator(value, ("!=", "<=", ">=", "==", "＝", "<", ">"))
    if comparison is not None:
        return ValueType("逻辑型")
    logical = _find_top_level_operator(value, ("&&", "||"))
    if logical is not None or value.startswith("!"):
        return ValueType("逻辑型")
    arithmetic = _find_top_level_operator(value, ("+", "-", "*", "/", "%"))
    if arithmetic is not None:
        left, right = value[:arithmetic[0]], value[arithmetic[0] + len(arithmetic[1]):]
        left_type = _infer_expression_type(left, resolver, symbols, constant_types)
        right_type = _infer_expression_type(right, resolver, symbols, constant_types)
        if left_type and right_type and left_type.name in _NUMERIC_RANK and right_type.name in _NUMERIC_RANK:
            return max((left_type, right_type), key=lambda item: _NUMERIC_RANK[item.name])
    return None


def _types_compatible(parameter: ParameterSpec, actual: ValueType) -> bool:
    expected = parameter.type_name or "通用型"
    if expected == "通用型":
        return parameter.is_array == actual.is_array or not parameter.is_array
    if parameter.is_array != actual.is_array:
        return False
    if expected == actual.name:
        return True
    if expected in _NUMERIC_RANK and actual.name in _NUMERIC_RANK:
        # 易语言数值参数允许隐式转换（如整数传给字节型参数），只有引用
        # 参数才要求类型完全一致，否则模块里的字节写入辅助函数会被误报。
        return not parameter.is_by_ref
    return _type_key(expected) == _type_key(actual.name)


def _project_function_spec(routine: Subroutine) -> FunctionSpec:
    parameters = tuple(
        ParameterSpec(
            item.name,
            _data_type_name(item.type),
            is_array=item.is_array,
            is_by_ref=item.is_by_ref,
            is_nullable=item.is_nullable,
            # 易语言“可空”参数允许调用时直接省略。
            has_default=item.is_nullable,
        )
        for item in named_declarations(routine.parameters)
    )
    return FunctionSpec(
        routine.name,
        routine.name,
        parameters,
        _data_type_name(routine.return_type),
        source="project",
    )


def _library_function_spec(function: LibraryFunction, source: str) -> FunctionSpec:
    parameters = tuple(_library_parameter_spec(item) for item in function.parameters)
    return_type, return_is_array = _normalize_type(
        function.return_display_type or function.return_type
    )
    return FunctionSpec(
        function.name,
        function.display_name or function.name,
        parameters,
        return_type,
        return_is_array,
        source,
    )


def _library_parameter_spec(parameter: LibraryParameter) -> ParameterSpec:
    type_name, inferred_array = _normalize_type(parameter.display_type or parameter.type)
    return ParameterSpec(
        parameter.label,
        type_name,
        is_array=parameter.is_array or inferred_array,
        is_by_ref=parameter.is_by_ref,
        is_nullable=parameter.is_nullable,
        has_default=bool(parameter.default_value),
    )


def _routine_symbols(
    program: Program,
    assembly: Assembly,
    routine: Subroutine,
) -> dict[str, ValueType]:
    result: dict[str, ValueType] = {}

    def register(
        name: str,
        data_type: DataType,
        is_array: bool,
        is_nullable: bool = False,
    ) -> None:
        result[name.casefold()] = ValueType(
            _data_type_name(data_type),
            is_array=is_array,
            is_nullable=is_nullable,
            is_lvalue=True,
        )

    for owner in program.assemblies:
        if owner.is_class and owner.id != assembly.id:
            continue
        variables = (
            owner.assembly_variables
            if owner.is_class
            else (*owner.global_variables, *owner.assembly_variables)
        )
        for variable in named_declarations(variables):
            if not owner.is_class:
                register(f"{owner.name}.{variable.name}", variable.type, variable.is_array)
            if owner.id == assembly.id:
                register(variable.name, variable.type, variable.is_array)
    for parameter in named_declarations(routine.parameters):
        register(
            parameter.name,
            parameter.type,
            parameter.is_array,
            parameter.is_nullable,
        )
    for variable in named_declarations(routine.variables):
        register(variable.name, variable.type, variable.is_array)
    from model.class_symbols import class_fields, class_for_type, scope_variables

    for name, scoped_variable in scope_variables(program, assembly, routine).items():
        register(name, scoped_variable.type, scoped_variable.is_array)
        target = class_for_type(program, scoped_variable.type)
        if target is not None and not scoped_variable.is_array:
            for _owner, field in class_fields(program, target):
                register(f"{name}.{field.name}", field.type, field.is_array)
    return result


def _library_symbols(
    program: Program,
    project_root: str | Path | None,
) -> tuple[_FunctionResolver, dict[str, ValueType]]:
    resolver = _FunctionResolver()
    for command in dll_signatures(program):
        resolver.register((command.name,), FunctionSpec(
            command.name, command.name,
            tuple(ParameterSpec(item.name, item.type_name, item.is_array, item.by_ref) for item in command.parameters),
            command.return_type, source="dll",
        ))
    constants: dict[str, ValueType] = {}
    for resource in named_declarations(program.resources):
        if not str(resource.resource_id).strip():
            continue
        for name in resource_reference_names(resource):
            constants[f"#{name}".casefold()] = ValueType("整数型")
    for constant in program.constants:
        actual = _constant_type(LibraryConstant(
            name=constant.name,
            value=constant.value,
        ))
        if actual is not None and constant.name:
            constants[f"#{constant.name}".casefold()] = actual
    parser = HeaderParser()
    seen_headers: set[Path] = set()
    for reference in program.module_references:
        if not reference.enabled:
            continue
        qualifiers = tuple(item for item in (reference.name, reference.module_id) if item)
        for header in reference.headers:
            path = resolve_reference_header(reference.path, header, project_root)
            if path is None or path in seen_headers:
                continue
            seen_headers.add(path)
            try:
                symbols = parser.parse_file(path)
            except (OSError, TypeError, ValueError, UnicodeError):
                continue
            for function in symbols.functions:
                spec = _library_function_spec(function, reference.module_id or reference.name)
                names = tuple(
                    dict.fromkeys(
                        item
                        for item in (function.display_name, function.name)
                        if item
                    )
                )
                aliases = [*names]
                aliases.extend(f"{qualifier}.{name}" for qualifier in qualifiers for name in names)
                resolver.register(tuple(aliases), spec)
            for library_constant in symbols.constants:
                actual = _constant_type(library_constant)
                if actual is None:
                    continue
                names = tuple(
                    dict.fromkeys(
                        item
                        for item in (library_constant.display_name, library_constant.name)
                        if item
                    )
                )
                for name in names:
                    constants[f"#{name}".casefold()] = actual
                for qualifier in qualifiers:
                    for name in names:
                        constants[f"#{qualifier}.{name}".casefold()] = actual
    return resolver, constants


def _constant_type(constant: LibraryConstant) -> ValueType | None:
    if constant.type:
        type_name, is_array = _normalize_type(constant.type)
        return ValueType(type_name, is_array=is_array)
    value = constant.value.strip()
    if not value:
        return None
    if value.startswith(('"', "L\"", "u8\"")):
        return ValueType("文本型")
    if value.casefold() in {"true", "false"}:
        return ValueType("逻辑型")
    if _INTEGER_LITERAL.fullmatch(value):
        return ValueType(_integer_literal_type(value))
    if _FLOAT_LITERAL.fullmatch(value):
        return ValueType("小数型")
    return None


def _normalize_type(value: str) -> tuple[str, bool]:
    raw = str(value).strip()
    compact = re.sub(r"\b(?:const|volatile|extern|static)\b", "", raw)
    compact = compact.replace("&", "").strip()
    lowered = re.sub(r"\s+", " ", compact).casefold()
    chinese_array = raw.endswith("数组")
    if chinese_array:
        return raw.removesuffix("数组").strip() or "通用型", True
    if lowered in {
        "bytearray",
        "sulang::core::bytearray",
        "vector<std::uint8_t>",
        "std::vector<std::uint8_t>",
    }:
        return "字节集", False
    if lowered in {
        "stringarray",
        "sulang::core::stringarray",
        "vector<std::string>",
        "std::vector<std::string>",
    }:
        return "文本型", True
    vector = re.search(r"(?:std::)?vector\s*<(.+)>", compact)
    if vector:
        child, _child_array = _normalize_type(vector.group(1))
        return child, True
    mappings = (
        (("无返回值", "void"), "无返回值"),
        (("字节型", "std::uint8_t", "uint8_t", "unsigned char", "char"), "字节型"),
        (("短整数型", "std::int16_t", "int16_t", "short"), "短整数型"),
        (("整数型", "std::int32_t", "int32_t", "int", "unsigned int"), "整数型"),
        (("长整数型", "std::int64_t", "int64_t", "long long", "std::size_t", "size_t"), "长整数型"),
        (("小数型", "float", "double"), "小数型"),
        (("双精度小数型", "long double"), "双精度小数型"),
        (("逻辑型", "bool"), "逻辑型"),
        (("文本型", "std::string", "string", "const char *", "char *", "char*"), "文本型"),
        (("日期时间型", "datetime", "std::chrono::system_clock::time_point"), "日期时间型"),
        (("字节集",), "字节集"),
        (("子程序指针", "std::function"), "子程序指针"),
        (("通用型", "std::any", "any", "auto"), "通用型"),
    )
    for aliases, name in mappings:
        if lowered in {item.casefold() for item in aliases}:
            return name, False
    if "*" in compact:
        return "通用型", False
    return raw or "通用型", False


def _data_type_name(data_type: DataType) -> str:
    return data_type.qualified_name or data_type.name or "通用型"


def _integer_literal_type(value: str) -> str:
    """按常量值选择最小安全整数类型，避免小常量产生无意义的窄化误报。"""
    try:
        number = int(value, 0)
    except ValueError:
        return "整数型"
    if 0 <= number <= 0xFF:
        return "字节型"
    if -0x8000 <= number <= 0x7FFF:
        return "短整数型"
    if -0x80000000 <= number <= 0x7FFFFFFF:
        return "整数型"
    return "长整数型"


def _exact_call(value: str) -> CallExpression | None:
    calls = extract_calls(value)
    return next((call for call in calls if call.start == 0 and call.end == len(value)), None)


def _matching_bracket(text: str, opening_index: int, end: int) -> int:
    opening = text[opening_index]
    closing = "）" if opening == "（" else ")"
    stack = [opening]
    quote = ""
    escaped = False
    pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
    for index in range(opening_index + 1, end):
        character = text[index]
        if quote:
            if escaped:
                escaped = False
            elif character == "\\" and quote in {'"', "'"}:
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'", "“", "‘"}:
            quote = {"“": "”", "‘": "’"}.get(character, character)
        elif character in "（([【{":
            stack.append(character)
        elif character in ")）]】}":
            if not stack or stack[-1] != pairs[character]:
                return -1
            stack.pop()
            if not stack:
                return index if character == closing else -1
    return -1


def _argument_spans(value: str) -> list[tuple[int, int]]:
    """保留参数字符范围；空参数定位到其分隔逗号或右括号。"""
    result: list[tuple[int, int]] = []
    start = 0
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
    for index, character in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\" and quote in {'"', "'"}:
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'", "“", "‘"}:
            quote = {"“": "”", "‘": "’"}.get(character, character)
        elif character in "（([【{":
            stack.append(character)
        elif character in ")）]】}" and stack and stack[-1] == pairs[character]:
            stack.pop()
        elif character in ",，" and not stack:
            result.append((start, index))
            start = index + 1
    result.append((start, len(value)))
    trimmed = []
    for start, end in result:
        argument = value[start:end]
        first = start + len(argument) - len(argument.lstrip())
        trimmed.append((first, first + len(argument.strip())))
    return trimmed


def _strip_outer_parentheses(value: str) -> str:
    result = value
    while len(result) >= 2 and result[0] in "（(" and _matching_bracket(result, 0, len(result)) == len(result) - 1:
        result = result[1:-1].strip()
    return result


def _find_top_level_operator(
    value: str,
    operators: tuple[str, ...],
) -> tuple[int, str] | None:
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
    for index, character in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\" and quote in {'"', "'"}:
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'", "“", "‘"}:
            quote = {"“": "”", "‘": "’"}.get(character, character)
            continue
        if character in "（([【{":
            stack.append(character)
            continue
        if character in ")）]】}":
            if stack and stack[-1] == pairs[character]:
                stack.pop()
            continue
        if stack:
            continue
        for operator in operators:
            if value.startswith(operator, index):
                return index, operator
    return None


def _type_key(value: str) -> str:
    return re.sub(r"\s+", "", value).casefold()


__all__ = [
    "CallValidationIssue",
    "extract_calls",
    "validate_function_calls",
]
