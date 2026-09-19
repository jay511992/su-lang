"""编辑器流程装饰纯几何规则测试。"""

from __future__ import annotations

from math import dist

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_HALF_HEIGHT,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_END_STEM_LENGTH,
    FLOW_LANE_OFFSET,
    FLOW_TEXT_GAP,
    connector_geometry,
    flow_lane_x,
    flow_lane_x_for_level,
    fold_marker_segments,
    gutter_metrics,
)
from ui.editor_painting import paint_flow_connector


@pytest.mark.parametrize(
    ("origin", "indent", "space_width", "expected"),
    [
        (20, 0, 8.0, 20 - FLOW_LANE_OFFSET),
        (20, 2, 8.0, 36 - FLOW_LANE_OFFSET),
        (20, 1.5, 7.5, round(31.25 - FLOW_LANE_OFFSET)),
        (20, -2, 8.0, 20 - FLOW_LANE_OFFSET),
        (20, 2, -8.0, 20 - FLOW_LANE_OFFSET),
    ],
)
def test_flow_lane_x_uses_visual_indent_and_stable_offset(origin, indent, space_width, expected):
    assert flow_lane_x(origin, indent, space_width) == expected


@pytest.mark.parametrize(
    ("text_origin", "level", "expected"),
    [
        (80, 0, 80 - FLOW_LANE_OFFSET),
        (80, 1, 80),
        (80, 2, 80 + FLOW_LANE_OFFSET),
        (12, 5, 12 + 4 * FLOW_LANE_OFFSET),
    ],
)
def test_flow_lane_x_for_level_aligns_each_lane_with_parent_text(
    text_origin, level, expected
):
    """每一层轨道应落在上一层文字起点，且不受字体空格宽度影响。"""
    assert flow_lane_x_for_level(text_origin, level) == expected


def test_connector_geometry_includes_fixed_length_solid_right_arrow():
    geometry = connector_geometry(10, 20, arrow=True)
    tip = 10 + FLOW_CONNECTOR_LENGTH
    arrow_base = tip + 1 - FLOW_ARROW_ALTITUDE

    assert geometry.shaft == (10, 20, round(arrow_base), 20)
    assert geometry.arrow == (
        (tip + 1.0, 20.5),
        (arrow_base, 20.5 - FLOW_ARROW_HALF_HEIGHT),
        (arrow_base, 20.5 + FLOW_ARROW_HALF_HEIGHT),
    )
    # 参考界面需要明显的括号横臂，不能退回几乎不可见的短线。
    assert FLOW_CONNECTOR_LENGTH == 18
    assert FLOW_TEXT_GAP == 5
    assert FLOW_ARROW_LENGTH == 6
    assert FLOW_ARROW_ALTITUDE == pytest.approx(5.1961524227)
    assert all(
        dist(geometry.arrow[index], geometry.arrow[(index + 1) % 3])
        == pytest.approx(FLOW_ARROW_LENGTH)
        for index in range(3)
    )


@pytest.mark.parametrize(
    ("arrow", "show_arrows"),
    [(False, True), (False, False), (True, False)],
)
def test_connector_geometry_can_omit_arrow_heads(arrow, show_arrows):
    geometry = connector_geometry(4, 7, arrow=arrow, show_arrows=show_arrows)
    assert geometry.shaft == (4, 7, 4 + FLOW_CONNECTOR_LENGTH, 7)
    assert geometry.arrow == ()


def test_connector_geometry_keeps_minimum_length_for_nearby_text_boundary():
    """文字边界过近时也不能压扁连接线和实心箭头。"""
    geometry = connector_geometry(10, 20, tip=14, arrow=True)

    tip = 10 + FLOW_CONNECTOR_LENGTH
    assert geometry.shaft == (10, 20, round(tip + 1 - FLOW_ARROW_ALTITUDE), 20)
    assert geometry.arrow[0] == (tip + 1.0, 20.5)


def test_end_if_connector_adds_down_stem_at_horizontal_midpoint():
    """如果结束的纵线应从横线正中明确向下延伸。"""
    geometry = connector_geometry(
        10,
        20,
        arrow=True,
        stem_to=20 + FLOW_END_STEM_LENGTH,
        down_arrow_to=20 + FLOW_END_STEM_LENGTH + FLOW_ARROW_LENGTH,
    )

    tip = 10 + FLOW_CONNECTOR_LENGTH
    # 结束纵线中心排除右侧箭头宽度，只取有效横线段中心。
    midpoint = round((10 + round(tip + 1 - FLOW_ARROW_ALTITUDE)) / 2)
    stem_end = 20 + FLOW_END_STEM_LENGTH
    arrow_tip = stem_end + FLOW_ARROW_LENGTH
    arrow_base = arrow_tip + 1 - FLOW_ARROW_ALTITUDE
    assert geometry.stem == (midpoint, 20, midpoint, stem_end)
    assert geometry.down_arrow[0] == (
        float(midpoint) + 0.5,
        float(arrow_tip + 1),
    )
    assert geometry.down_arrow[1:] == (
        (
            float(midpoint) + 0.5 - FLOW_ARROW_HALF_HEIGHT,
            float(arrow_base),
        ),
        (
            float(midpoint) + 0.5 + FLOW_ARROW_HALF_HEIGHT,
            float(arrow_base),
        ),
    )


def test_end_if_connector_can_follow_main_lane_without_horizontal_shaft():
    """如果结束无横线时，出口纵线应沿主流程轨道继续向下。"""
    geometry = connector_geometry(
        10,
        20,
        arrow=False,
        stem_to=20 + FLOW_END_STEM_LENGTH,
        down_arrow_to=20 + FLOW_END_STEM_LENGTH + FLOW_ARROW_LENGTH,
        stem_x=10,
    )
    stem_end = 20 + FLOW_END_STEM_LENGTH
    arrow_tip = stem_end + FLOW_ARROW_LENGTH
    assert geometry.stem == (10, 20, 10, stem_end)
    assert geometry.down_arrow[0] == (10.5, float(arrow_tip + 1))


def test_end_if_down_arrow_is_regular_arrow_rotated_clockwise():
    """如果结束的尾部箭头应与普通箭头使用完全相同的长宽规则。"""
    right = connector_geometry(10, 20, arrow=True).arrow
    down = connector_geometry(
        10,
        20,
        arrow=False,
        stem_to=20 + FLOW_END_STEM_LENGTH,
        down_arrow_to=20 + FLOW_END_STEM_LENGTH + FLOW_ARROW_LENGTH,
        stem_x=14,
    ).down_arrow

    right_tip = right[0]
    down_tip = down[0]
    right_vectors = {
        (point[0] - right_tip[0], point[1] - right_tip[1])
        for point in right[1:]
    }
    down_vectors = {
        (point[0] - down_tip[0], point[1] - down_tip[1])
        for point in down[1:]
    }
    assert down_vectors == {(-dy, dx) for dx, dy in right_vectors}


def test_end_if_down_arrow_obeys_show_arrows_setting():
    """关闭流程箭头时，结束纵线延伸到目标位置且不保留三角形。"""
    geometry = connector_geometry(
        10,
        20,
        arrow=False,
        show_arrows=False,
        stem_to=20 + FLOW_END_STEM_LENGTH,
        down_arrow_to=20 + FLOW_END_STEM_LENGTH + FLOW_ARROW_LENGTH,
        stem_x=14,
    )
    assert geometry.stem == (14, 20, 14, 20 + FLOW_END_STEM_LENGTH)
    assert geometry.down_arrow == ()


def test_connector_omits_invalid_or_upward_stem():
    assert connector_geometry(10, 20, arrow=True).stem is None
    assert connector_geometry(10, 20, arrow=True, stem_to=20).stem is None
    assert connector_geometry(10, 20, arrow=True, stem_to=12).stem is None


def test_end_if_stem_and_down_arrow_have_independent_lengths():
    """结束纵线必须到目标位置，向下箭头从纵线末端单独绘制。"""
    geometry = connector_geometry(
        10,
        20,
        arrow=False,
        stem_to=42,
        down_arrow_to=42 + FLOW_ARROW_LENGTH,
        stem_x=14,
    )

    assert geometry.stem == (14, 20, 14, 42)
    assert geometry.down_arrow[1][1] == pytest.approx(
        42 + FLOW_ARROW_LENGTH + 1 - FLOW_ARROW_ALTITUDE
    )
    assert geometry.down_arrow[0][1] == float(42 + FLOW_ARROW_LENGTH + 1)


def test_solid_arrow_renders_as_equilateral_triangle_without_spike():
    """实心箭头应为三边等长的正三角形，横线不能从尖端穿出。"""
    color = QColor("#ffb000")
    image = QImage(48, 48, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    pen = QPen(color, 1)
    pen.setStyle(Qt.PenStyle.DashLine)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    painter.setPen(pen)
    geometry = connector_geometry(4, 20, arrow=True)
    paint_flow_connector(painter, geometry, color)
    painter.end()

    tip = 4 + FLOW_CONNECTOR_LENGTH
    arrow_base = round(tip + 1 - FLOW_ARROW_ALTITUDE)
    # 抗锯齿覆盖率也必须关于中间像素行完全对称。
    for offset in range(1, round(FLOW_ARROW_HALF_HEIGHT) + 1):
        upper = [image.pixelColor(x, 20 - offset).alpha() for x in range(arrow_base, tip + 1)]
        lower = [image.pixelColor(x, 20 + offset).alpha() for x in range(arrow_base, tip + 1)]
        # Qt 不同平台的抗锯齿舍入可能相差 1 个透明度单位，但几何
        # 覆盖范围和实心区域必须保持完全对称。
        assert all(abs(top - bottom) <= 1 for top, bottom in zip(upper, lower))
    visible_arrow = {
        (x, y)
        for y in range(image.height())
        for x in range(arrow_base, tip + 2)
        if image.pixelColor(x, y).alpha()
    }
    assert min(x for x, _y in visible_arrow) == arrow_base
    assert max(x for x, _y in visible_arrow) == tip
    assert min(y for _x, y in visible_arrow) >= 20 - round(FLOW_ARROW_HALF_HEIGHT)
    assert max(y for _x, y in visible_arrow) <= 20 + round(FLOW_ARROW_HALF_HEIGHT)
    assert image.pixelColor(tip + 1, 20).alpha() == 0


def test_fold_marker_segments_distinguish_collapsed_and_expanded_states():
    """收起显示四向等长加号，展开显示同宽减号。"""
    assert fold_marker_segments(20, 10, collapsed=True) == (
        (12, 10, 21, 10),
        (16, 6, 16, 15),
    )
    assert fold_marker_segments(20, 10, collapsed=False) == (
        (12, 10, 21, 10),
    )


def test_fold_marker_plus_and_minus_render_with_symmetric_thin_strokes():
    """加减号应使用对称单像素线，且只有收起状态包含竖线。"""
    color = QColor("#8c8c8c")

    def render(collapsed: bool) -> QImage:
        image = QImage(24, 24, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        pen = QPen(color, 1)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        for segment in fold_marker_segments(18, 12, collapsed=collapsed):
            painter.drawLine(*segment)
        painter.end()
        return image

    plus = render(True)
    minus = render(False)
    assert all(plus.pixelColor(x, 12) == color for x in range(10, 19))
    assert all(plus.pixelColor(14, y) == color for y in range(8, 17))
    assert all(minus.pixelColor(x, 12) == color for x in range(10, 19))
    assert minus.pixelColor(14, 8) != color
    assert all(minus.pixelColor(x, 11) != color for x in range(10, 19))
    # 中心点到上下左右四端的距离必须一致。
    colored = {
        (x, y)
        for y in range(plus.height())
        for x in range(plus.width())
        if plus.pixelColor(x, y) == color
    }
    assert min(x for x, _y in colored) == 10
    assert max(x for x, _y in colored) == 18
    assert min(y for _x, y in colored) == 8
    assert max(y for _x, y in colored) == 16


def test_gutter_metrics_scale_icons_slots_and_spacing_with_font():
    """三栏随字体缓和缩放，不能因大字号产生过宽间距。"""
    small = gutter_metrics(13)
    large = gutter_metrics(48)

    assert small.slot_width == small.breakpoint_diameter + 2 * small.item_padding
    assert large.slot_width == large.breakpoint_diameter + 2 * large.item_padding
    assert small.item_padding == 3
    assert small.slot_width == 15
    assert small.pen_width == large.pen_width == 1
    assert large.breakpoint_diameter > small.breakpoint_diameter
    assert large.fold_marker_size > small.fold_marker_size
    assert large.item_padding > small.item_padding
    assert large.slot_width > small.slot_width
    # 即使字体像素高度接近四倍，图标槽也应保持紧凑，不能线性膨胀。
    assert large.slot_width < 2 * small.slot_width
