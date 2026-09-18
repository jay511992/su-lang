"""debug.session 的 MI 协议解析纯函数测试。"""

from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugState, MiDebuggerSession


def test_mi_field_extracts_quoted_value():
    assert MiDebuggerSession._mi_field('reason="breakpoint-hit"', "reason") == "breakpoint-hit"


def test_mi_field_returns_empty_when_missing():
    assert MiDebuggerSession._mi_field("frame={}", "reason") == ""


def test_decode_mi_string_handles_escapes():
    assert MiDebuggerSession._decode_mi_string("line\\nbreak") == "line\nbreak"
    assert MiDebuggerSession._decode_mi_string('quote\\"here') == 'quote"here'


def test_quote_escapes_backslash_and_quote():
    assert MiDebuggerSession._quote("abc") == '"abc"'
    assert MiDebuggerSession._quote('a"b') == '"a\\"b"'
    assert MiDebuggerSession._quote("a\\b") == '"a\\\\b"'


def test_relative_ascii_path_prefers_relative_ascii():
    path = MiDebuggerSession._relative_ascii_path("main.cpp", ".")
    assert path == "main.cpp"


def test_breakpoint_location_keeps_dwarf_relative_directory_identity(tmp_path):
    working = tmp_path / ".sulang" / "debug"
    working.mkdir(parents=True)

    location = MiDebuggerSession._breakpoint_location("nested/main.cpp", working)

    assert location == "nested/main.cpp"


def test_cdb_stop_frame_parser_maps_pdb_location():
    """CDB 停止帧应解析为统一的调试事件字段。"""
    events = []
    session = CdbDebuggerSession("cdb.exe")
    session._parse_event_line("__SULANG_CDB_STOP__", events)
    session._parse_event_line(
        "00 00000000`1234 00007ff6`0000 x!main [G:/generated/main.cpp @ 17]",
        events,
    )
    session._parse_event_line("__SULANG_CDB_READY__", events)

    assert session.state == DebugState.STOPPED
    assert events[0].kind == "stopped"
    assert events[0].payload["fullname"] == "G:/generated/main.cpp"
    assert events[0].payload["line"] == "17"


def test_cdb_command_output_parser_removes_prompt():
    """CDB 查询输出过滤提示符后保留变量结果。"""
    values = CdbDebuggerSession._meaningful_command_lines(
        ["0:000> dv /t", "int value = 0n7"],
        "dv /t",
    )

    assert values == ["int value = 0n7"]
