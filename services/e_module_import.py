"""把易语言模块（``.ec`` / ``.e``）解包后并入当前项目。"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from model import project_metadata
from model.ast import Assembly, CodeFile, Constant, ModuleReference, Program
from model.flow_ast import FlowAstBuilder
from services.e_project_import import (
    EProjectConversion,
    convert_unpacked_project,
    unpack_e_project,
)
from storage.source_serializer import SourceSerializer

MODULE_DIRECTORY = "modules"
MODULE_ENTRY_NAMES = frozenset({
    "_启动子程序",
    "_启动窗口_创建完毕",
    "__启动窗口_创建完毕",
    "_window_created",
})


@dataclass(slots=True)
class EModuleImport:
    """一次易模块导入的结果；``files`` 需由调用方写入项目目录。"""

    module_name: str
    directory: str
    program: Program
    reference: ModuleReference
    files: list[tuple[str, str]] = field(default_factory=list)
    code_file_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)


class EModuleImportError(ValueError):
    """模块内容与当前项目冲突，或无法转换。"""


def import_e_module(
    source: str | Path,
    program: Program,
    project_root: str | Path,
    *,
    module_name: str | None = None,
    tool: str | Path | None = None,
    e_language_dir: str | Path | None = None,
    keep_unpacked: bool = False,
) -> EModuleImport:
    """解包易模块并把公开代码并入 ``program``，生成项目内模块引用。"""
    source_path = Path(source).expanduser().resolve()
    name = (module_name or source_path.stem).strip() or "易模块"
    unpacked = unpack_e_project(
        source_path,
        tool=tool,
        e_language_dir=e_language_dir,
    )
    try:
        conversion = convert_unpacked_project(unpacked.work_dir, name)
        result = merge_e_module(
            program,
            conversion,
            name,
            project_root,
            source=source_path,
        )
    finally:
        if not keep_unpacked and unpacked.work_dir.name.startswith("sulang-estage-"):
            shutil.rmtree(unpacked.work_dir, ignore_errors=True)
    result.warnings = [*unpacked.warnings, *conversion.warnings, *result.warnings]
    result.stats = {**conversion.stats, **result.stats}
    return result


def merge_e_module(
    program: Program,
    conversion: EProjectConversion,
    module_name: str,
    project_root: str | Path,
    *,
    source: Path | None = None,
) -> EModuleImport:
    """把转换结果合并进项目副本；冲突时整体拒绝，不留下半成品。"""
    merged = Program.from_dict(program.to_dict())
    root = Path(project_root)
    slug = _unique_slug(root, module_name, merged)
    directory = f"{MODULE_DIRECTORY}/{slug}"
    warnings: list[str] = []

    existing_routines: dict[str, set[str]] = {}
    for assembly in merged.assemblies:
        scope = "class" if assembly.is_class else "plain"
        for routine in assembly.subroutines:
            existing_routines.setdefault(routine.name.casefold(), set()).add(scope)
    existing_types = {
        item.name.casefold()
        for assembly in merged.assemblies
        for item in assembly.type_definitions
    }
    existing_globals = {
        item.name.casefold()
        for assembly in merged.assemblies
        for item in assembly.global_variables
    }
    existing_assemblies = {item.name.casefold() for item in merged.assemblies}
    existing_constants = {item.name.casefold() for item in merged.constants}
    imported_constants: list[Constant] = []
    imported_type_ids: list[str] = []
    module_constants = [item for item in conversion.program.constants if item.name.strip()]
    duplicate_constants = [
        item.name for item in module_constants
        if item.name.casefold() in existing_constants
    ]
    if duplicate_constants:
        raise EModuleImportError(
            "模块常量与当前项目重名：" + "、".join(duplicate_constants)
        )
    for item in module_constants:
        imported_constant = Constant(
            name=item.name,
            value=item.value,
            is_public=item.is_public,
            remark=item.remark,
        )
        merged.constants.append(imported_constant)
        imported_constants.append(imported_constant)
        existing_constants.add(item.name.casefold())
    handlers = _form_handlers(conversion.program)
    types_target: Assembly | None = None
    globals_target: Assembly | None = None

    imported_assemblies: list[Assembly] = []
    imported_files: list[CodeFile] = []
    for original in conversion.program.assemblies:
        if original.name.casefold() in existing_assemblies:
            raise EModuleImportError(f"模块程序集与当前项目重名：{original.name}")
        assembly = _clone_assembly(original)
        routines = []
        seen_in_assembly: set[str] = set()
        for routine in assembly.subroutines:
            key = routine.name.casefold()
            if routine.name in MODULE_ENTRY_NAMES:
                warnings.append(f"{routine.name}：模块启动入口不会并入当前项目")
                continue
            if routine.name in handlers:
                warnings.append(f"{routine.name}：窗口事件处理程序暂不导入")
                continue
            if key in seen_in_assembly:
                raise EModuleImportError(
                    f"模块程序集 {assembly.name} 内子程序重名：{routine.name}"
                )
            scopes = existing_routines.get(key, set())
            if "plain" in scopes and not assembly.is_class:
                raise EModuleImportError(f"模块子程序与当前项目重名：{routine.name}")
            existing_routines.setdefault(key, set()).add(
                "class" if assembly.is_class else "plain"
            )
            seen_in_assembly.add(key)
            routines.append(routine)
        assembly.subroutines = routines

        duplicate_types = [
            item.name
            for item in assembly.type_definitions
            if item.name.casefold() in existing_types
        ]
        if duplicate_types:
            raise EModuleImportError(
                "模块数据类型与当前项目重名：" + "、".join(duplicate_types)
            )
        duplicate_globals = [
            item.name
            for item in assembly.global_variables
            if item.name.casefold() in existing_globals
        ]
        if duplicate_globals:
            raise EModuleImportError(
                "模块全局变量与当前项目重名：" + "、".join(duplicate_globals)
            )
        existing_types.update(item.name.casefold() for item in assembly.type_definitions)
        existing_globals.update(item.name.casefold() for item in assembly.global_variables)
        # 数据类型和全局变量统一进工程的声明文件，避免生成只有声明的
        # 模块程序集在重载后丢失程序集名。
        if assembly.type_definitions:
            imported_type_ids.extend(item.id for item in assembly.type_definitions)
            if types_target is None:
                types_target = _declaration_target(merged, "types")
            types_target.type_definitions.extend(assembly.type_definitions)
            assembly.type_definitions = []
        if assembly.global_variables:
            if globals_target is None:
                globals_target = _declaration_target(merged, "globals")
            globals_target.global_variables.extend(assembly.global_variables)
            assembly.global_variables = []

        if not (assembly.subroutines or assembly.assembly_variables or assembly.is_class):
            warnings.append(f"{assembly.name}：过滤后没有可执行代码，已跳过")
            continue
        _repair_orphan_flow_tails(assembly, warnings)
        existing_assemblies.add(assembly.name.casefold())

        file_stem = _safe_file_stem(assembly.name, f"模块{len(imported_assemblies) + 1}")
        imported_assemblies.append(assembly)
        merged.assemblies.append(assembly)
        code_file = CodeFile(
            name=file_stem,
            relative_path=f"{directory}/{file_stem}.su",
            assembly_ids=[assembly.id],
            file_kind="code",
        )
        imported_files.append(code_file)
        merged.code_files.append(code_file)

    if conversion.program.forms:
        warnings.append(f"模块窗口 {len(conversion.program.forms)} 个：当前仅导入代码，窗口未并入")
    if conversion.assets:
        warnings.append(f"模块资源 {len(conversion.assets)} 个：未复制到当前项目资源表")

    serializer = SourceSerializer()
    declaration_files = []
    for target in (types_target, globals_target):
        if target is None:
            continue
        declaration_file = next(
            (item for item in merged.code_files if target.id in item.assembly_ids),
            None,
        )
        if declaration_file is not None and declaration_file not in imported_files:
            declaration_files.append(declaration_file)
    files = [
        (code_file.relative_path, serializer.serialize_code_file(merged, code_file.id))
        for code_file in [*declaration_files, *imported_files]
    ]
    reference = ModuleReference(
        name=_unique_reference_name(module_name, merged),
        kind="module_library",
        path=directory,
        module_id=_unique_module_id(slug, merged),
        module_version="1.0.0",
        module_manifest_version=1,
        remark=_module_remark(source),
    )
    merged.module_references.append(reference)
    # 保存模块声明归属，供编译、候选和模块代码查看使用。项目树仅列模块名称。
    if imported_assemblies:
        module_assemblies = merged.metadata.setdefault("module_assembly_ids", {})
        module_assemblies[reference.module_id] = [item.id for item in imported_assemblies]
    if imported_constants:
        module_constants_meta = merged.metadata.setdefault("module_constant_ids", {})
        module_constants_meta[reference.module_id] = [item.id for item in imported_constants]
    if imported_type_ids:
        module_types_meta = merged.metadata.setdefault("module_type_ids", {})
        module_types_meta[reference.module_id] = imported_type_ids
    module_dlls = [
        item for item in conversion.program.metadata.get("dll_commands", [])
        if isinstance(item, dict)
    ]
    if module_dlls:
        names = list(dict.fromkeys(
            name for command in module_dlls if (name := str(command.get("name", "")).strip())
        ))
        if names:
            merged.metadata.setdefault(project_metadata.KEY_MODULE_DLL_NAMES, {})[reference.module_id] = names
        dll_target = merged.metadata.setdefault("dll_commands", [])
        existing_dlls = {
            str(item.get("name", "")).casefold() for item in dll_target if isinstance(item, dict)
        }
        for command in module_dlls:
            key = str(command.get("name", "")).casefold()
            if key and key not in existing_dlls:
                dll_target.append(command)
                existing_dlls.add(key)
    return EModuleImport(
        module_name=reference.name,
        directory=directory,
        program=merged,
        reference=reference,
        files=files,
        code_file_ids=[
            item.id for item in imported_files if item.file_kind == "code"
        ] or [item.id for item in imported_files[:1]],
        warnings=warnings,
        stats={
            "assemblies": len(imported_assemblies),
            "files": len(imported_files),
            "constants": len(module_constants),
        },
    )


def _clone_assembly(assembly: Assembly) -> Assembly:
    """复制程序集并重建全部 ID，避免与现有项目或重复导入冲突。"""
    return Assembly.from_dict(_without_ids(assembly.to_dict()))


def _without_ids(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _without_ids(item)
            for key, item in value.items()
            if key != "id"
        }
    if isinstance(value, list):
        return [_without_ids(item) for item in value]
    return value


def _declaration_target(program: Program, kind: str) -> Assembly:
    """返回工程级数据类型/全局变量声明程序集，缺失时补建。"""
    code_file = next(
        (item for item in program.code_files if item.file_kind == kind),
        None,
    )
    if code_file is not None:
        assembly = next(
            (item for item in program.assemblies if item.id in code_file.assembly_ids),
            None,
        )
        if assembly is not None:
            return assembly
        assembly = Assembly(name="数据类型" if kind == "types" else "全局变量")
        program.assemblies.append(assembly)
        code_file.assembly_ids = [assembly.id]
        return assembly
    name = "数据类型" if kind == "types" else "全局变量"
    assembly = Assembly(name=name)
    relative_path = f"{name}.su"
    existing = {item.relative_path.casefold() for item in program.code_files}
    number = 2
    while relative_path.casefold() in existing:
        relative_path = f"{name}{number}.su"
        number += 1
    program.assemblies.append(assembly)
    program.code_files.append(CodeFile(
        name=name,
        relative_path=relative_path,
        assembly_ids=[assembly.id],
        file_kind=kind,
    ))
    return assembly


def _repair_orphan_flow_tails(assembly: Assembly, warnings: list[str]) -> None:
    """把因源码注释导致的无首部流程尾改为注释，避免导入后项目无法保存。

    e-packager 对部分被混淆的原生流程会输出 ``.' 如果真 (...)`` 形式的
    注释行，而对应的 ``.如果真结束`` 仍是有效语句。这里按流程 AST 的
    诊断结果逐条取消这些孤立尾，注释内容原样保留，只多加一个引号。
    """
    codes = {
        "unexpected_flow_tail",
        "mismatched_flow_tail",
        "unexpected_branch",
    }
    builder = FlowAstBuilder()
    repaired = 0
    for routine in assembly.subroutines:
        for _ in range(50):
            diagnostics = [
                item
                for item in builder.build(routine.statements).diagnostics
                if item.level == "error" and item.code in codes and item.statement_id
            ]
            if not diagnostics:
                break
            by_id = {item.id: item for item in routine.statements}
            changed = False
            for diagnostic in diagnostics:
                statement = by_id.get(diagnostic.statement_id)
                if statement is None or statement.text.lstrip().startswith("'"):
                    continue
                statement.text = "' " + statement.text.lstrip()
                statement.kind = "raw"
                repaired += 1
                changed = True
            if not changed:
                break
    if repaired:
        warnings.append(
            f"{assembly.name}：{repaired} 条无首部的流程尾已按易源码注释保留"
        )


def _form_handlers(program: Program) -> set[str]:
    """收集窗体和组件事件绑定的子程序名。

    易项目导入后事件表保存的是子程序 ID，需要先解析成名称再参与过滤。
    """
    routine_names = {
        routine.id: routine.name
        for assembly in program.assemblies
        for routine in assembly.subroutines
    }
    names: set[str] = set()
    for form in program.forms:
        for target in form.events.values():
            names.add(routine_names.get(target, target))
        for component in form.components:
            for target in component.events.values():
                names.add(routine_names.get(target, target))
    return {name for name in names if name}


def _safe_file_stem(value: str, fallback: str) -> str:
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value).strip(" .")
    return stem or fallback


def _unique_slug(root: Path, module_name: str, program: Program) -> str:
    base = re.sub(r"\W+", "_", module_name, flags=re.UNICODE).strip("_") or "易模块"
    if base[0].isdigit():
        base = f"模块_{base}"
    existing_dirs = {
        Path(reference.path).name.casefold()
        for reference in program.module_references
        if reference.path
    }
    candidate = base
    number = 2
    while (
        candidate.casefold() in existing_dirs
        or (root / MODULE_DIRECTORY / candidate).exists()
    ):
        candidate = f"{base}_{number}"
        number += 1
    return candidate


def _unique_reference_name(module_name: str, program: Program) -> str:
    base = re.sub(r"\W+", "", module_name, flags=re.UNICODE).strip("_") or "易模块"
    if base[0].isdigit():
        base = f"模块_{base}"
    names = {item.name.casefold() for item in program.module_references}
    candidate = base
    number = 2
    while candidate.casefold() in names:
        candidate = f"{base}{number}"
        number += 1
    return candidate


def _unique_module_id(slug: str, program: Program) -> str:
    base = f"e-module-{slug.casefold()}"
    ids = {
        item.module_id.casefold()
        for item in program.module_references
        if item.module_id
    }
    candidate = base
    number = 2
    while candidate in ids:
        candidate = f"{base}-{number}"
        number += 1
    return candidate


def _module_remark(source: Path | None) -> str:
    if source is None:
        return "由易语言模块解包导入"
    digest = hashlib.sha1()
    try:
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return f"由易语言模块解包导入：{source.name}"
    return f"由易语言模块解包导入：{source.name} ({digest.hexdigest()[:12]})"
