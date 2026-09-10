from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QAbstractItemView, QMessageBox, QTabWidget

from app import CodeEditor, CodePage, MainWindow
from model import Assembly, DataType, Parameter, Program, Statement, Subroutine, Variable
from state.document import ProjectDocument
from ui.panels import NODE_ROLE, walk_tree


class LayoutTests(unittest.TestCase):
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
        self.window = MainWindow()
        self.window.show()
        self.application.processEvents()

    def tearDown(self):
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def install_fixture(self):
        first = Subroutine(
            name="启动", parameters=[Parameter(name="标题", type=DataType("文本型"))],
            variables=[Variable(name="计数", type=DataType("整数型"))],
            statements=[Statement(text="返回（）")],
        )
        second = Subroutine(name="计算", return_type=DataType("整数型"))
        other = Subroutine(name="读取配置")
        program = Program(name="布局测试", assemblies=[
            Assembly(name="主程序集", subroutines=[first, second]),
            Assembly(name="配置模块", subroutines=[other]),
        ])
        self.window._close_all_tabs_without_prompt()
        self.window.document = ProjectDocument(program)
        self.window.current_file = None
        self.window.refresh_project_tree()
        self.window.open_code_page(first.id)
        self.application.processEvents()
        return first, second, other

    def test_compatibility_entry_and_four_regions(self):
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.startup_page)
        self.assertFalse(self.window.has_open_project)
        self.assertIsNone(self.window.current_page())
        self.assertIsNone(self.window.current_editor())
        self.assertEqual(self.window.project_tree.topLevelItemCount(), 0)
        self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertEqual(self.window.left_tabs.count(), 2)
        self.assertEqual(self.window.bottom_tabs.count(), 9)
        self.assertEqual(self.window.code_tabs.tabPosition(), QTabWidget.TabPosition.South)
        for dock, area in (
            (self.window.project_dock, Qt.DockWidgetArea.LeftDockWidgetArea),
            (self.window.property_dock, Qt.DockWidgetArea.RightDockWidgetArea),
            (self.window.bottom_dock, Qt.DockWidgetArea.BottomDockWidgetArea),
        ):
            self.assertEqual(self.window.dockWidgetArea(dock), area)
            self.assertTrue(dock.isVisible())
        self.assertGreater(self.window.editor_stack.width(), 500)
        self.assertFalse(self.window.document.dirty)

    def test_panel_toggle_actions_track_close_and_restore_layout(self):
        before = self.window.document.snapshot().to_dict()
        for dock, action in (
            (self.window.project_dock, self.window.project_panel_action),
            (self.window.property_dock, self.window.property_panel_action),
            (self.window.bottom_dock, self.window.bottom_panel_action),
        ):
            dock.close()
            self.application.processEvents()
            self.assertFalse(action.isChecked())
            action.trigger()
            self.application.processEvents()
            self.assertTrue(dock.isVisible())
        self.window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.window.property_dock)
        self.window.bottom_dock.hide()
        self.window.reset_layout_action.trigger()
        self.application.processEvents()
        self.assertEqual(self.window.dockWidgetArea(self.window.property_dock), Qt.DockWidgetArea.RightDockWidgetArea)
        self.assertTrue(self.window.bottom_panel_action.isChecked())
        self.assertEqual(before, self.window.document.snapshot().to_dict())

    def test_real_navigation_retains_draft_and_prevents_duplicate_tabs(self):
        first, second, other = self.install_fixture()
        page = self.window.current_page()
        self.assertEqual(page.object_combo.currentText(), "主程序集")
        self.assertEqual(page.member_combo.count(), 2)
        self.assertLess(abs(page.object_combo.y() - page.member_combo.y()), 3)
        page.set_mode("source")
        page.editor.moveCursor(QTextCursor.MoveOperation.End)
        page.editor.insertPlainText("\n尚未输入完整（")
        draft = page.read_source()
        page.member_combo.activated.emit(page.member_combo.findData(second.id))
        self.assertEqual(self.window.current_page().subroutine_id, second.id)
        self.window.open_code_page(first.id)
        self.assertEqual(self.window.current_page().read_source(), draft)
        self.assertTrue(self.window.property_panel.notice.isVisible())
        self.assertEqual(self.window.code_tabs.count(), 1)
        page.object_combo.activated.emit(page.object_combo.findData(self.window.document.program.assemblies[1].id))
        self.assertEqual(self.window.current_page().subroutine_id, other.id)
        self.window.open_code_page(other.id)
        self.assertEqual(self.window.code_tabs.count(), 2)
        self.window.code_tabs.tabBar().moveTab(1, 0)
        self.assertEqual(self.window.current_page().subroutine_id, other.id)
        self.window.open_code_page(first.id)
        self.assertEqual(self.window.current_page().read_source(), draft)

    def test_properties_and_library_do_not_mutate_document(self):
        first, second, other = self.install_fixture()
        before = self.window.document.snapshot().to_dict()
        source = self.window.current_page().read_source()
        tree = self.window.project_tree
        parameter = next(item for item in walk_tree(tree) if item.data(0, NODE_ROLE) == ("parameter", first.parameters[0].id))
        tree.setCurrentItem(parameter)
        self.assertEqual(self.window.property_panel.title.text(), "参数")
        self.assertEqual(self.window.property_panel.table.item(0, 1).text(), "标题")
        self.assertEqual(self.window.property_panel.table.editTriggers(), QAbstractItemView.EditTrigger.NoEditTriggers)
        self.window.left_tabs.setCurrentIndex(1)
        category = self.window.library_tree.topLevelItem(0)
        self.window.library_tree.itemDoubleClicked.emit(category, 0)
        self.window.library_tree.itemDoubleClicked.emit(category.child(0), 0)
        self.assertEqual(self.window.current_page().read_source(), source)
        self.assertEqual(before, self.window.document.snapshot().to_dict())

    def test_project_filter_and_tree_expansion_survive_refresh(self):
        first, second, other = self.install_fixture()
        self.window.project_panel.search.setText("读取配置")
        first_item = next(item for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE) == ("subroutine", first.id))
        other_item = next(item for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE) == ("subroutine", other.id))
        self.assertTrue(first_item.isHidden())
        self.assertFalse(other_item.isHidden())
        self.window.project_panel.search.clear()
        assembly_id = self.window.document.program.assemblies[1].id
        assembly_item = next(item for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE) == ("assembly", assembly_id))
        assembly_item.setExpanded(False)
        self.window.refresh_project_tree()
        refreshed = next(item for item in walk_tree(self.window.project_tree) if item.data(0, NODE_ROLE) == ("assembly", assembly_id))
        self.assertFalse(refreshed.isExpanded())

    def test_closing_last_page_shows_empty_state_and_reopen(self):
        self.install_fixture()
        node_id = self.window.current_page().subroutine_id
        self.window.close_current_page()
        self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.empty_editor)
        self.assertFalse(self.window.close_page_action.isEnabled())
        item = next(item for item in walk_tree(self.window.project_tree)
                    if item.data(0, NODE_ROLE) == ("subroutine", node_id))
        self.window.project_tree.itemActivated.emit(item, 0)
        self.assertIs(self.window.editor_stack.currentWidget(), self.window.code_tabs)
        self.assertTrue(self.window.close_page_action.isEnabled())

    def test_closing_dirty_page_cancel_or_save_cancel_retains_draft(self):
        self.install_fixture()
        page = self.window.current_page()
        page.editor.insertPlainText("编辑草稿")
        draft = page.read_source()
        with patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Cancel):
            self.window.close_current_page()
        self.assertEqual(self.window.current_page().read_source(), draft)
        with patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Save), \
             patch("ui.main_window.QFileDialog.getSaveFileName", return_value=("", "")):
            self.window.close_current_page()
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(self.window.current_page().read_source(), draft)

    def test_code_read_write_save_updates_navigation_and_properties(self):
        first, second, other = self.install_fixture()
        self.window.open_code_page(second.id)
        self.window.open_code_page(first.id)
        self.window.current_page().set_mode("source")
        source = self.window.read_current_code_source().replace(".子程序 启动,", ".子程序 初始化,")
        self.window.current_editor().setPlainText(source)
        self.window.current_editor().document().setModified(True)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "布局测试.eproj"
            with patch("ui.main_window.QMessageBox.critical") as failure:
                self.window._save_to(path)
                failure.assert_not_called()
            loaded = ProjectDocument.load(path)
            self.assertEqual(loaded.get_subroutine(first.id).name, "初始化")
            self.assertEqual(loaded.get_subroutine(first.id).parameters[0].id, first.parameters[0].id)
            self.assertEqual(self.window.current_page().member_combo.currentText(), "初始化")
            self.assertEqual(self.window.code_tabs.tabText(self.window.code_tabs.currentIndex()), "主程序集")
            self.assertEqual(self.window.property_panel.table.item(0, 1).text(), "初始化")
            self.assertFalse(self.window.document.dirty)
            self.assertFalse(self.window.current_editor().document().isModified())
            self.assertEqual(self.window.document_status.text(), "已保存")

    def test_shortcuts_are_unique_and_output_check_is_honest(self):
        self.install_fixture()
        self.assertEqual(self.window.new_action.shortcut().toString(), "Ctrl+N")
        self.assertEqual(self.window.new_page_action.shortcut().toString(), "Ctrl+Shift+N")
        self.assertFalse(self.window.stop_action.isEnabled())
        self.window.bottom_dock.hide()
        self.window.check_action.trigger()
        self.assertTrue(self.window.bottom_dock.isVisible())
        self.assertIn("尚未执行或编译代码", self.window.output.toPlainText())
        self.window.output_panel.clear_button.click()
        self.assertEqual(self.window.output.toPlainText(), "")

    def test_small_window_and_status_are_usable(self):
        self.install_fixture()
        self.window.resize(1000, 650)
        self.application.processEvents()
        self.assertGreaterEqual(self.window.editor_stack.width(), 400)
        self.assertGreaterEqual(self.window.editor_stack.height(), 240)
        self.window.current_editor().setFocus()
        self.window.current_editor().moveCursor(QTextCursor.MoveOperation.End)
        self.application.processEvents()
        cursor = self.window.current_editor().textCursor()
        self.assertEqual(self.window.cursor_status.text(), f"行 {cursor.blockNumber() + 1}，列 {cursor.positionInBlock() + 1}")
        self.assertTrue(self.window.isVisible())
        QTest.qWait(10)


    def test_code_file_tabs_are_independent_and_same_file_does_not_duplicate(self):
        first, second, other = self.install_fixture()
        first_file = self.window.document.code_file_for_node(first.id)
        other_file = self.window.document.code_file_for_node(other.id)
        self.assertIsNotNone(first_file)
        self.assertIsNotNone(other_file)
        self.assertNotEqual(first_file.id, other_file.id)
        self.window.open_code_page(first.id)
        self.window.open_code_page(second.id)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(self.window.current_page().code_file_id, first_file.id)
        self.window.open_code_page(other.id)
        self.assertEqual(self.window.code_tabs.count(), 2)
        self.assertEqual(self.window.current_page().code_file_id, other_file.id)
        file_item = next(item for item in walk_tree(self.window.project_tree)
                         if item.data(0, NODE_ROLE) == ("code_file", first_file.id))
        self.window.project_tree.setCurrentItem(file_item)
        self.application.processEvents()
        self.assertEqual(self.window.current_page().code_file_id, first_file.id)
        self.assertEqual(self.window.property_panel.title.text(), "代码文件")
        self.assertEqual(self.window.code_tabs.tabText(self.window.code_tabs.currentIndex()), first_file.name)

    def test_new_code_file_creates_tab_and_persists_sidecar(self):
        self.install_fixture()
        before_files = len(self.window.document.program.code_files)
        before_tabs = self.window.code_tabs.count()
        with tempfile.TemporaryDirectory() as directory:
            project_path = Path(directory) / "界面多文件.eproj"
            self.window.current_file = project_path
            # The command still uses QFileDialog; select a fresh target in an
            # isolated project so an existing checkout file cannot open the
            # overwrite-protection error dialog and hang headless tests.
            source_path = Path(directory) / "新建代码文件.e"
            with patch("ui.main_window.QFileDialog.getSaveFileName", return_value=(str(source_path), "")) as choose, \
                 patch("ui.main_window.QMessageBox.critical") as critical:
                self.window.new_file_action.trigger()
            choose.assert_called_once()
            critical.assert_not_called()
            self.application.processEvents()
            self.assertEqual(len(self.window.document.program.code_files), before_files + 1)
            self.assertEqual(self.window.code_tabs.count(), before_tabs + 1)
            created = self.window.document.program.code_files[-1]
            self.assertEqual(self.window.current_page().code_file_id, created.id)
            self.assertTrue(source_path.exists())
            self.window._save_to(project_path)
            self.assertTrue((Path(directory) / created.relative_path).exists())
            loaded = ProjectDocument.load(project_path)
            self.assertEqual(
                [(item.id, item.relative_path) for item in loaded.program.code_files],
                [(item.id, item.relative_path) for item in self.window.document.program.code_files],
            )


if __name__ == "__main__":
    unittest.main()
