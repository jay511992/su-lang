from ui.flow_guides import build_flow_guides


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
        "        结束如果（）",
        "    结束如果（）",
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
    assert layout.rows[5].role == "start"
    assert layout.rows[6].role == "tail"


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
