from __future__ import annotations

import json
import platform as platform_module
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from model.ast import ModuleReference
from model.module_fields import (
    is_library_path,
    normalize_compile_definition,
    validate_library_name,
)
from modules.header_parser import HeaderParser
from modules.symbols import LibrarySymbolSet


@lru_cache(maxsize=128)
def _parse_header_cached(
    path_text: str,
    modified_ns: int,
    size: int,
) -> tuple[tuple, tuple, tuple, tuple[str, ...]]:
    """按路径和文件状态缓存头文件解析结果，避免界面刷新反复解析。"""
    del modified_ns, size
    parsed = HeaderParser().parse_file(Path(path_text))
    return (
        tuple(parsed.functions),
        tuple(parsed.types),
        tuple(parsed.constants),
        tuple(parsed.diagnostics),
    )


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    id: str
    name: str
    version: str = "1.0.0"
    kind: str = "dynamic"
    platforms: tuple[str, ...] = ("windows-x64",)
    include_dirs: tuple[str, ...] = ()
    library_dirs: tuple[str, ...] = ()
    libraries: tuple[str, ...] = ()
    runtime_files: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    headers: tuple[str, ...] = ()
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

        systems = values("systems") or values("platforms") or ("windows-x64",)
        manifest = cls(
            id=str(data["id"]),
            name=str(data.get("name", data["id"])),
            version=str(data.get("version", "1.0.0")),
            kind=str(data.get("kind", "dynamic")),
            platforms=systems,
            include_dirs=values("include_dirs"),
            library_dirs=values("library_dirs"),
            libraries=values("libraries"),
            runtime_files=values("runtime_files"),
            dependencies=values("dependencies"),
            headers=values("headers"),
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
        return {"id": self.id, "name": self.name, "version": self.version, "kind": self.kind,
                "platforms": list(self.platforms), "systems": list(self.systems or self.platforms),
                "author": self.author, "homepage": self.homepage,
                "files": list(self.files), "include_dirs": list(self.include_dirs),
                "library_dirs": list(self.library_dirs), "libraries": list(self.libraries),
                "runtime_files": list(self.runtime_files), "dependencies": list(self.dependencies),
                "headers": list(self.headers), "sources": list(self.sources),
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

    def supports_platform(
        self,
        target_platform: str,
        operating_system: str | None = None,
    ) -> bool:
        """判断清单系统声明是否兼容 IDE 的目标平台名称。"""
        requested = target_platform.strip().casefold()
        system_name = (operating_system or platform_module.system()).strip().casefold()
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

    def diagnostics(self, available_module_ids: set[str] | None = None) -> list[str]:
        """返回清单声明与磁盘内容之间的完整性诊断。"""
        issues: list[str] = []
        path_fields = {
            "头文件": self.headers,
            "源码文件": self.sources,
            "文件": self.files,
            "包含目录": self.include_dirs,
            "库目录": self.library_dirs,
            "运行时文件": self.runtime_files,
        }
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
        for value in (*self.headers, *self.sources, *self.runtime_files, *library_files):
            normalized = Path(value).as_posix()
            if normalized not in declared_files:
                issues.append(f"files 未包含已声明文件：{normalized}")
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
        if self.kind not in {"static", "dynamic", "module"}:
            raise ValueError(f"SuLang 支持库类型必须是 static、dynamic 或 module：{self.id}")
        if not self.id.strip() or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", self.id):
            raise ValueError(f"SuLang 模块 ID 无效：{self.id}")
        if not self.name.strip():
            raise ValueError(f"SuLang 模块名称不能为空：{self.id}")
        if not self.version.strip():
            raise ValueError(f"SuLang 支持库版本不能为空：{self.id}")
        if not self.systems:
            raise ValueError(f"SuLang 支持库必须声明 systems：{self.id}")
        for dependency in self.dependencies:
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", dependency):
                raise ValueError(f"SuLang 支持库依赖 ID 无效：{dependency}")
            if dependency == self.id:
                raise ValueError(f"SuLang 支持库不能依赖自身：{self.id}")
        for value in (
            *self.headers,
            *self.sources,
            *self.files,
            *self.include_dirs,
            *self.library_dirs,
            *self.runtime_files,
            *self.libraries,
        ):
            if Path(value).is_absolute() or ".." in Path(value).parts:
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
        return ModuleReference(
            name=reference_name,
            kind={
                "static": "static_library",
                "dynamic": "dynamic_library",
                "module": "module_library",
            }[self.kind],
            path=str(root),
            include_dirs=include_dirs,
            library_dirs=library_dirs,
            libraries=list(self.libraries),
            headers=[str(path) for path in self.resolved_headers()],
            sources=[str(path) for path in self.resolved_sources()],
            compile_definitions=list(self.compile_definitions),
            runtime_files=[str(path) for path in self.resolved_runtime_files()],
            module_id=self.id,
            module_version=self.version,
            remark=f"支持库 {self.id} · {self.version}",
        )

    def parse_symbols(self) -> LibrarySymbolSet:
        """解析头文件，提取支持库导出的函数与类型符号。"""
        symbols = LibrarySymbolSet()
        symbols.diagnostics.extend(self.diagnostics())
        if not self.headers:
            return symbols
        for header in self.headers:
            header_path = self.resolve(header)
            if not header_path.is_file():
                symbols.diagnostics.append(f"头文件不存在：{header_path}")
                continue
            try:
                stat = header_path.stat()
                functions, types, constants, diagnostics = _parse_header_cached(
                    str(header_path),
                    stat.st_mtime_ns,
                    stat.st_size,
                )
                symbols.functions.extend(functions)
                symbols.types.extend(types)
                symbols.constants.extend(constants)
                symbols.diagnostics.extend(diagnostics)
            except (OSError, ValueError) as error:
                symbols.diagnostics.append(f"解析头文件 {header_path} 失败：{error}")
        return symbols
