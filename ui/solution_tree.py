from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from model.ast import Assembly, Parameter, Program, Variable
from model.build_configuration import BuildConfiguration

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


def _group(label: str, kind: str, node_id: str, children: list[SolutionNode], *, icon: str = "") -> SolutionNode:
    return SolutionNode(f"{label} ({len(children)})", kind, node_id, children=children, icon=icon)


def _variable_node(variable: Parameter | Variable, kind: str) -> SolutionNode:
    modifiers = " · 数组" if variable.is_array else ""
    return SolutionNode(variable.name, kind, variable.id,
                        tooltip=f"{variable.name} : {variable.type.name}{modifiers}\n{variable.remark}")


def _fixed_file_node(program: Program, category: str, label: str, tooltip: str) -> SolutionNode:
    """Return the stable virtual file used by the three project-wide editors.

    Declarations remain in the AST and in their owning source file for backward
    compatibility.  The node is a single, stable entry point so a project never
    grows one globals/types file per assembly.
    """
    return SolutionNode(label, "fixed_file", f"{program.id}:{category}", tooltip=tooltip, icon="code_file")


def _assembly_node(assembly: Assembly) -> SolutionNode:
    node = SolutionNode(assembly.name, "assembly", assembly.id,
                        tooltip=f"程序集：{assembly.name}\n{assembly.remark}")
    if assembly.global_variables:
        node.children.append(_group("全局变量", "globals", assembly.id, [
            _variable_node(variable, "global_variable") for variable in assembly.global_variables
        ]))
    if assembly.type_definitions:
        definitions = []
        for definition in assembly.type_definitions:
            definitions.append(SolutionNode(
                definition.name, "type_definition", definition.id,
                tooltip=f"{definition.kind} {definition.name}\n{definition.remark}",
                icon="class" if definition.kind == "class" else "type_definition",
                children=[_variable_node(member, "type_member") for member in definition.members],
            ))
        node.children.append(_group("数据类型", "types", assembly.id, definitions))
    if assembly.subroutines:
        routines = []
        for routine in assembly.subroutines:
            signature = ", ".join(f"{parameter.name}: {parameter.type.name}" for parameter in routine.parameters)
            routine_node = SolutionNode(
                routine.name, "subroutine", routine.id,
                tooltip=f"{routine.name}({signature}) → {routine.return_type.name}\n{routine.remark}",
            )
            if routine.parameters:
                routine_node.children.append(_group("参数", "parameters", routine.id, [
                    _variable_node(parameter, "parameter") for parameter in routine.parameters
                ]))
            if routine.variables:
                routine_node.children.append(_group("局部变量", "variables", routine.id, [
                    _variable_node(variable, "variable") for variable in routine.variables
                ]))
            routines.append(routine_node)
        node.children.append(_group("子程序", "subroutines", assembly.id, routines))
    return node


def build_solution_tree(program: Program, configuration: BuildConfiguration | None = None) -> SolutionNode:
    """Project the document into navigation nodes without modifying source or AST order."""
    config = configuration or BuildConfiguration.from_dict(program.metadata.get("build_configuration"))
    root = SolutionNode(program.name, "program", program.id, expanded=True,
                        tooltip=f"项目：{program.name}\n{len(program.code_files)} 个代码文件 · 单项目解决方案")
    sources = SolutionNode(f"源文件 ({len(program.code_files)})", "sources_root", program.id, expanded=True,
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
                folders[folder_id] = SolutionNode(part, "source_folder", folder_id, expanded=True,
                                                  tooltip=f"源码目录：{folder_id}")
                parent.children.append(folders[folder_id])
            parent = folders[folder_id]
    for code_file in program.code_files:
        path = source_path(code_file.relative_path)
        parent = sources
        current_path = PurePosixPath()
        for part in path.parts[:-1]:
            current_path /= part
            folder_id = current_path.as_posix()
            if folder_id not in folders:
                folders[folder_id] = SolutionNode(part, "source_folder", folder_id, expanded=True,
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

    references = SolutionNode(f"引用 ({len(program.module_references)})", "references_root", program.id,
                              tooltip="项目级模块依赖，按引用类型归类。")
    root.children.append(references)
    reference_kinds = list(REFERENCE_CATEGORIES)
    reference_kinds.extend(sorted({item.kind for item in program.module_references} - REFERENCE_CATEGORIES.keys()))
    for kind in reference_kinds:
        members = sorted((item for item in program.module_references if item.kind == kind),
                         key=lambda item: _name_key(item.name))
        if not members:
            continue
        label, icon = REFERENCE_CATEGORIES.get(kind, (f"其他引用 · {kind}", "references_root"))
        references.children.append(_group(label, "reference_group", kind, [
            SolutionNode(
                reference.name if reference.enabled else f"{reference.name}（禁用）",
                "module_reference", reference.id, icon=icon, muted=not reference.enabled,
                tooltip=f"{label}：{reference.name}\n{reference.path or '未配置路径'}\n"
                        f"{'已启用' if reference.enabled else '已禁用'}\n"
                        f"{('支持库：' + reference.module_id + ' · ' + reference.module_version) if reference.module_id else ''}\n"
                        f"{reference.remark}",
            ) for reference in members
        ], icon=icon))
    root.children.append(SolutionNode("生成文件", "generated_root", program.id,
                                      tooltip="构建时生成的 C++ 中间文件（只读）。", children=[
        SolutionNode(config.output_dir, "generated_cpp", program.id,
                     tooltip=f"C++ 中间文件目录：{config.output_dir}\n执行编译或重新构建时自动生成。"),
    ]))
    root.children.append(SolutionNode("构建配置", "build_root", program.id, children=[
        SolutionNode(f"{config.name} · {config.platform}", "build_config", program.id,
                     tooltip=f"{config.name} · {config.platform} · 直接编译\n"
                             f"符号：{'稳定 ID 哈希' if config.hash_build_symbols else '可读源码名称'}"),
    ]))
    return root


def build_modern_solution_tree(program: Program, configuration: BuildConfiguration | None = None) -> SolutionNode:
    """Build the VS-style solution organization used by the workspace panel."""
    classic = build_solution_tree(program, configuration)
    sources, references, generated, build = classic.children
    code = sources
    code.label = f"代码 ({len(program.code_files)})"
    code.tooltip = "速语言 .su 源代码文件，按工程目录归类。"
    references.children = [
        child for child in references.children
        if child.node_id not in {"static_library", "dynamic_library", "module_library", "package"}
    ]
    form_nodes = [
        SolutionNode(
            form.name,
            "form",
            form.id,
            tooltip=f"MFC 窗体：{form.title}\n{form.width} × {form.height}\n组件：{len(form.components)}",
            icon="form",
            children=[
                SolutionNode(
                    component.name,
                    "form_component",
                    component.id,
                    tooltip=f"{component.kind} · {component.text}\n"
                            f"位置：{component.x}, {component.y} · 尺寸：{component.width} × {component.height}",
                    icon="component",
                )
                for component in sorted(form.components, key=lambda item: (item.z_order, item.name.casefold()))
            ],
        )
        for form in program.forms
    ]
    resources = SolutionNode(
        f"资源 ({len(program.forms)})", "resources_root", program.id, expanded=True,
        tooltip="MFC 窗体和其他工程资源。",
        children=[
            *form_nodes,
            _fixed_file_node(program, "resources", "资源.su", "项目固定资源文件入口；双击跳转到代码编辑区。"),
        ],
    )
    references.label = f"引用 ({len(program.module_references)})"
    def declaration_root(label: str, kind: str, item_kind: str) -> SolutionNode:
        children = []
        for assembly in program.assemblies:
            if item_kind == "global_variable":
                if not assembly.global_variables:
                    continue
                nodes = [_variable_node(item, item_kind) for item in assembly.global_variables]
            else:
                if not assembly.type_definitions:
                    continue
                nodes = [SolutionNode(
                    item.name, "type_definition", item.id,
                    tooltip=f"{item.kind} {item.name}\n{item.remark}",
                    icon="class" if item.kind == "class" else "type_definition",
                    children=[_variable_node(member, "type_member") for member in item.members],
                ) for item in assembly.type_definitions]
            legacy_kind = "globals" if item_kind == "global_variable" else "types"
            children.append(SolutionNode(
                assembly.name, legacy_kind, assembly.id,
                tooltip=f"{label}所属程序集：{assembly.name}", children=nodes,
            ))
        return SolutionNode(f"{label} ({sum(len(assembly.global_variables if item_kind == 'global_variable' else assembly.type_definitions) for assembly in program.assemblies)})",
                            kind, program.id, expanded=True, children=children,
                            tooltip=f"工程级{label}声明，按程序集归类。")

    globals_root = declaration_root("全局变量", "global_variables_root", "global_variable")
    globals_root.children.insert(0, _fixed_file_node(
        program, "global_variables", "全局变量.su", "项目固定全局变量文件入口；双击跳转到代码编辑区。"))
    types_root = declaration_root("数据类型", "types_root", "type_definition")
    types_root.children.insert(0, _fixed_file_node(
        program, "types", "数据类型.su", "项目固定数据类型文件入口；双击跳转到代码编辑区。"))
    module_items = [item for item in program.module_references
                    if item.kind in {"static_library", "dynamic_library", "module_library", "package"}]
    modules = SolutionNode(f"模块 ({len(module_items)})", "modules_root", program.id,
                           expanded=True, tooltip="C++ 支持库和模块引用。")
    for kind in ("static_library", "dynamic_library", "module_library", "package"):
        members = [item for item in module_items if item.kind == kind]
        if not members:
            continue
        label, icon = REFERENCE_CATEGORIES.get(kind, (kind, "references_root"))
        modules.children.append(_group(label, "module_group", kind, [
            SolutionNode(
                item.name if item.enabled else f"{item.name}（禁用）", "module_reference", item.id,
                icon=icon, muted=not item.enabled,
                tooltip=f"{label}：{item.name}\n{item.path or '未配置路径'}",
            ) for item in sorted(members, key=lambda value: _name_key(value.name))
        ], icon=icon))
    return SolutionNode(
        classic.label, classic.kind, classic.node_id, classic.tooltip, classic.icon, True,
        children=[resources, code, references, globals_root, types_root, modules, generated, build],
    )


def _tree_nodes(root: SolutionNode):
    for child in root.children:
        yield child
        yield from _tree_nodes(child)
