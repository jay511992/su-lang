"""SuLang 系统流程 AST。

源文件中的流程命令是按行保存的（例如 ``.如果（条件）`` 和
``.判断循环尾（）``），本模块把这些线性语句转换为有嵌套关系的节点。
它不替换持久化层的 :class:`model.ast.Statement`，而是作为编译、校验和
编辑器分析使用的派生 AST，避免改变现有项目文件格式。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import cast

from model.ast import SourcePosition, Statement
from modules.flow_commands import (
    canonical_flow_command,
    flow_command_key,
    flow_command_spec,
    flow_pair_tail,
    flow_pair_tails,
)


@dataclass(frozen=True, slots=True)
class FlowDiagnostic:
    level: str
    code: str
    message: str
    statement_id: str = ""


@dataclass(slots=True)
class FlowNode:
    statement_id: str = ""
    source_position: SourcePosition | None = None

    @property
    def kind(self) -> str:
        return type(self).__name__.removesuffix("Node").lower()


@dataclass(slots=True)
class FlowInstruction(FlowNode):
    text: str = ""


@dataclass(slots=True)
class FlowIf(FlowNode):
    condition: str = ""
    then_body: list[FlowNode] = field(default_factory=list)
    else_body: list[FlowNode] = field(default_factory=list)
    has_else: bool = False
    # True only for a node introduced by ``否则如果``.  A regular ``如果``
    # nested inside an ``否则`` branch must remain a nested block when it is
    # rendered and must be closed by its own ``如果结束``.
    is_else_if: bool = False
    requires_end: bool = False
    # “如果真”在未缩进的旧式流程中表示单行条件；一旦出现缩进正文，
    # 仍按普通条件块处理。
    legacy_arrow: bool = False


@dataclass(slots=True)
class FlowSwitch(FlowNode):
    condition: str = ""
    body: list[FlowNode] = field(default_factory=list)
    # 同层后续“判断”属于同一个判断块，生成 C++ 时展开为 else if 链。
    branches: list[FlowSwitch] = field(default_factory=list)
    else_body: list[FlowNode] = field(default_factory=list)
    has_default: bool = False
    requires_end: bool = False


@dataclass(slots=True)
class FlowWhile(FlowNode):
    condition: str = ""
    body: list[FlowNode] = field(default_factory=list)


@dataclass(slots=True)
class FlowDoWhile(FlowNode):
    condition: str = ""
    body: list[FlowNode] = field(default_factory=list)


@dataclass(slots=True)
class FlowCountLoop(FlowNode):
    count: str = ""
    counter: str = ""
    body: list[FlowNode] = field(default_factory=list)


@dataclass(slots=True)
class FlowForLoop(FlowNode):
    start: str = ""
    target: str = ""
    step: str = ""
    variable: str = ""
    body: list[FlowNode] = field(default_factory=list)


@dataclass(slots=True)
class FlowContinue(FlowNode):
    pass


@dataclass(slots=True)
class FlowBreak(FlowNode):
    pass


@dataclass(slots=True)
class FlowReturn(FlowNode):
    value: str = ""


@dataclass(slots=True)
class FlowEnd(FlowNode):
    pass


@dataclass(slots=True)
class FlowAst:
    nodes: list[FlowNode] = field(default_factory=list)
    diagnostics: list[FlowDiagnostic] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return not any(item.level == "error" for item in self.diagnostics)

    def walk(self) -> Iterable[FlowNode]:
        """按源顺序深度优先遍历所有流程节点。"""
        def visit(nodes: Iterable[FlowNode]):
            for node in nodes:
                yield node
                body_fields = ("then_body", "else_body", "body", "branches")
                for field_name in body_fields:
                    children = getattr(node, field_name, None)
                    if children:
                        yield from visit(children)
        yield from visit(self.nodes)


@dataclass(slots=True)
class _Frame:
    node: FlowNode
    body: list[FlowNode]
    tails: frozenset[str]
    indent: int = 0
    indented_body: bool = False
    # ``否则如果`` is represented as a nested FlowIf so the existing
    # renderer can emit ``else if``.  All frames in that chain share this
    # marker, allowing one ``如果结束`` to close the complete chain.
    condition_chain: object | None = None


class FlowAstBuilder:
    """把 ``Statement`` 列表构建为系统流程 AST。"""

    def build(self, statements: Iterable[Statement]) -> FlowAst:
        result = FlowAst()
        current = result.nodes
        stack: list[_Frame] = []
        statements = list(statements)
        for statement in statements:
            raw = statement.text or ""
            # 子程序内嵌 C++ 可能没有易源码命令文本，但仍是可执行语句。
            # 在解析命令前保留为普通指令，生成器再按 Statement 元数据展开正文。
            if statement.kind == "cpp_embed":
                current.append(FlowInstruction(statement.id, statement.source_position, raw))
                continue
            command, args = self._command(raw)
            if not command:
                continue
            canonical = self._canonical(command)
            command_key = flow_command_key(canonical)
            indent = self._indent(raw)
            if stack and indent > stack[-1].indent:
                stack[-1].indented_body = True
            # 无显式“如果结束”时，条件块由缩进结束。必须在处理分支
            # 之前判断，这样同级“否则”仍能接到当前条件块上。
            if command_key not in {"else", "else_if", "if_end", "if_true_end"}:
                while (stack and isinstance(stack[-1].node, FlowIf)
                       and not stack[-1].node.requires_end
                       and (stack[-1].indented_body or stack[-1].node.legacy_arrow)
                       and indent <= stack[-1].indent):
                    stack[-1].node.requires_end = False
                    stack.pop()
                    current = self._parent_body(stack) if stack else result.nodes
            # “判断”允许省略“判断尾”：同层后续判断仍是当前分支链，
            # 其余同层命令或更外层命令会按缩进结束当前判断块。
            while (stack and isinstance(stack[-1].node, FlowSwitch)
                   and indent <= stack[-1].indent):
                frame = stack[-1]
                switch = cast(FlowSwitch, frame.node)
                same_level_branch = command_key in {"switch", "judge_default"} and indent == frame.indent
                explicit_tail = command_key in {"judge_end", "judge_finish"}
                if same_level_branch or explicit_tail or switch.requires_end:
                    break
                stack.pop()
                current = self._parent_body(stack) if stack else result.nodes
            # Legacy arrow-style conditions do not have a stack frame.  Keep
            # this guard for callers that construct a non-required FlowIf
            # directly, but never hide a missing standard ``如果结束`` in modern code.
            tail_spec = flow_command_spec(command_key)
            if tail_spec and tail_spec.closes_block and command_key not in {"if_end", "if_true_end"}:
                while (stack and isinstance(stack[-1].node, FlowIf)
                       and not stack[-1].node.requires_end):
                    stack.pop()
                    current = self._parent_body(stack) if stack else result.nodes
            if command_key in {"else", "else_if"}:
                if not stack or not isinstance(stack[-1].node, FlowIf):
                    result.diagnostics.append(self._error("unexpected_branch", f"分支“{command}”没有对应的如果", statement))
                    continue
                frame = stack[-1]
                if not isinstance(frame.node, FlowIf):
                    continue
                if frame.node.has_else:
                    result.diagnostics.append(self._error(
                        "duplicate_branch",
                        f"条件块“{command}”之后不能再次添加分支",
                        statement,
                    ))
                    continue
                frame.node.has_else = True
                if command_key == "else_if":
                    nested = FlowIf(
                        statement.id,
                        statement.source_position,
                        args,
                        is_else_if=True,
                    )
                    frame.node.else_body.append(nested)
                    stack.append(_Frame(
                        nested,
                        nested.then_body,
                        frozenset({flow_pair_tail("if_start")}),
                        indent=indent,
                        condition_chain=frame.condition_chain,
                    ))
                    current = nested.then_body
                else:
                    current = frame.node.else_body
                continue
            if command_key in {"continue", "break"}:
                loop_control: FlowNode = (FlowContinue(statement.id, statement.source_position)
                                          if command_key == "continue"
                                          else FlowBreak(statement.id, statement.source_position))
                if command_key == "continue" and not any(self._is_loop(frame.node) for frame in stack):
                    result.diagnostics.append(self._error("continue_outside_loop", "“到循环尾”必须位于循环内", statement))
                if command_key == "break" and not any(self._is_loop(frame.node) for frame in stack):
                    result.diagnostics.append(self._error("break_outside_loop", "“跳出循环”必须位于循环内", statement))
                current.append(loop_control)
                continue
            if command_key == "return":
                current.append(FlowReturn(statement.id, statement.source_position, args))
                continue
            if command_key == "end":
                current.append(FlowEnd(statement.id, statement.source_position))
                continue
            # ``如果`` is the structured conditional form.  The legacy
            # ``如果真`` spelling remains available when a routine contains
            # no explicit condition blocks.
            if command_key in {"if_start", "if_true"}:
                # 条件块默认按缩进和下一个同级命令自动结束；标准命令
                # ``如果结束`` 可显式关闭整条条件链。
                conditional = FlowIf(statement.id, statement.source_position, args)
                conditional.legacy_arrow = flow_command_key(canonical) == "if_true"
                current.append(conditional)
                stack.append(_Frame(
                    conditional,
                    conditional.then_body,
                    flow_pair_tails(command_key),
                    indent=indent,
                    condition_chain=conditional,
                ))
                current = conditional.then_body
                continue
            if command_key == "judge_default":
                if (not stack or not isinstance(stack[-1].node, FlowSwitch)
                        or indent != stack[-1].indent):
                    result.diagnostics.append(self._error("unexpected_branch", "默认分支没有对应的判断块", statement))
                    continue
                frame = stack[-1]
                default_switch = cast(FlowSwitch, frame.node)
                if default_switch.has_default:
                    result.diagnostics.append(self._error("duplicate_branch", "判断块不能重复添加默认分支", statement))
                    continue
                default_switch.has_default = True
                frame.body = default_switch.else_body
                current = frame.body
                continue
            if command_key in {"switch", "judge_start"}:
                if (
                    command_key == "switch" and stack
                    and isinstance(stack[-1].node, FlowSwitch)
                    and indent == stack[-1].indent
                ):
                    if stack[-1].node.has_default:
                        result.diagnostics.append(self._error("duplicate_branch", "默认之后不能再次添加判断分支", statement))
                        continue
                    branch = FlowSwitch(statement.id, statement.source_position, args)
                    stack[-1].node.branches.append(branch)
                    stack[-1].body = branch.body
                    current = branch.body
                    continue
                switch = FlowSwitch(statement.id, statement.source_position, args)
                switch.requires_end = command_key == "judge_start"
                current.append(switch)
                stack.append(_Frame(
                    switch,
                    switch.body,
                    frozenset({flow_pair_tail(command_key)}),
                    indent=indent,
                ))
                current = switch.body
                continue
            tail = tail_spec.canonical_name if tail_spec and tail_spec.closes_block else ""
            if tail:
                if not stack:
                    result.diagnostics.append(self._error("unexpected_flow_tail", f"没有对应首部的流程尾：{command}", statement))
                    continue
                frame = stack[-1]
                if tail not in frame.tails:
                    result.diagnostics.append(self._error("mismatched_flow_tail", f"流程尾“{command}”与首部不匹配", statement))
                    continue
                if isinstance(frame.node, FlowDoWhile):
                    frame.node.condition = args
                if isinstance(frame.node, FlowIf) and command_key in {"if_end", "if_true_end"}:
                    chain = frame.condition_chain
                    while stack and isinstance(stack[-1].node, FlowIf) and stack[-1].condition_chain is chain:
                        stack.pop()
                else:
                    stack.pop()
                current = self._parent_body(stack) if stack else result.nodes
                continue
            start_info = self._start_info(canonical)
            if start_info:
                node_type, tails = start_info
                start_node = self._make_start(node_type, statement, args)
                current.append(start_node)
                body = self._body(start_node)
                stack.append(_Frame(start_node, body, tails, indent))
                current = body
                continue
            current.append(FlowInstruction(statement.id, statement.source_position, raw))

        for frame in reversed(stack):
            # 条件块和判断块可按缩进或子程序结尾隐式结束，同时保留显式尾部支持。
            if ((isinstance(frame.node, FlowIf) and not frame.node.requires_end)
                    or isinstance(frame.node, FlowSwitch) and not frame.node.requires_end):
                continue
            result.diagnostics.append(FlowDiagnostic(
                "error", "unclosed_flow", f"流程命令未找到对应尾部：{self._node_label(frame.node)}", frame.node.statement_id,
            ))
        return result

    @staticmethod
    def _command(text: str) -> tuple[str, str]:
        value = text.strip()
        if value.startswith("."):
            value = value[1:].lstrip()
        if not value:
            return "", ""
        for marker in ("（", "("):
            if marker in value:
                command, args = value.split(marker, 1)
                closing = "）" if marker == "（" else ")"
                if args.endswith(closing):
                    args = args[:-1]
                return command.strip(), args.strip()
        parts = value.split(None, 1)
        return parts[0], parts[1].strip() if len(parts) > 1 else ""

    @staticmethod
    def _indent(text: str) -> int:
        """返回按四列制表位展开后的行首空白宽度。"""
        prefix = text[: len(text) - len(text.lstrip())]
        return len(prefix.expandtabs(4))

    @staticmethod
    def _canonical(command: str) -> str:
        return canonical_flow_command(command) or command

    @classmethod
    def _start_info(cls, command: str):
        """根据注册表取得流程节点类型和配对尾部。"""
        spec = flow_command_spec(command)
        if spec is None or not spec.starts_block:
            return None
        node_types = {
            "if_start": FlowIf,
            "if_true": FlowIf,
            "switch": FlowSwitch,
            "while_start": FlowWhile,
            "do_start": FlowDoWhile,
            "count_start": FlowCountLoop,
            "for_start": FlowForLoop,
        }
        node_type = node_types.get(spec.key)
        tail = flow_pair_tail(spec.key)
        return (node_type, frozenset({tail})) if node_type and tail else None

    @staticmethod
    def _split_args(args: str) -> list[str]:
        """仅按顶层逗号拆分流程参数，保留嵌套表达式和字符串内容。"""
        result: list[str] = []
        start = 0
        stack: list[str] = []
        pairs = {")": "(", "）": "（", "]": "[", "】": "【", "}": "{"}
        quote: str | None = None
        escaped = False
        for index, character in enumerate(args):
            if quote is not None:
                if escaped:
                    escaped = False
                elif character == "\\" and quote in {'"', "'"}:
                    escaped = True
                elif character == quote:
                    quote = None
                continue
            if character in {'"', "'", "“", "‘"}:
                quote = {"“": "”", "‘": "’"}.get(character, character)
            elif character in "(（[【{":
                stack.append(character)
            elif character in ")）]】}":
                if stack and stack[-1] == pairs[character]:
                    stack.pop()
            elif character in ",，" and not stack:
                result.append(args[start:index].strip())
                start = index + 1
        result.append(args[start:].strip())
        return result

    def _make_start(self, node_type, statement: Statement, args: str) -> FlowNode:
        values = self._split_args(args) if args else []
        common = (statement.id, statement.source_position)
        if node_type is FlowIf:
            return FlowIf(*common, values[0] if values else "")
        if node_type is FlowSwitch:
            return FlowSwitch(*common, values[0] if values else "")
        if node_type is FlowWhile:
            return FlowWhile(*common, values[0] if values else "")
        if node_type is FlowDoWhile:
            return FlowDoWhile(*common)
        if node_type is FlowCountLoop:
            return FlowCountLoop(*common, values[0] if values else "", values[1] if len(values) > 1 else "")
        padded = (values + [""] * 4)[:4]
        return FlowForLoop(*common, padded[0], padded[1], padded[2], padded[3])

    @staticmethod
    def _body(node: FlowNode) -> list[FlowNode]:
        if isinstance(node, FlowIf):
            return node.then_body
        if isinstance(node, (FlowSwitch, FlowWhile, FlowDoWhile, FlowCountLoop, FlowForLoop)):
            return node.body
        raise TypeError(f"流程节点没有正文：{type(node).__name__}")

    @staticmethod
    def _parent_body(stack: list[_Frame]) -> list[FlowNode]:
        if not stack:
            return []
        frame = stack[-1]
        if isinstance(frame.node, FlowIf) and frame.node.has_else and frame.body is frame.node.then_body:
            return frame.node.else_body
        return frame.body

    @staticmethod
    def _is_loop(node: FlowNode) -> bool:
        return isinstance(node, (FlowWhile, FlowDoWhile, FlowCountLoop, FlowForLoop))

    @staticmethod
    def _node_label(node: FlowNode) -> str:
        return type(node).__name__.removesuffix("Node")

    @staticmethod
    def _error(code: str, message: str, statement: Statement) -> FlowDiagnostic:
        return FlowDiagnostic("error", code, message, statement.id)


def build_flow_ast(statements: Iterable[Statement]) -> FlowAst:
    """便捷入口，供校验器、编译器和编辑器调用。"""
    return FlowAstBuilder().build(statements)
