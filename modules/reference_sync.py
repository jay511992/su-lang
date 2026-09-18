"""根据支持库清单刷新项目中的构建引用快照。"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path

from model.ast import ModuleReference, Program
from modules.manifest import ModuleManifest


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
    refreshed = deepcopy(program)
    changes: list[str] = []
    for index, current in enumerate(refreshed.module_references):
        module_id = current.module_id.strip()
        manifest = manifests_by_id.get(module_id.casefold()) if module_id else None
        if manifest is None:
            continue
        replacement = _reference_from_manifest(current, manifest)
        if replacement.to_dict() == current.to_dict():
            continue
        refreshed.module_references[index] = replacement
        changes.append(f"{manifest.id} {manifest.version}")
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
    "discover_reference_manifests",
    "refresh_references_from_paths",
    "synchronize_module_references",
]
