"""BreakpointBinding 的断点规范化与解析契约测试。"""

from model.ast import Program
from state.breakpoint_binding import BreakpointBinding
from storage.source_serializer import SourceSerializer


def test_get_returns_independent_copy():
    """验证读取断点返回独立副本，不暴露项目内部可变状态。"""
    program = Program()
    program.metadata["debug_breakpoints"] = [{"file_id": "f", "line": 3, "statement_id": "s"}]
    binding = BreakpointBinding(SourceSerializer())

    items = binding.get(program)
    assert items == [{"file_id": "f", "line": 3, "statement_id": "s"}]
    items[0]["line"] = 99
    assert program.metadata["debug_breakpoints"][0]["line"] == 3


def test_set_normalizes_and_filters_invalid_entries():
    """验证写入断点会规范化，并丢弃非法条目。"""
    program = Program()
    binding = BreakpointBinding(SourceSerializer())

    binding.set(program, [
        {"file_id": "f", "line": 3, "statement_id": "s"},
        {"file_id": "g", "line": 0},
    ])

    items = program.metadata["debug_breakpoints"]
    assert len(items) == 1
    assert items[0]["file_id"] == "f"


def test_line_fallback_returns_stored_line_when_no_statement_id():
    """验证无语句 ID 时回退到存储行号。"""
    program = Program()
    binding = BreakpointBinding(SourceSerializer())

    assert binding.line(program, {"file_id": "f", "line": 7}) == 7
    assert binding.line(program, {"file_id": "f", "line": 0}) is None
