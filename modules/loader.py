from __future__ import annotations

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

    def discover(self, directories: list[str | Path]) -> ModuleRegistry:
        registry = ModuleRegistry()
        for directory in directories:
            root = Path(directory).resolve()
            if not root.is_dir():
                registry.diagnostics.append(f"支持库目录不存在：{root}")
                continue
            manifest_paths = {
                path for path in root.rglob("*.sumod") if path.is_file()
            } | {
                path for path in root.rglob(self.LEGACY_MANIFEST_NAME) if path.is_file()
            }
            for manifest_path in sorted(manifest_paths):
                try:
                    manifest = ModuleManifest.load(manifest_path)
                    manifest.validate()
                    registry.register(manifest)
                except (OSError, ValueError) as error:
                    registry.diagnostics.append(str(error))
        return registry
