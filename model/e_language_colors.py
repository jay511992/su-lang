from __future__ import annotations

import struct
from dataclasses import dataclass, replace
from pathlib import Path

from model.editor_settings import EditorSettings

# 易语言 .clr 是连续的小端 32 位整数。首项是固定格式标识，其后才是颜色；
# 5.41 在旧 58 项之后追加了 6 个“所引用……”颜色项。
# 颜色整数采用 0x00BBGGRR（与 Windows COLORREF 相同）。
# 以下 64 项名称按易语言 5.95 IDE 内嵌字符串顺序逐项核对，不使用推断名称。
E_LANGUAGE_COLOR_NAMES: tuple[str, ...] = (
    "通常前景", "通常背景", "表格标题前景", "表格文本前景",
    "通常表头背景", "通常表格背景", "程序集表头背景", "程序集表背景",
    "子程序定义表头背景", "子程序定义表背景", "子程序变量表头背景", "子程序变量表背景",
    "块内文本前景", "块内文本背景", "块内表格标题前景", "通常调用名前景",
    "流程命令名前景", "语句中变量或组件名", "成员方法名前景", "成员变量或属性名前景",
    "备注或草稿前景", "数组下标中括号前景", "小括号前景", "操作符前景",
    "成员引用句点前景", "逗号分隔符前景", "常量前景", "数值前景",
    "逻辑值前景", "日期时间前景", "字符串前景", "常量集花括号前景",
    "子程序指针前景", "连接线", "表格线", "块内表格线",
    "分隔线", "参数开启状态指示器", "参数名称文本前景", "标志列背景",
    "变量或参数定义名", "数据类型", "数组定义", "选中标记",
    "子程序定义名", "自定义数据类型定义名", "DLL命令定义名", "程序集定义名",
    "属性表线条", "属性表标题前景", "属性表标题背景", "属性表项前景",
    "属性表项背景", "属性表光标行标题前景", "属性表光标行标题背景", "属性表变灰属性前景",
    "属性表光标行变灰属性前景", "窗体设计器背景", "所引用窗口名称前景", "所引用窗口组件名称前景",
    "所引用全局变量名称前景", "所引用程序集变量名称前景",
    "所引用局部变量名称前景", "所引用子程序参数名称前景",
)

# 易语言 5.95 自带“显明配色.clr”的原始 64 色。5.41+ 均沿用此布局。
_DEFAULT_COLORS: tuple[str, ...] = (
    "#000000", "#ffffff", "#0000a8", "#000000", "#ececec", "#ffffff", "#ececec", "#ffffff",
    "#ececec", "#ffffff", "#ececec", "#ffffff", "#ffffff", "#000080", "#ffffff", "#800000",
    "#0000ff", "#000000", "#800000", "#000000", "#008000", "#000080", "#000080", "#000080",
    "#000000", "#000080", "#000080", "#800000", "#000080", "#000080", "#008080", "#000080",
    "#000000", "#606060", "#606060", "#ffffff", "#606060", "#000080", "#000000", "#d4d0c8",
    "#000000", "#0000ff", "#000000", "#000000", "#000000", "#000000", "#000000", "#000000",
    "#808080", "#000080", "#d4d0c8", "#000000", "#ffffff", "#ffffff", "#000080", "#606060",
    "#c0c0c0", "#a5a5ad", "#a0a0a0", "#8ca323", "#807d26", "#004800", "#4e9b00", "#b9ab2f",
)

E_LANGUAGE_CLR_MAGIC = 0x009CCA6D

# 标准 5.41+ 色表带固定格式标识；导入文件的标识和尾部扩展项会原样保留。
DEFAULT_E_LANGUAGE_PALETTE: tuple[int, ...] = (E_LANGUAGE_CLR_MAGIC, *(
    (int(color[1:3], 16)) | (int(color[3:5], 16) << 8) | (int(color[5:7], 16) << 16)
    for color in _DEFAULT_COLORS
))

# SuLang 字段 <- CLR 颜色项。这里只映射有明确语义对应关系的项。
_IMPORT_FIELDS: dict[int, str] = {
    0: "editor_foreground",
    1: "editor_background",
    2: "table_header_foreground",
    3: "table_foreground",
    4: "table_header_background",
    5: "table_background",
    15: "function_color",
    16: "flow_command_color",
    19: "member_variable_color",
    20: "comment_color",
    23: "operator_color",
    26: "constant_color",
    27: "number_color",
    30: "string_color",
    34: "table_grid",
    39: "line_number_background",
    # 旧版没有四种变量引用色，先用统一的“变量或参数定义名”回退。
    40: "global_variable_color",
    41: "builtin_type_color",
    45: "user_type_color",
    # 5.41+ 的“所引用……”色是编辑器实际使用时显示的颜色，优先于声明色。
    59: "component_color",
    60: "global_variable_color",
    61: "assembly_color",
    62: "local_variable_color",
    63: "parameter_color",
}

# 导出时把一个 SuLang 颜色同步到同语法的多个 CLR 项；未列出的项保留原文件值。
_EXPORT_FIELDS: dict[int, str] = {
    0: "editor_foreground", 1: "editor_background", 2: "table_header_foreground",
    3: "table_foreground", 4: "table_header_background", 5: "table_background",
    6: "table_header_background", 7: "table_background", 8: "table_header_background",
    9: "table_background", 10: "table_header_background", 11: "table_background",
    15: "function_color", 16: "flow_command_color", 17: "editor_foreground",
    18: "function_color", 19: "member_variable_color", 20: "comment_color",
    21: "operator_color", 22: "operator_color", 23: "operator_color",
    24: "operator_color", 25: "operator_color", 26: "constant_color",
    27: "number_color", 28: "constant_color", 29: "number_color",
    30: "string_color", 31: "operator_color", 32: "function_color",
    34: "table_grid", 35: "table_grid", 36: "table_grid",
    38: "parameter_color", 39: "line_number_background", 40: "local_variable_color",
    41: "builtin_type_color", 42: "operator_color", 44: "function_color",
    45: "user_type_color", 46: "function_color", 47: "assembly_color",
    48: "table_grid", 49: "table_header_foreground", 50: "table_header_background",
    51: "table_foreground", 52: "table_background",
    53: "table_selection_foreground", 54: "table_selection_background",
    58: "user_type_color", 59: "component_color",
    60: "global_variable_color", 61: "assembly_color", 62: "local_variable_color",
    63: "parameter_color",
}


def _rgb(value: int) -> str:
    return f"#{value & 0xff:02x}{(value >> 8) & 0xff:02x}{(value >> 16) & 0xff:02x}"


def _color_int(color: str) -> int:
    return int(color[1:3], 16) | (int(color[3:5], 16) << 8) | (int(color[5:7], 16) << 16)


def _mix(background: str, foreground: str, amount: float) -> str:
    bg = tuple(int(background[index:index + 2], 16) for index in (1, 3, 5))
    fg = tuple(int(foreground[index:index + 2], 16) for index in (1, 3, 5))
    channels = [round(first * (1.0 - amount) + second * amount) for first, second in zip(bg, fg)]
    return "#" + "".join(f"{channel:02x}" for channel in channels)


def parse_palette_text(text: str) -> tuple[int, ...]:
    if not text:
        return ()
    try:
        values = tuple(int(part, 10) for part in text.split(","))
    except ValueError:
        return ()
    return values if all(0 <= value <= 0xFFFFFFFF for value in values) else ()


def read_e_language_palette(path: str | Path) -> tuple[int, ...]:
    source = Path(path)
    data = source.read_bytes()
    # 232B 是早期 57 色版本，236B 是旧 58 色版本，260B 是 5.41+ 64 色版本。
    if len(data) < 232 or len(data) % 4:
        raise ValueError("不是有效的易语言 .clr 配色文件（长度必须为 4 的倍数且至少 232 字节）")
    if len(data) > 4096:
        raise ValueError("易语言 .clr 配色文件异常大，已停止读取")
    values = struct.unpack(f"<{len(data) // 4}I", data)
    return tuple(int(value) for value in values)


def settings_from_e_language_palette(
    values: tuple[int, ...],
    base: EditorSettings | None = None,
    *,
    style_id: str = "e_language_import",
    style_name: str = "易语言导入",
    style_file: str = "",
) -> EditorSettings:
    if len(values) < 58:
        raise ValueError("易语言配色文件缺少必需颜色项")
    current = base or EditorSettings.defaults()
    mapped = current.to_dict()
    mapped.update({
        "style_id": style_id,
        "style_name": style_name,
        "style_file": style_file,
        "e_language_palette": ",".join(str(value) for value in values),
        "keyword_color": _rgb(values[16]),  # 语言关键字沿用流程控制色，避免与普通文本同色。
        "library_type_color": _rgb(values[42]),
    })
    for index, field in _IMPORT_FIELDS.items():
        # values[0] 是格式标识，因此 CLR 第 N 色对应 values[N + 1]。
        if index + 1 < len(values):
            mapped[field] = _rgb(values[index + 1])
    # 早期文件没有局部变量、程序集变量和参数引用色，回退到通用定义名颜色。
    for index, field in ((61, "assembly_color"), (62, "local_variable_color"), (63, "parameter_color")):
        if index + 1 >= len(values):
            mapped[field] = _rgb(values[41])
    mapped.update({
        "system_function_color": mapped["function_color"],
        "user_function_color": mapped["function_color"],
        "library_function_color": mapped["function_color"],
        "library_type_color": mapped["user_type_color"],
    })
    background = str(mapped["editor_background"])
    foreground = str(mapped["editor_foreground"])
    flow = str(mapped["flow_command_color"])
    gutter_background = str(mapped["line_number_background"])
    table_background = str(mapped["table_background"])
    table_foreground = str(mapped["table_foreground"])
    mapped.update({
        "text_color": foreground,
        "cursor_color": foreground,
        "line_number_foreground": _mix(gutter_background, foreground, 0.58),
        "current_line_background": _mix(background, foreground, 0.045),
        "selection_background": _mix(background, flow, 0.38),
        "selection_foreground": foreground,
        "table_selection_background": _mix(table_background, flow, 0.28),
        "table_selection_foreground": table_foreground,
    })
    if str(mapped["selection_background"]).lower() == background.lower():
        mapped["selection_background"] = _mix(background, foreground, 0.18)
    return EditorSettings.from_mapping(mapped)


def e_language_palette_from_settings(settings: EditorSettings) -> tuple[int, ...]:
    normalized = settings.normalized()
    palette = list(parse_palette_text(normalized.e_language_palette))
    if len(palette) < 58:
        palette = list(DEFAULT_E_LANGUAGE_PALETTE)
    # 以导入色表重建基线，只回写用户实际修改的 SuLang 字段。这样原样导入再导出
    # 不会因 SuLang 合并了部分语义色而破坏易语言独有的定义名、分表或属性表颜色。
    baseline = settings_from_e_language_palette(tuple(palette), base=normalized).to_dict()
    values = normalized.to_dict()
    for index, field in _EXPORT_FIELDS.items():
        if index + 1 < len(palette) and str(values[field]).casefold() != str(baseline[field]).casefold():
            palette[index + 1] = _color_int(str(values[field]))
    return tuple(palette)


@dataclass(frozen=True, slots=True)
class PropertyGridColors:
    """属性栏实际使用的易语言属性表颜色，而非代码声明表颜色。"""

    table_background: str
    table_foreground: str
    table_grid: str
    table_header_background: str
    table_header_foreground: str
    table_selection_background: str
    table_selection_foreground: str
    disabled_foreground: str
    selection_disabled_foreground: str


def e_language_property_grid_colors(settings: EditorSettings) -> PropertyGridColors:
    """读取 CLR 48～56 号属性表项；无 CLR 时回退到通用表格色。"""
    normalized = settings.normalized()
    palette = parse_palette_text(normalized.e_language_palette)
    values = {
        "table_grid": normalized.table_grid,
        "table_header_foreground": normalized.table_header_foreground,
        "table_header_background": normalized.table_header_background,
        "table_foreground": normalized.table_foreground,
        "table_background": normalized.table_background,
        "table_selection_foreground": normalized.table_selection_foreground,
        "table_selection_background": normalized.table_selection_background,
    }
    disabled = _mix(normalized.table_foreground, normalized.table_background, 0.42)
    selection_disabled = _mix(
        normalized.table_selection_foreground, normalized.table_selection_background, 0.42
    )
    if 56 + 1 < len(palette):
        indices = {
            "table_grid": 48,
            "table_header_foreground": 49,
            "table_header_background": 50,
            "table_foreground": 51,
            "table_background": 52,
            "table_selection_foreground": 53,
            "table_selection_background": 54,
        }
        for field, index in indices.items():
            values[field] = _rgb(palette[index + 1])
        disabled = _rgb(palette[55 + 1])
        selection_disabled = _rgb(palette[56 + 1])
    return PropertyGridColors(**values, disabled_foreground=disabled,
                              selection_disabled_foreground=selection_disabled)


def settings_for_e_language_table(settings: EditorSettings, section: str) -> EditorSettings:
    """保留易语言分表底色；用户修改通用表格色后则以 SuLang 设置为准。"""
    normalized = settings.normalized()
    palette = parse_palette_text(normalized.e_language_palette)
    indices = {
        "assembly": (6, 7),
        "assembly_variables": (6, 7),
        "declaration": (8, 9),
        "parameters": (10, 11),
        "variables": (10, 11),
    }.get(section)
    if indices is None or max(indices) + 1 >= len(palette):
        return normalized
    baseline = settings_from_e_language_palette(palette, base=normalized)
    values = normalized.to_dict()
    for field, index in zip(("table_header_background", "table_background"), indices, strict=True):
        if str(values[field]).casefold() == str(getattr(baseline, field)).casefold():
            values[field] = _rgb(palette[index + 1])
    return EditorSettings.from_mapping(values)



def write_e_language_palette(path: str | Path, settings: EditorSettings) -> None:
    values = e_language_palette_from_settings(settings)
    Path(path).write_bytes(struct.pack(f"<{len(values)}I", *values))


def settings_with_e_language_palette(settings: EditorSettings, palette: tuple[int, ...]) -> EditorSettings:
    """更新内部色表副本，不改变当前显示颜色。"""
    return replace(settings, e_language_palette=",".join(str(value) for value in palette)).normalized()
