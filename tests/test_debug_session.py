"""debug.session 的 MI 协议解析纯函数测试。"""

from debug.session import MiDebuggerSession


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
