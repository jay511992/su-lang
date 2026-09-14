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
        aliases = {platform.casefold(), platform.replace("x64", "windows-x64").casefold(),
                   platform.replace("Win32", "windows-x86").casefold()}
        return [manifest for manifest in self.modules.values()
                if not manifest.systems or any(item.casefold() in aliases for item in manifest.systems)]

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
        """Return standard user, project and bundled support-library roots."""
        roots: list[Path] = []
        if application_root:
            application_path = Path(application_root)
            roots.append(application_path / "lib")
            roots.append(Path(application_root) / "modules")
            # Frozen/packaged layouts may place support libraries beside the
            # executable while development runs keep them beside the source.
            if (Path(application_root) / "tools").is_dir():
                roots.append(Path(application_root) / "tools" / "lib")
            installed_lib = Path(sys.prefix) / "share" / "sulang-ide" / "lib"
            if installed_lib.is_dir():
                roots.append(installed_lib)
        if project_root:
            roots.append(Path(project_root) / "modules")
        user_root = Path.home() / ".sulang" / "modules"
        roots.append(user_root)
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
                    registry.register(manifest)
                except (OSError, ValueError) as error:
                    registry.diagnostics.append(str(error))
        return registry
