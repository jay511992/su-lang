"""窗体（窗口）事件元数据，与 ``组件属性事件表\\窗口.txt`` 对齐。

窗体事件不自建注册表：直接复用 ``ComponentEventDefinition``，这样属性面板、
事件创建服务与生成器读取同一份定义。key 统一加 ``window_`` 前缀，避免与组件
事件 key 混用。
"""

from __future__ import annotations

from dataclasses import dataclass

from model.component_events import ComponentEventDefinition, EventParameterDefinition


@dataclass(frozen=True, slots=True)
class FormEventDefinition:
    """窗体事件：显示名 + 生成器路由所需的窗口消息。"""

    event: ComponentEventDefinition
    message: str = ""
    detail: str = ""


_FORM_EVENTS: tuple[FormEventDefinition, ...] = (
    FormEventDefinition(ComponentEventDefinition("window_create", "创建完毕"), "WM_CREATE"),
    FormEventDefinition(ComponentEventDefinition("window_close_query", "可否被关闭", return_type="逻辑型"), "WM_CLOSE"),
    FormEventDefinition(ComponentEventDefinition("window_destroy", "将被销毁"), "WM_DESTROY"),
    FormEventDefinition(ComponentEventDefinition("window_move", "位置被改变"), "WM_MOVE"),
    FormEventDefinition(ComponentEventDefinition("window_size", "尺寸被改变"), "WM_SIZE"),
    FormEventDefinition(ComponentEventDefinition("window_activate", "被激活"), "WM_ACTIVATE", "WA_ACTIVE"),
    FormEventDefinition(ComponentEventDefinition("window_deactivate", "被取消激活"), "WM_ACTIVATE", "WA_INACTIVE"),
    FormEventDefinition(ComponentEventDefinition(
        "window_idle", "空闲", (EventParameterDefinition("已空闲时间", "整数型"),),
        return_type="逻辑型",
    )),
    FormEventDefinition(ComponentEventDefinition("window_first_activate", "首次激活"), "WM_ACTIVATE"),
    FormEventDefinition(ComponentEventDefinition(
        "window_tray", "托盘事件", (EventParameterDefinition("操作类型", "整数型"),),
    )),
    FormEventDefinition(ComponentEventDefinition("window_show", "被显示"), "WM_SHOWWINDOW", "TRUE"),
    FormEventDefinition(ComponentEventDefinition("window_hide", "被隐藏"), "WM_SHOWWINDOW", "FALSE"),
    FormEventDefinition(ComponentEventDefinition("window_close_request", "窗口可否被关闭", return_type="逻辑型"), "WM_CLOSE"),
)

FORM_EVENT_DEFINITIONS: tuple[FormEventDefinition, ...] = _FORM_EVENTS
FORM_EVENT_KEYS: frozenset[str] = frozenset(item.event.key for item in _FORM_EVENTS)
FORM_EVENT_BY_KEY: dict[str, FormEventDefinition] = {item.event.key: item for item in _FORM_EVENTS}


def form_event_definition(event_key: str) -> FormEventDefinition | None:
    """按 key 查找窗体事件定义。"""
    return FORM_EVENT_BY_KEY.get(event_key)


def form_event_display_name(event_key: str) -> str:
    """返回窗体事件中文名；未知事件回退原始 key。"""
    item = FORM_EVENT_BY_KEY.get(event_key)
    return item.event.display_name if item is not None else event_key


def form_event_keys() -> tuple[str, ...]:
    """按官方表顺序返回窗体事件 key。"""
    return tuple(item.event.key for item in _FORM_EVENTS)
