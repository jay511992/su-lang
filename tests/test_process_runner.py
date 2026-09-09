from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from compiler.environment import process_environment
from ui.process_runner import ProcessRunner


class ProcessRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.runner = ProcessRunner()
        self.output: list[str] = []
        self.results: list[tuple[bool, bool]] = []
        self.runner.output.connect(self.output.append)
        self.runner.finished.connect(lambda success, cancelled: self.results.append((success, cancelled)))

    def tearDown(self):
        self.runner.shutdown()
        self.runner.deleteLater()
        self.application.processEvents()

    def wait_finished(self):
        deadline = time.monotonic() + 6
        while self.runner.active and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertFalse(self.runner.active)

    def test_command_queue_and_arguments_are_shell_free(self):
        with tempfile.TemporaryDirectory() as directory:
            commands = [[sys.executable, "-u", "-c", "import sys; print(sys.argv[1])", "space ; & literal"],
                        [sys.executable, "-u", "-c", "print('SECOND')"]]
            self.runner.start(commands, directory, process_environment({}))
            self.wait_finished()
        text = "".join(self.output)
        self.assertLess(text.index("space ; & literal"), text.index("SECOND"))
        self.assertEqual(self.results, [(True, False)])

    def test_failure_does_not_start_next_command(self):
        commands = [[sys.executable, "-c", "raise SystemExit(7)"],
                    [sys.executable, "-c", "print('MUST_NOT_RUN')"]]
        self.runner.start(commands, Path.cwd(), process_environment({}))
        self.wait_finished()
        self.assertNotIn("MUST_NOT_RUN", "".join(self.output))
        self.assertEqual(self.results, [(False, False)])

    def test_missing_executable_reports_failure_once(self):
        self.runner.start([[str(Path.cwd() / "nonexistent-tool.exe")]], Path.cwd(), process_environment({}))
        self.wait_finished()
        self.assertEqual(self.results, [(False, False)])
        self.assertIn("进程错误", "".join(self.output))

    def test_environment_is_private_and_shutdown_cancels(self):
        commands = [[sys.executable, "-u", "-c", "import os,time; print(os.environ['PRIVATE_RUNNER']); time.sleep(30)"]]
        self.runner.start(commands, Path.cwd(), process_environment({"PRIVATE_RUNNER": "present"}))
        deadline = time.monotonic() + 4
        while "present" not in "".join(self.output) and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIn("present", "".join(self.output))
        self.assertNotIn("PRIVATE_RUNNER", os.environ)
        self.runner.shutdown()
        self.assertEqual(self.results, [(False, True)])
        self.assertFalse(self.runner.active)


if __name__ == "__main__":
    unittest.main()
