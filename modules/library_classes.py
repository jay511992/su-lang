"""支持库类模块（.类 声明）到 IDE 类符号的桥接。

头文件用 ``@class`` / ``@class_handle`` / ``@method`` 标注类模块；这里把它们
解析为「库类信息」，并可进一步生成只读的虚拟类程序集，使 IDE 既有的
``class_for_type`` / ``object_class`` / ``resolve_method`` 链路无需改动即可识别
``对象.方法`` 调用。虚拟程序集只参与符号解析，不进入项目序列化与代码生成。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from model.ast import Assembly, DataType, Parameter, Program, Subroutine
from modules.header_parser import HeaderParser
from modules.header_paths import resolve_reference_header
from modules.symbols import LibraryFunction, LibraryParameter

LIBRARY_CLASS_ID_PREFIX = "libclass:"


@dataclass(frozen=True, slots=True)
class LibraryClassMethod:
    """类模块的一个成员方法（已去掉隐式 this 句柄参数）。"""
    name: str
    symbol: str
    parameters: tuple[LibraryParameter, ...]
    return_display_type: str
    description: str = ""


@dataclass(frozen=True, slots=True)
class LibraryClassInfo:
    """一个支持库类模块的可声明类型信息。"""
    name: str
    handle: str
    methods: tuple[LibraryClassMethod, ...]
    source: str = ""
    category: str = ""
    create_symbol: str = ""
    release_symbol: str = ""

    def method(self, name: str) -> LibraryClassMethod | None:
        return next((item for item in self.methods if item.name == name), None)


def load_library_classes(program: Program, project_root: str | Path | None = None) -> tuple[LibraryClassInfo, ...]:
    """按项目启用的模块引用头文件加载全部库类；解析失败的安全跳过。"""
    parser = HeaderParser()
    result: list[LibraryClassInfo] = []
    seen: set[str] = set()
    for reference in program.module_references:
        if not reference.enabled:
            continue
        for header in reference.headers:
            path = resolve_reference_header(reference.path, header, project_root)
            if path is None:
                continue
            try:
                symbols = parser.parse_file(path)
            except (OSError, ValueError, UnicodeError):
                continue
            functions = tuple(symbols.functions)
            for library_class in symbols.classes:
                if not library_class.name or library_class.name in seen:
                    continue
                seen.add(library_class.name)
                methods = tuple(
                    LibraryClassMethod(
                        name=method.display_name or method.name,
                        symbol=method.name,
                        parameters=method.parameters,
                        return_display_type=method.return_display_type or method.return_type,
                        description=method.description,
                    )
                    for method in library_class.methods
                )
                create_symbol, _ = _lifecycle_symbol(functions, library_class.name, ("创建实例", "创建"))
                release_symbol, release_name = _lifecycle_symbol(functions, library_class.name, ("释放", "释放实例"))
                method_list = list(methods)
                if release_symbol and not any(item.name == release_name for item in method_list):
                    # 生命周期命令在头文件里带 self 句柄参数；作为对象方法时同样隐式传入。
                    method_list.append(LibraryClassMethod(
                        name=release_name,
                        symbol=release_symbol,
                        parameters=(),
                        return_display_type="逻辑型",
                        description="释放类实例句柄",
                    ))
                result.append(LibraryClassInfo(
                    name=library_class.name,
                    handle=library_class.handle,
                    methods=tuple(method_list),
                    source=str(path),
                    category=library_class.category,
                    create_symbol=create_symbol,
                    release_symbol=release_symbol,
                ))
    return tuple(result)


def _lifecycle_symbol(
    functions: tuple[LibraryFunction, ...], class_name: str, names: tuple[str, ...],
) -> tuple[str, str]:
    """找到生命周期补充命令（允许且仅允许一个隐式 self 句柄参数）。"""
    for suffix in names:
        target = f"{class_name}.{suffix}"
        for function in functions:
            if function.display_name == target and len(function.parameters) <= 1:
                return function.name, suffix
    return "", ""


def _parameter_from_library(item: LibraryParameter) -> Parameter:
    label = item.display_type or item.type
    return Parameter(
        name=item.label,
        type=DataType(label) if label else DataType("通用型"),
        is_by_ref=item.is_by_ref,
        is_nullable=item.is_nullable or bool(item.default_value),
        is_array=item.is_array,
        remark=item.description,
    )


def library_class_assemblies(classes: tuple[LibraryClassInfo, ...]) -> tuple[Assembly, ...]:
    """把库类转换为只读虚拟类程序集，供 对象.方法 解析链复用。"""
    assemblies: list[Assembly] = []
    for info in classes:
        routines = [
            Subroutine(
                id=f"{LIBRARY_CLASS_ID_PREFIX}{info.name}.{method.name}",
                name=method.name,
                return_type=DataType(method.return_display_type or "无返回值"),
                parameters=[_parameter_from_library(item) for item in method.parameters],
                remark=method.description,
            )
            for method in info.methods
        ]
        assemblies.append(Assembly(
            id=f"{LIBRARY_CLASS_ID_PREFIX}{info.name}",
            name=info.name,
            is_class=True,
            subroutines=routines,
        ))
    return tuple(assemblies)


def program_with_library_classes(program: Program, project_root: str | Path | None = None) -> Program:
    """为编辑器和调用校验提供含支持库类的只读解析作用域。"""
    virtual = library_class_assemblies(load_library_classes(program, project_root))
    return replace(program, assemblies=[*program.assemblies, *virtual]) if virtual else program


def is_library_class_assembly(assembly: Assembly) -> bool:
    return assembly.id.startswith(LIBRARY_CLASS_ID_PREFIX)


def library_class_map(classes: tuple[LibraryClassInfo, ...]) -> dict[str, LibraryClassInfo]:
    return {item.name: item for item in classes}
