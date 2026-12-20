from __future__ import annotations

import json
import platform as platform_module
import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from model.ast import ModuleReference
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
)
from modules.compatibility import compatibility_issues, validate_version_specifier
from modules.header_parser import HeaderParser
from modules.symbols import LibrarySymbolSet


def _operating_system() -> str:
    """Windows 的清单匹配只需要系统名称，无需查询 WMI。"""
    return "Windows" if sys.platform == "win32" else platform_module.system()


def _header_declares_component(path: Path) -> bool:
    """返回头文件是否声明了组件或组件接口基类。

    组件声明头里的 `class CSuXxx` 只是组件元数据载体，组件本身已由组件清单
    暴露，不能再被解析成公开数据类型（否则支持库树会多出一批同名「数据类型」）。
    """
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return "@component" in text


def _parse_header_cached(
    path_text: str,
    modified_ns: int,
    size: int,
) -> tuple[tuple, tuple, tuple, tuple, tuple[str, ...]]:
    """保留清单内部接口，缓存由 HeaderParser 统一负责。"""
    del modified_ns, size
    parsed = HeaderParser().parse_file(Path(path_text))
    return (
        tuple(parsed.functions),
        tuple(parsed.classes),
        tuple(parsed.types),
        tuple(parsed.constants),
        tuple(parsed.diagnostics),
    )


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    id: str
    name: str
    version: str = "1.0.0"
    manifest_version: int = 1
    api_version: str = "1.0.0"
    ide_version: str = ""
    abi: str = ""
    kind: str = "dynamic"
    capabilities: tuple[str, ...] = ()
    # 组件运行时实现模式：source、static 或 dynamic。为空时按 kind/sources 推断。
    component_mode: str = ""
    component_runtime: str = ""
    component_adapter: str = ""
    component_entry: str = "SuDuiGetComponentApi"
    platforms: tuple[str, ...] = ("windows-x64",)
    include_dirs: tuple[str, ...] = ()
    library_dirs: tuple[str, ...] = ()
    libraries: tuple[str, ...] = ()
    runtime_files: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    dependency_versions: tuple[tuple[str, str], ...] = ()
    toolchains: tuple[str, ...] = ()
    configurations: tuple[str, ...] = ()
    headers: tuple[str, ...] = ()
    # 头文件使用稳定的英文文件名，分类显示名仍由支持库清单维护。
    header_categories: tuple[tuple[str, str], ...] = ()
    symbol_index: str = ""
    sources: tuple[str, ...] = ()
    documentation: str = ""
    author: str = ""
    homepage: str = ""
    systems: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    compile_definitions: tuple[str, ...] = ()
    root: Path | None = None

    SUFFIX = ".sulib"
    LEGACY_SUFFIX = ".sumod"

    @classmethod
    def load(cls, path: str | Path) -> ModuleManifest:
        manifest_path = Path(path).resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not str(data.get("id", "")).strip():
            raise ValueError(f"SuLang 模块清单缺少 id：{manifest_path}")

        def values(key: str) -> tuple[str, ...]:
            raw = data.get(key, [])
            if not isinstance(raw, list):
                raise TypeError(f"SuLang 支持库字段 {key} 必须是字符串数组：{manifest_path}")
            if any(not isinstance(item, str) for item in raw):
                raise TypeError(f"SuLang 支持库字段 {key} 只能包含字符串：{manifest_path}")
            return tuple(item.strip() for item in raw if item.strip())

        raw_header_categories = data.get("header_categories", {})
        if not isinstance(raw_header_categories, dict):
            raise TypeError(f"SuLang 支持库字段 header_categories 必须是对象：{manifest_path}")
        header_categories: list[tuple[str, str]] = []
        for raw_path, raw_category in raw_header_categories.items():
            if not isinstance(raw_path, str) or not isinstance(raw_category, str):
                raise TypeError(f"SuLang 支持库字段 header_categories 的键和值必须是字符串：{manifest_path}")
            path_text = raw_path.strip().replace("\\", "/")
            category_text = raw_category.strip()
            if path_text and category_text:
                header_categories.append((path_text, category_text))

        raw_dependencies = data.get("dependencies", [])
        if not isinstance(raw_dependencies, list):
            raise TypeError(f"SuLang 支持库字段 dependencies 必须是字符串或对象数组：{manifest_path}")
        dependencies: list[str] = []
        dependency_versions: list[tuple[str, str]] = []
        for item in raw_dependencies:
            if isinstance(item, str):
                dependency_id = item.strip()
                version_specifier = ""
            elif isinstance(item, dict):
                dependency_id = str(item.get("id", "")).strip()
                version_specifier = str(item.get("version", "")).strip()
            else:
                raise TypeError(f"SuLang 支持库依赖必须是字符串或对象：{manifest_path}")
            if dependency_id:
                dependencies.append(dependency_id)
                if version_specifier:
                    dependency_versions.append((dependency_id, version_specifier))

        systems = values("systems") or values("platforms") or ("windows-x64",)
        native = data.get("kind") == "win32_component" or "win32_components" in values("capabilities")
        manifest = cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            version=str(data.get("version", "1.0.0")),
            manifest_version=int(data.get("manifest_version", 1)),
            api_version=str(data.get("api_version", "1.0.0")),
            ide_version=str(data.get("ide_version", "")),
            abi=str(data.get("abi", "")),
            kind=str(data.get("kind", "dynamic")),
            capabilities=values("capabilities"),
            component_mode=str(data.get("component_mode", "")).strip().casefold(),
            component_runtime=str(data.get("component_runtime", "")).strip(),
            component_adapter=str(data.get("component_adapter", "")).strip(),
            component_entry=str(data.get("component_entry", "" if native else "SuDuiGetComponentApi")).strip(),
            platforms=systems,
            include_dirs=values("include_dirs"),
            library_dirs=values("library_dirs"),
            libraries=values("libraries"),
            runtime_files=values("runtime_files"),
            dependencies=tuple(dependencies),
            dependency_versions=tuple(dependency_versions),
            toolchains=values("toolchains"),
            configurations=values("configurations"),
            headers=values("headers"),
            header_categories=tuple(header_categories),
            symbol_index=str(data.get("symbol_index", "")),
            sources=values("sources"),
            documentation=str(data.get("documentation", data.get("description", ""))),
            author=str(data.get("author", "")),
            homepage=str(data.get("homepage", "")),
            systems=systems,
            files=values("files"),
            compile_definitions=values("compile_definitions"),
            root=manifest_path.parent,
        )
        manifest.validate()
        return manifest

    def to_dict(self) -> dict[str, object]:
        dependencies: list[object] = []
        version_by_dependency = dict(self.dependency_versions)
        for dependency in self.dependencies:
            specifier = version_by_dependency.get(dependency, "")
            dependencies.append({"id": dependency, "version": specifier} if specifier else dependency)
        return {"id": self.id, "name": self.name, "version": self.version,
                "manifest_version": self.manifest_version, "api_version": self.api_version,
                "ide_version": self.ide_version, "abi": self.abi, "kind": self.kind,
                "capabilities": list(self.capabilities),
                "component_mode": self.component_mode, "component_runtime": self.component_runtime,
                "component_adapter": self.component_adapter, "component_entry": self.component_entry,
                "platforms": list(self.platforms), "systems": list(self.systems or self.platforms),
                "author": self.author, "homepage": self.homepage,
                "files": list(self.files), "include_dirs": list(self.include_dirs),
                "library_dirs": list(self.library_dirs), "libraries": list(self.libraries),
                "runtime_files": list(self.runtime_files), "dependencies": dependencies,
                "toolchains": list(self.toolchains), "configurations": list(self.configurations),
                "headers": list(self.headers), "header_categories": dict(self.header_categories),
                "symbol_index": self.symbol_index,
                "sources": list(self.sources),
                "compile_definitions": list(self.compile_definitions),
                "documentation": self.documentation}

    def resolve(self, value: str) -> Path:
        if self.root is None:
            return Path(value)
        return (self.root / value).resolve()

    def resolved_include_dirs(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.include_dirs)

    def resolved_library_dirs(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.library_dirs)

    def resolved_headers(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.headers)

    def resolved_sources(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.sources)

    def resolved_runtime_files(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.runtime_files)

    def resolved_component_runtime(self) -> Path | None:
        """返回组件 ABI DLL；源码/静态库未声明时返回 None。"""
        return self.resolve(self.component_runtime) if self.component_runtime else None

    @property
    def effective_component_mode(self) -> str:
        """规范组件实现模式，兼容旧版 kind/source 清单。"""
        if self.component_mode in {"source", "static", "dynamic", "metadata"}:
            return self.component_mode
        if self.component_runtime:
            return "dynamic"
        if self.component_mode == "dynamic":
            return "dynamic"
        if self.libraries or self.kind == "static":
            return "static"
        return "source"

    def supports_capability(self, capability: str) -> bool:
        """按大小写不敏感方式判断支持库能力。"""
        target = capability.strip().casefold()
        return target in {item.casefold() for item in self.capabilities}

    @property
    def declares_library_classes(self) -> bool:
        """支持库是否显式声明提供可声明的易语言类模块。"""
        return self.supports_capability("library_classes")

    @property
    def is_component_library(self) -> bool:
        """支持库是否声明了组件扩展能力。"""
        return self.kind.casefold() in {"component", "dui_component", "win32_component"} or any(self.supports_capability(value) for value in (
            "dui_components", "dui_component", "components", "component_extension",
            "win32_components",
        ))

    @property
    def is_win32_component(self) -> bool:
        """支持库是否声明了原生 Win32 组件能力。"""
        return self.kind.casefold() == "win32_component" or self.supports_capability("win32_components")

    def supports_platform(
        self,
        target_platform: str,
        operating_system: str | None = None,
    ) -> bool:
        """判断清单系统声明是否兼容 IDE 的目标平台名称。"""
        requested = target_platform.strip().casefold()
        system_name = (operating_system or _operating_system()).strip().casefold()
        system_aliases = {
            "windows": "windows",
            "win32": "windows",
            "linux": "linux",
            "darwin": "macos",
            "macos": "macos",
        }
        architecture_aliases = {
            "win32": "x86",
            "x86": "x86",
            "i386": "x86",
            "i686": "x86",
            "x64": "x64",
            "amd64": "x64",
            "arm64": "arm64",
            "aarch64": "arm64",
        }
        system_id = system_aliases.get(system_name, system_name)
        architecture = architecture_aliases.get(requested, requested)
        aliases = {"native", requested, system_id}
        if "-" in requested:
            aliases.add(requested)
        elif system_id and architecture:
            aliases.add(f"{system_id}-{architecture}")
        return any(value.casefold() in aliases for value in self.systems)

    def dependency_version(self, module_id: str) -> str:
        """返回指定依赖的版本范围；旧字符串依赖返回空范围。"""
        return dict(self.dependency_versions).get(module_id, "")

    def compatibility_issues(
        self,
        target_platform: str,
        configuration: str,
        toolchain: str,
        operating_system: str | None = None,
    ) -> list[str]:
        return compatibility_issues(
            manifest_version=self.manifest_version,
            api_version=self.api_version,
            ide_version=self.ide_version,
            abi=self.abi,
            systems=self.systems,
            toolchains=self.toolchains,
            configurations=self.configurations,
            target_platform=target_platform,
            configuration=configuration,
            toolchain=toolchain,
            operating_system=operating_system or _operating_system(),
        )

    def diagnostics(self, available_module_ids: set[str] | None = None) -> list[str]:
        """返回清单声明与磁盘内容之间的完整性诊断。"""
        issues: list[str] = []
        path_fields = {
            "头文件": self.headers,
            "符号索引": (self.symbol_index,) if self.symbol_index else (),
            "源码文件": self.sources,
            "文件": self.files,
            "包含目录": self.include_dirs,
            "库目录": self.library_dirs,
            "运行时文件": self.runtime_files,
        }
        if self.component_runtime:
            path_fields["组件运行时"] = (self.component_runtime,)
        if self.component_adapter:
            path_fields["组件适配器"] = (self.component_adapter,)
        library_files = tuple(
            value
            for value in self.libraries
            if Path(value).suffix.casefold() in {".a", ".lib", ".dll", ".so", ".dylib"}
            or "/" in value
            or "\\" in value
        )
        path_fields["链接库文件"] = library_files
        for label, values in path_fields.items():
            for value in values:
                path = self.resolve(value)
                expected_directory = label.endswith("目录")
                exists = path.is_dir() if expected_directory else path.is_file()
                if not exists:
                    expected = "目录" if expected_directory else "文件"
                    issues.append(f"{label}不存在或不是{expected}：{path}")
        declared_files = {Path(value).as_posix() for value in self.files}
        for value in (
            *self.headers,
            *((self.symbol_index,) if self.symbol_index else ()),
            *self.sources,
            *self.runtime_files,
            *((self.component_runtime,) if self.component_runtime else ()),
            *((self.component_adapter,) if self.component_adapter else ()),
            *library_files,
        ):
            normalized = Path(value).as_posix()
            if normalized not in declared_files:
                issues.append(f"files 未包含已声明文件：{normalized}")
        header_paths = {Path(value).as_posix() for value in self.headers}
        mapped_paths = [Path(path).as_posix() for path, _category in self.header_categories]
        for mapped_path in mapped_paths:
            if mapped_path not in header_paths:
                issues.append(f"header_categories 包含未声明头文件：{mapped_path}")
        if available_module_ids is not None:
            for dependency in self.dependencies:
                if dependency not in available_module_ids:
                    issues.append(f"找不到支持库依赖：{dependency}")
        repeated_fields = {
            "files": self.files,
            "headers": self.headers,
            "sources": self.sources,
            "include_dirs": self.include_dirs,
            "library_dirs": self.library_dirs,
            "libraries": self.libraries,
            "runtime_files": self.runtime_files,
            "dependencies": self.dependencies,
            "compile_definitions": self.compile_definitions,
            "header_categories": tuple(path for path, _category in self.header_categories),
        }
        for field_name, values in repeated_fields.items():
            duplicates = sorted(
                {value for value in values if values.count(value) > 1},
                key=str.casefold,
            )
            for value in duplicates:
                issues.append(f"{field_name} 存在重复声明：{value}")
        return issues

    def validate(self) -> None:
        if self.kind not in {"static", "dynamic", "module", "component", "dui_component", "win32_component"}:
            raise ValueError(f"SuLang 支持库类型必须是 static、dynamic、module、component 或 win32_component：{self.id}")
        valid_capabilities = {
            "dui_components",
            "dui_component",
            "win32_components",
            "components",
            "component_extension",
            "symbol_categories",
            "development_sdk",
            "library_classes",
        }
        if any(value.casefold() not in valid_capabilities for value in self.capabilities):
            raise ValueError(f"SuLang 支持库 capabilities 包含未知能力：{self.id}")
        if self.is_component_library and not self.headers:
            raise ValueError(f"声明组件能力的支持库必须在 headers 中提供组件头文件：{self.id}")
        if self.component_mode not in {"", "source", "static", "dynamic", "metadata"}:
            raise ValueError(f"组件支持库 component_mode 必须是 metadata、source、static 或 dynamic：{self.id}")
        # Win32 组件首版仅允许源码模式，禁止进入 DUI 动态组件加载链路。
        if self.is_win32_component and self.supports_capability("dui_components"):
            raise ValueError(f"一个组件支持库只能声明一种界面框架：{self.id}")
        if self.is_win32_component and self.component_mode != "source":
            raise ValueError(f"Win32 组件支持库首版仅支持 component_mode=source：{self.id}")
        if self.component_entry and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.component_entry):
            raise ValueError(f"组件支持库 component_entry 不是有效导出名：{self.component_entry}")
        if self.is_win32_component and (self.component_entry or self.component_runtime or self.component_adapter):
            raise ValueError(f"Win32 源码组件禁止指定动态入口或适配器：{self.id}")
        if self.is_component_library and self.component_mode:
            mode = self.effective_component_mode
            if mode == "source" and not self.sources:
                raise ValueError(f"源码组件支持库必须声明 sources：{self.id}")
            if mode == "static" and not self.libraries:
                raise ValueError(f"静态组件支持库必须声明 libraries：{self.id}")
            if mode == "dynamic" and not self.component_runtime:
                raise ValueError(f"动态组件支持库必须声明 component_runtime：{self.id}")
        if not self.id.strip() or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", self.id):
            raise ValueError(f"SuLang 模块 ID 无效：{self.id}")
        if not self.name.strip():
            raise ValueError(f"SuLang 模块名称不能为空：{self.id}")
        if not self.version.strip():
            raise ValueError(f"SuLang 支持库版本不能为空：{self.id}")
        if not isinstance(self.manifest_version, int) or isinstance(self.manifest_version, bool) or self.manifest_version < 1:
            raise ValueError(f"SuLang 支持库 manifest_version 必须是正整数：{self.id}")
        if self.abi not in {"", "source", "c", "msvc", "itanium", "llvm-mingw"}:
            raise ValueError(f"SuLang 支持库 ABI 必须是 source、c、msvc 或 itanium：{self.id}")
        validate_version_specifier(self.ide_version)
        if not self.systems:
            raise ValueError(f"SuLang 支持库必须声明 systems：{self.id}")
        for dependency in self.dependencies:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", dependency):
                raise ValueError(f"SuLang 支持库依赖 ID 无效：{dependency}")
            if dependency == self.id:
                raise ValueError(f"SuLang 支持库不能依赖自身：{self.id}")
            validate_version_specifier(self.dependency_version(dependency))
        if any(module_id not in self.dependencies for module_id, _specifier in self.dependency_versions):
            raise ValueError(f"SuLang 支持库依赖版本约束缺少对应依赖：{self.id}")
        valid_toolchains = {"msvc", "mingw", "gcc", "clang", "llvm-mingw"}
        if any(value.casefold() not in valid_toolchains for value in self.toolchains):
            raise ValueError(f"SuLang 支持库 toolchains 包含未知工具链：{self.id}")
        valid_configurations = {"debug", "release", "relwithdebinfo", "minsizerel"}
        if any(value.casefold() not in valid_configurations for value in self.configurations):
            raise ValueError(f"SuLang 支持库 configurations 包含未知构建配置：{self.id}")
        category_paths = [Path(path).as_posix() for path, _category in self.header_categories]
        if len(category_paths) != len(set(category_paths)):
            raise ValueError(f"SuLang 支持库 header_categories 存在重复头文件：{self.id}")
        header_paths = {Path(path).as_posix() for path in self.headers}
        if any(path not in header_paths for path in category_paths):
            raise ValueError(f"SuLang 支持库 header_categories 包含未声明头文件：{self.id}")
        if any(not path.strip() or not category.strip() for path, category in self.header_categories):
            raise ValueError(f"SuLang 支持库 header_categories 路径和分类名不能为空：{self.id}")
        for value in (
            *self.headers,
            self.symbol_index,
            *self.sources,
            *self.files,
            *self.include_dirs,
            *self.library_dirs,
            *self.runtime_files,
            *self.libraries,
            self.component_runtime,
            self.component_adapter,
        ):
            if value and (Path(value).is_absolute() or ".." in Path(value).parts):
                raise ValueError(f"SuLang 支持库文件必须是目录内相对路径：{value}")
        for definition in self.compile_definitions:
            normalize_compile_definition(definition)
        for library in self.libraries:
            if not is_library_path(library):
                validate_library_name(library)

    def to_reference(self) -> ModuleReference:
        self.validate()
        root = self.root or Path(".")
        include_dirs = [str(path) for path in self.resolved_include_dirs()]
        library_dirs = [str(path) for path in self.resolved_library_dirs()]
        # 支持库展示名允许空格和标点，项目引用名必须符合源码标识符规则。
        reference_name = re.sub(r"\W+", "_", self.name, flags=re.UNICODE).strip("_")
        if not reference_name or reference_name[0].isdigit():
            reference_name = self.id.replace("-", "_")
        runtime_files = [str(path) for path in self.resolved_runtime_files()]
        component_runtime = self.resolved_component_runtime()
        if component_runtime is not None and str(component_runtime) not in runtime_files:
            runtime_files.append(str(component_runtime))
        return ModuleReference(
            name=reference_name,
            kind={
                "static": "static_library",
                "dynamic": "dynamic_library",
                "module": "module_library",
                "component": "dynamic_library",
                "dui_component": "dynamic_library",
                "win32_component": "static_library",
            }[self.kind],
            path=str(root),
            include_dirs=include_dirs,
            library_dirs=library_dirs,
            libraries=list(self.libraries),
            headers=[str(path) for path in self.resolved_headers()],
            sources=[str(path) for path in self.resolved_sources()],
            compile_definitions=list(self.compile_definitions),
            runtime_files=runtime_files,
            module_id=self.id,
            module_version=self.version,
            module_api_version=self.api_version,
            module_ide_version=self.ide_version,
            module_manifest_version=self.manifest_version,
            module_abi=self.abi,
            module_capabilities=list(self.capabilities),
            module_systems=list(self.systems),
            module_toolchains=list(self.toolchains),
            module_configurations=list(self.configurations),
            module_component_mode=self.effective_component_mode if self.is_component_library else "",
            module_component_runtime=str(self.resolved_component_runtime() or ""),
            module_component_entry=self.component_entry if self.is_component_library else "",
            remark=f"支持库 {self.id} · {self.version}",
        )

    def to_reference_tree(self, registry) -> list[ModuleReference]:
        """按依赖顺序生成完整项目引用，供界面、命令和测试复用。"""
        return [manifest.to_reference() for manifest in registry.resolve_dependencies(self.id)]

    def parse_symbols(self) -> LibrarySymbolSet:
        """解析头文件，提取支持库导出的函数与类型符号。"""
        if self.symbol_index:
            index_path = self.resolve(self.symbol_index)
            try:
                return LibrarySymbolSet.from_dict(json.loads(index_path.read_text(encoding="utf-8")))
            except (OSError, TypeError, ValueError, json.JSONDecodeError) as error:
                return LibrarySymbolSet(diagnostics=[f"读取符号索引 {index_path} 失败：{error}"])
        symbols = LibrarySymbolSet()
        symbols.diagnostics.extend(self.diagnostics())
        if not self.headers:
            return symbols
        categorized = "symbol_categories" in self.capabilities
        category_by_header = {
            Path(path).as_posix(): category
            for path, category in self.header_categories
        }
        for header in self.headers:
            header_path = self.resolve(header)
            category = category_by_header.get(Path(header).as_posix(), "")
            if categorized and not category:
                category = Path(header).stem
            if category and category not in symbols.categories:
                symbols.categories.append(category)
            if not header_path.is_file():
                symbols.diagnostics.append(f"头文件不存在：{header_path}")
                continue
            try:
                stat = header_path.stat()
                functions, classes, types, constants, diagnostics = _parse_header_cached(
                    str(header_path),
                    stat.st_mtime_ns,
                    stat.st_size,
                )
                if self.is_component_library:
                    # 组件头文件同时包含实现辅助代码；只有带中文名称的普通符号才是公开接口。
                    functions = tuple(item for item in functions if item.display_name.strip())
                    types = tuple(item for item in types if item.display_name.strip())
                    constants = tuple(item for item in constants if item.display_name.strip())
                    if _header_declares_component(header_path):
                        # 组件声明头里的类只是组件元数据载体（与组件同名，如 CSuButton），
                        # 组件本身已经在「组件」分组里，这里不能再当作公开数据类型列出。
                        types = tuple(
                            item
                            for item in types
                            if str(getattr(item, "kind", "")).casefold() != "class"
                        )
                if category:
                    functions = tuple(replace(item, category=category) for item in functions)
                    classes = tuple(replace(item, category=category, source=str(header_path)) for item in classes)
                    types = tuple(replace(item, category=category) for item in types)
                    constants = tuple(replace(item, category=category) for item in constants)
                symbols.functions.extend(functions)
                symbols.classes.extend(classes)
                symbols.types.extend(types)
                symbols.constants.extend(constants)
                symbols.diagnostics.extend(diagnostics)
            except (OSError, ValueError) as error:
                symbols.diagnostics.append(f"解析头文件 {header_path} 失败：{error}")
        return symbols
