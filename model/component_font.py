"""界面组件字体的中文成员、C++ 字段和工程属性映射。"""

from typing import Final

FONT_CPP_TYPE: Final = "SuDuiFont"
FONT_TYPE_NAME: Final = "字体"
FONT_MEMBERS: Final = {
    "角度": ("angle", "font_angle", "整数型"),
    "加粗": ("bold", "font_bold", "逻辑型"),
    "倾斜": ("italic", "font_italic", "逻辑型"),
    "删除线": ("strike_out", "font_strike_out", "逻辑型"),
    "下划线": ("underline", "font_underline", "逻辑型"),
    "字体大小": ("point_size", "font_size", "整数型"),
    "字体名称": ("family", "font_family", "文本型"),
}
