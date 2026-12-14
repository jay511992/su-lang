"""类与对象的作用域解析，供补全、校验和代码生成共用。"""

from __future__ import annotations

from model.ast import Assembly, DataType, Parameter, Program, Subroutine, Variable
from model.declarations import named_declarations

LIFECYCLE_METHODS = frozenset({"_初始化", "_销毁"})


def _class_by_name(program: Program, name: str) -> Assembly | None:
    """按源码名称查找类；模块限定名允许退回到最后一段。"""
    value = str(name or "").strip()
    if not value:
        return None
    exact = next(
        (item for item in program.assemblies if item.is_class and item.name == value),
        None,
    )
    if exact is not None:
        return exact
    short = value.rsplit(".", 1)[-1].strip()
    if short and short != value:
        return next(
            (item for item in program.assemblies if item.is_class and item.name == short),
            None,
        )
    return None


def class_for_type(program: Program, data_type: DataType) -> Assembly | None:
    name = data_type.qualified_name or data_type.name
    return _class_by_name(program, name)


def base_class_for(program: Program, assembly: Assembly) -> Assembly | None:
    """返回类模块声明的直接基类；普通程序集和未声明基类返回 None。"""
    if not assembly.is_class or not assembly.base_class:
        return None
    return _class_by_name(program, assembly.base_class)


def class_ancestors(program: Program, assembly: Assembly) -> tuple[Assembly, ...]:
    """按由近到远返回基类链；遇到重复节点立即停止，交给校验器报环。"""
    result: list[Assembly] = []
    seen = {assembly.id}
    current = assembly
    while current.is_class:
        base = base_class_for(program, current)
        if base is None or base.id in seen:
            break
        result.append(base)
        seen.add(base.id)
        current = base
    return tuple(result)


def class_fields(program: Program, assembly: Assembly) -> list[tuple[Assembly, Variable]]:
    """返回自身与基类字段，派生类同名字段覆盖基类。"""
    members: dict[str, tuple[Assembly, Variable]] = {}
    for owner in (assembly, *class_ancestors(program, assembly)):
        for field in named_declarations(owner.assembly_variables):
            members.setdefault(field.name, (owner, field))
    return list(members.values())


def class_methods(program: Program, assembly: Assembly) -> list[tuple[Assembly, Subroutine]]:
    """返回自身与基类方法，派生类同名方法覆盖基类。"""
    members: dict[str, tuple[Assembly, Subroutine]] = {}
    for owner in (assembly, *class_ancestors(program, assembly)):
        for method in named_declarations(owner.subroutines):
            members.setdefault(method.name, (owner, method))
    return list(members.values())


def find_class_field(program: Program, assembly: Assembly, name: str) -> tuple[Assembly, Variable] | None:
    return next((item for item in class_fields(program, assembly) if item[1].name == name), None)


def find_class_method(program: Program, assembly: Assembly, name: str) -> tuple[Assembly, Subroutine] | None:
    return next((item for item in class_methods(program, assembly) if item[1].name == name), None)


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
    if assembly.is_class and routine is not None:
        # 类方法内可直接访问自身和基类字段；参数和局部变量稍后覆盖它们。
        for _owner, field in class_fields(program, assembly):
            if field.name:
                result[f"{assembly.name}.{field.name}"] = field
                result[field.name] = field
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
            field = find_class_field(program, parent_class, member)
            if field is not None:
                return class_for_type(program, field[1].type)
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
    return find_class_method(program, target, method_name)


def class_dependency_order(program: Program) -> list[Assembly]:
    """按基类和成员的值类型依赖排序；继承环和值类型环都明确拒绝。"""
    ordered: list[Assembly] = []
    visited: set[str] = set()
    value_active: set[str] = set()
    inheritance_active: set[str] = set()

    def visit(item: Assembly) -> None:
        if item.id in inheritance_active:
            names = {assembly.id: assembly.name for assembly in program.assemblies}
            chain = " → ".join(
                [*(names.get(node_id, node_id) for node_id in inheritance_active), item.name]
            )
            raise ValueError(f"类模块存在循环继承：{chain}")
        if item.id in value_active:
            raise ValueError(f"类成员存在循环值类型依赖：{item.name}")
        if item.id in visited:
            return
        inheritance_active.add(item.id)
        base = base_class_for(program, item)
        if base is not None:
            visit(base)
        inheritance_active.discard(item.id)
        value_active.add(item.id)
        for _owner, field in class_fields(program, item):
            dependency = class_for_type(program, field.type)
            if dependency is not None and not field.is_static:
                visit(dependency)
        value_active.remove(item.id)
        visited.add(item.id)
        ordered.append(item)

    for item in program.assemblies:
        if item.is_class:
            visit(item)
    return ordered
