from __future__ import annotations

from dataclasses import replace
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from debug.session import DebugState
from model.build_configuration import BuildConfiguration
from state.document import ProjectDocument
from ui.main_window import MainWindow


class ManagedLaunchUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        for target in ("ui.main_window.resolve_toolchain_configuration", "compiler.build_manager.resolve_toolchain_configuration"):
            resolver = patch(target, side_effect=lambda config, _root: config)
            resolver.start()
            self.addCleanup(resolver.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.window = MainWindow()
        self.window.document = ProjectDocument.create_default()
        self.window.current_file = self.root / "project.suproj"
        self.configuration = BuildConfiguration(auto_toolchain=False, cmake_generator="Ninja", platform="native", debugger="gdb")
        self.window.document.set_build_configuration(self.configuration)
        self.window.refresh_project_tree()
        self.window.open_code_file(self.window.document.program.code_files[0].id)
        self.window.document.dirty = False

    def tearDown(self):
        self.window.debug_poll_timer.stop()
        self.window._close_debug_session()
        self.window._restart_requested = False
        self.window.process_runner.shutdown()
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def built_target(self, configuration=None):
        path = self.window.build_manager.executable_path(self.window.document.program, self.root, configuration or self.configuration)
        self.assertIsNotNone(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_debug_uses_exact_active_target_and_creates_default_working_directory(self):
        target = self.built_target()
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.resolve_executable", return_value="managed/gdb.exe"), \
             patch("ui.main_window.MiDebuggerSession") as session_type:
            session = session_type.return_value
            session.state = DebugState.RUNNING
            self.window._start_debug_session()
            self.window.debug_poll_timer.stop()
            session_type.assert_called_once_with("managed/gdb.exe")
            args = session.start.call_args.args
            self.assertEqual(args[0], str(target.resolve()))
            self.assertEqual(args[2], self.root / BuildConfiguration.DEFAULT_DEBUG_DIR)
            self.assertTrue(args[2].is_dir())
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertEqual(self.window.document.get_build_configuration().executable, "")

    def test_run_uses_exact_active_target_and_default_working_directory(self):
        target = self.built_target()
        with patch("ui.main_window.QMessageBox.question") as confirm, \
             patch.object(self.window.process_runner, "start") as start:
            self.window.start_without_debug()
        confirm.assert_not_called()
        commands, directory, environment = start.call_args.args
        self.assertEqual(commands, [[str(target.resolve())]])
        self.assertEqual(directory, self.root / BuildConfiguration.DEFAULT_DEBUG_DIR)
        self.assertTrue(directory.is_dir())
        self.assertIsInstance(environment, dict)

    def test_explicit_working_directory_is_preserved_for_run_and_debug(self):
        directory = self.root / "assets"
        directory.mkdir()
        self.configuration = replace(self.configuration, working_directory="assets")
        self.window.document.set_build_configuration(self.configuration)
        self.built_target()
        with patch("ui.main_window.QMessageBox.question") as confirm, \
             patch.object(self.window.process_runner, "start") as start:
            self.window.start_without_debug()
        confirm.assert_not_called()
        self.assertEqual(start.call_args.args[1], directory)
        self.window._process_kind = ""
        with patch("ui.main_window.resolve_executable", return_value="managed/gdb.exe"), \
             patch("ui.main_window.MiDebuggerSession") as session_type:
            session_type.return_value.state = DebugState.RUNNING
            self.window._start_debug_session()
            self.window.debug_poll_timer.stop()
            self.assertEqual(session_type.return_value.start.call_args.args[2], directory)
        self.assertFalse((self.root / BuildConfiguration.DEFAULT_DEBUG_DIR).exists())

    def test_other_configuration_target_does_not_start_current_configuration(self):
        self.built_target(replace(self.configuration, name="Release"))
        with patch("ui.main_window.resolve_executable", return_value="managed/gdb.exe"), \
             patch("ui.main_window.MiDebuggerSession") as session_type, \
             patch.object(self.window.process_runner, "start") as start, \
             patch("ui.main_window.QMessageBox.warning") as warning:
            self.window._start_debug_session()
            self.window.start_without_debug()
        session_type.assert_not_called()
        start.assert_not_called()
        warning.assert_not_called()
        self.assertIn("当前活动配置尚未生成可执行程序", self.window.output.toPlainText())
        self.assertFalse((self.root / BuildConfiguration.DEFAULT_DEBUG_DIR).exists())

    def test_f5_with_missing_target_logs_failure_without_changing_configuration(self):
        before = self.window.document.snapshot().to_dict()
        history = list(self.window.document.history.past)
        with patch("ui.main_window.BuildConfigurationDialog") as dialog_type, \
             patch("ui.main_window.QMessageBox.warning") as warning, \
             patch("ui.main_window.resolve_executable", return_value="managed/gdb.exe"), \
             patch("ui.main_window.MiDebuggerSession") as session_type:
            self.window.run_action.trigger()
        dialog_type.assert_not_called()
        warning.assert_not_called()
        session_type.assert_not_called()
        self.assertIn("当前活动配置尚未生成可执行程序", self.window.output.toPlainText())
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertEqual(self.window.document.history.past, history)
        self.assertFalse(self.window.document.dirty)
        self.assertFalse(self.window._launch_debug_after_config)
        self.assertFalse((self.root / BuildConfiguration.IDE_DIRECTORY).exists())


if __name__ == "__main__":
    unittest.main()
