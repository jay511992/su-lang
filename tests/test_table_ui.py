from __future__ import annotations

import os
import tempfile
import unittest
from math import ceil
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QTextCursor
from PySide6.QtTest import QAbstractItemModelTester, QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox

from app import MainWindow
from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, Variable
from state.document import ProjectDocument
from ui.structured_editor import DECLARATION_TABLE_SPACING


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
        self.assertEqual(bottom.tables["parameters"].y(),
                         bottom.tables["declaration"].height() + DECLARATION_TABLE_SPACING)
        self.assertFalse(bottom.tables["declaration"].verticalHeader().isVisible())
        self.assertIs(bottom.body.parentWidget(), bottom)
        self.assertFalse(bottom.body.horizontalScrollBar().isVisible())
        self.assertFalse(self.window.document.dirty)

    def test_breakpoint_markers_sync_to_inline_table_bodies(self):
        """Breakpoints loaded from the project must be rendered in table mode bodies."""
        body = self.block(self.third).body
        self.assertNotIn(1, body._breakpoint_lines)
        source_lines = self.page.read_source().splitlines()
        source_line = next(index for index, text in enumerate(source_lines, 1) if "信息框" in text)
        self.page.set_breakpoint_lines({source_line})
        self.assertEqual(body._breakpoint_lines, {body.display_line_number(0)})
        self.assertIn(source_line, self.page.editor._breakpoint_lines)
        self.page.set_breakpoint_lines(set())
        self.assertEqual(body._breakpoint_lines, set())
        self.assertEqual(self.page.editor._breakpoint_lines, set())

    def test_inline_table_body_breakpoint_request_reaches_main_window(self):
        """Clicking an inline table body gutter toggles the project's breakpoint."""
        body = self.block(self.third).body
        source_lines = self.page.read_source().splitlines()
        source_line = next(index for index, text in enumerate(source_lines, 1) if "信息框" in text)
        body.breakpoint_requested.emit(body.display_line_number(0))
        self.assertIsNotNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertTrue(self.page.set_mode("source"))
        self.assertIn(source_line, self.page.editor._breakpoint_lines)
        self.page.editor.breakpoint_requested.emit(source_line)
        self.assertIsNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertFalse(body._breakpoint_lines)

    def test_inline_gutter_mouse_click_sets_only_target_routine_breakpoint(self):
        """A real gutter click targets the focused routine's statement, even when text repeats."""
        def repeat_body(program):
            routines = program.assemblies[0].subroutines
            routines[1].statements = [Statement(text=routines[2].statements[0].text)]

        self.window.document.commit_validated("复制正文", repeat_body)
        self.window._on_document_changed()
        self.page.select_subroutine(self.third.id)
        body = self.block(self.third).body
        self.page.structured.ensureWidgetVisible(body)
        self.application.processEvents()
        block = body.firstVisibleBlock()
        top = body.blockBoundingGeometry(block).translated(body.contentOffset()).top()
        point = body.line_number_area.rect().center()
        point.setY(int(top + body.blockBoundingRect(block).height() / 2))
        QTest.mouseClick(body.line_number_area, Qt.MouseButton.LeftButton, pos=point)
        self.application.processEvents()
        source_lines = [index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                        if "信息框" in text]
        self.assertEqual(len(source_lines), 2)
        source_line = source_lines[1]
        breakpoint = self.window.breakpoints.get(self.page.code_file_id, source_line)
        self.assertIsNotNone(breakpoint)
        self.assertEqual(breakpoint.statement_id,
                         self.window.document.get_subroutine(self.third.id).statements[0].id)
        self.assertIsNone(self.window.breakpoints.get(self.page.code_file_id, source_lines[0]))
        self.assertEqual(body._breakpoint_lines, {body.display_line_number(0)})
        self.assertFalse(self.block(self.second).body._breakpoint_lines)
        image = body.line_number_area.grab().toImage()
        scale = image.devicePixelRatio()
        self.assertEqual(image.pixelColor(int(10 * scale), int((top + 9) * scale)), QColor("#e51400"))
        QTest.mouseClick(body.line_number_area, Qt.MouseButton.LeftButton, pos=point)
        self.application.processEvents()
        self.assertFalse(body._breakpoint_lines)
        self.assertFalse(self.window.breakpoints.for_file(self.page.code_file_id))

    def test_f9_in_table_mode_uses_body_source_line(self):
        self.page.select_subroutine(self.third.id)
        body = self.block(self.third).body
        body.setFocus()
        body.moveCursor(QTextCursor.MoveOperation.Start)
        body.moveCursor(QTextCursor.MoveOperation.Down)
        self.application.processEvents()
        source_lines = self.page.read_source().splitlines()
        source_line = next(index for index, text in enumerate(source_lines, 1) if "返回（“”）" in text)
        self.window.toggle_current_breakpoint()
        self.assertIsNotNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertIn(source_line, self.page.editor._breakpoint_lines)
        self.assertEqual(body._breakpoint_lines, {body.display_line_number(1)})

    def test_breakpoint_follows_statement_when_declarations_add_source_lines(self):
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        before = self.window.breakpoints.get(self.page.code_file_id, source_line)
        self.assertIsNotNone(before)
        statement_id = self.window.document.get_subroutine(self.third.id).statements[0].id
        self.assertEqual(before.statement_id, statement_id)
        self.page.select_subroutine(self.third.id)
        self.page.add_row("variables")
        moved_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                          if "信息框" in text)
        self.assertEqual(moved_line, source_line + 1)
        moved = self.window.breakpoints.get(self.page.code_file_id, moved_line)
        self.assertIsNotNone(moved)
        self.assertEqual(moved.statement_id, statement_id)
        self.assertIsNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertIn(moved_line, self.page.editor._breakpoint_lines)
        self.assertTrue(self.block(self.third).body._breakpoint_lines)

    def test_breakpoint_follows_source_statement_insert_and_undo(self):
        self.assertTrue(self.page.set_mode("source"))
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        statement_id = self.window.document.get_subroutine(self.third.id).statements[0].id
        cursor = self.page.editor.textCursor()
        cursor.setPosition(self.page.editor.document().findBlockByNumber(source_line - 1).position())
        self.page.editor.setTextCursor(cursor)
        self.page.editor.insertPlainText("调试输出（1）\n")
        self.page.sync()
        moved_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                          if "信息框" in text)
        self.assertEqual(moved_line, source_line + 1)
        moved = self.window.breakpoints.get(self.page.code_file_id, moved_line)
        self.assertIsNotNone(moved)
        self.assertEqual(moved.statement_id, statement_id)
        self.window.undo_current()
        restored = self.window.breakpoints.get(self.page.code_file_id, source_line)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.statement_id, statement_id)
        self.assertIn(source_line, self.page.editor._breakpoint_lines)

    def test_source_draft_breakpoint_marker_tracks_insert_and_delete_before_sync(self):
        self.assertTrue(self.page.set_mode("source"))
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        before = self.window.document.snapshot().to_dict()
        cursor = self.page.editor.textCursor()
        cursor.setPosition(self.page.editor.document().findBlockByNumber(source_line - 1).position())
        self.page.editor.setTextCursor(cursor)
        self.page.editor.insertPlainText("调试输出（1）\n")
        self.assertEqual(self.page.editor._breakpoint_lines, {source_line + 1})
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        self.page.editor.undo()
        self.assertEqual(self.page.editor._breakpoint_lines, {source_line})
        cursor = self.page.editor.textCursor()
        cursor.setPosition(self.page.editor.document().findBlockByNumber(source_line - 1).position())
        cursor.movePosition(QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        self.assertEqual(self.page.editor._breakpoint_lines, set())
        self.assertEqual(self.window.document.snapshot().to_dict(), before)

    def test_table_body_draft_breakpoint_marker_tracks_insert_without_committing(self):
        body = self.block(self.third).body
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        before = self.window.document.snapshot().to_dict()
        body.moveCursor(QTextCursor.MoveOperation.Start)
        body.insertPlainText("调试输出（1）\n")
        body.timer.stop()
        self.assertEqual(body._breakpoint_lines, {body.display_line_number(1)})
        self.assertEqual(self.window.document.snapshot().to_dict(), before)
        body.undo()
        body.timer.stop()
        self.assertEqual(body._breakpoint_lines, {body.display_line_number(0)})
        self.assertEqual(self.window.document.snapshot().to_dict(), before)

    def test_source_gutter_uses_clicked_line_after_draft_normalization(self):
        self.assertTrue(self.page.set_mode("source"))
        self.page.editor.moveCursor(QTextCursor.MoveOperation.Start)
        self.page.editor.insertPlainText("\n\n")
        draft_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                          if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(draft_line)
        canonical_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                              if "信息框" in text)
        self.assertLess(canonical_line, draft_line)
        breakpoint = self.window.breakpoints.get(self.page.code_file_id, canonical_line)
        self.assertIsNotNone(breakpoint)
        self.assertEqual(breakpoint.statement_id,
                         self.window.document.get_subroutine(self.third.id).statements[0].id)
        self.assertEqual(self.page.editor._breakpoint_lines, {canonical_line})

    def test_undo_redo_breakpoint_updates_both_views(self):
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        self.assertTrue(self.block(self.third).body._breakpoint_lines)
        self.window.undo_current()
        self.assertIsNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertFalse(self.page.editor._breakpoint_lines)
        self.assertFalse(self.block(self.third).body._breakpoint_lines)
        self.window.redo_current()
        self.assertIsNotNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertIn(source_line, self.page.editor._breakpoint_lines)
        self.assertTrue(self.block(self.third).body._breakpoint_lines)

    def test_breakpoint_markers_restore_when_code_page_reopened(self):
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        self.window._close_all_tabs_without_prompt()
        self.window.open_code_page(self.third.id)
        self.page = self.window.current_page()
        self.assertIsNotNone(self.window.breakpoints.get(self.page.code_file_id, source_line))
        self.assertIn(source_line, self.page.editor._breakpoint_lines)
        self.assertTrue(self.block(self.third).body._breakpoint_lines)

    def test_breakpoint_moves_with_routine_and_is_removed_with_statement(self):
        source_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                           if "信息框" in text)
        self.page.editor.breakpoint_requested.emit(source_line)
        statement_id = self.window.document.get_subroutine(self.third.id).statements[0].id

        def move_routine(program):
            routines = program.assemblies[0].subroutines
            routines.insert(0, routines.pop())

        self.window.document.commit_validated("移动子程序", move_routine)
        self.window._on_document_changed()
        moved_line = next(index for index, text in enumerate(self.page.read_source().splitlines(), 1)
                          if "信息框" in text)
        self.assertLess(moved_line, source_line)
        moved = self.window.breakpoints.get(self.page.code_file_id, moved_line)
        self.assertIsNotNone(moved)
        self.assertEqual(moved.statement_id, statement_id)
        self.block(self.third).commands.delete_rows("statements", [statement_id])
        self.window._on_document_changed()
        self.assertFalse(self.window.breakpoints.for_file(self.page.code_file_id))
        self.assertFalse(self.page.editor._breakpoint_lines)
        self.assertFalse(self.block(self.third).body._breakpoint_lines)

    def test_declaration_tables_have_spacing_without_empty_table_gaps(self):
        self.page.select_subroutine(self.third.id)
        block = self.block()
        tables = [block.tables[section] for section in ("declaration", "parameters", "variables")]
        self.assertEqual(DECLARATION_TABLE_SPACING, 6)
        self.assertEqual(block.declarations_layout.spacing(), DECLARATION_TABLE_SPACING)
        for previous, following in zip(tables, tables[1:]):
            self.assertEqual(following.y() - previous.geometry().bottom() - 1, DECLARATION_TABLE_SPACING)
            image = block.grab().toImage()
            scale = image.devicePixelRatio()
            previous_origin = previous.mapTo(block, QPoint())
            following_origin = following.mapTo(block, QPoint())
            horizontal = int((previous_origin.x() + 15) * scale)
            first_row = ceil((previous_origin.y() + previous.height()) * scale)
            last_row = int(following_origin.y() * scale)
            self.assertTrue(all(image.pixelColor(horizontal, row) == QColor("#1e1e1e")
                                for row in range(first_row, last_row)))
        original_height = tables[0].parentWidget().height()
        block.tables["parameters"].model().delete_rows([0])
        QTest.qWait(50)
        self.assertTrue(block.tables["parameters"].isHidden())
        self.assertEqual(block.tables["variables"].y(), tables[0].height() + DECLARATION_TABLE_SPACING)
        self.assertEqual(tables[0].parentWidget().height(), original_height - tables[1].height() - DECLARATION_TABLE_SPACING)
        self.window.undo_current()
        QTest.qWait(50)
        self.assertTrue(block.tables["parameters"].isVisible())
        self.assertEqual(tables[0].parentWidget().height(), original_height)
        empty_block = self.block(self.first)
        self.assertEqual(empty_block.tables["declaration"].parentWidget().height(),
                         empty_block.tables["declaration"].height())

    def test_assembly_and_global_table_spacing_tracks_visibility(self):
        header = self.page.structured.header_layout
        assembly = self.page.structured.tables["assembly"]
        globals_table = self.page.structured.tables["global_variables"]
        original_height = assembly.parentWidget().height()
        self.assertTrue(globals_table.isHidden())
        self.assertEqual(header.spacing(), DECLARATION_TABLE_SPACING)
        globals_table.model().insert_row()
        QTest.qWait(50)
        self.assertTrue(globals_table.isVisible())
        self.assertEqual(globals_table.y() - assembly.geometry().bottom() - 1, DECLARATION_TABLE_SPACING)
        self.assertEqual(assembly.parentWidget().height(), original_height + globals_table.height() + DECLARATION_TABLE_SPACING)
        globals_table.model().delete_rows([0])
        QTest.qWait(50)
        self.assertTrue(globals_table.isHidden())
        self.assertEqual(assembly.parentWidget().height(), original_height)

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

    def test_declaration_has_four_columns_and_remark_paste(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["declaration"]
        model = table.model()
        self.assertEqual([column.title for column in model.columns], ["子程序名", "返回值类型", "公开", "备注"])
        self.assertEqual(model.columnCount(), 4)
        table.setCurrentIndex(model.index(0, 0))
        QApplication.clipboard().setText("新名称\t文本型\t1\t备注内容")
        table.paste()
        routine = self.window.document.get_subroutine(self.third.id)
        self.assertTrue(routine.is_public)
        self.assertEqual(routine.remark, "备注内容")
        self.assertNotIn("易包", self.page.read_source())
        self.window.property_panel.show_node(self.window.document.program, "subroutine", self.third.id)
        properties = self.window.property_panel.table
        self.assertNotIn("易包", [properties.item(row, 0).text() for row in range(properties.rowCount())])
        table.selectAll()
        table.copy()
        self.assertEqual(QApplication.clipboard().text(), "新名称\t文本型\t1\t备注内容")
        self.window.undo_current()
        self.assertEqual(self.window.document.get_subroutine(self.third.id).name, "函数1")

    def test_single_click_focuses_text_and_type_editors(self):
        self.assertIn("单击", self.page.hint.text())
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        self.block().body.setFocus()
        before = self.window.document.snapshot().to_dict()
        index = table.model().index(0, 0)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(index).center())
        editor = table.cell_delegate.active_editor
        self.assertIsNotNone(editor)
        self.assertTrue(editor.hasFocus())
        self.assertEqual(table.currentIndex(), index)
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertFalse(self.page.has_pending)
        editor.setText("输入数量")
        type_index = table.model().index(0, 1)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(type_index).center())
        self.assertEqual(self.window.document.get_subroutine(self.third.id).parameters[0].name, "输入数量")
        type_editor = table.cell_delegate.active_editor
        self.assertIsNotNone(type_editor)
        self.assertTrue(type_editor.hasFocus() or type_editor.lineEdit().hasFocus())
        type_editor.setCurrentText("整数型")
        QTest.keyClick(type_editor, Qt.Key.Key_Return)
        self.assertEqual(self.window.document.get_subroutine(self.third.id).parameters[0].type.name, "整数型")

    def test_single_click_places_caret_without_replacing_existing_text(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        for column in (0, 1):
            with self.subTest(column=column):
                index = table.model().index(0, column)
                original = index.data()
                rectangle = table.visualRect(index)
                position = QPoint(rectangle.left() + 17, rectangle.center().y())
                QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=position)
                editor = table.cell_delegate.active_editor
                line_editor = editor.lineEdit() if isinstance(editor, QComboBox) else editor
                self.assertFalse(line_editor.hasSelectedText())
                self.application.processEvents()
                self.assertFalse(line_editor.hasSelectedText())
                self.assertEqual(line_editor.cursorPosition(), 1)
                QTest.keyClicks(line_editor, "X")
                expected = original[:1] + "X" + original[1:]
                self.assertEqual(line_editor.text(), expected)
                QTest.keyClick(editor, Qt.Key.Key_Return)
                self.assertEqual(index.data(), expected)
                self.window.undo_current()
                self.assertEqual(table.model().index(0, column).data(), original)

    def test_single_click_on_current_cell_and_manual_selection(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        index = table.model().index(0, 5)
        value = "alpha beta"
        table.model().setData(index, value)
        table.setCurrentIndex(index)
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        rectangle = table.visualRect(index)
        position = QPoint(rectangle.left() + 17, rectangle.center().y())
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=position)
        editor = table.cell_delegate.active_editor
        self.assertFalse(editor.hasSelectedText())
        self.assertGreater(editor.cursorPosition(), 0)
        self.assertLess(editor.cursorPosition(), len(value))
        QTest.keyClick(editor, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.selectedText(), value)
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton, pos=QPoint(10, editor.height() // 2))
        self.assertFalse(editor.hasSelectedText())
        QTest.mouseDClick(editor, Qt.MouseButton.LeftButton, pos=QPoint(10, editor.height() // 2))
        self.assertEqual(editor.selectedText().strip(), "alpha")
        self.assertFalse(self.page.has_pending)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_cell_text_does_not_shift_when_editor_opens(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        table.model().setData(table.model().index(0, 5), "备注Text123")
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        before_document = self.window.document.snapshot().to_dict()
        fonts = (table.font(), QFont("Microsoft YaHei UI", 10), QFont("Consolas", 12))
        for font in fonts:
            table.setFont(font)
            for row_height in (24, 31):
                table.verticalHeader().setDefaultSectionSize(row_height)
                table.fit_height()
                self.application.processEvents()
                for column in (0, 1, 5):
                    with self.subTest(font=font.toString(), height=row_height, column=column):
                        index = table.model().index(0, column)
                        rectangle = table.visualRect(index)
                        before = table.viewport().grab(rectangle.adjusted(1, 1, -25, -1)).toImage()
                        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rectangle.center())
                        editor = table.cell_delegate.active_editor
                        line_editor = editor.lineEdit() if isinstance(editor, QComboBox) else editor
                        self.assertTrue(line_editor.hasFocus() or editor.hasFocus())
                        self.assertEqual(line_editor.font(), font)
                        self.assertFalse(line_editor.hasSelectedText())
                        line_editor.deselect()
                        line_editor.setCursorPosition(len(line_editor.text()))
                        line_editor.setReadOnly(True)
                        self.application.processEvents()
                        after = table.viewport().grab(rectangle.adjusted(1, 1, -25, -1)).toImage()
                        bounds = []
                        for image in (before, after):
                            pixels = [(horizontal, vertical)
                                      for vertical in range(image.height()) for horizontal in range(image.width())
                                      if max(image.pixelColor(horizontal, vertical).getRgb()[:3]) > 110]
                            self.assertTrue(pixels)
                            bounds.append((min(horizontal for horizontal, vertical in pixels),
                                           min(vertical for horizontal, vertical in pixels),
                                           max(horizontal for horizontal, vertical in pixels),
                                           max(vertical for horizontal, vertical in pixels)))
                        self.assertEqual(bounds[0], bounds[1])
                        self.assertEqual(table.visualRect(index), rectangle)
                        table.cell_delegate.cancel()
        self.assertEqual(before_document, self.window.document.snapshot().to_dict())

    def test_long_cell_text_keeps_start_visible_on_single_click(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        index = table.model().index(0, 5)
        value = "较长的备注内容" * 20
        table.model().setData(index, value)
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        rectangle = table.visualRect(index)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                         pos=QPoint(rectangle.left() + 3, rectangle.center().y()))
        editor = table.cell_delegate.active_editor
        self.assertEqual(editor.text(), value)
        self.assertFalse(editor.hasSelectedText())
        self.assertEqual(editor.cursorPosition(), 0)
        self.assertFalse(self.page.has_pending)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_single_click_preserves_invalid_cell_draft(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        editor = self.edit_cell(table, 0, 0, "非法 名称")
        before = self.window.document.snapshot().to_dict()
        destination = table.model().index(0, 1)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(destination).center())
        self.application.processEvents()
        self.assertIs(table.cell_delegate.active_editor, editor)
        self.assertEqual(editor.text(), "非法 名称")
        self.assertTrue(editor.hasFocus())
        self.assertEqual(table.currentIndex().column(), 0)
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertTrue(self.page.has_pending)
        QTest.keyClick(editor, Qt.Key.Key_Escape)

    def test_header_click_has_no_highlight_or_selection(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        header = table.horizontalHeader()
        for current_header in (header, table.verticalHeader()):
            self.assertFalse(current_header.highlightSections())
            self.assertFalse(current_header.sectionsClickable())
        position = QPoint(header.sectionViewportPosition(1) + header.sectionSize(1) // 2, header.height() // 2)
        original = header.grab().toImage()
        before = self.window.document.snapshot().to_dict()
        selection = table.selectedIndexes()
        QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(original, header.grab().toImage())
        QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=position)
        self.assertEqual(selection, table.selectedIndexes())
        self.assertEqual(before, self.window.document.snapshot().to_dict())
        self.assertIsNone(table.cell_delegate.active_editor)

    def test_table_outer_frame_does_not_overlap_trailing_grid_lines(self):
        self.page.select_subroutine(self.third.id)
        tables = [self.page.structured.tables["assembly"], *self.block().tables.values()]
        self.block().tables["parameters"].model().insert_row()
        for table in tables:
            with self.subTest(section=table.model().section):
                self.page.structured.ensureWidgetVisible(table)
                self.application.processEvents()
                self.assertFalse(table.showGrid())
                self.assertEqual(table.frameWidth(), 1)
                self.assertEqual(table.horizontalScrollBar().maximum(), 0)
                self.assertEqual(table.verticalScrollBar().maximum(), 0)
                image = table.grab().toImage()
                scale = image.devicePixelRatio()
                body_row = round((table.viewport().y() + 3) * scale)
                header_row = round((table.horizontalHeader().y() + 3) * scale)
                column = round((table.width() - 15) * scale)
                depth = ceil(3 * scale)
                profiles = (
                    ([image.pixelColor(offset, body_row) for offset in range(depth)], "#1e1e1e"),
                    ([image.pixelColor(image.width() - 1 - offset, body_row) for offset in range(depth)], "#1e1e1e"),
                    ([image.pixelColor(image.width() - 1 - offset, header_row) for offset in range(depth)], "#252526"),
                    ([image.pixelColor(column, offset) for offset in range(depth)], "#252526"),
                    ([image.pixelColor(column, image.height() - 1 - offset) for offset in range(depth)], "#1e1e1e"),
                )
                for profile, background in profiles:
                    self.assertNotEqual(profile[0], QColor(background))
                    if scale.is_integer():
                        self.assertEqual(profile[:int(scale)], [QColor("#515154")] * int(scale))
                    self.assertTrue(all(color == QColor(background) for color in profile[ceil(scale):]))
                viewport_image = table.viewport().grab().toImage()
                self.assertEqual(viewport_image.pixelColor(viewport_image.width() - 1, viewport_image.height() - 1),
                                 QColor("#1e1e1e"))

    def test_internal_grid_remains_visible_during_edit_resize_and_empty_rows(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        table.model().insert_row()
        table.setColumnWidth(0, table.columnWidth(0) + 17)
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        first = table.model().index(0, 0)
        cell = table.visualRect(first)
        editor = self.edit_cell(table, 0, 0, "输入参数")
        self.assertEqual(editor.geometry(), cell.adjusted(0, 0, -1, -1))
        image = table.viewport().grab().toImage()
        scale = image.devicePixelRatio()
        self.assertEqual(image.pixelColor(int((cell.right() + 0.5) * scale), round((cell.top() + 3) * scale)),
                         QColor("#515154"))
        self.assertEqual(image.pixelColor(round((table.viewport().width() - 15) * scale), int((cell.bottom() + 0.5) * scale)),
                         QColor("#515154"))
        QTest.keyClick(editor, Qt.Key.Key_Return)
        last = table.model().index(table.model().rowCount() - 1, table.model().columnCount() - 1)
        editor = self.edit_cell(table, last.row(), last.column(), "备注")
        self.assertEqual(editor.geometry(), table.visualRect(last))
        table.submit()
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self.assertEqual(table.verticalScrollBar().maximum(), 0)
        table.model().delete_rows(list(range(table.model().rowCount())))
        self.assertEqual(table.model().rowCount(), 0)
        table.show()
        self.application.processEvents()
        empty = table.grab().toImage()
        scale = empty.devicePixelRatio()
        self.assertNotEqual(empty.pixelColor(empty.width() - 1, round((table.viewport().y() + 3) * scale)),
                            QColor("#1e1e1e"))
        self.assertNotEqual(empty.pixelColor(round((table.width() - 15) * scale), empty.height() - 1),
                            QColor("#1e1e1e"))

    def test_borderless_checkmark_is_centered_and_single_click_toggles_once(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        index = table.model().index(0, 2)
        self.assertEqual(index.data(Qt.ItemDataRole.TextAlignmentRole), Qt.AlignmentFlag.AlignCenter)
        rectangle = table.visualRect(index).adjusted(2, 2, -2, -2)
        empty = table.viewport().grab(rectangle).toImage()
        background = empty.pixelColor(0, 0)
        self.assertTrue(all(empty.pixelColor(column, row) == background
                            for row in range(empty.height()) for column in range(empty.width())))
        before_count = len(self.window.document.history.past)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(index).center())
        self.assertTrue(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        self.assertEqual(len(self.window.document.history.past), before_count + 1)
        self.assertTrue(table.hasFocus())
        self.assertEqual(table.currentIndex(), index)
        self.assertIsNone(table.cell_delegate.active_editor)
        marked = table.viewport().grab(rectangle).toImage()
        pixels = [(column, row) for row in range(marked.height()) for column in range(marked.width())
                  if marked.pixelColor(column, row) != empty.pixelColor(column, row)]
        self.assertTrue(pixels)
        left = min(column for column, row in pixels)
        right = max(column for column, row in pixels)
        top = min(row for column, row in pixels)
        bottom = max(row for column, row in pixels)
        self.assertAlmostEqual((left + right) / 2, (marked.width() - 1) / 2, delta=1)
        self.assertAlmostEqual((top + bottom) / 2, (marked.height() - 1) / 2, delta=1)
        self.assertLess(right - left, 17 * marked.devicePixelRatio())
        self.assertLess(bottom - top, 13 * marked.devicePixelRatio())
        self.window.undo_current()
        self.assertFalse(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        self.window.redo_current()
        self.assertTrue(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        QTest.keyClick(table, Qt.Key.Key_Space)
        self.assertFalse(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        self.assertEqual(empty, table.viewport().grab(rectangle).toImage())

    def test_checkbox_entire_cell_hit_target_and_modifier_selection(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        index = table.model().index(0, 2)
        rectangle = table.visualRect(index)
        left = QPoint(rectangle.left() + 3, rectangle.center().y())
        right = QPoint(rectangle.right() - 3, rectangle.center().y())
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=left)
        self.assertTrue(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=right)
        self.assertFalse(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        history_count = len(self.window.document.history.past)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, pos=left)
        self.assertEqual(len(self.window.document.history.past), history_count)
        table.setCurrentIndex(table.model().index(0, 0))
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier, pos=right)
        self.assertEqual({selected.column() for selected in table.selectedIndexes()}, {0, 1, 2})
        self.assertIsNone(table.cell_delegate.active_editor)
        self.assertEqual(len(self.window.document.history.past), history_count)

    def test_all_boolean_columns_click_and_space_keep_model_and_source_in_sync(self):
        self.page.select_subroutine(self.third.id)
        for section, table in self.block().tables.items():
            self.page.structured.ensureWidgetVisible(table)
            self.application.processEvents()
            for column, definition in enumerate(table.model().columns):
                if definition.kind != "bool":
                    continue
                with self.subTest(section=section, field=definition.field):
                    index = table.model().index(0, column)
                    history_count = len(self.window.document.history.past)
                    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualRect(index).center())
                    self.assertEqual(index.data(Qt.ItemDataRole.CheckStateRole), Qt.CheckState.Checked)
                    self.assertEqual(table.currentIndex(), index)
                    self.assertEqual(len(self.window.document.history.past), history_count + 1)
                    restored = self.window.document.serializer.deserialize_subroutine(
                        self.window.document.read_subroutine_source(self.third.id))
                    node = restored if section == "declaration" else getattr(restored, section)[0]
                    self.assertTrue(getattr(node, definition.field))
                    QTest.keyClick(table, Qt.Key.Key_Space)
                    self.assertEqual(index.data(Qt.ItemDataRole.CheckStateRole), Qt.CheckState.Unchecked)
                    self.assertEqual(len(self.window.document.history.past), history_count + 2)

    def test_checkbox_drag_and_right_click_do_not_toggle(self):
        self.page.select_subroutine(self.third.id)
        table = self.block().tables["parameters"]
        self.page.structured.ensureWidgetVisible(table)
        self.application.processEvents()
        start = table.visualRect(table.model().index(0, 2)).center()
        end = table.visualRect(table.model().index(0, 3)).center()
        QTest.mousePress(table.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(table.viewport(), pos=end)
        QTest.mouseRelease(table.viewport(), Qt.MouseButton.LeftButton, pos=end)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.RightButton, pos=start)
        self.assertFalse(self.window.document.history.can_undo)
        self.assertFalse(self.window.document.get_subroutine(self.third.id).parameters[0].is_by_ref)
        self.assertFalse(self.window.document.get_subroutine(self.third.id).parameters[0].is_nullable)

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
        self.assertTrue(self.page.source_button.isEnabled())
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
