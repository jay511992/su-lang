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
    first_id = commands.add_subroutine("第一个")
    second_id = commands.add_subroutine("第二个")
    document.get_subroutine(first_id).statements = [
        Statement(text=f"第一行{index}") for index in range(4)
    ]
    document.get_subroutine(second_id).statements = [
        Statement(text=f"第二行{index}") for index in range(3)
    ]
    document.get_subroutine(first_id).parameters = [
        Parameter(name=f"参数{index}", type=DataType("整数型")) for index in range(3)
    ]
    editor = StructuredCodeEditor(document, assembly.id)
    editor.show_all_subroutines()
    editor.resize(1100, 850)
    editor.show()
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


def test_header_click_after_selecting_all_data_rows(selection_page):
    _editor, block = selection_page
    table = block.tables["parameters"]
    table.select_rows([0, 1, 2])
    assert not table.horizontalHeader()._selection_active
    table.select_all_rows()
    assert table.horizontalHeader()._selection_active
    for _ in range(2):
        _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonPress, _table_point(table, -1))
        _mouse(table.horizontalHeader().viewport(), QEvent.Type.MouseButtonRelease, _table_point(table, -1))
        assert table.selected_rows() == [0, 1, 2]
        assert table.horizontalHeader()._selection_active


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


@pytest.mark.parametrize("first,last", [(0, 2), (2, 1), (-1, 2), (2, -1)])
@pytest.mark.parametrize("receiver_kind", ["source", "editor", "viewport"])
def test_right_blank_drag_selects_rows_and_header(selection_page, first, last, receiver_kind):
    editor, block = selection_page
    table = block.tables["parameters"]
    start = _table_point(table, first, right=True)
    end = _table_point(table, last, right=True)
    source = QApplication.widgetAt(start)
    assert source is table.parentWidget()
    receivers = {"source": source, "editor": editor, "viewport": editor.viewport()}
    _mouse(source, QEvent.Type.MouseButtonPress, start)
    _mouse(receivers[receiver_kind], QEvent.Type.MouseMove, end)
    _mouse(receivers[receiver_kind], QEvent.Type.MouseButtonRelease, end)
    assert table.selected_rows() == list(range(max(0, min(first, last)), max(first, last) + 1))
    assert table.horizontalHeader()._selection_active == (min(first, last) == -1)
    assert editor._background_mouse_selection_source is None
    assert QWidget.mouseGrabber() is not editor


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
    assert "参数2" in copied and "参数0" not in copied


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
    assert "参数0" in QApplication.clipboard().text()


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
    assert editor._paste_composite_source((table, -1), ".参数 新参数, 整数型")
    assert [item.name for item in editor.document.get_subroutine(block.subroutine_id).parameters] == [
        "新参数", "参数0", "参数1", "参数2",
    ]
