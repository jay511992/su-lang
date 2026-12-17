from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import chain

from model.ast import Assembly, Program, Subroutine
from model.class_symbols import class_fields
from model.declarations import is_blank_name, named_declarations
from model.dll_commands import dll_command_names
from model.resources import resource_reference_names
from model.source_identity import visible_value


def _names(values: Iterable[str]) -> tuple[str, ...]:
    """清理空名称并保持项目中的声明顺序。"""
    return tuple(dict.fromkeys(
        visible_value(value).strip()
        for value in values
        if visible_value(value).strip()
    ))


@dataclass(frozen=True, slots=True)
class EditorSymbolSet:
    """供编辑器高亮使用的项目符号分类。"""

    assemblies: tuple[str, ...] = ()
    user_functions: tuple[str, ...] = ()
    user_types: tuple[str, ...] = ()
    parameters: tuple[str, ...] = ()
    local_variables: tuple[str, ...] = ()
    global_variables: tuple[str, ...] = ()
    member_variables: tuple[str, ...] = ()
    components: tuple[str, ...] = ()
    library_functions: tuple[str, ...] = ()
    library_types: tuple[str, ...] = ()
    constants: tuple[str, ...] = ()
    resources: tuple[str, ...] = ()


def editor_symbols_for_routine(
    shared: EditorSymbolSet, program: Program, assembly: Assembly, routine: Subroutine,
) -> EditorSymbolSet:
    """复用项目符号，只补充当前函数的参数、局部变量和类成员。"""
    named = not is_blank_name(routine.name)
    class_members = (
        _names(field.name for _owner, field in class_fields(program, assembly))
        if assembly.is_class else ()
    )
    return replace(
        shared,
        parameters=_names(item.name for item in routine.parameters) if named else (),
        local_variables=_names(item.name for item in routine.variables) if named else (),
        member_variables=tuple(dict.fromkeys((*shared.member_variables, *class_members))),
    )


def collect_editor_symbols(
    program: Program,
    *,
    routine_ids: Iterable[str] | None = None,
) -> EditorSymbolSet:
    """收集项目符号；指定子程序后只收集这些子程序的局部作用域。"""
    selected_routines = None if routine_ids is None else set(routine_ids)
    routines = [
        routine
        for assembly in program.assemblies
        for routine in named_declarations(assembly.subroutines)
        if selected_routines is None or routine.id in selected_routines
    ]
    selected_classes = (
        [
            assembly for assembly in program.assemblies
            if assembly.is_class and any(
                routine.id in selected_routines for routine in assembly.subroutines
            )
        ]
        if selected_routines is not None else []
    )
    class_member_names = [
        field.name
        for assembly in selected_classes
        for _owner, field in class_fields(program, assembly)
    ]
    return EditorSymbolSet(
        assemblies=_names(assembly.name for assembly in program.assemblies if not assembly.is_class),
        user_functions=_names(chain(
            (routine.name for assembly in program.assemblies if not assembly.is_class for routine in assembly.subroutines),
            dll_command_names(program),
        )),
        user_types=_names([
            type_definition.name
            for assembly in program.assemblies
            for type_definition in named_declarations(assembly.type_definitions)
        ]),
        parameters=_names(
            parameter.name
            for routine in routines
            for parameter in routine.parameters
        ),
        local_variables=_names(
            variable.name
            for routine in routines
            for variable in routine.variables
        ),
        global_variables=_names(
            variable.name
            for assembly in program.assemblies
            if not assembly.is_class
            for variable in (*assembly.global_variables, *assembly.assembly_variables)
        ),
        member_variables=_names([
            *(member.name
              for assembly in program.assemblies
              for type_definition in named_declarations(assembly.type_definitions)
              for member in type_definition.members),
            *class_member_names,
        ]),
        components=_names(
            component.name
            for form in program.forms
            for component in form.components
        ),
        constants=_names(
            constant.name
            for constant in program.constants
        ),
        resources=_names(
            name for resource in program.resources
            for name in resource_reference_names(resource)
        ),
    )
