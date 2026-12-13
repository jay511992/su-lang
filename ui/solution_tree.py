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
        file_node.children.extend(_assembly_node(assemblies[assembly_id])
                                  for assembly_id in code_file.assembly_ids if assembly_id in assemblies)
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
    reference_kinds = list(REFERENCE_CATEGORIES)
    reference_kinds.extend(sorted({item.kind for item in visible_references} - REFERENCE_CATEGORIES.keys()))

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
            groups.append(_group(item_label, group_kind, reference_kind, [
                _reference_item_node(reference, item_label, icon) for reference in members
            ], icon=icon))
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
        "SuLang 支持库模块引用；启用状态会同步到语法候选。",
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
            paths = by_assembly.get(assembly.id, [])
            category = "类模块" if is_class else "程序集"
            location = f"\n代码文件：{'、'.join(paths)}" if paths else "\n未绑定代码文件"
            children: list[SolutionNode] = []
            # 易语言的程序集先列变量表（类模块则是类成员），再列子程序；
            # 全局变量与自定义数据类型已提升为工程级分类，不在这里重复。
            members = _named_items(assembly.assembly_variables)
            if members:
                children.append(_group(
                    "类成员" if is_class else "程序集变量",
                    "class_members" if is_class else "assembly_variables",
                    assembly.id,
                    [
                        _variable_node(item, "class_member" if is_class else "assembly_variable")
                        for item in members
                    ],
                ))
            children.extend(_subroutine_node(routine) for routine in _named_items(assembly.subroutines))
            nodes.append(SolutionNode(
                _visible_name(assembly),
                "assembly",
                assembly.id,
                tooltip=f"{category}：{_visible_name(assembly)}{location}\n{assembly.remark}",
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
        if item_kind == "global_variable":
            children = [
                _variable_node(item, item_kind)
                for assembly in program.assemblies
                for item in _named_items(assembly.global_variables)
            ]
        else:
            children = [
                SolutionNode(
                    _visible_name(item), "type_definition", item.id,
                    tooltip=f"{item.kind} {_visible_name(item)}\n{item.remark}",
                    icon="class" if item.kind == "class" else "type_definition",
                )
                for assembly in program.assemblies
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
    return SolutionNode(
        classic.label, classic.kind, classic.node_id, classic.tooltip, classic.icon, False,
        children=[
            windows, assemblies, classes, types_root, globals_root,
            dll_commands, references, resources, modules, native_dependencies,
        ],
    )
