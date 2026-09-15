"""编辑器流程装饰纯几何规则测试。"""

from __future__ import annotations

import pytest

from ui.editor_geometry import (
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    connector_segments,
    flow_lane_x,
    fold_marker_segments,
)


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


def test_connector_segments_include_a_fixed_length_right_arrow():
    segments = connector_segments(10, 20, arrow=True)
    tip = 10 + FLOW_CONNECTOR_LENGTH

    assert segments == (
        (10, 20, tip, 20),
        (tip - 3, 17, tip, 20),
        (tip - 3, 23, tip, 20),
    )


@pytest.mark.parametrize(
    ("arrow", "show_arrows"),
    [(False, True), (False, False), (True, False)],
)
def test_connector_segments_can_omit_arrow_heads(arrow, show_arrows):
    assert connector_segments(4, 7, arrow=arrow, show_arrows=show_arrows) == (
        (4, 7, 4 + FLOW_CONNECTOR_LENGTH, 7),
    )


def test_fold_marker_segments_distinguish_collapsed_and_expanded_states():
    assert fold_marker_segments(20, 10, collapsed=True) == (
        (13, 6, 17, 10),
        (17, 10, 13, 14),
    )
    assert fold_marker_segments(20, 10, collapsed=False) == (
        (12, 8, 16, 12),
        (16, 12, 20, 8),
    )
