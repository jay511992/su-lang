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
_LEGACY_DEFAULT_PATTERNS = (
    (re.compile(r"全局变量(\d+)$"), "global_var{}"),
    (re.compile(r"数据类型(\d+)$"), "Type{}"),
    (re.compile(r"成员(\d+)$"), "member{}"),
    (re.compile(r"子程序(\d+)$"), "Subroutine{}"),
    (re.compile(r"程序集(\d+)$"), "Assembly{}"),
)
_LEGACY_DEFAULT_NAMES = {
    "主程序集": "MainAssembly",
    "_启动子程序": "_startup",
    "_启动窗口_创建完毕": "_window_created",
    "示例函数": "ExampleFunction",
    "模块入口": "ModuleEntry",
}


def is_identifier(value: object) -> bool:
    """返回值是否为合法的声明名称。"""
    return isinstance(value, str) and IDENTIFIER_PATTERN.fullmatch(value) is not None


def legacy_default_name(value: object) -> str | None:
    """返回旧版模板自动生成名称的英文迁移值；普通自定义中文名不匹配。"""
    if not isinstance(value, str):
        return None
    direct = _LEGACY_DEFAULT_NAMES.get(value)
    if direct is not None:
        return direct
    for pattern, template in _LEGACY_DEFAULT_PATTERNS:
        match = pattern.fullmatch(value)
        if match:
            return template.format(match.group(1))
    return None


def migrate_legacy_default_names(program: Program) -> bool:
    """迁移历史模板的中文声明名，避免打开旧项目时产生批量误报。"""
    changed = False
    replacements: dict[str, str] = {}

    def rename(node: Any) -> None:
        nonlocal changed
        name = getattr(node, "name", None)
        replacement = legacy_default_name(name)
        if replacement is not None and replacement != name:
            replacements[str(name)] = replacement
            node.name = replacement
            changed = True

    for assembly in program.assemblies:
        rename(assembly)
        for variable in (*assembly.global_variables, *assembly.assembly_variables):
            rename(variable)
        for definition in assembly.type_definitions:
            rename(definition)
            for member in definition.members:
                rename(member)
        for routine in assembly.subroutines:
            rename(routine)
            for parameter in routine.parameters:
                rename(parameter)
            for variable in routine.variables:
                rename(variable)

    if replacements:
        for assembly in program.assemblies:
            for routine in assembly.subroutines:
                for raw_node in (*routine.parameters, *routine.variables):
                    node: Any = raw_node
                    data_type = node.type
                    type_name = data_type.name
                    qualified = data_type.qualified_name
                    for old, new in replacements.items():
                        if type_name == old:
                            type_name = new
                        if qualified == old or qualified.startswith(f"{old}."):
                            qualified = new + qualified[len(old):]
                    if type_name != data_type.name or qualified != data_type.qualified_name:
                        node.type = type(data_type)(type_name, qualified, data_type.is_custom)
                data_type = routine.return_type
                type_name = data_type.name
                qualified = data_type.qualified_name
                for old, new in replacements.items():
                    if type_name == old:
                        type_name = new
                    if qualified == old or qualified.startswith(f"{old}."):
                        qualified = new + qualified[len(old):]
                if type_name != data_type.name or qualified != data_type.qualified_name:
                    routine.return_type = type(data_type)(type_name, qualified, data_type.is_custom)
    return changed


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
