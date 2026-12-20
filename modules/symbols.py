from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class LibraryParameter:
    """支持库函数参数描述。"""
    name: str
    type: str = ""
    description: str = ""
    is_by_ref: bool = False
    is_array: bool = False
    is_nullable: bool = False
    default_value: str = ""
    display_name: str = ""
    display_type: str = ""

    @property
    def label(self) -> str:
        return self.display_name.strip() or self.name

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "type": self.type, "display_type": self.display_type, "description": self.description,
                "is_by_ref": self.is_by_ref, "is_array": self.is_array,
                "is_nullable": self.is_nullable,
                "default_value": self.default_value}

    @classmethod
    def from_dict(cls, data: object) -> LibraryParameter:
        if not isinstance(data, dict) or not str(data.get("name", "")).strip():
            raise ValueError("支持库符号参数必须包含 name")
        return cls(
            name=str(data["name"]),
            type=str(data.get("type", "")),
            description=str(data.get("description", "")),
            is_by_ref=bool(data.get("is_by_ref", False)),
            is_array=bool(data.get("is_array", False)),
            is_nullable=bool(data.get("is_nullable", False)),
            default_value=str(data.get("default_value", "")),
            display_name=str(data.get("display_name", "")),
            display_type=str(data.get("display_type", "")),
        )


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
    category: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "return_type": self.return_type,
                "return_display_name": self.return_display_name, "return_display_type": self.return_display_type,
                "description": self.description, "remark": self.remark,
                "parameters": [parameter.to_dict() for parameter in self.parameters],
                "category": self.category}

    @classmethod
    def from_dict(cls, data: object) -> LibraryFunction:
        if not isinstance(data, dict) or not str(data.get("name", "")).strip():
            raise ValueError("支持库函数符号必须包含 name")
        parameters = data.get("parameters", [])
        if not isinstance(parameters, list):
            raise TypeError("支持库函数 parameters 必须是数组")
        return cls(
            name=str(data["name"]),
            return_type=str(data.get("return_type", "无返回值")),
            description=str(data.get("description", "")),
            remark=str(data.get("remark", "")),
            parameters=tuple(LibraryParameter.from_dict(item) for item in parameters),
            display_name=str(data.get("display_name", "")),
            return_display_name=str(data.get("return_display_name", "")),
            return_display_type=str(data.get("return_display_type", "")),
            category=str(data.get("category", "")),
        )

    @property
    def signature(self) -> str:
        """返回 C++ 声明签名。"""
        params = ", ".join(f"{p.type} {p.name}" if p.type else p.name for p in self.parameters)
        return f"{self.return_type} {self.name}({params})"

    def display_signature(self, *, name: str = "") -> str:
        """返回 IDE 中展示的函数签名，优先使用支持库的中文注解。"""
        params = ", ".join(f"{p.display_type or p.type} {p.label}".strip() for p in self.parameters)
        return f"{self.return_display_type or self.return_type} {name or self.label}({params})"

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
    category: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "kind": self.kind, "description": self.description,
                "members": [member.to_dict() for member in self.members],
                "category": self.category}

    @classmethod
    def from_dict(cls, data: object) -> LibraryType:
        if not isinstance(data, dict) or not str(data.get("name", "")).strip():
            raise ValueError("支持库类型符号必须包含 name")
        members = data.get("members", [])
        if not isinstance(members, list):
            raise TypeError("支持库类型 members 必须是数组")
        return cls(
            name=str(data["name"]),
            kind=str(data.get("kind", "struct")),
            description=str(data.get("description", "")),
            members=tuple(LibraryParameter.from_dict(item) for item in members),
            display_name=str(data.get("display_name", "")),
            category=str(data.get("category", "")),
        )


@dataclass(frozen=True, slots=True)
class LibraryConstant:
    """支持库导出的常量或宏常量。"""
    name: str
    value: str = ""
    type: str = ""
    description: str = ""
    display_name: str = ""
    category: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "display_name": self.display_name, "value": self.value, "type": self.type,
                "description": self.description, "category": self.category}

    @classmethod
    def from_dict(cls, data: object) -> LibraryConstant:
        if not isinstance(data, dict) or not str(data.get("name", "")).strip():
            raise ValueError("支持库常量符号必须包含 name")
        return cls(
            name=str(data["name"]),
            value=str(data.get("value", "")),
            type=str(data.get("type", "")),
            description=str(data.get("description", "")),
            display_name=str(data.get("display_name", "")),
            category=str(data.get("category", "")),
        )


@dataclass(frozen=True, slots=True)
class LibraryComponentInterface:
    """组件头文件声明的单个属性、方法或事件接口。"""

    key: str
    display_name: str
    description: str = ""
    type_name: str = ""
    default_value: Any = None
    has_default: bool = False
    parameters: tuple[LibraryComponentParameter, ...] = ()
    return_display_name: str = ""
    return_display_type: str = ""
    group_name: str = ""
    runtime_only: bool = False
    repeat_last_parameter: bool = False


@dataclass(frozen=True, slots=True)
class LibraryComponentParameter:
    """组件事件参数的中文名称、类型和传递方式。"""

    name: str
    type_name: str = "文本型"
    is_by_ref: bool = False
    is_array: bool = False
    remark: str = ""
    key: str = ""
    is_optional: bool = False


@dataclass(frozen=True, slots=True)
class LibraryComponent:
    """从组件类头文件读取的完整设计期与构建接口元数据。"""

    key: str
    display_name: str
    description: str = ""
    class_name: str = ""
    name_prefix: str = ""
    default_text: str = ""
    default_width: int = 120
    default_height: int = 32
    preview_qt_class: str = ""
    preview_placeholder: str = ""
    dui_create_mode: str = "xml"
    dui_control: str = ""
    dui_style: str = ""
    dui_events: tuple[tuple[str, str, str], ...] = ()
    win32_factory: str = ""  # 引用 SDK 工厂 key，如 "button"、"edit"
    properties: tuple[LibraryComponentInterface, ...] = ()
    methods: tuple[LibraryComponentInterface, ...] = ()
    events: tuple[LibraryComponentInterface, ...] = ()
    is_base: bool = False
    base_classes: tuple[str, ...] = ()
    default_event: str = ""

    def interface(self, kind: str, key: str) -> LibraryComponentInterface | None:
        """按类别和稳定 key 查找组件接口。"""
        values = {
            "property": self.properties,
            "method": self.methods,
            "event": self.events,
        }.get(kind, ())
        return next((item for item in values if item.key == key), None)


@dataclass(frozen=True, slots=True)
class LibraryClass:
    """支持库导出的易语言类模块：中文类名、句柄类型与成员方法。"""
    name: str
    handle: str = ""
    methods: tuple[LibraryFunction, ...] = ()
    category: str = ""
    source: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, object]:
        return {"name": self.name, "handle": self.handle,
                "methods": [item.to_dict() for item in self.methods],
                "category": self.category, "source": self.source,
                "description": self.description}

    @classmethod
    def from_dict(cls, data: object) -> LibraryClass:
        if not isinstance(data, dict) or not str(data.get("name", "")).strip():
            raise ValueError("支持库类模块符号必须包含 name")
        methods = data.get("methods", [])
        if not isinstance(methods, list):
            raise TypeError("支持库类模块 methods 必须是数组")
        return cls(
            name=str(data["name"]),
            handle=str(data.get("handle", "")),
            methods=tuple(LibraryFunction.from_dict(item) for item in methods),
            category=str(data.get("category", "")),
            source=str(data.get("source", "")),
            description=str(data.get("description", "")),
        )


@dataclass(slots=True)
class LibrarySymbolSet:
    """一个支持库解析出的全部符号集合。"""
    functions: list[LibraryFunction] = field(default_factory=list)
    classes: list[LibraryClass] = field(default_factory=list)
    types: list[LibraryType] = field(default_factory=list)
    constants: list[LibraryConstant] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)

    def all_names(self) -> list[str]:
        """返回所有函数和类型名称，用于代码补全。"""
        return ([name for item in self.functions for name in (item.name, item.display_name) if name]
                + [name for item in self.types for name in (item.name, item.display_name) if name]
                + [item.name for item in self.classes if item.name]
                + [name for item in self.constants for name in (item.name, item.display_name) if name])

    def to_dict(self) -> dict[str, object]:
        return {"functions": [func.to_dict() for func in self.functions],
                "classes": [item.to_dict() for item in self.classes],
                "types": [typ.to_dict() for typ in self.types],
                "constants": [item.to_dict() for item in self.constants],
                "diagnostics": list(self.diagnostics),
                "categories": list(self.categories)}

    @classmethod
    def from_dict(cls, data: object) -> LibrarySymbolSet:
        """读取离线工具生成的符号索引，支持复杂 C++ 声明无需实时解析。"""
        if not isinstance(data, dict):
            raise TypeError("支持库符号索引根节点必须是对象")

        def array(key: str) -> list[object]:
            value = data.get(key, [])
            if not isinstance(value, list):
                raise TypeError(f"支持库符号索引字段 {key} 必须是数组")
            return value

        diagnostics = array("diagnostics")
        if any(not isinstance(item, str) for item in diagnostics):
            raise ValueError("支持库符号索引 diagnostics 只能包含字符串")
        categories = array("categories")
        if any(not isinstance(item, str) for item in categories):
            raise ValueError("支持库符号索引 categories 只能包含字符串")
        return cls(
            functions=[LibraryFunction.from_dict(item) for item in array("functions")],
            classes=[LibraryClass.from_dict(item) for item in array("classes")],
            types=[LibraryType.from_dict(item) for item in array("types")],
            constants=[LibraryConstant.from_dict(item) for item in array("constants")],
            diagnostics=[str(item) for item in diagnostics],
            categories=[str(item) for item in categories],
        )
