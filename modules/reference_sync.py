"""根据支持库清单刷新项目中的构建引用快照。"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING

from model.ast import ModuleReference, Program
from modules.manifest import ModuleManifest

if TYPE_CHECKING:
    from modules.loader import ModuleRegistry


DEFAULT_SUPPORT_LIBRARY_IDS = ("sulang-core-support",)
_DEFAULT_SUPPORT_LIBRARY_MARKER = "default_support_libraries_initialized"


def initialize_default_support_libraries(
    program: Program,
    registry: ModuleRegistry,
    module_ids: tuple[str, ...] = DEFAULT_SUPPORT_LIBRARY_IDS,
) -> tuple[Program, tuple[str, ...]]:
    """首次打开项目时加入默认支持库，用户后续移除后不再自动恢复。"""
    if module_ids == DEFAULT_SUPPORT_LIBRARY_IDS and program.metadata.get("ui_framework") == "win32":
        module_ids = (*module_ids, "sulang-win32-controls")
    raw_initialized = program.metadata.get(_DEFAULT_SUPPORT_LIBRARY_MARKER, [])
    initialized = (
        {
            str(item).strip()
            for item in raw_initialized
            if isinstance(item, str) and str(item).strip()
        }
        if isinstance(raw_initialized, list)
        else set()
    )
    existing_ids = {
        reference.module_id
        for reference in program.module_references
        if reference.module_id
    }
    pending: list[tuple[str, tuple[ModuleManifest, ...]]] = []
    initialized_updates = set(initialized)
    for module_id in module_ids:
        if module_id in initialized:
            continue
        manifest = registry.get(module_id)
        if manifest is None:
            continue
        dependencies = tuple(registry.resolve_dependencies(module_id))
        pending.append((module_id, dependencies))
        initialized_updates.add(module_id)
    if not pending and initialized_updates == initialized:
        return program, ()
    refreshed = deepcopy(program)
    existing_ids = {
        reference.module_id
        for reference in refreshed.module_references
        if reference.module_id
    }
    added: list[str] = []
    for module_id, dependencies in pending:
        for dependency in dependencies:
            if dependency.id in existing_ids:
                continue
            refreshed.module_references.append(dependency.to_reference())
            existing_ids.add(dependency.id)
            added.append(dependency.id)
    refreshed.metadata[_DEFAULT_SUPPORT_LIBRARY_MARKER] = sorted(initialized_updates)
    return refreshed, tuple(added)


def synchronize_module_references(
    program: Program,
    manifests: Mapping[str, ModuleManifest],
) -> tuple[Program, tuple[str, ...]]:
    """用当前 ``.sulib`` 清单替换同 ID 引用的构建字段。

    项目只保留引用 ID、启用状态和用户可识别名称；头文件目录、源码、库、
    编译宏及组件实现模式均以当前支持库清单为准，避免支持库升级后继续使用
    旧项目中缓存的构建参数。
    """
    manifests_by_id = {
        module_id.casefold(): manifest
        for module_id, manifest in manifests.items()
    }
    changes: list[str] = []
    changed_references: list[tuple[int, ModuleReference]] = []
    for index, current in enumerate(program.module_references):
        module_id = current.module_id.strip()
        manifest = manifests_by_id.get(module_id.casefold()) if module_id else None
        if manifest is None:
            continue
        replacement = _reference_from_manifest(current, manifest)
        if replacement.to_dict() == current.to_dict():
            continue
        changed_references.append((index, replacement))
        changes.append(f"{manifest.id} {manifest.version}")
    if not changed_references:
        return program, ()
    refreshed = deepcopy(program)
    for index, replacement in changed_references:
        refreshed.module_references[index] = replacement
    return refreshed, tuple(changes)


def discover_reference_manifests(
    program: Program,
    project_root: str | Path,
) -> tuple[dict[str, ModuleManifest], tuple[str, ...]]:
    """从项目引用路径发现可用于本次构建的清单。"""
    root = Path(project_root).resolve()
    manifests: dict[str, ModuleManifest] = {}
    diagnostics: list[str] = []
    visited: set[Path] = set()
    for reference in program.module_references:
        if not reference.module_id or not reference.path:
            continue
        reference_path = Path(reference.path)
        reference_path = (
            reference_path.resolve()
            if reference_path.is_absolute()
            else (root / reference_path).resolve()
        )
        candidates = _manifest_candidates(reference_path)
        for candidate in candidates:
            if candidate in visited:
                continue
            visited.add(candidate)
            try:
                manifest = ModuleManifest.load(candidate)
            except (OSError, TypeError, ValueError) as error:
                diagnostics.append(f"读取支持库清单失败：{candidate}（{error}）")
                continue
            manifests.setdefault(manifest.id, manifest)
    return manifests, tuple(diagnostics)


def refresh_references_from_paths(
    program: Program,
    project_root: str | Path,
) -> tuple[Program, tuple[str, ...]]:
    """构建前从引用路径刷新支持库，并返回非阻断诊断。"""
    manifests, diagnostics = discover_reference_manifests(program, project_root)
    refreshed, changes = synchronize_module_references(program, manifests)
    messages = [*diagnostics]
    if changes:
        messages.append("已按当前清单刷新支持库：" + "、".join(changes))
    return refreshed, tuple(messages)


def _reference_from_manifest(
    current: ModuleReference,
    manifest: ModuleManifest,
) -> ModuleReference:
    """生成清单权威、项目身份字段稳定的支持库引用。"""
    replacement = manifest.to_reference()
    replacement.id = current.id
    replacement.name = current.name.strip() or replacement.name
    replacement.enabled = current.enabled
    return replacement


def _manifest_candidates(reference_path: Path) -> tuple[Path, ...]:
    """返回一个引用路径内可识别的支持库清单。"""
    if reference_path.is_file() and reference_path.suffix.casefold() in {
        ModuleManifest.SUFFIX,
        ModuleManifest.LEGACY_SUFFIX,
    }:
        return (reference_path,)
    if not reference_path.is_dir():
        return ()
    candidates = [
        *reference_path.glob(f"*{ModuleManifest.SUFFIX}"),
        *reference_path.glob(f"*{ModuleManifest.LEGACY_SUFFIX}"),
    ]
    legacy = reference_path / "eide-module.json"
    if legacy.is_file():
        candidates.append(legacy)
    return tuple(sorted((item.resolve() for item in candidates if item.is_file()), key=str))


__all__ = [
    "DEFAULT_SUPPORT_LIBRARY_IDS",
    "discover_reference_manifests",
    "initialize_default_support_libraries",
    "refresh_references_from_paths",
    "synchronize_module_references",
]
