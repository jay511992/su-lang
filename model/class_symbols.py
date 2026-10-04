"""类与对象的作用域解析，供补全、校验和代码生成共用。"""

from __future__ import annotations

from model.ast import Assembly, DataType, Parameter, Program, Subroutine, Variable

LIFECYCLE_METHODS = frozenset({"_初始化", "_销毁"})


def class_for_type(program: Program, data_type: DataType) -> Assembly | None:
    name = data_type.qualified_name or data_type.name
    return next((item for item in program.assemblies if item.is_class and item.name == name), None)


def scope_variables(
    program: Program, assembly: Assembly, routine: Subroutine | None = None,
) -> dict[str, Variable | Parameter]:
    """由外向内收集变量，同名参数和局部变量覆盖外层声明。"""
    result: dict[str, Variable | Parameter] = {}
    for owner in program.assemblies:
        if owner.is_class:
            continue
        for variable in owner.assembly_variables:
            if variable.name:
                result[f"{owner.name}.{variable.name}"] = variable
                if owner.id == assembly.id:
                    result[variable.name] = variable
        for variable in owner.global_variables:
            if variable.name:
                result[f"{owner.name}.{variable.name}"] = variable
                result.setdefault(variable.name, variable)
    if routine is not None:
        result.update((item.name, item) for item in routine.parameters if item.name)
        result.update((item.name, item) for item in routine.variables if item.name)
    return result


def object_class(
    program: Program, assembly: Assembly, routine: Subroutine | None, owner: str,
) -> Assembly | None:
    variables = scope_variables(program, assembly, routine)
    if owner in variables:
        return class_for_type(program, variables[owner].type)
    parent, dot, member = owner.rpartition(".")
    if dot:
        parent_class = object_class(program, assembly, routine, parent)
        if parent_class is not None:
            field = next((item for item in parent_class.assembly_variables if item.name == member), None)
            if field is not None:
                return class_for_type(program, field.type)
    return None


def resolve_method(
    program: Program, assembly: Assembly, routine: Subroutine | None, name: str,
) -> tuple[Assembly, Subroutine] | None:
    owner, dot, method_name = name.rpartition(".")
    if not dot:
        return None
    target = object_class(program, assembly, routine, owner)
    if target is None or not target.is_class or method_name in LIFECYCLE_METHODS:
        return None
    method = next((item for item in target.subroutines if item.name == method_name), None)
    return (target, method) if method is not None else None


def class_dependency_order(program: Program) -> list[Assembly]:
    """按成员的值类型依赖排序；值类型环会造成无限对象大小，明确拒绝。"""
    ordered: list[Assembly] = []
    visited: set[str] = set()
    active: set[str] = set()

    def visit(item: Assembly) -> None:
        if item.id in active:
            raise ValueError(f"类成员存在循环值类型依赖：{item.name}")
        if item.id in visited:
            return
        active.add(item.id)
        for field in item.assembly_variables:
            dependency = class_for_type(program, field.type)
            if dependency is not None and not field.is_static:
                visit(dependency)
        active.remove(item.id)
        visited.add(item.id)
        ordered.append(item)

    for item in program.assemblies:
        if item.is_class:
            visit(item)
    return ordered
