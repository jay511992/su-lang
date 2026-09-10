from __future__ import annotations

from dataclasses import dataclass
import json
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
    root: Path | None = None

    SUFFIX = ".sumod"

    @classmethod
    def load(cls, path: str | Path) -> "ModuleManifest":
        manifest_path = Path(path).resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not str(data.get("id", "")).strip():
            raise ValueError(f"SuLang 模块清单缺少 id：{manifest_path}")
        values = lambda key: tuple(str(item) for item in data.get(key, []) if str(item).strip())
        return cls(str(data["id"]), str(data.get("name", data["id"])), str(data.get("version", "1.0.0")),
                   str(data.get("kind", "dynamic")), values("platforms") or ("windows-x64",), values("include_dirs"),
                   values("library_dirs"), values("libraries"), values("runtime_files"), values("dependencies"),
                   values("headers"), str(data.get("documentation", "")), manifest_path.parent)

    def to_dict(self) -> dict[str, object]:
        return {"id": self.id, "name": self.name, "version": self.version, "kind": self.kind,
                "platforms": list(self.platforms), "include_dirs": list(self.include_dirs),
                "library_dirs": list(self.library_dirs), "libraries": list(self.libraries),
                "runtime_files": list(self.runtime_files), "dependencies": list(self.dependencies),
                "headers": list(self.headers), "documentation": self.documentation}

    def resolve(self, value: str) -> Path:
        if self.root is None:
            return Path(value)
        return (self.root / value).resolve()

    def validate(self) -> None:
        if self.kind not in {"static", "dynamic"}:
            raise ValueError(f"SuLang 模块类型必须是 static 或 dynamic：{self.id}")
        if not self.id.strip() or any(character.isspace() for character in self.id):
            raise ValueError(f"SuLang 模块 ID 无效：{self.id}")
        if not self.name.strip():
            raise ValueError(f"SuLang 模块名称不能为空：{self.id}")

    def to_reference(self) -> ModuleReference:
        self.validate()
        root = self.root or Path(".")
        return ModuleReference(
            name=self.name,
            kind="static_library" if self.kind == "static" else "dynamic_library",
            path=str(root),
            include_dirs=list(self.include_dirs),
            library_dirs=list(self.library_dirs),
            libraries=list(self.libraries),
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
                symbols.diagnostics.extend(parsed.diagnostics)
            except (OSError, ValueError) as error:
                symbols.diagnostics.append(f"解析头文件 {header_path} 失败：{error}")
        return symbols
