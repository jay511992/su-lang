"""结构化编辑器跨表格拖选的交互回归测试。"""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent, QTextCursor
from PySide6.QtWidgets import QApplication, QWidget

from model.ast import DataType, Parameter, Statement
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor
from ui.structured_editor import StructuredCodeEditor


def _build_editor() -> tuple[StructuredCodeEditor, str, str]:
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    commands = AssemblyEditor(document, assembly.id)
    first_id = commands.add_subroutine("FirstRoutine")
    second_id = commands.add_subroutine("SecondRoutine")
    document.get_subroutine(first_id).statements = [
        Statement(text=f"第一行{index}") for index in range(4)
    ]
    document.get_subroutine(second_id).statements = [
        Statement(text=f"第二行{index}") for index in range(3)
    ]
    document.get_subroutine(first_id).parameters = [
        Parameter(name=f"param{index}", type=DataType("整数型")) for index in range(3)
    ]
    editor = StructuredCodeEditor(document, assembly.id)
    editor.show_all_subroutines()
    editor.resize(1100, 850)
    # 离屏平台会逐个错开顶层窗口；固定原点保证右侧空白坐标仍在虚拟屏幕内。
    editor.move(0, 0)
    editor.show()
    # 离屏平台在 show 时会再分配位置，需要落位后再校正一次。
    editor.move(0, 0)
    QApplication.processEvents()
    return editor, first_id, second_id


def test_selection_crossing_table_header_moves_focus_away_from_body(qtbot):
    """拖到表头后正文当前行不应因组合选区跳到末行。"""
    editor, first_id, second_id = _build_editor()
    qtbot.addWidget(editor)
    first_body = editor.blocks[first_id].body
    target_table = editor.blocks[second_id].tables["declaration"]

    first_body.setFocus()
    cursor = first_body.textCursor()
    cursor.setPosition(first_body.document().findBlockByNumber(1).position())
    first_body.setTextCursor(cursor)
    QApplication.processEvents()

    editor._apply_composite_selection(
        (editor.tables["assembly"], 0),
        (target_table, 0),
    )
    QApplication.processEvents()

    assert target_table.hasFocus()
    assert not first_body.hasFocus()
    assert target_table.selected_rows() == [0]
    assert target_table.horizontalHeader()._selection_active
    assert first_body.textCursor().position() == first_body.textCursor().selectionStart()
    assert first_body.textCursor().blockNumber() == 0
    assert not first_body.extraSelections()


def test_reverse_selection_to_last_table_row_does_not_select_header(qtbot):
    """从下往上拖到表格末行时，表头不应被当成整表选中。"""
    editor, first_id, second_id = _build_editor()
    qtbot.addWidget(editor)
    source_body = editor.blocks[second_id].body
    target_table = editor.blocks[first_id].tables["parameters"]

    editor._apply_composite_selection(
        (source_body, source_body.document().blockCount() - 1),
        (target_table, target_table.model().rowCount() - 1),
    )
    QApplication.processEvents()

    assert target_table.selected_rows() == [target_table.model().rowCount() - 1]
    assert not target_table.horizontalHeader()._selection_active


@pytest.fixture
def selection_page(qtbot):
    # 离屏平台把每个顶层窗口在虚拟屏幕上依次错开，前序用例残留的窗口会让
    # QApplication.widgetAt 命中到别的窗口；先清掉遗留顶层窗口再构建本用例页面。
    for widget in QApplication.topLevelWidgets():
        if widget.isVisible():
            widget.hide()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    editor, first_id, _second_id = _build_editor()
    qtbot.addWidget(editor)
    try:
        yield editor, editor.blocks[first_id]
    finally:
        grabber = QWidget.mouseGrabber()
        if grabber is not None:
            grabber.releaseMouse()
        editor.stop_timers()


def _mouse(widget, kind, global_position, modifiers=Qt.KeyboardModifier.NoModifier):
    """显式发送带按键状态的鼠标事件，覆盖原生抓取及离屏事件路径。"""
    button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
    buttons = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else Qt.MouseButton.LeftButton
    event = QMouseEvent(
        kind, QPointF(widget.mapFromGlobal(global_position)), QPointF(global_position),
        button, buttons, modifiers,
    )
    QApplication.sendEvent(widget, event)
    QApplication.processEvents()


def _table_point(table, row, *, right=False):
    x = table.width() + 30 if right else 10
    if row == -1:
        return table.horizontalHeader().viewport().mapToGlobal(QPoint(x, 10))
    return table.viewport().mapToGlobal(QPoint(x, table.rowViewportPosition(row) + table.rowHeight(row) // 2))


def test_header_click_clears_row_selection_and_keeps_cursor_feedback(selection_page):
    """普通点击表头只定位列，不把整个表格误判为整行选区。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    table.select_rows([0, 1, 2])
    assert not table.horizontalHeader()._selection_active
    table.select_all_rows()
    assert table.horizontalHeader()._selection_active
    for _ in range(2):
        _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonPress, _table_point(table, -1))
        _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonRelease, _table_point(table, -1))
        assert table.selected_rows() == []
        assert not table.horizontalHeader()._selection_active
        assert not table._header_selection_requested
        assert table.currentIndex().isValid()


def test_header_click_positions_current_column_without_selecting_rows(selection_page):
    """点击任意表头列后保留当前单元格位置，编辑焦点仍在表格。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    point = table.horizontalHeader().viewport().mapToGlobal(QPoint(table.columnViewportPosition(1) + 5, 10))
    _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonPress, point)
    _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonRelease, point)
    assert table.selected_rows() == []
    assert table.currentIndex().isValid()
    assert table.currentIndex().column() == 1
    assert table.hasFocus()


def test_small_mouse_movement_during_cell_click_does_not_select_row(selection_page):
    """函数表格轻微鼠标抖动也不能误建整行选区。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    start = _table_point(table, 1)
    end = start + QPoint(1, 0)
    _mouse(table.viewport(), QEvent.Type.MouseButtonPress, start)
    _mouse(table.viewport(), QEvent.Type.MouseMove, end)
    assert table.selected_rows() == []
    _mouse(table.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert table.currentIndex().row() == 1
    assert table.selected_rows() == []
    assert not table._mouse_press_active


def test_routine_name_and_parameters_are_contiguous(selection_page):
    """函数名与参数表保持贴合，不插入额外纵向空白。"""
    _editor, block = selection_page
    declaration = block.tables["declaration"]
    parameters = block.tables["parameters"]
    assert block.declarations_layout.spacing() == 0
    assert parameters.geometry().top() == declaration.geometry().bottom() + 1


def test_routine_tables_keep_bottom_borders(selection_page):
    """函数名与参数共享接缝，变量表保留完整上下边框。"""
    editor, block = selection_page
    editor.add_row_for_routine(block.subroutine_id, "variables")
    assert not block.tables["declaration"]._show_bottom_border
    assert block.tables["parameters"]._show_bottom_border
    assert block.tables["variables"]._show_bottom_border


def test_context_menu_does_not_select_right_clicked_row(selection_page):
    """右键菜单只读取已有选区，不应把命中行自动加入整行选区。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    table.select_rows([0, 1])
    current_id = table.currentIndex().data(Qt.ItemDataRole.UserRole)
    menu = table.build_context_menu(
        QPoint(10, table.rowViewportPosition(2) + table.rowHeight(2) // 2)
    )
    try:
        assert menu is not None
        assert table.selected_rows() == [0, 1]
        assert table.currentIndex().data(Qt.ItemDataRole.UserRole) == current_id
    finally:
        menu.deleteLater()


@pytest.mark.parametrize("first,last", [(-1, 1), (2, -1), (2, 0)])
def test_drag_within_table_respects_header_boundary(selection_page, first, last):
    _editor, block = selection_page
    table = block.tables["parameters"]
    receiver = table.horizontalHeader().viewport() if first == -1 else table.viewport()
    _mouse(receiver, QEvent.Type.MouseButtonPress, _table_point(table, first))
    _mouse(receiver, QEvent.Type.MouseMove, _table_point(table, last))
    _mouse(receiver, QEvent.Type.MouseButtonRelease, _table_point(table, last))
    assert table.selected_rows() == list(range(max(0, min(first, last)), max(first, last) + 1))
    assert table.horizontalHeader()._selection_active == (min(first, last) == -1)


@pytest.mark.parametrize("last", [2, -1])
def test_drag_from_active_cell_editor_switches_to_row_selection(selection_page, last):
    """单元格有输入光标时，鼠标纵向越过本行仍能选择数据行或表头。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    start = line.mapToGlobal(line.rect().center())
    _mouse(line, QEvent.Type.MouseButtonPress, start)
    _mouse(line, QEvent.Type.MouseMove, _table_point(table, 0))
    assert table.selected_rows() == []
    assert table.cell_delegate.active_editor is not None
    end = _table_point(table, last)
    _mouse(line, QEvent.Type.MouseMove, end)
    _mouse(table.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert table.cell_delegate.active_editor is None
    assert table.selected_rows() == (list(range(last + 1)) if last == 2 else [0])
    assert table.horizontalHeader()._selection_active == (last == -1)


def test_drag_within_active_cell_editor_keeps_text_editing(selection_page):
    """光标所在行内的横向拖动仍交给单元格编辑器。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    assert table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    left = line.mapToGlobal(QPoint(4, line.height() // 2))
    right = line.mapToGlobal(QPoint(45, line.height() // 2))
    _mouse(line, QEvent.Type.MouseButtonPress, left)
    _mouse(line, QEvent.Type.MouseMove, right)
    _mouse(line, QEvent.Type.MouseButtonRelease, right)
    assert table.cell_delegate.active_editor is not None
    assert table.selected_rows() == []
    assert not table.horizontalHeader()._selection_active


@pytest.mark.parametrize("first,last", [(0, 2), (2, 1), (-1, 2), (2, -1)])
@pytest.mark.parametrize("receiver_kind", ["source", "editor", "viewport"])
def test_right_blank_drag_selects_rows_and_header(selection_page, first, last, receiver_kind):
    editor, block = selection_page
    table = block.tables["parameters"]
    start = _table_point(table, first, right=True)
    end = _table_point(table, last, right=True)
    source = table.parentWidget()
    assert source is not None
    # 离屏平台下 widgetAt 会因虚拟屏幕尺寸返回 None，改用几何关系断言命中位置：
    # 起点必须在表格右侧空白处，且在承载表格的父控件之内。
    assert not table.rect().contains(table.mapFromGlobal(start)), "起点应落在表格右侧空白"
    assert source.rect().contains(source.mapFromGlobal(start)), "起点应落在父控件内"
    receivers = {"source": source, "editor": editor, "viewport": editor.viewport()}
    _mouse(source, QEvent.Type.MouseButtonPress, start)
    _mouse(receivers[receiver_kind], QEvent.Type.MouseMove, end)
    _mouse(receivers[receiver_kind], QEvent.Type.MouseButtonRelease, end)
    assert table.selected_rows() == list(range(max(0, min(first, last)), max(first, last) + 1))
    assert table.horizontalHeader()._selection_active == (min(first, last) == -1)
    assert editor._background_mouse_selection_source is None
    assert QWidget.mouseGrabber() is not editor


@pytest.mark.parametrize("row", [0, 1, 2])
@pytest.mark.parametrize("jitter", [False, True])
def test_right_blank_click_positions_cursor_at_first_column_end(selection_page, row, jitter):
    """点击表格右侧空白时，定位到该行首列文本末尾。"""
    page, block = selection_page
    table = block.tables["parameters"]
    page.select_all_content()
    point = _table_point(table, row, right=True)
    _mouse(table.parentWidget(), QEvent.Type.MouseButtonPress, point)
    assert not table.selected_rows()
    if jitter:
        point += QPoint(1, 0)
        _mouse(page, QEvent.Type.MouseMove, point)
    _mouse(page, QEvent.Type.MouseButtonRelease, point)
    assert table.currentIndex().row() == row
    assert table.currentIndex().column() == table.first_editable_column()
    editor = table.cell_delegate.active_editor
    assert editor is not None
    line_editor = table.cell_delegate._line_editor(editor)
    assert line_editor.cursorPosition() == len(line_editor.text())
    assert line_editor.hasFocus()
    assert not line_editor.hasSelectedText()
    assert not table.selected_rows()
    assert not page.has_composite_selection()
    assert page._background_mouse_selection_source is None
    assert QWidget.mouseGrabber() is not page


@pytest.mark.parametrize("position", ["header", "below", "left"])
def test_blank_click_outside_data_rows_does_not_open_cell(selection_page, position):
    """表头、表格下方与左侧空白不能截断命中到某个数据行。"""
    page, block = selection_page
    table = block.tables["parameters"]
    if position == "header":
        point = _table_point(table, -1, right=True)
    elif position == "below":
        point = table.mapToGlobal(QPoint(table.width() + 30, table.height() + 2))
    else:
        point = table.viewport().mapToGlobal(QPoint(-5, table.rowHeight(0) // 2))
    _mouse(table.parentWidget(), QEvent.Type.MouseButtonPress, point)
    _mouse(page, QEvent.Type.MouseButtonRelease, point)
    assert table.cell_delegate.active_editor is None


@pytest.mark.parametrize("offset", [0, 2, 40, 120])
@pytest.mark.parametrize("selected", [False, True])
def test_press_below_all_code_does_not_select_last_line(selection_page, offset, selected):
    """页面尾部空白在按下阶段也只能清除选区，不能临时选中最近正文行。"""
    page, first_block = selection_page
    last_body = page._ordered_routine_blocks()[-1].body
    cursor = QTextCursor(last_body.document().firstBlock())
    cursor.setPosition(1)
    last_body.setTextCursor(cursor)
    first_block.body.setFocus()
    if selected:
        page.select_all_content()
    point = last_body.mapToGlobal(QPoint(100, last_body.height() + offset))
    viewport = page.viewport()
    # 离屏平台下 widgetAt 依赖虚拟屏幕尺寸，正文较宽时坐标会落到屏幕外而返回
    # None；这里直接用几何关系锁定「按点在正文之下、页面可视区之内」。
    assert viewport.rect().contains(viewport.mapFromGlobal(point)), "按点应落在页面可视区"
    assert not last_body.rect().contains(last_body.mapFromGlobal(point)), "按点应落在正文区域之外"
    source = viewport
    _mouse(source, QEvent.Type.MouseButtonPress, point)
    assert all(not block.body.textCursor().hasSelection() for block in page.blocks.values())
    assert all(not table.selected_rows() for table in page._all_tables())
    assert all(not table.horizontalHeader()._selection_active for table in page._all_tables())
    assert not page.has_composite_selection()
    assert page._mouse_selection_anchor is None
    if not selected:
        assert last_body.textCursor().position() == 1
    _mouse(source, QEvent.Type.MouseMove, point + QPoint(12, 2))
    assert all(not block.body.textCursor().hasSelection() for block in page.blocks.values())
    _mouse(source, QEvent.Type.MouseButtonRelease, point)
    assert not last_body.textCursor().hasSelection()
    assert QWidget.mouseGrabber() is not page


def test_drag_from_code_into_bottom_blank_still_extends_selection(selection_page):
    """从真实代码开始拖到页尾仍可选至末行，只禁止从空白开始的误选。"""
    page, _block = selection_page
    body = page._ordered_routine_blocks()[-1].body
    start = body.viewport().mapToGlobal(body.cursorRect(QTextCursor(body.document().firstBlock())).center())
    end = body.mapToGlobal(QPoint(100, body.height() + 40))
    _mouse(body.viewport(), QEvent.Type.MouseButtonPress, start)
    _mouse(body.viewport(), QEvent.Type.MouseMove, end)
    _mouse(body.viewport(), QEvent.Type.MouseButtonRelease, end)
    assert body.textCursor().hasSelection()
    assert body.textCursor().selectionEnd() == body.document().characterCount() - 1


@pytest.mark.parametrize("action", ["Delete", "Backspace", "F10", "menu"])
def test_body_selection_delete_uses_body_instead_of_declaration(selection_page, qtbot, action):
    page, block = selection_page
    body = block.body
    body.setFocus()
    cursor = body.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(2, QTextCursor.MoveMode.KeepAnchor)
    body.setTextCursor(cursor)
    if action == "menu":
        menu = page.build_context_menu_for_widget(body.viewport(), body.mapToGlobal(QPoint(5, 5)))
        assert menu is not None
        delete = next(item for item in menu.actions() if item.text().startswith("E.删除选区"))
        assert delete.isEnabled()
        delete.trigger()
        menu.deleteLater()
    else:
        qtbot.keyClick(body, getattr(Qt.Key, f"Key_{action}"))
    assert body.to_source_text().startswith("行0")
    assert block.subroutine_id in page.blocks
    body.undo()
    assert body.to_source_text().startswith("第一行0")


def test_background_body_drag_can_delete_selected_rows(selection_page, qtbot):
    page, block = selection_page
    body = block.body
    gutter = page.shared_line_number_area
    start = body.viewport().mapToGlobal(body.cursorRect(QTextCursor(body.document().firstBlock())).center())
    end = body.viewport().mapToGlobal(
        body.cursorRect(QTextCursor(body.document().findBlockByNumber(1))).center()
    )
    start.setX(gutter.mapToGlobal(QPoint(1, 0)).x())
    end.setX(start.x())
    _mouse(gutter, QEvent.Type.MouseButtonPress, start)
    _mouse(gutter, QEvent.Type.MouseMove, end)
    _mouse(gutter, QEvent.Type.MouseButtonRelease, end)
    assert page.has_composite_selection()
    assert page.hasFocus()
    qtbot.keyClick(page, Qt.Key.Key_Delete)
    assert [item.text for item in page.document.get_subroutine(block.subroutine_id).statements] == ["第一行2", "第一行3"]
    assert not page.has_composite_selection()


def test_composite_delete_refreshes_body_with_pending_draft(selection_page, qtbot):
    page, block = selection_page
    body = block.body
    cursor = body.textCursor()
    cursor.setPosition(0)
    cursor.insertText("草稿")
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
    cursor.movePosition(QTextCursor.MoveOperation.NextBlock, QTextCursor.MoveMode.MoveAnchor, 2)
    cursor.insertText("保留")
    assert body.pending
    parameters = block.tables["parameters"]
    page._apply_composite_selection((parameters, 2), (body, 1))
    qtbot.keyClick(parameters, Qt.Key.Key_Delete)
    assert body.to_source_text() == "保留第一行2\n第一行3"
    assert not body.pending
    assert len(page.document.get_subroutine(block.subroutine_id).parameters) == 2


def test_reverse_drag_only_selects_header_when_pointer_reaches_it(selection_page):
    editor, block = selection_page
    table, body = block.tables["parameters"], block.body
    cursor = QTextCursor(body.document().findBlockByNumber(2))
    start = body.viewport().mapToGlobal(body.cursorRect(cursor).center())
    _mouse(body.viewport(), QEvent.Type.MouseButtonPress, start)
    for row in (2, 0, -1, 2):
        _mouse(body.viewport(), QEvent.Type.MouseMove, _table_point(table, row))
        assert table.selected_rows() == list(range(max(0, row), 3))
        assert table.horizontalHeader()._selection_active == (row == -1)
        assert not body.extraSelections()
    _mouse(body.viewport(), QEvent.Type.MouseButtonRelease, _table_point(table, 2))
    assert table.selected_rows() == [2]
    assert not table.horizontalHeader()._selection_active
    assert editor.has_composite_selection()
    assert editor.copy_composite_selection()
    copied = QApplication.clipboard().text()
    assert "param2" in copied and "param0" not in copied


def test_blank_drag_can_cross_body_and_return_to_same_table(selection_page):
    editor, block = selection_page
    table, body = block.tables["parameters"], block.body
    start = _table_point(table, 1, right=True)
    cursor = QTextCursor(body.document().findBlockByNumber(2))
    end = body.viewport().mapToGlobal(body.cursorRect(cursor).center())
    _mouse(table.parentWidget(), QEvent.Type.MouseButtonPress, start)
    _mouse(body.viewport(), QEvent.Type.MouseMove, end)
    assert table.selected_rows() == [1, 2]
    assert body.textCursor().hasSelection()
    assert not body.extraSelections()
    assert editor.has_composite_selection()
    _mouse(editor, QEvent.Type.MouseMove, _table_point(table, 2, right=True))
    _mouse(editor, QEvent.Type.MouseButtonRelease, _table_point(table, 2, right=True))
    assert table.selected_rows() == [1, 2]
    assert not body.textCursor().hasSelection()
    assert not editor.has_composite_selection()


def test_repeated_composite_selection_endpoint_is_noop(selection_page, monkeypatch):
    """鼠标停留在同一行时重复事件不应重建所有控件的选区。"""
    editor, block = selection_page
    table, body = block.tables["parameters"], block.body
    calls = 0
    original = table.select_rows

    def counted_select_rows(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(table, "select_rows", counted_select_rows)
    anchor = (table, 0)
    target = (body, 2)
    editor._apply_composite_selection(anchor, target)
    first_calls = calls
    assert first_calls == 1
    for _ in range(20):
        editor._apply_composite_selection(anchor, target)
    assert calls == first_calls


def test_header_drag_into_body_keeps_header_selected(selection_page):
    editor, block = selection_page
    table, body = block.tables["parameters"], block.body
    header = table.horizontalHeader().viewport()
    end = body.viewport().mapToGlobal(body.cursorRect(QTextCursor(body.document().findBlockByNumber(1))).center())
    _mouse(header, QEvent.Type.MouseButtonPress, _table_point(table, -1))
    _mouse(header, QEvent.Type.MouseMove, end)
    _mouse(header, QEvent.Type.MouseButtonRelease, end)
    assert table.selected_rows() == [0, 1, 2]
    assert table.horizontalHeader()._selection_active
    assert body.textCursor().hasSelection()
    assert body.textCursor().position() == body.textCursor().selectionStart()
    assert editor.copy_composite_selection()
    assert "param0" in QApplication.clipboard().text()


def test_shift_click_header_extends_from_data_row(selection_page):
    _editor, block = selection_page
    table = block.tables["parameters"]
    _mouse(table.viewport(), QEvent.Type.MouseButtonPress, _table_point(table, 1))
    _mouse(table.viewport(), QEvent.Type.MouseButtonRelease, _table_point(table, 1))
    header = table.horizontalHeader().viewport()
    _mouse(header, QEvent.Type.MouseButtonPress, _table_point(table, -1), Qt.KeyboardModifier.ShiftModifier)
    _mouse(header, QEvent.Type.MouseButtonRelease, _table_point(table, -1), Qt.KeyboardModifier.ShiftModifier)
    assert table.selected_rows() == [0, 1]
    assert table.horizontalHeader()._selection_active


@pytest.mark.parametrize("from_head", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_composite_delete_preserves_unselected_flow_shell(qtbot, from_head, reverse):
    """跨正文与下个函数表格删除时，未选中的流程头不能留下残缺结构。"""
    editor, first_id, second_id = _build_editor()
    qtbot.addWidget(editor)
    source = ".如果 (真)\n    ABC\n.否则 ()\n    DEF\n.如果结束 ()\nZ"
    editor.document.get_subroutine(first_id).statements = (
        editor.document.serializer.deserialize_statements(source)
    )
    editor.refresh()
    first_body = editor.blocks[first_id].body
    before = first_body.to_source_text()
    start = (first_body, 0 if from_head else 1)
    end = (editor.blocks[second_id].tables["declaration"], 0)
    editor._apply_composite_selection(end if reverse else start, start if reverse else end)
    errors = []
    editor.validation_failed.connect(errors.append)
    assert editor.delete_composite_selection(), errors
    after = editor.blocks[first_id].body.to_source_text()
    if from_head:
        assert not after.strip()
    else:
        assert [row.role for row in editor.blocks[first_id].body._flow_layout.rows[:5]] == [
            "start", "body", "branch", "body", "tail",
        ]
        assert "ABC" not in after and "DEF" not in after and "Z" not in after
    assert editor.document.program.find_subroutine(second_id) is None
    assert editor.document.undo()
    editor.refresh()
    assert editor.blocks[first_id].body.to_source_text() == before
    assert editor.document.program.find_subroutine(second_id) is not None
    assert editor.document.redo()
    editor.refresh()
    assert editor.blocks[first_id].body.to_source_text() == after
    editor.stop_timers()


def test_blank_click_clears_selection_and_select_all_includes_headers(selection_page):
    editor, block = selection_page
    editor.select_all_content()
    tables = [segment for segment in editor._selection_segments() if hasattr(segment, "horizontalHeader")]
    assert all(table.horizontalHeader()._selection_active for table in tables)
    table = block.tables["parameters"]
    point = _table_point(table, 1, right=True)
    _mouse(table.parentWidget(), QEvent.Type.MouseButtonPress, point)
    _mouse(editor, QEvent.Type.MouseButtonRelease, point)
    assert not editor.has_composite_selection()
    assert all(not table.selected_rows() for table in tables)
    assert all(not table.horizontalHeader()._selection_active for table in tables)


def test_header_paste_inserts_before_first_parameter(selection_page):
    editor, block = selection_page
    table = block.tables["parameters"]
    assert editor._paste_composite_source((table, -1), ".参数 new_param, 整数型")
    assert [item.name for item in editor.document.get_subroutine(block.subroutine_id).parameters] == [
        "new_param", "param0", "param1", "param2",
    ]


def test_context_new_row_does_not_submit_entire_structured_page(selection_page, monkeypatch):
    """表格右键新建只提交目标表格，避免页面级正文同步重复执行。"""
    editor, block = selection_page
    table = block.tables["parameters"]
    calls = 0
    original = editor.submit

    def counted_submit():
        nonlocal calls
        calls += 1
        return original()

    monkeypatch.setattr(editor, "submit", counted_submit)
    before = table.model().rowCount()
    editor.add_row_for_routine(block.subroutine_id, "parameters", blank_name=True)
    assert table.model().rowCount() == before + 1
    assert calls == 0
    assert table.cell_delegate.active_editor is not None


def test_enter_adds_next_row_without_intermediate_table_repaint(selection_page, monkeypatch, qtbot):
    """名称回车提交并新增时，表格在同一帧内完成，避免旧布局闪烁。"""
    _editor, block = selection_page
    table = block.tables["parameters"]
    table.edit_from_end(table.model().index(0, 0))
    line = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line.setText("renamed")
    updates = []
    original = table.setUpdatesEnabled

    def tracked(enabled):
        updates.append(enabled)
        return original(enabled)

    monkeypatch.setattr(table, "setUpdatesEnabled", tracked)
    qtbot.keyClick(line, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert table.model().rowCount() == 4
    assert updates[:2] == [False, True]


@pytest.mark.parametrize("editing", [False, True])
def test_routine_declaration_enter_adds_parameter(selection_page, qtbot, editing):
    """函数声明表和名称编辑框回车仍进入参数表。"""
    _owner, block = selection_page
    table = block.tables["declaration"]
    table.setCurrentIndex(table.model().index(0, 0))
    target = table
    if editing:
        assert table.edit_from_end(table.currentIndex())
        target = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    before = block.tables["parameters"].model().rowCount()
    qtbot.keyClick(target, Qt.Key.Key_Return)
    assert block.tables["parameters"].model().rowCount() == before + 1
    assert block.tables["parameters"].cell_delegate.active_editor is not None


@pytest.mark.parametrize("is_class", [False, True])
@pytest.mark.parametrize("editing", [False, True])
def test_assembly_name_enter_reveals_first_variable(qtbot, is_class, editing):
    """空类成员/程序集变量表隐藏，名称回车后新增首行并进入编辑。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.is_class = is_class
    assembly.name = "类1" if is_class else "程序集1"
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()

    declaration = editor.tables["assembly"]
    variables = editor.tables["assembly_variables"]
    assert variables.model().rowCount() == 0
    assert not variables.isVisible()
    assert declaration._show_bottom_border

    declaration.setCurrentIndex(declaration.model().index(0, 0))
    target = declaration
    if editing:
        assert declaration.edit_from_end(declaration.currentIndex())
        target = declaration.cell_delegate._line_editor(
            declaration.cell_delegate.active_editor
        )
    qtbot.keyClick(target, Qt.Key.Key_Return)
    QApplication.processEvents()

    assert variables.model().rowCount() == 1
    assert variables.isVisible()
    assert not declaration._show_bottom_border
    assert variables.cell_delegate.active_editor is not None
    assert document.program.assemblies[0].assembly_variables[0].name == ""

    assert variables.submit()
    variables.select_rows([0])
    variables.delete_selected()
    QApplication.processEvents()
    assert variables.model().rowCount() == 0
    assert not variables.isVisible()
    assert declaration._show_bottom_border


def test_add_subroutine_does_not_refresh_existing_blocks(selection_page, monkeypatch):
    """右键新建子程序只创建新块，不重建已有函数编辑器。"""
    editor, block = selection_page
    original_refresh = type(block).refresh
    calls = 0

    def counted_refresh(instance):
        nonlocal calls
        calls += 1
        return original_refresh(instance)

    monkeypatch.setattr(type(block), "refresh", counted_refresh)
    node_id = editor.add_subroutine(block.subroutine_id)
    assert node_id in editor.blocks
    assert calls == 0
    assert editor.blocks[node_id] is not block
    assert editor.blocks[node_id].tables["declaration"].cell_delegate.active_editor is not None


def test_add_subroutine_skips_clean_body_sync(selection_page, monkeypatch):
    """新建子程序时没有正文草稿，不应触发已有函数的正文转换。"""
    editor, block = selection_page
    calls = 0
    original_sync = block.body.sync

    def counted_sync():
        nonlocal calls
        calls += 1
        return original_sync()

    monkeypatch.setattr(block.body, "sync", counted_sync)
    editor.add_subroutine(block.subroutine_id)
    assert calls == 0
