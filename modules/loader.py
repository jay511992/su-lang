from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from modules.manifest import ModuleManifest


@dataclass(slots=True)
class ModuleRegistry:
    modules: dict[str, ModuleManifest] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)

    def register(self, manifest: ModuleManifest) -> None:
        if manifest.id in self.modules:
            raise ValueError(f"支持库 ID 重复：{manifest.id}")
        self.modules[manifest.id] = manifest

    def load_for_platform(self, platform: str) -> list[ModuleManifest]:
        """Return libraries compatible with an IDE platform identifier."""
        return [
            manifest
            for manifest in self.modules.values()
            if manifest.supports_platform(platform)
        ]

    def unregister(self, module_id: str) -> None:
        self.modules.pop(module_id, None)

    def get(self, module_id: str) -> ModuleManifest | None:
        return self.modules.get(module_id)

    def resolve_dependencies(self, module_id: str) -> list[ModuleManifest]:
        result: list[ModuleManifest] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(current: str) -> None:
            if current in visiting:
                raise ValueError(f"支持库依赖循环：{current}")
            if current in visited:
                return
            manifest = self.modules.get(current)
            if manifest is None:
                raise ValueError(f"找不到支持库依赖：{current}")
            visiting.add(current)
            for dependency in manifest.dependencies:
                visit(dependency)
            visiting.remove(current)
            visited.add(current)
            result.append(manifest)

        visit(module_id)
        return result


class ModuleLoader:
    MANIFEST_NAME = "module.sumod"
    LEGACY_MANIFEST_NAME = "eide-module.json"
    SULIB_SUFFIX = ".sulib"

    @staticmethod
    def default_directories(project_root: str | Path | None = None,
                            application_root: str | Path | None = None) -> list[Path]:
        """按项目、用户、内置的覆盖优先级返回支持库目录。"""
        roots: list[Path] = []
        if project_root:
            roots.append(Path(project_root) / "modules")
        roots.append(Path.home() / ".sulang" / "modules")
        if application_root:
            application_path = Path(application_root)
            roots.append(application_path / "lib")
            roots.append(application_path / "modules")
            # 打包目录可能把支持库放在可执行程序旁，开发目录则保留源码布局。
            if (application_path / "tools").is_dir():
                roots.append(application_path / "tools" / "lib")
            installed_lib = Path(sys.prefix) / "share" / "sulang-ide" / "lib"
            if installed_lib.is_dir():
                roots.append(installed_lib)
        result: list[Path] = []
        for root in roots:
            resolved = root.resolve()
            if resolved not in result:
                result.append(resolved)
        return result

    def discover(self, directories: Sequence[str | Path]) -> ModuleRegistry:
        registry = ModuleRegistry()
        for directory in directories:
            root = Path(directory).resolve()
            if not root.is_dir():
                registry.diagnostics.append(f"支持库目录不存在：{root}")
                continue
            manifest_paths: list[Path] = []
            child_roots = [path for path in root.iterdir()
                           if path.is_dir() and not path.name.startswith(".")
                           and path.name != "__pycache__"]
            for library_root in child_roots:
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", library_root.name):
                    registry.diagnostics.append(f"支持库目录名必须使用英文：{library_root.name}")
                    continue
                sulib = sorted(path for path in library_root.glob(f"*{self.SULIB_SUFFIX}") if path.is_file())
                if sulib:
                    manifest_paths.append(sulib[0])
                    continue
                legacy = sorted(path for path in library_root.glob("*.sumod") if path.is_file())
                if legacy:
                    manifest_paths.append(legacy[0])
                    continue
                legacy_file = library_root / self.LEGACY_MANIFEST_NAME
                if legacy_file.is_file():
                    manifest_paths.append(legacy_file)
            if not child_roots:
                manifest_paths.extend(sorted(path for path in root.glob(f"*{self.SULIB_SUFFIX}") if path.is_file())[:1])
            for manifest_path in sorted(manifest_paths):
                try:
                    manifest = ModuleManifest.load(manifest_path)
                    existing = registry.get(manifest.id)
                    if existing is not None:
                        registry.diagnostics.append(
                            f"支持库 ID 重复：{manifest.id}；按目录优先级保留 "
                            f"{existing.root}，忽略 {manifest.root}"
                        )
                        continue
                    registry.register(manifest)
                except (OSError, TypeError, ValueError) as error:
                    registry.diagnostics.append(str(error))
        available_ids = set(registry.modules)
        for manifest in registry.modules.values():
            registry.diagnostics.extend(
                f"支持库 {manifest.id}：{message}"
                for message in manifest.diagnostics(available_ids)
            )
        for module_id in registry.modules:
            try:
                registry.resolve_dependencies(module_id)
            except ValueError as error:
                message = f"支持库 {module_id}：{error}"
                if message not in registry.diagnostics:
                    registry.diagnostics.append(message)
        return registry
