from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable
from uuid import uuid4


SCHEMA_VERSION = 1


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
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(slots=True)
class Subroutine:
    id: str = field(default_factory=lambda: new_id("sub"))
    name: str = "新子程序"
    return_type: DataType = field(default_factory=DataType)
    is_public: bool = False
    is_package: bool = False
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
            "is_package": self.is_package,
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
            is_package=bool(data.get("is_package", False)),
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
class Program:
    schema_version: int = SCHEMA_VERSION
    id: str = field(default_factory=lambda: new_id("program"))
    name: str = "未命名项目"
    description: str = ""
    assemblies: list[Assembly] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "assemblies": [item.to_dict() for item in self.assemblies],
            "metadata": self.metadata,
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
            metadata=dict(data.get("metadata", {})),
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

    @classmethod
    def create_default(cls) -> "Program":
        startup = Subroutine(
            name="启动",
            return_type=DataType("无返回值"),
            statements=[Statement(kind="raw", text='调试输出（“程序启动”）')],
        )
        return cls(assemblies=[Assembly(name="程序集1", subroutines=[startup])])
