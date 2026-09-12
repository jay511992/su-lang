from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class LibraryParameter:
    """支持库函数参数描述。"""
    name: str
    type: str = ""
    description: str = ""
    is_by_ref: bool = False
    is_array: bool = False
    default_value: str = ""
    display_name: str = ""
    display_type: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "type": self.type, "display_type": self.display_type, "description": self.description,
                "is_by_ref": self.is_by_ref, "is_array": self.is_array,
                "default_value": self.default_value}


@dataclass(frozen=True, slots=True)
class LibraryFunction:
    """支持库导出函数描述。"""
    name: str
    return_type: str = "无返回值"
    description: str = ""
    remark: str = ""
    parameters: tuple[LibraryParameter, ...] = ()
    display_name: str = ""
    return_display_name: str = ""
    return_display_type: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "return_type": self.return_type,
                "return_display_name": self.return_display_name, "return_display_type": self.return_display_type,
                "description": self.description, "remark": self.remark,
                "parameters": [parameter.to_dict() for parameter in self.parameters]}

    @property
    def signature(self) -> str:
        """返回可读的函数签名。"""
        params = ", ".join(f"{p.type} {p.name}" if p.type else p.name for p in self.parameters)
        return f"{self.return_type} {self.name}({params})"

    @property
    def label(self) -> str:
        return self.display_name or self.name


@dataclass(frozen=True, slots=True)
class LibraryType:
    """支持库导出数据类型描述。"""
    name: str
    kind: str = "struct"
    description: str = ""
    members: tuple[LibraryParameter, ...] = ()
    display_name: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "kind": self.kind, "description": self.description,
                "members": [member.to_dict() for member in self.members]}


@dataclass(frozen=True, slots=True)
class LibraryConstant:
    """支持库导出的常量或宏常量。"""
    name: str
    value: str = ""
    type: str = ""
    description: str = ""
    display_name: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "value": self.value, "type": self.type,
                "description": self.description}


@dataclass(slots=True)
class LibrarySymbolSet:
    """一个支持库解析出的全部符号集合。"""
    functions: list[LibraryFunction] = field(default_factory=list)
    types: list[LibraryType] = field(default_factory=list)
    constants: list[LibraryConstant] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)

    def all_names(self) -> list[str]:
        """返回所有函数和类型名称，用于代码补全。"""
        return ([name for item in self.functions for name in (item.name, item.display_name) if name]
                + [name for item in self.types for name in (item.name, item.display_name) if name]
                + [name for item in self.constants for name in (item.name, item.display_name) if name])

    def to_dict(self) -> dict[str, object]:
        return {"functions": [func.to_dict() for func in self.functions],
                "types": [typ.to_dict() for typ in self.types],
                "constants": [item.to_dict() for item in self.constants],
                "diagnostics": list(self.diagnostics)}
