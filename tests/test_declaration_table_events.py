"""检查声明表格的鼠标、菜单和快捷键事件链。"""

from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from model.ast import Assembly, TypeDefinition, Variable
from state.document import ProjectDocument
from ui.declaration_file_page import DeclarationFilePage
from ui.main_window import MainWindow


def test_empty_assemblies_do_not_render_blank_declaration_tables(qtbot):
    """只有含声明的程序集才建表，空程序集不再生成只有表头的空白块。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.global_variables = [Variable(name="全局值")]
    assembly.type_definitions = [TypeDefinition(
        name="用户类型",
        members=[Variable(name="字段")],
    )]
    for index in range(3):
        empty = Assembly(name=f"空程序集{index}")
        document.program.assemblies.append(empty)
        document.code_file_for_kind("globals").assembly_ids.append(empty.id)
        document.code_file_for_kind("types").assembly_ids.append(empty.id)

    globals_page = DeclarationFilePage(
        document, document.code_file_for_kind("globals").id
    )
    qtbot.addWidget(globals_page)
    assert len(globals_page.tables) == 1
    assert globals_page.tables[0].model().section == "global_variables"
    assert globals_page.tables[0].model().rowCount() == 1

    types_page = DeclarationFilePage(
        document, document.code_file_for_kind("types").id
    )
    qtbot.addWidget(types_page)
    assert [table.model().section for table in types_page.tables] == [
        "type_definitions", "members",
    ]
    assert all(table.model().rowCount() for table in types_page.tables)


def test_declaration_page_keeps_one_empty_table_when_no_declarations(qtbot):
    """工程完全没有声明时仍保留一张空白表用于新增。"""
    document = ProjectDocument.create_default()
    types_page = DeclarationFilePage(
        document, document.code_file_for_kind("types").id
    )
    qtbot.addWidget(types_page)
    assert len(types_page.tables) == 1
    assert types_page.tables[0].model().rowCount() == 0
    assert types_page.tables[0].model().section == "type_definitions"


@pytest.fixture(params=[
    ("globals", "global_variables"),
    ("types", "type_definitions"),
    ("types", "members"),
])
def declaration_table(qtbot, request):
    file_kind, section = request.param
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    if file_kind == "globals":
        assembly.global_variables = [Variable(name=f"item_{index}") for index in range(3)]
    else:
        assembly.type_definitions = [TypeDefinition(
            name=f"ItemType_{type_index}",
            members=[Variable(name=f"item_{index}") for index in range(3)],
        ) for type_index in range(3)]
    page = DeclarationFilePage(document, document.code_file_for_kind(file_kind).id)
    qtbot.addWidget(page)
    page.resize(800, 500)
    page.show()
    QApplication.processEvents()
    table = next(item for item in page.tables if item.model().section == section)
    return page, table


def _drag_event(widget, kind, global_position):
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    QApplication.sendEvent(widget, QMouseEvent(
        kind, QPointF(widget.mapFromGlobal(global_position)), QPointF(global_position),
        button, buttons, Qt.KeyboardModifier.NoModifier,
    ))
    QApplication.processEvents()


def test_left_click_keeps_cursor_and_right_click_keeps_selection(declaration_table, qtbot):
    page, table = declaration_table
    is_type_name = table.model().section == "type_definitions"
    index = table.model().index(0 if is_type_name else 1, 0)
    point = table.visualRect(index).center()
    qtbot.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert table.currentIndex().row() == index.row()
    assert table.selected_rows() == []

    selected = [0] if is_type_name else [0, 1]
    table.select_rows(selected)
    before = table.currentIndex()
    right_row = 0 if is_type_name else 2
    qtbot.mouseClick(table.viewport(), Qt.MouseButton.RightButton, pos=table.visualRect(table.model().index(right_row, 0)).center())
    assert table.selected_rows() == selected
    assert table.currentIndex() == before
    menu = page.build_context_menu(table.viewport().mapToGlobal(point), table.viewport())
    assert menu.actions()[0].text().startswith("N.新")
    assert menu.actions()[0].isEnabled()


def test_small_mouse_movement_during_click_does_not_select_row(declaration_table):
    """按下后轻微移动仍是光标定位，不能触发页面级整行选择。"""
    _page, table = declaration_table
    row = 0 if table.model().section == "type_definitions" else 1
    index = table.model().index(row, 0)
    start = table.viewport().mapToGlobal(table.visualRect(index).center())
    end = start + QPoint(1, 0)
    _drag_event(table.viewport(), QEvent.Type.MouseButtonPress, start)
    _drag_event(table.viewport(), QEvent.Type.MouseMove, end)
    assert table.selected_rows() == []
    _drag_event(table.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert table.currentIndex().row() == row
    assert table.selected_rows() == []
    assert not table._mouse_press_active
    _drag_event(table.viewport(), QEvent.Type.MouseMove, end + QPoint(1, 0))
    assert table.selected_rows() == []


def test_editor_right_click_uses_declaration_menu(declaration_table):
    page, table = declaration_table
    assert table.edit_from_end(table.model().index(0, 0))
    editor = table.cell_delegate.active_editor
    line = table.cell_delegate._line_editor(editor)
    assert editor in page._context_menu_widgets
    assert line in page._context_menu_widgets
    menu = page.build_context_menu(line.mapToGlobal(QPoint(2, 2)), line)
    assert menu.actions()[0].text().startswith("N.新")


def test_drag_from_declaration_cell_editor_selects_rows(declaration_table):
    """声明单元格有未提交草稿时，纵向跨行仍进入整行选择。"""
    page, table = declaration_table
    section = table.model().section
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("renamed_item")
    start = line.mapToGlobal(line.rect().center())
    _drag_event(line, QEvent.Type.MouseButtonPress, start)
    end = (
        table.horizontalHeader().viewport().mapToGlobal(QPoint(10, 10))
        if section == "type_definitions"
        else table.viewport().mapToGlobal(QPoint(10, table.rowViewportPosition(2) + 10))
    )
    _drag_event(line, QEvent.Type.MouseMove, end)
    _drag_event(table.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert table.cell_delegate.active_editor is None
    assert table.selected_rows() == ([0] if section == "type_definitions" else [0, 1, 2])
    assert table.horizontalHeader()._selection_active == (section == "type_definitions")
    assembly = page.document.program.assemblies[0]
    renamed = (
        assembly.global_variables[0].name if section == "global_variables"
        else assembly.type_definitions[0].name if section == "type_definitions"
        else assembly.type_definitions[0].members[0].name
    )
    assert renamed == "renamed_item"


def test_ctrl_n_in_editor_commits_before_new(declaration_table, qtbot):
    page, table = declaration_table
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("renamed_item")
    qtbot.keyClick(line, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    section = table.model().section
    if section == "global_variables":
        assert page.document.program.assemblies[0].global_variables[0].name == "renamed_item"
        assert len(page.document.program.assemblies[0].global_variables) == 4
    elif section == "type_definitions":
        assert page.document.program.assemblies[0].type_definitions[0].name == "renamed_item"
        assert len(page.document.program.assemblies[0].type_definitions) == 4
    else:
        definition = page.document.program.assemblies[0].type_definitions[0]
        assert definition.members[0].name == "renamed_item"
        assert len(definition.members) == 4


def test_enter_adds_declaration_row_without_deferred_timer(declaration_table, qtbot):
    """声明表回车在同一事件中提交并新增，避免全局变量出现按键延迟。"""
    page, table = declaration_table
    section = table.model().section
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("enter_renamed")
    qtbot.keyClick(line, Qt.Key.Key_Return)

    assembly = page.document.program.assemblies[0]
    if section == "global_variables":
        assert len(assembly.global_variables) == 4
        assert assembly.global_variables[0].name == "enter_renamed"
    elif section == "type_definitions":
        assert len(assembly.type_definitions[0].members) == 4
        assert assembly.type_definitions[0].name == "enter_renamed"
    else:
        assert len(assembly.type_definitions[0].members) == 4
        assert assembly.type_definitions[0].members[0].name == "enter_renamed"


def test_context_new_commits_editor_before_new(declaration_table):
    page, table = declaration_table
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("menu_renamed")
    table.build_context_menu(QPoint(2, 2)).actions()[0].trigger()
    QApplication.processEvents()
    section = table.model().section
    if section == "global_variables":
        assert page.document.program.assemblies[0].global_variables[0].name == "menu_renamed"
    elif section == "type_definitions":
        assert page.document.program.assemblies[0].type_definitions[0].name == "menu_renamed"
    else:
        assert page.document.program.assemblies[0].type_definitions[0].members[0].name == "menu_renamed"


def test_f10_and_shift_enter_follow_context_menu(declaration_table, qtbot):
    page, table = declaration_table
    table.select_rows([0 if table.model().section == "type_definitions" else 1])
    qtbot.keyClick(table, Qt.Key.Key_F10)
    QApplication.processEvents()
    if table.model().section == "type_definitions":
        assert len(page.document.program.assemblies[0].type_definitions) == 2
        refreshed = next(item for item in page.tables if item.model().section == "type_definitions")
    else:
        refreshed = next(item for item in page.tables if item.model().section == table.model().section)
        assert refreshed.model().rowCount() == 2
    if refreshed.model().rowCount():
        refreshed.setCurrentIndex(refreshed.model().index(0, 0))
        qtbot.keyClick(refreshed, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        assert refreshed.cell_delegate.active_editor is not None


def test_copy_select_all_and_paste_shortcuts(declaration_table, qtbot):
    """声明表格的复制、全选和单元格粘贴保持与代码表一致。"""
    _page, table = declaration_table
    table.select_rows([0])
    qtbot.keyClick(table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert QApplication.clipboard().text().strip()
    qtbot.keyClick(table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert table.selected_rows() == list(range(table.model().rowCount()))
    QApplication.clipboard().setText("pasted_name")
    table.select_rows([0])
    qtbot.keyClick(table, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert table.model().index(0, 0).data() == "pasted_name"


def test_main_window_ctrl_n_prefers_declaration_cell(qtbot):
    """实际主窗口快捷键分派不能把声明表 Ctrl+N 当成新建项目。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    assembly = window.document.program.assemblies[0]
    assembly.global_variables = [Variable(name="existing")]
    new_project_calls = []
    window.new_action.triggered.disconnect()
    window.new_action.triggered.connect(lambda: new_project_calls.append(True))
    window.open_code_file(window.document.code_file_for_kind("globals").id)
    window.show()
    QApplication.processEvents()
    page = window.code_tabs.currentWidget()
    table = page.tables[0]
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    assert line.hasFocus()
    assert table._context_add_callback is not None
    qtbot.keyClick(line, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    assert not new_project_calls
    assert len(window.document.program.assemblies[0].global_variables) == 2
    page.shutdown()


def test_main_window_declaration_commit_refreshes_once(qtbot, monkeypatch):
    """提交声明只刷新表格结构一次，不同步生成源码或 C++ 预览。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    assembly = window.document.program.assemblies[0]
    assembly.global_variables = [Variable(name="existing")]
    file_id = window.document.code_file_for_kind("globals").id
    window.open_code_file(file_id)
    window.show()
    QApplication.processEvents()
    page = window.code_tabs.currentWidget()
    local_refresh = Mock(wraps=page._refresh_table_content)
    outer_refresh = Mock(wraps=page.refresh_from_document)
    source_read = Mock(wraps=window.document.read_code_file_source)
    cpp_generate = Mock(wraps=page._generate_cpp_source)
    monkeypatch.setattr(page, "_refresh_table_content", local_refresh)
    monkeypatch.setattr(page, "refresh_from_document", outer_refresh)
    monkeypatch.setattr(window.document, "read_code_file_source", source_read)
    monkeypatch.setattr(page, "_generate_cpp_source", cpp_generate)
    table = page.tables[0]
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("changed")
    assert table.submit()
    QApplication.processEvents()
    assert window.document.program.assemblies[0].global_variables[0].name == "changed"
    local_refresh.assert_called_once()
    outer_refresh.assert_not_called()
    source_read.assert_not_called()
    cpp_generate.assert_not_called()
    page.shutdown()
