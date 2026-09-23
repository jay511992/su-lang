"""核对公开流程入口与内部源码结构的边界。"""

from types import SimpleNamespace

import pytest

from model.ast import Statement
from modules.code_formatter import is_sulang_source
from modules.core_syntax import CORE_SYNTAX
from modules.flow_commands import FLOW_COMMAND_REGISTRY
from modules.syntax_registry import build_syntax_registry
from ui.panels import ProjectPanel
from ui.table_models import StructureTableModel

PUBLIC_COMMANDS = (
    "如果", "如果真", "判断", "判断循环首", "循环判断首", "计次循环首",
    "变量循环首", "到循环尾", "跳出循环", "返回", "结束",
)


def test_panel_exposes_only_requested_flow_commands(qtbot):
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    tree = panel.syntax_tree
    category = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                    if tree.topLevelItem(i).text(0) == "流程控制")
    assert tuple(category.child(i).text(0) for i in range(category.childCount())) == PUBLIC_COMMANDS


@pytest.mark.parametrize("source_prefix", [False, True])
def test_completion_exposes_only_requested_flow_commands(source_prefix):
    registry = build_syntax_registry()
    entries = registry.completion_entries(flow_source_prefix=source_prefix)
    expected = tuple(("." if source_prefix else "") + name for name in PUBLIC_COMMANDS)
    assert tuple(item[1] for item in entries if item[6] == "流程控制" and item[5]) == expected
    # 英文别名也不能让内部命令重新出现在候选里。
    assert {item[1] for item in entries if item[6] == "流程控制"} == set(expected)
    internal = {item.name for item in CORE_SYNTAX if item.category == "流程控制" and item.hidden}
    assert internal <= set(registry.names("system_command"))


@pytest.mark.parametrize("name", [spec.canonical_name for spec in FLOW_COMMAND_REGISTRY.all()
                                 if spec.closes_block])
@pytest.mark.parametrize("prefix", ["", "."])
def test_table_flow_tail_uses_complete_command(qtbot, name, prefix):
    statements = [Statement(text=prefix + name + " ()"), Statement(text=prefix + name + "1 ()")]
    commands = SimpleNamespace(snapshot=lambda: SimpleNamespace(statements=statements))
    model = StructureTableModel(commands, "statements")
    assert model.data(model.index(0, 0)) == "└"
    assert model.data(model.index(1, 0)) == "│"


@pytest.mark.parametrize("name", PUBLIC_COMMANDS + ("判断开始", "默认", "判断结束"))
def test_source_detection_uses_registered_flow_names(name):
    assert is_sulang_source(f".{name} ()")
    assert not is_sulang_source(f".{name}1 ()")
    assert not is_sulang_source(f'输出 (".{name} ()")')
