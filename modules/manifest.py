from __future__ import annotations

from dataclasses import dataclass
import json
import re
from pathlib import Path

from model.ast import ModuleReference
from modules.header_parser import HeaderParser
from modules.symbols import LibrarySymbolSet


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
    def load(cls, path: str | Path) -> "ModuleManifest":
        manifest_path = Path(path).resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not str(data.get("id", "")).strip():
            raise ValueError(f"SuLang 模块清单缺少 id：{manifest_path}")
        values = lambda key: tuple(str(item) for item in data.get(key, []) if str(item).strip())
        systems = values("systems") or values("platforms") or ("windows-x64",)
        manifest = cls(str(data["id"]), str(data.get("name", data["id"])), str(data.get("version", "1.0.0")),
                   str(data.get("kind", "dynamic")), systems, values("include_dirs"),
                   values("library_dirs"), values("libraries"), values("runtime_files"), values("dependencies"),
                   values("headers"), str(data.get("documentation", data.get("description", ""))),
                   str(data.get("author", "")), str(data.get("homepage", "")), systems,
                   values("files"), values("compile_definitions"), manifest_path.parent)
        manifest.validate()
        return manifest

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "name": self.name, "version": self.version, "kind": self.kind,
                "platforms": list(self.platforms), "systems": list(self.systems or self.platforms),
                "author": self.author, "homepage": self.homepage,
                "files": list(self.files), "include_dirs": list(self.include_dirs),
                "library_dirs": list(self.library_dirs), "libraries": list(self.libraries),
                "runtime_files": list(self.runtime_files), "dependencies": list(self.dependencies),
                "headers": list(self.headers), "compile_definitions": list(self.compile_definitions),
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

    def resolved_runtime_files(self) -> tuple[Path, ...]:
        return tuple(self.resolve(value) for value in self.runtime_files)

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
        for value in (*self.headers, *self.files, *self.include_dirs, *self.library_dirs, *self.runtime_files):
            if Path(value).is_absolute() or ".." in Path(value).parts:
                raise ValueError(f"SuLang 支持库文件必须是目录内相对路径：{value}")

    def to_reference(self) -> ModuleReference:
        self.validate()
        root = self.root or Path(".")
        include_dirs = [str(path) for path in self.resolved_include_dirs()]
        library_dirs = [str(path) for path in self.resolved_library_dirs()]
        return ModuleReference(
            name=self.name,
            kind="static_library" if self.kind == "static" else "dynamic_library",
            path=str(root),
            include_dirs=include_dirs,
            library_dirs=library_dirs,
            libraries=list(self.libraries),
            headers=[str(path) for path in self.resolved_headers()],
            compile_definitions=list(self.compile_definitions),
            runtime_files=[str(path) for path in self.resolved_runtime_files()],
            remark=f"支持库 {self.id} · {self.version}",
        )

    def parse_symbols(self) -> LibrarySymbolSet:
        """解析头文件，提取支持库导出的函数与类型符号。"""
        parser = HeaderParser()
        symbols = LibrarySymbolSet()
        if not self.headers:
            return symbols
        for header in self.headers:
            header_path = self.resolve(header)
            if not header_path.is_file():
                symbols.diagnostics.append(f"头文件不存在：{header_path}")
                continue
            try:
                parsed = parser.parse_file(header_path)
                symbols.functions.extend(parsed.functions)
                symbols.types.extend(parsed.types)
                symbols.constants.extend(parsed.constants)
                symbols.diagnostics.extend(parsed.diagnostics)
            except (OSError, ValueError) as error:
                symbols.diagnostics.append(f"解析头文件 {header_path} 失败：{error}")
        return symbols
