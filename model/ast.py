from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from model.format_versions import SCHEMA_VERSION
from project_formats import SOURCE_SUFFIX

CODE_FILE_KINDS = {"code", "globals", "types", "resources"}

if TYPE_CHECKING:
    from model.resources import ProjectResource
    from model.window_form import WindowForm


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def _mapping(data: Any, label: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError(f"{label}必须是对象")  # noqa: TRY004
    return data


def _mapping_list(data: dict[str, Any], key: str, label: str) -> list[dict[str, Any]]:
    value = data.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"{label}必须是对象列表")
    return value


def _string_list(data: dict[str, Any], key: str, label: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{label}必须是字符串列表")
    return list(value)


@dataclass(frozen=True, slots=True)
class DataType:
    name: str = "无返回值"
    qualified_name: str = ""
    is_custom: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "qualified_name": self.qualified_name, "is_custom": self.is_custom}

    @classmethod
    def from_dict(cls, data: Any) -> DataType:
        if isinstance(data, str):
            return cls(name=data)
        if not isinstance(data, dict):
            raise TypeError("数据类型必须是字符串或对象")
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
    def from_dict(cls, data: Any) -> SourcePosition | None:
        if not data:
            return None
        value = _mapping(data, "源码位置")
        try:
            line = int(value.get("line", 0))
            column = int(value.get("column", 0))
        except (TypeError, ValueError) as error:
            raise ValueError("源码位置的行列必须是整数") from error
        return cls(line=line, column=column)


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
        return {"id": self.id, "name": self.name, "type": self.type.to_dict(),
                "is_by_ref": self.is_by_ref, "is_nullable": self.is_nullable,
                "is_array": self.is_array, "remark": self.remark}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Parameter:
        data = _mapping(data, "参数")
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
        return {"id": self.id, "name": self.name, "type": self.type.to_dict(),
                "is_static": self.is_static, "is_array": self.is_array, "remark": self.remark}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Variable:
        data = _mapping(data, "变量")
        return cls(
            id=str(data.get("id") or new_id("var")),
            name=str(data.get("name", "")),
            type=DataType.from_dict(data.get("type", "通用型")),
            is_static=bool(data.get("is_static", False)),
            is_array=bool(data.get("is_array", False)),
            remark=str(data.get("remark", "")),
        )


@dataclass(slots=True)
class Constant:
    """易语言常量表中的一项，代码中通过 ``#名称`` 引用。"""

    id: str = field(default_factory=lambda: new_id("const"))
    name: str = ""
    value: str = ""
    is_public: bool = False
    remark: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "value": self.value,
            "is_public": self.is_public,
            "remark": self.remark,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Constant:
        data = _mapping(data, "常量")
        return cls(
            id=str(data.get("id") or new_id("const")),
            name=str(data.get("name", "")),
            value=str(data.get("value", "")),
            is_public=bool(data.get("is_public", False)),
            remark=str(data.get("remark", "")),
        )


@dataclass(slots=True)
class TypeDefinition:
    id: str = field(default_factory=lambda: new_id("type"))
    name: str = "NewType"
    kind: str = "struct"
    remark: str = ""
    members: list[Variable] = field(default_factory=list)
    is_public: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "is_public": self.is_public,
            "remark": self.remark,
            "members": [item.to_dict() for item in self.members],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TypeDefinition:
        data = _mapping(data, "数据类型")
        return cls(
            id=str(data.get("id") or new_id("type")),
            name=str(data.get("name", "NewType")),
            kind=str(data.get("kind", "struct")),
            is_public=bool(data.get("is_public", False)),
            remark=str(data.get("remark", "")),
            members=[Variable.from_dict(item) for item in _mapping_list(data, "members", "数据类型成员")],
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
    sources: list[str] = field(default_factory=list)
    runtime_files: list[str] = field(default_factory=list)
    module_id: str = ""
    module_version: str = ""
    module_api_version: str = ""
    module_ide_version: str = ""
    module_manifest_version: int = 1
    module_abi: str = ""
    module_capabilities: list[str] = field(default_factory=list)
    module_systems: list[str] = field(default_factory=list)
    module_toolchains: list[str] = field(default_factory=list)
    module_configurations: list[str] = field(default_factory=list)
    # DUI 组件支持库的实现模式；源码型支持库在宿主工程中直接编译。
    module_component_mode: str = ""
    module_component_runtime: str = ""
    module_component_entry: str = ""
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
            "sources": list(self.sources),
            "runtime_files": list(self.runtime_files),
            "module_id": self.module_id,
            "module_version": self.module_version,
            "module_api_version": self.module_api_version,
            "module_ide_version": self.module_ide_version,
            "module_manifest_version": self.module_manifest_version,
            "module_abi": self.module_abi,
            "module_capabilities": list(self.module_capabilities),
            "module_systems": list(self.module_systems),
            "module_toolchains": list(self.module_toolchains),
            "module_configurations": list(self.module_configurations),
            "module_component_mode": self.module_component_mode,
            "module_component_runtime": self.module_component_runtime,
            "module_component_entry": self.module_component_entry,
            "enabled": self.enabled,
            "remark": self.remark,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ModuleReference:
        data = _mapping(data, "模块引用")

        return cls(
            id=str(data.get("id") or new_id("ref")),
            name=str(data.get("name", "基础模块")),
            kind=str(data.get("kind", "project")),
            path=str(data.get("path", "")),
            include_dirs=_string_list(data, "include_dirs", "模块 include 目录"),
            library_dirs=_string_list(data, "library_dirs", "模块库目录"),
            libraries=_string_list(data, "libraries", "模块库"),
            compile_definitions=_string_list(data, "compile_definitions", "模块编译宏"),
            headers=_string_list(data, "headers", "模块头文件"),
            sources=_string_list(data, "sources", "模块源码文件"),
            runtime_files=_string_list(data, "runtime_files", "模块运行时文件"),
            module_id=str(data.get("module_id", "")),
            module_version=str(data.get("module_version", "")),
            module_api_version=str(data.get("module_api_version", "")),
            module_ide_version=str(data.get("module_ide_version", "")),
            module_manifest_version=int(data.get("module_manifest_version", 1)),
            module_abi=str(data.get("module_abi", "")),
            module_capabilities=_string_list(data, "module_capabilities", "模块能力"),
            module_systems=_string_list(data, "module_systems", "模块支持平台"),
            module_toolchains=_string_list(data, "module_toolchains", "模块工具链"),
            module_configurations=_string_list(data, "module_configurations", "模块构建配置"),
            module_component_mode=str(data.get("module_component_mode", "")),
            module_component_runtime=str(data.get("module_component_runtime", "")),
            module_component_entry=str(data.get("module_component_entry", "")),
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
    def from_dict(cls, data: dict[str, Any]) -> CppEmbed:
        data = _mapping(data, "C++ 嵌入")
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
        # 标量字段直接复制；只隔离可变元数据，避免 asdict 递归遍历每条语句。
        return {"id": self.id, "kind": self.kind, "text": self.text,
                "source_position": self.source_position.to_dict() if self.source_position else None,
                "metadata": deepcopy(self.metadata) if self.metadata else {}}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Statement:
        data = _mapping(data, "代码语句")
        metadata = data.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("代码语句 metadata 必须是对象")  # noqa: TRY004
        return cls(
            id=str(data.get("id") or new_id("stmt")),
            kind=str(data.get("kind", "raw")),
            text=str(data.get("text", "")),
            source_position=SourcePosition.from_dict(data.get("source_position")),
            metadata=deepcopy(metadata),
        )


@dataclass(slots=True)
class Subroutine:
    id: str = field(default_factory=lambda: new_id("sub"))
    name: str = "Subroutine"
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
    def from_dict(cls, data: dict[str, Any]) -> Subroutine:
        data = _mapping(data, "子程序")
        return cls(
            id=str(data.get("id") or new_id("sub")),
            name=str(data.get("name", "Subroutine")),
            return_type=DataType.from_dict(data.get("return_type", "无返回值")),
            is_public=bool(data.get("is_public", False)),
            remark=str(data.get("remark", "")),
            parameters=[Parameter.from_dict(item) for item in _mapping_list(data, "parameters", "参数")],
            variables=[Variable.from_dict(item) for item in _mapping_list(data, "variables", "局部变量")],
            statements=[Statement.from_dict(item) for item in _mapping_list(data, "statements", "代码语句")],
        )


@dataclass(slots=True)
class Assembly:
    id: str = field(default_factory=lambda: new_id("asm"))
    name: str = "Assembly1"
    remark: str = ""
    assembly_variables: list[Variable] = field(default_factory=list)
    global_variables: list[Variable] = field(default_factory=list)
    type_definitions: list[TypeDefinition] = field(default_factory=list)
    subroutines: list[Subroutine] = field(default_factory=list)
    is_class: bool = False
    base_class: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "remark": self.remark,
            "base_class": self.base_class,
            "assembly_variables": [item.to_dict() for item in self.assembly_variables],
            "global_variables": [item.to_dict() for item in self.global_variables],
            "type_definitions": [item.to_dict() for item in self.type_definitions],
            "subroutines": [item.to_dict() for item in self.subroutines],
            "is_class": self.is_class,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Assembly:
        data = _mapping(data, "程序集")
        is_class = bool(data.get("is_class", False))
        assembly_variables = [
            Variable.from_dict(item)
            for item in _mapping_list(data, "assembly_variables", "程序集变量")
        ]
        global_variables = [
            Variable.from_dict(item)
            for item in _mapping_list(data, "global_variables", "全局变量")
        ]
        # 兼容类功能初版：当时类成员暂存在 global_variables 中。
        if is_class and "assembly_variables" not in data:
            assembly_variables, global_variables = global_variables, []
        return cls(
            id=str(data.get("id") or new_id("asm")),
            name=str(data.get("name", "Assembly1")),
            remark=str(data.get("remark", "")),
            assembly_variables=assembly_variables,
            global_variables=global_variables,
            type_definitions=[TypeDefinition.from_dict(item) for item in _mapping_list(data, "type_definitions", "数据类型")],
            subroutines=[Subroutine.from_dict(item) for item in _mapping_list(data, "subroutines", "子程序")],
            is_class=is_class,
            base_class=str(data.get("base_class", "")),
        )


@dataclass(slots=True)
class CodeFile:
    """项目源码文件；函数、全局变量和数据类型使用统一文件模型。"""

    id: str = field(default_factory=lambda: new_id("file"))
    name: str = "代码文件1"
    relative_path: str = f"代码文件1{SOURCE_SUFFIX}"
    assembly_ids: list[str] = field(default_factory=list)
    cpp_embeds: list[CppEmbed] = field(default_factory=list)
    file_kind: str = "code"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "relative_path": self.relative_path,
            "assembly_ids": list(self.assembly_ids),
            "cpp_embeds": [item.to_dict() for item in self.cpp_embeds],
            "file_kind": self.file_kind,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CodeFile:
        data = _mapping(data, "代码文件")
        assembly_ids = data.get("assembly_ids", data.get("assemblies", []))
        if not isinstance(assembly_ids, list) or any(not isinstance(item, str) for item in assembly_ids):
            raise ValueError("代码文件程序集引用必须是字符串列表")
        return cls(
            id=str(data.get("id") or new_id("file")),
            name=str(data.get("name", "代码文件1")),
            relative_path=str(data.get("relative_path", data.get("path", f"代码文件1{SOURCE_SUFFIX}"))),
            assembly_ids=list(assembly_ids),
            cpp_embeds=[CppEmbed.from_dict(item) for item in _mapping_list(data, "cpp_embeds", "代码文件 C++ 嵌入")],
            file_kind=str(data.get("file_kind", data.get("kind", "code"))) or "code",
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
    forms: list[WindowForm] = field(default_factory=list)
    resources: list[ProjectResource] = field(default_factory=list)
    constants: list[Constant] = field(default_factory=list)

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
            "forms": [item.to_dict() for item in self.forms],
            "resources": [item.to_dict() for item in self.resources],
            "constants": [item.to_dict() for item in self.constants],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Program:
        from model.resources import ProjectResource
        from model.window_form import WindowForm

        data = _mapping(data, "项目")
        try:
            version = int(data.get("schema_version", 1))
        except (TypeError, ValueError) as error:
            raise ValueError("项目 schema_version 必须是整数") from error
        if version > SCHEMA_VERSION:
            raise ValueError(f"项目版本 {version} 高于当前支持版本 {SCHEMA_VERSION}")
        metadata = data.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("项目 metadata 必须是对象")  # noqa: TRY004
        return cls(
            schema_version=SCHEMA_VERSION,
            id=str(data.get("id") or new_id("program")),
            name=str(data.get("name", "未命名项目")),
            description=str(data.get("description", "")),
            assemblies=[Assembly.from_dict(item) for item in _mapping_list(data, "assemblies", "程序集")],
            metadata=deepcopy(metadata),
            code_files=[CodeFile.from_dict(item) for item in _mapping_list(
                {"items": data.get("code_files", data.get("files", []))}, "items", "代码文件")],
            module_references=[ModuleReference.from_dict(item) for item in _mapping_list(data, "module_references", "模块引用")],
            forms=[WindowForm.from_dict(item) for item in _mapping_list(data, "forms", "窗体")],
            resources=[ProjectResource.from_dict(item) for item in _mapping_list(data, "resources", "资源")],
            constants=[Constant.from_dict(item) for item in _mapping_list(data, "constants", "常量")],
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

    def find_form(self, form_id: str) -> WindowForm | None:
        return next((item for item in self.forms if item.id == form_id), None)

    def find_resource(self, resource_id: str) -> ProjectResource | None:
        return next((item for item in self.resources if item.id == resource_id), None)

    def find_constant(self, constant_id: str) -> Constant | None:
        return next((item for item in self.constants if item.id == constant_id), None)

    def find_code_file(self, code_file_id: str) -> CodeFile | None:
        return next((item for item in self.code_files if item.id == code_file_id), None)

    def code_file_for_assembly(self, assembly_id: str) -> CodeFile | None:
        return next((
            item for item in self.code_files
            if item.file_kind == "code" and assembly_id in item.assembly_ids
        ), None)

    def code_file_for_subroutine(self, subroutine_id: str) -> CodeFile | None:
        found = self.find_subroutine(subroutine_id)
        return self.code_file_for_assembly(found[0].id) if found else None

    def ensure_code_files(self) -> list[CodeFile]:
        """创建程序集源码文件，并按项目设置补齐声明源码文件。"""
        if not self.code_files and self.assemblies:
            self.code_files = [
                CodeFile(
                    name=assembly.name,
                    relative_path=f"{assembly.name}{SOURCE_SUFFIX}",
                    assembly_ids=[assembly.id],
                )
                for assembly in self.assemblies
            ]
        files = self.normalize_code_files()
        if self.metadata.get("split_declaration_files"):
            assembly_ids = [assembly.id for assembly in self.assemblies if not assembly.is_class]
            declarations = (
                ("globals", "全局变量.su"),
                ("types", "数据类型.su"),
                ("resources", "资源.su"),
            )
            for file_kind, relative_path in declarations:
                existing = next((item for item in files if item.file_kind == file_kind), None)
                if existing is not None:
                    existing.assembly_ids = [] if file_kind == "resources" else list(assembly_ids)
                    continue
                files.append(CodeFile(
                    name=Path(relative_path).stem,
                    relative_path=relative_path,
                    assembly_ids=list(assembly_ids) if file_kind != "resources" else [],
                    file_kind=file_kind,
                ))
            order = {"code": 0, "globals": 1, "types": 2, "resources": 3}
            files.sort(key=lambda item: order.get(item.file_kind, 99))
            self.code_files = files
        return files

    def normalize_code_files(self) -> list[CodeFile]:
        """Keep file references valid and assign unowned assemblies to new files."""
        assembly_ids = {assembly.id for assembly in self.assemblies}
        normalized: list[CodeFile] = []
        owned: set[str] = set()
        for code_file in self.code_files:
            if code_file.file_kind not in CODE_FILE_KINDS:
                code_file.file_kind = "code"
            references = []
            for assembly_id in code_file.assembly_ids:
                if assembly_id in assembly_ids and (
                    code_file.file_kind != "code" or assembly_id not in owned
                ):
                    references.append(assembly_id)
                    if code_file.file_kind == "code":
                        owned.add(assembly_id)
            if references or (
                self.metadata.get("split_declaration_files")
                and code_file.file_kind in {"globals", "types", "resources"}
            ):
                code_file.assembly_ids = references
                if not code_file.name.strip():
                    code_file.name = "代码文件"
                if not code_file.relative_path.strip():
                    code_file.relative_path = f"{code_file.name}{SOURCE_SUFFIX}"
                normalized.append(code_file)
        for assembly in self.assemblies:
            if assembly.id not in owned:
                # 拆分声明模式下，只有声明而没有子程序的程序集可以暂时
                # 不创建函数源码文件；用户首次创建子程序时再补齐函数文件。
                # 这样空白项目录入全局变量或数据类型不会生成无意义的空代码页。
                declaration_only = (
                    self.metadata.get("split_declaration_files")
                    and not assembly.is_class
                    and not assembly.subroutines
                    and any(
                        assembly.id in item.assembly_ids
                        for item in normalized
                        if item.file_kind in {"globals", "types"}
                    )
                )
                if declaration_only:
                    continue
                normalized.append(CodeFile(
                    name=assembly.name,
                    relative_path=f"{assembly.name}{SOURCE_SUFFIX}",
                    assembly_ids=[assembly.id],
                    file_kind="code",
                ))
        self.code_files = normalized
        return self.code_files

    @classmethod
    def create_default(cls) -> Program:
        from model.project_templates import create_project

        return create_project("console")
