from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtTest import QAbstractItemModelTester, QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from app import MainWindow
from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, Variable
from state.document import ProjectDocument


class InlineTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        cls.application.setStyle("Fusion")
        if not QFontDatabase.families():
            for name in ("msyh.ttc", "msyhbd.ttc", "consola.ttf"):
                target = Path("C:/Windows/Fonts") / name
                if target.exists():
                    QFontDatabase.addApplicationFont(str(target))

    def setUp(self):
        self.first = Subroutine(name="_启动窗口_创建完毕")
        self.second = Subroutine(name="_按钮1_被单击")
        self.third = Subroutine(
            name="函数1", return_type=DataType("文本型"),
            parameters=[Parameter(name="参数1", type=DataType("文本型"))],
            variables=[Variable(name="消息", type=DataType("文本型"))],
            statements=[Statement(text="信息框（“大家好”，0，，）"), Statement(kind="return", text="返回（“”）")],
        )
        self.assembly = Assembly(name="窗口程序集_启动窗口", subroutines=[self.first, self.second, self.third])
        self.window = MainWindow()
        self.window._close_all_tabs_without_prompt()
        self.window.document = ProjectDocument(Program(name="内嵌表格测试", assemblies=[self.assembly]))
        self.window.refresh_project_tree()
        self.window.open_code_page(self.first.id)
        self.window.show()
        self.application.processEvents()
        self.page = self.window.current_page()

    def tearDown(self):
        self.window._close_all_tabs_without_prompt()
        self.window.document.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.application.processEvents()

    def block(self, node=None):
        return self.page.structured.blocks[(node or self.third).id]

    def edit_cell(self, table, row, column, text):
        index = table.model().index(row, column)
        table.setCurrentIndex(index)
        table.setFocus()
        table.edit(index)
        self.application.processEvents()
        editor = table.cell_delegate.active_editor
        self.assertIsNotNone(editor)
        editor.setCurrentText(text) if hasattr(editor, "setCurrentText") else editor.setText(text)
        return editor

    def test_declarations_inline_in_one_scroll_area(self):
        self.assertEqual(self.page.mode, "table")
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(len(self.page.structured.blocks), 3)
        self.assertEqual(self.window.code_tabs.tabText(0), self.assembly.name)
        top = self.block(self.first)
        middle = self.block(self.second)
        bottom = self.block(self.third)
        self.assertLess(top.y(), middle.y())
        self.assertLess(middle.y(), bottom.y())
        self.assertTrue(top.tables["parameters"].isHidden())
        self.assertTrue(top.tables["variables"].isHidden())
        self.assertTrue(bottom.tables["parameters"].isVisible())
        self.assertEqual(bottom.tables["declaration"].parent(), bottom.tables["parameters"].parent())
        self.assertEqual(bottom.tables["parameters"].y(), bottom.tables["declaration"].height())
        self.assertFalse(bottom.tables["declaration"].verticalHeader().isVisible())
        self.assertIs(bottom.body.parentWidget(), bottom)
        self.assertFalse(bottom.body.horizontalScrollBar().isVisible())
        self.assertFalse(self.window.document.dirty)

    def test_declared_fields_checkboxes_validation_and_model_contract(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["declaration"]
        model = table.model()
        tester = QAbstractItemModelTester(model, QAbstractItemModelTester.FailureReportingMode.Warning)
        self.assertTrue(model.setData(model.index(0, 0), "计算消息"))
        self.assertEqual(self.window.document.get_subroutine(self.third.id).name, "计算消息")
        self.assertEqual(self.page.member_combo.currentText(), "计算消息")
        self.assertTrue(model.setData(model.index(0, 2), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole))
        self.assertTrue(self.window.document.get_subroutine(self.third.id).is_public)
        self.assertFalse(model.setData(model.index(0, 0), self.first.name))
        self.assertIn("重复", self.page.error_label.text())
        self.assertEqual(self.window.document.get_subroutine(self.third.id).name, "计算消息")
        self.assertIn("*", self.window.code_tabs.tabText(0))
        self.assertIsNotNone(tester)

    def test_add_parameter_edit_and_keyboard_move_delete_undo(self):
        self.page.select_subroutine(self.first.id)
        self.page.add_parameter_button.click()
        self.application.processEvents()
        table = self.block(self.first).tables["parameters"]
        self.assertTrue(table.isVisible())
        editor = table.cell_delegate.active_editor
        self.assertIsNotNone(editor)
        editor.setText("标题")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(self.window.document.get_subroutine(self.first.id).parameters[0].name, "标题")
        self.page.add_parameter_button.click()
        editor = table.cell_delegate.active_editor
        editor.setText("次数")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(self.window.document.get_subroutine(self.first.id).parameters[0].name, "次数")
        stable_id = self.window.document.get_subroutine(self.first.id).parameters[0].id
        QTest.keyClick(table, Qt.Key.Key_Delete, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(self.window.document.get_subroutine(self.first.id).parameters), 1)
        self.window.undo_current()
        self.assertEqual(self.window.document.get_subroutine(self.first.id).parameters[0].id, stable_id)

    def test_save_commits_active_cell_and_invalid_cell_blocks_save(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        editor = self.edit_cell(table, 0, 0, "用户名称")
        self.assertTrue(self.page.has_pending)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "表格.eproj"
            with patch("ui.main_window.QMessageBox.critical") as failure:
                self.window._save_to(target)
                failure.assert_not_called()
            loaded = ProjectDocument.load(target)
            self.assertEqual(loaded.get_subroutine(self.third.id).parameters[0].name, "用户名称")
            self.assertEqual(loaded.get_subroutine(self.third.id).parameters[0].id, self.third.parameters[0].id)
            self.assertFalse(self.page.has_pending)
            self.assertFalse(self.window.document.dirty)
            saved = target.read_bytes()
            editor = self.edit_cell(table, 0, 0, "非法 名称")
            with patch("ui.main_window.QMessageBox.critical") as failure:
                self.window._save_to(target)
                failure.assert_called_once()
            self.assertEqual(target.read_bytes(), saved)
            self.assertEqual(editor.text(), "非法 名称")
            self.assertTrue(self.page.has_pending)
            QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_body_text_and_table_share_history_and_save(self):
        self.page.select_subroutine(self.third.id)
        body = self.block().body
        original_id = self.window.document.get_subroutine(self.third.id).statements[0].id
        body.setFocus()
        body.moveCursor(QTextCursor.MoveOperation.End)
        body.insertPlainText("\n\n调试输出（参数1）\n")
        draft = body.toPlainText()
        self.page.sync()
        self.assertEqual(self.window.document.get_subroutine(self.third.id).statements[0].id, original_id)
        table = self.block().tables["variables"]
        table.model().setData(table.model().index(0, 0), "输出内容")
        self.assertEqual(body.toPlainText(), draft)
        self.window.undo_current()
        self.assertEqual(self.window.document.get_subroutine(self.third.id).variables[0].name, "消息")
        self.assertEqual(body.toPlainText(), draft)
        self.window.undo_current()
        self.assertEqual(len(self.window.document.get_subroutine(self.third.id).statements), 2)
        self.window.redo_current()
        self.assertEqual(body.toPlainText(), draft)

    def test_source_round_trip_and_failed_switch_keep_all_drafts(self):
        self.page.select_subroutine(self.third.id)
        before = self.window.document.snapshot().to_dict()
        self.assertTrue(self.page.set_mode("source"))
        self.assertTrue(self.page.set_mode("table"))
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertTrue(self.page.set_mode("source"))
        source = self.page.read_source()
        invalid = source + ".子程序 不允许偷偷添加, 无返回值\n"
        self.page.editor.setPlainText(invalid)
        self.assertFalse(self.page.set_mode("table"))
        self.assertEqual(self.page.mode, "source")
        self.assertEqual(self.page.read_source(), invalid)
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.window.open_code_page(self.second.id)
        self.window.open_code_page(self.third.id)
        self.assertEqual(self.page.read_source(), invalid)
        self.page.editor.setPlainText(source.replace(".子程序 函数1,", ".子程序 新函数,"))
        self.assertTrue(self.page.set_mode("table"))
        self.assertEqual(self.window.document.get_subroutine(self.third.id).name, "新函数")
        self.assertEqual(self.block().tables["declaration"].model().index(0, 0).data(), "新函数")

    def test_other_assembly_source_draft_survives_table_edits(self):
        other = Assembly(name="其他模块", subroutines=[Subroutine(name="读取配置")])
        self.window.document.commit_validated("添加模块", lambda program: program.assemblies.append(other))
        self.window.refresh_project_tree()
        self.window.open_code_page(other.subroutines[0].id)
        other_page = self.window.current_page()
        other_page.set_mode("source")
        other_page.editor.insertPlainText("未完成的声明")
        draft = other_page.read_source()
        self.window.open_code_page(self.third.id)
        self.block().tables["parameters"].model().setData(self.block().tables["parameters"].model().index(0, 0), "输入内容")
        self.assertEqual(other_page.read_source(), draft)
        self.assertTrue(other_page.has_pending)

    def test_delete_last_routines_and_restore_without_closing_assembly_tab(self):
        for routine in (self.first, self.second, self.third):
            self.page.structured.delete_subroutine(routine.id)
        self.assertEqual(self.window.code_tabs.count(), 1)
        self.assertEqual(len(self.page.structured.blocks), 0)
        self.assertFalse(self.page.source_button.isEnabled())
        self.window.undo_current()
        self.assertEqual(list(self.page.structured.blocks), [self.third.id])
        self.page.add_subroutine()
        self.assertEqual(len(self.page.structured.blocks), 2)
        self.assertEqual(self.window.code_tabs.count(), 1)

    def test_table_tsv_copy_paste_and_bad_paste_atomic(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        table.setFocus()
        table.setCurrentIndex(table.model().index(0, 0))
        QApplication.clipboard().setText("标题\t文本型\t1\t0\t0\t说明\n次数\t整数型\t0\t0\t0\t计数")
        table.paste()
        self.assertEqual(table.model().rowCount(), 2)
        table.selectAll()
        table.copy()
        self.assertIn("标题\t文本型\t1\t0\t0\t说明", QApplication.clipboard().text())
        before = self.window.document.snapshot().to_dict()
        table.setCurrentIndex(table.model().index(0, 0))
        QApplication.clipboard().setText("重复\t文本型\n重复\t整数型")
        table.paste()
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertIn("重复", self.page.error_label.text())

    def test_real_undo_redo_shortcuts_after_body_commit(self):
        self.page.select_subroutine(self.third.id)
        body = self.block().body
        original = body.toPlainText()
        body.setFocus()
        body.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClicks(body, " + 10")
        self.page.sync()
        updated = body.toPlainText()
        self.assertNotEqual(original, updated)
        QTest.keyClick(body, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.application.processEvents()
        self.assertEqual(body.toPlainText(), original)
        QTest.keyClick(body, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self.application.processEvents()
        self.assertEqual(body.toPlainText(), updated)

    def test_type_delegate_tab_navigation_and_checkbox_mouse(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        editor = self.edit_cell(table, 0, 1, "整数型")
        QTest.keyClick(editor, Qt.Key.Key_Tab)
        self.application.processEvents()
        self.assertEqual(self.window.document.get_subroutine(self.third.id).parameters[0].type.name, "整数型")
        table.submit()
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        index = table.model().index(0, 2)
        rectangle = table.visualRect(index)
        position = rectangle.topLeft()
        position.setX(position.x() + 10)
        position.setY(rectangle.center().y())
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertTrue(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)

    def test_closing_discards_active_cell_without_late_commit(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.edit_cell(table, 0, 0, "不要提交")
        before = self.window.document.snapshot().to_dict()
        with patch("ui.main_window.QMessageBox.question", return_value=QMessageBox.StandardButton.Discard):
            self.window.close_current_page()
        self.application.processEvents()
        self.assertEqual(self.window.code_tabs.count(), 0)
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.window.open_code_page(self.third.id)
        self.assertEqual(self.window.current_page().structured.blocks[self.third.id].tables["parameters"].model().index(0, 0).data(), "参数1")

    def test_line_numbers_continue_across_bodies_without_mutating_document(self):
        before = self.window.document.snapshot().to_dict()
        editors = [self.block(node).body for node in (self.first, self.second, self.third)]
        numbers = [editor.display_line_number(row) for editor in editors for row in range(editor.blockCount())]
        self.assertEqual(numbers, [1, 2, 3, 4])
        self.page.select_subroutine(self.third.id)
        editors[-1].setFocus()
        editors[-1].moveCursor(QTextCursor.MoveOperation.End)
        self.application.processEvents()
        cursor = editors[-1].textCursor()
        self.assertEqual(self.window.cursor_status.text(), f"行 4，列 {cursor.positionInBlock() + 1}")
        self.page.structured.refresh_line_numbers()
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertFalse(self.window.document.dirty)
        self.assertFalse(self.window.document.history.can_undo)

    def test_draft_line_insert_delete_and_undo_renumber_later_bodies(self):
        first_body = self.block(self.first).body
        second_body = self.block(self.second).body
        third_body = self.block(self.third).body
        self.page.select_subroutine(self.third.id)
        third_body.setFocus()
        third_body.moveCursor(QTextCursor.MoveOperation.Start)
        before = self.window.document.snapshot().to_dict()
        first_body.insertPlainText("调试输出（1）\n\n")
        first_body.timer.stop()
        self.assertEqual(first_body.blockCount(), 3)
        self.assertEqual(second_body.display_line_number(0), 4)
        self.assertEqual(third_body.display_line_number(0), 5)
        self.assertEqual(self.window.cursor_status.text(), "行 5，列 1")
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        first_body.undo()
        first_body.timer.stop()
        self.assertEqual(first_body.blockCount(), 1)
        self.assertEqual(third_body.display_line_number(0), 3)
        self.assertEqual(self.window.cursor_status.text(), "行 3，列 1")
        first_body.redo()
        first_body.timer.stop()
        self.assertEqual(third_body.display_line_number(0), 5)
        self.page.sync()
        self.window.undo_current()
        self.assertEqual(first_body.blockCount(), 1)
        self.assertEqual(third_body.display_line_number(0), 3)
        self.window.redo_current()
        self.assertEqual(first_body.blockCount(), 3)
        self.assertEqual(third_body.display_line_number(0), 5)

    def test_insert_delete_restore_reorder_function_uses_visual_line_order(self):
        inserted = Subroutine(name="插入函数", statements=[Statement(text="返回（）"), Statement(text="")])
        self.window.document.commit_validated("插入函数", lambda program: program.assemblies[0].subroutines.insert(1, inserted))
        self.window.refresh_open_pages()
        self.assertEqual([self.block(node).body.display_line_number(0) for node in (self.first, inserted, self.second, self.third)], [1, 2, 4, 5])
        self.page.structured.delete_subroutine(inserted.id)
        self.assertEqual(self.block(self.second).body.display_line_number(0), 2)
        self.assertEqual(self.block(self.third).body.display_line_number(0), 3)
        self.window.undo_current()
        self.assertEqual(self.block(inserted).body.display_line_number(0), 2)
        self.assertEqual(self.block(self.second).body.display_line_number(0), 4)
        self.assertEqual(self.block(self.third).body.display_line_number(0), 5)

        def move_last_to_first(program):
            routines = program.assemblies[0].subroutines
            routines.insert(0, routines.pop())

        self.window.document.commit_validated("移动函数", move_last_to_first)
        self.window.refresh_open_pages()
        self.assertEqual([self.block(node).body.display_line_number(0) for node in (self.third, self.first, inserted, self.second)], [1, 3, 4, 6])
        self.page.add_subroutine()
        last_body = self.page.current_editor()
        self.assertEqual(last_body.display_line_number(0), 7)

    def test_line_number_origin_is_per_assembly_and_source_view_stays_local(self):
        original = self.window.document.snapshot().to_dict()
        self.page.select_subroutine(self.third.id)
        self.assertTrue(self.page.set_mode("source"))
        self.assertEqual(self.page.editor.display_line_number(0), 1)
        self.page.editor.moveCursor(QTextCursor.MoveOperation.End)
        self.application.processEvents()
        cursor = self.page.editor.textCursor()
        self.assertEqual(self.window.cursor_status.text(), f"行 {cursor.blockNumber() + 1}，列 {cursor.positionInBlock() + 1}")
        self.assertTrue(self.page.set_mode("table"))
        self.assertEqual(self.block().body.display_line_number(0), 3)
        self.assertEqual(self.window.document.snapshot().to_dict(), original)
        other = Assembly(name="新模块", subroutines=[Subroutine(name="读取配置")])
        self.window.document.commit_validated("添加模块", lambda program: program.assemblies.append(other))
        self.window.open_code_page(other.subroutines[0].id)
        self.assertEqual(self.window.current_editor().display_line_number(0), 1)
        self.window.open_code_page(self.third.id)
        self.assertEqual(self.window.current_editor().display_line_number(0), 3)

    def test_global_line_number_gutter_expands_and_keeps_tables_aligned(self):
        first_body = self.block(self.first).body
        first_body.insertPlainText("\n" * 998)
        first_body.timer.stop()
        self.application.processEvents()
        second_body = self.block(self.second).body
        third_body = self.block(self.third).body
        self.assertEqual(second_body.display_line_number(0), 1000)
        self.assertEqual(third_body.display_line_number(0), 1001)
        gutter = third_body.line_number_width()
        self.assertGreater(gutter, 36)
        self.assertGreaterEqual(gutter - 10, third_body.fontMetrics().horizontalAdvance("1002"))
        for node in (self.first, self.second, self.third):
            block = self.block(node)
            self.assertEqual(block.body.line_number_area.width(), gutter)
            self.assertEqual(block.declarations_layout.contentsMargins().left(), gutter)
        self.assertEqual(self.page.structured.header_layout.contentsMargins().left(), gutter)
        first_body.clear()
        first_body.timer.stop()
        self.application.processEvents()
        self.assertEqual(third_body.display_line_number(0), 3)
        self.assertEqual(third_body.line_number_width(), 36)

    def test_chinese_fallback_font_last_line_is_not_clipped(self):
        body = self.block().body
        for count in (1, 2, 10, 60):
            body.setPlainText("\n".join("信息框（“大家好”，0，，）" for _ in range(count)))
            self.application.processEvents()
            last = body.document().lastBlock()
            rectangle = body.blockBoundingGeometry(last).translated(body.contentOffset())
            with self.subTest(lines=count):
                self.assertLessEqual(rectangle.bottom(), body.viewport().height())
                self.assertEqual(body.verticalScrollBar().maximum(), 0)

    def test_no_nested_scrollbars_long_body_and_narrow_window(self):
        body = self.block().body
        body.setPlainText("\n".join(f"调试输出（{number}）" for number in range(60)))
        self.page.sync()
        self.window.resize(1000, 650)
        self.application.processEvents()
        self.assertTrue(self.page.structured.verticalScrollBar().isVisible())
        self.assertFalse(body.verticalScrollBar().isVisible())
        self.assertGreater(self.page.structured.verticalScrollBar().maximum(), 0)
        self.assertGreaterEqual(self.page.width(), 400)
        body.setFocus()
        body.moveCursor(QTextCursor.MoveOperation.End)
        self.application.processEvents()
        self.assertGreater(self.page.structured.verticalScrollBar().value(), 0)


if __name__ == "__main__":
    unittest.main()
