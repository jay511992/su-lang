"""轻量级中文拼音索引。

支持库和 IDE 不强制依赖第三方拼音包。若环境安装了 ``pypinyin``，优先使用
完整拼音；否则使用项目常用 SuLang 词汇的内置映射，并提供首字母检索。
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


def _fallback_pinyin(text: str) -> list[str]:
    return [_PINYIN.get(char, char.lower()) if "\u4e00" <= char <= "\u9fff" else char.lower() for char in text]


def to_pinyin(text: str) -> str:
    """返回无声调、无空格的完整拼音。"""
    if not text:
        return ""
    if lazy_pinyin is not None:
        return "".join(lazy_pinyin(text, style=Style.NORMAL, errors="default")).casefold()
    return "".join(_fallback_pinyin(text))


def pinyin_initials(text: str) -> str:
    """返回拼音首字母，英文标识符保留其字母。"""
    if not text:
        return ""
    if lazy_pinyin is not None:
        syllables = lazy_pinyin(text, style=Style.NORMAL, errors="default")
    else:
        syllables = _fallback_pinyin(text)
    return "".join(item[0] for item in syllables if item).casefold()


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
