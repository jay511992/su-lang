"""窗体组件事件元数据。

事件参数和显示名称集中在这里，设计器、属性面板、事件创建服务以及代码生成器
都通过同一份定义读取。后续增加自定义组件事件时，只需要注册对应事件定义。
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EventParameterDefinition:
    """自动创建事件子程序时使用的参数定义。"""

    name: str
    type_name: str = "文本型"
    is_by_ref: bool = False
    is_array: bool = False
    remark: str = ""
    key: str = ""
    is_optional: bool = False


@dataclass(frozen=True, slots=True)
class ComponentEventDefinition:
    """单个组件事件的显示信息和参数接口。"""

    key: str
    display_name: str
    parameters: tuple[EventParameterDefinition, ...] = ()
    description: str = ""
    group_name: str = ""
    return_type: str = "无返回值"


# 事件注册表只接收支持库头文件。IDE 不保留任何组件事件接口回退，避免支持库
# 缺失或损坏时仍显示一组实际不存在的事件。
COMPONENT_EVENT_DEFINITIONS: dict[str, ComponentEventDefinition] = {}


_local_events: ContextVar[dict[str, ComponentEventDefinition] | None] = ContextVar("component_events", default=None)


def event_registry() -> dict[str, ComponentEventDefinition]:
    local = _local_events.get()
    return local if local is not None else COMPONENT_EVENT_DEFINITIONS


@contextmanager
def isolated_events(events: dict[str, ComponentEventDefinition]):
    token = _local_events.set(events)
    try:
        yield
    finally:
        _local_events.reset(token)


def replace_events(events: dict[str, ComponentEventDefinition]) -> None:
    target = event_registry()
    target.clear()
    target.update(events)


def register_event_definition(
    definition: ComponentEventDefinition,
    *,
    replace: bool = False,
) -> None:
    """注册自定义组件事件，供插件在创建设计器前扩展事件接口。"""
    key = str(definition.key).strip()
    if not key:
        raise ValueError("组件事件 key 不能为空")
    if key in event_registry() and not replace:
        raise ValueError(f"组件事件已存在：{key}")
    event_registry()[key] = definition


def reset_event_definitions() -> None:
    """清除上一次支持库扫描注册的全部事件接口。"""
    event_registry().clear()


def event_definition(event_name: str) -> ComponentEventDefinition | None:
    """按稳定事件 key 查找定义，未知事件保留可扩展兼容性。"""
    return event_registry().get(event_name)


def event_display_name(event_name: str) -> str:
    """返回事件中文名称；自定义事件未注册时显示原始 key。"""
    definition = event_definition(event_name)
    return definition.display_name if definition is not None else event_name


def event_parameters(event_name: str) -> tuple[EventParameterDefinition, ...]:
    """返回事件参数定义；未知事件默认不创建参数。"""
    definition = event_definition(event_name)
    return definition.parameters if definition is not None else ()


# duilib 的 CPaintManagerUI::Notify 只发送 click/textchanged/itemselect；鼠标按下、
# 放开、双击、右键、移动、焦点与键盘输入都由 SDK 的 ComponentControl::DoEvent 转发
# （duilib 的 CControlUI 只更新焦点状态，从不发 setfocus/killfocus 通知）。生成器据此
# 选择 Notify 或控件事件通道。
UIEVENT_SOURCE_TYPES: frozenset[str] = frozenset({
    "buttondown",
    "buttonup",
    "dblclick",
    "rbuttondown",
    "contextmenu",
    "mousemove",
    "setfocus",
    "killfocus",
    "keydown",
    "keyup",
})


def is_uievent_source(notify_type: str) -> bool:
    """事件是否由控件 TEventUI 转发，而非 CPaintManagerUI 通知。"""
    return notify_type in UIEVENT_SOURCE_TYPES
