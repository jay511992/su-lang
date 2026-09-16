"""模块引用构建字段的规范化与安全校验。"""

from __future__ import annotations

import re
from pathlib import Path

_MACRO_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LIBRARY_NAME_PATTERN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")
_PACKAGE_NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_.+-]*")
_LIBRARY_SUFFIXES = {".a", ".lib", ".dll", ".so", ".dylib"}


def is_library_path(value: str) -> bool:
    """判断链接项是库文件路径还是普通库名。"""
    token = str(value).strip()
    path = Path(token)
    return (
        path.is_absolute()
        or path.suffix.casefold() in _LIBRARY_SUFFIXES
        or "/" in token
        or "\\" in token
    )


def normalize_compile_definition(value: str) -> str:
    """校验编译宏并移除可选的 ``-D`` 前缀。"""
    definition = str(value).strip().removeprefix("-D")
    name, separator, macro_value = definition.partition("=")
    if not _MACRO_NAME_PATTERN.fullmatch(name):
        raise ValueError(f"编译宏名称无效：{value}")
    if separator:
        if any(character in macro_value for character in ("\r", "\n", ";")):
            raise ValueError(f"编译宏值包含不安全字符：{value}")
        for index, character in enumerate(macro_value):
            if character != '"':
                continue
            preceding_backslashes = 0
            cursor = index - 1
            while cursor >= 0 and macro_value[cursor] == "\\":
                preceding_backslashes += 1
                cursor -= 1
            if preceding_backslashes % 2 == 0:
                raise ValueError(f"编译宏值中的引号必须转义：{value}")
    return definition


def validate_library_name(value: str) -> str:
    """校验不带路径的链接库名称，防止其被解释为构建参数。"""
    library = str(value).strip().removeprefix("-l")
    if not _LIBRARY_NAME_PATTERN.fullmatch(library):
        raise ValueError(f"链接库名无效：{value}")
    return library


def validate_package_name(value: str) -> str:
    """校验传给 CMake ``find_package`` 的包名。"""
    package = str(value).strip()
    if not _PACKAGE_NAME_PATTERN.fullmatch(package):
        raise ValueError(f"CMake 包名无效：{value}")
    return package
