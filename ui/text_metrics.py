"""正文、表格及候选列表共用的中英文混排字体度量。"""

from collections import OrderedDict
from math import ceil

from PySide6.QtGui import QFont, QFontMetricsF, QTextLayout

_HEIGHT_CACHE: OrderedDict[str, int] = OrderedDict()


def mixed_text_height(font: QFont) -> int:
    """包含中文回退字体的统一行高，避免按内容变化或反复整形文字。"""
    key = font.key()
    if key in _HEIGHT_CACHE:
        _HEIGHT_CACHE.move_to_end(key)
        return _HEIGHT_CACHE[key]
    sample = QTextLayout("Ag0123中文测试", font)
    sample.beginLayout()
    line = sample.createLine()
    line.setLeadingIncluded(True)
    line.setLineWidth(100000)
    height = ceil(max(line.height(), QFontMetricsF(font).height()))
    sample.endLayout()
    _HEIGHT_CACHE[key] = height
    if len(_HEIGHT_CACHE) > 128:
        _HEIGHT_CACHE.popitem(last=False)
    return height
