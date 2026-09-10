from __future__ import annotations

import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox

from model.ast import Assembly, Program, Statement, Subroutine
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from ui.main_window import MainWindow


class BreakpointListUiTests(unittest.TestCase):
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
        for target in ("ui.main_window.resolve_toolchain_configuration",
                       "compiler.build_manager.resolve_toolchain_configuration"):
            resolver = patch(target, side_effect=lambda configuration, _root: configuration)
            resolver.start()
            self.addCleanup(resolver.stop)
        self.first = Statement(text="value = 1;")
        self.second = Statement(text="value = 2;")
        self.routine = Subroutine(name="主程序", statements=[self.first, self.second])
        self.window = MainWindow()
        self.window._close_all_tabs_without_prompt()
        self.window.document = ProjectDocument(Program(name="断点列表测试", assemblies=[
            Assembly(name="主程序集", subroutines=[self.routine]),
        ]))
        self.window.current_file = None
        self.window.refresh_project_tree()
        self.file_id = self.window.document.program.code_files[0].id
        self.window.open_code_file(self.file_id)
        self.window.show()
        self.application.processEvents()
        self.panel = self.window.output_panel.breakpoints

    def tearDown(self):
        self.window._restart_requested = False
        self.window.process_runner.shutdown()
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def line(self, statement):
        return self.window.document.get_statement_line_ranges(self.file_id)[statement.id][0]

    def toggle(self, statement):
        self.window._on_breakpoint_requested(self.file_id, self.line(statement))

    def test_debug_window_action_opens_breakpoints_and_shows_source_details(self):
        self.toggle(self.second)
        self.assertEqual(self.panel.columnCount(), 5)
        self.assertEqual([self.panel.horizontalHeaderItem(index).text() for index in range(5)],
                         ["状态", "文件", "行号", "子程序", "代码"])
        self.assertEqual(self.panel.rowCount(), 1)
        self.assertIn("启用", self.panel.item(0, 0).text())
        self.assertIn(self.window.document.get_code_file(self.file_id).name,
                      self.panel.item(0, 1).text())
        self.assertEqual(int(self.panel.item(0, 2).text()), self.line(self.second))
        self.assertEqual(self.panel.item(0, 3).text(), f"主程序集.{self.routine.name}")
        self.assertIn(self.second.text, self.panel.item(0, 4).text())
        debug_menu = next(menu for menu in self.window.menuBar().findChildren(QMenu)
                          if menu.title().startswith("调试"))
        windows_menu = next(action.menu() for action in debug_menu.actions()
                            if action.menu() and "窗口" in action.text())
        self.assertIn(self.window.show_breakpoints_action, windows_menu.actions())
        self.window.bottom_dock.hide()
        self.window.show_breakpoints_action.trigger()
        self.assertTrue(self.window.bottom_dock.isVisible())
        self.assertIs(self.window.bottom_tabs.currentWidget(), self.panel)
        self.assertEqual(self.window.bottom_tabs.tabText(self.window.bottom_tabs.indexOf(self.panel)), "断点")

    def test_toggle_remove_all_and_shared_undo_redo_refresh_list(self):
        self.toggle(self.first)
        self.assertEqual(self.panel.rowCount(), 1)
        self.window.undo_current()
        self.assertEqual(self.panel.rowCount(), 0)
        self.window.redo_current()
        self.assertEqual(self.panel.rowCount(), 1)
        self.toggle(self.first)
        self.assertEqual(self.panel.rowCount(), 0)
        self.toggle(self.first)
        self.toggle(self.second)
        self.assertEqual(self.panel.rowCount(), 2)
        self.window.remove_breakpoints_action.trigger()
        self.assertEqual(self.panel.rowCount(), 0)
        self.assertEqual(self.window.document.get_debug_breakpoints(), [])
        self.window.undo_current()
        self.assertEqual(self.panel.rowCount(), 2)

    def test_table_body_edit_moves_list_line_and_statement_removal_clears_it(self):
        self.toggle(self.second)
        before_line = self.line(self.second)
        editor = SubroutineEditor(self.window.document, self.routine.id)
        editor.replace_body("value = 0;\nvalue = 1;\nvalue = 2;")
        self.window._on_document_changed()
        self.assertEqual(int(self.panel.item(0, 2).text()), before_line + 1)
        self.assertIn(self.second.text, self.panel.item(0, 4).text())
        self.window.undo_current()
        self.assertEqual(int(self.panel.item(0, 2).text()), before_line)
        self.window.redo_current()
        self.assertEqual(int(self.panel.item(0, 2).text()), before_line + 1)
        editor.delete_rows("statements", [self.second.id])
        self.window._on_document_changed()
        self.assertEqual(self.panel.rowCount(), 0)
        self.window.undo_current()
        self.assertEqual(self.panel.rowCount(), 1)

    def test_disabled_breakpoint_is_visible_and_refresh_does_not_change_document(self):
        self.toggle(self.second)
        entries = self.window.document.get_debug_breakpoints()
        entries[0]["enabled"] = False
        self.window.document.set_debug_breakpoints(entries)
        self.window.document.dirty = False
        before = self.window.document.snapshot().to_dict()
        history = list(self.window.document.history.past)
        for _ in range(2):
            self.window.refresh_project_tree()
            self.window.show_breakpoints_action.trigger()
        self.assertEqual(self.panel.rowCount(), 1)
        self.assertIn("禁用", self.panel.item(0, 0).text())
        self.assertFalse(self.window.current_page().editor._breakpoint_lines)
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertEqual(self.window.document.history.past, history)
        self.assertFalse(self.window.document.dirty)

    def test_enter_and_double_click_reopen_source_at_breakpoint(self):
        self.toggle(self.second)
        line = self.line(self.second)
        self.window._close_all_tabs_without_prompt()
        self.window.show_breakpoints_action.trigger()
        self.panel.setCurrentCell(0, 2)
        self.panel.setFocus()
        self.application.processEvents()
        activated = QSignalSpy(self.panel.breakpoint_activated)
        QTest.keyClick(self.panel, Qt.Key.Key_Return)
        self.assertEqual(activated.count(), 1)
        self.assertEqual(activated.at(0), [self.file_id, line])
        self.assertEqual(self.window.current_page().code_file_id, self.file_id)
        self.assertEqual(self.window.current_page().mode, "source")
        self.assertEqual(self.window.current_page().editor.textCursor().blockNumber() + 1, line)
        self.window._close_all_tabs_without_prompt()
        self.panel.setFocus()
        self.application.processEvents()
        position = self.panel.visualItemRect(self.panel.item(0, 4)).center()
        QTest.mouseClick(self.panel.viewport(), Qt.MouseButton.LeftButton, pos=position)
        QTest.mouseDClick(self.panel.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(activated.count(), 2)
        self.assertEqual(self.window.current_page().code_file_id, self.file_id)
        self.assertEqual(self.window.current_page().editor.textCursor().blockNumber() + 1, line)

    def test_navigating_from_list_commits_draft_and_follows_statement(self):
        self.toggle(self.second)
        old_line = self.line(self.second)
        page = self.window.current_page()
        self.assertTrue(page.set_mode("source"))
        block = page.editor.document().findBlockByNumber(self.line(self.first) - 1)
        cursor = page.editor.textCursor()
        cursor.setPosition(block.position())
        cursor.insertText("value = 0;\n")
        self.assertTrue(page.has_pending)
        self.assertEqual(int(self.panel.item(0, 2).text()), old_line)
        self.window.show_breakpoints_action.trigger()
        self.panel.setCurrentCell(0, 2)
        self.panel.setFocus()
        QTest.keyClick(self.panel, Qt.Key.Key_Return)
        self.assertFalse(page.has_pending)
        self.assertEqual(self.line(self.second), old_line + 1)
        self.assertEqual(int(self.panel.item(0, 2).text()), old_line + 1)
        self.assertEqual(page.editor.textCursor().blockNumber() + 1, old_line + 1)
        self.assertIn(self.second.text, page.editor.textCursor().block().text())

    def test_output_clear_cannot_hide_persisted_breakpoints(self):
        self.toggle(self.first)
        self.window.show_breakpoints_action.trigger()
        before = self.window.document.snapshot().to_dict()
        history = list(self.window.document.history.past)
        self.assertFalse(self.window.output_panel.clear_button.isEnabled())
        self.window.output_panel.clear_current()
        self.assertEqual(self.panel.rowCount(), 1)
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.assertEqual(self.window.document.history.past, history)
        self.window.output_panel.show_tab("输出")
        self.assertTrue(self.window.output_panel.clear_button.isEnabled())
        self.window.output_panel.output.setPlainText("可清空的运行记录")
        self.window.output_panel.clear_current()
        self.assertEqual(self.window.output_panel.output.toPlainText(), "")
        self.assertEqual(self.panel.rowCount(), 1)

    def test_remove_file_and_new_project_drop_obsolete_breakpoint_rows(self):
        self.toggle(self.first)
        with patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes):
            self.window.remove_code_file(self.file_id)
        self.assertEqual(self.panel.rowCount(), 0)
        self.window.undo_current()
        self.assertEqual(self.panel.rowCount(), 1)
        with patch("ui.main_window.ProjectTemplateDialog") as dialog_type, \
             patch.object(self.window, "_confirm_discard_or_save", return_value=True):
            dialog = dialog_type.return_value
            dialog.exec.return_value = QDialog.DialogCode.Accepted
            dialog.values.return_value = ("console", "全新项目")
            self.assertTrue(self.window.new_project_from_template())
        self.assertEqual(self.panel.rowCount(), 0)
        self.assertEqual(self.window.document.get_debug_breakpoints(), [])
        self.assertFalse(self.window.document.dirty)


if __name__ == "__main__":
    unittest.main()
