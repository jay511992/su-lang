"""窗体光标资源使用 Base64 持久化，保留易工程字节集的原始内容。"""

from __future__ import annotations

import base64
import struct

CURSOR_PROPERTY = "mouse_pointer"
CURSOR_CHOICES = (
    "默认型", "标准箭头型", "十字型", "文本编辑型", "沙漏型", "箭头及问号型", "箭头及沙漏型",
    "禁止符型", "四向箭头型", "北<->东箭头型", "北<->南箭头型", "北<->西箭头型", "西<->东箭头型",
    "向上箭头型", "手型", "自定义型",
)
CUSTOM_CURSOR_INDEX = len(CURSOR_CHOICES) - 1


def system_cursor_index(data: bytes) -> int | None:
    """易语言将内置指针编号存为 4 字节整数，空字节集使用默认型。"""
    if not data:
        return 0
    if len(data) == 4:
        index = int.from_bytes(data, "little")
        if index < CUSTOM_CURSOR_INDEX:
            return index
    return None


def encode_system_cursor(index: int) -> str:
    if not 0 <= index < CUSTOM_CURSOR_INDEX:
        raise ValueError("无效的内置鼠标指针编号")
    return base64.b64encode(index.to_bytes(4, "little")).decode("ascii") if index else ""


def decode_cursor_data(value: object) -> bytes:
    """读取保存于窗体的字节集，空值表示使用默认光标。"""
    if not isinstance(value, str):
        return b""
    try:
        return base64.b64decode(value, validate=True)
    except ValueError:
        return b""


def cursor_preview_image(data: bytes) -> tuple[bytes, int, int] | None:
    """将 CUR 条目或易工程位图资源转成 Qt 可以解码的 ICO。"""
    if len(data) < 16:
        return None
    reserved, kind, count = struct.unpack_from("<HHH", data)
    if reserved == 0 and kind in {1, 2}:
        if not count or 6 + 16 * count > len(data):
            return None
        if kind == 1:
            return data, -1, -1
        for index in range(count):
            width, height, colors, _, x, y, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
            if size and 6 + 16 * count <= offset <= len(data) - size:
                if x >= (width or 256) or y >= (height or 256):
                    continue
                entry = struct.pack("<HHHBBBBHHII", 0, 1, 1, width, height, colors, 0, 1, 0, size, 22)
                return entry + data[offset:offset + size], x, y
        return None

    if image := _dib_preview(data, -1, -1):
        return image
    if len(data) >= 20:
        return _dib_preview(data[4:], *struct.unpack_from("<HH", data))
    return None


def _dib_preview(data: bytes, x: int, y: int) -> tuple[bytes, int, int] | None:
    header, width, height, planes, bits = struct.unpack_from("<IiiHH", data)
    if header not in {40, 52, 56, 108, 124} or header > len(data) or not 0 < width <= 256:
        return None
    if not 0 < height <= 512 or height % 2 or planes != 1:
        return None
    if x >= width or y >= height // 2:
        return None
    entry = struct.pack("<HHHBBBBHHII", 0, 1, 1, width % 256, height // 2 % 256, 0, 0, planes, bits, len(data), 22)
    return entry + data, x, y
