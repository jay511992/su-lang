from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from threading import RLock
from typing import Any, ClassVar
from uuid import uuid4

from model.component_events import (
    ComponentEventDefinition,
    EventParameterDefinition,
    event_definition,
    event_registry,
    isolated_events,
    replace_events,
)
from model.component_font import FONT_MEMBERS, FONT_TYPE_NAME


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
class ComponentWin32Definition:
    """组件生成原生 Win32 控件所需的最小适配信息。"""

    factory_key: str = ""  # 引用 SDK 已注册的工厂 key，如 "button"、"edit"
    header: str = ""

    def is_valid(self) -> bool:
        """返回是否声明了可用的 Win32 工厂 key。"""
        return bool(self.factory_key)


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
    runtime_only: bool = False
    repeat_last_parameter: bool = False


@dataclass(frozen=True, slots=True)
class ComponentDefinition:
    """描述设计器、校验器和 DUI/Win32 生成器共同支持的组件类型。"""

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
    win32: ComponentWin32Definition | None = None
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
    _builtin_component_definition("edit", "编辑框", "编辑框", "", 160, 28),
    _builtin_component_definition("checkbox", "复选框", "复选框", "复选框", 112, 26),
    _builtin_component_definition("radio", "单选框", "单选框", "单选框", 112, 26),
    _builtin_component_definition("combo", "组合框", "组合框", "", 160, 28),
    _builtin_component_definition("listbox", "列表框", "列表框", "", 180, 104),
    _builtin_component_definition("picture", "图片框", "图片框", "图片", 180, 120),
    _builtin_component_definition("progress", "进度条", "进度条", "", 176, 22),
    _builtin_component_definition("slider", "滑块条", "滑块条", "", 168, 28),
    _builtin_component_definition("hscrollbar", "横向滚动条", "横向滚动条", "", 168, 20),
    _builtin_component_definition("vscrollbar", "纵向滚动条", "纵向滚动条", "", 20, 144),
    _builtin_component_definition("groupbox", "分组框", "分组框", "分组框", 200, 124),
    _builtin_component_definition("image_button", "图形按钮", "图形按钮", "图形按钮", 112, 34),
    _builtin_component_definition("shape", "外形框", "外形框", "", 140, 92),
    _builtin_component_definition("animation", "影像框", "影像框", "", 160, 112),
    _builtin_component_definition("file_box", "文件框", "文件框", "", 200, 116),
    _builtin_component_definition("date_picker", "日期框", "日期框", "", 152, 28),
    _builtin_component_definition("calendar", "月历", "月历", "", 270, 180),
    _builtin_component_definition("canvas", "画板", "画板", "", 220, 140),
    _builtin_component_definition("directory_box", "目录框", "目录框", "", 200, 116),
    _builtin_component_definition("grid", "表格", "表格", "", 280, 146),
    _builtin_component_definition("spin", "调节器", "调节器", "", 88, 28),
    _builtin_component_definition("hyperlink", "超级链接框", "超级链接框", "超级链接", 152, 24),
    _builtin_component_definition("checked_list", "选择列表框", "选择列表框", "", 180, 112),
    _builtin_component_definition("tabs", "选择夹", "选择夹", "", 256, 156),
    _builtin_component_definition("color_picker", "颜色选择器", "颜色选择器", "选择颜色", 116, 28),
    _builtin_component_definition("drive_box", "驱动器选择框", "驱动器选择框", "", 148, 28),
    _builtin_component_definition("timer", "时钟", "时钟", "", 80, 26),
    _builtin_component_definition("common_dialog", "通用对话框", "通用对话框", "", 94, 26),
]
COMPONENT_DEFINITION_BY_KEY = {item.key: item for item in COMPONENT_DEFINITIONS}
_BUILTIN_COMPONENT_DEFINITIONS = tuple(COMPONENT_DEFINITIONS)
BUILTIN_COMPONENT_KEYS = frozenset(item.key for item in _BUILTIN_COMPONENT_DEFINITIONS)
BUNDLED_COMPONENT_MODULE_ID = "sulang-dui-controls"

# 与 DUI SDK 的范围属性共用，供属性编辑、预览及易工程导入识别。
TAB_HEADER_HEIGHT = 28
CONTAINER_COMPONENT_KINDS = frozenset({"groupbox", "shape", "tabs"})
NONVISUAL_COMPONENT_KINDS = frozenset({"timer", "common_dialog"})
# 文本编辑、选择列表和数值控件继续使用方向键操作内容。
COMPONENT_ARROW_FOCUS_KINDS = frozenset({"button", "checkbox", "canvas"})

RANGE_COMPONENT_KINDS = frozenset({"progress", "slider", "hscrollbar", "vscrollbar"})
RANGE_INTEGER_PROPERTIES = frozenset({"minimum", "maximum", "value"})

COMPONENT_GEOMETRY_PROPERTIES = ("left", "top", "width", "height")


def component_tab_order(value: Any) -> int:
    try:
        return max(0, min(2147483647, int(value)))
    except (TypeError, ValueError, OverflowError):
        return 0


# 参考颜色值按 Windows COLORREF 读写，设计器可保留已有十六进制配置。
COMPONENT_COLORREF_PROPERTIES = {
    "canvas": frozenset(['background_color', 'line_color']),
    "common_dialog": frozenset({"font_color"}),
    "checkbox": frozenset({"background_color", "text_color"}),
    "combo": frozenset({"background_color", "text_color"}),
    "edit": frozenset({"background_color", "text_color"}),
    "groupbox": frozenset({"background_color", "text_color"}),
    "grid": frozenset({"background_color", "line_color"}),
    "label": frozenset({"background_color", "text_color"}),
    "listbox": frozenset({"background_color", "text_color"}),
    "picture": frozenset(['background_color']),
    "radio": frozenset({"background_color", "text_color"}),
    "shape": frozenset({"background_color", "line_color", "fill_color"}),
}
def normalize_range_component_properties(kind: str, properties: dict[str, Any]) -> None:
    """统一范围控件的设计值、序列化数据及 C++ 整数参数。"""
    if kind not in RANGE_COMPONENT_KINDS:
        return

    def integer(key: str, default: int) -> int:
        try:
            value = int(properties.get(key, default))
        except (TypeError, ValueError, OverflowError):
            value = default
        return max(-2147483648, min(2147483647, value))

    minimum = integer("minimum", 0)
    maximum = max(minimum, integer("maximum", 100))
    properties.update(minimum=minimum, maximum=maximum, value=max(minimum, min(maximum, integer("value", 0))))
    if kind in {"progress", "slider"}:
        properties["orientation"] = 1 if integer("orientation", 0) == 1 else 0
        properties["border_style"] = max(0, min(5, integer("border_style", 5 if kind == "progress" else 0)))
    if kind == "progress":
        properties["draw_mode"] = 0 if integer("draw_mode", 1) == 0 else 1
    else:
        properties["line_step"] = max(1, integer("line_step", 1))
    if kind in {"slider", "hscrollbar", "vscrollbar"}:
        properties["page_step"] = max(1, integer("page_step", 10))
    if kind == "slider":
        start = max(minimum, min(maximum, integer("selection_start", 0)))
        properties.update(
            tick_style=max(0, min(3, integer("tick_style", 0))),
            tick_frequency=max(1, integer("tick_frequency", 1)),
            selection_start=start,
            selection_length=max(0, min(maximum - start, integer("selection_length", 0))),
        )
    if kind in {"hscrollbar", "vscrollbar"}:
        track_drag = properties.get("track_drag", True)
        properties["track_drag"] = track_drag.strip().casefold() in {"1", "true", "真", "是"} if isinstance(track_drag, str) else bool(track_drag)


def component_alignment(value: object) -> str:
    """兼容已保存的文本对齐值和参考整数值。"""
    return {"0": "left", "1": "center", "2": "right"}.get(str(value), str(value or "left"))


def component_color_text(value: object) -> str:
    """把参考 COLORREF 或历史设计值转换为预览颜色。"""
    if isinstance(value, int):
        if value == -16777216:
            return "transparent"
        return f"#{value & 255:02x}{value >> 8 & 255:02x}{value >> 16 & 255:02x}"
    return str(value or "")


def resolve_component_directory(value: object, project_root: str | Path | None) -> str:
    """让预览和生成后的目录控件使用相同的相对路径基准。"""
    text = str(value or "").strip()
    if not text or project_root is None:
        return text
    path = Path(text)
    return text if path.is_absolute() else str(Path(project_root).absolute() / path)


def component_preview_properties(kind: str, source: dict[str, Any]) -> dict[str, Any]:
    """统一设计预览和生成器的内置控件初始值。"""
    props = default_component_properties(kind)
    props.update(source)
    normalize_range_component_properties(kind, props)

    if kind in NONVISUAL_COMPONENT_KINDS:
        props.pop("visible", None)

    def integer(key: str, default: int) -> int:
        try:
            return max(-2147483648, min(2147483647, int(props.get(key, default))))
        except (ValueError, TypeError, OverflowError):
            return default

    definition = component_definition(kind)
    if definition is not None and "tab_order" in definition.properties:
        props["tab_order"] = component_tab_order(props.get("tab_order"))
    font_interface = definition.property_interface("font") if definition is not None else None
    if font_interface is not None and font_interface.type_name == FONT_TYPE_NAME:
        props["font_family"] = str(props.get("font_family") or "Microsoft YaHei UI")
        props["font_size"] = max(1, min(1638, integer("font_size", 9)))
        props["font_angle"] = integer("font_angle", 0)
        for _, key, field_type in FONT_MEMBERS.values():
            if field_type == "逻辑型":
                props[key] = bool(props.get(key, False))
    if kind in {"label", "button", "checkbox", "radio"}:
        props["vertical_alignment"] = max(0, min(2, integer("vertical_alignment", 1)))

    if kind in {"combo", "listbox", "checked_list", "tabs"}:
        items = props.get("items", [])
        props["items"] = [str(item) if item is not None else "" for item in items] if isinstance(items, (list, tuple)) else []
        index = integer("current_index", -1)
        count = len(props["items"])
        if kind == "combo" and index >= 0:
            index = min(index, count - 1)
        elif kind == "tabs" and count:
            index = max(0, min(index, count - 1))
        props["current_index"] = index if 0 <= index < count else -1
        if kind in {"combo", "listbox"}:
            props["row_spacing"] = max(0, min(32767, integer("row_spacing", 0)))
        if kind == "listbox" and props.get("multi_select"):
            props["current_index"] = -1
    elif kind == "edit":
        props["allow_multiline"] = bool(props.get("allow_multiline", False))
        props["max_length"] = max(0, integer("max_length", 0))
        legacy_mode = 1 if props.get("read_only") else 2 if props.get("password") else 0
        props["input_mode"] = max(0, min(11, integer("input_mode", legacy_mode)))
        props["read_only"] = props["input_mode"] == 1
        props["password"] = props["input_mode"] == 2
        props["border_style"] = max(0, min(5, integer("border_style", 5)))
        props["scrollbars"] = max(0, min(3, integer("scrollbars", 0)))
        props["convert_mode"] = max(0, min(2, integer("convert_mode", 0)))
        for key in ("selection_start", "selection_length"):
            if key in props:
                props[key] = max(-1, integer(key, 0))
        mask = str(props.get("password_char") or "*")[0]
        props["password_char"] = mask if 0 < ord(mask) <= 0xFFFF and not 0xD800 <= ord(mask) <= 0xDFFF else "*"
        props["spin_mode"] = max(0, min(2, integer("spin_mode", 0)))
        spin_minimum = max(-32767, min(32767, integer("spin_minimum", -32767)))
        props["spin_minimum"] = spin_minimum
        props["spin_maximum"] = max(spin_minimum, min(32767, integer("spin_maximum", 32767)))
    elif kind == "spin":
        minimum = integer("minimum", 0)
        maximum = max(minimum, integer("maximum", 100))
        props.update(minimum=minimum, maximum=maximum, value=max(minimum, min(maximum, integer("value", 0))))
    elif kind in {"date_picker", "calendar"}:
        def parse(key: str) -> date | None:
            value = props.get(key)
            if not isinstance(value, str) or len(value) != 10:
                return None
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                return None
            return parsed if parsed.year >= 1601 else None

        minimum_date = parse("minimum_date")
        maximum_date = parse("maximum_date")
        if minimum_date and maximum_date:
            maximum_date = max(minimum_date, maximum_date)
        selected = parse("date")
        if selected is not None:
            selected = max(minimum_date or date(1601, 1, 1), min(maximum_date or date.max, selected))
        props.update(
            minimum_date=minimum_date.isoformat() if minimum_date else "",
            maximum_date=maximum_date.isoformat() if maximum_date else "",
            date=selected.isoformat() if selected else "",
        )
        if kind == "calendar":
            today = parse("today")
            props["today"] = today.isoformat() if today else ""
            props["first_day_of_week"] = max(0, min(6, integer("first_day_of_week", 0)))
            props["month_step"] = max(1, min(65535, integer("month_step", 1)))
    elif kind == "shape":
        props["shape"] = max(0, min(7, integer("shape", 0)))
        props["line_effect"] = max(0, min(2, integer("line_effect", 0)))
        props["line_style"] = max(0, min(5, integer("line_style", 1)))
    elif kind == "color_picker" and props.get("color") == -16777216 and not props.get("allow_transparent"):
        props["color"] = default_component_properties(kind).get("color", 16750899)
    return props


_registry_lock = RLock()
_local_components: ContextVar[dict[str, ComponentDefinition] | None] = ContextVar("components", default=None)


def _components() -> dict[str, ComponentDefinition]:
    local = _local_components.get()
    return local if local is not None else COMPONENT_DEFINITION_BY_KEY


def component_definitions() -> tuple[ComponentDefinition, ...]:
    """返回当前已注册的组件接口定义。"""
    return tuple(_components().values())


def component_definition(kind: str) -> ComponentDefinition | None:
    """按稳定组件 key 查找组件接口定义。"""
    return _components().get(kind)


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
    definitions = _components()
    if key in definitions and not replace:
        raise ValueError(f"组件已存在：{key}")
    definitions[key] = definition
    if definitions is COMPONENT_DEFINITION_BY_KEY:
        COMPONENT_DEFINITIONS[:] = definitions.values()


def _replace_components(items: dict[str, ComponentDefinition]) -> None:
    definitions = _components()
    definitions.clear()
    definitions.update(items)
    if definitions is COMPONENT_DEFINITION_BY_KEY:
        COMPONENT_DEFINITIONS[:] = definitions.values()


def reset_component_definitions(*, include_builtin: bool = True) -> None:
    """清除上一次支持库扫描的动态组件，恢复内置组件集合。"""
    _replace_components({item.key: item for item in _BUILTIN_COMPONENT_DEFINITIONS} if include_builtin else {})


@contextmanager
def isolated_component_definitions(*, publish: bool = False):
    """构建使用独立注册表，只有完整扫描成功后才向上层发布。"""
    with _registry_lock:
        components = _components().copy()
        events = event_registry().copy()
    with isolated_events(events):
        token = _local_components.set(components)
        try:
            yield
        finally:
            _local_components.reset(token)
    if publish:
        with _registry_lock:
            _replace_components(components)
            replace_events(events)


DEFAULT_FORM_PROPERTIES: dict[str, Any] = {
    "resizable": True,
    "minimize_button": True,
    "maximize_button": True,
    "start_centered": True,
    "menu_items": [],
}

def default_component_properties(kind: str) -> dict[str, Any]:
    """只使用支持库清单声明的默认属性，文本由组件主字段单独保存。"""
    definition = _components().get(kind)
    if definition is None:
        return {}
    return {
        key: deepcopy(value)
        for key, value in definition.property_defaults
        if key != "text" and not (definition.win32 and key in COMPONENT_GEOMETRY_PROPERTIES)
    }


def component_property_names(
    kind: str,
    definition: ComponentDefinition | None = None,
) -> tuple[str, ...]:
    """返回支持库清单为组件声明的属性，不由 IDE 推断额外接口。"""
    definition = definition or _components().get(kind)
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

    MIN_DESIGN_SIZE: ClassVar[int] = 16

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
    library_id: str = ""

    def __post_init__(self) -> None:
        """统一补齐组件声明中的默认属性。"""
        definition = component_definition(self.kind)
        if self.library_id and (not definition or definition.module_id != self.library_id):
            return
        normalized_properties = default_component_properties(self.kind)
        normalized_properties.update(deepcopy(self.properties))
        normalize_range_component_properties(self.kind, normalized_properties)
        self.properties = normalized_properties

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "library_id": self.library_id,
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
        kind = str(data.get("kind", "label"))
        if kind == "multiline_edit":
            raise ValueError("多行编辑框已合并，请使用编辑框的「是否允许多行」属性")
        return cls(
            id=str(data.get("id") or _new_id("component")),
            kind=kind,
            library_id=str(data.get("library_id", "")),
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
            properties=properties,
        )


@dataclass(slots=True)
class WindowForm:
    """独立于 Qt/DUI 的窗体文档模型。"""

    DEFAULT_WIDTH: ClassVar[int] = 960
    DEFAULT_HEIGHT: ClassVar[int] = 640
    MAX_DIMENSION: ClassVar[int] = 10000
    MIN_WIDTH: ClassVar[int] = 240
    MIN_HEIGHT: ClassVar[int] = 160
    DEFAULT_NAME: ClassVar[str] = "_启动窗口"

    id: str = field(default_factory=lambda: _new_id("form"))
    name: str = DEFAULT_NAME
    title: str = "SuLang 窗口程序"
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    components: list[WindowComponent] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=default_form_properties)
    events: dict[str, str] = field(default_factory=dict)
    assembly_id: str = ""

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
            "assembly_id": self.assembly_id,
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
            width = int(data.get("width", cls.DEFAULT_WIDTH))
            height = int(data.get("height", cls.DEFAULT_HEIGHT))
        except (TypeError, ValueError) as error:
            raise ValueError("窗体尺寸必须是整数") from error
        normalized_properties = default_form_properties()
        normalized_properties.update(deepcopy(properties))
        return cls(
            id=str(data.get("id") or _new_id("form")),
            name=str(data.get("name", cls.DEFAULT_NAME)),
            title=str(data.get("title", "SuLang 窗口程序")),
            width=width,
            height=height,
            components=[WindowComponent.from_dict(item) for item in components],
            properties=normalized_properties,
            assembly_id=str(data.get("assembly_id") or ""),
            events={
                str(key): str(target)
                for key, target in events.items()
                if isinstance(key, str) and isinstance(target, str) and target
            },
        )

    def find_component(self, component_id: str) -> WindowComponent | None:
        return next((item for item in self.components if item.id == component_id), None)

    def next_component_name(self, kind: str) -> str:
        definition = _components()[kind]
        names = {item.name.casefold() for item in self.components}
        index = 1
        while f"{definition.name_prefix}{index}".casefold() in names:
            index += 1
        return f"{definition.name_prefix}{index}"

    def create_component(self, kind: str, x: int, y: int) -> WindowComponent:
        definition = _components().get(kind)
        if definition is None:
            raise ValueError(f"不支持的窗体组件类型：{kind}")
        return WindowComponent(
            kind=kind,
            library_id=definition.module_id,
            name=self.next_component_name(kind),
            text=definition.default_text,
            x=max(0, int(x)),
            y=max(0, int(y)),
            width=definition.default_width,
            height=definition.default_height,
            z_order=max((item.z_order for item in self.components), default=-1) + 1,
            properties=default_component_properties(kind),
        )
