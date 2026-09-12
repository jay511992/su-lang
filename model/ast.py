from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable
from uuid import uuid4

from project_formats import SOURCE_SUFFIX


SCHEMA_VERSION = 4


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


@dataclass(frozen=True, slots=True)
class DataType:
    name: str = "无返回值"
    qualified_name: str = ""
    is_custom: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> "DataType":
        if isinstance(data, str):
            return cls(name=data)
        if not isinstance(data, dict):
            raise ValueError("数据类型必须是字符串或对象")
        return cls(
            name=str(data.get("name", "无返回值")),
            qualified_name=str(data.get("qualified_name", "")),
            is_custom=bool(data.get("is_custom", False)),
        )


@dataclass(frozen=True, slots=True)
class SourcePosition:
    line: int = 0
    column: int = 0

    def to_dict(self) -> dict[str, int]:
        return {"line": self.line, "column": self.column}

    @classmethod
    def from_dict(cls, data: Any) -> "SourcePosition | None":
        if not data:
            return None
        return cls(line=int(data.get("line", 0)), column=int(data.get("column", 0)))


@dataclass(slots=True)
class Parameter:
    id: str = field(default_factory=lambda: new_id("param"))
    name: str = ""
    type: DataType = field(default_factory=lambda: DataType("通用型"))
    is_by_ref: bool = False
    is_nullable: bool = False
    is_array: bool = False
    remark: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["type"] = self.type.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Parameter":
        return cls(
            id=str(data.get("id") or new_id("param")),
            name=str(data.get("name", "")),
            type=DataType.from_dict(data.get("type", "通用型")),
            is_by_ref=bool(data.get("is_by_ref", False)),
            is_nullable=bool(data.get("is_nullable", False)),
            is_array=bool(data.get("is_array", False)),
            remark=str(data.get("remark", "")),
        )


@dataclass(slots=True)
class Variable:
    id: str = field(default_factory=lambda: new_id("var"))
    name: str = ""
    type: DataType = field(default_factory=lambda: DataType("通用型"))
    is_static: bool = False
    is_array: bool = False
    remark: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["type"] = self.type.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Variable":
        return cls(
            id=str(data.get("id") or new_id("var")),
            name=str(data.get("name", "")),
            type=DataType.from_dict(data.get("type", "通用型")),
            is_static=bool(data.get("is_static", False)),
            is_array=bool(data.get("is_array", False)),
            remark=str(data.get("remark", "")),
        )


@dataclass(slots=True)
class TypeDefinition:
    id: str = field(default_factory=lambda: new_id("type"))
    name: str = "新数据类型"
    kind: str = "struct"
    remark: str = ""
    members: list[Variable] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "remark": self.remark,
            "members": [item.to_dict() for item in self.members],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TypeDefinition":
        return cls(
            id=str(data.get("id") or new_id("type")),
            name=str(data.get("name", "新数据类型")),
            kind=str(data.get("kind", "struct")),
            remark=str(data.get("remark", "")),
            members=[Variable.from_dict(item) for item in data.get("members", [])],
        )


@dataclass(slots=True)
class ModuleReference:
    """A project-level dependency consumed by the C++ generator/build."""

    id: str = field(default_factory=lambda: new_id("ref"))
    name: str = "基础模块"
    kind: str = "project"
    path: str = ""
    include_dirs: list[str] = field(default_factory=list)
    library_dirs: list[str] = field(default_factory=list)
    libraries: list[str] = field(default_factory=list)
    compile_definitions: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    runtime_files: list[str] = field(default_factory=list)
    enabled: bool = True
    remark: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "path": self.path,
            "include_dirs": list(self.include_dirs),
            "library_dirs": list(self.library_dirs),
            "libraries": list(self.libraries),
            "compile_definitions": list(self.compile_definitions),
            "headers": list(self.headers),
            "runtime_files": list(self.runtime_files),
            "enabled": self.enabled,
            "remark": self.remark,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModuleReference":
        def values(key: str) -> list[str]:
            raw = data.get(key, [])
            return [str(item) for item in raw] if isinstance(raw, (list, tuple)) else []

        return cls(
            id=str(data.get("id") or new_id("ref")),
            name=str(data.get("name", "基础模块")),
            kind=str(data.get("kind", "project")),
            path=str(data.get("path", "")),
            include_dirs=values("include_dirs"),
            library_dirs=values("library_dirs"),
            libraries=values("libraries"),
            compile_definitions=values("compile_definitions"),
            headers=values("headers"),
            runtime_files=values("runtime_files"),
            enabled=bool(data.get("enabled", True)),
            remark=str(data.get("remark", "")),
        )


@dataclass(slots=True)
class CppEmbed:
    """C++ source attached to one .su code file."""

    id: str = field(default_factory=lambda: new_id("cpp"))
    name: str = "NativeCode"
    mode: str = "inline"
    content: str = ""
    path: str = ""
    language: str = "cpp"
    compile_only: bool = False
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "mode": self.mode,
            "content": self.content,
            "path": self.path,
            "language": self.language,
            "compile_only": self.compile_only,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CppEmbed":
        return cls(
            id=str(data.get("id") or new_id("cpp")),
            name=str(data.get("name", "NativeCode")),
            mode=str(data.get("mode", "inline")),
            content=str(data.get("content", "")),
            path=str(data.get("path", "")),
            language=str(data.get("language", "cpp")),
            compile_only=bool(data.get("compile_only", False)),
            enabled=bool(data.get("enabled", True)),
        )


@dataclass(slots=True)
class Statement:
    id: str = field(default_factory=lambda: new_id("stmt"))
    kind: str = "raw"
    text: str = ""
    source_position: SourcePosition | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_position"] = self.source_position.to_dict() if self.source_position else None
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Statement":
        return cls(
            id=str(data.get("id") or new_id("stmt")),
            kind=str(data.get("kind", "raw")),
            text=str(data.get("text", "")),
            source_position=SourcePosition.from_dict(data.get("source_position")),
            metadata=deepcopy(data.get("metadata", {})),
        )


@dataclass(slots=True)
class Subroutine:
    id: str = field(default_factory=lambda: new_id("sub"))
    name: str = "新子程序"
    return_type: DataType = field(default_factory=DataType)
    is_public: bool = False
    remark: str = ""
    parameters: list[Parameter] = field(default_factory=list)
    variables: list[Variable] = field(default_factory=list)
    statements: list[Statement] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "return_type": self.return_type.to_dict(),
            "is_public": self.is_public,
            "remark": self.remark,
            "parameters": [item.to_dict() for item in self.parameters],
            "variables": [item.to_dict() for item in self.variables],
            "statements": [item.to_dict() for item in self.statements],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Subroutine":
        return cls(
            id=str(data.get("id") or new_id("sub")),
            name=str(data.get("name", "新子程序")),
            return_type=DataType.from_dict(data.get("return_type", "无返回值")),
            is_public=bool(data.get("is_public", False)),
            remark=str(data.get("remark", "")),
            parameters=[Parameter.from_dict(item) for item in data.get("parameters", [])],
            variables=[Variable.from_dict(item) for item in data.get("variables", [])],
            statements=[Statement.from_dict(item) for item in data.get("statements", [])],
        )


@dataclass(slots=True)
class Assembly:
    id: str = field(default_factory=lambda: new_id("asm"))
    name: str = "程序集1"
    remark: str = ""
    global_variables: list[Variable] = field(default_factory=list)
    type_definitions: list[TypeDefinition] = field(default_factory=list)
    subroutines: list[Subroutine] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "remark": self.remark,
            "global_variables": [item.to_dict() for item in self.global_variables],
            "type_definitions": [item.to_dict() for item in self.type_definitions],
            "subroutines": [item.to_dict() for item in self.subroutines],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Assembly":
        return cls(
            id=str(data.get("id") or new_id("asm")),
            name=str(data.get("name", "程序集1")),
            remark=str(data.get("remark", "")),
            global_variables=[Variable.from_dict(item) for item in data.get("global_variables", [])],
            type_definitions=[TypeDefinition.from_dict(item) for item in data.get("type_definitions", [])],
            subroutines=[Subroutine.from_dict(item) for item in data.get("subroutines", [])],
        )


@dataclass(slots=True)
class CodeFile:
    """A project source file and the assemblies declared in it."""

    id: str = field(default_factory=lambda: new_id("file"))
    name: str = "代码文件1"
    relative_path: str = f"代码文件1{SOURCE_SUFFIX}"
    assembly_ids: list[str] = field(default_factory=list)
    cpp_embeds: list[CppEmbed] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "relative_path": self.relative_path,
            "assembly_ids": list(self.assembly_ids),
            "cpp_embeds": [item.to_dict() for item in self.cpp_embeds],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CodeFile":
        return cls(
            id=str(data.get("id") or new_id("file")),
            name=str(data.get("name", "代码文件1")),
            relative_path=str(data.get("relative_path", data.get("path", f"代码文件1{SOURCE_SUFFIX}"))),
            assembly_ids=[str(item) for item in data.get("assembly_ids", data.get("assemblies", []))],
            cpp_embeds=[CppEmbed.from_dict(item) for item in data.get("cpp_embeds", [])],
        )


@dataclass(slots=True)
class Program:
    schema_version: int = SCHEMA_VERSION
    id: str = field(default_factory=lambda: new_id("program"))
    name: str = "未命名项目"
    description: str = ""
    assemblies: list[Assembly] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    code_files: list[CodeFile] = field(default_factory=list)
    module_references: list[ModuleReference] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "assemblies": [item.to_dict() for item in self.assemblies],
            "metadata": deepcopy(self.metadata),
            "code_files": [item.to_dict() for item in self.code_files],
            "module_references": [item.to_dict() for item in self.module_references],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Program":
        version = int(data.get("schema_version", 1))
        if version > SCHEMA_VERSION:
            raise ValueError(f"项目版本 {version} 高于当前支持版本 {SCHEMA_VERSION}")
        return cls(
            schema_version=SCHEMA_VERSION,
            id=str(data.get("id") or new_id("program")),
            name=str(data.get("name", "未命名项目")),
            description=str(data.get("description", "")),
            assemblies=[Assembly.from_dict(item) for item in data.get("assemblies", [])],
            metadata=deepcopy(data.get("metadata", {})),
            code_files=[CodeFile.from_dict(item) for item in data.get("code_files", data.get("files", []))],
            module_references=[ModuleReference.from_dict(item) for item in data.get("module_references", [])],
        )

    def find_subroutine(self, subroutine_id: str) -> tuple[Assembly, Subroutine] | None:
        for assembly in self.assemblies:
            for subroutine in assembly.subroutines:
                if subroutine.id == subroutine_id:
                    return assembly, subroutine
        return None

    def all_subroutines(self) -> Iterable[Subroutine]:
        for assembly in self.assemblies:
            yield from assembly.subroutines

    def find_code_file(self, code_file_id: str) -> CodeFile | None:
        return next((item for item in self.code_files if item.id == code_file_id), None)

    def code_file_for_assembly(self, assembly_id: str) -> CodeFile | None:
        return next((item for item in self.code_files if assembly_id in item.assembly_ids), None)

    def code_file_for_subroutine(self, subroutine_id: str) -> CodeFile | None:
        found = self.find_subroutine(subroutine_id)
        return self.code_file_for_assembly(found[0].id) if found else None

    def ensure_code_files(self) -> list[CodeFile]:
        """Create and normalize one stable source file entry for every assembly."""
        if not self.code_files and self.assemblies:
            self.code_files = [
                CodeFile(
                    name=assembly.name,
                    relative_path=f"{assembly.name}{SOURCE_SUFFIX}",
                    assembly_ids=[assembly.id],
                )
                for assembly in self.assemblies
            ]
        return self.normalize_code_files()

    def normalize_code_files(self) -> list[CodeFile]:
        """Keep file references valid and assign unowned assemblies to new files."""
        assembly_ids = {assembly.id for assembly in self.assemblies}
        normalized: list[CodeFile] = []
        owned: set[str] = set()
        for code_file in self.code_files:
            references = []
            for assembly_id in code_file.assembly_ids:
                if assembly_id in assembly_ids and assembly_id not in owned:
                    references.append(assembly_id)
                    owned.add(assembly_id)
            if references:
                code_file.assembly_ids = references
                if not code_file.name.strip():
                    code_file.name = "代码文件"
                if not code_file.relative_path.strip():
                    code_file.relative_path = f"{code_file.name}{SOURCE_SUFFIX}"
                normalized.append(code_file)
        for assembly in self.assemblies:
            if assembly.id not in owned:
                normalized.append(CodeFile(
                    name=assembly.name,
                    relative_path=f"{assembly.name}{SOURCE_SUFFIX}",
                    assembly_ids=[assembly.id],
                ))
        self.code_files = normalized
        return self.code_files

    @classmethod
    def create_default(cls) -> "Program":
        from model.project_templates import create_project

        return create_project("console")
