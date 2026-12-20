"""用真实 MSVC/CDB 验证控制台交互、源码断点和中文调试输出。"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from compiler.debug_output_runtime import RUNTIME_HEADER
from compiler.msvc_bundle import inspect_msvc_bundle, portable_msvc_environment
from debug.cdb_session import CdbDebuggerSession
from services.build_service import BuildService
from services.debug_service import DebugService

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "tools" / "msvc"

pytestmark = pytest.mark.skipif(
    os.name != "nt" or not inspect_msvc_bundle(BUNDLE)["ready"],
    reason="真实控制台交互验证需要 Windows 和完整 MSVC/CDB",
)


def _wait_for(session, events, predicate):
    """有界轮询会话，保留全部事件便于失败时定位实际阶段。"""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        events.extend(session.poll_events())
        if predicate(events):
            return
        time.sleep(0.02)
    pytest.fail(f"未收到预期调试事件：{events!r}")


def _send_console_input(pid: int) -> str:
    """通过独立辅助进程读控制台、写按键，不改变 pytest 自己的控制台关联。"""
    script = r'''
import ctypes
import sys
from ctypes import wintypes

class Character(ctypes.Union):
    _fields_ = [("wide", wintypes.WCHAR), ("narrow", ctypes.c_char)]

class Key(ctypes.Structure):
    _fields_ = [("down", wintypes.BOOL), ("repeat", wintypes.WORD),
                ("key", wintypes.WORD), ("scan", wintypes.WORD),
                ("character", Character), ("control", wintypes.DWORD)]

class Event(ctypes.Union):
    _fields_ = [("key", Key), ("padding", ctypes.c_byte * 16)]

class Record(ctypes.Structure):
    _fields_ = [("kind", wintypes.WORD), ("event", Event)]

class Coord(ctypes.Structure):
    _fields_ = [("x", wintypes.SHORT), ("y", wintypes.SHORT)]

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
kernel.CreateFileW.restype = wintypes.HANDLE
kernel.CloseHandle.argtypes = [wintypes.HANDLE]
kernel.WriteConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Record),
                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
kernel.ReadConsoleOutputCharacterW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR,
                                              wintypes.DWORD, Coord, ctypes.POINTER(wintypes.DWORD)]
kernel.FreeConsole()
assert kernel.AttachConsole(int(sys.argv[1])), ctypes.get_last_error()
try:
    input_handle = kernel.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)
    output_handle = kernel.CreateFileW("CONOUT$", 0x80000000, 3, None, 3, 0, None)
    try:
        screen = ctypes.create_unicode_buffer(10000)
        count = wintypes.DWORD()
        assert kernel.ReadConsoleOutputCharacterW(output_handle, screen, 9999, Coord(0, 0),
                                                  ctypes.byref(count)), ctypes.get_last_error()
        records = (Record * 6)()
        for index, character in enumerate("37\r"):
            for offset, down in enumerate((True, False)):
                record = records[index * 2 + offset]
                record.kind = 1
                record.event.key.down = down
                record.event.key.repeat = 1
                record.event.key.character.wide = character
                record.event.key.key = 13 if character == "\r" else ord(character)
        assert kernel.WriteConsoleInputW(input_handle, records, len(records),
                                         ctypes.byref(count)), ctypes.get_last_error()
        print(screen.value)
    finally:
        kernel.CloseHandle(input_handle)
        kernel.CloseHandle(output_handle)
finally:
    kernel.FreeConsole()
'''
    result = subprocess.run(
        [sys.executable, "-c", script, str(pid)], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=10,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        creationflags=subprocess.CREATE_NO_WINDOW, check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize(("platform", "architecture"), [("Win32", "x86"), ("x64", "x64")])
def test_cdb_console_input_breakpoint_and_unicode_output(platform, architecture):
    """交互输入后命中断点、读取变量，继续后仅收到一次对应中文调试输出。"""
    environment, error = portable_msvc_environment(BUNDLE, platform, dict(os.environ))
    assert not error, error
    with tempfile.TemporaryDirectory(prefix=".tmp-cdb-console-", dir=ROOT) as temporary:
        folder = Path(temporary).resolve()
        assert folder.parent == ROOT
        source = folder / "interactive.cpp"
        executable = folder / "interactive.exe"
        (folder / "eide_debug_output.hpp").write_text(RUNTIME_HEADER, encoding="utf-8")
        source.write_text(
            '#include "eide_debug_output.hpp"\n'
            'int main() {\n'
            '    SetConsoleOutputCP(CP_UTF8);\n'
            '    eide_debug_output::text("中文调试通道");\n'
            '    std::cout << "console-input>" << std::flush;\n'
            '    int value = 0;\n'
            '    std::cin >> value;\n'
            '    eide_debug_output::any(value);\n'
            '    return 0;\n'
            '}\n', encoding="utf-8",
        )
        result = subprocess.run(
            [str(BUNDLE / "compiler/bin/HostX64" / architecture / "cl.exe"),
             "/nologo", "/std:c++20", "/utf-8", "/MT", "/Zi", "/Od",
             source.name, f"/Fe:{executable.name}", "/link", "/DEBUG"],
            cwd=folder, env=environment, capture_output=True, timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        assert result.returncode == 0, result.stdout.decode("utf-8", errors="replace")
        ordinary = subprocess.run(
            [str(executable)], input="37\n", cwd=folder, env=environment,
            capture_output=True, text=True, encoding="utf-8", timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW, check=False,
        )
        assert ordinary.returncode == 0, ordinary.stderr
        assert ordinary.stdout.splitlines() == [
            '[调试输出] "中文调试通道"', "console-input>[调试输出] 37",
        ]
        session = CdbDebuggerSession(str(BUNDLE / "debuggers" / architecture / "cdb.exe"))
        events = []
        try:
            session.start(executable, [], folder, environment, [(str(source), 8), (str(source), 999)])
            assert session._breakpoint_numbers == {(str(source), 8): "0"}
            assert [(path, line) for path, line, _ in session._breakpoint_errors] == [(str(source), 999)]
            _wait_for(session, events, lambda items: any(item.kind == "output" for item in items))
            assert "console-input>" in _send_console_input(session._debuggee_pid)
            _wait_for(session, events, lambda items: any(item.kind == "stopped" for item in items))
            assert ("value", "0n37") in session.list_variables()
            original_command = session._command
            lost = {"bc 0", "bu3"}

            def lose_confirmation(command):
                rows = original_command(command)
                name = command.split(" ")[0] if command.startswith("bu") else command
                if name in lost:
                    lost.remove(name)
                    raise TimeoutError
                return rows

            session._command = lose_confirmation
            session.remove_breakpoint("0")
            assert not session._breakpoint_numbers
            with pytest.raises(ValueError, match="未能解析"):
                session.add_breakpoint(str(source), 999)
            number = session.add_breakpoint(str(source), 8)
            assert not lost
            session._command = original_command
            assert session._breakpoint_numbers == {(str(source), 8): number}
            service = DebugService(BuildService())
            service.session = session
            service.breakpoint_numbers[("源文件", 12)] = number
            original_process = session.process
            service.request_restart()
            assert service.transition.done.wait(15)
            assert not service.take_transition().error
            assert original_process.poll() is not None
            assert service.breakpoint_numbers == {("源文件", 12): "0"}
            events.clear()
            _wait_for(session, events, lambda items: any(item.kind == "output" for item in items))
            assert "console-input>" in _send_console_input(session._debuggee_pid)
            _wait_for(session, events, lambda items: any(item.kind == "stopped" for item in items))
            service.remove_breakpoint("源文件", 12)
            assert not session._breakpoint_numbers
            assert session.evaluate("value") == "int 0n37"
            session.set_value("value", "0n38")
            assert ("value", "0n38") in session.list_variables()
            with pytest.raises(ValueError):
                session.set_value("value", "0n39xyz")
            assert session.evaluate("value") == "int 0n38"
            session.set_value("value", "37")
            session.step_over()
            _wait_for(session, events, lambda items: sum(item.kind == "stopped" for item in items) == 2)
            assert session.evaluate("value") == "int 0n37"
            session.continue_execution()
            _wait_for(session, events, lambda items: any(item.kind == "exited" for item in items))
            assert [item.payload["text"] for item in events if item.kind == "output"] == [
                '[调试输出] "中文调试通道"', "[调试输出] 37",
            ]
        finally:
            session.close()
