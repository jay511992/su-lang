"""易源码语法预检：保护字面量与备注，检查定界符及完整表达式。

只判断语法形态，不推断函数是否存在或参数类型。调用签名交给 call_validation，
流程配对交给 FlowAstBuilder，嵌入 C++ 由上层跳过。所有位置均对应原文 Unicode 字符。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import NoReturn

from modules.code_punctuation import normalize_code_punctuation
from modules.flow_commands import flow_command_key
from modules.system_keywords import match_system_keyword

_IDENTIFIER = re.compile(r"[A-Za-z_\u4e00-\u9fff][\w\u4e00-\u9fff]*")
_NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)[fFlLuU]*")
_ASSIGNMENTS = frozenset({"=", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<=", ">>="})
_BINARY = _ASSIGNMENTS | frozenset({
    "+", "-", "*", "/", "%", "&", "|", "^", "&&", "||",
    "==", "!=", "<", ">", "<=", ">=", "<<", ">>",
})
_PREFIX = frozenset({"+", "-", "!", "~", "*", "&", "++", "--"})
_MULTI_OPERATORS = tuple(sorted(_BINARY | {"++", "--", "->", "::"}, key=lambda value: (-len(value), value)))
_CLOSING = {")": "(", "]": "[", "}": "{"}
_OUTPUT_COMMANDS = frozenset({"打印输出", "输出", "打印", "等待输入"})
_MAX_NESTING = 128


@dataclass(frozen=True, slots=True)
class SourceSyntaxIssue:
    code: str
    message: str
    column: int


@dataclass(frozen=True, slots=True)
class StatementSyntax:
    # 只在分析副本中规范标点并用等长空格遮蔽备注，不改动 AST。
    text: str
    issue: SourceSyntaxIssue | None = None
    # 定界符残缺时停止调用解析，防止产生级联参数错误。
    complete: bool = True


@dataclass(frozen=True, slots=True)
class _Token:
    kind: str
    value: str
    start: int
    end: int


class _SyntaxFailure(Exception):
    def __init__(self, issue: SourceSyntaxIssue):
        self.issue = issue
        super().__init__(issue.message)


class SourceSyntaxValidator:
    """每个子程序使用独立实例，以保留跨语句块备注状态。"""

    def __init__(self) -> None:
        self._block_start: tuple[str, int] | None = None

    def analyze(self, text: str, statement_id: str = "") -> StatementSyntax:
        # 续行备注可能包含未配对引号；传入原备注状态，避免影响结束标记后的代码。
        value = (normalize_code_punctuation("/*" + text)[2:] if self._block_start is not None
                 else normalize_code_punctuation(text))
        visible = list(value)
        tokens: list[_Token] = []
        stack: list[_Token] = []
        index = 0
        structure_issue: SourceSyntaxIssue | None = None
        while index < len(value):
            if self._block_start is not None or value.startswith("/*", index):
                if self._block_start is None:
                    self._block_start = (statement_id, index + 1)
                    end = value.find("*/", index + 2)
                else:
                    end = value.find("*/", index)
                stop = len(value) if end < 0 else end + 2
                visible[index:stop] = " " * (stop - index)
                index = stop
                if end >= 0:
                    self._block_start = None
                continue
            character = value[index]
            if character.isspace():
                index += 1
                continue
            if value.startswith("//", index) or _is_remark(value, index):
                # 注释掉的流程行以 ".'" 开头，点号本身也属于备注，不能
                # 留给语句解析器产生“无法识别的语句：.”。
                remark_start = index
                if (
                    character in {"'", "‘"}
                    and value[:index].rstrip().endswith((".", "．"))
                ):
                    remark_start = index - 1
                visible[remark_start:] = " " * (len(value) - remark_start)
                tokens[:] = [token for token in tokens if token.start < remark_start]
                break
            if character in {"\"", "'"}:
                end = _quote_end(value, index)
                if end < 0:
                    issue = SourceSyntaxIssue("syntax_unclosed_string", "字符串或字符文本缺少结束引号", index + 1)
                    return StatementSyntax("".join(visible), issue, complete=False)
                tokens.append(_Token("literal", value[index:end], index, end))
                index = end
                continue
            keyword = match_system_keyword(value, index)
            if keyword is not None and not _starts_keyword_call(
                tokens, value, index + len(keyword.name), keyword.kind,
            ):
                kind = "literal" if keyword.kind == "literal" else "symbol"
                tokens.append(_Token(kind, keyword.cpp, index, index + len(keyword.name)))
                index += len(keyword.name)
                continue
            match = _NUMBER.match(value, index) or _IDENTIFIER.match(value, index)
            if match is not None:
                kind = "identifier" if _IDENTIFIER.fullmatch(match.group()) else "literal"
                tokens.append(_Token(kind, match.group(), index, match.end()))
                index = match.end()
                continue
            operator = next((item for item in _MULTI_OPERATORS if value.startswith(item, index)), character)
            # 乘号是生成器直接支持的易源码运算符，规范时保持字符位置。
            token = _Token("symbol", "*" if operator == "×" else operator, index, index + len(operator))
            tokens.append(token)
            if operator in "([{":
                stack.append(token)
                if len(stack) > _MAX_NESTING:
                    issue = SourceSyntaxIssue("syntax_nesting_limit", f"表达式嵌套超过 {_MAX_NESTING} 层", index + 1)
                    return StatementSyntax("".join(visible), issue, complete=False)
            elif operator in _CLOSING:
                if not stack or stack[-1].value != _CLOSING[operator]:
                    structure_issue = structure_issue or SourceSyntaxIssue(
                        "syntax_unexpected_bracket", f"多余或不匹配的右括号：{text[index]}", index + 1,
                    )
                else:
                    stack.pop()
            index = token.end
        clean = "".join(visible)
        if structure_issue is None and stack:
            opening = stack[-1]
            structure_issue = SourceSyntaxIssue(
                "syntax_unclosed_bracket", f"左括号未闭合：{text[opening.start]}", opening.start + 1,
            )
        if structure_issue is not None:
            return StatementSyntax(clean, structure_issue, complete=False)
        if not tokens:
            return StatementSyntax(clean)
        parser = _StatementParser(tokens, text, clean)
        try:
            parser.validate()
        except _SyntaxFailure as error:
            return StatementSyntax(clean, error.issue)
        return StatementSyntax(clean)

    def finish(self) -> tuple[str, SourceSyntaxIssue] | None:
        """子程序末尾统一报告未闭合备注，定位到最初的起始标记。"""
        if self._block_start is None:
            return None
        statement_id, column = self._block_start
        return statement_id, SourceSyntaxIssue("syntax_unclosed_comment", "块备注缺少结束标记 */", column)


def _quote_end(value: str, start: int) -> int:
    escaped = False
    for index in range(start + 1, len(value)):
        character = value[index]
        if escaped:
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == value[start]:
            return index + 1
    return -1


def _is_remark(value: str, index: int) -> bool:
    """单引号整行备注及行尾备注不参与语法分析，闭合字符文本仍是字面量。

    易语言把注释掉的流程行写成 ``.' 如果真 (...)``，单引号前有一个点号。
    这里也要识别为备注，否则会被当成缺少结束引号的字符串。
    """
    if value[index] not in {"'", "‘"}:
        return False
    prefix = value[:index]
    if not prefix.strip():
        return True
    if prefix.rstrip().endswith((".", "．")):
        return True
    return value[index - 1].isspace() and _quote_end(value, index) < 0


def _starts_keyword_call(
    tokens: list[_Token],
    value: str,
    end: int,
    kind: str,
) -> bool:
    """保留“等于 (a, b)”函数式系统命令及用户同名函数。"""
    if kind != "binary":
        return False
    following = end
    while following < len(value) and value[following].isspace():
        following += 1
    if following >= len(value) or value[following] != "(":
        return False
    if not tokens:
        return True
    return tokens[-1].value in _BINARY | _PREFIX | {"(", "[", "{", ",", "?", ":"}


class _StatementParser:
    """检查表达式是否完整消费；不建立求值 AST，也不引入类型判断。"""

    def __init__(self, tokens: list[_Token], source: str, clean: str):
        self.tokens = tokens
        self.source = source
        self.clean = clean
        self.index = 0
        self.depth = 0

    def _value(self) -> str:
        return self.tokens[self.index].value if self.index < len(self.tokens) else ""

    def _fail(self, code: str, message: str, token: _Token | None = None) -> NoReturn:
        if token is None:
            token = self.tokens[min(self.index, len(self.tokens) - 1)]
        raise _SyntaxFailure(SourceSyntaxIssue(code, message, token.start + 1))

    def validate(self) -> None:
        start = 1 if self._value() == "." else 0
        first = self.tokens[start] if start < len(self.tokens) else self.tokens[0]
        command = first.value if first.kind == "identifier" else ""
        command_end = start + 1
        # 注册表允许多词英文别名；仍以当前流程注册表作为唯一命名来源。
        if command_end < len(self.tokens) and self.tokens[command_end].kind == "identifier":
            combined = command + " " + self.tokens[command_end].value
            if flow_command_key(combined):
                command, command_end = combined, command_end + 1
        flow_key = flow_command_key(command) if command else ""
        system_command = command in _OUTPUT_COMMANDS
        if flow_key or system_command:
            self.index = command_end
            expression_command = flow_key == "return" or command in {"打印输出", "输出", "打印"}
            empty_return = (flow_key == "return" and self._value() == "("
                            and self.index + 1 < len(self.tokens)
                            and self.tokens[self.index + 1].value == ")")
            if expression_command and not empty_return and self._value() not in {"", ";"}:
                self._expression()
            elif self._value() == "(":
                self.index += 1
                self._arguments(")", allow_empty=True)
            elif self._value() and self._value() != ";":
                self._expression()
                while self._value() == ",":
                    self.index += 1
                    self._expression()
            elif command in {"打印输出", "输出", "打印"}:
                self._fail("syntax_missing_expression", f"命令“{command}”缺少输出表达式", first)
            self._finish()
            return
        if start or not self._recognized_statement():
            self._fail(
                "syntax_unknown_statement", f"无法识别的语句：{self.clean.strip()}", self.tokens[0],
            )
        self._expression()
        self._finish()

    def _recognized_statement(self) -> bool:
        if self._value() == "#":
            return True
        depth = 0
        for token in self.tokens:
            if depth == 0 and token.value in _ASSIGNMENTS:
                return True
            if token.value in "([{":
                depth += 1
            elif token.value in _CLOSING:
                depth -= 1
        index = 0
        if self.tokens[index].kind != "identifier":
            return False
        index += 1
        while index < len(self.tokens):
            value = self.tokens[index].value
            if value == "(":
                return True
            if value in {".", "->", "::"}:
                if index + 1 >= len(self.tokens) or self.tokens[index + 1].kind != "identifier":
                    return False
                index += 2
                continue
            if value == "[":
                # 支持“数组 [下标].方法 (...)”这类数组元素成员调用；
                # 直接跳到匹配的右方括号后再判断后续调用或成员。
                depth = 0
                while index < len(self.tokens):
                    current = self.tokens[index].value
                    if current == "[":
                        depth += 1
                    elif current == "]":
                        depth -= 1
                        if depth == 0:
                            index += 1
                            break
                    index += 1
                else:
                    return False
                continue
            return False
        return False

    def _finish(self) -> None:
        # 单个分号兼容已有源码；重复分号、多个语句和其他尾随内容必须显式报错。
        if self._value() == ";" and self.index == len(self.tokens) - 1:
            self.index += 1
        if self.index < len(self.tokens):
            start = self.tokens[self.index].start
            stop = self.tokens[-1].end
            self._fail("syntax_trailing_text", f"语句后存在多余内容：{self.source[start:stop]}")

    def _expression(self) -> None:
        self.depth += 1
        try:
            if self.depth > _MAX_NESTING:
                self._fail("syntax_nesting_limit", f"表达式嵌套超过 {_MAX_NESTING} 层")
            self._expression_body()
        finally:
            self.depth -= 1

    def _expression_body(self) -> None:
        self._primary()
        while self._value() in _BINARY:
            operator = self.tokens[self.index]
            self.index += 1
            if not self._value() or self._value() in {")", "]", "}", ",", ";"}:
                self._fail("syntax_missing_operand", f"运算符“{operator.value}”缺少右侧表达式", operator)
            self._primary()
        if self._value() == "?":
            question = self.tokens[self.index]
            self.index += 1
            self._expression()
            if self._value() != ":":
                self._fail("syntax_missing_colon", "条件表达式缺少冒号及另一分支", question)
            self.index += 1
            self._expression()

    def _primary(self) -> None:
        while self._value() in _PREFIX:
            prefix = self.tokens[self.index]
            self.index += 1
            if not self._value() or self._value() in {")", "]", "}", ",", ";"}:
                self._fail("syntax_missing_operand", f"运算符“{prefix.value}”缺少操作数", prefix)
        if self.index >= len(self.tokens):
            self._fail("syntax_missing_expression", "缺少表达式")
        token = self.tokens[self.index]
        self.index += 1
        if token.value == "#":
            if self.index >= len(self.tokens) or self.tokens[self.index].kind not in {"identifier", "literal"}:
                self._fail("syntax_missing_reference", "井号后缺少常量或资源名称", token)
            self.index += 1
        elif token.value == "(":
            self._expression()
            if self._value() != ")":
                self._fail("syntax_expected_separator", "表达式之间缺少运算符")
            self.index += 1
        elif token.value == "{":
            self._arguments("}", allow_empty=False)
        elif token.kind not in {"identifier", "literal"}:
            self._fail("syntax_unexpected_token", f"表达式中存在无效符号：{self.source[token.start:token.end]}", token)
        while self.index < len(self.tokens):
            postfix = self.tokens[self.index]
            if postfix.value == "(":
                self.index += 1
                self._arguments(")", allow_empty=True)
            elif postfix.value == "[":
                self.index += 1
                self._expression()
                if self._value() != "]":
                    self._fail("syntax_expected_separator", "下标表达式之间缺少运算符")
                self.index += 1
            elif postfix.value in {".", "->", "::"}:
                self.index += 1
                if self.index >= len(self.tokens) or self.tokens[self.index].kind != "identifier":
                    self._fail("syntax_missing_member", "成员访问符后缺少名称", postfix)
                self.index += 1
            elif postfix.value in {"++", "--"}:
                self.index += 1
            else:
                break

    def _arguments(self, closing: str, *, allow_empty: bool) -> None:
        while self._value() != closing:
            # 空参数槽由签名校验处理，以保留支持库可选参数及每次调用合并诊断。
            if self._value() != "," or not allow_empty:
                self._expression()
            if self._value() == closing:
                break
            if self._value() != ",":
                self._fail("syntax_expected_separator", "参数或元素之间缺少逗号或运算符")
            self.index += 1
        self.index += 1
