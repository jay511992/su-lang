from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from model.component_events import ComponentEventDefinition, event_definition, reset_event_definitions
from model.window_form import (
    ComponentDefinition,
    isolated_component_definitions,
    register_component_definition,
    reset_component_definitions,
)
from modules.compatibility import version_matches
from modules.component_header import ComponentHeaderResult, load_component_headers, register_component_events
from modules.dui_component_runtime import DuiComponentRuntime, DuiComponentRuntimeLoader, RuntimePreparation
from modules.manifest import ModuleManifest


@dataclass(slots=True)
class ModuleRegistry:
    modules: dict[str, ModuleManifest] = field(default_factory=dict)
    diagnostics: list[str] = field(default_factory=list)
    component_definitions: dict[str, ComponentDefinition] = field(default_factory=dict)
    component_event_definitions: dict[str, ComponentEventDefinition] = field(default_factory=dict)
    component_event_module_ids: dict[str, str] = field(default_factory=dict)
    component_module_ids: dict[str, str] = field(default_factory=dict)
    component_sources: dict[str, str] = field(default_factory=dict)
    component_runtime_preparations: dict[str, RuntimePreparation] = field(default_factory=dict)
    component_runtimes: dict[str, DuiComponentRuntime] = field(default_factory=dict)

    ui_framework: str = "dui"
    _component_headers: dict[str, ComponentHeaderResult] = field(default_factory=dict, init=False)

    def component_catalog(self) -> dict[str, ComponentHeaderResult]:
        """浏览全部已安装库的声明，按库隔离同名接口，不注册事件或加载运行时。"""
        for manifest in self.modules.values():
            if manifest.is_component_library and manifest.id not in self._component_headers:
                self._component_headers[manifest.id] = load_component_headers(manifest)
        return self._component_headers.copy()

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
        # 重新建立全局注册表，确保移除项目私有库后工具箱和事件不会残留。
        reset_component_definitions(include_builtin=self.ui_framework == "dui")
        reset_event_definitions()
        self.component_definitions.clear()
        self.component_event_definitions.clear()
        self.component_module_ids.clear()
        self.component_event_module_ids.clear()
        self.component_sources.clear()
        self.component_runtime_preparations.clear()
        self.component_runtimes.clear()
        self.load_components()

    def get(self, module_id: str) -> ModuleManifest | None:
        return self.modules.get(module_id)

    def load_components(
        self,
        *,
        target_platform: str | None = None,
        configuration: str = "Release",
        toolchain: str = "msvc",
        operating_system: str | None = None,
        register_global: bool = True,
    ) -> tuple[ComponentDefinition, ...]:
        """读取组件支持库并注册到当前模块表和设计器全局表。

        组件接口直接从支持库头文件读取，解析过程不会执行 DLL。平台参数为空时仅按能力加载，
        便于启动阶段建立工具箱；构建阶段可传入完整环境重新过滤。
        """
        with isolated_component_definitions(publish=register_global):
            return self._load_components(target_platform, configuration, toolchain, operating_system, register_global)

    def _load_components(self, target_platform: str | None, configuration: str, toolchain: str,
                         operating_system: str | None, register_global: bool) -> tuple[ComponentDefinition, ...]:
        reset_component_definitions(include_builtin=self.ui_framework == "dui")
        reset_event_definitions()
        self._component_headers.clear()
        self.component_definitions.clear()
        self.component_module_ids.clear()
        self.component_sources.clear()
        loaded: list[ComponentDefinition] = []
        self.component_event_definitions.clear()
        self.component_event_module_ids.clear()
        self.component_runtime_preparations.clear()
        self.component_runtimes.clear()
        runtime_loader = DuiComponentRuntimeLoader()
        for manifest in self.modules.values():
            if not manifest.is_component_library or manifest.is_win32_component != (self.ui_framework != "dui"):
                continue
            try:
                self.resolve_dependencies(manifest.id)
            except ValueError as error:
                self.diagnostics.append(f"支持库 {manifest.id}：{error}，未加载组件")
                continue
            if target_platform is not None and not manifest.supports_platform(target_platform, operating_system):
                self.diagnostics.append(f"支持库 {manifest.id}：目标平台不兼容，未加载组件")
                continue
            if target_platform is not None:
                issues = manifest.compatibility_issues(
                    target_platform, configuration, toolchain, operating_system,
                )
                if issues:
                    self.diagnostics.extend(f"支持库 {manifest.id}：{item}" for item in issues)
                    continue
            if not manifest.is_win32_component:
                preparation = runtime_loader.prepare(manifest)
                self.component_runtime_preparations[manifest.id] = preparation
                for message in preparation.diagnostics:
                    # source/static 首次扫描时只记录待构建状态，不阻止元数据进入工具箱。
                    if "需要构建组件适配 DLL" not in message:
                        self.diagnostics.append(message)
            result = load_component_headers(manifest)
            self._component_headers[manifest.id] = result
            self.diagnostics.extend(result.diagnostics)
            self.diagnostics.extend(
                f"支持库 {manifest.id}：{item}" for item in register_component_events(result.events)
            )
            custom_event_keys = {event.key for event in result.events}
            for event in result.events:
                existing_event = self.component_event_definitions.get(event.key)
                if existing_event is None:
                    self.component_event_definitions[event.key] = event
                    self.component_event_module_ids[event.key] = manifest.id
                elif existing_event != event:
                    self.diagnostics.append(f"支持库 {manifest.id}：事件定义冲突：{event.key}")
            for definition in result.definitions:
                if definition.key in self.component_definitions:
                    self.diagnostics.append(
                        f"组件 key 重复：{definition.key}；保留支持库 {self.component_module_ids[definition.key]}，"
                        f"忽略支持库 {manifest.id}"
                    )
                    continue
                self.component_definitions[definition.key] = definition
                self.component_module_ids[definition.key] = manifest.id
                self.component_sources[definition.key] = getattr(definition.dui or definition.win32, "header", "")
                if register_global:
                    register_component_definition(definition, replace=True)
                for event_key in definition.events:
                    event_definition_item = event_definition(event_key)
                    if event_definition_item is not None:
                        self.component_event_definitions.setdefault(event_key, event_definition_item)
                        if event_key in custom_event_keys:
                            self.component_event_module_ids.setdefault(event_key, manifest.id)
                loaded.append(definition)
        return tuple(loaded)

    def load_component_runtime(self, module_id: str) -> DuiComponentRuntime | None:
        """按需加载用户组件 DLL；元数据扫描不会隐式执行第三方代码。"""
        manifest = self.modules.get(module_id)
        if manifest is None or not manifest.is_component_library:
            self.diagnostics.append(f"找不到组件支持库：{module_id}")
            return None
        if manifest.is_win32_component:
            self.diagnostics.append(f"原生组件仅支持源码构建：{module_id}")
            return None
        try:
            runtime = DuiComponentRuntimeLoader().load(manifest)
        except RuntimeError as error:
            self.diagnostics.append(str(error))
            return None
        self.component_runtimes[module_id] = runtime
        return runtime

    def resolve_dependencies(self, module_id: str) -> list[ModuleManifest]:
        """迭代式拓扑排序，避免深层依赖链触发 Python 递归限制。"""
        result: list[ModuleManifest] = []
        visiting: set[str] = set()
        visited: set[str] = set()
        # 显式栈：每帧 (module_id, next_dependency_index)。
        stack: list[tuple[str, int]] = [(module_id, 0)]
        while stack:
            current_id, dep_index = stack[-1]
            if current_id in visited:
                stack.pop()
                continue
            manifest = self.modules.get(current_id)
            if manifest is None:
                raise ValueError(f"找不到支持库依赖：{current_id}")
            if dep_index == 0:
                if current_id in visiting:
                    raise ValueError(f"支持库依赖循环：{current_id}")
                visiting.add(current_id)
            if dep_index < len(manifest.dependencies):
                dependency = manifest.dependencies[dep_index]
                dependency_manifest = self.modules.get(dependency)
                specifier = manifest.dependency_version(dependency)
                if dependency_manifest is not None and specifier and not version_matches(
                    dependency_manifest.version,
                    specifier,
                ):
                    raise ValueError(
                        f"支持库依赖版本不兼容：{manifest.id} 需要 {dependency} {specifier}，"
                        f"当前为 {dependency_manifest.version}"
                    )
                stack[-1] = (current_id, dep_index + 1)
                stack.append((dependency, 0))
            else:
                visiting.remove(current_id)
                visited.add(current_id)
                result.append(manifest)
                stack.pop()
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

    def discover(self, directories: Sequence[str | Path], *, ui_framework: str = "dui") -> ModuleRegistry:
        if ui_framework not in {"dui", "win32", ""}:
            raise ValueError(f"未知界面框架：{ui_framework}")
        registry = ModuleRegistry(ui_framework=ui_framework)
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
        # 发现支持库后立即识别组件能力，工具箱无需额外手动刷新。
        registry.load_components()
        return registry


@contextmanager
def project_component_context(program, project_root: Path):
    """载入源码早于 IDE 激活，按待打开项目校验事件并保留当前项目工具箱。"""
    from compiler.environment import ide_application_root
    from model.project_metadata import ui_framework

    framework = ui_framework(program.metadata)
    if not framework or not any(form.components for form in program.forms):
        yield
        return
    with isolated_component_definitions():
        directories = ModuleLoader.default_directories(project_root=project_root, application_root=ide_application_root())
        ModuleLoader().discover(directories, ui_framework=framework)
        yield
