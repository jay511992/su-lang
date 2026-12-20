"""系统控件设计宿主协议，只传递内置控件、位置和显示属性。"""

from struct import error as StructError
from struct import pack

from compiler.environment import ide_tools_root
from compiler.win32_generator import CONTROLS, FACTORIES
from model.window_form import NONVISUAL_COMPONENT_KINDS, resolve_component_image_path
from ui.designer_backend import DesignerBackend

HOST = ide_tools_root() / "SuWin32Designer-v3.exe"


def encode_native_scene(form, root=None, *, mapping, interactive=False):
    if not (0 < form.width <= 10000 and 0 < form.height <= 10000 and form.width * form.height <= 16777216):
        raise ValueError("画布超过实时绘制范围")
    tag = b"" if interactive else mapping.encode("ascii")
    items = sorted((item for item in form.components if item.kind not in NONVISUAL_COMPONENT_KINDS),
                   key=lambda item: (bool(item.parent_id), item.z_order))
    indices = {item.id: i for i, item in enumerate(items)}
    if len(items) > 4096 or len(tag) > 64:
        raise ValueError("原生预览场景过大")
    data = bytearray(pack("<5I", 3, form.width, form.height, len(tag), len(items)))
    data.extend(tag)
    for item in items:
        if item.library_id != CONTROLS or item.kind not in FACTORIES:
            raise ValueError("仅支持内置的基础组件")
        kind = item.kind.encode("ascii")
        props = item.properties
        text = b"" if props.get("password") else item.text.encode("utf-8")
        parent = indices[item.parent_id] if item.parent_id else -1
        if parent >= 0 and (items[parent].kind != "tabs" or items[parent].parent_id):
            raise ValueError("只支持单层选择夹")
        if item.kind == "picture":
            text = str(resolve_component_image_path(props.get("image"), root) or "").encode()
        elif item.kind in {"date_picker", "calendar"}:
            text = str(props.get("date", "")).encode()
        choices = props.get("items", [])
        if not isinstance(choices, list) or len(choices) > 4096:
            raise ValueError("预览项目数量超限")
        index = int(props.get("current_index", -1))
        limit = int(props.get("max_length", 0))
        alignment = int(props.get("alignment", 0))
        if alignment not in (0, 1, 2) or not -1 <= index < len(choices) or not 0 <= limit <= 2147483647:
            raise ValueError("预览属性越界")
        font = str(props.get("font_family", "Microsoft YaHei")).encode()
        cursor = str(props.get("mouse_pointer", "")).encode()
        if len(cursor) > 1048576 or len(data) + len(cursor) + len(font) + len(text) > 8388608:
            raise ValueError("预览资源过大")
        size = int(props.get("font_size", 9))
        if len(font) > 128 or not 1 <= size <= 1638:
            raise ValueError("预览字体超出范围")
        if item.kind == "listbox" and props.get("multi_select"):
            index = -1
        flags = (int(bool(props.get("disabled"))) | (int(bool(props.get("checked"))) << 1)
                 | (int(bool(props.get("password"))) << 2) | (int(bool(props.get("read_only"))) << 3)
                 | (int(interactive and not props.get("visible", True)) << 4)
                 | (int(bool(props.get("multiline"))) << 5) | (int(bool(props.get("number_only"))) << 6)
                 | (int(bool(props.get("button_type"))) << 7) | (alignment << 8)
                 | (int(bool(props.get("multi_select"))) << 10)
                 | (int(bool(props.get("font_bold"))) << 11) | (int(bool(props.get("font_italic"))) << 12)
                 | (int(bool(props.get("tab_stop"))) << 13) | (int(bool(props.get("focused"))) << 14))
        if len(text) > 65536 or len(data) + len(text) > 8388608:
            raise ValueError("预览文本过长")
        try:
            data.extend(pack("<4i3I12i", item.x, item.y, item.width, item.height, flags, len(kind), len(text),
                             index, limit, len(choices), int(props.get("minimum", 0)), int(props.get("maximum", 100)),
                             int(props.get("value", 0)), parent, int(props.get("tab_page", 0)),
                             len(font), size, int(props.get("tab_order", 0)), len(cursor)))
        except StructError as error:
            raise ValueError("原生预览组件属性越界") from error
        data.extend(kind)
        data.extend(text)
        data.extend(font)
        data.extend(cursor)
        for value in choices:
            encoded = str(value).encode("utf-8")
            if len(encoded) > 65536 or len(data) + len(encoded) > 8388608:
                raise ValueError("预览项目文本过长")
            data.extend(pack("<I", len(encoded)))
            data.extend(encoded)
    return bytes(data)


class Win32Designer(DesignerBackend):
    """复用进程生命周期、单次在途请求、位图管理和交互窗口切换。"""

    host = HOST
    mapping_prefix = "SuWin32"
    scene_encoder = staticmethod(encode_native_scene)

    def layout_encoder(self, form, mapping):
        return encode_native_scene(form, self.canvas.project_root, mapping=mapping)

    @staticmethod
    def select_components(items):
        return {item.id for item in items if item.kind not in NONVISUAL_COMPONENT_KINDS}

    def _show_controls(self, qt):
        super()._show_controls(qt)
        self.canvas.setToolTip("当前使用 Qt 示意预览" if qt else "系统原生控件预览")
