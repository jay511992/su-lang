from modules.flow_commands import FlowPaintType
from ui.flow_guides import build_flow_guides, refresh_flow_guide_rows


def test_rows_expose_stable_command_key_and_paint_type():
    layout = build_flow_guides([
        "如果（）", "    正文（）", "否则（）", "    假分支（）", "如果结束（）",
    ])

    assert [row.command_key for row in layout.rows] == [
        "if_start", "", "else", "", "if_end",
    ]
    assert layout.rows[0].paint_type is FlowPaintType.START
    assert layout.rows[2].paint_type is FlowPaintType.BRANCH
    assert layout.rows[4].paint_type is FlowPaintType.CONDITIONAL_TAIL


def test_nested_tail_keeps_its_head_lane_indent():
    """尾部在编辑中缩进未对齐时，仍沿用流程头的轨道位置。"""
    layout = build_flow_guides([
        "  如果（）", "      如果（）", "          内容", "  如果结束（）", "   如果结束（）",
    ])
    assert dict(layout.rows[3].lane_indents)[1] == 6
    assert dict(layout.rows[4].lane_indents)[0] == 2


def test_conditional_jumps_route_false_branch_and_exit_around_else():
    layout = build_flow_guides([
        "如果（）", "    成立代码（）", "否则（）", "    失败代码（）", "如果结束（）",
    ])
    assert [(jump.source, jump.target, jump.kind) for jump in layout.conditional_jumps] == [
        (0, 2, "false"), (0, 4, "exit"),
    ]
    assert {stroke.route for stroke in layout.rows[2].conditional_strokes} == {"false", "exit"}


def test_else_branch_caches_closing_lane_for_following_rows():
    """假分支正文应缓存右侧收束轨道，避免绘制时回扫前文。"""
    layout = build_flow_guides([
        "如果（）", "    成立代码（）", "否则（）", "    失败代码（）", "如果结束（）",
    ])
    assert layout.rows[2].closing_lanes_before == ()
    assert layout.rows[3].closing_lanes_before == (0,)
    assert layout.rows[4].closing_lanes_before == (0,)


def test_explicit_condition_chain_keeps_main_lane_and_branch_entries():
    """验证如果、否则如果、否则链共享主轨道且各分支正文有入口。"""
    layout = build_flow_guides([
        "如果（）",
        "    真分支（）",
        "否则如果（）",
        "    中间分支（）",
        "否则（）",
        "    假分支（）",
        "如果结束（）",
    ])

    assert [row.role for row in layout.rows] == [
        "start", "body", "branch", "body", "branch", "body", "tail",
    ]
    assert [row.active_lanes for row in layout.rows] == [
        (0,), (0,), (0,), (0,), (0,), (0,), (),
    ]
    assert layout.rows[1].entries == (0,)
    assert layout.rows[3].entries == (0,)
    assert layout.rows[5].entries == (0,)
    assert layout.rows[6].ends == [0]


def test_nested_explicit_condition_chains_use_independent_lanes():
    """验证嵌套条件链使用独立轨道并按尾部顺序收束。"""
    layout = build_flow_guides([
        "如果（）",
        "    如果（）",
        "        真分支（）",
        "    否则如果（）",
        "        中间分支（）",
        "    否则（）",
        "        假分支（）",
        "    如果结束（）",
        "如果结束（）",
    ])

    assert [row.lane for row in layout.rows if row.role == "start"] == [0, 1]
    assert layout.rows[2].active_lanes == (0, 1)
    assert layout.rows[3].lane == 1
    assert layout.rows[3].active_lanes == (0, 1)
    assert layout.rows[7].ends == [1]
    assert layout.rows[8].ends == [0]


def test_flow_guides_pair_nested_loop_and_branch():
    layout = build_flow_guides([
        ".如果（条件）",
        "    信息框（真）",
        "    否则（）",
        "    判断循环首（继续）",
        "        跳出循环（）",
        "    判断循环尾（）",
        "如果尾（）",
    ])

    assert layout.depth == 2
    assert layout.rows[0].role == "start"
    assert layout.rows[2].role == "branch"
    assert layout.rows[3].role == "start"
    assert layout.rows[5].role == "tail"
    assert layout.rows[5].ends == [1]
    assert layout.rows[6].role == "tail"
    assert layout.rows[6].ends == [0]
    assert layout.fold_ranges == {3: 5, 0: 6}


def test_flow_guides_lanes_follow_nested_source_indentation():
    layout = build_flow_guides([
        "判断循环首（）",
        "    如果（）",
        "        如果（）",
        "            信息框（）",
        "        如果结束（）",
        "    如果结束（）",
        "判断循环尾（）",
    ])

    assert [row.lane for row in layout.rows if row.role == "start"] == [0, 1, 2]
    assert layout.rows[3].active_lanes == (0, 1, 2)
    assert layout.rows[4].ends == [2]
    assert layout.rows[5].ends == [1]
    assert layout.rows[6].ends == [0]


def test_condition_flow_closes_on_dedent_without_explicit_tail():
    layout = build_flow_guides([
        "如果（）",
        "    条件为真代码（）",
        "正常代码行（）",
    ])

    assert layout.rows[1].entries == (0,)
    assert layout.rows[2].role == "body"
    assert layout.rows[2].continuations == (0,)


def test_flow_guides_ignore_comments_and_embedded_cpp():
    layout = build_flow_guides([
        "// 如果（不会开始）",
        "/* 判断循环首（也不会开始） */",
        "#嵌入C开始",
        "if (condition) {",
        "#嵌入C结束",
        ".判断循环首（条件）",
        ".判断循环尾（）",
    ])

    assert layout.rows[0].role == "body"
    assert layout.rows[2].role == "body"
    assert [row.in_embedded_code for row in layout.rows[2:5]] == [True, True, True]
    assert not layout.rows[5].in_embedded_code
    assert layout.rows[5].role == "start"
    assert layout.rows[6].role == "tail"


def test_plain_body_edit_can_reuse_existing_flow_layout():
    lines = ["如果（）", "    原内容", "如果结束（）"]
    layout = build_flow_guides(lines)
    lines[1] = "    新内容"

    assert refresh_flow_guide_rows(lines, layout, 1, 1)


def test_structural_edit_requires_full_flow_layout_rebuild():
    lines = ["如果（）", "    内容", "如果结束（）"]
    layout = build_flow_guides(lines)
    lines[1] = "    否则（）"

    assert not refresh_flow_guide_rows(lines, layout, 1, 1)


def test_embed_boundary_and_block_comment_edits_require_full_rebuild():
    embedded_lines = ["#嵌入C开始", "if (ready) {", "#嵌入C结束"]
    embedded_layout = build_flow_guides(embedded_lines)
    embedded_lines[0] = "普通代码"
    assert not refresh_flow_guide_rows(embedded_lines, embedded_layout, 0, 0)

    comment_lines = ["/* 注释开始", "如果（）", "*/"]
    comment_layout = build_flow_guides(comment_lines)
    comment_lines[0] = "普通代码"
    assert not refresh_flow_guide_rows(comment_lines, comment_layout, 0, 0)


def test_flow_tail_exposes_exit_to_following_code():
    layout = build_flow_guides([
        "计次循环首（3）",
        "    信息框（循环体）",
        "计次循环尾（）",
        "信息框（循环后）",
    ])

    assert layout.rows[2].role == "tail"
    assert layout.rows[2].ends == [0]
    assert layout.rows[3].depth == 0


def test_incomplete_condition_does_not_capture_next_top_level_flow():
    layout = build_flow_guides([
        "如果",
        "",
        "判断循环首（）",
        "",
        "判断循环尾（）",
        "正常流程代码",
    ])

    assert layout.rows[1].ends == [0]
    assert layout.rows[2].role == "start"
    assert layout.rows[2].lane == 0
    assert layout.rows[4].role == "tail"
    assert layout.rows[4].lane == 0
    assert layout.rows[5].depth == 0


def test_open_flow_ends_at_last_real_statement_for_display():
    layout = build_flow_guides(["判断循环首（）", "信息框（）", "", "", ""])

    assert layout.rows[1].ends == [0]
    assert layout.rows[2].depth == 1
    assert layout.rows[4].depth == 1


def test_incomplete_indented_flow_does_not_cover_following_code():
    layout = build_flow_guides([
        "如果（）",
        "    信息框（）",
        "普通流程代码（）",
    ])

    assert layout.rows[1].depth == 1
    assert layout.rows[1].ends == [0]
    assert layout.rows[2].role == "body"
    assert layout.rows[2].depth == 0


def test_incomplete_indented_loop_does_not_cover_following_code():
    layout = build_flow_guides([
        "判断循环首（）",
        "    信息框（）",
        "普通流程代码（）",
    ])

    assert layout.rows[1].depth == 1
    assert layout.rows[1].ends == [0]
    assert layout.rows[2].depth == 0


def test_trailing_empty_rows_do_not_keep_flow_paint_lanes_open():
    layout = build_flow_guides(["如果（）", "    信息框（）", "", "", "普通代码（）"])

    assert layout.rows[0].active_lanes == (0,)
    assert layout.rows[1].active_lanes == (0,)
    assert layout.rows[2].active_lanes == ()
    assert layout.rows[3].active_lanes == ()
    assert layout.rows[4].active_lanes == ()


def test_switch_branches_keep_command_and_shared_lane():
    """验证判断命令：首判为 start，同缩进后续判断为 branch，共用同一轨道。"""
    layout = build_flow_guides([
        "判断（条件1）",
        "    分支1代码",
        "判断（条件2）",
        "    分支2代码",
        "判断尾（）",
    ])

    assert [row.role for row in layout.rows] == ["start", "body", "branch", "body", "tail"]
    assert [row.command for row in layout.rows] == ["判断", "分支1代码", "判断", "分支2代码", "判断尾"]
    assert layout.rows[0].lane == 0
    assert layout.rows[2].lane == 0
    assert layout.rows[4].ends == [0]
