from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from model.build_configuration import BuildConfiguration
from state.document import ProjectDocument
from ui.main_window import MainWindow


class ExecutionLogsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.window = MainWindow()
        self.window.document = ProjectDocument.create_default()
        self.window.current_file = self.root / "project.suproj"
        self.window.document.set_build_configuration(BuildConfiguration(
            auto_toolchain=False, cmake_generator="Ninja", platform="native",
            compiler="g++", cmake_path="cmake", debugger="gdb",
        ))
        self.window.refresh_project_tree()
        self.window.open_code_file(self.window.document.program.code_files[0].id)
        self.window.document.dirty = False
        self.application.processEvents()

    def tearDown(self):
        self.window.debug_poll_timer.stop()
        self.window._close_debug_session()
        self.window.process_runner.shutdown()
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def guarded_dialogs(self):
        """Execution commands must report in output panes, never show dialogs."""
        stack = patch("ui.main_window.QMessageBox")
        box = stack.start()
        for method in ("question", "information", "warning", "critical"):
            getattr(box, method).side_effect = AssertionError(f"unexpected QMessageBox.{method}")
        self.addCleanup(stack.stop)
        dialog = patch("ui.main_window.BuildConfigurationDialog",
                       side_effect=AssertionError("unexpected environment dialog"))
        dialog.start()
        self.addCleanup(dialog.stop)

    def test_build_rebuild_and_clean_start_without_confirmation(self):
        self.guarded_dialogs()
        window = self.window
        plan = window.build_manager.plan(self.root, window.document.get_build_configuration(), "build")
        with patch("ui.main_window.resolve_executable", return_value="cmake"), \
             patch.object(window.build_manager, "generate", return_value=(MagicMock(), [])), \
             patch.object(window.process_runner, "start") as start:
            for operation in ("build", "rebuild", "clean"):
                with self.subTest(operation=operation):
                    if operation == "clean":
                        plan.build_dir.mkdir(parents=True, exist_ok=True)
                        (plan.build_dir / "CMakeCache.txt").write_text("cache", encoding="utf-8")
                    window.build_cpp_project(operation)
                    self.assertIs(window.bottom_tabs.currentWidget(), window.output_panel.build_log)
                    self.assertIn("[开始]" if operation != "clean" else "[开始] 清理", window.output_panel.build_log.toPlainText())
            self.assertEqual(start.call_count, 3)
        self.assertFalse(window.process_runner.active)

    def test_missing_or_incomplete_managed_tools_are_logged_without_starting(self):
        self.guarded_dialogs()
        window = self.window
        config = BuildConfiguration(auto_toolchain=True, cmake_generator="Ninja", platform="native")
        window.document.set_build_configuration(config)
        with patch("ui.main_window.ide_tools_root", return_value=self.root / "tools"), \
             patch("ui.main_window.inspect_bundled_toolchain", return_value={"exists": False, "missing": []}), \
             patch.object(window.process_runner, "start") as start:
            window.build_cpp_project()
            self.assertIn("未找到 IDE 公共构建/调试环境目录", window.output_panel.build_log.toPlainText())
            window.run_project()
            self.assertIn("未找到 IDE 公共构建/调试环境目录", window.output.toPlainText())
            start.assert_not_called()
        with patch("ui.main_window.ide_tools_root", return_value=self.root / "tools"), \
             patch("ui.main_window.inspect_bundled_toolchain", return_value={"exists": True, "missing": ["cmake_path", "debugger"]}):
            window.build_cpp_project()
            self.assertIn("CMake", window.output_panel.build_log.toPlainText())

    def test_run_failures_are_logged_without_dialogs(self):
        self.guarded_dialogs()
        window = self.window
        with patch.object(window.build_manager, "launch_executable", return_value=""):
            window.start_without_debug()
        self.assertIn("当前活动配置尚未生成可执行程序", window.output.toPlainText())
        invalid = BuildConfiguration(auto_toolchain=False, cmake_generator="Ninja", platform="native",
                                     working_directory="missing", executable="program.exe")
        window.document.set_build_configuration(invalid)
        with patch.object(window.build_manager, "launch_executable", return_value="program.exe"):
            window.start_without_debug()
        self.assertIn("工作目录不存在", window.output.toPlainText())
        valid = BuildConfiguration(auto_toolchain=False, cmake_generator="Ninja", platform="native",
                                   executable="program.exe")
        window.document.set_build_configuration(valid)
        with patch.object(window.build_manager, "launch_executable", return_value="program.exe"), \
             patch.object(window.process_runner, "start", side_effect=ValueError("runner failed")):
            window.start_without_debug()
        self.assertIn("无法启动程序：runner failed", window.output.toPlainText())

    def test_debugger_failure_closes_session_restores_actions_and_logs(self):
        self.guarded_dialogs()
        window = self.window
        generated = MagicMock(files=[])
        session = MagicMock()
        session.start.side_effect = ValueError("debug adapter failed")
        with patch("ui.main_window.resolve_executable", return_value="gdb"), \
             patch.object(window.build_manager, "launch_executable", return_value="program.exe"), \
             patch.object(window.build_manager, "generate", return_value=(generated, [])), \
             patch("ui.main_window.SourceMap.from_generated", return_value=MagicMock()), \
             patch("ui.main_window.MiDebuggerSession", return_value=session):
            window.run_project()
        self.assertIsNone(window.debug_session)
        self.assertFalse(window.stop_action.isEnabled())
        self.assertIn("无法启动调试器：debug adapter failed", window.output.toPlainText())

    def test_run_with_unsaved_draft_logs_warning_and_still_starts(self):
        self.guarded_dialogs()
        window = self.window
        window.document.dirty = True
        with patch.object(window.build_manager, "launch_executable", return_value="program.exe"), \
             patch.object(window.process_runner, "start") as start:
            window.start_without_debug()
        self.assertIn("未保存修改", window.output.toPlainText())
        start.assert_called_once()


if __name__ == "__main__":
    unittest.main()
