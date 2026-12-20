from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from model.ast import Program, Subroutine
from model.data_types import effective_return_type, type_label
from model.declarations import is_blank_name, named_declarations
from model.flow_ast import FlowReturn, build_flow_ast
from model.identifiers import is_identifier
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
    validate_package_name,
)
from model.project_entry import entry_issue, has_project_entry_rule, implicit_startup_zero
from model.project_metadata import (
    KEY_SOURCE_FOLDERS,
    KEY_SPLIT_DECLARATION_FILES,
    build_configuration,
    target_metadata_issues,
    ui_framework,
)
from model.reference_kinds import SUPPORTED_REFERENCE_KINDS
from model.resources import RESOURCE_KINDS, ProjectResource
from model.source_identity import decode_index_value
from model.window_form import component_definition as lookup_component
from modules.call_validation import validate_function_calls
from project_formats import is_source_path

_IDENTIFIER = re.compile(r"^[^\W\d]\w*$", re.UNICODE)
_DECLARATION_IDENTIFIER_LABELS = frozenset({
    "程序集", "全局变量", "数据类型", "类型成员", "子程序", "参数", "局部变量",
    "参数或局部变量", "成员",
})


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    level: str
    code: str
    message: str
    node_id: str = ""
    column: int | None = None


class ModelValidator:
    def validate(
        self,
        program: Program,
        project_root: str | Path | None = None,
        *,
        validate_calls: bool = True,
        validate_return_values: bool = True,
        excluded_call_assembly_ids: set[str] | frozenset[str] | None = None,
    ) -> list[ValidationIssue]:
        """校验项目结构，并按阶段检查调用参数和返回值完整性。

        各阶段按诊断产生的顺序依次执行；拆分仅为提升可维护性，不改变任何
        校验语义或诊断顺序。阶段方法为内部实现，外部仍只调用本入口。
        """
        issues: list[ValidationIssue] = []
        ids: set[str] = set()

        def check_id(node_id: str, label: str) -> None:
            if not node_id:
                issues.append(ValidationIssue("error", "missing_id", f"{label}缺少稳定 ID"))
            elif node_id in ids:
                issues.append(ValidationIssue("error", "duplicate_id", f"重复 ID：{node_id}", node_id))
            else:
                ids.add(node_id)

        self._check_project_core(program, check_id, issues)
        if validate_return_values and has_project_entry_rule(program) and (issue := entry_issue(program)):
            issues.append(ValidationIssue("error", *issue))
        self._check_code_files(program, check_id, issues)
        self._check_resources(program, project_root, check_id, issues)
        self._check_module_references(program, check_id, issues)
        self._check_forms(program, check_id, issues)
        referenced_assemblies, declaration_assemblies = self._check_assembly_references(program, issues)
        self._check_assemblies(
            program, referenced_assemblies, declaration_assemblies, check_id, ids, issues,
            validate_return_values,
        )
        self._check_class_dependencies(program, issues)
        self._check_calls(program, project_root, excluded_call_assembly_ids, validate_calls, issues)
        return issues

    def _check_project_core(self, program: Program, check_id, issues: list[ValidationIssue]) -> None:
        """项目 ID、构建配置、名称、UI 框架与源码目录检查。"""
        check_id(program.id, "项目")
        try:
            build_configuration(program.metadata)
        except ValueError as error:
            issues.append(ValidationIssue("error", "invalid_build_configuration", str(error), program.id))
        self._check_name(program.name, "项目", program.id, issues)
        issues.extend(ValidationIssue("error", code, message, program.id)
                      for code, message in target_metadata_issues(program.metadata))
        if ui_framework(program.metadata) == "win32" and len(program.forms) != 1:
            issues.append(ValidationIssue("error", "native_form_count", "Win32 项目当前需要一个主窗体", program.id))
        if ui_framework(program.metadata) == "dui":
            if not program.forms:
                issues.append(ValidationIssue("error", "missing_form", "DUI 项目至少需要一个窗体", program.id))
            elif len(program.forms) > 1:
                issues.append(ValidationIssue("error", "multiple_forms", "当前 DUI 生成器暂只支持一个主窗体", program.id))
        source_folders = program.metadata.get(KEY_SOURCE_FOLDERS, [])
        if not isinstance(source_folders, list):
            issues.append(ValidationIssue("error", "invalid_source_folders", "源码目录必须是字符串列表", program.id))
        else:
            folder_paths: set[str] = set()
            for folder in source_folders:
                if not isinstance(folder, str) or not folder.strip():
                    issues.append(ValidationIssue("error", "invalid_source_folder", "源码目录不能为空", program.id))
                    continue
                normalized = folder.replace("\\", "/").strip().strip("/")
                path = Path(normalized)
                if path.is_absolute() or ".." in path.parts or "." in path.parts:
                    issues.append(ValidationIssue("error", "invalid_source_folder", f"源码目录必须位于项目目录内：{folder}", program.id))
                elif normalized.casefold() in folder_paths:
                    issues.append(ValidationIssue("error", "duplicate_source_folder", f"源码目录重复：{folder}", program.id))
                else:
                    folder_paths.add(normalized.casefold())

    def _check_code_files(self, program: Program, check_id, issues: list[ValidationIssue]) -> None:
        """代码文件类型、路径、程序集归属与 C++ 嵌入检查。"""
        file_names: set[str] = set()
        file_paths: set[str] = set()
        file_ids: set[str] = set()
        for code_file in program.code_files:
            check_id(code_file.id, "代码文件")
            file_ids.add(code_file.id)
            if code_file.file_kind not in {"code", "globals", "types", "resources"}:
                issues.append(ValidationIssue(
                    "error", "invalid_code_file_kind",
                    f"不支持的源码文件类型：{code_file.file_kind}", code_file.id,
                ))
            self._check_name(code_file.name, "代码文件", code_file.id, issues)
            self._check_unique(file_names, code_file.name, "代码文件", code_file.id, issues)
            if not isinstance(code_file.relative_path, str) or not code_file.relative_path.strip():
                issues.append(ValidationIssue("error", "empty_path", "代码文件路径不能为空", code_file.id))
            elif Path(code_file.relative_path).is_absolute() or ".." in Path(code_file.relative_path).parts:
                issues.append(ValidationIssue("error", "invalid_path", f"代码文件路径必须位于项目目录内：{code_file.relative_path}", code_file.id))
            elif not is_source_path(code_file.relative_path):
                issues.append(ValidationIssue("error", "invalid_path", f"代码文件必须使用 .su 扩展名：{code_file.relative_path}", code_file.id))
            else:
                normalized_path = self._normalize_relative_path(code_file.relative_path)
                path_parts = normalized_path.split("/")
                if any(
                    not part
                    or part == "."
                    or part.endswith((" ", "."))
                    or any(character in self._WINDOWS_INVALID_PATH_CHARACTERS or ord(character) < 32
                           for character in part)
                    for part in path_parts
                ):
                    issues.append(ValidationIssue("error", "invalid_path", f"代码文件路径包含非法名称：{code_file.relative_path}", code_file.id))
                elif any(
                    part.rstrip(" .").split(".", 1)[0].upper() in self._WINDOWS_RESERVED_NAMES
                    for part in path_parts
                ):
                    issues.append(ValidationIssue("error", "reserved_path", f"代码文件路径包含 Windows 保留名称：{code_file.relative_path}", code_file.id))
                self._check_unique(file_paths, normalized_path, "代码文件路径", code_file.id, issues)
            if not code_file.assembly_ids and code_file.file_kind not in {"resources", "globals", "types"}:
                issues.append(ValidationIssue("error", "empty_file", f"代码文件没有关联程序集：{code_file.name}", code_file.id))
            elif len(code_file.assembly_ids) > 1 and code_file.file_kind == "code":
                issues.append(ValidationIssue("error", "multiple_assemblies_in_file", f"代码文件只能关联一个程序集：{code_file.name}", code_file.id))
            embed_names: set[str] = set()
            for embed in code_file.cpp_embeds:
                check_id(embed.id, "C++ 嵌入")
                self._check_name(embed.name, "C++ 嵌入", embed.id, issues)
                self._check_unique(embed_names, embed.name, "C++ 嵌入", embed.id, issues)
                if embed.mode not in {"inline", "file"}:
                    issues.append(ValidationIssue("error", "invalid_embed_mode", f"不支持的 C++ 嵌入模式：{embed.mode}", embed.id))
                if embed.mode == "file" and not embed.path.strip():
                    issues.append(ValidationIssue("error", "empty_embed_path", f"C++ 嵌入文件路径不能为空：{embed.name}", embed.id))

    def _check_resources(self, program: Program, project_root, check_id,
                         issues: list[ValidationIssue]) -> None:
        """资源的类型、路径、文件存在性与资源 ID 检查。"""
        resource_names: set[str] = set()
        resource_identifiers: set[str] = set()
        for resource in named_declarations(program.resources):
            check_id(resource.id, "资源")
            self._check_name(resource.name, "资源", resource.id, issues)
            self._check_unique(resource_names, resource.name, "资源", resource.id, issues)
            self._check_resource_fields(resource, project_root, issues)
            identifier = resource.resource_id.strip()
            if identifier and identifier.casefold() in resource_identifiers:
                issues.append(ValidationIssue("error", "duplicate_resource_id", f"资源 ID 重复：{identifier}", resource.id))
            elif identifier and (identifier.isdecimal() or re.fullmatch(r"[A-Za-z_]\w*", identifier)):
                resource_identifiers.add(identifier.casefold())

    def validate_resource_edit(
        self, program: Program, resource: ProjectResource, project_root: Path | None,
    ) -> list[ValidationIssue]:
        """校验正在修改的资源，并在项目清单内检查资源 ID 冲突。"""
        issues: list[ValidationIssue] = []
        if is_blank_name(resource.name):
            return issues
        self._check_name(resource.name, "资源", resource.id, issues)
        self._check_resource_fields(resource, project_root, issues)
        identifier = resource.resource_id.strip()
        if identifier and any(
            item.id != resource.id and item.resource_id.strip().casefold() == identifier.casefold()
            for item in named_declarations(program.resources)
        ):
            issues.append(ValidationIssue("error", "duplicate_resource_id", f"资源 ID 重复：{identifier}", resource.id))
        return issues

    @staticmethod
    def _check_resource_fields(
        resource: ProjectResource, project_root: str | Path | None, issues: list[ValidationIssue],
    ) -> None:
        if resource.kind not in RESOURCE_KINDS:
            issues.append(ValidationIssue(
                "error", "invalid_resource_kind", f"不支持的资源类型：{resource.kind}", resource.id,
            ))
        path = Path(resource.path)
        if not resource.path.strip():
            issues.append(ValidationIssue(
                "warning", "empty_resource_path", f"资源“{resource.name}”尚未选择文件", resource.id,
            ))
        elif path.is_absolute() or ".." in path.parts:
            issues.append(ValidationIssue(
                "error", "invalid_resource_path", f"资源文件必须位于项目目录内：{resource.path}", resource.id,
            ))
        elif project_root is not None and not (Path(project_root) / path).is_file():
            issues.append(ValidationIssue(
                "error", "missing_resource_file", f"找不到资源文件：{resource.path}", resource.id,
            ))
        identifier = resource.resource_id.strip()
        if not identifier:
            issues.append(ValidationIssue(
                "warning", "empty_resource_id", f"资源“{resource.name}”尚未设置资源 ID", resource.id,
            ))
        elif not (identifier.isdecimal() or re.fullmatch(r"[A-Za-z_]\w*", identifier)):
            issues.append(ValidationIssue(
                "error", "invalid_resource_id", f"资源 ID 必须是整数或英文标识符：{identifier}", resource.id,
            ))

    def validate_module_references(self, program: Program) -> list[ValidationIssue]:
        """检查引用列表，适用于只修改模块引用的事务。"""
        issues: list[ValidationIssue] = []
        ids: set[str] = set()

        def check_id(node_id: str, label: str) -> None:
            if not node_id:
                issues.append(ValidationIssue("error", "missing_id", f"{label}缺少稳定 ID"))
            elif node_id in ids:
                issues.append(ValidationIssue("error", "duplicate_id", f"重复 ID：{node_id}", node_id))
            else:
                ids.add(node_id)

        self._check_module_references(program, check_id, issues)
        return issues

    def _check_module_references(self, program: Program, check_id,
                                 issues: list[ValidationIssue]) -> None:
        """模块引用字段类型、类型合法性与构建字段检查。"""
        reference_names: set[str] = set()
        for reference in program.module_references:
            check_id(reference.id, "模块引用")
            self._check_name(reference.name, "模块引用", reference.id, issues)
            self._check_unique(reference_names, reference.name, "模块引用", reference.id, issues)
            for field_name in (
                "path", "module_id", "module_version", "module_api_version",
                "module_ide_version", "module_abi", "remark",
            ):
                if not isinstance(getattr(reference, field_name), str):
                    issues.append(ValidationIssue("error", "invalid_reference_field",
                                                  f"模块引用字段 {field_name} 必须是文本", reference.id))
            if (
                not isinstance(reference.module_manifest_version, int)
                or isinstance(reference.module_manifest_version, bool)
                or reference.module_manifest_version < 1
            ):
                issues.append(ValidationIssue(
                    "error",
                    "invalid_reference_field",
                    "模块引用字段 module_manifest_version 必须是正整数",
                    reference.id,
                ))
            for field_name in (
                "include_dirs", "library_dirs", "libraries", "compile_definitions", "headers", "sources",
                "runtime_files",
                "module_systems",
                "module_toolchains",
                "module_configurations",
            ):
                values = getattr(reference, field_name)
                if not isinstance(values, list) or any(not isinstance(item, str) for item in values):
                    issues.append(ValidationIssue("error", "invalid_reference_field",
                                                  f"模块引用字段 {field_name} 必须是字符串列表", reference.id))
            if reference.kind not in SUPPORTED_REFERENCE_KINDS:
                issues.append(ValidationIssue("error", "invalid_reference_kind", f"不支持的模块引用类型：{reference.kind}", reference.id))
            try:
                if isinstance(reference.compile_definitions, list):
                    for definition in reference.compile_definitions:
                        if isinstance(definition, str):
                            normalize_compile_definition(definition)
                if isinstance(reference.libraries, list):
                    for library in reference.libraries:
                        if isinstance(library, str) and not is_library_path(library):
                            validate_library_name(library)
                if reference.kind == "package" and isinstance(reference.path, str) and reference.path:
                    validate_package_name(reference.path)
            except ValueError as error:
                issues.append(ValidationIssue(
                    "error", "invalid_reference_build_field", str(error), reference.id,
                ))

    def _check_forms(self, program: Program, check_id, issues: list[ValidationIssue]) -> None:
        """窗体标题/尺寸、组件几何、事件目标检查。"""
        form_names: set[str] = set()
        assembly_ids = {item.id for item in program.assemblies}
        subroutine_ids = {item.id for item in program.all_subroutines()}
        owned_assemblies: set[str] = set()
        for form in program.forms:
            check_id(form.id, "窗体")
            self._check_name(form.name, "窗体", form.id, issues)
            self._check_unique(form_names, form.name, "窗体", form.id, issues)
            if form.assembly_id:
                if form.assembly_id not in assembly_ids or form.assembly_id in owned_assemblies:
                    issues.append(ValidationIssue(
                        "error", "invalid_form_assembly", f"窗体程序集关联无效：{form.name}", form.id,
                    ))
                owned_assemblies.add(form.assembly_id)
            if any(target and target not in subroutine_ids for target in form.events.values()):
                issues.append(ValidationIssue(
                    "error", "missing_event_target", f"窗体事件目标子程序不存在：{form.name}", form.id,
                ))
            if not isinstance(form.title, str):
                issues.append(ValidationIssue("error", "invalid_form_title", "窗体标题必须是文本", form.id))
            if form.width < form.MIN_WIDTH or form.height < form.MIN_HEIGHT:
                issues.append(ValidationIssue("error", "invalid_form_size", "窗体尺寸小于设计器允许的最小值", form.id))
            component_names: set[str] = set()
            component_ids = {item.id for item in form.components}
            for component in form.components:
                check_id(component.id, "窗体组件")
                self._check_name(component.name, "窗体组件", component.id, issues)
                self._check_unique(component_names, component.name, "窗体组件", component.id, issues)
                component_definition = lookup_component(component.kind)
                if component_definition and (component.library_id or ui_framework(program.metadata) == "win32") and (
                    component.library_id != component_definition.module_id
                    or (ui_framework(program.metadata) == "win32") != bool(component_definition.win32)
                ):
                    issues.append(ValidationIssue("error", "component_library_mismatch",
                                                  f"组件 {component.name} 与当前支持库不匹配", component.id))
                if component_definition is None:
                    issues.append(ValidationIssue("error", "invalid_component_kind", f"不支持的组件类型：{component.kind}", component.id))
                if min(component.x, component.y) < 0 or component.width < 8 or component.height < 8:
                    issues.append(ValidationIssue("error", "invalid_component_geometry", f"组件位置或尺寸无效：{component.name}", component.id))
                if component.parent_id and component.parent_id not in component_ids:
                    issues.append(ValidationIssue("error", "missing_component_parent", f"组件父级不存在：{component.name}", component.id))
                supported_events = set(component_definition.events) if component_definition is not None else set()
                for event_name, target_id in component.events.items():
                    if event_name not in supported_events:
                        issues.append(ValidationIssue("error", "invalid_component_event", f"组件 {component.name} 不支持事件 {event_name}", component.id))
                    elif target_id and target_id not in subroutine_ids:
                        issues.append(ValidationIssue("error", "missing_event_target", f"组件事件目标子程序不存在：{component.name}", component.id))

    def _check_assembly_references(
        self, program: Program, issues: list[ValidationIssue],
    ) -> tuple[set[str], set[str]]:
        """检查代码文件对程序集的引用，返回被引用与声明文件程序集集合。"""
        referenced_assemblies: set[str] = set()
        declaration_assemblies = {
            assembly_id
            for code_file in program.code_files
            if code_file.file_kind in {"globals", "types"}
            for assembly_id in code_file.assembly_ids
        }
        for code_file in program.code_files:
            if code_file.file_kind != "code":
                continue
            for assembly_id in code_file.assembly_ids:
                if assembly_id not in {assembly.id for assembly in program.assemblies}:
                    issues.append(ValidationIssue("error", "missing_assembly", f"代码文件引用了不存在的程序集：{assembly_id}", code_file.id))
                elif assembly_id in referenced_assemblies:
                    issues.append(ValidationIssue("error", "duplicate_assembly_reference", f"程序集被多个代码文件引用：{assembly_id}", code_file.id))
                else:
                    referenced_assemblies.add(assembly_id)

        return referenced_assemblies, declaration_assemblies

    def _check_assemblies(
        self, program: Program, referenced_assemblies: set[str], declaration_assemblies: set[str],
        check_id, ids: set[str], issues: list[ValidationIssue], validate_return_values: bool,
    ) -> None:
        """程序集、类继承、数据类型、子程序与返回值检查。"""
        assembly_names: set[str] = set()
        for assembly in program.assemblies:
            check_id(assembly.id, "程序集")
            self._check_name(assembly.name, "程序集", assembly.id, issues)
            self._check_unique(assembly_names, assembly.name, "程序集", assembly.id, issues)
            if (
                program.code_files
                and assembly.id not in referenced_assemblies
                and not (
                    program.metadata.get(KEY_SPLIT_DECLARATION_FILES)
                    and not assembly.subroutines
                    and assembly.id in declaration_assemblies
                )
            ):
                issues.append(ValidationIssue("error", "unassigned_assembly", f"程序集未归属代码文件：{assembly.name}", assembly.id))
            self._validate_variables(assembly.global_variables, "全局变量", ids, issues)
            self._validate_variables(
                assembly.assembly_variables,
                "类成员" if assembly.is_class else "程序集变量",
                ids,
                issues,
            )
            if assembly.is_class:
                from model.class_symbols import LIFECYCLE_METHODS, base_class_for
                from model.data_types import BUILTIN_TYPE_NAMES

                if assembly.name in {*BUILTIN_TYPE_NAMES, "无返回值", "通用型"}:
                    issues.append(ValidationIssue("error", "class_name_conflict", "类名不能与内置类型相同", assembly.id))
                if assembly.base_class:
                    base = base_class_for(program, assembly)
                    if base is None:
                        issues.append(ValidationIssue(
                            "error", "class_base_missing",
                            f"基类“{assembly.base_class}”不存在或不是类模块", assembly.id,
                        ))
                    elif base.id == assembly.id:
                        issues.append(ValidationIssue(
                            "error", "class_base_cycle", "类模块不能继承自身", assembly.id,
                        ))
                field_names = {item.name for item in named_declarations(assembly.assembly_variables)}
                for method in named_declarations(assembly.subroutines):
                    if method.name in field_names or method.name == assembly.name:
                        issues.append(ValidationIssue("error", "class_member_conflict", "方法名不能与字段或类名相同", method.id))
                    if method.name in LIFECYCLE_METHODS and (
                        list(named_declarations(method.parameters))
                        or type_label(effective_return_type(method.return_type)) != "无返回值"
                    ):
                        issues.append(ValidationIssue("error", "class_lifecycle_signature", "生命周期方法不能声明参数或返回值", method.id))
            type_names: set[str] = set()
            for type_definition in named_declarations(assembly.type_definitions):
                check_id(type_definition.id, "数据类型")
                self._check_name(type_definition.name, "数据类型", type_definition.id, issues)
                self._check_unique(type_names, type_definition.name, "数据类型", type_definition.id, issues)
                self._validate_variables(type_definition.members, "类型成员", ids, issues)
            subroutine_names: set[str] = set()
            for subroutine in named_declarations(assembly.subroutines):
                check_id(subroutine.id, "子程序")
                self._check_name(subroutine.name, "子程序", subroutine.id, issues)
                self._check_unique(subroutine_names, subroutine.name, "子程序", subroutine.id, issues)
                parameter_names: set[str] = set()
                for parameter in named_declarations(subroutine.parameters):
                    check_id(parameter.id, "参数")
                    self._check_name(parameter.name, "参数", parameter.id, issues)
                    self._check_unique(parameter_names, parameter.name, "参数", parameter.id, issues)
                variable_names: set[str] = set(parameter_names)
                for variable in named_declarations(subroutine.variables):
                    check_id(variable.id, "局部变量")
                    self._check_name(variable.name, "局部变量", variable.id, issues)
                    self._check_unique(variable_names, variable.name, "参数或局部变量", variable.id, issues)
                for statement in subroutine.statements:
                    check_id(statement.id, "语句")
                issues.extend(self.validate_body(
                    subroutine, validate_return_values=validate_return_values,
                    implicit_zero=implicit_startup_zero(program, assembly, subroutine),
                ))

    @staticmethod
    def validate_body(subroutine: Subroutine, *, validate_return_values: bool, implicit_zero: bool = False) -> list[ValidationIssue]:
        """只检查当前正文的流程和返回语义，供批量草稿逐项筛查。"""
        issues: list[ValidationIssue] = []
        flow = build_flow_ast(subroutine.statements)
        for diagnostic in flow.diagnostics:
            issues.append(ValidationIssue(
                diagnostic.level,
                f"flow_{diagnostic.code}",
                diagnostic.message,
                diagnostic.statement_id or subroutine.id,
            ))
        return_type = type_label(effective_return_type(subroutine.return_type))
        return_nodes = [
            node for node in flow.walk() if isinstance(node, FlowReturn)
        ]
        if return_type == "无返回值":
            # 编辑阶段也保留明确的“无返回值却返回值”错误，避免把
            # 已经写出的语义冲突误认为只是暂未完成的正文。
            for node in return_nodes:
                if node.value.strip():
                    issues.append(ValidationIssue(
                        "error",
                        "void_return_value",
                        f"无返回值函数“{subroutine.name}”不能返回一个值",
                        node.statement_id or subroutine.id,
                    ))
        elif validate_return_values:
            valued_returns = [
                node for node in return_nodes if node.value.strip()
            ]
            # 启动子程序自然结束时生成器返回 0，显式的空返回仍需报错。
            if not valued_returns and not implicit_zero:
                issues.append(ValidationIssue(
                    "error",
                    "missing_return_value",
                    f"函数“{subroutine.name}”声明返回 {return_type}，但没有返回值语句",
                    subroutine.id,
                ))
            for node in return_nodes:
                if not node.value.strip():
                    issues.append(ValidationIssue(
                        "error",
                        "empty_return_value",
                        f"函数“{subroutine.name}”的返回语句必须提供 {return_type} 值",
                        node.statement_id or subroutine.id,
                    ))
        return issues

    def _check_class_dependencies(self, program: Program, issues: list[ValidationIssue]) -> None:
        """类继承/取值依赖环检查。"""
        from model.class_symbols import class_dependency_order

        try:
            class_dependency_order(program)
        except ValueError as error:
            code = "class_inheritance_cycle" if "循环继承" in str(error) else "class_value_cycle"
            issues.append(ValidationIssue("error", code, str(error), program.id))

    def _check_calls(self, program: Program, project_root, excluded_call_assembly_ids,
                     validate_calls: bool, issues: list[ValidationIssue]) -> None:
        """函数调用校验，把调用诊断投影为 ValidationIssue。"""
        if validate_calls:
            issues.extend(
                ValidationIssue(
                    "error",
                    issue.code,
                    issue.message,
                    issue.statement_id,
                    column=issue.column,
                )
                for issue in validate_function_calls(
                    program,
                    project_root,
                    excluded_assembly_ids=excluded_call_assembly_ids,
                )
            )


    _WINDOWS_RESERVED_NAMES = frozenset({
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    })
    _WINDOWS_INVALID_PATH_CHARACTERS = frozenset('<>:"|?*\0')

    @staticmethod
    def _normalize_relative_path(value: str) -> str:
        normalized = value.replace("\\", "/").strip()
        return normalized.casefold()

    def _validate_variables(self, variables, label, ids, issues):
        names: set[str] = set()
        for variable in named_declarations(variables):
            if variable.id in ids:
                issues.append(ValidationIssue("error", "duplicate_id", f"重复 ID：{variable.id}", variable.id))
            else:
                ids.add(variable.id)
            self._check_name(variable.name, label, variable.id, issues)
            self._check_unique(names, variable.name, label, variable.id, issues)

    def _check_name(self, name, label, node_id, issues):
        # 未填写的声明是编辑占位，不参与名称校验。
        if label in _DECLARATION_IDENTIFIER_LABELS and is_blank_name(name):
            return
        if not isinstance(name, str):
            issues.append(ValidationIssue("error", "invalid_name", f"{label}名称必须是文本：{name!r}", node_id))
            return
        # 项目清单载入阶段使用不可逆指纹临时绑定源码节点。源码未恢复时，
        # 该值不是用户声明名称，不能产生“标识符非法”噪声。
        if decode_index_value(name) is not None:
            return
        if not name.strip():
            issues.append(ValidationIssue("error", "empty_name", f"{label}名称不能为空", node_id))
        elif label in _DECLARATION_IDENTIFIER_LABELS and not is_identifier(name):
            issues.append(ValidationIssue("error", "invalid_name", f"{label}名称只能包含汉字、英文字母、数字和半角下划线，且不能以数字开头：{name}", node_id))
        elif label not in _DECLARATION_IDENTIFIER_LABELS and not _IDENTIFIER.match(name):
            issues.append(ValidationIssue("error", "invalid_name", f"{label}名称不符合标识符规则：{name}", node_id))

    def _check_unique(self, names, name, label, node_id, issues):
        # 空名称是尚未填写的声明，不参与名称及重名校验，
        # 否则连续回车产生的多条空行会阻塞后续编辑和删除。
        if not isinstance(name, str) or not name.strip():
            return
        if decode_index_value(name) is not None:
            return
        key = name.casefold()
        if key in names:
            issues.append(ValidationIssue("error", "duplicate_name", f"{label}名称重复：{name}", node_id))
        names.add(key)
