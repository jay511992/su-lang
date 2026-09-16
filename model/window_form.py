from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, ClassVar
from uuid import uuid4


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


@dataclass(frozen=True, slots=True)
class ComponentDefinition:
    """描述设计器、校验器和 MFC 生成器共同支持的组件类型。"""

    key: str
    display_name: str
    name_prefix: str
    default_text: str
    default_width: int
    default_height: int
    events: tuple[str, ...] = ()


COMPONENT_DEFINITIONS: tuple[ComponentDefinition, ...] = (
    ComponentDefinition("label", "标签", "标签", "标签", 88, 24),
    ComponentDefinition("button", "按钮", "按钮", "按钮", 96, 32, ("click",)),
    ComponentDefinition("edit", "单行编辑框", "编辑框", "", 160, 28, ("text_changed",)),
    ComponentDefinition("multiline_edit", "多行编辑框", "多行编辑框", "", 220, 96, ("text_changed",)),
    ComponentDefinition("checkbox", "复选框", "复选框", "复选框", 112, 26, ("click",)),
    ComponentDefinition("radio", "单选框", "单选框", "单选框", 112, 26, ("click",)),
    ComponentDefinition("combo", "组合框", "组合框", "", 160, 28, ("selection_changed",)),
    ComponentDefinition("listbox", "列表框", "列表框", "", 180, 104, ("selection_changed",)),
    ComponentDefinition("picture", "图片框", "图片框", "图片", 180, 120),
)
COMPONENT_DEFINITION_BY_KEY = {item.key: item for item in COMPONENT_DEFINITIONS}


@dataclass(slots=True)
class WindowComponent:
    """窗体中的一个可视组件；坐标均为窗体客户区逻辑像素。"""

    id: str = field(default_factory=lambda: _new_id("component"))
    kind: str = "label"
    name: str = "标签1"
    text: str = "标签"
    x: int = 16
    y: int = 16
    width: int = 88
    height: int = 24
    parent_id: str = ""
    z_order: int = 0
    events: dict[str, str] = field(default_factory=dict)
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "text": self.text,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "parent_id": self.parent_id,
            "z_order": self.z_order,
            "events": dict(self.events),
            "properties": deepcopy(self.properties),
        }

    @classmethod
    def from_dict(cls, data: Any) -> WindowComponent:
        if not isinstance(data, dict):
            raise ValueError("窗体组件必须是对象")  # noqa: TRY004
        events = data.get("events", {})
        properties = data.get("properties", {})
        if not isinstance(events, dict) or any(
            not isinstance(name, str) or not isinstance(target, str)
            for name, target in events.items()
        ):
            raise ValueError("组件事件必须是事件名到子程序 ID 的映射")
        if not isinstance(properties, dict):
            raise ValueError("组件扩展属性必须是对象")  # noqa: TRY004
        try:
            geometry = {
                name: int(data.get(name, default))
                for name, default in (("x", 16), ("y", 16), ("width", 88), ("height", 24), ("z_order", 0))
            }
        except (TypeError, ValueError) as error:
            raise ValueError("组件坐标和尺寸必须是整数") from error
        return cls(
            id=str(data.get("id") or _new_id("component")),
            kind=str(data.get("kind", "label")),
            name=str(data.get("name", "标签1")),
            text=str(data.get("text", "")),
            x=geometry["x"],
            y=geometry["y"],
            width=geometry["width"],
            height=geometry["height"],
            parent_id=str(data.get("parent_id", "")),
            z_order=geometry["z_order"],
            events=dict(events),
            properties=deepcopy(properties),
        )


@dataclass(slots=True)
class WindowForm:
    """独立于 Qt/MFC 的窗体文档模型。"""

    MIN_WIDTH: ClassVar[int] = 240
    MIN_HEIGHT: ClassVar[int] = 160

    id: str = field(default_factory=lambda: _new_id("form"))
    name: str = "主窗口"
    title: str = "SuLang 窗口程序"
    width: int = 960
    height: int = 640
    components: list[WindowComponent] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "width": self.width,
            "height": self.height,
            "components": [item.to_dict() for item in self.components],
            "properties": deepcopy(self.properties),
        }

    @classmethod
    def from_dict(cls, data: Any) -> WindowForm:
        if not isinstance(data, dict):
            raise ValueError("窗体必须是对象")  # noqa: TRY004
        components = data.get("components", [])
        properties = data.get("properties", {})
        if not isinstance(components, list):
            raise ValueError("窗体组件必须是对象列表")  # noqa: TRY004
        if not isinstance(properties, dict):
            raise ValueError("窗体扩展属性必须是对象")  # noqa: TRY004
        try:
            width = int(data.get("width", 960))
            height = int(data.get("height", 640))
        except (TypeError, ValueError) as error:
            raise ValueError("窗体尺寸必须是整数") from error
        return cls(
            id=str(data.get("id") or _new_id("form")),
            name=str(data.get("name", "主窗口")),
            title=str(data.get("title", "SuLang 窗口程序")),
            width=width,
            height=height,
            components=[WindowComponent.from_dict(item) for item in components],
            properties=deepcopy(properties),
        )

    def find_component(self, component_id: str) -> WindowComponent | None:
        return next((item for item in self.components if item.id == component_id), None)

    def next_component_name(self, kind: str) -> str:
        definition = COMPONENT_DEFINITION_BY_KEY[kind]
        names = {item.name.casefold() for item in self.components}
        index = 1
        while f"{definition.name_prefix}{index}".casefold() in names:
            index += 1
        return f"{definition.name_prefix}{index}"

    def create_component(self, kind: str, x: int, y: int) -> WindowComponent:
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            raise ValueError(f"不支持的窗体组件类型：{kind}")
        return WindowComponent(
            kind=kind,
            name=self.next_component_name(kind),
            text=definition.default_text,
            x=max(0, int(x)),
            y=max(0, int(y)),
            width=definition.default_width,
            height=definition.default_height,
            z_order=max((item.z_order for item in self.components), default=-1) + 1,
        )
