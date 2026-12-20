"""识别易模块解包时只有条件首行带禁用标记的代码块。"""

import re
from dataclasses import dataclass

from model.ast import Assembly, Statement

_HEAD = re.compile(r"\.'\s*(如果真?)\s*[(（]")


@dataclass
class _Condition:
    indent: str
    command: str
    branch: Statement | None = None


def _disable(statement: Statement, indent: str) -> None:
    statement.text = indent + "' " + statement.text[len(indent):]
    statement.kind = "raw"


def _repair(statements: list[Statement]) -> int:
    stack: list[_Condition] = []
    count = 0
    for statement in statements:
        line = statement.text.lstrip()
        if not line or line.startswith("'"):
            continue
        indent = statement.text[:len(statement.text) - len(line)]
        if head := _HEAD.match(line):
            if stack and (indent == stack[-1].indent or not indent.startswith(stack[-1].indent)):
                stack.clear()
            stack.append(_Condition(indent, head[1]))
            continue
        if not stack or line.startswith(".'"):
            continue
        block = stack[-1]
        token = line.rstrip()
        if indent == block.indent:
            if token == ".否则" and block.command == "如果" and block.branch is None:
                block.branch = statement
                continue
            if token == f".{block.command}结束":
                stack.pop()
                if block.branch is not None:
                    _disable(block.branch, indent)
                    count += 1
                _disable(statement, indent)
                count += 1
                continue
        # 遇到可执行正文或不匹配的结构时保留原文，由正常流程校验报告错误。
        stack.clear()
    return count


def repair_disabled_conditions(assembly: Assembly, warnings: list[str]) -> None:
    affected = []
    total = 0
    for routine in assembly.subroutines:
        if count := _repair(routine.statements):
            affected.append(f"{routine.name}（{count}）")
            total += count
    if total:
        warnings.append(f"{assembly.name}：已按禁用条件头注释 {total} 条分支或结束行，涉及{'、'.join(affected)}")
