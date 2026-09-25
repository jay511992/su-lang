"""声明页跨数据类型块选择回归。"""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from model.ast import TypeDefinition, Variable
from state.document import ProjectDocument
from ui.declaration_file_page import DeclarationFilePage


@pytest.fixture
def types_page(qtbot):
    document = ProjectDocument.create_default()
    document.program.assemblies[0].type_definitions = [
        TypeDefinition(name=f"Type{index}", members=[Variable(name=f"member{index}")])
        for index in range(3)
    ]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.resize(900, 700)
    page.show()
    QApplication.processEvents()
    return page


def _mouse(widget, kind, global_position, modifiers=Qt.KeyboardModifier.NoModifier):
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(
        kind, QPointF(widget.mapFromGlobal(global_position)), QPointF(global_position),
        button, buttons, modifiers,
    ))
    QApplication.processEvents()


def _cell(table):
    return table.viewport().mapToGlobal(table.visualRect(table.model().index(0, 0)).center())


def _right_blank(table, row=0):
    y = table.viewport().mapTo(table, table.visualRect(table.model().index(row, 0)).center()).y()
    return table.mapToGlobal(QPoint(table.width() + 20, y))


@pytest.mark.parametrize("reverse", [False, True])
def test_drag_across_type_blocks(types_page, reverse):
    page = types_page
    assert [table.model().section for table in page.tables] == [
        "type_definitions", "members", "type_definitions", "members", "type_definitions", "members",
    ]
    first, last = (page.tables[3], page.tables[0]) if reverse else (page.tables[0], page.tables[3])
    start, end = _cell(first), _cell(last)
    _mouse(first.viewport(), QEvent.Type.MouseButtonPress, start)
    _mouse(first.viewport(), QEvent.Type.MouseMove, end)
    _mouse(first.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert [table.selected_rows() for table in page.tables] == [[0], [0], [0], [0], [], []]
    assert page._selection_controller.has_composite_selection()


def test_shift_click_extends_across_types(types_page):
    page = types_page
    first, last = page.tables[0], page.tables[4]
    _mouse(first.viewport(), QEvent.Type.MouseButtonPress, _cell(first))
    _mouse(first.viewport(), QEvent.Type.MouseButtonRelease, _cell(first))
    _mouse(last.viewport(), QEvent.Type.MouseButtonPress, _cell(last), Qt.KeyboardModifier.ShiftModifier)
    _mouse(last.viewport(), QEvent.Type.MouseButtonRelease, _cell(last), Qt.KeyboardModifier.ShiftModifier)
    assert [table.selected_rows() for table in page.tables] == [[0], [0], [0], [0], [0], []]


def test_drag_from_active_editor_across_types(types_page):
    page = types_page
    first, second = page.tables[0], page.tables[2]
    assert first.edit_from_end(first.model().index(0, 0))
    line = first.cell_delegate._line_editor(first.cell_delegate.active_editor)
    start, end = line.mapToGlobal(line.rect().center()), _cell(second)
    _mouse(line, QEvent.Type.MouseButtonPress, start)
    _mouse(line, QEvent.Type.MouseMove, end)
    _mouse(first.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert first.cell_delegate.active_editor is None
    assert [table.selected_rows() for table in page.tables[:3]] == [[0], [0], [0]]


def test_empty_types_have_distinct_blocks(qtbot):
    document = ProjectDocument.create_default()
    document.program.assemblies[0].type_definitions = [
        TypeDefinition(name=f"EmptyType{index}") for index in range(3)
    ]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.show()
    QApplication.processEvents()
    assert len(page.tables) == 3
    assert all(table.model().section == "type_definitions" for table in page.tables)
    assert len({table.parentWidget() for table in page.tables}) == 3


def test_select_all_and_delete_cross_types(types_page, qtbot):
    page = types_page
    first = page.tables[0]
    first.setFocus()
    qtbot.keyClick(first, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert all(table.selected_rows() == [0] for table in page.tables)
    qtbot.keyClick(first, Qt.Key.Key_Delete)
    QApplication.processEvents()
    assert not page.document.program.assemblies[0].type_definitions
    assert page.document.undo()
    page.refresh_from_document()
    assert len(page.document.program.assemblies[0].type_definitions) == 3


def test_reselection_changes_paste_target(types_page, qtbot):
    page = types_page
    first = page.tables[0]
    first.select_all_rows()
    first.select_rows([0])
    assert not page._selection_controller.has_composite_selection()
    QApplication.clipboard().setText("RenamedType")
    qtbot.keyClick(first, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert page.document.program.assemblies[0].type_definitions[0].name == "RenamedType"


def test_context_menu_deletes_cross_type_selection(types_page):
    page = types_page
    page._selection_controller.select_all_content()
    action = next(item for item in page.tables[0].build_context_menu(page.tables[0].rect().center()).actions()
                  if item.text().startswith("E.删除行"))
    assert action.isEnabled()
    action.trigger()
    assert not page.document.program.assemblies[0].type_definitions


@pytest.mark.parametrize("table_index", [0, 1])
def test_right_blank_click_focuses_name_end(types_page, table_index):
    page = types_page
    table = page.tables[table_index]
    page.move(0, 0)
    QApplication.processEvents()
    page._selection_controller.select_all_content()
    point = _right_blank(table)
    source = QApplication.widgetAt(point)
    assert source is page.content
    _mouse(source, QEvent.Type.MouseButtonPress, point)
    _mouse(page, QEvent.Type.MouseButtonRelease, point)
    assert table.currentIndex().row() == 0
    assert table.currentIndex().column() == 0
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    assert line.cursorPosition() == len(line.text())
    assert line.hasFocus()
    assert not page._selection_controller.has_composite_selection()


def test_right_blank_drag_selects_across_type_blocks(types_page):
    page = types_page
    page.move(0, 0)
    QApplication.processEvents()
    start = _right_blank(page.tables[0])
    end = _right_blank(page.tables[3])
    source = QApplication.widgetAt(start)
    assert source is page.content
    _mouse(source, QEvent.Type.MouseButtonPress, start)
    _mouse(page, QEvent.Type.MouseMove, end)
    _mouse(page, QEvent.Type.MouseButtonRelease, end)
    assert [table.selected_rows() for table in page.tables] == [[0], [0], [0], [0], [], []]
    assert page._selection_controller.has_composite_selection()


def test_right_blank_drag_selects_global_rows(qtbot):
    document = ProjectDocument.create_default()
    document.program.assemblies[0].global_variables = [Variable(name=f"global{row}") for row in range(3)]
    page = DeclarationFilePage(document, document.code_file_for_kind("globals").id)
    qtbot.addWidget(page)
    page.move(0, 0)
    page.resize(900, 600)
    page.show()
    QApplication.processEvents()
    table = page.tables[0]
    start, end = _right_blank(table, 0), _right_blank(table, 2)
    _mouse(page.content, QEvent.Type.MouseButtonPress, start)
    _mouse(page, QEvent.Type.MouseMove, end)
    _mouse(page, QEvent.Type.MouseButtonRelease, end)
    assert table.selected_rows() == [0, 1, 2]
    assert table.cell_delegate.active_editor is None


def test_right_blank_drag_to_header_selects_first_row(types_page):
    page = types_page
    page.move(0, 0)
    QApplication.processEvents()
    table = page.tables[1]
    start = _right_blank(table)
    end = table.horizontalHeader().mapToGlobal(QPoint(table.width() + 20, 5))
    source = QApplication.widgetAt(start)
    _mouse(source, QEvent.Type.MouseButtonPress, start)
    _mouse(page, QEvent.Type.MouseMove, end)
    _mouse(page, QEvent.Type.MouseButtonRelease, end)
    assert table.selected_rows() == [0]
    assert table.horizontalHeader()._selection_active


@pytest.mark.parametrize("position", ["header", "below", "left"])
def test_blank_click_outside_data_rows_does_not_open_cell(types_page, position):
    page = types_page
    page.move(0, 0)
    QApplication.processEvents()
    table = page.tables[1]
    if position == "header":
        point = table.horizontalHeader().mapToGlobal(QPoint(table.width() + 20, 5))
    elif position == "below":
        point = table.mapToGlobal(QPoint(table.width() + 20, table.height() + 2))
    else:
        point = table.viewport().mapToGlobal(QPoint(-5, table.rowHeight(0) // 2))
    source = QApplication.widgetAt(point)
    _mouse(source, QEvent.Type.MouseButtonPress, point)
    _mouse(page, QEvent.Type.MouseButtonRelease, point)
    assert table.cell_delegate.active_editor is None
