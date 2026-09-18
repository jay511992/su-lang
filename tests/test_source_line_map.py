from ui.flow_guides import build_flow_guides
from ui.source_line_map import (
    FlowDisplayMode,
    FlowEditPolicy,
    SourceLineMap,
    is_flow_only_text,
)


def test_flow_only_text_accepts_standard_structural_commands_and_indentation():
    assert is_flow_only_text("    否则（）")
    assert is_flow_only_text(".如果结束（）")
    assert is_flow_only_text("如果结束（条件）")
    assert not is_flow_only_text("    如果（条件）")
    assert not is_flow_only_text("普通代码（）")


def test_nonstandard_reversed_if_end_is_not_treated_as_structure():
    wrong_name = "\u7ed3\u675f\u5982\u679c"
    assert not is_flow_only_text(f"{wrong_name}（）")

    layout = build_flow_guides(["如果（）", f"{wrong_name}（）"])
    assert layout.rows[1].role == "body"


def test_source_line_map_keeps_hidden_structural_rows_and_maps_both_directions():
    lines = ["如果（）", "    真分支", "否则（）", "    假分支", "如果结束（）"]
    layout = build_flow_guides(lines)
    mapping = SourceLineMap.from_flow_layout(
        lines,
        layout,
        file_id="file-1",
        first_source_line=10,
        embedded=True,
        hidden_rows={2},
    )

    hidden = mapping.source_to_editor("file-1", 12)
    assert hidden is not None
    assert hidden.physical_row == 2
    assert hidden.visual_row is None
    assert hidden.display_mode == FlowDisplayMode.FLOW_ONLY
    assert hidden.edit_policy == FlowEditPolicy.STRUCTURAL
    assert mapping.editor_to_source(2) == hidden


def test_source_line_map_display_rows_skip_only_permanent_structure_lines():
    """左侧可见编号跳过否则/尾部，但用户折叠的正文仍保留编号跨度。"""
    lines = ["如果（）", "真分支（）", "否则（）", "假分支（）", "如果结束（）"]
    layout = build_flow_guides(lines)
    mapping = SourceLineMap.from_flow_layout(
        lines,
        layout,
        first_source_line=6,
        embedded=True,
        hidden_rows={1, 2, 4},
    )

    assert [mapping.display_row(row) for row in range(len(lines))] == [0, 1, 2, 2, 3]
    assert mapping.display_count() == 3


def test_source_line_map_uses_stable_statement_id_and_pairs_flow_bounds():
    lines = ["如果（）", "    内容", "如果结束（）"]
    layout = build_flow_guides(lines)
    mapping = SourceLineMap.from_flow_layout(
        lines,
        layout,
        file_id="f",
        statement_ids={0: "stmt-head", 2: "stmt-tail"},
    )

    head = mapping.statement_to_editor("stmt-head")
    tail = mapping.statement_to_editor("stmt-tail")
    assert head is not None and head.paired_row == 2
    assert tail is not None and tail.paired_row == 0


def test_source_line_map_keeps_unpaired_hidden_commands_visible():
    """孤立结构命令必须显示并允许编辑，不能仅按名称隐藏。"""
    lines = ["如果结束", "否则"]
    layout = build_flow_guides(lines)

    mapping = SourceLineMap.from_flow_layout(lines, layout, embedded=True)

    assert [item.display_mode for item in mapping.refs] == [
        FlowDisplayMode.NORMAL,
        FlowDisplayMode.NORMAL,
    ]
    assert [item.edit_policy for item in mapping.refs] == [
        FlowEditPolicy.EDITABLE,
        FlowEditPolicy.EDITABLE,
    ]
