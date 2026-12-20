"""从支持库头文件构建 DUI 组件定义。

组件元数据声明在类前，属性、方法和事件元数据紧贴各自的接口声明宏。
加载阶段只解析文本，不执行支持库源码或二进制代码。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from model.component_events import (
    ComponentEventDefinition,
    EventParameterDefinition,
    register_event_definition,
)
from model.window_form import (
    BUNDLED_COMPONENT_MODULE_ID,
    ComponentDefinition,
    ComponentDuiDefinition,
    ComponentDuiEventDefinition,
    ComponentInterfaceDefinition,
    ComponentPreviewDefinition,
    ComponentWin32Definition,
)
from modules.header_parser import HeaderParser
from modules.manifest import ModuleManifest
from modules.symbols import LibraryComponent


@dataclass(frozen=True, slots=True)
class ComponentHeaderResult:
    """一次组件头文件扫描的定义、事件和诊断。"""

    definitions: tuple[ComponentDefinition, ...] = ()
    events: tuple[ComponentEventDefinition, ...] = ()
    diagnostics: tuple[str, ...] = ()


def _header_include_name(manifest: ModuleManifest, header: Path) -> str:
    """按 include_dirs 推导生成代码使用的头文件名称。"""
    for include_dir in manifest.resolved_include_dirs():
        try:
            return header.relative_to(include_dir).as_posix()
        except ValueError:
            continue
    if manifest.root is not None:
        try:
            return header.relative_to(manifest.root).as_posix()
        except ValueError:
            pass
    return header.name


def _validate_component(
    component: LibraryComponent,
    source: Path,
    manifest: ModuleManifest | None = None,
) -> None:
    """校验头文件元数据，尽早报告不可生成的组件定义。

    按 manifest 类型分支校验：
      - Win32 组件：必须有 @win32_factory，不强制 @dui_create/@dui_control
      - DUI 组件：必须有 @dui_create/@dui_control，@win32_factory 禁止
    manifest 为 None 时按 DUI 规则校验（向后兼容）。
    """
    is_win32 = manifest is not None and manifest.is_win32_component

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", component.key):
        raise ValueError(f"组件 key 无效：{component.key}")
    if not component.display_name:
        raise ValueError(f"组件 {component.key} 缺少 @name 中文名称")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_:]*", component.class_name):
        raise ValueError(f"组件 {component.key} 的 C++ 类名无效：{component.class_name}")
    if not 1 <= component.default_width <= 4096 or not 1 <= component.default_height <= 4096:
        raise ValueError(f"组件 {component.key} 的 @default_size 必须在 1 到 4096 之间")

    if is_win32:
        # Win32 组件：必须声明工厂 key；dui_create/dui_control 可选
        if not component.win32_factory:
            raise ValueError(f"Win32 组件 {component.key} 缺少 @win32_factory")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", component.win32_factory):
            raise ValueError(f"Win32 组件 {component.key} 的 @win32_factory 必须是小写字母开头的标识符")
    else:
        # DUI 组件：强校验 dui_create / dui_control
        if component.dui_create_mode not in {"xml", "code"}:
            raise ValueError(f"组件 {component.key} 的 @dui_create 只支持 xml 或 code")
        if component.dui_create_mode == "xml" and not component.dui_control:
            raise ValueError(f"组件 {component.key} 的 @dui_control 必须声明 duilib 控件标签")
        if component.dui_control and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", component.dui_control):
            raise ValueError(f"组件 {component.key} 的 @dui_control 不是有效的 duilib 控件标签")
        if not re.fullmatch(r"[A-Za-z0-9_=\"#%,.()|\- ]*", component.dui_style):
            raise ValueError(f"组件 {component.key} 的 @dui_style 包含不安全字符")
        if component.win32_factory:
            raise ValueError(f"DUI 组件 {component.key} 不应声明 @win32_factory")
    for kind, interfaces in (
        ("属性", component.properties),
        ("方法", component.methods),
        ("事件", component.events),
    ):
        seen: set[str] = set()
        for interface in interfaces:
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", interface.key):
                raise ValueError(f"组件 {component.key} 的{kind} key 无效：{interface.key}")
            if not interface.display_name:
                raise ValueError(f"组件 {component.key} 的{kind} {interface.key} 缺少中文名称")
            if interface.key in seen:
                raise ValueError(f"组件 {component.key} 的{kind} key 重复：{interface.key}")
            seen.add(interface.key)
    declared_events = {item.key for item in component.events}
    if component.default_event and component.default_event not in declared_events:
        raise ValueError(f"组件 {component.key} 的默认事件未声明：{component.default_event}")
    routed_events: set[str] = set()
    for event_key, notify_type, arguments in component.dui_events:
        if event_key not in declared_events:
            raise ValueError(f"组件 {component.key} 的 @dui_event 引用了未声明事件：{event_key}")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", notify_type):
            raise ValueError(f"组件 {component.key} 的 duilib Notify 类型无效：{notify_type}")
        if arguments not in {"sender", "text", "selection", "none", "integer", "rectangle"}:
            raise ValueError(f"组件 {component.key} 的事件参数生成器无效：{arguments}")
        if event_key in routed_events:
            raise ValueError(f"组件 {component.key} 的事件路由重复：{event_key}")
        routed_events.add(event_key)
    del source


def _build_definition(
    component: LibraryComponent,
    manifest: ModuleManifest,
    header: Path,
) -> tuple[ComponentDefinition, tuple[ComponentEventDefinition, ...]]:
    """把头文件解析模型转换成设计器和生成器共享模型。"""
    _validate_component(component, header, manifest)
    property_interfaces = tuple(
        ComponentInterfaceDefinition(
            key=item.key,
            display_name=item.display_name,
            description=item.description,
            type_name=item.type_name,
            group_name=item.group_name,
            runtime_only=item.runtime_only,
        )
        for item in component.properties
    )
    property_defaults = {item.key: item.default_value for item in component.properties if item.has_default}
    if manifest.id == BUNDLED_COMPONENT_MODULE_ID:
        # 工程仍用 enabled 保存「禁止」的反向值，兼容旧工程与生成器。
        property_defaults.setdefault("enabled", True)
    method_interfaces = tuple(
        ComponentInterfaceDefinition(
            key=item.key,
            display_name=item.display_name,
            description=item.description,
            parameters=tuple(
                EventParameterDefinition(
                    parameter.name,
                    parameter.type_name,
                    parameter.is_by_ref,
                    parameter.is_array,
                    parameter.remark,
                    parameter.key,
                    parameter.is_optional,
                )
                for parameter in item.parameters
            ),
            return_display_name=item.return_display_name,
            return_display_type=item.return_display_type,
            group_name=item.group_name,
            repeat_last_parameter=item.repeat_last_parameter,
        )
        for item in component.methods
    )
    event_definitions = tuple(
        ComponentEventDefinition(
            item.key,
            item.display_name,
            tuple(
                EventParameterDefinition(
                    parameter.name,
                    parameter.type_name,
                    parameter.is_by_ref,
                    parameter.is_array,
                    parameter.remark,
                    parameter.key,
                    parameter.is_optional,
                )
                for parameter in item.parameters
            ),
            item.description,
            item.group_name,
            item.return_display_type or "无返回值",
        )
        for item in component.events
    )
    preview = (
        ComponentPreviewDefinition(
            component.preview_qt_class,
            component.preview_placeholder or component.display_name,
        )
        if component.preview_qt_class
        else None
    )
    # 按 manifest 类型分支：Win32 组件不生成假的 DUI 定义，避免 merge 时假定义覆盖已有后端。
    is_win32_lib = manifest.is_win32_component
    dui = (
        None if is_win32_lib else ComponentDuiDefinition(
            class_name=component.dui_control or component.class_name,
            header=_header_include_name(manifest, header),
            create_mode=component.dui_create_mode,
            style=component.dui_style,
            events=tuple(
                (event_key, ComponentDuiEventDefinition(notify_type, arguments))
                for event_key, notify_type, arguments in component.dui_events
            ),
        )
    )
    win32 = (
        ComponentWin32Definition(
            factory_key=component.win32_factory,
            header=_header_include_name(manifest, header),
        )
        if component.win32_factory
        else None
    )
    definition = ComponentDefinition(
        key=component.key,
        display_name=component.display_name,
        description=component.description,
        name_prefix=component.name_prefix or component.display_name,
        default_text=component.default_text,
        default_width=component.default_width,
        default_height=component.default_height,
        events=tuple(item.key for item in component.events),
        methods=tuple(item.key for item in component.methods),
        properties=tuple(item.key for item in property_interfaces),
        preview=preview,
        dui=dui,
        win32=win32,
        module_id=manifest.id,
        property_defaults=tuple(property_defaults.items()),
        property_interfaces=property_interfaces,
        method_interfaces=method_interfaces,
    )
    return definition, event_definitions


def _inherit_component_interfaces(
    component: LibraryComponent,
    bases: dict[str, LibraryComponent],
    *,
    require_declared_bases: bool,
) -> LibraryComponent:
    """展开元数据基类。接口冲突由统一校验捕获，共同祖先只访问一次。"""
    ancestors: list[LibraryComponent] = []
    visited: set[str] = set()
    visiting: set[str] = {component.class_name}

    def visit(base_name: str) -> None:
        if base_name in visiting:
            raise ValueError(f"组件基类循环引用：{base_name}")
        if base_name in visited:
            return
        base = bases.get(base_name)
        if base is None:
            if require_declared_bases:
                raise ValueError(f"找不到组件接口基类：{base_name}")
            return
        visiting.add(base_name)
        for parent_name in base.base_classes:
            visit(parent_name)
        visiting.remove(base_name)
        visited.add(base_name)
        ancestors.append(base)

    for base_name in component.base_classes:
        visit(base_name)
    if not ancestors and not component.default_event:
        return component
    # 本类事件优先。个别组件指定继承事件作为默认项，保持双击入口及首项顺序。
    event_owners = (component, *reversed(ancestors))
    events = tuple(item for owner in event_owners for item in owner.events)
    routes = tuple(item for owner in event_owners for item in owner.dui_events)
    if component.default_event:
        events = tuple(sorted(events, key=lambda item: item.key != component.default_event))
        routes = tuple(sorted(routes, key=lambda item: item[0] != component.default_event))
    return replace(
        component,
        properties=tuple(item for owner in (*ancestors, component) for item in owner.properties),
        methods=tuple(item for owner in (*ancestors, component) for item in owner.methods),
        events=events,
        dui_events=routes,
    )


def load_component_headers(manifest: ModuleManifest) -> ComponentHeaderResult:
    """遍历支持库 headers，直接从组件类注释注册全部接口。"""
    definitions: list[ComponentDefinition] = []
    events: list[ComponentEventDefinition] = []
    diagnostics: list[str] = []
    seen: set[str] = set()
    parser = HeaderParser()
    concrete: list[tuple[Path, LibraryComponent]] = []
    bases: dict[str, LibraryComponent] = {}
    for header in manifest.resolved_headers():
        try:
            components = parser.parse_component_file(header)
        except (OSError, UnicodeError, ValueError) as error:
            diagnostics.append(f"读取组件头文件失败：{header}：{error}")
            continue
        for component in components:
            if not component.is_base:
                concrete.append((header, component))
            elif component.class_name in bases:
                diagnostics.append(f"组件头文件 {header}：接口基类重复：{component.class_name}")
            else:
                bases[component.class_name] = component
    for header, component in concrete:
        try:
            if component.key in seen:
                raise ValueError(f"组件 key 重复：{component.key}")
            inherited = _inherit_component_interfaces(
                component, bases, require_declared_bases=manifest.is_win32_component or manifest.id == BUNDLED_COMPONENT_MODULE_ID,
            )
            definition, component_events = _build_definition(inherited, manifest, header)
        except (TypeError, ValueError) as error:
            diagnostics.append(f"组件头文件 {header}：{error}")
            continue
        seen.add(component.key)
        definitions.append(definition)
        events.extend(component_events)
    if not definitions:
        diagnostics.append(f"支持库 {manifest.id} 的 headers 中未找到 @component 声明")
    # 同一基类事件会出现在多张组件接口表中，注册表只需接收一次相同定义。
    return ComponentHeaderResult(tuple(definitions), tuple(dict.fromkeys(events)), tuple(diagnostics))


def register_component_events(events: tuple[ComponentEventDefinition, ...]) -> list[str]:
    """注册事件接口并返回跨组件定义冲突。"""
    diagnostics: list[str] = []
    for definition in events:
        try:
            register_event_definition(definition)
        except ValueError:
            from model.component_events import event_definition

            if event_definition(definition.key) != definition:
                diagnostics.append(f"组件事件 key 重复且定义不同：{definition.key}")
    return diagnostics
