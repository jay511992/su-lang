"""判断开始、多判断分支及默认出口的集成回归。"""

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from compiler.cpp_generator import CppGenerator
from model.ast import Statement
from model.flow_ast import FlowSwitch, build_flow_ast
from state.document import ProjectDocument
from ui.flow_guides import build_flow_guides
from ui.table_code_editor import TableCodeEditor


def _parse(lines):
    return build_flow_ast([Statement(text=line) for line in lines])


@pytest.mark.parametrize("count", [0, 1, 3, 30])
def test_judge_chain_compiles_to_mutually_exclusive_branches(count):
    lines = [".判断开始 (a)", "    A()"]
    for index in range(count):
        lines += [f".判断 (b{index})", f"    B{index}()"]
    lines += [".默认", "    D()", ".判断结束", "Z()"]
    flow = _parse(lines)
    assert flow.valid, flow.diagnostics
    chain = flow.nodes[0]
    assert isinstance(chain, FlowSwitch)
    assert len(chain.branches) == count and chain.has_default
    assert len(chain.else_body) == 1 and len(flow.nodes) == 2
    cpp = "\n".join(CppGenerator()._render_flow_nodes(flow.nodes))
    assert cpp.count("else if (") == count
    assert cpp.count("else {") == 1
    assert cpp.count("{") == cpp.count("}") == count + 2
    layout = build_flow_guides(lines)
    assert layout.fold_ranges == {0: len(lines) - 2}
    assert sum(row.role == "branch" for row in layout.rows) == count + 1
    assert layout.rows[-2].final_branch_lanes_before == (0,)
    document = ProjectDocument.create_default()
    restored = document.serializer.deserialize_statements("\n".join(lines))
    serialized = [document.serializer.statement_source(s) for s in restored]
    assert [line for line in serialized if line.lstrip().startswith(".")] == [
        line for line in lines if line.lstrip().startswith(".")
    ]
    assert _parse(serialized).valid


@pytest.mark.parametrize("lines,code", [
    ([".默认"], "unexpected_branch"),
    ([".判断开始 (a)", ".默认", ".默认", ".判断结束"], "duplicate_branch"),
    ([".判断开始 (a)", ".默认", ".判断 (b)", ".判断结束"], "duplicate_branch"),
    ([".判断开始 (a)", "    A()"], "unclosed_flow"),
    ([".判断开始 (a)", ".如果结束"], "mismatched_flow_tail"),
])
def test_invalid_judge_structure_is_reported(lines, code):
    assert any(item.code == code for item in _parse(lines).diagnostics)


def test_nested_judge_default_returns_to_correct_parent():
    lines = [
        ".判断开始 (a)", "    .如果真 (b)", "        A()", "    .如果真结束",
        ".判断 (c)", "    C()", ".默认", "    .判断开始 (d)", "        D()",
        "    .默认", "        E()", "    .判断结束", "    F()", ".判断结束", "Z()",
    ]
    flow = _parse(lines)
    assert flow.valid, flow.diagnostics
    outer = flow.nodes[0]
    inner = outer.else_body[0]
    assert isinstance(inner, FlowSwitch)
    assert len(inner.else_body) == 1 and len(outer.else_body) == 2
    assert len(flow.nodes) == 2
    assert build_flow_guides(lines).fold_ranges == {1: 3, 7: 11, 0: 13}


def test_judge_chain_without_default_and_identifier_boundaries():
    lines = [".判断开始 (a)", "    A()", ".判断 (b)", "    B()", ".判断结束", "判断开始1 ()", "默认1 = 2"]
    flow = _parse(lines)
    assert flow.valid, flow.diagnostics
    assert not flow.nodes[0].has_default
    assert len(flow.nodes) == 3
    cpp = "\n".join(CppGenerator()._render_flow_nodes(flow.nodes))
    assert cpp.count("else if (") == 1 and "else {" not in cpp
    layout = build_flow_guides(lines)
    assert layout.fold_ranges == {0: 4}
    assert all(row.role == "body" and not row.depth for row in layout.rows[5:])


@pytest.mark.parametrize("nested", [False, True])
def test_serialized_judge_branches_share_head_indent(nested):
    document = ProjectDocument.create_default()
    lines = [".判断开始 (a)", "    A()", ".判断 (b)", "    B()", ".判断 (c)",
             "    C()", ".默认", "    D()", ".判断结束", "Z()"]
    if nested:
        lines = [".判断开始 (outer)"] + ["    " + line for line in lines] + [
            ".判断 (next)", "    N()", ".默认", "    F()", ".判断结束", "Q()",
        ]
    statements = document.serializer.deserialize_statements("\n".join(lines))
    result = document.serializer._serialize_body_lines(statements)
    assert [len(line) - len(line.lstrip()) for line in result] == [
        len(line) - len(line.lstrip()) for line in lines
    ], "\n".join(result)
    assert _parse(result).valid
    again = document.serializer._serialize_body_lines(
        document.serializer.deserialize_statements("\n".join(result)))
    assert again == result


def test_serialization_repairs_previously_shifted_judge_structure():
    document = ProjectDocument.create_default()
    lines = [".判断开始 ()", "", "    .判断 ()", "", "        .判断 ()", "",
             "        .默认", "", "        .判断结束", "OUT()"]
    result = document.serializer._serialize_body_lines(
        document.serializer.deserialize_statements("\n".join(lines)))
    assert [line for line in result if line.startswith(".")] == [
        ".判断开始 ()", ".判断 ()", ".判断 ()", ".默认", ".判断结束",
    ]
    assert result[-1] == "OUT ()"
    assert sum(not line for line in result) == 4
    assert _parse(result).valid


def test_legacy_judge_branches_keep_nested_indent_on_serialization():
    document = ProjectDocument.create_default()
    lines = [".判断 (a)", "    .判断 (inner)", "        I()", "    .判断尾 ()",
             ".判断 (b)", "    B()", ".判断尾 ()", "OUT()"]
    result = document.serializer._serialize_body_lines(
        document.serializer.deserialize_statements("\n".join(lines)))
    assert [len(line) - len(line.lstrip()) for line in result] == [0, 4, 8, 4, 0, 4, 0, 0]


@pytest.mark.parametrize("embedded", [True, False])
def test_judge_completion_and_repeated_branch_do_not_add_extra_tail(qtbot, embedded):
    editor = TableCodeEditor(embedded=embedded)
    editor.delegate_history = False
    qtbot.addWidget(editor)
    editor._insert_completion("判断开始", category="system_command")
    source = editor.to_source_text()
    assert "默认" in source and "判断结束" in source and "否则" not in source
    assert _parse(source.splitlines()).valid
    editor.setPlainText(".判断开始 (a)\n    A()\n判断\n    B()\n.默认\n    D()\n.判断结束")
    block = editor.document().findBlockByNumber(2)
    cursor = QTextCursor(block)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    editor.setTextCursor(cursor)
    editor._insert_completion("判断", category="system_command")
    QApplication.processEvents()
    source = editor.to_source_text()
    assert "判断尾" not in source
    assert source.count("判断结束") == 1
    assert len(editor._flow_layout.fold_ranges) == 1
    assert editor._flow_layout.rows[2].role == "branch"
    editor.stop_deferred_updates()
