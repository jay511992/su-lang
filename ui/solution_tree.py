from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from model.ast import Assembly, Parameter, Program, Variable
from model.build_configuration import BuildConfiguration
from model.reference_kinds import (
    MODULE_CATEGORY,
    NATIVE_DEPENDENCY_CATEGORY,
    REFERENCE_CATEGORY,
    REFERENCE_KIND_LABELS,
    SUPPORT_LIBRARY_CATEGORY,
    reference_category,
    reference_kind_label,
)
from model.resources import RESOURCE_KINDS
from storage.source_identity import visible_value

REFERENCE_CATEGORIES = {
    "project": (REFERENCE_KIND_LABELS["project"], "program"),
    "static_library": (REFERENCE_KIND_LABELS["static_library"], "library"),
    "dynamic_library": (REFERENCE_KIND_LABELS["dynamic_library"], "library"),
    "module_library": (REFERENCE_KIND_LABELS["module_library"], "library"),
    "include_directory": (REFERENCE_KIND_LABELS["include_directory"], "source_folder"),
    "source_directory": (REFERENCE_KIND_LABELS["source_directory"], "sources_root"),
    "package": (REFERENCE_KIND_LABELS["package"], "references_root"),
}


@dataclass(slots=True)
class SolutionNode:
    label: str
    kind: str
    node_id: str
    tooltip: str = ""
    icon: str = ""
    expanded: bool = False
    muted: bool = False
    children: list[SolutionNode] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, self.node_id

    @property
    def search_text(self) -> str:
        return f"{self.label}\n{self.tooltip}".replace("\\", "/").casefold()


def source_path(relative_path: str) -> PurePosixPath:
    return PurePosixPath(relative_path.replace("\\", "/"))


def _name_key(name: str) -> tuple[str | int, ...]:
    return tuple(int(part) if part.isdecimal() else part.casefold() for part in re.split(r"(\d+)", name))


def _visible_name(item: object) -> str:
    """返回树形节点可显示的声明名称。"""
    return visible_value(getattr(item, "name", "")).strip()


def _named_items(items):
    """只保留有可见名称的声明，保留原列表和 AST 顺序不变。"""
    return [item for item in items if _visible_name(item)]


def _module_assembly_ids(program: Program) -> set[str]:
    """返回由模块引用引入的程序集，项目树把这些节点归到模块下。"""
    return _metadata_ids(program, "module_assembly_ids")


def _module_constant_ids(program: Program) -> set[str]:
    """返回由模块引用引入的常量，工程常量表不再重复展示。"""
    return _metadata_ids(program, "module_constant_ids")


def _metadata_ids(program: Program, key: str) -> set[str]:
    mapping = program.metadata.get(key)
    if not isinstance(mapping, dict):
        return set()
    result: set[str] = set()
    for values in mapping.values():
        if isinstance(values, list):
            result.update(item for item in values if isinstance(item, str))
    return result


def _group(label: str, kind: str, node_id: str, children: list[SolutionNode], *, icon: str = "") -> SolutionNode:
    return SolutionNode(f"{label} ({len(children)})", kind, node_id, children=children, icon=icon)


def _variable_node(variable: Parameter | Variable, kind: str) -> SolutionNode:
    modifiers = " · 数组" if variable.is_array else ""
    name = visible_value(variable.name)
    return SolutionNode(name, kind, variable.id,
                        tooltip=f"{name} : {variable.type.name}{modifiers}\n{variable.remark}")


def _assembly_node(assembly: Assembly) -> SolutionNode:
    assembly_name = visible_value(assembly.name)
    node = SolutionNode(assembly_name, "assembly", assembly.id,
                        tooltip=f"{'类模块' if assembly.is_class else '程序集'}：{assembly_name}\n{assembly.remark}")
    assembly_variables = _named_items(assembly.assembly_variables)
    if assembly_variables:
        label = "类成员" if assembly.is_class else "程序集变量"
        kind = "class_members" if assembly.is_class else "assembly_variables"
        item_kind = "class_member" if assembly.is_class else "assembly_variable"
        node.children.append(_group(label, kind, assembly.id, [
            _variable_node(variable, item_kind) for variable in assembly_variables
        ]))
    global_variables = _named_items(assembly.global_variables)
    if global_variables:
        node.children.append(_group("全局变量", "globals", assembly.id, [
            _variable_node(variable, "global_variable") for variable in global_variables
        ]))
    type_definitions = _named_items(assembly.type_definitions)
    if type_definitions:
        definitions = []
        for definition in type_definitions:
            members = _named_items(definition.members)
            definitions.append(SolutionNode(
                _visible_name(definition), "type_definition", definition.id,
                tooltip=f"{definition.kind} {_visible_name(definition)}\n{definition.remark}",
                icon="class" if definition.kind == "class" else "type_definition",
                children=[_variable_node(member, "type_member") for member in members],
            ))
        node.children.append(_group("数据类型", "types", assembly.id, definitions))
    subroutines = _named_items(assembly.subroutines)
    if subroutines:
        routines = []
        for routine in subroutines:
            parameters = _named_items(routine.parameters)
            variables = _named_items(routine.variables)
            signature = ", ".join(f"{_visible_name(parameter)}: {visible_value(parameter.type.name)}" for parameter in parameters)
            routine_node = SolutionNode(
                _visible_name(routine), "subroutine", routine.id,
                tooltip=f"{_visible_name(routine)}({signature}) → {routine.return_type.name}\n{routine.remark}",
            )
            if parameters:
                routine_node.children.append(_group("参数", "parameters", routine.id, [
                    _variable_node(parameter, "parameter") for parameter in parameters
                ]))
            if variables:
                routine_node.children.append(_group("局部变量", "variables", routine.id, [
                    _variable_node(variable, "variable") for variable in variables
                ]))
            routines.append(routine_node)
        node.children.append(_group("子程序", "subroutines", assembly.id, routines))
    return node


def _subroutine_node(routine) -> SolutionNode:
    """返回代码文件树中的精简函数节点。"""
    parameters = _named_items(routine.parameters)
    signature = ", ".join(f"{_visible_name(parameter)}: {visible_value(parameter.type.name)}" for parameter in parameters)
    return SolutionNode(
        _visible_name(routine),
        "subroutine",
        routine.id,
        tooltip=f"{_visible_name(routine)}({signature}) → {routine.return_type.name}\n{routine.remark}",
        icon="subroutine",
    )


def _reference_item_node(reference, label: str, icon: str) -> SolutionNode:
    return SolutionNode(
        _visible_name(reference) if reference.enabled else f"{_visible_name(reference)}（禁用）",
        "module_reference", reference.id, icon=icon, muted=not reference.enabled,
        tooltip=f"{label}：{_visible_name(reference)}\n{reference.path or '未配置路径'}\n"
                f"{'已启用' if reference.enabled else '已禁用'}\n"
                f"{('支持库：' + reference.module_id + ' · ' + reference.module_version) if reference.module_id else ''}\n"
                f"{reference.remark}",
    )


def build_solution_tree(program: Program, configuration: BuildConfiguration | None = None) -> SolutionNode:
    """Project the document into navigation nodes without modifying source or AST order."""
    del configuration
    root = SolutionNode(program.name, "program", program.id,
                        tooltip=f"项目：{program.name}\n{len(program.code_files)} 个代码文件")
    code_file_count = sum(item.file_kind == "code" for item in program.code_files)
    sources = SolutionNode(f"源文件 ({code_file_count})", "sources_root", program.id,
                           tooltip="项目清单中的 .su 纯文本文件，按相对目录归类；展开文件可查看声明。")
    root.children.append(sources)
    folders = {".": sources}
    assemblies = {assembly.id: assembly for assembly in program.assemblies}
    module_assembly_ids = _module_assembly_ids(program)
    for folder_name in program.metadata.get("source_folders", []):
        if not isinstance(folder_name, str):
            continue
        parent = sources
        current_path = PurePosixPath()
        for part in source_path(folder_name).parts:
            current_path /= part
            folder_id = current_path.as_posix()
            if folder_id not in folders:
                folders[folder_id] = SolutionNode(part, "source_folder", folder_id,
                                                  tooltip=f"源码目录：{folder_id}")
                parent.children.append(folders[folder_id])
            parent = folders[folder_id]
    for code_file in program.code_files:
        if code_file.file_kind != "code":
            continue
        path = source_path(code_file.relative_path)
        parent = sources
        current_path = PurePosixPath()
        for part in path.parts[:-1]:
            current_path /= part
            folder_id = current_path.as_posix()
            if folder_id not in folders:
                folders[folder_id] = SolutionNode(part, "source_folder", folder_id,
                                                  tooltip=f"源码目录：{folder_id}")
                parent.children.append(folders[folder_id])
            parent = folders[folder_id]
        file_node = SolutionNode(path.name, "code_file", code_file.id,
                                 tooltip=f"{path.as_posix()}\n代码文件：{code_file.name}\n格式：.su 纯文本")
        parent.children.append(file_node)
        file_node.children.extend(
            _assembly_node(assemblies[assembly_id])
            for assembly_id in code_file.assembly_ids
            if assembly_id in assemblies and assembly_id not in module_assembly_ids
        )
    for folder in folders.values():
        folder.children.sort(key=lambda node: (node.kind != "source_folder", _name_key(node.label)))

    visible_references = _named_items(program.module_references)
    references = SolutionNode(f"引用 ({len(visible_references)})", "references_root", program.id,
                              tooltip="项目级模块依赖，按引用类型归类。")
    root.children.append(references)
    reference_kinds = list(REFERENCE_CATEGORIES)
    reference_kinds.extend(sorted({item.kind for item in program.module_references} - REFERENCE_CATEGORIES.keys()))
    for kind in reference_kinds:
        members = sorted(
            _named_items(item for item in visible_references if item.kind == kind),
            key=lambda item: _name_key(_visible_name(item)),
        )
        if not members:
            continue
        label, icon = REFERENCE_CATEGORIES.get(kind, (f"其他引用 · {kind}", "references_root"))
        references.children.append(_group(label, "reference_group", kind, [
            _reference_item_node(reference, label, icon) for reference in members
        ], icon=icon))
    return root


def build_modern_solution_tree(program: Program, configuration: BuildConfiguration | None = None) -> SolutionNode:
    """按易语言习惯投影项目分类，根节点只承载元数据。"""
    classic = build_solution_tree(program, configuration)
    visible_references = _named_items(program.module_references)
    module_assembly_ids = _module_assembly_ids(program)
    reference_kinds = list(REFERENCE_CATEGORIES)
    reference_kinds.extend(sorted({item.kind for item in visible_references} - REFERENCE_CATEGORIES.keys()))
    assemblies_by_id = {assembly.id: assembly for assembly in program.assemblies}
    module_assembly_map = program.metadata.get("module_assembly_ids")
    if not isinstance(module_assembly_map, dict):
        module_assembly_map = {}
    module_constant_map = program.metadata.get("module_constant_ids")
    if not isinstance(module_constant_map, dict):
        module_constant_map = {}
    constants_by_id = {constant.id: constant for constant in program.constants}

    def module_children(reference) -> list[SolutionNode]:
        """模块引用只展开类模块、函数和常量名称，不生成变量和参数节点。"""
        ids = module_assembly_map.get(reference.module_id)
        module_assemblies = []
        if isinstance(ids, list):
            module_assemblies = [
                assemblies_by_id[item] for item in ids
                if item in assemblies_by_id and _visible_name(assemblies_by_id[item])
            ]
        class_nodes = [
            SolutionNode(
                _visible_name(assembly),
                "module_assembly",
                assembly.id,
                tooltip=f"类模块：{_visible_name(assembly)}" + (
                    f"\n基类：{_visible_name(assembly.base_class)}" if assembly.base_class else ""
                ) + f"\n{assembly.remark}",
                icon="class",
                children=[
                    SolutionNode(
                        _visible_name(routine),
                        "module_subroutine",
                        routine.id,
                        tooltip=(
                            f"{'内部函数' if not routine.is_public else '公开函数'}："
                            f"{_visible_name(routine)} · 类模块 {_visible_name(assembly)}"
                        ),
                        icon="subroutine",
                        muted=not routine.is_public,
                    )
                    for routine in _named_items(assembly.subroutines)
                ],
            )
            for assembly in module_assemblies if assembly.is_class
        ]
        routine_nodes = [
            SolutionNode(
                _visible_name(assembly),
                "module_assembly",
                assembly.id,
                tooltip=f"程序集：{_visible_name(assembly)}\n{assembly.remark}",
                icon="assembly",
                children=[
                    SolutionNode(
                        _visible_name(routine),
                        "module_subroutine",
                        routine.id,
                        tooltip=(
                            f"{'内部函数' if not routine.is_public else '公开函数'}："
                            f"{_visible_name(routine)} · 程序集 {_visible_name(assembly)}"
                        ),
                        icon="subroutine",
                        muted=not routine.is_public,
                    )
                    for routine in _named_items(assembly.subroutines)
                ],
            )
            for assembly in module_assemblies if not assembly.is_class
        ]
        children = []
        if class_nodes:
            children.append(_group("类模块", "module_classes", reference.id, class_nodes, icon="class"))
        if routine_nodes:
            children.append(_group("程序集", "module_assemblies", reference.id, routine_nodes, icon="assembly"))
        constant_ids = module_constant_map.get(reference.module_id)
        module_constants = [
            constants_by_id[item] for item in constant_ids
            if item in constants_by_id
        ] if isinstance(constant_ids, list) else []
        visible_constants = _named_items(module_constants)
        if visible_constants:
            children.append(SolutionNode(
                f"常量表 ({len(visible_constants)})",
                "module_constants",
                reference.id,
                tooltip="模块常量表；点击查看常量列表。",
                icon="library_constant",
            ))
        return children

    def dependency_root(
        label: str,
        kind: str,
        category: str,
        group_kind: str,
        tooltip: str,
    ) -> SolutionNode:
        groups = []
        for reference_kind in reference_kinds:
            members = sorted(
                (
                    item for item in visible_references
                    if item.kind == reference_kind
                    and reference_category(item.kind, item.module_id) == category
                ),
                key=lambda item: _name_key(_visible_name(item)),
            )
            if not members:
                continue
            item_label = reference_kind_label(reference_kind, category)
            icon = REFERENCE_CATEGORIES.get(reference_kind, (item_label, "references_root"))[1]
            items = []
            for reference in members:
                item = _reference_item_node(reference, item_label, icon)
                if category == MODULE_CATEGORY:
                    item.children.extend(module_children(reference))
                items.append(item)
            groups.append(_group(item_label, group_kind, reference_kind, items, icon=icon))
        count = sum(len(group.children) for group in groups)
        return SolutionNode(
            f"{label} ({count})", kind, program.id,
            tooltip=tooltip, icon="references_root" if category == REFERENCE_CATEGORY else "library",
            children=groups,
        )

    references = dependency_root(
        "参考", "references_root", REFERENCE_CATEGORY, "reference_group",
        "外部 CMake 项目参考；C++ 目录、库和包统一放在 C++依赖分类。",
    )
    modules = dependency_root(
        "模块引用表", "modules_root", MODULE_CATEGORY, "module_group",
        "速语言模块引用；模块代码参与编译和语法候选，不混入工程类模块。",
    )
    support_libraries = dependency_root(
        "支持库引用", "support_libraries_root", SUPPORT_LIBRARY_CATEGORY, "support_library_group",
        "C++ 封装的支持库引用；按静态库或动态库消费头文件、导入库与运行库。",
    )
    native_dependencies = dependency_root(
        "C++依赖", "native_dependencies_root", NATIVE_DEPENDENCY_CATEGORY,
        "native_dependency_group",
        "C++ 包含目录、源码目录、静态库、动态库和 CMake 包。",
    )

    def assembly_nodes(is_class: bool) -> list[SolutionNode]:
        # 程序集在树中是独立实体，节点键始终是程序集 ID；代码文件只作为
        # 承载位置出现在提示与搜索文本里，不再借用文件键充当节点身份。
        by_assembly: dict[str, list[str]] = {}
        for code_file in program.code_files:
            if code_file.file_kind != "code":
                continue
            for assembly_id in code_file.assembly_ids:
                by_assembly.setdefault(assembly_id, []).append(code_file.relative_path)
        nodes = []
        for assembly in program.assemblies:
            if assembly.is_class != is_class or not _visible_name(assembly):
                continue
            if assembly.id in module_assembly_ids:
                continue
            paths = by_assembly.get(assembly.id, [])
            category = "类模块" if is_class else "程序集"
            location = f"\n代码文件：{'、'.join(paths)}" if paths else "\n未绑定代码文件"
            children: list[SolutionNode] = []
            # 项目树只做名称导航；变量、参数和局部变量保留在声明表/代码页，
            # 不在这里展开，避免模块或大型程序集产生成百上千个树节点。
            children.extend(_subroutine_node(routine) for routine in _named_items(assembly.subroutines))
            nodes.append(SolutionNode(
                _visible_name(assembly),
                "assembly",
                assembly.id,
                tooltip=f"{category}：{_visible_name(assembly)}" + (
                    f"\n基类：{_visible_name(assembly.base_class)}"
                    if assembly.is_class and assembly.base_class else ""
                ) + f"{location}\n{assembly.remark}",
                icon="class" if is_class else "assembly",
                children=children,
            ))
        return nodes

    assembly_items = assembly_nodes(False)
    class_items = assembly_nodes(True)
    assemblies = SolutionNode(
        f"程序集 ({len(assembly_items)})", "assemblies_root", program.id,
        tooltip="普通程序集；展开查看子程序，双击打开所属代码页。",
        icon="assembly", children=assembly_items,
    )
    classes = SolutionNode(
        f"类模块 ({len(class_items)})", "classes_root", program.id,
        tooltip="类模块；展开查看方法，双击打开所属代码页。",
        icon="class", children=class_items,
    )
    form_nodes = [
        SolutionNode(
            _visible_name(form),
            "form",
            form.id,
            tooltip=f"DUI 窗体：{form.title}\n{form.width} × {form.height}\n组件：{len(form.components)}",
            icon="form",
        )
        for form in _named_items(program.forms)
    ]
    windows = SolutionNode(
        f"窗口 ({len(form_nodes)})", "windows_root", program.id,
        tooltip="项目窗体；双击打开窗口设计器。", children=form_nodes,
    )
    resource_nodes = [
        SolutionNode(
            _visible_name(resource),
            "resource",
            resource.id,
            tooltip=f"{RESOURCE_KINDS.get(resource.kind, resource.kind)} · {resource.resource_id}\n{resource.path}",
            icon="resource",
        )
        for resource in _named_items(program.resources)
    ]
    resources = SolutionNode(
        f"资源表 ({len(resource_nodes)})", "resources_root", program.id,
        tooltip="工程级资源表；点击后打开表格编辑。",
        children=resource_nodes,
    )
    def declaration_root(label: str, kind: str, item_kind: str) -> SolutionNode:
        project_assemblies = [
            assembly for assembly in program.assemblies
            if assembly.id not in module_assembly_ids
        ]
        if item_kind == "global_variable":
            children = [
                _variable_node(item, item_kind)
                for assembly in project_assemblies
                for item in _named_items(assembly.global_variables)
            ]
        else:
            children = [
                SolutionNode(
                    _visible_name(item), "type_definition", item.id,
                    tooltip=f"{item.kind} {_visible_name(item)}\n{item.remark}",
                    icon="class" if item.kind == "class" else "type_definition",
                )
                for assembly in project_assemblies
                for item in _named_items(assembly.type_definitions)
            ]
        return SolutionNode(
            f"{label} ({len(children)})", kind, program.id,
            children=children, tooltip=f"工程级{label}声明；点击后打开表格编辑。",
        )

    types_root = declaration_root("自定义数据类型", "types_root", "type_definition")
    globals_root = declaration_root("全局变量", "global_variables_root", "global_variable")
    dll_commands = SolutionNode(
        "DLL命令 (0)", "dll_commands_root", program.id,
        tooltip="DLL 外部命令声明；当前版本暂未提供 DLL 命令声明编辑。",
        icon="syntax_command",
    )
    module_constant_ids = _module_constant_ids(program)
    constant_count = sum(
        1
        for constant in _named_items(program.constants)
        if constant.id not in module_constant_ids
    )
    constants = SolutionNode(
        f"常量表 ({constant_count})", "constants_root", program.id,
        tooltip="工程级常量表；点击查看常量列表，代码中使用 #常量名 引用。",
        icon="library_constant",
    )
    return SolutionNode(
        classic.label, classic.kind, classic.node_id, classic.tooltip, classic.icon, False,
        children=[
            windows, assemblies, classes, types_root, globals_root,
            dll_commands, constants, references, resources, modules,
            support_libraries, native_dependencies,
        ],
    )
