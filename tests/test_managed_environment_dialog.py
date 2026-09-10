from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from model.build_configuration import BuildConfiguration
from ui.build_environment_dialog import BuildConfigurationDialog


class ManagedEnvironmentDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def dialog(self, configuration=None):
        dialog = BuildConfigurationDialog(configuration or BuildConfiguration(), project_root=self.directory.name)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def wait_until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(predicate())

    def test_existing_custom_directories_round_trip_until_restored(self):
        configuration = BuildConfiguration(
            build_dir="cache/build", output_dir="cache/source", debug_dir="cache/debug",
            working_directory="assets", executable="custom/application.exe",
            arguments=["hello world"], environment={"MODE": "test"},
        )
        dialog = self.dialog(configuration)
        self.assertEqual(dialog.values(), configuration)
        dialog.restore_directories_button.click()
        restored = dialog.values()
        self.assertEqual(restored.build_dir, BuildConfiguration.DEFAULT_BUILD_DIR)
        self.assertEqual(restored.output_dir, BuildConfiguration.DEFAULT_OUTPUT_DIR)
        self.assertEqual(restored.debug_dir, BuildConfiguration.DEFAULT_DEBUG_DIR)
        self.assertEqual(restored.working_directory, "")
        self.assertEqual(restored.executable, configuration.executable)
        self.assertEqual(restored.arguments, configuration.arguments)
        self.assertEqual(restored.environment, configuration.environment)
        self.assertFalse((Path(self.directory.name) / BuildConfiguration.IDE_DIRECTORY).exists())

    def test_defaults_explain_automatic_launch_and_visible_tool_directory(self):
        tool_root = Path(self.directory.name) / "IDE" / "tools"
        with patch("ui.build_environment_dialog.ide_tools_root", return_value=tool_root):
            dialog = self.dialog()
        self.assertIn(str(tool_root), dialog.tool_directory_label.text())
        self.assertIn("留空自动选择", dialog.executable_edit.placeholderText())
        self.assertIn("IDE 运行/调试目录", dialog.working_directory_edit.placeholderText())
        self.assertEqual(dialog.debug_dir_edit.text(), BuildConfiguration.DEFAULT_DEBUG_DIR)
        self.assertIn("lldb-mi", dialog.debugger_edit.placeholderText())

    def test_invalid_debug_directory_prevents_acceptance_and_restore_repairs(self):
        dialog = self.dialog()
        dialog.debug_dir_edit.setText("../outside")
        dialog._accept_values()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(dialog.error_label.isHidden())
        dialog.restore_directories_button.click()
        self.assertTrue(dialog.error_label.isHidden())
        dialog._accept_values()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_detection_failure_keeps_dialog_values_and_reports_error(self):
        dialog = self.dialog()
        before = dialog.values()
        with patch("ui.build_environment_dialog.detect_toolchain", side_effect=OSError("tool directory unavailable")):
            dialog.auto_detect_tools()
        self.assertIn("tool directory unavailable", dialog.error_label.text())
        self.assertEqual(dialog.values(), before)

    def test_auto_detection_fills_tools_without_replacing_managed_directories(self):
        configuration = BuildConfiguration(cmake_generator="Ninja", platform="native", debug_dir="runtime/debug", auto_toolchain=False)
        dialog = self.dialog(configuration)
        detected = {"cmake_path": "tools/cmake.exe", "compiler": "tools/g++.exe", "debugger": "tools/gdb.exe"}
        with patch("ui.build_environment_dialog.detect_toolchain", return_value=detected), \
             patch("ui.build_environment_dialog.environment_report", return_value=["environment ready"]):
            dialog.auto_detect_tools()
        updated = dialog.values()
        self.assertEqual(updated.cmake_path, detected["cmake_path"])
        self.assertEqual(updated.compiler, detected["compiler"])
        self.assertEqual(updated.debugger, detected["debugger"])
        self.assertEqual(updated.debug_dir, configuration.debug_dir)
        self.assertEqual(updated.build_dir, configuration.build_dir)
        self.assertEqual(dialog.detection_output.toPlainText(), "environment ready")

    def test_manual_auto_detection_repairs_blank_cmake_before_profile_validation(self):
        dialog = self.dialog(BuildConfiguration(auto_toolchain=False))
        dialog.cmake_edit.clear()
        with patch("ui.build_environment_dialog.detect_toolchain", return_value={"cmake_path": "tools/cmake.exe"}), \
             patch("ui.build_environment_dialog.environment_report", return_value=[]):
            dialog.auto_detect_tools()
        self.assertEqual(dialog.values().cmake_path, "tools/cmake.exe")
        self.assertTrue(dialog.error_label.isHidden())

    def test_managed_gcc_and_ninja_select_compatible_default_generator(self):
        root = Path(self.directory.name) / "tools"
        detected = {"compiler": str(root / "mingw64/bin/g++.exe"), "ninja_path": str(root / "ninja/ninja.exe")}
        with patch("ui.build_environment_dialog.ide_tools_root", return_value=root), \
             patch("ui.build_environment_dialog.resolve_toolchain_configuration", side_effect=lambda config, _root:
                   replace(config, cmake_generator="Ninja", platform="native", compiler=detected["compiler"])), \
             patch("ui.build_environment_dialog.detect_toolchain", return_value=detected), \
             patch("ui.build_environment_dialog.environment_report", return_value=[]):
            dialog = self.dialog()
            dialog.auto_detect_tools()
            self.assertEqual(dialog.generator_edit.currentText(), "Ninja")
            self.assertEqual(dialog.platform_edit.currentText(), "native")
            self.assertEqual(dialog.compiler_edit.text(), detected["compiler"])
            self.assertEqual(dialog.values(), BuildConfiguration())

    def test_external_compiler_or_explicit_platform_preserves_generator(self):
        root = Path(self.directory.name) / "tools"
        for compiler, platform in (("external/g++.exe", "x64"), (str(root / "g++.exe"), "ARM64")):
            with self.subTest(compiler=compiler, platform=platform), \
                 patch("ui.build_environment_dialog.ide_tools_root", return_value=root), \
                 patch("ui.build_environment_dialog.detect_toolchain", return_value={"compiler": compiler, "ninja_path": "ninja"}), \
                 patch("ui.build_environment_dialog.environment_report", return_value=[]):
                dialog = self.dialog(BuildConfiguration(platform=platform, auto_toolchain=False))
                dialog.auto_detect_tools()
                self.assertEqual(dialog.values().cmake_generator, BuildConfiguration().cmake_generator)
                self.assertEqual(dialog.values().platform, platform)
                self.assertEqual(dialog.values().compiler, "")

    def test_managed_mode_disables_manual_tools_and_preserves_selection(self):
        dialog = self.dialog()
        for widget in (dialog.generator_edit, dialog.cmake_edit, dialog.compiler_edit, dialog.debugger_edit):
            self.assertFalse(widget.isEnabled())
        self.assertTrue(dialog.values().auto_toolchain)
        dialog.managed_toolchain_check.setChecked(False)
        for widget in (dialog.generator_edit, dialog.cmake_edit, dialog.debugger_edit):
            self.assertTrue(widget.isEnabled())
        self.assertFalse(dialog.compiler_edit.isEnabled())
        dialog.generator_edit.setCurrentText("Ninja")
        self.assertTrue(dialog.compiler_edit.isEnabled())
        self.assertFalse(dialog.values().auto_toolchain)

    def test_auto_detection_preserves_manual_draft_and_mode_switch_restores_it(self):
        configuration = BuildConfiguration(auto_toolchain=False, cmake_generator="Ninja", platform="native",
                                           compiler="custom/c++.exe", cmake_path="custom/cmake.exe", debugger="custom/gdb.exe")
        dialog = self.dialog(configuration)
        dialog.compiler_edit.setText("changed/c++.exe")
        dialog.managed_toolchain_check.setChecked(True)
        effective = replace(configuration, compiler="managed/g++.exe", cmake_path="managed/cmake.exe", debugger="managed/gdb.exe")
        with patch("ui.build_environment_dialog.resolve_toolchain_configuration", return_value=effective), \
             patch("ui.build_environment_dialog.detect_toolchain", return_value={}), \
             patch("ui.build_environment_dialog.environment_report", return_value=[]):
            dialog.auto_detect_tools()
        self.assertEqual(dialog.compiler_edit.text(), "managed/g++.exe")
        self.assertEqual(dialog.values().compiler, "changed/c++.exe")
        self.assertEqual(dialog.values().cmake_path, configuration.cmake_path)
        dialog.managed_toolchain_check.setChecked(False)
        self.assertEqual(dialog.compiler_edit.text(), "changed/c++.exe")
        self.assertEqual(dialog.cmake_edit.text(), configuration.cmake_path)
        self.assertEqual(dialog.values(), replace(configuration, compiler="changed/c++.exe"))

    def test_install_runs_in_background_and_blocks_close_until_finished(self):
        release = threading.Event()
        started = threading.Event()
        calls = []
        main_thread = threading.get_ident()

        def install(destination, progress):
            calls.append((destination, threading.get_ident()))
            started.set()
            progress("Downloading tools")
            if not release.wait(3):
                raise RuntimeError("test release timed out")

        dialog = self.dialog()
        dialog.show()
        try:
            with patch.dict("sys.modules", {"compiler.toolchain_installer": SimpleNamespace(install_toolchain=install)}), \
                 patch.object(dialog, "auto_detect_tools") as detect:
                dialog.install_button.click()
                self.wait_until(started.is_set)
                self.assertFalse(dialog.buttons.isEnabled())
                self.assertFalse(dialog.install_button.isEnabled())
                dialog.install_tools()
                dialog.reject()
                dialog.accept()
                self.assertFalse(dialog.close())
                self.assertTrue(dialog.isVisible())
                self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
                timer_fired = []
                QTimer.singleShot(0, lambda: timer_fired.append(True))
                self.wait_until(lambda: bool(timer_fired))
                self.assertEqual(len(calls), 1)
                self.assertNotEqual(calls[0][1], main_thread)
                release.set()
                self.wait_until(lambda: dialog._install_thread is None)
                self.assertTrue(dialog.buttons.isEnabled())
                self.assertTrue(dialog.install_button.isEnabled())
                detect.assert_called_once_with()
                self.assertIn("已安装", dialog.detection_output.toPlainText())
        finally:
            release.set()
            self.wait_until(lambda: dialog._install_thread is None)
            dialog.close()

    def test_failed_install_restores_controls_and_can_retry(self):
        def fail(_destination, _progress):
            raise OSError("download unavailable")

        dialog = self.dialog()
        with patch.dict("sys.modules", {"compiler.toolchain_installer": SimpleNamespace(install_toolchain=fail)}), \
             patch.object(dialog, "auto_detect_tools") as detect:
            dialog.install_tools()
            self.wait_until(lambda: dialog._install_thread is None)
            self.assertTrue(dialog.buttons.isEnabled())
            self.assertTrue(dialog.install_button.isEnabled())
            self.assertIn("download unavailable", dialog.error_label.text())
            self.assertIn("重试", dialog.error_label.text())
            detect.assert_not_called()
        with patch.dict("sys.modules", {"compiler.toolchain_installer": SimpleNamespace(install_toolchain=lambda _d, _p: None)}), \
             patch.object(dialog, "auto_detect_tools") as detect:
            dialog.install_tools()
            self.wait_until(lambda: dialog._install_thread is None)
            detect.assert_called_once_with()
            self.assertTrue(dialog.error_label.isHidden())


if __name__ == "__main__":
    unittest.main()
