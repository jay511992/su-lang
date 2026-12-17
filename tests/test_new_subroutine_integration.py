"""覆盖完整主窗口的右键新建信号链，防止局部优化被外层刷新抵消。"""

from unittest.mock import Mock

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QApplication

from compiler.cpp_generator import CppGenerator
from model.ast import Constant, Parameter, Statement, Subroutine, Variable
from state.document import ProjectDocument
from ui.main_window import MainWindow
from ui.table_view import CellLineEdit


@pytest.fixture
def code_window(qapp):
    window = MainWindow()
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.subroutines = [
        Subroutine(name=f"函数{index}", statements=[Statement(text="输出调试文本 (1)")])
        for index in range(3)
    ]
    window.document = document
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    qapp.processEvents()
    try:
        yield window
    finally:
        for index in range(window.code_tabs.count()):
            page = window.code_tabs.widget(index)
            if hasattr(page, "shutdown"):
                page.shutdown()
        # 不执行 closeEvent，以免测试写入个人工作区或弹出保存提示。
        window.hide()
        window.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_context_new_keeps_existing_blocks_and_skips_cpp(code_window, monkeypatch):
    window = code_window
    page = window.current_page()
    assembly_id = page.assembly_id
    original_ids = list(page.structured.blocks)
    originals = tuple(window.document.program.assemblies[0].subroutines)
    bodies = {key: block.body for key, block in page.structured.blocks.items()}
    refresh = Mock(wraps=page.refresh_from_document)
    monkeypatch.setattr(page, "refresh_from_document", refresh)
    cpp = Mock(side_effect=AssertionError("右键新建不应生成 C++"))
    monkeypatch.setattr(CppGenerator, "generate_code_file", cpp)
    monkeypatch.setattr(CppGenerator, "generate_declaration_file", cpp)
    drafts = []
    page.draft_changed.connect(lambda: drafts.append(True))
    for body in bodies.values():
        body.draft_changed.connect(lambda: drafts.append(True))
    table = page.structured.blocks[original_ids[0]].tables["declaration"]
    menu = table.build_context_menu(QPoint(5, 5))
    menu.actions()[0].trigger()
    QApplication.processEvents()

    assembly = next(item for item in window.document.program.assemblies if item.id == assembly_id)
    new_id = assembly.subroutines[1].id
    assert [item.id for item in assembly.subroutines] == [original_ids[0], new_id, *original_ids[1:]]
    assert new_id not in original_ids
    assert assembly.subroutines[0] is originals[0]
    assert assembly.subroutines[2] is originals[1]
    assert not drafts
    refresh.assert_not_called()
    cpp.assert_not_called()
    assert all(page.structured.blocks[key].body is body for key, body in bodies.items())
    assert set(page.structured.blocks[new_id].tables) == {"declaration"}
    editor = QApplication.focusWidget()
    assert isinstance(editor, CellLineEdit)
    assert editor.cursorPosition() == len(editor.text())
    assert not editor.hasSelectedText()
    assert page.is_modified
    page.structured.submit_table_drafts()
    assert assembly.subroutines[1].name in page.read_source()

    # 外部修改仍须载入，撤销/重做后结构与新增名称保持一致。
    assert window.document.undo()
    window._on_document_changed()
    assert new_id not in page.structured.blocks
    assert window.document.redo()
    window._on_document_changed()
    assert new_id in page.structured.blocks
    assert refresh.call_count == 2


def test_new_subroutine_creates_declaration_tables_only_when_used(code_window, qtbot):
    window = code_window
    page = window.current_page()
    anchor = page.structured.blocks[page.subroutine_id].tables["declaration"]
    menu = anchor.build_context_menu(QPoint(5, 5))
    menu.actions()[0].trigger()
    block = page.structured.blocks[page.subroutine_id]
    declaration = block.tables["declaration"]
    assert set(block.tables) == {"declaration"}

    qtbot.keyClick(declaration.cell_delegate.active_editor, Qt.Key.Key_L, Qt.KeyboardModifier.ControlModifier)
    variables = block.tables["variables"]
    assert variables.isVisible()
    assert variables.model().rowCount() == 1
    assert "parameters" not in block.tables
    assert QApplication.focusWidget() is variables.cell_delegate.active_editor
    assert variables.submit()

    assert declaration.edit_from_end(declaration.model().index(0, 0))
    qtbot.keyClick(declaration.cell_delegate.active_editor, Qt.Key.Key_Return)
    parameters = block.tables["parameters"]
    assert parameters.isVisible()
    assert parameters.model().rowCount() == 1
    assert QApplication.focusWidget() is parameters.cell_delegate.active_editor
    assert block.declarations_layout.indexOf(parameters) < block.declarations_layout.indexOf(variables)
    assert parameters in page.structured._context_menu_widgets
    assert parameters.viewport() in page.structured._context_menu_widgets
    assert all(table.width() == declaration.width() for table in block.tables.values())


def test_large_project_open_keeps_initial_code_page_lazy(qapp):
    """大型项目打开时只初始化首个函数，避免同步创建整页编辑器。"""
    window = MainWindow()
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.subroutines = [
        Subroutine(name=f"函数{index}", statements=[Statement(text="输出调试文本 (1)")])
        for index in range(20)
    ]
    try:
        window._activate_project_document(document)
        page = window.current_page()
        assert page is not None
        assert len(page.structured.blocks) == 1
        assert page.structured.active_id == assembly.subroutines[0].id
    finally:
        for index in range(window.code_tabs.count()):
            page = window.code_tabs.widget(index)
            if hasattr(page, "shutdown"):
                page.shutdown()
        window.hide()
        window.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_declaration_enter_commits_name_and_parameter_together(code_window, qtbot, monkeypatch):
    document = code_window.document
    page = code_window.current_page()
    routine = document.get_subroutine(page.subroutine_id)
    block = page.structured.blocks[routine.id]
    routine.parameters = [Parameter(name="已有参数")]
    page.structured.refresh()
    parameters = block.tables["parameters"]
    declaration = block.tables["declaration"]
    assert declaration.edit_from_end(declaration.model().index(0, 0))
    editor = declaration.cell_delegate.active_editor
    editor.setText("重命名函数")
    commit = Mock(side_effect=AssertionError("函数声明回车不应提交整个项目"))
    monkeypatch.setattr(document, "commit", commit)
    history_size = len(document.history.past)

    qtbot.keyClick(editor, Qt.Key.Key_Return)
    QApplication.processEvents()

    updated = document.get_subroutine(routine.id)
    assert updated.name == "重命名函数"
    assert [item.name for item in updated.parameters] == ["已有参数", ""]
    assert updated.statements is routine.statements
    assert len(document.history.past) == history_size + 1
    assert QApplication.focusWidget() is parameters.cell_delegate.active_editor
    assert parameters.currentIndex().row() == 1
    commit.assert_not_called()
    assert document.undo()
    restored = document.get_subroutine(routine.id)
    assert restored.name == routine.name
    assert restored.parameters == routine.parameters
    assert restored.statements == routine.statements


@pytest.mark.parametrize("mode", ["table", "e_source"])
def test_open_saved_project_colors_code_before_first_event(qtbot, monkeypatch, tmp_path, mode):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.variables = [Variable(name="当前变量")]
    routine.statements = [Statement(text='当前变量 = #项目常量'), Statement(text='输出调试文本 ("中文")')]
    document.program.constants = [Constant(name="项目常量", value="2")]
    tab = {"kind": "code_file", "id": document.program.code_files[0].id, "mode": mode}
    document.set_workspace_session({"tabs": [tab], "active": tab})
    path = document.save(tmp_path / "着色回归.suproj", validate=False)
    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window.recent_projects, "add", lambda _path: None)
    try:
        assert window._load_project_path(path)
        page = window.current_page()
        assert page.mode == mode
        editor = page.source_editor if mode == "e_source" else page.structured.blocks[routine.id].body
        highlighter = editor.highlighter
        for fragment, expected in (("#项目常量", highlighter.constant_format), ('"中文"', highlighter.string_format)):
            block = editor.document().findBlock(editor.toPlainText().index(fragment))
            start = block.text().index(fragment)
            assert any(item.start == start and item.length == len(fragment)
                       and item.format.foreground() == expected.foreground() for item in block.layout().formats())
    finally:
        for index in range(window.code_tabs.count()):
            page = window.code_tabs.widget(index)
            if hasattr(page, "shutdown"):
                page.shutdown()


def test_source_preview_is_generated_on_read_and_stays_current(code_window, monkeypatch):
    """表格新建不生成隐藏预览，读取、保存和切换预览仍取得最新源码。"""
    page = code_window.current_page()
    serialize = Mock(wraps=page._serialize_for_mode)
    monkeypatch.setattr(page, "_serialize_for_mode", serialize)
    new_id = page.structured.add_subroutine()
    serialize.assert_not_called()
    source = page.read_source()
    assert code_window.document.get_subroutine(new_id).name in source
    serialize.assert_called_once_with("e_source")
    assert page.read_source() == source
    assert serialize.call_count == 1
    page.structured.add_subroutine()
    page.mark_saved()
    assert page._saved_source == page.read_source()
    assert not page.is_modified
    page.structured.add_subroutine()
    assert page.is_modified
    assert page.set_mode("e_source")
    assert page.source_editor.toPlainText() == code_window.document.read_code_file_source(page.code_file_id)


def test_main_window_mode_switch_does_not_select_variable_rows(code_window):
    """完整主窗口的模式及导航信号链也不能重新选中参数或变量行。"""
    page = code_window.current_page()
    routine = code_window.document.get_subroutine(page.subroutine_id)
    routine.variables = [Variable(name="模式切换变量")]
    page.structured.refresh()
    table = page.structured.blocks[routine.id].tables["variables"]
    table.edit_from_end(table.model().index(0, 0))
    assert page.set_mode("e_source")
    assert page.set_mode("table")
    QApplication.processEvents()
    assert all(not item.selected_rows() for item in page.structured._all_tables())


def test_body_pending_projection_cache_handles_load_edit_undo_and_indent(code_window, monkeypatch):
    """缓存覆盖程序化载入、真实输入和格式元数据；不依赖 isModified。"""
    body = next(iter(code_window.current_page().structured.blocks.values())).body
    body._pending_projection_cache = None
    project = Mock(wraps=body.to_source_text)
    monkeypatch.setattr(body, "to_source_text", project)
    assert body.pending_source() is None
    assert body.pending_source() is None
    assert project.call_count == 1
    baseline = body.to_source_text()
    body.setPlainText("输出调试文本 (123)")
    assert not body.document().isModified()
    assert "123" in body.pending_source()
    body.setPlainText(baseline)
    assert body.pending_source() is None
    cursor = body.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    body.setTextCursor(cursor)
    body.insertPlainText(" ")
    assert body.pending
    body.undo()
    assert not body.pending
    body._set_block_logical_indent(body.document().firstBlock(), "    ")
    assert body.pending_source().startswith("    ")
    body.undo()
    assert not body.pending


def test_ctrl_l_in_body_appends_local_variable_and_focuses_name_editor(code_window, qtbot):
    """正文 Ctrl+L 总是追加局部变量，并把焦点交给新行名称。"""
    page = code_window.current_page()
    routine = code_window.document.program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="已有变量")]
    page.structured.refresh()
    block = page.structured.blocks[routine.id]
    body = block.body
    table = block.tables["variables"]
    table.setCurrentIndex(table.model().index(0, 0))
    body.setPlainText("输出调试文本 (123)")
    assert body.pending
    body.setFocus()

    qtbot.keyClick(body, Qt.Key.Key_L, modifier=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()

    assert table.model().rowCount() == 2
    assert [item.name for item in code_window.document.get_subroutine(routine.id).variables] == [
        "已有变量", "",
    ]
    assert not body.pending
    assert "123" in code_window.document.get_subroutine(routine.id).statements[0].text
    assert QApplication.focusWidget() is table.cell_delegate._line_editor(
        table.cell_delegate.active_editor
    )


def test_ctrl_l_in_variable_table_inserts_after_current_row(code_window, qtbot):
    """局部变量表 Ctrl+L 在当前行后插入。"""
    page = code_window.current_page()
    routine = code_window.document.program.assemblies[0].subroutines[0]
    routine.variables = [
        Variable(name="变量甲"),
        Variable(name="变量乙"),
        Variable(name="变量丙"),
    ]
    page.structured.refresh()
    block = page.structured.blocks[routine.id]
    table = block.tables["variables"]
    table.setCurrentIndex(table.model().index(1, 0))
    table.setFocus()

    qtbot.keyClick(table, Qt.Key.Key_L, modifier=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()

    assert table.model().rowCount() == 4
    assert [item.name for item in code_window.document.get_subroutine(routine.id).variables] == [
        "变量甲", "变量乙", "", "变量丙",
    ]
    assert table.currentIndex().row() == 2
    assert QApplication.focusWidget() is table.cell_delegate._line_editor(
        table.cell_delegate.active_editor
    )


def test_ctrl_l_in_active_variable_cell_submits_and_inserts(code_window, qtbot):
    """单元格编辑中按 Ctrl+L 先保存输入，再在当前行后插入。"""
    page = code_window.current_page()
    routine = code_window.document.program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="原变量"), Variable(name="末变量")]
    page.structured.refresh()
    table = page.structured.blocks[routine.id].tables["variables"]
    assert table.edit_from_end(table.model().index(0, 0))
    line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line_editor.setText("新名称")

    qtbot.keyClick(line_editor, Qt.Key.Key_L, modifier=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()

    assert [item.name for item in code_window.document.get_subroutine(routine.id).variables] == [
        "新名称", "", "末变量",
    ]
    assert table.currentIndex().row() == 1
    assert QApplication.focusWidget() is table.cell_delegate._line_editor(
        table.cell_delegate.active_editor
    )


def test_ctrl_l_in_variable_table_without_current_row_appends(code_window, qtbot):
    """变量表无当前行时 Ctrl+L 追加到末尾。"""
    page = code_window.current_page()
    routine = code_window.document.program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="原变量")]
    page.structured.refresh()
    table = page.structured.blocks[routine.id].tables["variables"]
    table.setCurrentIndex(table.model().index(-1, -1))
    table.setFocus()

    qtbot.keyClick(table, Qt.Key.Key_L, modifier=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()

    assert [item.name for item in code_window.document.get_subroutine(routine.id).variables] == [
        "原变量", "",
    ]
    assert table.currentIndex().row() == 1


@pytest.mark.parametrize("section", ["declaration", "parameters"])
def test_ctrl_l_in_other_routine_tables_appends_variable(code_window, qtbot, section):
    """函数声明和参数表也属于当前函数，按快捷键追加局部变量。"""
    page = code_window.current_page()
    routine = code_window.document.program.assemblies[0].subroutines[0]
    routine.variables = [Variable(name="原变量")]
    if section == "parameters":
        routine.parameters = [Parameter(name="原参数")]
    page.structured.refresh()
    block = page.structured.blocks[routine.id]
    table = block.tables[section]
    table.setCurrentIndex(table.model().index(0, 0))
    table.setFocus()

    qtbot.keyClick(table, Qt.Key.Key_L, modifier=Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()

    assert [item.name for item in code_window.document.get_subroutine(routine.id).variables] == [
        "原变量", "",
    ]
    assert block.tables["variables"].currentIndex().row() == 1


@pytest.mark.parametrize("section", ["declaration", "parameters"])
def test_cell_loading_is_not_editing_but_typing_is(code_window, section):
    """声明名称和类型输入框载入值时不产生草稿，真实输入仍发通知。"""
    page = code_window.current_page()
    node_id = next(iter(page.structured.blocks))
    if section == "parameters":
        page.structured.add_row_for_routine(node_id, "parameters")
    table = page.structured.blocks[node_id].tables[section]
    table.submit()
    changes = []
    page.draft_changed.connect(lambda: changes.append(True))
    table.edit_from_end(table.model().index(0, 1 if section == "parameters" else 0))
    assert not changes
    line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line_editor.insert("x")
    assert changes


def test_invalid_identifier_keeps_cell_editor_focus_for_correction(code_window):
    """名称校验失败后仍可直接继续修改当前单元格。"""
    page = code_window.current_page()
    node_id = next(iter(page.structured.blocks))
    table = page.structured.blocks[node_id].tables["declaration"]
    assert table.edit_from_end(table.model().index(0, 0))
    editor = table.cell_delegate.active_editor
    line_editor = table.cell_delegate._line_editor(editor)

    line_editor.setText("非法 名称")
    assert not table.submit()
    QApplication.processEvents()

    assert table.cell_delegate.active_editor is editor
    assert not line_editor.isReadOnly()
    assert line_editor.isEnabled()
    assert QApplication.focusWidget() is line_editor

    line_editor.setText("valid_name")
    assert table.submit()
    QApplication.processEvents()
    assert table.cell_delegate.active_editor is None


def test_identifier_editor_blocks_invalid_keystrokes(code_window, qtbot, monkeypatch):
    """声明名称输入阶段拦截数字开头和空格，并保留编辑焦点。"""
    page = code_window.current_page()
    node_id = next(iter(page.structured.blocks))
    table = page.structured.blocks[node_id].tables["declaration"]
    assert table.edit_from_end(table.model().index(0, 0))
    line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    line_editor.clear()
    beeps = []
    monkeypatch.setattr(QApplication, "beep", lambda: beeps.append(True))

    qtbot.keyClick(line_editor, Qt.Key.Key_1)
    assert line_editor.text() == ""
    assert beeps
    line_editor.setText("valid_name")
    assert line_editor.text() == "valid_name"


def test_new_subroutine_submits_existing_body_draft(code_window):
    page = code_window.current_page()
    first_id = next(iter(page.structured.blocks))
    body = page.structured.blocks[first_id].body
    body.setPlainText("输出调试文本 (123)")
    assert body.pending
    table = page.structured.blocks[first_id].tables["declaration"]
    table.build_context_menu(QPoint(5, 5)).actions()[0].trigger()
    assert not body.pending
    assert "123" in code_window.document.get_subroutine(first_id).statements[0].text


def test_origin_refresh_exclusion_keeps_other_pages_current(code_window, monkeypatch):
    window = code_window
    origin = window.current_page()
    # 同一文档的另一个视图必须收到更新，外部属性修改必须刷新两页。
    other = window._create_code_page(origin.code_file_id)
    origin_refresh = Mock(wraps=origin.refresh_from_document)
    other_refresh = Mock(wraps=other.refresh_from_document)
    monkeypatch.setattr(origin, "refresh_from_document", origin_refresh)
    monkeypatch.setattr(other, "refresh_from_document", other_refresh)
    origin.document_changed.emit()
    origin_refresh.assert_not_called()
    other_refresh.assert_called_once()
    window._on_document_changed()
    origin_refresh.assert_called_once()
    assert other_refresh.call_count == 2


def test_shared_completions_keep_local_scope_and_details(code_window):
    """公共候选复用后的函数签名、局部作用域和插入文本应与独立生成一致。"""
    from dataclasses import replace

    from model.ast import DataType, Parameter, Variable
    from model.editor_symbols import collect_editor_symbols

    page = code_window.current_page()
    program = code_window.document.program
    first, second = program.assemblies[0].subroutines[:2]
    first.parameters = [Parameter(name="第一参数", type=DataType("整数型"))]
    second.variables = [Variable(name="局部文本", type=DataType("文本型"))]
    first.remark = "函数提示说明"
    symbols = collect_editor_symbols(program)
    shared = page._symbol_completion_entries(
        replace(symbols, parameters=(), local_variables=()), program=program,
    )
    for routine in (first, second):
        scoped = collect_editor_symbols(program, routine_ids=(routine.id,))
        expected = page._symbol_completion_entries(scoped, program=program, routine_id=routine.id)
        actual = page._symbol_completion_entries(
            scoped, program=program, routine_id=routine.id, shared_entries=shared,
        )
        assert {(item[0], item[2]): item for item in actual} == {
            (item[0], item[2]): item for item in expected
        }


def test_source_background_coalesces_and_reads_memory(code_window, qtbot, monkeypatch):
    """后台缓存在连续修改后只生成最新版本，读取缓存不再同步序列化。"""
    page = code_window.current_page()
    page.structured.add_subroutine()
    page.structured.add_subroutine()
    assert page._source_preview_worker is None
    assert page._source_preview_timer.isActive()
    qtbot.waitUntil(lambda: page._source_cache_generation == page._source_generation, timeout=5000)
    expected = code_window.document.read_code_file_source(page.code_file_id)
    serializer = Mock(side_effect=AssertionError("内存命中不应重新转换"))
    monkeypatch.setattr(page, "_serialize_for_mode", serializer)
    assert page.read_source() == expected
    serializer.assert_not_called()
    page.structured.add_subroutine()
    page.shutdown()
    assert not page._source_preview_timer.isActive()


def test_source_failed_generation_does_not_retry_forever(code_window):
    """失败版本保留错误，旧版本完成时仅补算最新版本。"""
    from types import SimpleNamespace

    page = code_window.current_page()
    page._source_generation += 1
    worker = SimpleNamespace(generation=page._source_generation, program_identity=id(page.document.program))
    page._source_preview_worker = worker
    page._source_preview_failed(worker.generation, "测试错误", worker)
    page._source_preview_finished(worker)
    assert not page._source_preview_timer.isActive()
    page._source_preview_worker = worker
    page._source_generation += 1
    previous = page._source_cache
    page._source_preview_completed(worker.generation, "过期文本", worker)
    assert page._source_cache == previous
    page._source_preview_finished(worker)
    assert page._source_preview_timer.isActive()
