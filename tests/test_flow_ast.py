from model.ast import Statement
from model.flow_ast import FlowBreak, FlowCountLoop, FlowForLoop, FlowIf, FlowSwitch, FlowWhile, build_flow_ast


def statements(*lines: str) -> list[Statement]:
    return [Statement(text=line) for line in lines]


def test_builds_nested_loop_and_break():
    tree = build_flow_ast(statements(
        ".判断循环首（有效）",
        ".如果真（继续）",
        "跳出循环（）",
        ".判断循环尾（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowWhile)
    assert isinstance(tree.nodes[0].body[0], FlowIf)
    assert isinstance(tree.nodes[0].body[1], FlowBreak)


def test_reports_loop_control_outside_loop():
    tree = build_flow_ast(statements("到循环尾（）"))

    assert not tree.valid
    assert tree.diagnostics[0].code == "continue_outside_loop"


def test_keeps_cpp_embed_without_command_text():
    """无命令文本的子程序内嵌 C++ 仍应进入派生流程 AST。"""
    statement = Statement(
        kind="cpp_embed",
        metadata={"cpp_embed": {"name": "入口调用", "content": "RunApplication();"}},
    )

    tree = build_flow_ast([statement])

    assert tree.valid
    assert tree.nodes[0].statement_id == statement.id


def test_reports_unclosed_flow():
    tree = build_flow_ast(statements(".判断循环首（条件）"))

    assert not tree.valid
    assert tree.diagnostics[0].code == "unclosed_flow"


def test_if_without_end_if_is_valid():
    tree = build_flow_ast(statements("如果（条件）", "打印输出（条件成立）"))

    assert tree.valid
    assert not tree.diagnostics


def test_indented_if_can_end_without_explicit_tail():
    tree = build_flow_ast(statements(
        "如果（）",
        "    信息框（）",
        "普通代码（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowIf)
    assert len(tree.nodes[0].then_body) == 1
    assert len(tree.nodes) == 2


def test_nested_indented_ifs_can_end_without_any_explicit_tail():
    tree = build_flow_ast(statements(
        "如果（外层）",
        "    如果（内层）",
        "        内层代码（）",
        "    外层后续（）",
        "外层之后（）",
    ))

    assert tree.valid
    outer = tree.nodes[0]
    assert isinstance(outer, FlowIf)
    assert isinstance(outer.then_body[0], FlowIf)
    assert outer.then_body[0].then_body[0].text == "        内层代码（）"
    assert outer.then_body[1].text == "    外层后续（）"
    assert tree.nodes[1].text == "外层之后（）"


def test_if_without_end_if_still_builds_else_branch():
    tree = build_flow_ast(statements(
        "如果（条件）",
        "打印输出（真）",
        "否则（）",
        "打印输出（假）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowIf)
    assert tree.nodes[0].has_else
    assert tree.nodes[0].else_body
    assert not tree.diagnostics


def test_english_flow_aliases_build_same_structure():
    tree = build_flow_ast(statements(
        "while（ready）",
        "break（）",
        "wend（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowWhile)
    assert isinstance(tree.nodes[0].body[0], FlowBreak)


def test_explicit_if_block_supports_else_if_and_end():
    tree = build_flow_ast(statements(
        "如果（准备）",
        "打印输出（1）",
        "否则如果（备用）",
        "打印输出（2）",
        "否则（）",
        "打印输出（3）",
        "如果结束（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowIf)
    assert tree.nodes[0].has_else
    assert len(tree.nodes[0].then_body) == 1
    assert len(tree.nodes[0].else_body) == 1
    assert isinstance(tree.nodes[0].else_body[0], FlowIf)
    assert tree.nodes[0].else_body[0].has_else


def test_one_end_if_closes_the_entire_else_if_chain():
    tree = build_flow_ast(statements(
        "如果（第一条件）",
        "打印输出（1）",
        "否则如果（第二条件）",
        "打印输出（2）",
        "否则（）",
        "打印输出（3）",
        "如果结束（）",
        "打印输出（条件块之后）",
    ))

    assert tree.valid
    assert len(tree.nodes) == 2
    assert tree.nodes[1].text == "打印输出（条件块之后）"


def test_else_after_else_is_reported_and_does_not_capture_following_code():
    tree = build_flow_ast(statements(
        "如果（条件）",
        "否则（）",
        "否则（）",
        "如果结束（）",
        "打印输出（完成）",
    ))

    assert not tree.valid
    assert tree.diagnostics[0].code == "duplicate_branch"
    assert tree.nodes[-1].text == "打印输出（完成）"


def test_nested_if_inside_else_is_not_flattened_into_else_if():
    tree = build_flow_ast(statements(
        "如果（外层）",
        "否则（）",
        "如果（内层）",
        "打印输出（1）",
        "如果结束（）",
        "如果结束（）",
        "打印输出（完成）",
    ))

    assert tree.valid
    outer = tree.nodes[0]
    assert isinstance(outer, FlowIf)
    assert isinstance(outer.else_body[0], FlowIf)
    assert not outer.else_body[0].is_else_if


def test_nested_expression_commas_are_not_treated_as_loop_argument_separators():
    tree = build_flow_ast(statements(
        "判断循环首（小于（总数，10））",
        "判断循环尾（）",
        "计次循环首（相加（1，2），索引）",
        "计次循环尾（）",
        "变量循环首（取随机数（1，3），10，1，索引）",
        "变量循环尾（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowWhile)
    assert tree.nodes[0].condition == "小于（总数，10）"
    assert isinstance(tree.nodes[1], FlowCountLoop)
    assert tree.nodes[1].count == "相加（1，2）"
    assert tree.nodes[1].counter == "索引"
    assert isinstance(tree.nodes[2], FlowForLoop)
    assert tree.nodes[2].start == "取随机数（1，3）"
    assert (tree.nodes[2].target, tree.nodes[2].step, tree.nodes[2].variable) == ("10", "1", "索引")


def test_switch_commands_build_one_ordered_branch_chain():
    """同层“判断”属于一个判断块，并由判断尾统一结束。"""
    tree = build_flow_ast(statements(
        "判断（条件1）",
        "    分支1代码（）",
        "判断（条件2）",
        "    分支2代码（）",
        "判断尾（）",
        "后续代码（）",
    ))

    assert tree.valid
    assert len(tree.nodes) == 2
    switch = tree.nodes[0]
    assert isinstance(switch, FlowSwitch)
    assert switch.condition == "条件1"
    assert switch.body[0].text.strip() == "分支1代码（）"
    assert len(switch.branches) == 1
    assert switch.branches[0].condition == "条件2"
    assert switch.branches[0].body[0].text.strip() == "分支2代码（）"
    assert tree.nodes[1].text == "后续代码（）"


def test_switch_chain_implicitly_closes_before_same_indent_instruction():
    """省略判断尾时，同层普通语句必须回到判断块外。"""
    tree = build_flow_ast(statements(
        "判断（条件1）",
        "    分支1代码（）",
        "判断（条件2）",
        "    分支2代码（）",
        "后续代码（）",
    ))

    assert tree.valid
    assert len(tree.nodes) == 2
    switch = tree.nodes[0]
    assert isinstance(switch, FlowSwitch)
    assert len(switch.branches) == 1
    assert switch.branches[0].body[0].text.strip() == "分支2代码（）"
    assert tree.nodes[1].text == "后续代码（）"


def test_switch_at_subroutine_end_does_not_require_explicit_tail():
    tree = build_flow_ast(statements(
        "判断（条件）",
        "    分支代码（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowSwitch)
    assert tree.nodes[0].body[0].text.strip() == "分支代码（）"


def test_empty_switch_implicitly_closes_before_same_indent_instruction():
    tree = build_flow_ast(statements(
        "判断（条件）",
        "后续代码（）",
    ))

    assert tree.valid
    assert len(tree.nodes) == 2
    assert isinstance(tree.nodes[0], FlowSwitch)
    assert tree.nodes[0].body == []
    assert tree.nodes[1].text == "后续代码（）"


def test_nested_switch_chains_implicitly_close_by_indent():
    """嵌套判断分别按自身缩进闭合，外层后续分支不能落入内层。"""
    tree = build_flow_ast(statements(
        "判断（外层条件1）",
        "    外层分支1代码（）",
        "    判断（内层条件1）",
        "        内层分支1代码（）",
        "    判断（内层条件2）",
        "        内层分支2代码（）",
        "判断（外层条件2）",
        "    外层分支2代码（）",
        "后续代码（）",
    ))

    assert tree.valid
    assert len(tree.nodes) == 2
    outer = tree.nodes[0]
    assert isinstance(outer, FlowSwitch)
    assert len(outer.branches) == 1
    inner = outer.body[1]
    assert isinstance(inner, FlowSwitch)
    assert len(inner.branches) == 1
    assert outer.branches[0].body[0].text.strip() == "外层分支2代码（）"
    assert tree.nodes[1].text == "后续代码（）"


def test_flow_argument_split_preserves_commas_inside_strings():
    tree = build_flow_ast(statements(
        '计次循环首（文本长度（"a,b"），索引）',
        "计次循环尾（）",
    ))

    assert tree.valid
    assert isinstance(tree.nodes[0], FlowCountLoop)
    assert tree.nodes[0].count == '文本长度（"a,b"）'
    assert tree.nodes[0].counter == "索引"
