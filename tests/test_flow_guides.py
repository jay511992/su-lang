"""流程布局、分支归属和实际 Qt 连线的定向回归。"""

from dataclasses import replace

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QTextCursor
from PySide6.QtWidgets import QApplication

from ui.code_editor import CodeEditor
from ui.editor_geometry import (
    FLOW_ARROW_ALTITUDE,
    FLOW_ARROW_LENGTH,
    FLOW_CONNECTOR_LENGTH,
    FLOW_LANE_OFFSET,
    collapsed_flow_arrow_geometry,
    flow_lane_x_for_level,
)
from ui.flow_guides import build_flow_guides, refresh_flow_guide_rows
from ui.table_code_editor import TableCodeEditor


@pytest.mark.parametrize("name", ["如果1", "如果2", "如果真1", "否则1", "如果结束2", "判断函数", "if_value", "while2"])
def test_flow_prefixed_names_are_ordinary_code(flow_editor, name):
    """整行载入的变量及函数调用不产生流程轨道，也不能隐藏为结构行。"""
    editor = flow_editor([name + " = 1", name + " ()"], embedded=True)
    assert all(row.role == "body" for row in editor._flow_layout.rows)
    assert not editor._flow_layout.depth
    assert not editor._structural_hidden_flow_rows
    assert editor.to_source_text() == name + " = 1\n" + name + " ()"
    image = _render_guides(editor)
    reference = QImage(image.size(), image.format())
    reference.fill(QColor("white"))
    assert image == reference


def test_finished_switch_does_not_leak_exit_lane_into_following_loop():
    layout = build_flow_guides([
        "判断(a)", "    A()", "判断(b)", "    B()", "判断尾()",
        "计次循环首(2)", "    C()", "计次循环尾()", "D()",
    ])
    assert layout.fold_ranges == {0: 4, 5: 7}
    assert all(not row.closing_lanes_before for row in layout.rows[5:])


@pytest.mark.parametrize("tail", ["", "判断尾()"])
def test_implicit_and_explicit_switch_exit_clear_branch_state(tail):
    lines = ["判断(a)", "    A()", "判断(b)", "    B()"]
    if tail:
        lines.append(tail)
    lines.extend(["C()", "如果(x)", "    D()", "如果结束()"])
    layout = build_flow_guides(lines)
    assert not layout.rows[-4].active_lanes
    assert all(not row.closing_lanes_before for row in layout.rows[-4:])


@pytest.mark.parametrize("head,tail", [
    ("计次循环首(2)", "计次循环尾()"),
    ("判断循环首(a)", "判断循环尾()"),
    ("循环判断首()", "循环判断尾(a)"),
    ("变量循环首(1, 3, 1, i)", "变量循环尾()"),
    ("如果(a)", "如果结束()"),
])
def test_optional_nested_switch_tail_does_not_swallow_parent_tail(head, tail):
    layout = build_flow_guides([head, "    判断(b)", "        A()", tail, "B()"])
    assert layout.fold_ranges == {1: 2, 0: 3}
    assert layout.rows[3].role == "tail"
    assert layout.rows[3].lane == layout.rows[0].lane
    assert not layout.rows[4].active_lanes


def test_outer_else_is_not_assigned_to_implicitly_closed_switch():
    layout = build_flow_guides([
        "如果(a)", "    判断(b)", "        A()", "否则()", "    B()", "如果结束()",
    ])
    assert layout.fold_ranges == {1: 2, 0: 5}
    assert layout.conditionals[0].branches == [(3, "否则")]
    assert layout.conditionals[1].branches == []
    assert layout.rows[3].lane == layout.rows[0].lane


def test_optional_inner_if_tail_does_not_swallow_outer_loop_tail():
    layout = build_flow_guides([
        "计次循环首(2)", "    如果(a)", "        A()", "计次循环尾()", "B()",
    ])
    assert layout.fold_ranges == {1: 2, 0: 3}
    assert layout.rows[3].role == "tail"
    assert layout.rows[3].lane == layout.rows[0].lane


def test_irregular_indentation_does_not_merge_nested_lanes():
    layout = build_flow_guides([
        "如果(a)", "        如果(b)", "         如果(c)", "             A()",
        "         如果结束()", "        如果结束()", "如果结束()",
    ])
    active = layout.rows[3].active_lanes
    assert len(active) == len(set(active)) == 3
    assert tuple(dict(layout.rows[3].lane_visual_levels).values()) == (0, 1, 2)
    assert layout.fold_ranges == {2: 4, 1: 5, 0: 6}


def test_indented_top_level_switch_branches_stay_in_one_chain():
    layout = build_flow_guides([
        "    判断(a)", "        A()", "    判断(b)", "        B()", "    判断尾()",
    ])
    assert layout.rows[2].role == "branch"
    assert layout.fold_ranges == {0: 4}


def test_blank_lines_between_switch_branches_preserve_chain():
    layout = build_flow_guides([
        "判断(a)", "    A()", "", "判断(b)", "    B()", "判断尾()",
    ])
    assert layout.rows[3].role == "branch"
    assert layout.fold_ranges == {0: 5}


@pytest.mark.parametrize("prefix,suffix", [
    ("/*", "*/"), ("#嵌入C开始", "#嵌入C结束"), (".嵌入C++ 开始", ".嵌入C++ 结束"),
])
def test_commands_in_comments_or_embedded_code_do_not_create_flows(prefix, suffix):
    layout = build_flow_guides([prefix, "如果(a)", "否则()", "如果结束()", suffix])
    assert not layout.fold_ranges
    assert all(row.role == "body" for row in layout.rows)


@pytest.mark.parametrize("source", ["否则()", "如果结束()", "判断尾()"])
def test_unmatched_structure_stays_editable(flow_editor, source):
    editor = flow_editor([source], embedded=True)
    assert editor.document().firstBlock().isVisible()
    assert editor._source_line_map.editor_to_source(0).edit_policy.value == "editable"


def test_unfinished_block_does_not_extend_into_trailing_blank_lines():
    layout = build_flow_guides(["如果(a)", "    A()", "否则()", "    B()", "", ""])
    assert layout.fold_ranges == {0: 3}
    assert all(not row.active_lanes and not row.closing_lanes_before for row in layout.rows[4:])


@pytest.fixture
def flow_editor(qtbot):
    editors = []

    def create(lines, *, embedded=False):
        editor = TableCodeEditor() if embedded else CodeEditor(show_flow_guides=True)
        if embedded:
            editor.set_external_line_number_area(True, 60)
        qtbot.addWidget(editor)
        editors.append(editor)
        editor.resize(850, 700)
        editor._flow_line_color = "#e31279"
        editor._flow_line_width = 1
        editor._flow_line_style = "solid"
        editor.setPlainText("\n".join(lines))
        editor.show()
        QApplication.processEvents()
        editor._refresh_flow_guides(immediate=True)
        return editor

    yield create
    for editor in editors:
        editor.stop_deferred_updates()


def _render_guides(editor, clip=None):
    """使用真实 QPainter 栅格化流程线，避免仅断言布局字段。"""
    image = QImage(editor.viewport().size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    try:
        if clip is not None:
            painter.setClipRect(clip)
        editor._paint_flow_guides(painter, clip or image.rect())
    finally:
        painter.end()
    return image


def _row_bounds(editor, number):
    block = editor.document().findBlockByNumber(number)
    top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    return top, top + round(editor.blockBoundingRect(block).height())


def _text_middle(editor, block):
    """按文字实际排版位置定位横向连线，不能使用默认字体行高。"""
    top = editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top()
    line = block.layout().lineAt(0)
    return round(top + line.y() + line.height() / 2)


def _row_pixel_middle(editor, block):
    """返回代码行像素区域的上方中心，避免偶数高度向底部偏一像素。"""
    top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    height = max(1, round(editor.blockBoundingRect(block).height()))
    return top + (height - 1) // 2


def _lane_x(editor, level, *, closing=False):
    origin = editor.cursorRect(QTextCursor(editor.document().firstBlock())).left()
    if editor._external_line_number_area:
        origin += FLOW_LANE_OFFSET
    return flow_lane_x_for_level(origin, level) + (
        round((FLOW_CONNECTOR_LENGTH - FLOW_ARROW_ALTITUDE) / 2) if closing else 0
    )


def _has_line(image, x, y):
    assert image.rect().contains(x, y)
    return image.pixelColor(x, y) != QColor("white")


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("font_size", [9, 14, 24])
@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
def test_collapsed_flow_draws_two_centered_right_arrows(
    flow_editor,
    embedded,
    font_size,
    spacing,
):
    """流程收起双箭头在不同字号和行距下始终位于整行中心。"""
    editor = flow_editor([
        "如果(a)", "    A()", "否则()", "    B()", "如果结束()", "C()",
    ], embedded=embedded)
    editor.apply_editor_settings(replace(
        editor.editor_settings,
        font_size=font_size,
        line_spacing=spacing,
    ))
    assert editor.toggle_flow_fold(0)
    QApplication.processEvents()

    image = _render_guides(editor)
    block = editor.document().firstBlock()
    middle = _row_pixel_middle(editor, block)
    x = _lane_x(editor, 0)
    arrows = collapsed_flow_arrow_geometry(x, middle)
    assert len(arrows) == 2
    for arrow in arrows:
        tip_x = round(arrow[0][0] - 1)
        base_x = round(arrow[1][0] + 1)
        assert _has_line(image, tip_x, middle)
        assert _has_line(image, base_x, middle - 2)
        assert _has_line(image, base_x, middle + 2)


def test_collapsed_flow_respects_hidden_arrow_setting(flow_editor):
    editor = flow_editor(["如果(a)", "    A()", "如果结束()"])
    editor.apply_editor_settings(replace(editor.editor_settings, flow_show_arrows=False))
    assert editor.toggle_flow_fold(0)
    QApplication.processEvents()

    image = _render_guides(editor)
    middle = _row_pixel_middle(editor, editor.document().firstBlock())
    x = _lane_x(editor, 0)
    for arrow in collapsed_flow_arrow_geometry(x, middle):
        tip_x = round(arrow[0][0] - 1)
        assert not _has_line(image, tip_x, middle)


@pytest.mark.parametrize("embedded", [False, True])
def test_parent_exit_line_crosses_nested_branch(flow_editor, embedded):
    editor = flow_editor([
        "如果(a)", "    A()", "否则()", "    如果(b)", "        B()",
        "    否则()", "        C()", "    如果结束()", "如果结束()", "D()",
    ], embedded=embedded)
    image = _render_guides(editor)
    target = editor.document().find("C()").blockNumber() if embedded else 5
    top, bottom = _row_bounds(editor, target)
    x = _lane_x(editor, 0, closing=True)
    assert all(_has_line(image, x, y) for y in range(top + 2, bottom - 2))


@pytest.mark.parametrize("head,branch,tail", [
    ("判断(a)", "判断(b)", "判断尾()"),
    ("如果(a)", "否则如果(b)", "如果结束()"),
])
def test_false_route_reaches_later_conditional_branches(flow_editor, head, branch, tail):
    editor = flow_editor([head, "    A()", branch, "    B()", branch, "    C()", tail])
    image = _render_guides(editor)
    top, bottom = _row_bounds(editor, 3)
    x = _lane_x(editor, 0)
    assert all(_has_line(image, x, y) for y in range(top + 2, bottom - 2))


def test_else_if_condition_remains_visible_and_editable(flow_editor):
    editor = flow_editor([
        "如果(a)", "    A()", "否则如果(b)", "    B()", "否则()", "    C()", "如果结束()",
    ], embedded=True)
    conditional = editor.document().find("否则如果").blockNumber()
    fallback = editor.document().find("否则()").blockNumber()
    assert editor.document().findBlockByNumber(conditional).isVisible()
    assert editor._source_line_map.visible_row(conditional) is not None
    assert not editor.document().findBlockByNumber(fallback).isVisible()


def test_empty_else_does_not_project_arrow_onto_following_code(flow_editor):
    editor = flow_editor(["如果(a)", "    A()", "否则()", "如果结束()", "B()"], embedded=True)
    image = _render_guides(editor)
    # 空分支现在自动保留一条正文，定位真正的块后语句而非旧物理行号。
    following = editor.document().find("B()").blockNumber()
    top, _ = _row_bounds(editor, following)
    middle = top + editor.fontMetrics().height() // 2
    assert not _has_line(image, _lane_x(editor, 0) + FLOW_CONNECTOR_LENGTH - 2, middle)


@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
def test_hidden_else_exit_starts_with_right_header(flow_editor, spacing):
    """隐藏否则的结束纵线头部保留向右横向连接，尾部不重复画横线。"""
    editor = flow_editor([
        "如果 ()", "    ", "    ", "否则", "    ", "    ",
        "    ", "    ", "    ", "如果结束",
    ], embedded=True)
    editor.apply_editor_settings(
        replace(editor.editor_settings, line_spacing=spacing, flow_line_style="solid")
    )
    QApplication.processEvents()
    branch = editor.document().find("否则").block()
    assert branch.isValid() and not branch.isVisible()
    previous = branch.previous()
    closing_start_y = _text_middle(editor, previous)
    x = _lane_x(editor, 0)
    closing_x = _lane_x(editor, 0, closing=True)
    image = _render_guides(editor)
    head_middle = _text_middle(editor, editor.document().find("如果").block())
    # 起始条件横线仍保留在“如果”头部；结束纵线另有自己的头部横线。
    assert _has_line(image, x + FLOW_CONNECTOR_LENGTH - 2, head_middle)
    # 结束纵线右侧的横线从纵线 X 坐标开始，向流程出口延伸。
    assert all(_has_line(image, px, closing_start_y)
               for px in range(closing_x, x + FLOW_CONNECTOR_LENGTH + 1))
    assert all(_has_line(image, closing_x, py)
               for py in range(closing_start_y, closing_start_y + 8))
    # 尾部保留纵线和向下箭头，不再复制头部横线。
    tail = editor.document().find("如果结束").block()
    tail_middle = _text_middle(editor, tail.previous())
    assert not _has_line(image, x + FLOW_CONNECTOR_LENGTH - 2, tail_middle)
    assert _has_line(image, closing_x, tail_middle + 4)
    assert _has_line(image, closing_x, tail_middle + 10)


@pytest.mark.parametrize("style", ["solid", "dash", "dot", "dash_dot"])
@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
def test_nested_fold_round_trip_and_partial_repaint(flow_editor, embedded, style, spacing):
    editor = flow_editor([
        "如果(a)", "    A()", "否则()", "    计次循环首(2)", "        B()",
        "    计次循环尾()", "    C()", "如果结束()", "D()",
    ], embedded=embedded)
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing, flow_line_style=style))
    QApplication.processEvents()
    source = editor.toPlainText()
    before = _render_guides(editor)
    inner = editor.document().find("计次循环首").blockNumber()
    inner_body = editor.document().find("B()").blockNumber()
    assert editor.toggle_flow_fold(inner)
    assert editor.toggle_flow_fold(0)
    assert editor.toggle_flow_fold(0)
    assert not editor.document().findBlockByNumber(inner_body).isVisible()
    assert editor.toggle_flow_fold(inner)
    QApplication.processEvents()
    assert editor.toPlainText() == source
    assert _render_guides(editor) == before
    top, bottom = _row_bounds(editor, editor.document().find("C()").blockNumber())
    clip = QRect(0, top + 1, before.width(), bottom - top - 2)
    assert _render_guides(editor, clip).copy(clip) == before.copy(clip)


@pytest.mark.parametrize("style", ["dash", "dot", "dash_dot"])
@pytest.mark.parametrize("width", [1, 2])
@pytest.mark.parametrize("spacing", [1.0, 2.0])
@pytest.mark.parametrize("nested", [False, True])
def test_hidden_else_tail_dashes_match_continuous_line(flow_editor, style, width, spacing, nested):
    """尾箭头上方的空隙须与单次纵线栅格一致，防止正文与尾投影叠成实线。"""
    lines = [".如果 ()", "", ".否则", "", "", "", ".如果结束"]
    if nested:
        lines = [".如果 (outer)", "    A()", ".否则"] + ["    " + line for line in lines] + [
            "    Z()", ".如果结束",
        ]
    editor = flow_editor(lines, embedded=True)
    editor.apply_editor_settings(replace(
        editor.editor_settings, line_spacing=spacing, flow_line_style=style, flow_line_width=width,
    ))
    QApplication.processEvents()
    tail = editor.document().find("如果结束").block()
    last_body = tail.previous()
    top, bottom = _row_bounds(editor, last_body.blockNumber())
    # 首尾留白会改变虚线相位；至少采样两行，避免窗口恰好只落在实线段。
    top = _row_bounds(editor, last_body.previous().blockNumber())[0]
    stem_end = round(bottom + FLOW_ARROW_LENGTH // 2 + 1 - FLOW_ARROW_ALTITUDE)
    x = _lane_x(editor, 1 if nested else 0, closing=True)
    actual = _render_guides(editor)
    expected = QImage(actual.size(), actual.format())
    expected.fill(QColor("white"))
    painter = QPainter(expected)
    pen = QPen(QColor(editor._flow_line_color))
    pen.setWidth(width)
    pen.setStyle({"dash": Qt.PenStyle.DashLine, "dot": Qt.PenStyle.DotLine,
                  "dash_dot": Qt.PenStyle.DashDotLine}[style])
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    painter.setPen(pen)
    # 从视口原点画一条连续参考线，避免复用被测分段实现。
    painter.drawLine(x, 0, x, stem_end)
    painter.end()
    checked = range(top + width + 1, stem_end - width)
    assert any(not _has_line(expected, x, y) for y in checked)
    assert [_has_line(actual, x, y) for y in checked] == [
        _has_line(expected, x, y) for y in checked
    ]
    clip = QRect(x - width, top + width + 1, width * 2 + 1, stem_end - top - width)
    assert _render_guides(editor, clip).copy(clip) == actual.copy(clip)


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
def test_if_without_else_has_connected_exit(flow_editor, embedded, spacing):
    editor = flow_editor(["如果(a)", "    A()", "如果结束()", "B()"], embedded=embedded)
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing, flow_line_style="solid"))
    QApplication.processEvents()
    image = _render_guides(editor)
    target = editor.document().find("A()" if embedded else "如果结束").block()
    middle = _text_middle(editor, target)
    x = _lane_x(editor, 0)
    assert _has_line(image, x + 3, middle)
    assert _has_line(image, x, middle - 2)


@pytest.mark.parametrize("explicit_tail", [False, True])
@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("style", ["solid", "dash", "dot", "dash_dot"])
@pytest.mark.parametrize("tail_name", ["如果真结束", "如果结束"])
def test_if_true_exit_arrow_stays_on_main_lane(flow_editor, explicit_tail, embedded, style, tail_name):
    """如果真头部横连、尾部同轨向下收口，块外代码不继承流程线。"""
    lines = [".如果真 (a)", "    A()", "    B()"]
    lines += ["." + tail_name] if explicit_tail else [""]
    lines += ["Z()"]
    editor = flow_editor(lines, embedded=embedded)
    editor.apply_editor_settings(replace(editor.editor_settings, flow_line_style=style))
    QApplication.processEvents()
    image = _render_guides(editor)
    x = max(FLOW_ARROW_LENGTH // 2, _lane_x(editor, 0))
    tail = editor.document().find(tail_name).block() if explicit_tail else editor.document().find("B()").block()
    target = tail.previous() if explicit_tail and embedded else tail
    _top, bottom = _row_bounds(editor, target.blockNumber())
    middle = _text_middle(editor, target)
    # 箭头基部左右两侧均有像素，不能只有主轨道的一条细线。
    assert _has_line(image, x - 2, bottom)
    assert _has_line(image, x + 2, bottom)
    assert not _has_line(image, x + FLOW_CONNECTOR_LENGTH - 2, middle)
    assert not _has_line(image, _lane_x(editor, 0, closing=True), bottom)
    outside = editor.document().find("Z()").block()
    assert not _has_line(image, x, _text_middle(editor, outside))
    assert editor._flow_layout.rows[tail.blockNumber()].true_flow_ends == (0,)
    clip = QRect(0, middle, image.width(), bottom - middle + FLOW_ARROW_LENGTH)
    partial = _render_guides(editor, clip)
    assert partial.copy(clip) == image.copy(clip)


def test_nested_if_true_has_independent_exit_arrows(flow_editor):
    editor = flow_editor([
        ".如果真 (outer)", "    .如果真 (inner)", "        A()",
        "    .如果结束", "    B()", ".如果结束", "Z()",
    ], embedded=True)
    image = _render_guides(editor)
    for level, text in [(1, "A()"), (0, "B()")]:
        number = editor.document().find(text).blockNumber()
        top, bottom = _row_bounds(editor, number)
        x = max(FLOW_ARROW_LENGTH // 2, _lane_x(editor, level))
        assert _has_line(image, x - 2, bottom)
        assert _has_line(image, x + 2, bottom)
        assert all(_has_line(image, x, y) for y in range(top + 1, bottom))
    # 内层收口不截断穿过它的外层主纵线。
    inner = editor.document().find("A()").blockNumber()
    top, bottom = _row_bounds(editor, inner)
    assert all(_has_line(image, max(FLOW_ARROW_LENGTH // 2, _lane_x(editor, 0)), y)
               for y in range(top + 1, bottom))
    before = image
    assert editor.toggle_flow_fold(0)
    assert editor.toggle_flow_fold(0)
    QApplication.processEvents()
    assert _render_guides(editor) == before


def test_if_true_inside_else_keeps_parent_exit(flow_editor):
    editor = flow_editor([
        ".如果 (outer)", "    A()", ".否则", "    .如果真 (inner)",
        "        B()", "    .如果结束", "    C()", ".如果结束", "Z()",
    ], embedded=True)
    image = _render_guides(editor)
    top, bottom = _row_bounds(editor, editor.document().find("B()").blockNumber())
    parent_x = _lane_x(editor, 0, closing=True)
    assert all(_has_line(image, parent_x, y) for y in range(top + 1, bottom))
    assert _has_line(image, _lane_x(editor, 1) - 2, bottom)
    assert _has_line(image, _lane_x(editor, 1) + 2, bottom)


def test_if_true_with_legacy_else_keeps_conditional_routes():
    """已有带否则的如果真保持分支路径，不强制套用单路出口。"""
    layout = build_flow_guides([
        ".如果真 (a)", "    A()", ".否则", "    B()", ".如果结束",
    ])
    assert all(not row.true_flow_lanes and not row.true_flow_ends for row in layout.rows)


@pytest.mark.parametrize("style", ["solid", "dash", "dot", "dash_dot"])
@pytest.mark.parametrize("nested", [False, True])
def test_judge_default_and_exit_match_if_flow_pixels(flow_editor, style, nested):
    """判断默认出口保持条件尾一致，判断分支自身只保留横向连接。"""
    source = [
        ".判断开始 (a)", "    A()", ".判断 (b)", "    B()",
        ".判断 (c)", "    C()", ".默认", "    D()", ".判断结束", "Z()",
    ]
    if nested:
        source = [".如果 (outer)", "    X()", ".否则"] + ["    " + line for line in source] + [
            ".如果结束", "Q()",
        ]
    equivalent = [line.replace("判断开始", "如果").replace("判断结束", "如果结束")
                  .replace(".判断 ", ".否则如果 ").replace(".默认", ".否则") for line in source]
    condition = flow_editor(equivalent, embedded=True)
    condition.apply_editor_settings(replace(condition.editor_settings, flow_line_style=style))
    judge = flow_editor(source, embedded=True)
    judge.apply_editor_settings(replace(judge.editor_settings, flow_line_style=style))
    QApplication.processEvents()
    image = _render_guides(judge)
    assert judge.toggle_flow_fold(0)
    assert judge.toggle_flow_fold(0)
    QApplication.processEvents()
    assert _render_guides(judge) == image
    top, bottom = _row_bounds(judge, judge.document().find("D()").blockNumber())
    clip = QRect(0, top + 1, image.width(), bottom - top + FLOW_ARROW_LENGTH)
    assert _render_guides(judge, clip).copy(clip) == image.copy(clip)
    # 判断条件分支不再与否则如果整图相同，但默认正文与结束出口保持一致。
    assert image.copy(clip) == _render_guides(condition).copy(clip)


@pytest.mark.parametrize("embedded", [False, True])
def test_judge_branch_draws_horizontal_arrow_without_vertical_stub(flow_editor, embedded):
    """判断分支只增加横向箭头，主纵线贯穿分支行且不生成偏移竖线。"""
    editor = flow_editor([
        ".判断开始 (a)", "    A()", ".判断 (b)", "    B()",
        ".默认", "    D()", ".判断结束",
    ], embedded=embedded)
    image = _render_guides(editor)
    branch = editor.document().find("判断 (b)").block()
    top, bottom = _row_bounds(editor, branch.blockNumber())
    middle = _text_middle(editor, branch)
    lane = _lane_x(editor, 0)
    assert _has_line(image, lane + FLOW_CONNECTOR_LENGTH - 2, middle)
    assert all(_has_line(image, lane, y) for y in range(top + 2, bottom - 1))
    # 分支不应在箭头基部再创建结束出口的偏移纵线。
    closing_x = _lane_x(editor, 0, closing=True)
    assert closing_x != lane
    assert not any(_has_line(image, closing_x, y)
                   for y in range(top + 2, bottom - 1) if abs(y - middle) > 1)


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("style", ["solid", "dash", "dot", "dash_dot"])
def test_judge_chain_has_one_continuous_lane_until_default(flow_editor, embedded, nested, style):
    """连续判断及正文共用主线；内层不建立第二条线，也不清除外层出口。"""
    source = [
        ".判断开始 (a)", "    .如果真 (inner)", "        .如果 (deep)",
        "            A()", "        .否则", "            Z()", "        .如果结束",
        "    .如果真结束", ".判断 (b)", "    B()", "", "",
        ".判断 (c)", "    C()", "", "", ".默认", "    D()", ".判断结束", "Q()",
    ]
    if nested:
        source = [".如果 (outer)", "    X()", ".否则"] + ["    " + line for line in source] + [".如果结束"]
    editor = flow_editor(source, embedded=embedded)
    editor.apply_editor_settings(replace(editor.editor_settings, flow_line_style=style))
    QApplication.processEvents()
    layout = editor._flow_layout
    start = next(i for i, row in enumerate(layout.rows) if row.command_key == "judge_start")
    default = next(i for i, row in enumerate(layout.rows) if row.command_key == "judge_default")
    lane = layout.rows[start].lane
    assert all(lane not in row.closing_lanes_before for row in layout.rows[start:default + 1])
    assert lane in layout.rows[default + 1].closing_lanes_before
    if nested:
        assert all(0 in row.closing_lanes_before for row in layout.rows[start:default + 1])

    image = _render_guides(editor)
    x = _lane_x(editor, int(nested))
    closing_x = _lane_x(editor, int(nested), closing=True)
    reference = QImage(image.size(), image.format())
    reference.fill(QColor("white"))
    painter = QPainter(reference)
    pen = QPen(QColor(editor._flow_line_color))
    pen.setWidth(1)
    pen.setStyle({"solid": Qt.PenStyle.SolidLine, "dash": Qt.PenStyle.DashLine,
                  "dot": Qt.PenStyle.DotLine, "dash_dot": Qt.PenStyle.DashDotLine}[style])
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    painter.setPen(pen)
    painter.drawLine(x, 0, x, image.height() - 1)
    if nested:
        parent_x = _lane_x(editor, 0, closing=True)
        painter.drawLine(parent_x, 0, parent_x, image.height() - 1)
    painter.end()
    first = next(i for i, row in enumerate(layout.rows) if row.role == "branch" and row.command_key == "switch")
    # 检查命令行和后续正文，不能仅断言分支行没有额外短线。
    for number in range(first, default - 1):
        block = editor.document().findBlockByNumber(number)
        top, bottom = _row_bounds(editor, number)
        middle = _text_middle(editor, block)
        for y in range(top + 2, bottom - 2):
            if layout.rows[number].role == "branch" and abs(y - middle) <= 1:
                continue
            assert _has_line(image, x, y) == _has_line(reference, x, y), (number, y)
            assert not _has_line(image, closing_x, y), (number, y)
            if nested:
                assert _has_line(image, parent_x, y) == _has_line(reference, parent_x, y)
    top, bottom = _row_bounds(editor, first)
    clip = QRect(0, top + 2, image.width(), bottom - top + 10)
    assert _render_guides(editor, clip).copy(clip) == image.copy(clip)
    assert editor.toggle_flow_fold(start)
    assert editor.toggle_flow_fold(start)
    QApplication.processEvents()
    assert _render_guides(editor) == image


@pytest.mark.parametrize("embedded", [False, True])
@pytest.mark.parametrize("spacing", [1.0, 1.5, 2.0])
def test_else_if_chain_without_final_else_has_connected_exit(flow_editor, embedded, spacing):
    editor = flow_editor([
        "如果(a)", "    A()", "否则如果(b)", "    B()", "如果结束()", "C()",
    ], embedded=embedded)
    editor.apply_editor_settings(replace(editor.editor_settings, line_spacing=spacing, flow_line_style="solid"))
    QApplication.processEvents()
    image = _render_guides(editor)
    target = editor.document().find("B()" if embedded else "如果结束").block()
    middle = _text_middle(editor, target)
    x = _lane_x(editor, 0)
    if embedded:
        # 隐藏的条件尾把出口横线投影到最初的“如果”头部；尾部只
        # 保留纵向汇合线和箭头，不能在最后一行重复绘制横线。
        head = editor.document().find("如果(a)").block()
        head_middle = _text_middle(editor, head)
        assert _has_line(image, x + 3, head_middle)
        assert not _has_line(image, x + 3, middle)
    else:
        assert _has_line(image, x + 3, middle)
    assert _has_line(image, x, middle - 2)


@pytest.mark.parametrize("outer", ["如果", "判断", "计次循环首", "判断循环首", "循环判断首", "变量循环首"])
@pytest.mark.parametrize("inner", ["如果", "判断", "计次循环首", "判断循环首", "循环判断首", "变量循环首"])
def test_balanced_nested_flow_matrix(outer, inner):
    tails = {
        "如果": "如果结束", "判断": "判断尾", "计次循环首": "计次循环尾",
        "判断循环首": "判断循环尾", "循环判断首": "循环判断尾", "变量循环首": "变量循环尾",
    }
    layout = build_flow_guides([
        f"{outer}(a)", f"    {inner}(b)", "        A()",
        f"    {tails[inner]}()", f"{tails[outer]}()", "B()",
    ])
    assert layout.fold_ranges == {1: 3, 0: 4}
    assert layout.rows[2].active_lanes == (0, 1)
    assert layout.rows[3].active_lanes == (0,)
    assert layout.rows[4].active_lanes == ()
    assert not layout.rows[5].closing_lanes_before


def test_plain_text_incremental_update_matches_full_layout():
    lines = ["如果(a)", "    A()", "否则()", "    B()", "如果结束()"]
    layout = build_flow_guides(lines)
    lines[3] = "    B(123)"
    assert refresh_flow_guide_rows(lines, layout, 3, 3)
    assert layout == build_flow_guides(lines)
