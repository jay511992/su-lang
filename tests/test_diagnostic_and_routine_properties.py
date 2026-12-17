"""底部诊断导航和右侧函数参数编辑的定向回归。"""

import re

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QWidget

from debug.source_map import SourceMap, SourceMapEntry
from model.ast import DataType, ModuleReference, Parameter, Statement, Subroutine
from state.document import ProjectDocument
from ui.call_property_editor import _display_type_name, _ParameterRow
from ui.diagnostic_links import diagnostic_link
from ui.inline_parameters import ParameterField, call_expression_at
from ui.main_window import MainWindow
from ui.panels import NODE_ROLE, OutputPanel


def test_diagnostic_rows_default_to_20_pixels(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.errors.appendPlainText("[错误] main.su:1: 失败")
    assert panel.errors.rowHeight(0) == 20
    assert panel.errors.horizontalHeader().height() == 20
    for table in (panel.call_stack, panel.variables, panel.breakpoints):
        panel.tabs.setCurrentWidget(table)
        assert table.horizontalHeader().height() == panel.errors.horizontalHeader().height()
        assert table.horizontalHeader().styleSheet() == panel.errors.horizontalHeader().styleSheet()


def test_output_timestamps_stream_fragments_and_location_click(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.resize(700, 280)
    panel.show()
    output = panel.output
    output.clear()
    output.appendPlainText("[开始] 编译")
    output.append_stream("程序")
    output.append_stream("输出\n第二行\n")
    lines = output.toPlainText().splitlines()
    assert len(lines) == 3
    assert all(re.match(r"^\[\d{2}:\d{2}:\d{2}\]", line) for line in lines)
    assert "程序输出" in lines[1]
    assert "第二行" in lines[2]

    errors = panel.errors
    errors.appendPlainText("编译错误 src/main.su:12:4: 未找到名称")
    errors.setFocus()
    QApplication.processEvents()
    hit = []
    errors.location_activated.connect(lambda path, line: hit.append((path, line)))
    point = errors.cursorRect(QTextCursor(errors.document().firstBlock())).center()
    qtbot.mouseClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert hit == []
    qtbot.mouseDClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert hit == [("src/main.su", 12)]
    assert diagnostic_link("文件：C:/work/run.log", 0) is None
    assert diagnostic_link("文件：C:/work/run.log", 7).path == "C:/work/run.log"
    assert diagnostic_link("源文件 main.su 第 18 行：名称不存在", 0, entire_line=True).line == 18
    assert diagnostic_link("src/main.su:12:4: error", 0, entire_line=True).column == 4


@pytest.mark.parametrize("action", ["build_cpp_project", "run_project"])
def test_build_or_debug_start_clears_previous_output_and_error_records(qtbot, monkeypatch, action):
    """新一轮编译或调试开始时，输出、终端和错误列表不沿用上次任务。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    monkeypatch.setattr(window, "sync_all_pages", lambda **kwargs: None)
    issue = type("Issue", (), {"level": "error", "message": "本次预检错误"})()
    monkeypatch.setattr(window.document, "validate", lambda: [issue])
    monkeypatch.setattr(window, "_format_validation_issue", lambda _issue: "new.su:7:1: 本次预检错误")
    window.output.appendPlainText("上一次编译日志")
    window.output_panel.terminal.appendPlainText("上一次终端日志")
    window.output_panel.errors.appendPlainText("[错误] old.su:3:1: 旧错误")
    window.output_panel.call_stack.setRowCount(1)
    window.output_panel.variables.setRowCount(1)

    getattr(window, action)()

    assert "上一次编译日志" not in window.output.toPlainText()
    assert "上一次终端日志" not in window.output_panel.terminal.toPlainText()
    assert window.output_panel.errors.rowCount() == 1
    assert "本次预检错误" in window.output_panel.errors.item(0, 2).text()
    assert window.output_panel.call_stack.rowCount() == 0
    assert window.output_panel.variables.rowCount() == 0


def test_error_list_uses_number_line_message_columns_and_double_click(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.errors.appendPlainText("[错误] src/main.su:9:2: 名称不存在")
    panel.errors.appendPlainText("[错误] src/main.su:12: 参数缺失")
    assert [panel.errors.horizontalHeaderItem(i).text() for i in range(4)] == ["序号", "错误行", "说明", "文件"]
    assert [panel.errors.item(0, i).text() for i in range(3)] == ["1", "9", "[错误] 名称不存在"]
    assert panel.errors.item(0, 3).text() == "src/main.su"
    assert panel.errors.counts() == {"error": 2, "warning": 0, "message": 0}
    assert panel.errors.item(0, 0).icon().isNull() is False
    hit = []
    panel.errors.location_activated.connect(lambda path, line: hit.append((path, line)))
    precise_hit = []
    panel.errors.location_position_activated.connect(
        lambda path, line, column: precise_hit.append((path, line, column))
    )
    panel.errors.itemDoubleClicked.emit(panel.errors.item(0, 0))
    assert hit == [("src/main.su", 9)]
    assert precise_hit == [("src/main.su", 9, 2)]
    panel.errors.set_filter("error", False)
    assert panel.errors.rowCount() == 0


def test_error_list_refreshes_locations_after_source_map_is_ready(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.errors.appendPlainText("C:/build/generated/main.cpp:12:4: error: 名称不存在")
    assert panel.errors.item(0, 1).text() == "12"
    assert panel.errors.item(0, 3).text() == "C:/build/generated/main.cpp"

    panel.errors.set_location_resolver(lambda path, line: ("main.su", 7) if path.endswith("main.cpp") else None)
    assert panel.errors.item(0, 1).text() == "7"
    assert panel.errors.item(0, 3).text() == "main.su"


def test_validation_issue_is_formatted_with_statement_source_location(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    document = ProjectDocument.create_default()
    window.document = document
    code_file = document.program.code_files[0]
    subroutine = document.program.assemblies[0].subroutines[0]
    if not subroutine.statements:
        subroutine.statements.append(Statement(text="输出调试文本 (1)"))
    statement = subroutine.statements[0]
    issue = type("Issue", (), {"message": "调用后存在多余内容：22", "node_id": statement.id})()
    formatted = window._format_validation_issue(issue)
    assert formatted.startswith(f"{code_file.relative_path}:")
    assert "调用后存在多余内容：22" in formatted
    window.close()


def test_validation_issue_uses_one_table_row_per_statement(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    document = ProjectDocument.create_default()
    window.document = document
    code_file = document.program.code_files[0]
    subroutine = document.program.assemblies[0].subroutines[0]
    subroutine.statements = [
        Statement(text='输出调试文本("前缀", "内容")'),
        Statement(text='输出调试文本("标题", 1, "结束") 22'),
    ]
    class Body:
        def display_line_number(self, line):
            return 8 + line
    class Block:
        body = Body()
    class Structured:
        def __init__(self):
            self.blocks = {subroutine.id: Block()}
    class Page(QWidget):
        def __init__(self):
            super().__init__()
            self.structured = Structured()
    window.code_tabs.addTab(Page(), "test")
    issue = type("Issue", (), {"message": "调用后存在多余内容：22", "node_id": subroutine.statements[1].id})()
    assert window._format_validation_issue(issue) == f"{code_file.relative_path}:9: 调用后存在多余内容：22"
    window.close()


def test_multiline_execution_error_marks_each_error_row(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    text = "[错误] 程序启动.su:9: 调用后存在多余内容：22\n[错误] 程序启动.su:22: 参数不能为空"
    panel.errors.appendPlainText(text)
    assert panel.errors.counts()["error"] == 2
    assert panel.errors.item(1, 0).icon().isNull() is False


def test_error_filters_use_checkable_buttons(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    for button in panel.error_filter_buttons.values():
        assert button.isCheckable()
        assert button.isChecked()
        assert not button.icon().isNull()


@pytest.mark.parametrize("target_state", ["current", "background", "closed", "source", "collapsed"])
def test_error_double_click_selects_only_target_tree_node(qtbot, monkeypatch, target_state):
    """跨文件、源码回退及重复定位只同步最终节点，项目树不来回滚动。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    other_file_id = document.create_code_file("另一个文件")
    routines = [Subroutine(name=f"函数{index:02d}", statements=[Statement(text="调试输出 (1)")])
                for index in range(32)]
    document.program.assemblies[0].subroutines = routines
    window.document = document
    window.refresh_project_tree()
    code_file = document.program.code_files[0]
    window.open_code_file(code_file.id, show_all=True)
    page = window.current_page()
    body = page.structured.blocks[routines[-1].id].body
    line = body.display_line_number(0)
    if target_state == "source":
        assert page.set_mode("e_source")
    elif target_state in {"background", "closed"}:
        window.open_code_file(other_file_id)
        if target_state == "closed":
            # 未创建目标函数块时沿用源码行诊断和源码回退，不强制展开整份文件。
            line = document.get_statement_line_ranges(code_file.id)[routines[-1].statements[0].id][0]
            window.code_tabs.removeTab(window.code_tabs.indexOf(page))
            page.shutdown()
            page.deleteLater()
    window.project_tree.expandAll()
    window.resize(1100, 700)
    window.show()
    errors = window.output_panel.errors
    errors.appendPlainText(f"[错误] {code_file.relative_path}:{line}:2: 参数错误")
    window.show_output_tab("错误列表")
    QApplication.processEvents()
    tree = window.project_tree
    if target_state == "collapsed":
        window.project_panel._nodes[("code_file", code_file.id)].setExpanded(False)
        QApplication.processEvents()
    expanded = window.project_panel._expanded_state()
    scroll_targets = []
    scroll_values = []
    activations = []
    scroll_to_item = tree.scrollToItem

    def track_scroll(item, *args):
        scroll_targets.append(item.data(0, NODE_ROLE))
        scroll_to_item(item, *args)

    monkeypatch.setattr(tree, "scrollToItem", track_scroll)
    tree.verticalScrollBar().valueChanged.connect(scroll_values.append)
    errors.location_position_activated.connect(lambda *location: activations.append(location))
    for attempt in range(3):
        scroll_targets.clear()
        scroll_values.clear()
        activations.clear()
        point = errors.visualItemRect(errors.item(0, 2)).center()
        qtbot.mouseClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
        assert activations == []
        assert scroll_targets == []
        with qtbot.waitSignal(errors.itemDoubleClicked):
            qtbot.mouseDClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QApplication.processEvents()

        assert activations == [(code_file.relative_path, line, 2)]
        # 项目树按易语言风格只展示程序集，代码文件作为程序集节点的定位别名。
        expected_node = (("assembly", code_file.assembly_ids[0]) if target_state == "closed"
                         else ("subroutine", routines[-1].id))
        assert scroll_targets == ([] if target_state == "collapsed" else [expected_node])
        assert tree.currentItem().data(0, NODE_ROLE) == expected_node
        assert window.project_panel._expanded_state() == expanded
        if target_state == "closed" and attempt == 0:
            page = window.current_page()
        else:
            assert window.current_page() is page
        if attempt:
            assert scroll_values == []
        target_editor = page.source_editor if target_state == "closed" else body
        assert page.mode == ("e_source" if target_state == "closed" else "table")
        assert target_editor.textCursor().blockNumber() == (line - 1 if target_state == "closed" else 0)
        assert target_editor.textCursor().positionInBlock() == 1
        assert target_editor.hasFocus()
        assert tree.hasAutoScroll()

    if target_state == "collapsed":
        # 显式定位仍展开目录；只限制诊断导航的隐式展开。
        window.project_panel.select_node("subroutine", routines[-1].id, reveal=True)
        assert window.project_panel._nodes[("code_file", code_file.id)].isExpanded()
        assert tree.viewport().rect().intersects(tree.visualItemRect(tree.currentItem()))


@pytest.mark.parametrize("mode", ["table", "e_source"])
@pytest.mark.parametrize("folded", [False, True])
def test_error_double_click_focuses_exact_body_block_after_hidden_flow_rows(qtbot, mode, folded):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text=text) for text in (
        '.如果 (真)',
        '    输出调试文本 ("分支一")',
        '.否则 ()',
        '    输出调试文本 ("分支二")',
        '.如果结束 ()',
        '',
        '.如果 (真)',
        '    倒找字节集 (, )',
        '    输出调试文本 ("下一行")',
        '.如果结束 ()',
    )]
    code_file = document.program.code_files[0]
    window.open_code_file(code_file.id, show_all=True)
    window.show()
    QApplication.processEvents()
    page = window.current_page()
    body = page.structured.blocks[routine.id].body
    target = body.document().find("倒找字节集").block()
    target_number = target.blockNumber()
    displayed_line = body.display_line_number(target_number)
    if folded:
        assert body.toggle_flow_fold(target_number - 1)
        assert not target.isVisible()
    assert page.set_mode(mode)
    window.output_panel.errors.appendPlainText(f"[错误] {code_file.relative_path}:{displayed_line}:3: 参数不能为空")
    window.output_panel.errors.itemDoubleClicked.emit(window.output_panel.errors.item(0, 0))
    QApplication.processEvents()

    assert page.mode == "table"
    assert body.textCursor().blockNumber() == target_number
    assert body.display_line_number(body.textCursor().blockNumber()) == displayed_line
    assert body.textCursor().positionInBlock() == 2
    assert body.textCursor().block().isVisible()
    assert body.hasFocus()


def test_error_double_click_skips_hidden_tail_sharing_the_target_number(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text=text) for text in (
        '.如果 (真)', '    输出调试文本 ("分支")', '.如果结束 ()',
        '倒找字节集 (, )', '输出调试文本 ("下一行")',
    )]
    code_file = document.program.code_files[0]
    window.open_code_file(code_file.id, show_all=True)
    window.show()
    QApplication.processEvents()
    body = window.current_page().structured.blocks[routine.id].body
    target = body.document().find("倒找字节集").block()
    line = body.display_line_number(target.blockNumber())
    assert not target.previous().isVisible()
    assert body.display_line_number(target.previous().blockNumber()) == line
    window.output_panel.errors.appendPlainText(f"[错误] {code_file.relative_path}:{line}: 参数不能为空")
    window.output_panel.errors.itemDoubleClicked.emit(window.output_panel.errors.item(0, 0))
    QApplication.processEvents()

    assert body.textCursor().blockNumber() == target.blockNumber()
    assert body.textCursor().block().isVisible()


@pytest.mark.parametrize("action, summary", [
    ("run_project", "调试前检查失败"),
    ("check_project", "文档检查未通过"),
    ("build_cpp_project", "C++ 构建失败"),
    ("export_cpp_project", "导出前检查失败"),
])
def test_preflight_summary_stays_in_output_without_extra_error_row(qtbot, monkeypatch, action, summary):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument.create_default()
    monkeypatch.setattr(window, "sync_all_pages", lambda **kwargs: None)
    monkeypatch.setattr(window, "_format_validation_issue", lambda issue: f"程序启动.su:22: {issue.message}")
    issues = [type("Issue", (), {"level": "error", "message": message})() for message in (
        "第 1 个参数不能为空", "第 2 个参数不能为空",
    )]
    monkeypatch.setattr(window.document, "validate", lambda: issues)

    getattr(window, action)()

    assert window.output_panel.errors.rowCount() == 2
    assert window.output_panel.errors.counts()["error"] == 2
    assert [window.output_panel.errors.item(row, 1).text() for row in range(2)] == ["22", "22"]
    assert summary in window.output.toPlainText()
    assert summary not in window.output_panel.errors.document().toPlainText()


def test_execution_error_without_source_location_remains_in_error_list(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window._report_execution_error("找不到 C++ 编译器")
    assert window.output_panel.errors.rowCount() == 1
    assert "找不到 C++ 编译器" in window.output_panel.errors.item(0, 2).text()


@pytest.mark.parametrize("action", ["check_project", "build_cpp_project", "run_project", "export_cpp_project"])
def test_source_syntax_preflight_stops_execution_and_locates_suffix(qtbot, monkeypatch, action):
    """使用真实项目预检，确认多余顿号不会进入构建并能跳到原文字符。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    document.program.module_references.append(window.module_registry.get("sulang-core-support").to_reference())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text='输出调试文本 ("大撒大撒", 取主机名 ())、、')]
    monkeypatch.setattr(window, "_start_build_worker", lambda *args: pytest.fail("语法错误不应启动编译"))
    monkeypatch.setattr(window, "_ensure_managed_tool_directory",
                        lambda *args, **kwargs: pytest.fail("语法错误不应进入工具链检查"))
    monkeypatch.setattr("ui.build_mixin.QFileDialog.getExistingDirectory",
                        lambda *args: pytest.fail("语法错误不应进入导出"))
    window._refresh_project_syntax_registry()
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    QApplication.processEvents()

    getattr(window, action)()
    QApplication.processEvents()

    errors = window.output_panel.errors
    assert errors.rowCount() == 1
    assert "多余内容：、、" in errors.item(0, 2).text()
    assert window._build_worker is None
    errors.itemDoubleClicked.emit(errors.item(0, 2))
    QApplication.processEvents()
    body = window.current_page().structured.blocks[routine.id].body
    assert body.textCursor().positionInBlock() == body.textCursor().block().text().index("、")
    assert window.current_page().mode == "table"


def test_debug_preflight_and_mouse_double_click_return_to_displayed_line_22(qtbot, monkeypatch):
    """用真实预检和鼠标双击验证第 22 行及合并后的空参数诊断。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    document.program.module_references.append(
        window.module_registry.get("sulang-core-support").to_reference()
    )
    # 本用例必须在预检阶段结束，任何构建启动都说明走错了被验证的分支。
    monkeypatch.setattr(window, "_start_build_worker", lambda *args: pytest.fail("预检错误不应启动编译"))
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text=text) for text in (
        '.如果 (真)', '    输出调试文本 ("分支")', '.如果结束 ()',
        *([""] * 17), '倒找字节集 (, )', '', '', '', '', '',
    )]
    window._refresh_project_syntax_registry()
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    QApplication.processEvents()
    window.run_project()
    QApplication.processEvents()
    errors = window.output_panel.errors
    assert errors.rowCount() == 1
    assert errors.item(0, 1).text() == "22"
    assert "第 1 个参数" in errors.item(0, 2).text()
    assert "第 2 个参数" in errors.item(0, 2).text()
    assert "调试前检查失败" not in errors.document().toPlainText()
    assert window._build_worker is None

    point = errors.visualItemRect(errors.item(0, 2)).center()
    qtbot.mouseClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
    with qtbot.waitSignal(errors.itemDoubleClicked):
        qtbot.mouseDClick(errors.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QApplication.processEvents()
    page = window.current_page()
    body = page.structured.blocks[routine.id].body
    cursor = body.textCursor()
    assert page.mode == "table"
    assert "倒找字节集" in cursor.block().text()
    assert body.display_line_number(cursor.blockNumber()) == 22
    assert cursor.positionInBlock() == cursor.block().text().index(",")
    assert body.hasFocus()
    cursor_point = body.viewport().mapTo(page.structured.viewport(), body.cursorRect().center())
    assert page.structured.viewport().rect().contains(cursor_point)


@pytest.mark.parametrize("text, tokens, strict", [
    ('    倒找字节集 (, )', [","], False),
    ('    输出调试文本 ("内容") 22', ["22"], False),
    ('    检查参数 ("😀,内容", "123")', ['"123"'], True),
    ('    检查参数 (取文本 (123), "456")', ['"456"'], True),
    ('    输出调试文本 ("😀大撒大撒", 取主机名 ())、、', ["、"], False),
])
def test_real_validation_columns_survive_table_projection(qtbot, text, tokens, strict):
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    document.program.module_references.append(window.module_registry.get("sulang-core-support").to_reference())
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text='.如果 (真)'), Statement(text=text), Statement(text='.如果结束 ()')]
    if strict:
        # 输出调试文本 已放宽为通用型，多参数类型诊断改由严格的“检查参数”
        # 子程序承载，保持表情文本与嵌套调用下的列投影覆盖。
        document.program.assemblies[0].subroutines.append(Subroutine(
            name="检查参数",
            parameters=[Parameter(name="参数1", type=DataType("文本型")),
                        Parameter(name="参数2", type=DataType("整数型"))],
        ))
    window._refresh_project_syntax_registry()
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    QApplication.processEvents()
    window.run_project()
    QApplication.processEvents()
    errors = window.output_panel.errors
    assert errors.rowCount() == len(tokens)
    body = window.current_page().structured.blocks[routine.id].body
    for row, token in enumerate(tokens):
        errors.itemDoubleClicked.emit(errors.item(row, 0))
        QApplication.processEvents()
        cursor = body.textCursor()
        visible = cursor.block().text()
        expected = visible.index(token)
        assert cursor.positionInBlock() == len(visible[:expected].encode("utf-16-le")) // 2
        assert body.hasFocus()


@pytest.mark.parametrize("column", [5, 999])
def test_source_fallback_column_handles_unicode_and_stops_at_line_end(qtbot, monkeypatch, column):
    window = MainWindow()
    qtbot.addWidget(window)
    window.document = ProjectDocument.create_default()
    code_file = window.document.program.code_files[0]
    window.open_code_file(code_file.id, show_all=True)
    page = window.current_page()
    source = '中文😀e\u0301尾\n第二行'
    monkeypatch.setattr(page, "_serialize_for_mode", lambda mode: source)
    window._open_diagnostic_location(code_file.relative_path, 1, column)
    cursor = page.source_editor.textCursor()
    assert page.mode == "e_source"
    assert cursor.blockNumber() == 0
    assert cursor.positionInBlock() == len(source.splitlines()[0][:column - 1].encode("utf-16-le")) // 2


def test_source_map_resolves_path_variants_and_nearby_generated_lines():
    source_map = SourceMap([SourceMapEntry("build/su_demo.cpp", 18, "main", 7)])
    assert source_map.by_generated("C:\\work\\build\\su_demo.cpp", 18) is not None
    entry = source_map.by_generated("su_demo.cpp", 19)
    assert entry is not None
    assert (entry.source_file_id, entry.source_line) == ("main", 7)


def test_call_parser_ignores_quoted_text_and_targets_nested_name():
    """字符串内伪调用不显示属性；嵌套调用点击名称定位内层。"""
    line = '信息框 ("伪调用 (1)", 取文本 (2))'
    assert call_expression_at(line, line.index("伪调用")) is not None
    assert call_expression_at(line, line.index("取文本") + 1).name == "取文本"
    assert call_expression_at('"信息框 (1)"', 2) is None


@pytest.mark.parametrize(("source", "display"), [
    ("文本型（std::string）", "文本型"),
    ("通用型（all）", "通用型"),
    ("整数型(int)", "整数型"),
    ("自定义类型", "自定义类型"),
])
def test_call_parameter_type_hides_english_aliases(qtbot, source, display):
    """调用参数栏只显示中文类型名，底层字段仍保留原始类型描述。"""
    assert _display_type_name(source) == display
    row = _ParameterRow(0)
    qtbot.addWidget(row)
    field = ParameterField("参数", source, "说明")
    row.set_field(field)
    assert row.field == field
    assert row.type_label.text() == display
    assert source not in row.type_label.text() or source == display


def test_clicked_call_edits_arguments_and_preserves_function_declaration(qapp, qtbot):
    window = MainWindow()
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    document.program.module_references.append(ModuleReference(
        name="核心支持库", module_id="sulang-core-support", enabled=True,
    ))
    routine = document.program.assemblies[0].subroutines[0]
    routine.statements = [Statement(text='信息框 ("原消息", 0, "标题")')]
    window.document = document
    window._refresh_project_syntax_registry()
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    qapp.processEvents()
    try:
        page = window.current_page()
        body = page.structured.blocks[routine.id].body
        cursor = body.textCursor()
        cursor.setPosition(body.document().firstBlock().position() + 2)
        body.setTextCursor(cursor)
        body.setFocus()
        qtbot.mouseClick(
            body.viewport(), Qt.MouseButton.LeftButton,
            pos=body.cursorRect(cursor).center(),
        )
        qapp.processEvents()
        editor = window.property_panel.call_editor
        assert window.property_panel.content.currentWidget() is editor
        assert editor._editors[0].text() == "原消息"
        assert "函数信息" in editor.info_heading.text()
        editor._editors[0].setText("新消息")
        editor._editors[0].textEdited.emit("新消息")
        qapp.processEvents()
        assert call_expression_at(body.toPlainText(), 1).arguments == ('"新消息"', "0", '"标题"')
        argument = editor._editors[0]
        argument.setFocus()
        qapp.processEvents()
        argument.selectAll()
        argument.insert('"新😀文本"')
        argument.editingFinished.emit()
        qapp.processEvents()
        assert argument.text() == "新😀文本"
        assert "重新" not in window.statusBar().currentMessage(), (
            window.statusBar().currentMessage(), editor.target.expression, body.toPlainText()
        )
        assert call_expression_at(body.toPlainText(), 1).arguments == ('"新😀文本"', "0", '"标题"')
        argument.insert("继续")
        qapp.processEvents()
        assert argument.text() == "新😀文本继续"
        assert call_expression_at(body.toPlainText(), 1).arguments == ('"新😀文本继续"', "0", '"标题"')
        assert argument.hasFocus()
        page.sync()
        assert '"新😀文本继续"' in document.get_subroutine(routine.id).statements[0].text
        assert window.output_panel.errors.rowCount() == 0
        assert document.get_subroutine(routine.id).name == routine.name
        assert not document.get_subroutine(routine.id).parameters
        window._open_diagnostic_location(document.program.code_files[0].relative_path, 2)
        page = window.current_table_code_page()
        assert page.mode == "e_source"
        assert page.source_editor.textCursor().blockNumber() == 1
    finally:
        for index in range(window.code_tabs.count()):
            page = window.code_tabs.widget(index)
            if hasattr(page, "shutdown"):
                page.shutdown()
        window.hide()
        window.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)

def test_build_call_issue_shows_file_column_and_double_click_opens(qtbot):
    """构建器只给消息时，界面要补齐文件列并支持双击定位。"""
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    document = window.document = ProjectDocument.create_default()
    code_file = document.program.code_files[0]
    subroutine = document.program.assemblies[0].subroutines[0]
    if not subroutine.statements:
        subroutine.statements.append(Statement(text="输出调试文本 (1)"))
    statement = subroutine.statements[0]
    issue = type("Issue", (), {
        "message": "左括号未闭合：(",
        "statement_id": statement.id,
        "column": 1,
    })()
    class Result:
        success = False
        cancelled = False
        output = "函数调用检查失败：\n左括号未闭合：("
        generated_project = None
        output_path = None
        diagnostics = (issue,)
    window._finish_build(Result(), "build")
    errors = window.output_panel.errors
    assert errors.rowCount() == 1
    assert errors.item(0, 3).text() == code_file.relative_path
    errors.itemDoubleClicked.emit(errors.item(0, 0))
    page = window.current_page()
    assert page is not None and page.code_file_id == code_file.id
