from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar
from uuid import uuid4

from model.component_events import (
    ComponentEventDefinition,
    EventParameterDefinition,
    event_definition,
)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


@dataclass(frozen=True, slots=True)
class ComponentPreviewDefinition:
    """组件在 Qt 设计器中的预览描述。"""

    qt_class: str = "QLabel"
    placeholder: str = ""


@dataclass(frozen=True, slots=True)
class ComponentDuiEventDefinition:
    """SuLang 组件事件到 duilib Notify 类型与事件参数生成器的映射。"""

    notify_type: str = "click"
    arguments: str = "sender"


@dataclass(frozen=True, slots=True)
class ComponentDuiDefinition:
    """组件生成 duilib 控件所需的最小适配信息。"""

    class_name: str = "Control"
    header: str = ""
    create_mode: str = "xml"
    style: str = ""
    events: tuple[tuple[str, ComponentDuiEventDefinition], ...] = ()

    def event(self, event_name: str) -> ComponentDuiEventDefinition | None:
        return dict(self.events).get(event_name)


@dataclass(frozen=True, slots=True)
class ComponentInterfaceDefinition:
    """组件属性或方法的稳定 key 与中文显示名称。"""

    key: str
    display_name: str
    description: str = ""
    type_name: str = ""
    parameters: tuple[EventParameterDefinition, ...] = ()
    return_display_name: str = ""
    return_display_type: str = ""
    group_name: str = ""


@dataclass(frozen=True, slots=True)
class ComponentDefinition:
    """描述设计器、校验器和 DUI 生成器共同支持的组件类型。"""

    key: str
    display_name: str
    name_prefix: str
    default_text: str
    default_width: int
    default_height: int
    description: str = ""
    events: tuple[str, ...] = ()
    methods: tuple[str, ...] = ()
    properties: tuple[str, ...] = ()
    preview: ComponentPreviewDefinition | None = None
    dui: ComponentDuiDefinition | None = None
    module_id: str = ""
    property_defaults: tuple[tuple[str, Any], ...] = ()
    property_interfaces: tuple[ComponentInterfaceDefinition, ...] = ()
    method_interfaces: tuple[ComponentInterfaceDefinition, ...] = ()

    def property_interface(self, key: str) -> ComponentInterfaceDefinition | None:
        return next((item for item in self.property_interfaces if item.key == key), None)

    def method_interface(self, key: str) -> ComponentInterfaceDefinition | None:
        return next((item for item in self.method_interfaces if item.key == key), None)

    def property_display_name(self, key: str) -> str:
        interface = self.property_interface(key)
        return interface.display_name if interface is not None and interface.display_name else key

    def method_display_name(self, key: str) -> str:
        interface = self.method_interface(key)
        return interface.display_name if interface is not None and interface.display_name else key


def _builtin_component_definition(
    key: str,
    display_name: str,
    name_prefix: str,
    default_text: str,
    default_width: int,
    default_height: int,
) -> ComponentDefinition:
    """提供工具箱占位信息；属性、方法和事件只能由支持库清单注册。"""
    return ComponentDefinition(
        key=key,
        display_name=display_name,
        description="",
        name_prefix=name_prefix,
        default_text=default_text,
        default_width=default_width,
        default_height=default_height,
    )


COMPONENT_DEFINITIONS: list[ComponentDefinition] = [
    _builtin_component_definition("label", "标签", "标签", "标签", 88, 24),
    _builtin_component_definition("button", "按钮", "按钮", "按钮", 96, 32),
    _builtin_component_definition("edit", "单行编辑框", "编辑框", "", 160, 28),
    _builtin_component_definition("multiline_edit", "多行编辑框", "多行编辑框", "", 220, 96),
    _builtin_component_definition("checkbox", "复选框", "复选框", "复选框", 112, 26),
    _builtin_component_definition("radio", "单选框", "单选框", "单选框", 112, 26),
    _builtin_component_definition("combo", "组合框", "组合框", "", 160, 28),
    _builtin_component_definition("listbox", "列表框", "列表框", "", 180, 104),
    _builtin_component_definition("picture", "图片框", "图片框", "图片", 180, 120),
]
COMPONENT_DEFINITION_BY_KEY = {item.key: item for item in COMPONENT_DEFINITIONS}
_BUILTIN_COMPONENT_DEFINITIONS = tuple(COMPONENT_DEFINITIONS)
BUILTIN_COMPONENT_KEYS = frozenset(item.key for item in _BUILTIN_COMPONENT_DEFINITIONS)
BUNDLED_COMPONENT_MODULE_ID = "sulang-dui-controls"


def component_definitions() -> tuple[ComponentDefinition, ...]:
    """返回当前已注册的组件接口定义。"""
    return tuple(COMPONENT_DEFINITIONS)


def component_definition(kind: str) -> ComponentDefinition | None:
    """按稳定组件 key 查找组件接口定义。"""
    return COMPONENT_DEFINITION_BY_KEY.get(kind)


def component_event_definitions(kind: str) -> tuple[ComponentEventDefinition, ...]:
    """返回组件支持的事件接口，供属性面板和自定义组件扩展使用。"""
    definition = component_definition(kind)
    if definition is None:
        return ()
    return tuple(
        event
        for event_name in definition.events
        if (event := event_definition(event_name)) is not None
    )


def register_component_definition(
    definition: ComponentDefinition,
    *,
    replace: bool = False,
) -> None:
    """注册自定义组件接口；应在创建主窗口前调用以更新工具箱。"""
    key = str(definition.key).strip()
    if not key:
        raise ValueError("组件 key 不能为空")
    if key in COMPONENT_DEFINITION_BY_KEY and not replace:
        raise ValueError(f"组件已存在：{key}")
    COMPONENT_DEFINITION_BY_KEY[key] = definition
    if any(item.key == key for item in COMPONENT_DEFINITIONS):
        index = next(index for index, item in enumerate(COMPONENT_DEFINITIONS) if item.key == key)
        COMPONENT_DEFINITIONS[index] = definition
    else:
        COMPONENT_DEFINITIONS.append(definition)


def reset_component_definitions() -> None:
    """清除上一次支持库扫描的动态组件，恢复内置组件集合。"""
    COMPONENT_DEFINITION_BY_KEY.clear()
    COMPONENT_DEFINITION_BY_KEY.update({item.key: item for item in _BUILTIN_COMPONENT_DEFINITIONS})
    COMPONENT_DEFINITIONS[:] = _BUILTIN_COMPONENT_DEFINITIONS


@contextmanager
def isolated_component_definitions():
    """临时隔离组件注册表的变更，退出时自动恢复到进入时的状态。

    供项目切换与测试使用，避免依赖手动调用 :func:`reset_component_definitions`
    造成状态泄漏。进入时保存快照；退出时无论正常或异常都精确还原。
    """
    snapshot = tuple(COMPONENT_DEFINITIONS)
    saved_by_key = dict(COMPONENT_DEFINITION_BY_KEY)
    try:
        yield
    finally:
        COMPONENT_DEFINITIONS[:] = snapshot
        COMPONENT_DEFINITION_BY_KEY.clear()
        COMPONENT_DEFINITION_BY_KEY.update(saved_by_key)

DEFAULT_FORM_PROPERTIES: dict[str, Any] = {
    "resizable": True,
    "minimize_button": True,
    "maximize_button": True,
    "start_centered": True,
    "menu_items": [],
}

def default_component_properties(kind: str) -> dict[str, Any]:
    """只使用支持库清单声明的默认属性，文本由组件主字段单独保存。"""
    definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
    if definition is None:
        return {}
    return {
        key: deepcopy(value)
        for key, value in definition.property_defaults
        if key != "text"
    }


def component_property_names(
    kind: str,
    definition: ComponentDefinition | None = None,
) -> tuple[str, ...]:
    """返回支持库清单为组件声明的属性，不由 IDE 推断额外接口。"""
    definition = definition or COMPONENT_DEFINITION_BY_KEY.get(kind)
    return tuple(definition.properties) if definition is not None else ()


def resolve_component_image_path(
    value: object,
    project_root: str | Path | None = None,
) -> Path | None:
    """把图片框的 ``image`` 属性解析成可读取的绝对路径。

    项目中保存的是相对项目根的路径（``resources/xxx.png``），设计器预览、
    生成器和运行态都必须换成绝对路径：duilib 的 ``bkimage`` 只在 ``file=''``
    写法下才按给定路径读磁盘，相对路径会先拼资源目录，最终按进程当前目录解析。
    """
    text = str(value or "").strip()
    if not text:
        return None
    path = Path(text)
    if path.is_absolute():
        return path
    if project_root is None:
        return None
    return Path(project_root) / path


def default_form_properties() -> dict[str, Any]:
    """返回窗体运行属性默认值。"""
    return deepcopy(DEFAULT_FORM_PROPERTIES)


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
    locked: bool = False
    events: dict[str, str] = field(default_factory=dict)
    properties: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """统一补齐直接构造、工厂创建和旧项目载入的组件属性。"""
        normalized_properties = default_component_properties(self.kind)
        normalized_properties.update(deepcopy(self.properties))
        # 复选框/单选框/标签在 DUI 下靠自绘或纯文字呈现，旧版默认灰底会把控件糊成一整块色块；
        # 仅当属性仍是历史默认值时才换成白色，用户手动设置过的颜色保持原样。
        if (
            self.kind in {"checkbox", "radio", "label"}
            and str(normalized_properties.get("background_color", "")).upper() == "#F0F0F0"
        ):
            normalized_properties["background_color"] = "#FFFFFF"
        self.properties = normalized_properties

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
            "locked": self.locked,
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
        normalized_properties = default_component_properties(str(data.get("kind", "label")))
        normalized_properties.update(deepcopy(properties))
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
            locked=bool(data.get("locked", False)),
            events=dict(events),
            properties=normalized_properties,
        )


@dataclass(slots=True)
class WindowForm:
    """独立于 Qt/DUI 的窗体文档模型。"""

    MIN_WIDTH: ClassVar[int] = 240
    MIN_HEIGHT: ClassVar[int] = 160

    id: str = field(default_factory=lambda: _new_id("form"))
    name: str = "主窗口"
    title: str = "SuLang 窗口程序"
    width: int = 960
    height: int = 640
    components: list[WindowComponent] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=default_form_properties)
    events: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "width": self.width,
            "height": self.height,
            "components": [item.to_dict() for item in self.components],
            "properties": deepcopy(self.properties),
            "events": dict(self.events),
        }

    @classmethod
    def from_dict(cls, data: Any) -> WindowForm:
        if not isinstance(data, dict):
            raise ValueError("窗体必须是对象")  # noqa: TRY004
        components = data.get("components", [])
        properties = data.get("properties", {})
        events = data.get("events", {})
        if not isinstance(components, list):
            raise ValueError("窗体组件必须是对象列表")  # noqa: TRY004
        if not isinstance(properties, dict):
            raise ValueError("窗体扩展属性必须是对象")  # noqa: TRY004
        if not isinstance(events, dict):
            raise ValueError("窗体事件必须是对象")  # noqa: TRY004
        try:
            width = int(data.get("width", 960))
            height = int(data.get("height", 640))
        except (TypeError, ValueError) as error:
            raise ValueError("窗体尺寸必须是整数") from error
        normalized_properties = default_form_properties()
        normalized_properties.update(deepcopy(properties))
        return cls(
            id=str(data.get("id") or _new_id("form")),
            name=str(data.get("name", "主窗口")),
            title=str(data.get("title", "SuLang 窗口程序")),
            width=width,
            height=height,
            components=[WindowComponent.from_dict(item) for item in components],
            properties=normalized_properties,
            events={
                str(key): str(target)
                for key, target in events.items()
                if isinstance(key, str) and isinstance(target, str) and target
            },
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
            properties=default_component_properties(kind),
        )
