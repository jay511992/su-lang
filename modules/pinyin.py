"""轻量级中文拼音索引。

支持库和 IDE 不强制依赖第三方拼音包。若环境安装了 ``pypinyin``，优先使用
完整拼音；否则由内置词典提供准确全拼，并用 GBK 排序区间覆盖常用汉字首拼。
"""

from __future__ import annotations

import re

try:  # 可选增强，不作为 IDE 的必需依赖
    from pypinyin import Style, lazy_pinyin
except ImportError:  # pragma: no cover - 由运行环境决定
    Style = None
    lazy_pinyin = None


_PINYIN = {}
for _phrase, _syllables in {
    "如果": ("ruo", "guo"), "判断": ("pan", "duan"), "循环": ("xun", "huan"),
    "首": ("shou",), "尾": ("wei",), "计次": ("ji", "ci"), "变量": ("bian", "liang"),
    "到": ("dao",), "跳出": ("tiao", "chu"), "返回": ("fan", "hui"), "结束": ("jie", "shu"),
    "否则": ("fou", "ze"), "真": ("zhen",), "程序": ("cheng", "xu"), "调用": ("diao", "yong"),
    "信息框": ("xin", "xi", "kuang"), "程序集": ("cheng", "xu", "ji"), "子程序": ("zi", "cheng", "xu"),
    "参数": ("can", "shu"), "局部": ("ju", "bu"), "全局": ("quan", "ju"), "整数": ("zheng", "shu"),
    "小数": ("xiao", "shu"), "文本": ("wen", "ben"), "逻辑": ("luo", "ji"), "无": ("wu",),
    "通用": ("tong", "yong"), "字节": ("zi", "jie"), "短": ("duan",), "长": ("chang",),
    "双": ("shuang",), "精度": ("jing", "du"), "类型": ("lei", "xing"), "测试": ("ce", "shi"),
    "支持": ("zhi", "chi"), "库": ("ku",), "函数": ("han", "shu"), "版本": ("ban", "ben"),
    "两数": ("liang", "shu"), "相加": ("xiang", "jia"), "获取": ("huo", "qu"), "启用": ("qi", "yong"),
}.items():
    for _char, _syllable in zip(_phrase, _syllables):
        _PINYIN[_char] = _syllable

# 多音字必须按完整词语确定读音，不能写回单字表影响“执行”等其他词。
_PHRASE_PINYIN: dict[str, tuple[str, ...]] = {
    "换行符": ("huan", "hang", "fu"),
}


# GBK 一级汉字按拼音顺序排列。这里保存每个声母区间的起始码，作为
# 未安装 pypinyin 时的通用首拼回退；项目内置词典仍负责提供准确全拼。
_GBK_INITIAL_RANGES: tuple[tuple[int, str], ...] = (
    (-20319, "a"), (-20283, "b"), (-19775, "c"), (-19218, "d"),
    (-18710, "e"), (-18526, "f"), (-18239, "g"), (-17922, "h"),
    (-17417, "j"), (-16474, "k"), (-16212, "l"), (-15640, "m"),
    (-15165, "n"), (-14922, "o"), (-14914, "p"), (-14630, "q"),
    (-14149, "r"), (-14090, "s"), (-13318, "t"), (-12838, "w"),
    (-12556, "x"), (-11847, "y"), (-11055, "z"),
)


def _gbk_initial(char: str) -> str:
    """用 GBK 排序区间返回常用汉字声母，无法识别时保留原字符。"""
    try:
        encoded = char.encode("gbk")
    except UnicodeEncodeError:
        return char.casefold()
    if len(encoded) != 2:
        return char.casefold()
    code = encoded[0] * 256 + encoded[1] - 65536
    initial = ""
    for start, value in _GBK_INITIAL_RANGES:
        if code < start:
            break
        initial = value
    return initial or char.casefold()


def _fallback_pinyin(text: str) -> list[str]:
    return [_PINYIN.get(char, char.lower()) if "\u4e00" <= char <= "\u9fff" else char.lower() for char in text]


def to_pinyin(text: str) -> str:
    """返回无声调、无空格的完整拼音。"""
    if not text:
        return ""
    if lazy_pinyin is not None:
        return "".join(lazy_pinyin(text, style=Style.NORMAL, errors="default")).casefold()
    if text in _PHRASE_PINYIN:
        return "".join(_PHRASE_PINYIN[text])
    return "".join(_fallback_pinyin(text))


def pinyin_initials(text: str) -> str:
    """返回拼音首字母，英文标识符保留其字母。"""
    if not text:
        return ""
    if lazy_pinyin is not None:
        syllables = lazy_pinyin(text, style=Style.NORMAL, errors="default")
        return "".join(item[0] for item in syllables if item).casefold()
    if text in _PHRASE_PINYIN:
        return "".join(item[0] for item in _PHRASE_PINYIN[text])
    return "".join(
        (_PINYIN[char][0] if char in _PINYIN else _gbk_initial(char))
        for char in text
    ).casefold()


def search_keys(*values: str) -> tuple[str, ...]:
    """构造补全检索键：原文、完整拼音、拼音首字母和紧凑英文名。"""
    keys: set[str] = set()
    for value in values:
        if not value:
            continue
        lowered = value.casefold()
        keys.update((lowered, to_pinyin(value), pinyin_initials(value)))
        compact = re.sub(r"[^a-z0-9]", "", lowered)
        if compact:
            keys.add(compact)
    return tuple(sorted(key for key in keys if key))
