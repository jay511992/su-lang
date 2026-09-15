"""编辑器流程线与折叠标记使用的纯几何计算。"""

from __future__ import annotations

from collections.abc import Sequence

LineSegment = tuple[int, int, int, int]

FLOW_CONNECTOR_LENGTH = 6
FLOW_TEXT_GAP = 8
FLOW_LANE_OFFSET = FLOW_CONNECTOR_LENGTH + FLOW_TEXT_GAP


def flow_lane_x(text_origin: int, visual_indent: float, space_width: float) -> int:
    """计算流程轨道在正文坐标系中的横坐标。"""
    return round(text_origin + max(0.0, visual_indent) * max(0.0, space_width) - FLOW_LANE_OFFSET)


def connector_segments(
    x: int,
    y: int,
    *,
    arrow: bool,
    show_arrows: bool = True,
) -> Sequence[LineSegment]:
    """返回流程短连接及可选右向箭头的线段。"""
    tip = x + FLOW_CONNECTOR_LENGTH
    segments: list[LineSegment] = [(x, y, tip, y)]
    if arrow and show_arrows:
        segments.extend(((tip - 3, y - 3, tip, y), (tip - 3, y + 3, tip, y)))
    return tuple(segments)


def fold_marker_segments(right: int, middle: int, *, collapsed: bool) -> tuple[LineSegment, LineSegment]:
    """返回展开或折叠标记的两条线段。"""
    if collapsed:
        return (
            (right - 7, middle - 4, right - 3, middle),
            (right - 3, middle, right - 7, middle + 4),
        )
    return (
        (right - 8, middle - 2, right - 4, middle + 2),
        (right - 4, middle + 2, right, middle - 2),
    )
