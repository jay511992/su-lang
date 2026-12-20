"""把设计器快照转换为 DUI 宿主使用的 XML 和有序属性。"""

import json
import os
from copy import copy
from dataclasses import replace
from pathlib import Path
from struct import pack

from compiler.dui_generator import DuiProjectGenerator
from compiler.picture_assets import PICTURE_PROPERTIES, picture_source_path
from model.ast import Program
from model.window_form import (
    BUILTIN_COMPONENT_KEYS,
    BUNDLED_COMPONENT_MODULE_ID,
    COMPONENT_ARROW_FOCUS_KINDS,
    NONVISUAL_COMPONENT_KINDS,
    WindowComponent,
    WindowForm,
    component_definition,
)

HOST_NAME = "SuDuiDesigner-v2.exe"


def _supports_native(item: WindowComponent) -> bool:
    definition = component_definition(item.kind)
    return (item.kind in BUILTIN_COMPONENT_KEYS and definition is not None and definition.dui is not None
            and definition.module_id == BUNDLED_COMPONENT_MODULE_ID and definition.dui.create_mode == "xml")


def native_components(items: list[WindowComponent]) -> set[str]:
    """容器及其子项必须由同一套控件处理页签、裁剪和焦点。"""
    groups: dict[str, list[str]] = {}
    unsupported = set()
    for item in items:
        if item.kind in NONVISUAL_COMPONENT_KINDS:
            continue
        groups.setdefault(item.id, [])
        if item.parent_id:
            groups.setdefault(item.parent_id, []).append(item.id)
            groups[item.id].append(item.parent_id)
        if not _supports_native(item):
            unsupported.add(item.id)
    # Qt 控件始终叠在共享位图上，重叠时将上层的 DUI 控件也交给 Qt 保持层次。
    if unsupported:
        ordered = sorted((item for item in items if item.kind not in NONVISUAL_COMPONENT_KINDS),
                         key=lambda item: item.z_order)
        positions = {item.id: i for i, item in enumerate(ordered)}
        queue = list(unsupported)
        while queue:
            key = queue.pop()
            for other in groups[key]:
                if other not in unsupported:
                    unsupported.add(other)
                    queue.append(other)
            if key not in positions or len(unsupported) == len(groups):
                continue
            lower = ordered[positions[key]]
            for index in range(positions[key] + 1, len(ordered)):
                upper = ordered[index]
                if (upper.id not in unsupported and upper.x < lower.x + lower.width
                        and lower.x < upper.x + upper.width and upper.y < lower.y + lower.height
                        and lower.y < upper.y + upper.height):
                    unsupported.add(upper.id)
                    queue.append(upper.id)
    return {item.id for item in items if item.kind not in NONVISUAL_COMPONENT_KINDS and item.id not in unsupported}


def physical_form(form: WindowForm, scale: float) -> WindowForm:
    """先换算绝对边缘，再由生成器计算父级相对坐标，避免相邻控件出现缝隙。"""
    if scale == 1:
        return form

    def pixel(value: int) -> int:
        return int(value * scale + 0.5)

    items = []
    for item in form.components:
        target = copy(item)
        target.x, target.y = pixel(item.x), pixel(item.y)
        target.width = pixel(item.x + item.width) - target.x
        target.height = pixel(item.y + item.height) - target.y
        items.append(target)
    return replace(form, width=pixel(form.width), height=pixel(form.height), components=items)


def encode_scene(form: WindowForm, root: Path | None, *, mapping: str, interactive: bool = False) -> bytes:
    """长度前缀按 UTF-8 字节计算，属性中允许中文、引号和换行。"""
    if not (0 < form.width <= 10000 and 0 < form.height <= 10000 and form.width * form.height <= 16777216):
        raise ValueError("画布超过实时绘制范围")
    generator = DuiProjectGenerator()
    items = sorted((c for c in form.components if c.kind not in NONVISUAL_COMPONENT_KINDS), key=lambda c: c.z_order)
    program = Program(forms=[replace(form, components=items)])
    names = {item.id: generator._control_name(item) for item in items}
    parents = generator._component_parents(program, items)
    aliases = []
    properties = []
    bindings = []
    pages = []
    for index, item in enumerate(items):
        definition = component_definition(item.kind)
        if definition is None:
            raise ValueError(f"未注册组件定义: {item.kind}")
        if not _supports_native(item):
            raise ValueError(f"组件使用 Qt 预览：{item.kind}")
        name = names[item.id]
        aliases.append((name, item.name))
        values = generator._component_property_values(definition, item, root)
        if "tab_stop" in definition.properties:
            values.append(("tab_sequence", index))
        if item.kind in COMPONENT_ARROW_FOCUS_KINDS:
            values.append(("arrow_focus", True))
        for key, value in values:
            # 设计宿主不含项目 EXE 的图片资源，直接读取对应文件。
            if key in PICTURE_PROPERTIES.get(item.kind, ()):
                raw = item.properties.get(key, "")
                path = picture_source_path(raw, root)
                value = str(path.resolve()) if path else raw
            if item.kind == "hyperlink" and key == "url":
                # 预览只测试外观和交互，不打开浏览器或邮件程序。
                value = ""
            if key == "visible" and not interactive:
                value = True
            properties.append((name, key, json.dumps(value, ensure_ascii=False, separators=(",", ":"))))
        parent = parents.get(item.id)
        if parent and parent.kind == "tabs":
            pages.append((names[parent.id], name, max(0, min(2147483647, int(item.properties.get("tab_page", 0))))))
        if item.kind == "grid" and item.properties.get("data_source"):
            for key, default in (("data_source", ""), ("current_index", -1)):
                bindings.append((name, key, json.dumps(item.properties.get(key, default), ensure_ascii=False)))

    data = bytearray(pack("<II", form.width, form.height))

    def text(value: str) -> None:
        encoded = value.encode("utf-8")
        if len(encoded) > 16 * 1024 * 1024:
            raise ValueError("设计器字段过大")
        data.extend(pack("<I", len(encoded)))
        data.extend(encoded)

    text(mapping)
    data.extend(pack("<I", 0))
    text(str(root) + os.sep if root else "")
    text(generator._render_window_xml(program))
    for rows in (aliases, properties + bindings, pages):
        data.extend(pack("<I", len(rows)))
        for row in rows:
            for field in row:
                if isinstance(field, int):
                    data.extend(pack("<I", field))
                else:
                    text(field)
    return bytes(data)


def encode_layout(form: WindowForm, mapping: str) -> bytes:
    """发送全部可视控件的父级相对坐标，允许跳过中间拖动帧。"""
    generator = DuiProjectGenerator()
    items = [c for c in form.components if c.kind not in NONVISUAL_COMPONENT_KINDS]
    parents = generator._component_parents(Program(), items)
    tag = mapping.encode("utf-8")
    data = bytearray(pack("<III", form.width, form.height, len(tag)) + tag + pack("<II", 1, len(items)))
    for item in items:
        name = generator._control_name(item).encode("utf-8")
        parent = parents.get(item.id)
        x = item.x - (parent.x if parent else 0)
        y = item.y - (parent.y if parent else 0)
        data.extend(pack("<I", len(name)) + name + pack("<iiii", x, y, x + item.width, y + item.height))
    return bytes(data)
