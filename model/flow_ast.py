"""SuLang 系统流程 AST。

源文件中的流程命令是按行保存的（例如 ``.如果（条件）`` 和
``.判断循环尾（）``），本模块把这些线性语句转换为有嵌套关系的节点。
它不替换持久化层的 :class:`model.ast.Statement`，而是作为编译、校验和
编辑器分析使用的派生 AST，避免改变现有项目文件格式。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import ClassVar

from model.ast import SourcePosition, Statement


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
                body_fields = ("then_body", "else_body", "body")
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

    _STARTS: ClassVar[dict[str, tuple[type[FlowNode], frozenset[str]]]] = {
        "如果": (FlowIf, frozenset({"如果结束"})),
        "如果真": (FlowIf, frozenset({"如果结束"})),
        "判断循环首": (FlowWhile, frozenset({"判断循环尾"})),
        "循环判断首": (FlowDoWhile, frozenset({"循环判断尾"})),
        "计次循环首": (FlowCountLoop, frozenset({"计次循环尾"})),
        "变量循环首": (FlowForLoop, frozenset({"变量循环尾"})),
    }
    _TAIL_ALIASES: ClassVar[dict[str, str]] = {
        "判断循环尾": "判断循环尾", "wend": "判断循环尾",
        "循环判断尾": "循环判断尾", "loop": "循环判断尾",
        "计次循环尾": "计次循环尾", "CounterLoop": "计次循环尾",
        "变量循环尾": "变量循环尾", "next": "变量循环尾",
        "如果结束": "如果结束", "如果尾": "如果结束", "如果真尾": "如果结束", "endif": "如果结束",
        "判断尾": "判断尾",
    }

    def build(self, statements: Iterable[Statement]) -> FlowAst:
        result = FlowAst()
        current = result.nodes
        stack: list[_Frame] = []
        statements = list(statements)
        for statement in statements:
            raw = statement.text or ""
            command, args = self._command(raw)
            if not command:
                continue
            canonical = self._canonical(command)
            indent = self._indent(raw)
            if stack and indent > stack[-1].indent:
                stack[-1].indented_body = True
            # 无显式“如果结束”时，条件块由缩进结束。必须在处理分支
            # 之前判断，这样同级“否则”仍能接到当前条件块上。
            if canonical not in {"否则", "否则如果", "如果结束"}:
                while (stack and isinstance(stack[-1].node, FlowIf)
                       and not stack[-1].node.requires_end
                       and (stack[-1].indented_body or stack[-1].node.legacy_arrow)
                       and indent <= stack[-1].indent):
                    stack[-1].node.requires_end = False
                    stack.pop()
                    current = self._parent_body(stack) if stack else result.nodes
            # Legacy arrow-style conditions do not have a stack frame.  Keep
            # this guard for callers that construct a non-required FlowIf
            # directly, but never hide a missing standard ``如果结束`` in modern code.
            if canonical in {"判断循环尾", "循环判断尾", "计次循环尾", "变量循环尾"}:
                while (stack and isinstance(stack[-1].node, FlowIf)
                       and not stack[-1].node.requires_end):
                    stack.pop()
                    current = self._parent_body(stack) if stack else result.nodes
            if canonical in {"否则", "否则如果"}:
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
                if canonical == "否则如果":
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
                        frozenset({"如果结束"}),
                        indent=indent,
                        condition_chain=frame.condition_chain,
                    ))
                    current = nested.then_body
                else:
                    current = frame.node.else_body
                continue
            if canonical in {"到循环尾", "跳出循环"}:
                loop_control: FlowNode = (FlowContinue(statement.id, statement.source_position)
                                          if canonical == "到循环尾"
                                          else FlowBreak(statement.id, statement.source_position))
                if canonical == "到循环尾" and not any(self._is_loop(frame.node) for frame in stack):
                    result.diagnostics.append(self._error("continue_outside_loop", "“到循环尾”必须位于循环内", statement))
                if canonical == "跳出循环" and not any(self._is_loop(frame.node) for frame in stack):
                    result.diagnostics.append(self._error("break_outside_loop", "“跳出循环”必须位于循环内", statement))
                current.append(loop_control)
                continue
            if canonical == "返回":
                current.append(FlowReturn(statement.id, statement.source_position, args))
                continue
            if canonical == "结束":
                current.append(FlowEnd(statement.id, statement.source_position))
                continue
            # ``如果`` is the structured conditional form.  The legacy
            # ``如果真`` spelling remains available when a routine contains
            # no explicit condition blocks.
            if canonical in {"如果", "如果真"}:
                # 条件块默认按缩进和下一个同级命令自动结束；标准命令
                # ``如果结束`` 可显式关闭整条条件链。
                conditional = FlowIf(statement.id, statement.source_position, args)
                conditional.legacy_arrow = canonical == "如果真"
                current.append(conditional)
                stack.append(_Frame(
                    conditional,
                    conditional.then_body,
                    frozenset({"如果结束"}),
                    indent=indent,
                    condition_chain=conditional,
                ))
                current = conditional.then_body
                continue
            if canonical == "判断":
                current.append(FlowSwitch(statement.id, statement.source_position, args))
                continue
            tail = self._TAIL_ALIASES.get(canonical)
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
                if isinstance(frame.node, FlowIf) and tail == "如果结束":
                    chain = frame.condition_chain
                    while stack and isinstance(stack[-1].node, FlowIf) and stack[-1].condition_chain is chain:
                        stack.pop()
                else:
                    stack.pop()
                current = self._parent_body(stack) if stack else result.nodes
                continue
            start_info = self._STARTS.get(canonical)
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
            # 条件块使用缩进确定隐式尾部；也支持标准的显式“如果结束”。
            if isinstance(frame.node, FlowIf) and not frame.node.requires_end:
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
        aliases = {
            "ife": "如果", "if": "如果真", "switch": "判断", "while": "判断循环首",
            "else if": "否则如果", "elseif": "否则如果", "endif": "如果结束",
            "如果尾": "如果结束", "如果真尾": "如果结束",
            "dowhile": "循环判断首", "counter": "计次循环首", "for": "变量循环首",
            "continue": "到循环尾", "break": "跳出循环", "return": "返回", "end": "结束",
            "wend": "判断循环尾", "loop": "循环判断尾", "counterloop": "计次循环尾", "next": "变量循环尾",
        }
        return aliases.get(command.casefold(), command)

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
