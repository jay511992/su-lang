from __future__ import annotations

from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import QApplication, QDialog

from model.ast import Program
from model.project_templates import create_project
from state.document import ProjectDocument
from storage.recent_projects import RecentProjects
from ui.main_window import MainWindow


class EmptyStartupUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")
        if not QFontDatabase.families():
            for filename in ("msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                font_path = Path("C:/Windows/Fonts") / filename
                if font_path.exists():
                    QFontDatabase.addApplicationFont(str(font_path))

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.history = RecentProjects(self.root / "recent.json")
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch("ui.main_window.RecentProjects", return_value=self.history))
        for target in ("ui.main_window.resolve_toolchain_configuration",
                       "compiler.build_manager.resolve_toolchain_configuration"):
            patches.enter_context(patch(target, side_effect=lambda configuration, _root: configuration))
        self.window = MainWindow()
        self.window.show()
        self.application.processEvents()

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

    def assert_empty_workspace(self):
        window = self.window
        self.assertFalse(window.has_open_project)
        self.assertIsNone(window.current_file)
        self.assertEqual(window.document.program.assemblies, [])
        self.assertEqual(window.document.program.code_files, [])
        self.assertFalse(window.document.dirty)
        self.assertEqual(window.project_tree.topLevelItemCount(), 0)
        self.assertEqual(window.code_tabs.count(), 0)
        self.assertIsNone(window.current_page())
        self.assertIsNone(window.current_editor())
        self.assertIs(window.editor_stack.currentWidget(), window.startup_page)
        self.assertEqual(window.property_panel.table.rowCount(), 0)
        self.assertIsNone(window.property_panel.selection)

    def saved_project(self, name="OpenedProject"):
        path = self.root / name / f"{name}.suproj"
        ProjectDocument(create_project("console", name)).save(path)
        return path

    def test_cold_start_has_no_sample_project_and_keeps_new_open_available(self):
        self.assert_empty_workspace()
        self.assertFalse(self.window.project_panel.search.isEnabled())
        self.assertFalse(self.window.project_panel.collapse_action.isEnabled())
        self.assertFalse(self.window.project_panel.locate_action.isEnabled())
        self.assertEqual(self.window.document_status.text(), "未打开项目")
        self.assertEqual(self.window.property_panel.title.text(), "未打开项目")
        self.assertIn("未打开项目", self.window.windowTitle())
        for action_name in ("save_action", "save_all_action", "save_as_action", "save_source_action",
                            "new_file_action", "new_page_action", "add_reference_action",
                            "run_action", "start_without_debug_action", "build_action", "rebuild_action",
                            "clean_action", "generate_cpp_action", "export_cpp_action", "check_action",
                            "environment_action", "preview_action", "breakpoint_action", "remove_breakpoints_action",
                            "undo_action", "redo_action", "close_page_action"):
            with self.subTest(action=action_name):
                self.assertFalse(getattr(self.window, action_name).isEnabled())
        self.assertTrue(self.window.new_action.isEnabled())
        self.assertTrue(self.window.open_action.isEnabled())

    def test_project_commands_without_project_do_not_prompt_or_write(self):
        before = self.window.document.snapshot().to_dict()
        with ExitStack() as stack:
            for target in ("QMessageBox.question", "QMessageBox.warning", "QMessageBox.critical",
                           "QFileDialog.getSaveFileName", "QFileDialog.getExistingDirectory",
                           "BuildConfigurationDialog", "ModuleReferenceDialog", "NewCodeFileDialog"):
                stack.enter_context(patch(f"ui.main_window.{target}",
                                         side_effect=AssertionError(f"Unexpected prompt: {target}")))
            save = stack.enter_context(patch.object(self.window.document, "save"))
            generate = stack.enter_context(patch.object(self.window.build_manager, "generate"))
            build = stack.enter_context(patch.object(self.window.build_manager, "build"))
            start = stack.enter_context(patch.object(self.window.process_runner, "start"))
            export = stack.enter_context(patch("ui.main_window.CProjectExporter"))
            stack.enter_context(patch.object(self.window, "_project_root", return_value=self.root))
            for command in (self.window.save_project, self.window.save_as_project,
                            self.window.save_source_file, self.window.new_code_file,
                            self.window.new_subroutine, self.window.add_module_reference,
                            self.window.generate_cpp_project, self.window.export_cpp_project,
                            self.window.build_cpp_project, self.window.run_project,
                            self.window.start_without_debug, self.window.configure_build_environment,
                            self.window.check_project, self.window.undo_current, self.window.redo_current):
                with self.subTest(command=command.__name__):
                    command()
            self.window._save_to(self.root / "unexpected.suproj")
            for operation in (save, generate, build, start, export):
                operation.assert_not_called()
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assert_empty_workspace()

    def test_cancelled_new_and_open_keep_workspace_empty(self):
        with patch("ui.main_window.ProjectTemplateDialog") as dialog_type:
            dialog_type.return_value.exec.return_value = QDialog.DialogCode.Rejected
            self.assertFalse(self.window.new_project_from_template())
        with patch("ui.main_window.QFileDialog.getOpenFileName", return_value=("", "")):
            self.window.open_project()
        self.assert_empty_workspace()

    def test_failed_open_keeps_workspace_empty(self):
        with patch("ui.main_window.QMessageBox.warning") as warning:
            self.assertFalse(self.window.open_project_path(str(self.root / "missing.suproj")))
            warning.assert_called_once()
        path = self.root / "invalid.suproj"
        path.write_text("invalid project", encoding="utf-8")
        with patch("ui.main_window.QMessageBox.critical") as critical:
            self.assertFalse(self.window.open_project_path(str(path)))
            critical.assert_called_once()
        self.assert_empty_workspace()

    def test_failed_new_project_keeps_workspace_empty(self):
        with patch("ui.main_window.ProjectTemplateDialog") as dialog_type, \
             patch.object(ProjectDocument, "save", side_effect=OSError("Read-only directory")), \
             patch("ui.main_window.QMessageBox.warning") as warning:
            dialog_type.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog_type.return_value.values.return_value = ("console", "NewProject", str(self.root))
            self.assertFalse(self.window.new_project_from_template())
            warning.assert_called_once()
        self.assert_empty_workspace()

    def test_failed_new_project_keeps_current_document_and_page(self):
        current_path = self.saved_project()
        self.assertTrue(self.window.open_project_path(str(current_path)))
        document = self.window.document
        page = self.window.current_page()
        with patch("ui.main_window.ProjectTemplateDialog") as dialog_type, \
             patch.object(ProjectDocument, "save", side_effect=OSError("Read-only directory")), \
             patch("ui.main_window.QMessageBox.warning") as warning:
            dialog_type.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog_type.return_value.values.return_value = ("console", "FailedProject", str(self.root))
            self.assertFalse(self.window.new_project_from_template())
            warning.assert_called_once()
        self.assertIs(self.window.document, document)
        self.assertIs(self.window.current_page(), page)
        self.assertEqual(self.window.current_file, current_path)
        self.assertTrue(self.window.has_open_project)

    def test_new_project_from_home_creates_project_and_enables_actions(self):
        with patch("ui.main_window.ProjectTemplateDialog") as dialog_type:
            dialog_type.return_value.exec.return_value = QDialog.DialogCode.Accepted
            dialog_type.return_value.values.return_value = ("console", "NewProject", str(self.root))
            self.assertTrue(self.window.new_project_from_template())
        self.assertTrue(self.window.has_open_project)
        self.assertEqual(self.window.document.program.name, "NewProject")
        self.assertTrue(self.window.current_file.is_file())
        self.assertEqual(ProjectDocument.load(self.window.current_file).program.name, "NewProject")
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 1)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertTrue(self.window.project_panel.search.isEnabled())
        self.assertTrue(self.window.save_action.isEnabled())
        self.assertTrue(self.window.build_action.isEnabled())
        self.assertTrue(self.window.run_action.isEnabled())
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.code_tabs)

    def test_open_project_restores_tree_and_actions(self):
        path = self.saved_project()
        self.window.startup_page.open_project_requested.emit(str(path))
        self.assertTrue(self.window.has_open_project)
        self.assertEqual(self.window.current_file, path)
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 1)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertTrue(self.window.save_action.isEnabled())
        self.assertTrue(self.window.build_action.isEnabled())
        self.assertTrue(self.window.run_action.isEnabled())
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.code_tabs)

    def test_returning_home_preserves_project_and_source_draft(self):
        self.assertTrue(self.window.open_project_path(str(self.saved_project())))
        document = self.window.document
        page = self.window.current_page()
        page.set_mode("source")
        page.editor.moveCursor(QTextCursor.MoveOperation.End)
        page.editor.insertPlainText("\n// pending draft")
        draft = page.read_source()
        self.window.show_startup_page()
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.startup_page)
        self.assertTrue(self.window.has_open_project)
        self.assertIs(self.window.document, document)
        self.assertIs(self.window.current_page(), page)
        self.assertEqual(page.read_source(), draft)
        self.assertTrue(page.has_pending)
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 1)
        self.window.open_code_file(page.code_file_id)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(self.window.current_page().read_source(), draft)
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.code_tabs)

    def test_closing_last_code_page_keeps_project_open(self):
        self.assertTrue(self.window.open_project_path(str(self.saved_project())))
        document = self.window.document
        file_id = document.program.code_files[0].id
        self.window.close_current_page()
        self.assertTrue(self.window.has_open_project)
        self.assertIs(self.window.document, document)
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 1)
        self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.empty_editor)
        self.assertTrue(self.window.build_action.isEnabled())
        self.assertFalse(self.window.close_page_action.isEnabled())
        self.window.open_code_file(file_id)
        self.assertEqual(self.window.code_tabs.count(), 1)

    def test_opening_project_without_code_files_is_not_a_startup_placeholder(self):
        path = self.root / "Empty.suproj"
        ProjectDocument(Program(name="Empty")).save(path)
        self.assertTrue(self.window.open_project_path(str(path)))
        self.assertTrue(self.window.has_open_project)
        self.assertEqual(self.window.document.program.name, "Empty")
        self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 1)
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.empty_editor)
        self.assertTrue(self.window.save_action.isEnabled())
        self.assertTrue(self.window.build_action.isEnabled())


if __name__ == "__main__":
    unittest.main()
