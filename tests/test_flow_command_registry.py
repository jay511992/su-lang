import pytest

from modules.flow_commands import (
    FlowCommandRegistry,
    FlowCommandSpec,
    FlowPaintType,
    FlowRole,
    canonical_flow_command,
    customize_flow_command,
    flow_command_key,
    flow_pair_tail,
    is_flow_only_table_command,
)
from modules.syntax_registry import build_syntax_registry
from ui.flow_guides import build_flow_guides


def test_default_registry_separates_command_key_from_paint_type():
    assert flow_command_key(".如果") == "if_start"
    assert flow_pair_tail("if_start") == "如果结束"
    assert canonical_flow_command("endif") == "如果结束"
    assert is_flow_only_table_command(".否则")
    assert canonical_flow_command("结束如果") == ""


def test_custom_command_alias_keeps_semantic_role_and_paint_type():
    registry = FlowCommandRegistry()
    registry.register(
        FlowCommandSpec(
            key="custom_start",
            canonical_name="条件开始",
            aliases=("when",),
            role=FlowRole.START,
            paint_type=FlowPaintType.START,
            pair_key="custom_end",
            starts_block=True,
        )
    )
    registry.register(
        FlowCommandSpec(
            key="custom_end",
            canonical_name="条件结束",
            role=FlowRole.TAIL,
            paint_type=FlowPaintType.CONDITIONAL_TAIL,
            pair_key="custom_start",
            closes_block=True,
        )
    )
    assert registry.key("when") == "custom_start"
    assert registry.pair_tail("条件开始") == "条件结束"
    assert registry.spec("条件结束").paint_type is FlowPaintType.CONDITIONAL_TAIL


def test_registry_rejects_duplicate_aliases():
    registry = FlowCommandRegistry()
    with pytest.raises(ValueError, match="名称或别名已存在"):
        registry.register(
            FlowCommandSpec(
                key="duplicate",
                canonical_name="自定义如果",
                aliases=("如果",),
            )
        )


def test_global_display_name_change_keeps_layout_and_paint_semantics():
    original_if = canonical_flow_command("if_start")
    original_end = canonical_flow_command("if_end")
    try:
        customize_flow_command("if_start", canonical_name="条件开始", aliases=("如果", "ife"))
        customize_flow_command("if_end", canonical_name="条件结束", aliases=("如果结束", "endif"))
        layout = build_flow_guides(["条件开始（）", "    正文（）", "条件结束（）"])
        syntax = build_syntax_registry()
        assert [row.command_key for row in layout.rows] == ["if_start", "", "if_end"]
        assert [row.role for row in layout.rows] == ["start", "body", "tail"]
        assert layout.rows[-1].paint_type is FlowPaintType.CONDITIONAL_TAIL
        assert "条件开始" in syntax.names("system_command")
    finally:
        customize_flow_command("if_start", canonical_name=original_if, aliases=("ife",))
        customize_flow_command(
            "if_end",
            canonical_name=original_end,
            aliases=("endif", "如果尾", "如果真尾"),
        )
