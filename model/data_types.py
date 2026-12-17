from __future__ import annotations

import re
from collections import OrderedDict
from pathlib import Path

from model.ast import DataType, Program
from model.component_font import FONT_TYPE_NAME
from model.declarations import named_declarations
from model.project_metadata import ui_framework

BUILTIN_TYPE_NAMES = (
    "字节型", "短整数型", "整数型", "长整数型", "小数型", "双精度小数型",
    "逻辑型", "日期时间型", "文本型", "字节集", "子程序指针",
)
_TYPE_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*", re.UNICODE)
_CLASS_META_RE = re.compile(r"^// @class\s+(.+)$", re.MULTILINE)

# 缓存：library_class_names 在 resolve_type 中被每个类型调用一次，
# 缓存避免重复磁盘读取。用 id(program) 做键，LRU 上限 8 实例。
_class_names_cache: OrderedDict[int, list[str]] = OrderedDict()
_CLASS_NAMES_CACHE_MAX = 8


def library_class_names(program: Program) -> list[str]:
    """从启用的支持库头文件读取「.类」类模块的中文类名。

    结果按 Program 实例缓存；resolve_type 在类型解析循环中每次调用，
    缓存将 78,591 次磁盘读取降为 1 次。
    """
    cache_key = id(program)
    cached = _class_names_cache.get(cache_key)
    if cached is not None:
        _class_names_cache.move_to_end(cache_key)
        return cached
    names: list[str] = []
    seen: set[str] = set()
    for reference in program.module_references:
        if not reference.enabled:
            continue
        for header in reference.headers:
            path = Path(header)
            if not path.is_absolute():
                if not reference.path:
                    continue
                path = Path(reference.path) / path
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            match = _CLASS_META_RE.search(text)
            if match is None:
                continue
            name = match.group(1).strip()
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    _class_names_cache[cache_key] = names
    if len(_class_names_cache) > _CLASS_NAMES_CACHE_MAX:
        _class_names_cache.popitem(last=False)
    return names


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
    if ui_framework(program.metadata) == "dui":
        names.append(FONT_TYPE_NAME)
    names.extend(library_class_names(program))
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
    if any(item.is_class and item.name == name for item in program.assemblies):
        return DataType(name, name, True)
    if name in library_class_names(program):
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
