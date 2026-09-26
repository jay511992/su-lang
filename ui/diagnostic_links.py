"""解析构建日志中的源码位置和可打开文件路径。"""

from __future__ import annotations

import re
from dataclasses import dataclass

_SUFFIX = r"(?:su|cpp|cc|cxx|c|hpp|hh|h|py|txt|log)"
_FILE = rf"(?:[A-Za-z]:[\\/]|(?:\.{1,2})?[\\/])[^\r\n:<>|\"']+?\.{_SUFFIX}|[^\s:\r\n<>|\"']+?\.{_SUFFIX}"
_LOCATION = re.compile(rf"(?P<path>{_FILE}):(?P<line>\d+)(?::(?P<column>\d+))?", re.IGNORECASE)
_MSVC_LOCATION = re.compile(
    rf"(?P<path>{_FILE})\((?P<line>\d+)(?:,(?P<column>\d+))?\)", re.IGNORECASE,
)
_PATH = re.compile(rf"(?P<path>{_FILE})(?=$|[\s:，；）\]])", re.IGNORECASE)
_CHINESE_LINE = re.compile(
    rf"(?P<path>{_FILE})\s*(?:第\s*)?(?P<line>\d+)\s*行", re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class DiagnosticLink:
    path: str
    line: int
    column: int
    start: int
    end: int


def diagnostic_link(text: str, column: int, *, entire_line: bool = False) -> DiagnosticLink | None:
    """错误行任意处可跳定位；无行号时只在单击路径文字时打开文件。"""
    for match in (*_LOCATION.finditer(text), *_MSVC_LOCATION.finditer(text)):
        if entire_line or match.start() <= column < match.end():
            return DiagnosticLink(
                match.group("path"),
                max(1, int(match.group("line"))),
                max(1, int(match.group("column") or 1)),
                *match.span(),
            )
    for match in _CHINESE_LINE.finditer(text):
        if entire_line or match.start() <= column < match.end():
            return DiagnosticLink(match.group("path"), max(1, int(match.group("line"))), 1, *match.span())
    for match in _PATH.finditer(text):
        if match.start() <= column < match.end():
            return DiagnosticLink(match.group("path"), 1, 1, *match.span())
    return None
