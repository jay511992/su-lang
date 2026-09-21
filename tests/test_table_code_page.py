"""统一表格页面契约：三类文件共用交互，内容按文件类型隔离。"""

import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent, QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from shiboken6 import isValid

from model.ast import DataType, Parameter, TypeDefinition, Variable
from model.editor_settings import EditorSettings
from model.project_templates import create_project
from modules.syntax_registry import build_syntax_registry
from state.document import ProjectDocument
from ui.table_code_page import TableCodePage
from ui.table_view import StructureTableView


@pytest.fixture
def document(tmp_path):
    program = create_project("console", "统一页面测试")
    assembly = program.assemblies[0]
    assembly.subroutines[0].statements = []
    assembly.subroutines[0].variables = [Variable(name="本地计数", type=DataType("整数型"))]
    assembly.global_variables = [Variable(name="全局计数", type=DataType("整数型"))]
    assembly.type_definitions = [TypeDefinition(
        name="用户信息", members=[Variable(name="用户编号", type=DataType("整数型"))],
    )]
    result = ProjectDocument(program)
    result.path = tmp_path / "统一页面测试.suproj"
    return result


@pytest.fixture(params=["code", "globals", "types"])
def page(request, qtbot, document):
    code_file = document.code_file_for_kind(request.param)
    result = TableCodePage.create_for_file(document, code_file.id)
    qtbot.addWidget(result)
    result.resize(1000, 700)
    result.show()
    yield result
    result.shutdown()


def _editable_table(page):
    section = {"code": "variables", "globals": "global_variables", "types": "members"}[page.file_kind]
    return next(table for table in page.findChildren(StructureTableView) if table.model().section == section)


def test_unnamed_rows_do_not_report_errors_when_switching_views(page):
    table = _editable_table(page)
    model = table.model()
    errors = []
    page.validation_failed.connect(errors.append)
    assert model.setData(model.index(0, 0), "", Qt.ItemDataRole.EditRole)
    assert page.set_mode("e_source")
    assert page.set_mode("cpp_source")
    assert page.set_mode("table")
    assert errors == []
    assert page.last_error == ""
    assert page.document.validate() == []


def test_factory_selects_layout_and_keeps_source_contents_separate(page):
    """工厂创建同一页面契约，各文件只渲染自己的结构和源码。"""
    assert isinstance(page, TableCodePage)
    sections = {table.model().section for table in page.findChildren(StructureTableView)}
    expected = {
        "code": {"assembly", "declaration", "parameters", "variables"},
        "globals": {"global_variables"},
        "types": {"type_definitions", "members"},
    }
    assert sections == expected[page.file_kind]
    assert sections.issubset(page.profile.sections)
    markers = {"code": ".子程序", "globals": ".全局变量", "types": ".数据类型"}
    assert page.set_mode("source")
    assert page.mode == "e_source"
    assert page.current_editor() is page.source_editor
    assert page.source_button.isChecked()
    assert page.source_editor.isReadOnly()
    source = page.source_editor.toPlainText()
    assert source.startswith(".版本 2")
    for kind, marker in markers.items():
        assert (marker in source) == (kind == page.file_kind)
    assert page.set_mode("cpp_source")
    assert page.current_editor() is page.cpp_source_editor
    assert page.cpp_source_button.isChecked()
    assert page.cpp_source_editor.isReadOnly()
    cpp = page.cpp_source_editor.toPlainText()
    expected_cpp = {"code": "本地计数", "globals": "全局计数", "types": "struct 用户信息"}
    assert expected_cpp[page.file_kind] in cpp
    if page.file_kind != "code":
        assert "_启动子程序" not in cpp
    assert page.set_mode("table")
    assert page.stack.currentWidget() is page.table_content
    assert page.table_button.isChecked()


def test_common_settings_and_registry_reach_all_table_cells(page):
    """字体和类型注册表的公共更新覆盖已创建表格及两种源码视图。"""
    settings = replace(EditorSettings.defaults(), font_size=16)
    registry = build_syntax_registry()
    page.apply_editor_settings(settings)
    page.set_syntax_registry(registry)
    for editor in (page.source_editor, page.cpp_source_editor):
        assert editor.editor_settings.font_size == 16
    for table in page.findChildren(StructureTableView):
        assert table.font().pointSize() == 16
        assert table.cell_delegate.syntax_registry is registry
        assert table.model().syntax_registry is registry


def test_common_sync_commits_cell_drafts_and_updates_previews(page):
    """声明布局与函数布局都及时上报草稿，并在切换预览前提交。"""
    table = _editable_table(page)
    changes = []
    page.draft_changed.connect(lambda: changes.append(page.has_pending))
    table.edit_from_end(table.model().index(0, 0))
    editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
    editor.setText("更新计数")
    assert page.has_pending
    assert True in changes
    assert page.set_mode("e_source")
    assert not page.has_pending
    assert "更新计数" in page.source_editor.toPlainText()
    assert "更新计数" in page.document.read_code_file_source(page.code_file_id)
    assert page.set_mode("cpp_source")
    assert "更新计数" in page.cpp_source_editor.toPlainText()


def test_common_clipboard_pastes_declarations_and_preview_is_read_only(page):
    """公共剪贴板入口粘贴到表格，源码模式的剪切粘贴不能改变 AST。"""
    table = _editable_table(page)
    table.setCurrentIndex(table.model().index(0, 0))
    table.setFocus()
    directive = {"code": ".局部变量", "globals": ".全局变量", "types": ".成员"}[page.file_kind]
    QApplication.clipboard().setText(f"{directive} 粘贴计数, 整数型\n")
    page.clipboard_action("paste")
    assert "粘贴计数" in page.document.read_code_file_source(page.code_file_id)
    assert page.set_mode("e_source")
    page.source_editor.selectAll()
    page.clipboard_action("copy")
    source = page.source_editor.toPlainText()
    assert QApplication.clipboard().text().strip() == source.strip()
    snapshot = page.document.program.to_dict()
    page.clipboard_action("cut")
    QApplication.clipboard().setText("禁止写入预览")
    page.clipboard_action("paste")
    assert page.source_editor.toPlainText() == source
    assert page.document.program.to_dict() == snapshot


def test_failed_preview_keeps_current_view_and_can_retry(page, monkeypatch):
    """预览生成失败不切到空白页，修正后可正常重试。"""
    generate = page._generate_cpp_source

    def fail():
        raise ValueError("模拟生成失败")

    monkeypatch.setattr(page, "_generate_cpp_source", fail)
    assert not page.set_mode("cpp_source")
    assert page.mode == "table"
    assert page.stack.currentWidget() is page.table_content
    assert page.table_button.isChecked()
    assert "模拟生成失败" in page.last_error
    assert not hasattr(page, "error_label")
    monkeypatch.setattr(page, "_generate_cpp_source", generate)
    assert page.set_mode("cpp_source")
    assert not page.last_error


def test_table_pages_have_no_top_navigation_or_quick_actions(page):
    """三类表格页从内容开始，只在底部保留视图切换。"""
    assert page.layout().itemAt(0).widget() is page.stack
    assert page.layout().itemAt(1).widget().objectName() == "CodeModes"
    assert not hasattr(page, "error_label")


def test_page_and_build_errors_open_bottom_error_list(qtbot, document):
    """页面校验和调试构建失败均展开错误列表，保留具体编译诊断。"""
    from compiler.build_manager import BuildResult
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._activate_project_document(document)
    try:
        window.open_code_file(document.code_file_for_kind("code").id)
        page = window.current_table_code_page()
        page.show_error("模拟名称无效")
        assert not window.bottom_dock.isHidden()
        assert window.bottom_tabs.currentWidget() is window.output_panel.errors
        assert "模拟名称无效" in window.output_panel.errors.toPlainText()
        window.show_output_tab("输出")
        window._finish_debug_build(BuildResult(False, False, output="main.cpp:3: 模拟编译错误"))
        assert window.bottom_tabs.currentWidget() is window.output_panel.errors
        assert "main.cpp:3: 模拟编译错误" in window.output_panel.errors.toPlainText()
    finally:
        window._close_all_tabs_without_prompt()
        document.dirty = False


@pytest.mark.parametrize("mode", ["e_source", "cpp_source"])
def test_preview_rejects_keyboard_paste_and_input_method_changes(page, mode):
    """只读限制同时覆盖快捷键、缩进键、输入法和直接 MIME 粘贴。"""
    assert page.set_mode(mode)
    editor = page.current_editor()
    before = editor.toPlainText()
    editor.selectAll()
    for key in (Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Backspace, Qt.Key.Key_Delete, Qt.Key.Key_A):
        QTest.keyClick(editor, key)
        assert editor.toPlainText() == before
    QApplication.clipboard().setText("不可修改预览")
    QTest.keyClick(editor, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert editor.toPlainText() == before
    mime = QMimeData()
    mime.setText("不可修改预览")
    editor.insertFromMimeData(mime)
    assert editor.toPlainText() == before
    event = QInputMethodEvent()
    event.setCommitString("不可修改预览")
    QApplication.sendEvent(editor, event)
    assert editor.toPlainText() == before


def test_leaving_cpp_preview_does_not_generate_the_old_view_again(page, monkeypatch):
    """离开预览时，提交和刷新流程不能再触发一次旧视图生成。"""
    calls = []
    generate = page._generate_cpp_source

    def counted_generate():
        calls.append(page.file_kind)
        return generate()

    monkeypatch.setattr(page, "_generate_cpp_source", counted_generate)
    assert page.set_mode("cpp_source")
    assert page.set_mode("e_source")
    assert calls == [page.file_kind]


def test_whole_page_context_menu_dispatches_by_mode(page):
    """内容空白区也走公共菜单入口；源码预览不触发表格新增命令。"""
    menus = []

    def close_menu():
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            menus.append([item.text() for item in menu.actions()])
            menu.close()

    def send_context_menu():
        position = QPoint(2, 2)
        event = QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, position, page.stack.mapToGlobal(position),
        )
        QTimer.singleShot(20, close_menu)
        QApplication.sendEvent(page.stack, event)

    send_context_menu()
    assert menus and any(item.startswith("N.") for item in menus[-1])
    assert page.set_mode("e_source")
    send_context_menu()
    assert len(menus) == 2
    assert all(not item.startswith("N.") for item in menus[-1])


@pytest.mark.parametrize("file_kind", ["globals", "types"])
def test_rebuilt_layout_releases_registered_widgets(qtbot, document, file_kind):
    """反复重绘声明表不保留已删除 Qt 控件的引用。"""
    page = TableCodePage.create_for_file(document, document.code_file_for_kind(file_kind).id)
    qtbot.addWidget(page)
    try:
        for _ in range(3):
            page.refresh_from_document()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            assert all(isValid(widget) for widget in page._context_menu_widgets)
    finally:
        page.shutdown()


def test_factory_rejects_resource_file_without_changing_document(qapp, document):
    """二进制资源使用专用编辑器，不可误路由到声明布局。"""
    before = document.program.to_dict()
    with pytest.raises(ValueError, match="不支持的表格代码文件类型"):
        TableCodePage.create_for_file(document, document.code_file_for_kind("resources").id)
    assert document.program.to_dict() == before


def test_main_window_reuses_one_factory_for_all_table_files(qtbot, document):
    """树形打开、查看源码和会话捕获对三种文件走相同页面入口。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._activate_project_document(document)
    try:
        for file_kind in ("code", "globals", "types"):
            code_file = document.code_file_for_kind(file_kind)
            window.open_code_file(code_file.id, show_all=True)
            page = window.current_table_code_page()
            assert page.file_kind == file_kind
            count = window.code_tabs.count()
            window._on_project_node_action("open_source", "code_file", code_file.id)
            assert window.current_table_code_page() is page
            assert window.code_tabs.count() == count
            assert page.mode == "e_source"
            assert not window.paste_action.isEnabled()
        window._capture_workspace_session()
        entries = document.program.metadata["workspace_session"]["tabs"]
        assert {item["id"] for item in entries if item["kind"] == "code_file"} == {
            item.id for item in document.program.code_files if item.file_kind in {"code", "globals", "types"}
        }
    finally:
        window._close_all_tabs_without_prompt()
        document.dirty = False


@pytest.mark.parametrize(
    ("file_kind", "section", "target_section"),
    [
        ("code", "parameters", "parameters"),
        ("code", "variables", "variables"),
        ("code", "declaration", "parameters"),
        ("globals", "global_variables", "global_variables"),
        ("types", "members", "members"),
        ("types", "type_definitions", "members"),
    ],
)
def test_enter_focuses_new_name_after_main_window_refresh(
    qtbot, document, file_kind, section, target_section,
):
    """回车后经过主窗口刷新和延迟销毁，键盘焦点仍在新行名称编辑框。"""
    from ui.main_window import MainWindow

    document.program.assemblies[0].subroutines[0].parameters = [Parameter(name="原参数")]
    window = MainWindow()
    qtbot.addWidget(window)
    window._activate_project_document(document)
    window.show()
    window.activateWindow()
    window.open_code_file(document.code_file_for_kind(file_kind).id)
    page = window.current_table_code_page()
    qtbot.wait(20)
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    try:
        candidates = page.tables if file_kind != "code" else page.findChildren(StructureTableView)
        table = next(item for item in candidates if item.model().section == section)
        assert table.edit_from_end(table.model().index(0, 0))
        editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
        assert QApplication.focusWidget() is editor
        # 先修改当前名称，覆盖提交单元格和新增行同时触发刷新的路径。
        editor.setText("已修改名称")
        QTest.keyClick(editor, Qt.Key.Key_Return)
        qtbot.wait(30)

        table = page.active_table()
        assert table is not None
        assert table.model().section == target_section
        assert table.currentIndex().column() == 0
        editor = table.cell_delegate.active_editor
        assert editor is not None
        line_editor = table.cell_delegate._line_editor(editor)
        assert QApplication.focusWidget() is line_editor
        assert line_editor.isVisible()
        assert line_editor.text() == ""
        assert not table.selected_rows()
        QTest.keyClicks(QApplication.focusWidget(), "next")
        assert line_editor.text() == "next"
        assert table.submit()
        assert "next" in document.read_code_file_source(page.code_file_id)
        qtbot.wait(30)
        table = page.active_table()
        assert table.edit_from_end(table.currentIndex())
        QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Return)
        qtbot.wait(30)
        table = page.active_table()
        line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
        assert QApplication.focusWidget() is line_editor
        assert line_editor.text() == ""
    finally:
        window._close_all_tabs_without_prompt()
        document.dirty = False


@pytest.mark.parametrize("file_kind", ["globals", "types"])
def test_first_declaration_enter_restores_name_focus_after_layout_replacement(qtbot, file_kind):
    """空项目首次创建声明会更换表格命令对象，焦点须迁移到新表格。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    document = ProjectDocument(create_project("blank", "首次声明焦点"))
    window._activate_project_document(document)
    window.show()
    window.open_code_file(document.code_file_for_kind(file_kind).id)
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    page = window.current_table_code_page()
    try:
        table = page.tables[0]
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Return)
        qtbot.wait(30)
        table = page.active_table()
        assert table in page.tables
        assert table.currentIndex().row() == 0
        assert table.currentIndex().column() == 0
        editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
        assert QApplication.focusWidget() is editor
        assert editor.isVisible()
        QTest.keyClicks(QApplication.focusWidget(), "first")
        assert editor.text() == "first"
        assert table.submit()
        assert "first" in document.read_code_file_source(page.code_file_id)
    finally:
        window._close_all_tabs_without_prompt()
        document.dirty = False


@pytest.mark.parametrize("file_kind", ["code", "globals", "types"])
def test_enter_from_type_dropdown_focuses_next_name(qtbot, document, file_kind):
    """类型下拉内部文本框按回车后，也应把键盘焦点交给下一行名称。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window._activate_project_document(document)
    window.show()
    window.open_code_file(document.code_file_for_kind(file_kind).id)
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow)
    page = window.current_table_code_page()
    try:
        candidates = page.tables if file_kind != "code" else page.findChildren(StructureTableView)
        section = {"code": "variables", "globals": "global_variables", "types": "members"}[file_kind]
        table = next(item for item in candidates if item.model().section == section)
        assert table.edit_from_end(table.model().index(0, 1))
        line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
        line_editor.setText("文本型")
        QTest.keyClick(line_editor, Qt.Key.Key_Return)
        qtbot.wait(30)
        table = page.active_table()
        assert table.currentIndex().row() == 1
        assert table.currentIndex().column() == 0
        line_editor = table.cell_delegate._line_editor(table.cell_delegate.active_editor)
        assert QApplication.focusWidget() is line_editor
        assert line_editor.text() == ""
        assert line_editor.cursorPosition() == 0
    finally:
        window._close_all_tabs_without_prompt()
        document.dirty = False
