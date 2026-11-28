from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from model.ast import Assembly, Parameter, Program, Variable
from model.build_configuration import BuildConfiguration
from model.resources import RESOURCE_KINDS
from storage.source_identity import visible_value

REFERENCE_CATEGORIES = {
    "project": ("项目引用", "program"),
    "static_library": ("静态库", "library"),
    "dynamic_library": ("动态库", "library"),
    "module_library": ("模块库", "library"),
    "include_directory": ("包含目录", "source_folder"),
    "source_directory": ("源码目录", "sources_root"),
    "package": ("包引用", "references_root"),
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
            SolutionNode(
                _visible_name(reference) if reference.enabled else f"{_visible_name(reference)}（禁用）",
                "module_reference", reference.id, icon=icon, muted=not reference.enabled,
                tooltip=f"{label}：{_visible_name(reference)}\n{reference.path or '未配置路径'}\n"
                        f"{'已启用' if reference.enabled else '已禁用'}\n"
                        f"{('支持库：' + reference.module_id + ' · ' + reference.module_version) if reference.module_id else ''}\n"
                        f"{reference.remark}",
            ) for reference in members
        ], icon=icon))
    return root


def build_modern_solution_tree(program: Program, configuration: BuildConfiguration | None = None) -> SolutionNode:
    """构建项目分类投影，根节点只承载元数据，面板直接显示其子分类。"""
    classic = build_solution_tree(program, configuration)
    sources, references = classic.children
    code = sources
    code_file_ids = {item.id for item in program.code_files if item.file_kind == "code"}
    def retain_code_nodes(node: SolutionNode) -> bool:
        if node.kind == "code_file":
            return node.node_id in code_file_ids
        if node.kind != "source_folder":
            return False
        node.children = [child for child in node.children if retain_code_nodes(child)]
        # 保留项目清单中显式创建的空目录，否则“新建文件夹”后刷新树形
        # 会立即丢失该节点，用户也就无法继续通过右键重命名或移除它。
        return True

    code.children = [child for child in code.children if retain_code_nodes(child)]
    code.label = f"代码 ({len(code_file_ids)})"
    code.tooltip = "速语言 .su 源代码文件，按工程目录归类。"
    assemblies = {assembly.id: assembly for assembly in program.assemblies}
    for node in _tree_nodes(code):
        if node.kind != "code_file":
            continue
        code_file = program.find_code_file(node.node_id)
        if code_file is None:
            continue
        class_names = [assemblies[item].name for item in code_file.assembly_ids
                       if item in assemblies and assemblies[item].is_class]
        if class_names:
            node.icon = "class"
            node.tooltip = "类：" + "、".join(class_names) + "\n双击编辑成员与方法。"
        node.children = [
            _subroutine_node(routine)
            for assembly_id in code_file.assembly_ids
            if (assembly := assemblies.get(assembly_id)) is not None
            for routine in _named_items(assembly.subroutines)
        ]
    references.children = [
        child for child in references.children
        if child.node_id not in {"static_library", "dynamic_library", "module_library", "package"}
    ]
    reference_count = sum(len(group.children) for group in references.children)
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
        f"资源 ({len(resource_nodes)})", "resources_root", program.id,
        tooltip="工程级资源代码文件；点击后打开表格编辑。",
        children=resource_nodes,
    )
    references.label = f"引用 ({reference_count})"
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

    globals_root = declaration_root("全局变量", "global_variables_root", "global_variable")
    types_root = declaration_root("数据类型", "types_root", "type_definition")
    module_items = _named_items(
        item for item in program.module_references
        if item.kind in {"static_library", "dynamic_library", "module_library", "package"}
    )
    modules = SolutionNode(f"模块 ({len(module_items)})", "modules_root", program.id,
                           tooltip="C++ 支持库和模块引用。")
    for kind in ("static_library", "dynamic_library", "module_library", "package"):
        members = [item for item in module_items if item.kind == kind]
        if not members:
            continue
        label, icon = REFERENCE_CATEGORIES.get(kind, (kind, "references_root"))
        members = _named_items(members)
        if not members:
            continue
        modules.children.append(_group(label, "module_group", kind, [
            SolutionNode(
                _visible_name(item) if item.enabled else f"{_visible_name(item)}（禁用）", "module_reference", item.id,
                icon=icon, muted=not item.enabled,
                tooltip=f"{label}：{_visible_name(item)}\n{item.path or '未配置路径'}",
            ) for item in sorted(members, key=lambda value: _name_key(value.name))
        ], icon=icon))
    return SolutionNode(
        classic.label, classic.kind, classic.node_id, classic.tooltip, classic.icon, False,
        children=[windows, code, resources, references, globals_root, types_root, modules],
    )


def _tree_nodes(root: SolutionNode):
    for child in root.children:
        yield child
        yield from _tree_nodes(child)
