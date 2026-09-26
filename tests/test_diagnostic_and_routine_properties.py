"""底部诊断导航和右侧函数参数编辑的定向回归。"""

import re

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication

from debug.source_map import SourceMap, SourceMapEntry
from model.ast import ModuleReference, Statement
from state.document import ProjectDocument
from ui.diagnostic_links import diagnostic_link
from ui.inline_parameters import call_expression_at
from ui.main_window import MainWindow
from ui.panels import OutputPanel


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
    assert hit == [("src/main.su", 12)]
    assert diagnostic_link("文件：C:/work/run.log", 0) is None
    assert diagnostic_link("文件：C:/work/run.log", 7).path == "C:/work/run.log"
    assert diagnostic_link("源文件 main.su 第 18 行：名称不存在", 0, entire_line=True).line == 18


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
    panel.errors.itemDoubleClicked.emit(panel.errors.item(0, 0))
    assert hit == [("src/main.su", 9)]
    panel.errors.set_filter("error", False)
    assert panel.errors.rowCount() == 0


def test_error_filters_use_checkable_buttons(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    for button in panel.error_filter_buttons.values():
        assert button.isCheckable()
        assert button.isChecked()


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
        assert editor._editors[0].text() == '"原消息"'
        assert "函数信息" in editor.info_heading.text()
        editor._editors[0].setText('"新消息"')
        editor._editors[0].textEdited.emit('"新消息"')
        qapp.processEvents()
        assert "新消息" in body.toPlainText()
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
