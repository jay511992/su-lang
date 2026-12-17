"""从易语言 ``.e`` 工程创建 SuLang 项目。

易语言工程是私有二进制格式，SuLang 自身不解析二进制；本模块通过外部
`e-packager <https://github.com/aiqinxuancai/e-packager>`_ 把它解包成
``src/*.txt`` 代码页、``src/*.xml`` 窗体与固定声明表，再转换为项目模型。

解包器上游源码裁剪后随仓库放在 ``third_party/e-packager/``（MIT，来源与裁剪见 ``UPSTREAM.md``），
内置可执行文件位于 ``tools/vendor/e-packager/``；运行时按「显式路径 →
``SULANG_E_PACKAGER`` / ``E_PACKAGER`` → 项目内置工具目录」定位，也可用环境变量或界面
显式指定其他发行版本。第三方工具仍适用其上游许可，见 ``THIRD_PARTY_NOTICES.md``。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from model.ast import Assembly, Constant, DataType, Program, Subroutine, TypeDefinition, Variable
from model.component_cursor import (
    CURSOR_CHOICES,
    CURSOR_PROPERTY,
    CUSTOM_CURSOR_INDEX,
    decode_cursor_data,
    encode_system_cursor,
)
from model.component_events import event_definition
from model.component_font import FONT_MEMBERS, FONT_TYPE_NAME
from model.form_events import FORM_EVENT_DEFINITIONS
from model.project_metadata import KEY_SUBSYSTEM, KEY_TARGET_KIND, KEY_UI_FRAMEWORK
from model.resources import ProjectResource
from model.window_form import (
    COMPONENT_GEOMETRY_PROPERTIES,
    NONVISUAL_COMPONENT_KINDS,
    RANGE_COMPONENT_KINDS,
    WindowComponent,
    WindowForm,
    component_definition,
    normalize_range_component_properties,
)
from storage.source_serializer import SourceSerializer

# e-packager 只接受 .e 工程和 .ec 模块；这里沿用同一范围。
E_PROJECT_SUFFIXES = frozenset({".e", ".ec"})
E_PROJECT_TEMPLATE_ID = "e_project"
E_PACKAGER_ENV = "SULANG_E_PACKAGER"
E_PACKAGER_COMPAT_ENV = "E_PACKAGER"
E_LANGUAGE_DIR_ENV = "SULANG_E_LANGUAGE_DIR"
# 解包器会完整复制工程内容，限制源文件尺寸避免误选大型二进制文件。
MAX_SOURCE_SIZE = 512 * 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 300

UNPACK_TOOL_NAME = "e-packager.exe"
UNPACK_CANDIDATES: tuple[tuple[str, ...], ...] = (
    ("tools", "e-packager", UNPACK_TOOL_NAME),
    ("tools", "vendor", "e-packager", UNPACK_TOOL_NAME),
    ("vendor", "e-packager", UNPACK_TOOL_NAME),
)
# 常见安装位置只用于给出更友好的提示，不会自动下载或执行未知文件。
UNPACK_HINT_DIRS: tuple[str, ...] = (
    r"C:\e-easy-full\tools\vendor\e-packager",
    r"D:\e-easy-full\tools\vendor\e-packager",
)

FIXED_TYPES = ".数据类型.txt"
FIXED_DLLS = ".DLL声明.txt"
FIXED_CONSTANTS = ".常量.txt"
FIXED_GLOBALS = ".全局变量.txt"

# 易语言窗体 XML 的控件标签到 SuLang 组件 key 的映射；未列出的标签保留原文件并提示。
CONTROL_TAG_KINDS = {
    "按钮": "button",
    "标签": "label",
    "编辑框": "edit",
    "组合框": "combo",
    "列表框": "listbox",
    "图片框": "picture",
    "复选框": "checkbox",
    "选择框": "checkbox",
    "单选框": "radio",
    "进度条": "progress",
    "滑块条": "slider",
    "横向滚动条": "hscrollbar",
    "纵向滚动条": "vscrollbar",
    "分组框": "groupbox",
    "图形按钮": "image_button",
    "外形框": "shape",
    "影像框": "animation",
    "文件框": "file_box",
    "日期框": "date_picker",
    "月历": "calendar",
    "画板": "canvas",
    "目录框": "directory_box",
    "表格": "grid",
    "调节器": "spin",
    "超级链接框": "hyperlink",
    "选择列表框": "checked_list",
    "选择夹": "tabs",
    "颜色选择器": "color_picker",
    "驱动器选择框": "drive_box",
    "驱动器框": "drive_box",
    "影响框": "animation",
    "时钟": "timer",
    "通用对话框": "common_dialog",
}
FORM_TAGS = frozenset({"窗口", "对话框"})

# 易语言事件中文名到 SuLang 事件 key 的兜底映射；支持库已加载时以接口定义为准。
E_COMPONENT_EVENT_KEYS = {
    "被单击": "click",
    "被双击": "double_click",
    "鼠标左键被按下": "mouse_left_down",
    "鼠标左键被放开": "mouse_left_up",
    "鼠标右键被按下": "mouse_right_down",
    "鼠标右键被放开": "mouse_right_up",
    "鼠标位置被移动": "mouse_move",
    "获得焦点": "focus_in",
    "失去焦点": "focus_out",
    "按下某键": "key_down",
    "放开某键": "key_up",
    "内容被改变": "text_changed",
    "条目被选择": "selection_changed",
    "位置被改变": "position_changed",
}
E_RANGE_PROPERTIES = {"最小位置": "minimum", "最大位置": "maximum", "位置": "value"}
E_FORM_EVENT_KEYS = {
    "创建完毕": "window_create",
    "可否被关闭": "window_close_query",
    "窗口可否被关闭": "window_close_request",
    "将被销毁": "window_destroy",
    "位置被改变": "window_move",
    "尺寸被改变": "window_size",
    "被激活": "window_activate",
    "被取消激活": "window_deactivate",
    "空闲": "window_idle",
    "首次激活": "window_first_activate",
    "托盘事件": "window_tray",
    "被显示": "window_show",
    "被隐藏": "window_hide",
}

# 与 CppGenerator 的 DUI 入口约定保持一致；易项目缺少入口时用它补齐。
DUI_STARTUP_NAMES = ("_启动子程序", "_window_created", "_启动窗口_创建完毕")

_UNPACK_STATS_PATTERN = re.compile(
    r"unpack:\s*source_files=(\d+),\s*form_files=(\d+),\s*resources=(\d+),"
    r"\s*ecom_modules=(\d+),\s*elib_files=(\d+)"
)
_UNPACK_FAILURE_PATTERN = re.compile(r"unpack failed:\s*(.+)")
_TOOL_VERSION_PATTERN = re.compile(r"e-packager v([\d.]+)")


class EProjectImportError(RuntimeError):
    """导入失败时给界面展示的中文原因。"""


@dataclass(frozen=True, slots=True)
class UnpackResult:
    """一次 e-packager 解包的结果。"""

    work_dir: Path
    tool: Path
    log: str
    version: str = ""
    stats: dict[str, int] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ImportedAsset:
    """待复制进项目 ``resources`` 的图片或音频资源。"""

    source: Path
    name: str
    kind: str


@dataclass(slots=True)
class EProjectConversion:
    """解包目录转换后的项目模型与诊断信息。"""

    program: Program
    warnings: list[str] = field(default_factory=list)
    preserved_files: list[Path] = field(default_factory=list)
    assets: list[ImportedAsset] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class EProjectImport:
    """完整导入结果，供界面展示统计与提示。"""

    program: Program
    warnings: list[str]
    stats: dict[str, int]
    tool: Path
    unpack_dir: Path | None = None


def find_e_packager(
    explicit: str | Path | None = None,
    extra_candidates: tuple[Path, ...] = (),
) -> Path | None:
    """按“显式路径 → 环境变量 → 项目内置工具目录”顺序定位解包器。"""
    for candidate in (explicit, os.environ.get(E_PACKAGER_ENV), os.environ.get(E_PACKAGER_COMPAT_ENV)):
        if not candidate:
            continue
        path = Path(str(candidate)).expanduser()
        if path.is_file():
            return path.resolve()
    for candidate in extra_candidates:
        if candidate.is_file():
            return candidate.resolve()
    application_root = Path(__file__).resolve().parents[1]
    for parts in UNPACK_CANDIDATES:
        candidate = application_root.joinpath(*parts)
        if candidate.is_file():
            return candidate.resolve()
    return None


def e_packager_hint() -> str:
    """缺少解包器时展示的安装指引。"""
    examples = "\n".join(f"  {path}" for path in UNPACK_HINT_DIRS)
    return (
        "未找到 e-packager 解包器，无法读取易语言二进制 .e 工程。\n"
        "项目应自带 tools/vendor/e-packager/e-packager.exe；缺失时先运行：\n"
        "  python tools/build_e_packager.py\n"
        "也可以从 https://github.com/aiqinxuancai/e-packager/releases 下载后：\n"
        f"1. 把 {UNPACK_TOOL_NAME} 所在目录加入环境变量 {E_PACKAGER_ENV}；或\n"
        "2. 把解包器放到项目目录 tools/e-packager/ 下。\n"
        f"常见安装位置：\n{examples}"
    )


def _decode_log(data: bytes) -> str:
    """e-packager 在中文 Windows 上输出本地代码页文本。"""
    for encoding in ("utf-8-sig", "gbk", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _run_hidden(command: list[str], cwd: Path | None) -> subprocess.CompletedProcess[bytes]:
    """隐藏控制台窗口执行外部工具，避免打包后的 IDE 闪出黑框。"""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        command,
        cwd=str(cwd) if cwd is not None else None,
        capture_output=True,
        timeout=DEFAULT_TIMEOUT_SECONDS,
        creationflags=creationflags,
        check=False,
    )


def unpack_e_project(
    source: str | Path,
    work_dir: str | Path | None = None,
    *,
    tool: str | Path | None = None,
    e_language_dir: str | Path | None = None,
) -> UnpackResult:
    """把 ``.e`` 工程解包到目录；失败时抛出带诊断信息的异常。"""
    source_path = Path(source).expanduser().resolve()
    if not source_path.is_file():
        raise EProjectImportError(f"找不到易语言工程文件：{source_path}")
    if source_path.suffix.casefold() not in E_PROJECT_SUFFIXES:
        raise EProjectImportError(f"只支持 .e 工程或 .ec 模块，当前文件：{source_path.name}")
    size = source_path.stat().st_size
    if size == 0:
        raise EProjectImportError(f"易语言工程文件为空：{source_path}")
    if size > MAX_SOURCE_SIZE:
        raise EProjectImportError(
            f"易语言工程文件过大（{size / 1024 / 1024:.1f} MiB），已停止解包"
        )
    tool_path = find_e_packager(tool)
    if tool_path is None:
        raise EProjectImportError(e_packager_hint())

    target_dir = Path(work_dir).resolve() if work_dir is not None else Path(
        tempfile.mkdtemp(prefix="sulang-estage-")
    )
    if target_dir.exists() and any(target_dir.iterdir()):
        raise EProjectImportError(f"解包输出目录必须为空：{target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)

    language_dir: Path | None = None
    configured = e_language_dir or os.environ.get(E_LANGUAGE_DIR_ENV)
    if configured:
        candidate = Path(str(configured)).expanduser()
        if candidate.is_dir():
            language_dir = candidate

    try:
        completed = _run_hidden(
            [str(tool_path), "unpack", str(source_path), str(target_dir)],
            language_dir,
        )
    except subprocess.TimeoutExpired as error:
        raise EProjectImportError(
            f"解包超时（{DEFAULT_TIMEOUT_SECONDS} 秒），工程可能过大或解包器无响应"
        ) from error
    except OSError as error:
        raise EProjectImportError(f"无法启动解包器：{error}") from error

    log = "\n".join(part for part in (_decode_log(completed.stdout), _decode_log(completed.stderr)) if part).strip()
    failure = _UNPACK_FAILURE_PATTERN.search(log)
    source_dir = target_dir / "src"
    if failure is not None or not source_dir.is_dir():
        reason = failure.group(1).strip() if failure else "解包器没有生成 src 目录"
        # 解包器会在失败原因里回显被本地代码页破坏的路径，补充原始路径便于核对。
        raise EProjectImportError(
            f"解包失败：{reason}\n源文件：{source_path}\n请在易语言环境中确认该工程可以正常打开"
        )

    version_match = _TOOL_VERSION_PATTERN.search(log)
    warnings = tuple(
        line.strip()
        for line in log.splitlines()
        if line.strip().startswith("提示:") and "新版本可用" not in line
    )
    return UnpackResult(
        work_dir=target_dir,
        tool=tool_path,
        log=log,
        version=version_match.group(1) if version_match else "",
        stats=_parse_unpack_stats(log),
        warnings=warnings,
    )


def _parse_unpack_stats(log: str) -> dict[str, int]:
    match = _UNPACK_STATS_PATTERN.search(log)
    if match is None:
        return {}
    keys = ("source_files", "form_files", "resources", "ecom_modules", "elib_files")
    return {key: int(value) for key, value in zip(keys, match.groups(), strict=True)}


def _read_text(path: Path) -> str:
    """解包文本统一为 UTF-8(BOM)；兼容历史 GBK 工程。"""
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _int_attr(node: ET.Element, name: str, default: int) -> int:
    try:
        return int(str(node.get(name, default)).strip())
    except (TypeError, ValueError):
        return default


def _bool_attr(node: ET.Element, name: str, default: bool) -> bool:
    value = str(node.get(name, "")).strip()
    if value in {"真", "是", "1", "true"}:
        return True
    if value in {"假", "否", "0", "false"}:
        return False
    return default


def _handler_name(value: str | None) -> str:
    """易语言事件处理器是 ``程序集名::子程序名``，项目内只保存子程序名。"""
    text = str(value or "").strip()
    return text.rsplit("::", 1)[-1].strip()


def _split_tag(tag: str) -> tuple[str, str]:
    """拆分 ``按钮.事件`` 这类带成员的标签。"""
    base, _, member = tag.partition(".")
    return base, member


def _component_event_key(kind: str, display_name: str) -> str:
    """优先按已注册支持库的中文事件名反查 key，未加载时用内置兜底表。"""
    definition = component_definition(kind)
    supported = tuple(definition.events) if definition is not None else ()
    if supported:
        for key in supported:
            event = event_definition(key)
            if event is not None and event.display_name == display_name:
                return key
        return ""
    return E_COMPONENT_EVENT_KEYS.get(display_name, "")


def _form_event_key(display_name: str) -> str:
    for item in FORM_EVENT_DEFINITIONS:
        if item.event.display_name == display_name:
            return item.event.key
    return E_FORM_EVENT_KEYS.get(display_name, "")


def _colorref(value: str | None) -> str | None:
    """把易语言的 COLORREF 整数（0x00BBGGRR）转换为 #RRGGBB。"""
    if value is None or not value.strip():
        return None
    try:
        color = int(value.strip()) & 0xFFFFFFFF
    except ValueError:
        return None
    red, green, blue = color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF
    return f"#{red:02X}{green:02X}{blue:02X}"


E_ALIGNMENT_KEYS = {"0": "left", "1": "center", "2": "right"}
# 易语言把 COLORREF 的 -16777216 当作“默认底色”哨兵；窗口默认是浅灰色，
# 组件默认背景应保持透明/继承，不能直接转成 #000000。
E_DEFAULT_COLOR = 0xFF000000
E_DEFAULT_WINDOW_BACKGROUND = "#FFF0F0F0"


def _is_default_color(value: str | None) -> bool:
    if value is None or not value.strip():
        return False
    try:
        return int(value.strip()) & 0xFFFFFFFF == E_DEFAULT_COLOR
    except ValueError:
        return False


def _component_text(element: ET.Element, kind: str) -> str:
    """编辑框的正文存放在“内容”，其余控件沿用“标题”。"""
    attribute = "内容" if kind == "edit" else "标题"
    return str(element.get(attribute, "")).strip()


def _component_style(element: ET.Element) -> dict[str, object]:
    """读取易语言控件里 SuLang 有对应项的字体颜色、背景色与对齐方式。"""
    properties: dict[str, object] = {}
    for attribute, key in (("文本颜色", "text_color"), ("背景颜色", "background_color")):
        if key == "background_color" and _is_default_color(element.get(attribute)):
            # “默认底色”应透出窗体背景；空值让生成器不要写死背景色。
            properties[key] = ""
            continue
        color = _colorref(element.get(attribute))
        if color is not None:
            properties[key] = color
    alignment = E_ALIGNMENT_KEYS.get(str(element.get("横向对齐方式", element.get("对齐方式", ""))).strip())
    if alignment is not None:
        properties["alignment"] = alignment
    return properties


def _component_legacy_properties(element: ET.Element, kind: str) -> dict[str, object]:
    properties = _component_style(element)
    if kind == "grid" and "背景颜色" in element.attrib:
        try:
            properties["background_color"] = int(element.attrib["背景颜色"])
        except ValueError:
            pass
    cursor = element.get("鼠标指针", "").strip()
    if cursor:
        number, dot, _ = cursor.partition(".")
        if number.isascii() and number.isdecimal() and len(number) <= 2:
            index = int(number)
        elif cursor in CURSOR_CHOICES:
            index = CURSOR_CHOICES.index(cursor)
        else:
            index = -1
        encoded = "".join(cursor.split())
        if 0 <= index < CUSTOM_CURSOR_INDEX:
            properties[CURSOR_PROPERTY] = encode_system_cursor(index)
        elif not dot and decode_cursor_data(encoded):
            properties[CURSOR_PROPERTY] = encoded
    if kind == "edit":
        input_mode = _int_attr(element, "输入方式", 0)
        if input_mode == 1:
            properties["read_only"] = True
        elif input_mode == 2:
            properties["password"] = True
    if kind not in NONVISUAL_COMPONENT_KINDS and ("可视" in element.attrib or "可见" in element.attrib):
        properties["visible"] = _bool_attr(element, "可视", _bool_attr(element, "可见", True))
    if "禁止" in element.attrib:
        properties["enabled"] = not _bool_attr(element, "禁止", False)
    definition = component_definition(kind)
    if definition is not None:
        font_interface = definition.property_interface("font")
        if font_interface is not None and font_interface.type_name == FONT_TYPE_NAME:
            for label, (_, key, type_name) in FONT_MEMBERS.items():
                attribute = "斜体" if label == "倾斜" and label not in element.attrib else label
                if attribute not in element.attrib:
                    continue
                if type_name == "逻辑型":
                    properties[key] = _bool_attr(element, attribute, False)
                elif type_name == "整数型":
                    properties[key] = _int_attr(element, attribute, 9 if key == "font_size" else 0)
                else:
                    properties[key] = element.attrib[attribute]
        labels = {"名称", "可见", "可视", "启用", "禁止", "鼠标指针", "标题", "背景颜色", "文本颜色"}
        for item in definition.property_interfaces:
            if (
                item.runtime_only or item.key in COMPONENT_GEOMETRY_PROPERTIES or item.key in properties
                or item.display_name in labels or item.display_name not in element.attrib
            ):
                continue
            raw = element.attrib[item.display_name]
            if item.type_name == "文本型":
                properties[item.key] = raw
            elif item.type_name == "逻辑型":
                properties[item.key] = _bool_attr(element, item.display_name, False)
            elif item.type_name == "整数型":
                try:
                    properties[item.key] = int(raw.strip())
                except ValueError:
                    continue
            elif item.type_name == "日期时间型":
                properties[item.key] = raw.strip()
            elif item.type_name == "颜色型" and not _is_default_color(raw) and (color := _colorref(raw)) is not None:
                properties[item.key] = color
    if kind not in RANGE_COMPONENT_KINDS:
        return properties
    keys = dict(E_RANGE_PROPERTIES)
    if kind in {"progress", "slider"}:
        keys["方向"] = "orientation"
    if kind == "progress":
        keys["显示方式"] = "draw_mode"
    else:
        keys["行改变值"] = "line_step"
    if kind in {"hscrollbar", "vscrollbar"}:
        keys["页改变值"] = "page_step"
        if "允许拖动跟踪" in element.attrib:
            properties["track_drag"] = _bool_attr(element, "允许拖动跟踪", True)
    for label, key in keys.items():
        if label in element.attrib:
            try:
                properties[key] = int(element.attrib[label].strip())
            except ValueError:
                continue
    return properties


def _parse_form(
    xml_path: Path,
    *,
    routine_ids: dict[str, str],
) -> tuple[WindowForm | None, list[str], dict[str, str]]:
    """解析一个窗体 XML，返回窗体、提示和原始根属性。"""
    warnings: list[str] = []
    try:
        root = ET.parse(xml_path).getroot()
    except (OSError, ET.ParseError) as error:
        return None, [f"{xml_path.name}：窗体 XML 无法解析（{error}）"], {}
    root_tag, _member = _split_tag(root.tag)
    if root_tag not in FORM_TAGS:
        return None, [f"{xml_path.name}：不支持的窗体类型 <{root.tag}>，已跳过"], {}
    name = str(root.get("名称", "")).strip() or xml_path.stem
    title = str(root.get("标题", "")).strip() or name
    form_properties: dict[str, object] = {
        "resizable": _bool_attr(root, "可否调整大小", str(root.get("边框", "")).strip() in {"2", "3"}),
        "minimize_button": _bool_attr(root, "最小化按钮", True),
        "maximize_button": _bool_attr(root, "最大化按钮", False),
        "start_centered": str(root.get("位置", "")).strip() in {"", "1"},
        "menu_items": [],
    }
    background_raw = root.get("底色")
    if _is_default_color(background_raw):
        form_properties["background_color"] = E_DEFAULT_WINDOW_BACKGROUND
    else:
        background = _colorref(background_raw)
        if background is not None:
            form_properties["background_color"] = f"#FF{background[1:]}"
    form = WindowForm(
        name=name,
        title=title,
        width=max(1, _int_attr(root, "宽度", 320)),
        height=max(1, _int_attr(root, "高度", 240)),
        properties=form_properties,
    )
    for child in root:
        base, member = _split_tag(child.tag)
        if member:
            # 带成员的标签是窗体的结构化片段（如 窗口.事件定义、按钮.事件），不是控件本身。
            if member != "事件":
                continue
            handler = _handler_name(child.get("处理器"))
            event_name = str(child.get("名称", "")).strip()
            if not handler or not event_name:
                continue
            key = _form_event_key(event_name)
            if not key:
                warnings.append(f"{xml_path.name}：窗口事件“{event_name}”暂不支持，已跳过")
            elif handler not in routine_ids:
                warnings.append(f"{xml_path.name}：窗口事件处理器 {handler} 不在导入的代码中，已跳过")
            else:
                form.events[key] = routine_ids[handler]
            continue
        kind = CONTROL_TAG_KINDS.get(base)
        if kind is None:
            warnings.append(f"{xml_path.name}：暂不支持控件 <{base}>，已保留原窗体文件")
            continue
        properties = _component_legacy_properties(child, kind)
        if kind == "edit":
            properties["allow_multiline"] = _bool_attr(child, "是否允许多行", False)
        component = WindowComponent(
            kind=kind,
            name=str(child.get("名称", "")).strip() or base,
            text=_component_text(child, kind),
            x=_int_attr(child, "左边", 0),
            y=_int_attr(child, "顶边", 0),
            width=max(1, _int_attr(child, "宽度", 88)),
            height=max(1, _int_attr(child, "高度", 24)),
            z_order=len(form.components),
            properties={
                **properties,
                # 保留完整设计期属性，供属性栏、后续转换和排查使用。
                "e_attributes": dict(child.attrib),
            },
        )
        for sub in child:
            sub_base, sub_member = _split_tag(sub.tag)
            if sub_member != "事件" or sub_base != base:
                continue
            handler = _handler_name(sub.get("处理器"))
            event_name = str(sub.get("名称", "")).strip()
            if not handler or not event_name:
                continue
            key = _component_event_key(kind, event_name)
            if not key:
                warnings.append(
                    f"{xml_path.name}：{component.name} 的事件“{event_name}”在 SuLang 暂不支持，已跳过"
                )
            elif handler not in routine_ids:
                warnings.append(
                    f"{xml_path.name}：{component.name} 的事件处理器 {handler} 不在导入的代码中，已跳过"
                )
            else:
                component.events[key] = routine_ids[handler]
        form.components.append(component)
    return form, warnings, dict(root.attrib)


def _resource_entries(work_dir: Path, folder: str, kind: str, warnings: list[str]) -> list[ImportedAsset]:
    """读取 ``image/list.json`` 与 ``audio/list.json`` 的资源索引。"""
    index_path = work_dir / folder / "list.json"
    if not index_path.is_file():
        return []
    try:
        data = json.loads(_read_text(index_path))
    except (OSError, ValueError):
        warnings.append(f"{folder}/list.json：资源索引无法解析，已跳过该目录资源")
        return []
    items = data.get("items", []) if isinstance(data, dict) else data
    if not isinstance(items, list):
        warnings.append(f"{folder}/list.json：资源索引格式不支持，已跳过该目录资源")
        return []
    assets: list[ImportedAsset] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(
            item.get("logicalName") or item.get("name") or item.get("名称") or item.get("key") or ""
        ).strip()
        relative = str(
            item.get("relativePath") or item.get("path") or item.get("file") or item.get("路径") or ""
        ).strip()
        if not name or not relative:
            continue
        candidate = Path(relative)
        candidates = (
            [candidate] if candidate.is_absolute()
            else [work_dir / candidate, work_dir / folder / candidate]
        )
        source = next((path for path in candidates if path.is_file()), None)
        if source is None:
            warnings.append(f"{name}：资源文件不存在（{relative}）")
            continue
        if source.stat().st_size == 0:
            warnings.append(f"{name}：易工程中的资源内容为空，已跳过")
            continue
        assets.append(ImportedAsset(source=source, name=name, kind=kind))
    return assets


def convert_unpacked_project(work_dir: str | Path, project_name: str) -> EProjectConversion:
    """把 e-packager 解包目录转换为 SuLang 项目模型。"""
    root = Path(work_dir).resolve()
    src_dir = root / "src"
    if not src_dir.is_dir():
        raise EProjectImportError(f"不是有效的 e-packager 解包目录（缺少 src）：{root}")
    meta = _read_meta(root)
    serializer = SourceSerializer()
    program = Program(name=project_name)
    warnings: list[str] = []
    preserved: list[Path] = []
    stats: dict[str, int] = {"assemblies": 0, "subroutines": 0, "forms": 0, "components": 0, "resources": 0}
    page_names: list[str] = []

    for entry in _source_entries(root, meta):
        text = _read_text(entry)
        if not text.replace("\ufeff", "").strip():
            continue
        try:
            parsed = serializer.deserialize(text)
        except ValueError as error:
            warnings.append(f"{entry.name}：无法转换为 SuLang 源码（{error}），已保留原文件")
            preserved.append(entry)
            continue
        for assembly in parsed.assemblies:
            if not assembly.name.strip():
                continue
            program.assemblies.append(assembly)
            page_names.append(entry.stem)

    listed = {entry.resolve() for entry in _source_entries(root, meta)}
    for path in sorted(src_dir.glob("*.txt")):
        if path.name.startswith(".") or path.resolve() in listed:
            continue
        warnings.append(f"{path.name}：未在工程元数据中登记，已保留原文件但未导入")
        preserved.append(path)

    if not program.assemblies:
        program.assemblies.append(Assembly(name=project_name))

    target_assembly = next((item for item in program.assemblies if not item.is_class), program.assemblies[0])
    pending_types = _read_types(src_dir / FIXED_TYPES, serializer, warnings, preserved)
    pending_globals = _read_globals(src_dir / FIXED_GLOBALS, warnings)
    pending_constants = _read_constants(
        src_dir / FIXED_CONSTANTS, warnings, preserved, _read_constant_texts(root, warnings),
    )
    if pending_types:
        target_assembly.type_definitions.extend(pending_types)
    if pending_globals:
        target_assembly.global_variables.extend(pending_globals)
    if pending_constants:
        program.constants.extend(pending_constants)
    fixed_dlls = src_dir / FIXED_DLLS
    dll_commands = _read_dll_commands(fixed_dlls, warnings)
    if dll_commands:
        preserved.append(fixed_dlls)

    form_attributes: dict[str, dict[str, str]] = {}
    bindings: dict[str, str] = {}
    routine_ids = {
        item.name: item.id
        for assembly in program.assemblies
        for item in assembly.subroutines
    }
    for form_file in sorted(src_dir.glob("*.xml")):
        form, form_warnings, attributes = _parse_form(form_file, routine_ids=routine_ids)
        warnings.extend(form_warnings)
        if form is None:
            preserved.append(form_file)
            continue
        program.forms.append(form)
        form_attributes[form.name] = attributes
        stats["forms"] += 1
        stats["components"] += len(form.components)
        preserved.append(form_file)

    _absorb_startup_component_literals(program, warnings)
    _flag_component_access(program, warnings)

    raw_bindings = meta.get("windowBindings")
    for binding in raw_bindings if isinstance(raw_bindings, list) else []:
        if not isinstance(binding, dict):
            continue
        class_name = str(binding.get("className", "")).strip()
        form_name = str(binding.get("formName", "")).strip()
        if class_name and form_name:
            bindings[form_name] = class_name
    assemblies_by_name = {assembly.name: assembly for assembly in program.assemblies}
    linked_assemblies: set[str] = set()
    for form in program.forms:
        assembly = assemblies_by_name.get(bindings.get(form.name, ""))
        if assembly is not None and assembly.id not in linked_assemblies:
            form.assembly_id = assembly.id
            linked_assemblies.add(assembly.id)

    programs_subroutines = sum(len(item.subroutines) for item in program.assemblies)
    stats["assemblies"] = len(program.assemblies)
    stats["subroutines"] = programs_subroutines
    stats["constants"] = len(program.constants)
    assets = [
        *_resource_entries(root, "image", "bitmap", warnings),
        *_resource_entries(root, "audio", "rcdata", warnings),
    ]
    stats["resources"] = len(assets)

    description = f"由易语言工程 {meta.get('sourceFileName') or project_name} 导入"
    program.description = description
    subsystem = str(meta.get("projectSubsystem", "")).strip() or ("windows" if program.forms else "console")
    program.metadata.update({
        "project_template": "e_project",
        KEY_TARGET_KIND: "executable",
        KEY_SUBSYSTEM: subsystem,
        KEY_UI_FRAMEWORK: "dui" if program.forms else "",
        "split_declaration_files": True,
        "dll_commands": dll_commands,
        "e_project": {
            "source_name": str(meta.get("sourceFileName", "")),
            "source_md5": str(meta.get("sourceMd5", "")),
            "unpack_format": meta.get("formatVersion"),
            "window_bindings": bindings,
            "form_attributes": form_attributes,
            "page_names": page_names,
            "dll_commands": dll_commands,
        },
    })
    program.ensure_code_files()
    _rename_code_files(program, page_names)
    if subsystem == "windows":
        _ensure_dui_startup(program, bindings, warnings)
    return EProjectConversion(
        program=program,
        warnings=warnings,
        preserved_files=preserved,
        assets=assets,
        stats=stats,
    )


COMPONENT_ACCESS_NOTE = "// 待转换（易语言组件对象访问）："
# 只吸收创建完毕阶段对组件属性的字面量赋值，运行期逻辑一律原样保留并标记。
STARTUP_LITERAL_PROPERTIES = {
    "标题": "text",
    "内容": "text",
    "文本": "text",
    "可见": "visible",
    "启用": "enabled",
}
COMPONENT_LITERAL_PATTERN = re.compile(
    r"^(?P<name>[^\s.＝=]+)\.(?P<prop>[^\s.＝=]+)\s*[＝=]\s*(?P<value>.+?)\s*$"
)
# 运行期赋值改写成组件桥调用，避免把整行源码注释掉。
COMPONENT_BRIDGE_TEXT_PROPERTIES = frozenset({"标题", "内容", "文本"})
COMPONENT_BRIDGE_BOOL_PROPERTIES = {"可见": "set_visible", "启用": "set_enabled"}


def _bridge_statement(name: str, prop: str, raw_value: str) -> str | None:
    """把 ``控件.属性 ＝ 值`` 转成运行期组件桥调用；无法确定属性时返回 None。"""
    value = _literal_value(raw_value)
    quoted_name = json.dumps(name, ensure_ascii=False)
    if prop in COMPONENT_BRIDGE_TEXT_PROPERTIES:
        # 右侧可以是字面量、模块方法或变量表达式；具体类型交给生成阶段判断。
        if isinstance(value, str):
            text_value = json.dumps(value, ensure_ascii=False)
        else:
            text_value = raw_value.strip()
        return f"sulang::component_bridge::set_text({quoted_name}, {text_value});"
    bridge = COMPONENT_BRIDGE_BOOL_PROPERTIES.get(prop)
    if bridge is not None:
        if isinstance(value, bool):
            bool_value = "true" if value else "false"
        else:
            bool_value = raw_value.strip()
        return f"sulang::component_bridge::{bridge}({quoted_name}, {bool_value});"
    return None


def _literal_value(raw: str) -> object | None:
    text = raw.strip()
    if len(text) >= 2 and text[0] in "“\"" and text[-1] in "”\"":
        return text[1:-1]
    if text in {"真", "假"}:
        return text == "真"
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    return None


def _absorb_startup_component_literals(program: Program, warnings: list[str]) -> None:
    """把创建完毕事件里的组件字面量赋值同步到窗体设计值。

    源码保持易语言原样；生成器会在运行期再执行同一句赋值，因此设计期
    初始值只用于设计器预览，不再把源码改写成注释。
    """
    components = {
        component.name: component
        for form in program.forms
        for component in form.components
    }
    if not components:
        return
    absorbed = 0
    for assembly in program.assemblies:
        for subroutine in assembly.subroutines:
            if not subroutine.name.endswith("创建完毕"):
                continue
            for statement in subroutine.statements:
                if statement.kind != "raw":
                    continue
                text = statement.text.strip()
                match = COMPONENT_LITERAL_PATTERN.match(text)
                if match is None:
                    continue
                component = components.get(match.group("name"))
                target = STARTUP_LITERAL_PROPERTIES.get(match.group("prop"))
                if component is not None and component.kind in RANGE_COMPONENT_KINDS and target is None:
                    target = E_RANGE_PROPERTIES.get(match.group("prop"))
                if component is None or target is None:
                    continue
                value = _literal_value(match.group("value"))
                if value is None:
                    continue
                if target == "text":
                    component.text = str(value)
                else:
                    component.properties[target] = value
                absorbed += 1
    if absorbed:
        for component in components.values():
            normalize_range_component_properties(component.kind, component.properties)
        warnings.append(
            f"{absorbed} 行创建完毕阶段的组件赋值已同步为设计期初始值（源码保持原语句）"
        )


def _flag_component_access(program: Program, warnings: list[str]) -> None:
    """把 SuLang 不支持的“组件名.属性/方法”语句注释保留，避免生成不可编译代码。"""
    names = sorted(
        {component.name for form in program.forms for component in form.components}
        | {form.name for form in program.forms},
        key=len,
        reverse=True,
    )
    component_kinds = {
        component.name: component.kind for form in program.forms for component in form.components
    }
    supported: dict[str, set[str]] = {}
    for name, kind in component_kinds.items():
        definition = component_definition(kind)
        if definition is None:
            continue
        supported[name] = {
            item.display_name for item in definition.property_interfaces
        } | {item.display_name for item in definition.method_interfaces}
        if kind == "edit":
            supported[name].add("文字颜色")
    if not names:
        return
    pattern = re.compile(
        r"(?<![\w.])(" + "|".join(re.escape(name) for name in names) + r")\s*\.\s*([^\W\d]\w*)"
    )
    flagged = 0
    for assembly in program.assemblies:
        for subroutine in assembly.subroutines:
            for statement in subroutine.statements:
                if statement.kind != "raw":
                    continue
                text = statement.text.strip()
                if not text or text.startswith("//"):
                    continue
                accesses = pattern.findall(text)
                if not accesses:
                    continue
                if all(
                    prop in supported.get(name, ())
                    or (component_kinds.get(name) in RANGE_COMPONENT_KINDS and prop in E_RANGE_PROPERTIES)
                    for name, prop in accesses
                ):
                    continue
                match = COMPONENT_LITERAL_PATTERN.match(text)
                # 可转换的赋值保持易语言原句，由代码生成器在编译时翻译。
                if (
                    match is not None
                    and match.group("name") in component_kinds
                    and (
                        _bridge_statement(match.group("name"), match.group("prop"), match.group("value")) is not None
                        or (component_kinds[match.group("name")] in RANGE_COMPONENT_KINDS
                            and match.group("prop") in E_RANGE_PROPERTIES)
                    )
                ):
                    continue
                statement.text = f"{COMPONENT_ACCESS_NOTE}{text}"
                flagged += 1
    if flagged:
        warnings.append(
            f"{flagged} 行代码使用了暂不支持的组件对象访问（如读取控件属性、调用控件方法），"
            "已注释保留在源码中，请手工改写"
        )


def _ensure_dui_startup(program: Program, bindings: dict[str, str], warnings: list[str]) -> None:
    """窗口项目缺少 DUI 入口时补一个“窗口名_创建完毕”空子程序。"""
    if not program.forms or not program.assemblies:
        return
    form = program.forms[0]
    startup_names = {name.lstrip("_") for name in DUI_STARTUP_NAMES}
    startup_names.add(f"{form.name.lstrip('_')}_创建完毕")
    if any(
        item.name.lstrip("_") in startup_names
        for assembly in program.assemblies
        for item in assembly.subroutines
    ):
        return
    class_name = bindings.get(form.name, "")
    assembly = next(
        (item for item in program.assemblies if item.name == class_name), None
    ) or next((item for item in program.assemblies if not item.is_class), program.assemblies[0])
    startup = Subroutine(name=f"{form.name}_创建完毕", return_type=DataType("无返回值"))
    assembly.subroutines.append(startup)
    form.events.setdefault("window_create", startup.id)
    program.metadata.setdefault("e_project", {})["synthesized_startup"] = startup.name
    warnings.append(
        f"原工程没有 SuLang 可识别的启动子程序，已添加空子程序“{startup.name}”"
        "并绑定窗口创建事件，请按原逻辑补充启动代码"
    )


def _read_meta(root: Path) -> dict[str, object]:
    """合并 ``project/_meta.json`` 的结构信息与 ``info.json`` 的来源信息。"""
    meta: dict[str, object] = {}
    for name in ("project/_meta.json", "info.json"):
        path = root / name
        if not path.is_file():
            continue
        try:
            data = json.loads(_read_text(path))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            meta.update(data)
    return meta


def _source_entries(root: Path, meta: dict[str, object]) -> list[Path]:
    """按元数据列出代码页；元数据缺失时回退扫描 src。"""
    entries: list[Path] = []
    source_files = meta.get("sourceFiles")
    if isinstance(source_files, list):
        for item in source_files:
            if not isinstance(item, dict):
                continue
            relative = str(item.get("relativePath", "")).strip()
            if relative:
                candidate = root / relative
                if candidate.is_file():
                    entries.append(candidate)
    if entries:
        return entries
    return sorted(
        path for path in (root / "src").glob("*.txt")
        if not path.name.startswith(".")
    )


def _table_lines(path: Path) -> list[str]:
    """返回声明表中除版本行和空行外的有效行。"""
    if not path.is_file():
        return []
    text = _read_text(path).replace("\ufeff", "")
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and line.strip() != ".版本 2"
    ]


def _split_slots(text: str, limit: int) -> list[str]:
    """按逗号切分声明槽位；引号内的逗号不算分隔符。"""
    parts: list[str] = []
    current = ""
    quote = ""
    commas = 0
    for char in text:
        if quote:
            current += char
            if char == quote:
                quote = ""
            continue
        if char in {'"', "“"}:
            quote = "”" if char == "“" else '"'
            current += char
            continue
        if char == "," and commas < limit:
            parts.append(current.strip())
            current = ""
            commas += 1
            continue
        current += char
    parts.append(current.strip())
    return parts


def _read_types(
    path: Path,
    serializer: SourceSerializer,
    warnings: list[str],
    preserved: list[Path],
) -> list[TypeDefinition]:
    lines = _table_lines(path)
    if not lines:
        return []
    try:
        return list(serializer.deserialize_table_rows("type_definitions", "\n".join(lines)))
    except ValueError as error:
        warnings.append(f"{path.name}：数据类型表无法解析（{error}），已保留原文件")
        preserved.append(path)
        return []


def _read_globals(path: Path, warnings: list[str]) -> list[Variable]:
    """易语言全局变量表为 ``名称, 类型, 公开, 数组维数, 备注``，单独解析。"""
    variables: list[Variable] = []
    for index, line in enumerate(_table_lines(path), 1):
        if not line.startswith(".全局变量 "):
            warnings.append(f"{path.name}：第 {index} 行不是全局变量声明，已忽略")
            continue
        slots = _split_slots(line[len(".全局变量 "):], 4)
        name = slots[0] if slots else ""
        if not name:
            continue
        variables.append(Variable(
            name=name,
            type=DataType(slots[1] if len(slots) > 1 and slots[1] else "通用型"),
            is_array=bool(slots[3].strip()) if len(slots) > 3 else False,
            remark=slots[4] if len(slots) > 4 else "",
        ))
    return variables


def _constant_value(value: str) -> str:
    """去掉常量值外层的英文或中文引号，保留内部文本。"""
    text = value.strip()
    if len(text) >= 2 and text[0] in {'"', "“"} and text[-1] in {'"', "”"}:
        return text[1:-1]
    return text


_CONSTANT_LENGTH_PLACEHOLDER = re.compile(r"^<文本长度:\s*(\d+)>$")


def _read_constant_texts(root: Path, warnings: list[str]) -> dict[str, str]:
    """读取 text/list.json 引用的常量正文，替换 ``.常量.txt`` 中的长度占位符。"""
    manifest_path = root / "text" / "list.json"
    if not manifest_path.is_file():
        return {}
    try:
        manifest = json.loads(_read_text(manifest_path))
    except (OSError, ValueError) as error:
        warnings.append(f"text/list.json：无法解析常量索引（{error}）")
        return {}
    entries = manifest.get("constants") if isinstance(manifest, dict) else None
    texts: dict[str, str] = {}
    for item in entries if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        relative = str(item.get("relativePath", "")).strip()
        if not name or not relative:
            continue
        target = (root / relative).resolve()
        try:
            target.relative_to(root.resolve())
        except ValueError:
            warnings.append(f"text/list.json：常量“{name}”路径越界，已忽略")
            continue
        if not target.is_file():
            warnings.append(f"text/list.json：常量“{name}”正文缺失（{relative}）")
            continue
        texts[name] = _read_text(target)
    return texts


def _read_constants(
    path: Path,
    warnings: list[str],
    preserved: list[Path],
    text_values: dict[str, str] | None = None,
) -> list[Constant]:
    """读取易语言常量表：``名称, 值, 公开, 备注``。"""
    if not path.is_file():
        return []
    constants: list[Constant] = []
    invalid_lines = 0
    for index, line in enumerate(_table_lines(path), 1):
        if not line.startswith(".常量 "):
            warnings.append(f"{path.name}：第 {index} 行不是常量声明，已忽略")
            invalid_lines += 1
            continue
        slots = _split_slots(line[len(".常量 "):], 3)
        name = slots[0].strip() if slots else ""
        if not name:
            invalid_lines += 1
            continue
        public_flag = slots[2].strip() if len(slots) > 2 else ""
        value = _constant_value(slots[1] if len(slots) > 1 else "")
        if _CONSTANT_LENGTH_PLACEHOLDER.match(value.strip()):
            # 解包器把长文本常量写成“<文本长度: N>”占位，真实正文在 text/ 下。
            value = (text_values or {}).get(name, value)
        constants.append(Constant(
            name=name,
            value=value,
            is_public=public_flag in {"公开", "是", "1", "true", "True"},
            remark=slots[3].strip() if len(slots) > 3 else "",
        ))
    if invalid_lines and path not in preserved:
        preserved.append(path)
    return constants


def _read_dll_commands(path: Path, warnings: list[str]) -> list[dict[str, Any]]:
    """读取 ``.DLL声明.txt``，保留库名、函数名和参数类型供生成桥接代码。"""
    if not path.is_file():
        return []
    commands: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for index, line in enumerate(_table_lines(path), 1):
        if line.startswith(".DLL命令 "):
            slots = _split_slots(line[len(".DLL命令 "):], 5)
            name = slots[0].strip() if slots else ""
            if not name:
                warnings.append(f"{path.name}：第 {index} 行 DLL 命令缺少名称，已忽略")
                current = None
                continue
            current = {
                "name": name,
                "return_type": slots[1].strip() if len(slots) > 1 else "",
                "library": _constant_value(slots[2]) if len(slots) > 2 else "",
                "function": _constant_value(slots[3]) if len(slots) > 3 else "",
                "is_public": len(slots) > 4 and slots[4].strip() == "公开",
                "remark": slots[5].strip() if len(slots) > 5 else "",
                "parameters": [],
            }
            commands.append(current)
            continue
        if line.startswith(".参数 ") and current is not None:
            slots = _split_slots(line[len(".参数 "):], 3)
            parameter_name = slots[0].strip() if slots else ""
            if parameter_name:
                current["parameters"].append({
                    "name": parameter_name,
                    "type": slots[1].strip() if len(slots) > 1 else "整数型",
                    "by_ref": "传址" in (slots[2] if len(slots) > 2 else ""),
                    "is_array": "数组" in (slots[2] if len(slots) > 2 else ""),
                    "remark": slots[3].strip() if len(slots) > 3 else "",
                })
    return commands


def _rename_code_files(program: Program, page_names: list[str]) -> None:
    """代码页文件名沿用易语言程序集名称，保持项目树可读。"""
    used: set[str] = set()
    for index, assembly in enumerate(program.assemblies):
        code_file = program.code_file_for_assembly(assembly.id)
        if code_file is None or code_file.file_kind != "code":
            continue
        preferred = page_names[index] if index < len(page_names) else assembly.name
        name = preferred.strip() or assembly.name
        candidate = name
        counter = 2
        while candidate.casefold() in used:
            candidate = f"{name}{counter}"
            counter += 1
        used.add(candidate.casefold())
        code_file.name = candidate
        code_file.relative_path = f"{candidate}.su"


def materialize_imported_assets(
    conversion: EProjectConversion,
    project_root: str | Path,
) -> list[ProjectResource]:
    """把解包出的图片/音频复制进项目 ``resources`` 并登记资源表。"""
    from storage.project_assets import copy_into_resources, relative_resource_path

    root = Path(project_root)
    root.mkdir(parents=True, exist_ok=True)
    created: list[ProjectResource] = []
    # 易语言解包索引不带资源 ID；按项目现有 ID 从 2000 起顺延分配，
    # 与资源编辑器手工添加资源的编号区间保持一致。
    existing_ids = {
        int(item.resource_id)
        for item in conversion.program.resources
        if item.resource_id.isdecimal()
    }
    next_id = 2000
    for asset in conversion.assets:
        try:
            target = copy_into_resources(asset.source, root)
        except (OSError, shutil.Error):
            conversion.warnings.append(f"{asset.name}：资源复制失败，已跳过")
            continue
        while next_id in existing_ids:
            next_id += 1
        resource = ProjectResource(
            name=asset.name,
            kind=asset.kind,
            path=relative_resource_path(target, root),
            resource_id=str(next_id),
            remark="由易语言工程导入",
        )
        existing_ids.add(next_id)
        next_id += 1
        conversion.program.resources.append(resource)
        created.append(resource)
    return created


def import_e_project(
    source: str | Path,
    project_root: str | Path,
    project_name: str,
    *,
    tool: str | Path | None = None,
    e_language_dir: str | Path | None = None,
    keep_unpacked: bool = False,
) -> EProjectImport:
    """解包并转换一个易语言工程，返回可直接保存的项目模型。"""
    root = Path(project_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    unpacked: UnpackResult | None = None
    staging: Path | None = None
    try:
        unpacked = unpack_e_project(source, tool=tool, e_language_dir=e_language_dir)
        staging = unpacked.work_dir
        conversion = convert_unpacked_project(staging, project_name)
        program, module_warnings, module_stats = _import_ecom_modules(
            staging,
            conversion.program,
            root,
        )
        conversion.program = program
        conversion.warnings.extend(module_warnings)
        conversion.stats.update(module_stats)
        materialize_imported_assets(conversion, root)
        _copy_preserved_files(conversion, staging, root)
        stats = dict(conversion.stats)
        stats.update(unpacked.stats)
        # 解包器只统计自身内嵌的 ecom 数量；工程依赖表里的 .ec 模块由
        # 下面的导入流程补齐，统计以实际导入结果为准。
        stats.update(module_stats)
        if unpacked.version:
            conversion.program.metadata.setdefault("e_project", {})["unpack_tool_version"] = unpacked.version
        return EProjectImport(
            program=conversion.program,
            warnings=[*unpacked.warnings, *conversion.warnings],
            stats=stats,
            tool=unpacked.tool,
            unpack_dir=None,
        )
    finally:
        if staging is not None and not keep_unpacked and staging.name.startswith("sulang-estage-"):
            shutil.rmtree(staging, ignore_errors=True)


def _import_ecom_modules(
    staging: Path,
    program: Program,
    project_root: Path,
) -> tuple[Program, list[str], dict[str, int]]:
    """读取 ``project/.module.json``，把工程依赖的易模块解包并并入项目。

    e-packager 对 ``ecom_modules`` 的统计只代表工程内嵌模块；外部 ``.ec``
    依赖仍在 ``.module.json`` 的 dependencies 中，必须逐个导入，否则项目
    源码引用的模块数据类型和命令会全部丢失。
    """
    from services.e_module_import import import_e_module

    dependencies, source_root = _ecom_dependencies(staging)
    warnings: list[str] = []
    stats = {"ecom_modules": 0, "ecom_files": 0}
    seen: set[str] = set()
    for dependency in dependencies:
        module_name = str(dependency.get("name") or "").strip()
        raw_path = str(dependency.get("path") or "").strip()
        if not raw_path:
            warnings.append(f"易模块 {module_name or '(未命名)'} 没有记录源文件路径，已跳过")
            continue
        source = Path(raw_path).expanduser()
        if not source.is_absolute():
            source = (source_root / source).resolve()
        else:
            source = source.resolve()
        key = str(source).casefold()
        if key in seen:
            continue
        seen.add(key)
        if not source.is_file():
            warnings.append(f"易模块源文件不存在：{source}")
            continue
        try:
            imported = import_e_module(
                source,
                program,
                project_root,
                module_name=module_name or None,
            )
        except (OSError, ValueError, EProjectImportError) as error:
            warnings.append(f"易模块 {module_name or source.stem} 导入失败：{error}")
            continue
        for relative, text in imported.files:
            target = (project_root / relative).resolve()
            if target != project_root and project_root not in target.parents:
                warnings.append(f"易模块 {module_name or source.stem} 的源码路径越界：{relative}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
            stats["ecom_files"] += 1
        program = imported.program
        warnings.extend(imported.warnings)
        stats["ecom_modules"] += 1
    return program, warnings, stats


def _ecom_dependencies(staging: Path) -> tuple[list[dict[str, object]], Path]:
    """读取解包目录中的 ``.module.json``，返回 ecom 依赖和源工程目录。"""
    manifest_path = staging / "project" / ".module.json"
    if not manifest_path.is_file():
        return [], staging
    try:
        payload = json.loads(_read_text(manifest_path))
    except (OSError, json.JSONDecodeError):
        return [], staging
    if not isinstance(payload, dict):
        return [], staging
    raw_source = str(payload.get("sourcePath") or "").strip()
    source_path = Path(raw_source).expanduser() if raw_source else staging
    source_root = source_path.parent if source_path.name else staging
    raw_dependencies = payload.get("dependencies", [])
    if not isinstance(raw_dependencies, list):
        return [], source_root
    dependencies = [
        item
        for item in raw_dependencies
        if isinstance(item, dict) and str(item.get("kind", "")).strip().casefold() == "ecom"
    ]
    return dependencies, source_root


def _copy_preserved_files(conversion: EProjectConversion, staging: Path, project_root: Path) -> None:
    """把暂未进入代码模型的原文件复制到 ``导入资料``，避免数据丢失。"""
    if not conversion.preserved_files:
        return
    target_dir = project_root / "导入资料"
    target_dir.mkdir(parents=True, exist_ok=True)
    for source in conversion.preserved_files:
        if not source.is_file():
            continue
        try:
            relative = source.resolve().relative_to(staging.resolve())
        except ValueError:
            relative = Path(source.name)
        target = target_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            continue
        shutil.copy2(source, target)
