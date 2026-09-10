from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from compiler.environment import detect_toolchain, environment_report
from model.build_configuration import BuildConfiguration
from ui.build_environment_dialog import BuildConfigurationDialog


class MissingIdeToolsTests(unittest.TestCase):
    """Missing portable tools should produce actionable, non-fatal diagnostics."""

    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])

    def test_missing_ide_tools_directory_is_reported_and_detection_is_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            missing_tools = Path(directory) / "IDE" / "tools"
            configuration = BuildConfiguration()
            with patch("compiler.environment.ide_tools_root", return_value=missing_tools), \
                 patch.dict(os.environ, {"PATH": ""}, clear=True):
                detected = detect_toolchain(project, configuration)
                report = environment_report(configuration, project)

            self.assertEqual(detected["cmake_path"], "")
            self.assertEqual(detected["compiler"], "")
            self.assertEqual(detected["debugger"], "")
            self.assertEqual(detected["ninja_path"], "")
            text = "\n".join(report)
            self.assertIn("目录不存在", text)
            self.assertIn("安装 IDE 构建与调试环境", text)

    def test_environment_dialog_shows_missing_directory_install_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            missing_tools = Path(directory) / "IDE" / "tools"
            with patch("ui.build_environment_dialog.ide_tools_root", return_value=missing_tools), \
                 patch("compiler.environment.ide_tools_root", return_value=missing_tools), \
                 patch.dict(os.environ, {"PATH": ""}, clear=True):
                dialog = BuildConfigurationDialog(BuildConfiguration(), project_root=project)
                try:
                    self.assertIn(str(missing_tools), dialog.tool_directory_label.text())
                    dialog.detect_environment()
                    text = dialog.detection_output.toPlainText()
                    self.assertIn("目录不存在", text)
                    self.assertIn("安装 IDE 构建与调试环境", text)
                finally:
                    dialog.close()
                    dialog.deleteLater()
                    self.application.processEvents()


if __name__ == "__main__":
    unittest.main()
