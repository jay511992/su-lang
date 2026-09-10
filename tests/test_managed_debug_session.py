from __future__ import annotations

import os
from pathlib import Path
import tempfile
import time
import unittest

from compiler.environment import process_environment, tool_environment
from debug.session import DebugState, MiDebuggerSession


class ManagedDebugSessionTests(unittest.TestCase):
    def test_ascii_relative_executable_path_is_preferred(self):
        root = Path("G:/win/usertemp/中文项目")
        cwd = root / ".eide/debug"
        executable = root / ".eide/build/native/Debug/bin/program.exe"
        path = MiDebuggerSession._debugger_path(executable, cwd)
        self.assertTrue(path.isascii())
        self.assertEqual(path, "../build/native/Debug/bin/program.exe")

    def test_mi_string_decoder_handles_utf8_octal_escapes(self):
        self.assertEqual(MiDebuggerSession._decode_mi_string(r"hello\nworld"), "hello\nworld")
        self.assertEqual(MiDebuggerSession._decode_mi_string(r"\344\270\255\346\226\207"), "中文")
        self.assertEqual(MiDebuggerSession._decode_mi_string(r"quote=\"ok\""), 'quote="ok"')

    @unittest.skipUnless(os.name == "nt", "portable native debugger regression runs on Windows")
    def test_mi_breakpoint_works_from_chinese_project_root(self):
        root = Path("G:/win/usertemp/sulang-native-6buavy25/中文项目")
        executable = root / ".eide/build/native/Debug/bin/EideProject_program_10a941cc30574a8c80cc2aa3beae77ee.exe"
        debugger = Path.cwd() / "tools/mingw64/bin/gdb.exe"
        if not executable.is_file() or not debugger.is_file():
            self.skipTest("native Chinese path regression fixture is unavailable")
        source = next(root.joinpath(".eide/generated/cpp").glob("file_*.cpp"), None)
        if source is None:
            self.skipTest("generated ASCII source fixture is unavailable")
        session = MiDebuggerSession(str(debugger))
        environment = tool_environment(root, process_environment({}))
        try:
            session.start(executable, [], root / ".eide/debug", environment, [(str(source), 19)])
            deadline = time.monotonic() + 8
            events = []
            while time.monotonic() < deadline and session.state != DebugState.STOPPED:
                events.extend(session.poll_events())
                time.sleep(0.05)
            self.assertEqual(session.state, DebugState.STOPPED)
            self.assertTrue(any(item.kind == "stopped" for item in events))
        finally:
            session.close()


if __name__ == "__main__":
    unittest.main()
