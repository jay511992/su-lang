"""编辑器流程线与折叠标记使用的纯几何计算。"""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt

LineSegment = tuple[int, int, int, int]
PointF = tuple[float, float]

# 当前行边框画在文字矩形外侧；嵌入布局也必须为这部分像素留出空间。
CURRENT_LINE_BORDER_WIDTH = 2

# 流程绘制关键参数（单位：px）。修改连接线或留白时，必须同步理解下面的
# 层级步进：每深入一层，文字向右移动 FLOW_LANE_OFFSET，轨道则对齐上一层文字。
# 横向连接线长度：从竖向轨道延伸到箭头/文字方向的基础距离。
FLOW_CONNECTOR_LENGTH = 17
# 连接线末端到判断文字首字符之间的安全留白，避免线头贴字。
FLOW_TEXT_GAP = 5
# 单层视觉缩进：连接线长度 + 文字留白，当前为 17 + 5 = 22px。
FLOW_LANE_OFFSET = FLOW_CONNECTOR_LENGTH + FLOW_TEXT_GAP
# 实心箭头三条边的统一长度；否则和结束箭头共用同一个正三角形。
FLOW_ARROW_LENGTH = 6
# 正三角形底边半长与行进方向高度。
FLOW_ARROW_HALF_HEIGHT = FLOW_ARROW_LENGTH / 2
FLOW_ARROW_ALTITUDE = FLOW_ARROW_LENGTH * sqrt(3) / 2
# “如果结束”横线中心的出口纵线长度，只从交点向下绘制。
# 20px 可以明确跨出当前代码行，避免半行长度在界面中几乎不可见。
FLOW_END_STEM_LENGTH = 20
# 结束节点出口纵线相对主流程轨道的横向偏移。
FLOW_END_STEM_X_OFFSET = 10
# 结束纵向线从“否则”行中心向上回溯的像素距离。
FLOW_END_STEM_START_BACKTRACK = 20
LINE_NUMBER_EXTRA_PADDING = 3
# 行号栏与代码正文之间的缓冲宽度。共享行号栏和普通编辑器统一使用，
# 避免数字/折叠标记贴近正文，也为当前行整行背景保留清晰分界。
LINE_NUMBER_TRAILING_PADDING = 8
_GUTTER_REFERENCE_FONT_HEIGHT = 13


@dataclass(frozen=True)
class GutterMetrics:
    """行号栏三列使用的自适应尺寸。"""

    slot_width: int
    item_padding: int
    breakpoint_diameter: int
    fold_marker_size: int
    pen_width: int


@dataclass(frozen=True)
class FlowConnectorGeometry:
    """流程横向连接线及其可选实心箭头几何。"""

    shaft: LineSegment
    arrow: tuple[PointF, ...] = ()
    # “如果结束”在横线中心穿过的纵向流程线；其他连接不设置。
    stem: LineSegment | None = None
    # 结束节点纵线末端的向下实心箭头。
    down_arrow: tuple[PointF, ...] = ()


def gutter_metrics(font_height: int) -> GutterMetrics:
    """根据字体像素高度计算断点、行号和折叠列的统一尺寸。"""
    # 图标采用平方根缩放，既能明确跟随字号，也避免 18pt、36pt 时
    # 行号栏按字体高度线性膨胀。项目间距从紧凑的 3px 基准缓慢增长。
    font_scale = max(0.6, max(1, int(font_height)) / _GUTTER_REFERENCE_FONT_HEIGHT)
    scale = font_scale ** 0.5
    breakpoint_diameter = max(8, round(9 * scale))
    # 加减号强制使用偶数边长，中心点到上下左右端点的距离完全一致。
    fold_marker_size = 2 * max(4, round(4 * scale))
    # 三个项目的左右均保留相同间距，断点列和折叠列使用相同槽宽。
    item_padding = max(LINE_NUMBER_EXTRA_PADDING, round(LINE_NUMBER_EXTRA_PADDING * scale))
    slot_width = max(breakpoint_diameter, fold_marker_size) + 2 * item_padding
    return GutterMetrics(
        slot_width=slot_width,
        item_padding=item_padding,
        breakpoint_diameter=breakpoint_diameter,
        fold_marker_size=fold_marker_size,
        pen_width=1,
    )


def flow_lane_x(text_origin: int, visual_indent: float, space_width: float) -> int:
    """计算流程轨道在正文坐标系中的横坐标。"""
    return round(text_origin + max(0.0, visual_indent) * max(0.0, space_width) - FLOW_LANE_OFFSET)


def flow_lane_x_for_level(text_origin: int, visual_level: int) -> int:
    """按语义层级计算轨道位置，使内层轨道严格对齐外层文字。"""
    return int(text_origin) + (int(visual_level) - 1) * FLOW_LANE_OFFSET


def connector_geometry(
    x: int,
    y: int,
    *,
    arrow: bool,
    show_arrows: bool = True,
    tip: int | None = None,
    stem_from: int | None = None,
    stem_to: int | None = None,
    down_arrow_to: int | None = None,
    stem_x: int | None = None,
) -> FlowConnectorGeometry:
    """返回流程短连接、可选右向箭头及结束节点下行线的几何。

    ``stem_from`` 保留为旧调用方的兼容参数；新绘制规则始终从横线中心
    向下开始，不允许纵线向上越过连接中心。``stem_to`` 只控制纵线终点，
    ``down_arrow_to`` 单独控制向下箭头尖端，避免箭头占用纵线长度。
    """
    minimum_tip = x + FLOW_CONNECTOR_LENGTH
    tip_x = minimum_tip if tip is None else max(minimum_tip, int(tip))
    shaft_tip = tip_x
    points: tuple[PointF, ...] = ()
    if arrow and show_arrows:
        # tip_x 表示箭头最右侧的目标像素；QPolygonF 的右边界本身不
        # 覆盖该像素，因此尖端边界右移 1px，保持固定可见宽度。
        arrow_tip = tip_x + 1.0
        base_x = max(float(x), arrow_tip - FLOW_ARROW_ALTITUDE)
        # 1px 横线落在整数像素行上，其视觉中心位于 y + 0.5。箭头也
        # 围绕这个半像素中心对称，才能真正覆盖上下各 3 行；整数顶点
        # 会少画最下面一行，并让尖端之后露出一截横线。
        points = (
            (arrow_tip, y + 0.5),
            (base_x, y + 0.5 - FLOW_ARROW_HALF_HEIGHT),
            (base_x, y + 0.5 + FLOW_ARROW_HALF_HEIGHT),
        )
        # 横线只接入三角形基部。继续画到尖端会从抗锯齿三角形中穿出，
        # 在截图中形成额外的两像素“针尖”。
        shaft_tip = round(base_x)
    stem = None
    down_points: tuple[PointF, ...] = ()
    stem_top = y if stem_from is None else max(y, int(stem_from))
    stem_end = y if stem_to is None else int(stem_to)
    if stem_end > stem_top:
        # 纵线位于完整横向连接（轨道到箭头尖端）的正中，而不是仅按
        # 箭头前方的横线计算；这样箭头宽度变化不会让 T 形节点偏心。
        # 结束纵线取横向有效线段中心；箭头三角形不计入中心计算，
        # 避免箭头宽度把纵线向右推偏。
        effective_tip = shaft_tip if arrow and show_arrows else tip_x
        stem_position = int(stem_x) if stem_x is not None else round((x + effective_tip) / 2)
        stem = (stem_position, stem_top, stem_position, stem_end)
        arrow_tip = stem_end if down_arrow_to is None else int(down_arrow_to)
        if show_arrows and arrow_tip > stem_end:
            # 纵向尾部箭头是普通右向箭头顺时针旋转 90° 后的同一几何：
            # down_arrow_to 与普通箭头的 tip 一样表示最后一个可见尖端像素，
            # 多出的 1px 顶点用于 Qt 半开边界栅格化。
            arrow_tip_y = float(arrow_tip + 1)
            arrow_center_x = stem_position + 0.5
            arrow_base_y = arrow_tip_y - FLOW_ARROW_ALTITUDE
            arrow_half_base = FLOW_ARROW_HALF_HEIGHT
            down_points = (
                (arrow_center_x, arrow_tip_y),
                (arrow_center_x - arrow_half_base, arrow_base_y),
                (arrow_center_x + arrow_half_base, arrow_base_y),
            )
    return FlowConnectorGeometry((x, y, shaft_tip, y), points, stem, down_points)


def collapsed_flow_arrow_geometry(x: int, y: int) -> tuple[tuple[PointF, ...], ...]:
    """返回流程收起状态的双右箭头几何。"""
    arrow_tips = (
        x + FLOW_CONNECTOR_LENGTH // 2,
        x + FLOW_CONNECTOR_LENGTH,
    )
    arrows = []
    for tip_x in arrow_tips:
        arrow_tip = tip_x + 1.0
        base_x = arrow_tip - FLOW_ARROW_ALTITUDE
        arrows.append((
            (arrow_tip, y + 0.5),
            (base_x, y + 0.5 - FLOW_ARROW_HALF_HEIGHT),
            (base_x, y + 0.5 + FLOW_ARROW_HALF_HEIGHT),
        ))
    return tuple(arrows)


def fold_marker_segments(
    right: int,
    middle: int,
    *,
    collapsed: bool,
    size: int = 8,
) -> tuple[LineSegment, ...]:
    """返回居中的加减号线段：收起为加号，展开为减号。"""
    half_size = max(2, int(size) // 2)
    center_x = right - half_size
    # Qt 单像素 FlatCap 线的右端和下端采用半开像素区间，需要补 1px
    # 才能让最终屏幕像素相对中心真正上下左右等长。
    horizontal = (center_x - half_size, middle, center_x + half_size + 1, middle)
    if collapsed:
        return horizontal, (center_x, middle - half_size, center_x, middle + half_size + 1)
    return (horizontal,)
