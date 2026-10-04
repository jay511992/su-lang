from __future__ import annotations

import re

from model.ast import DataType, Program
from model.declarations import named_declarations

BUILTIN_TYPE_NAMES = (
    "字节型", "短整数型", "整数型", "长整数型", "小数型", "双精度小数型",
    "逻辑型", "日期时间型", "文本型", "字节集", "子程序指针",
)
_TYPE_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*", re.UNICODE)


def is_unspecified_type(data_type: DataType) -> bool:
    """判断声明类型是否为空；空类型仅表示等待用户填写或使用默认转换。"""
    return not (data_type.qualified_name or data_type.name).strip()


def effective_value_type(data_type: DataType) -> DataType:
    """参数、变量和成员在转换阶段把空类型解释为整数型。"""
    return DataType("整数型") if is_unspecified_type(data_type) else data_type


def effective_return_type(data_type: DataType) -> DataType:
    """函数返回类型为空时按无返回值处理。"""
    return DataType("无返回值") if is_unspecified_type(data_type) else data_type


def type_choices(program: Program, allow_void: bool = False) -> list[str]:
    names = (["无返回值"] if allow_void else []) + list(BUILTIN_TYPE_NAMES)
    for assembly in program.assemblies:
        if assembly.is_class:
            names.append(assembly.name)
        for definition in named_declarations(assembly.type_definitions):
            names.append(f"{assembly.name}.{definition.name}")
    return list(dict.fromkeys(names))


def type_label(data_type: DataType) -> str:
    return data_type.qualified_name or data_type.name


def resolve_type(program: Program, value: str, current: DataType, allow_void: bool) -> DataType:
    name = value.strip()
    if not name:
        return DataType("")
    if current.is_custom and name in {current.name, type_label(current)}:
        return current
    if not _TYPE_NAME.fullmatch(name):
        raise ValueError("类型名称必须是有效的类型名或限定名称")
    if name == "无返回值" and not allow_void:
        raise ValueError("参数和变量不能使用无返回值类型")
    if name == "通用型":
        raise ValueError("通用型仅供内部使用，请选择具体类型")
    if any(item.is_class and item.name == name for item in program.assemblies):
        return DataType(name, name, True)
    matches = [
        (assembly, definition)
        for assembly in program.assemblies
        for definition in named_declarations(assembly.type_definitions)
        if name in {definition.name, f"{assembly.name}.{definition.name}"}
    ]
    if len(matches) > 1:
        raise ValueError("存在同名类型，请使用程序集限定名称")
    if matches:
        assembly, definition = matches[0]
        return DataType(definition.name, f"{assembly.name}.{definition.name}", True)
    return DataType(name, name if "." in name else "", False)
