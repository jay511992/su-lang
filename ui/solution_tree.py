from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from model.build_configuration import BuildConfiguration
from model.ast import Assembly, Parameter, Program, Variable


REFERENCE_CATEGORIES = {
    "project": ("项目引用", "program"),
    "static_library": ("静态库", "library"),
    "dynamic_library": ("动态库", "library"),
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
                           tooltip="项目清单中的 .e 纯文本文件，按相对目录归类；展开文件可查看声明。")
    root.children.append(sources)
    folders = {".": sources}
    assemblies = {assembly.id: assembly for assembly in program.assemblies}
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
                                 tooltip=f"{path.as_posix()}\n代码文件：{code_file.name}\n格式：.e 纯文本")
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
                        f"{'已启用' if reference.enabled else '已禁用'}\n{reference.remark}",
            ) for reference in members
        ], icon=icon))
    root.children.append(SolutionNode("生成文件", "generated_root", program.id,
                                      tooltip="C++ 转换输出（只读视图，目录节点不表示文件已经生成）。", children=[
        SolutionNode(config.output_dir, "generated_cpp", program.id,
                     tooltip=f"C++ 工程生成目标目录：{config.output_dir}\n使用“构建 → 生成 C++ 工程”生成。"),
    ]))
    root.children.append(SolutionNode("构建配置", "build_root", program.id, children=[
        SolutionNode(f"{config.name} · {config.platform}", "build_config", program.id,
                     tooltip=f"{config.cmake_generator} · 当前活动配置\n" + ("构建预演，不执行外部编译器。" if config.dry_run else "实际构建前需要确认。")),
    ]))
    return root
