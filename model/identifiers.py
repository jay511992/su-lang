"""项目声明名称的统一标识符规则。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from model.ast import Program

# 声明允许汉字、半角英文字母、数字和半角下划线，首字符不能是数字。
# 只列出汉字区间，中文标点、全角数字和全角下划线不会被误当成字母。
IDENTIFIER_PATTERN = re.compile(
    r"[A-Za-z_\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]"
    r"[A-Za-z0-9_\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]*"
)
def is_identifier(value: object) -> bool:
    """返回值是否为合法的声明名称。"""
    return isinstance(value, str) and IDENTIFIER_PATTERN.fullmatch(value) is not None


def invalid_declaration_names(program: Program) -> dict[str, str]:
    """记录旧声明的非法名称，让用户可以逐个修正而不会被其他旧名称阻塞。"""
    result = {}
    for assembly in program.assemblies:
        nodes = [assembly, *assembly.global_variables, *assembly.assembly_variables,
                 *assembly.type_definitions]
        for definition in assembly.type_definitions:
            nodes.extend(definition.members)
        for routine in assembly.subroutines:
            nodes.extend([routine, *routine.parameters, *routine.variables])
        for raw_node in nodes:
            node: Any = raw_node
            if isinstance(node.name, str) and node.name.strip() and not is_identifier(node.name):
                result[node.id] = node.name
    return result
