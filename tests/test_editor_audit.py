"""编辑器审查发现的跨控件状态、显示开销和入口回归。"""

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from compiler.mfc_generator import MfcProjectGenerator
from model.ast import Parameter, Statement, Subroutine, Variable
from model.project_templates import create_project
from ui.code_editor import CodeEditor
from ui.completion import SmartCompleter, configure_line_edit_completion


def _entries(name):
    return [(name, name, "函数", name + "的说明", (name,))]


def test_completion_refresh_preserves_other_editors_details(qtbot):
    """更新一个编辑器不能清空其他编辑器共享的详情及缓存索引。"""
    editors = [QLineEdit() for _ in range(3)]
    completers = [SmartCompleter(editor) for editor in editors]
    for editor in editors:
        qtbot.addWidget(editor)
    first, second, third = completers
    first.set_completion_entries(_entries("审查旧函数"))
    second.set_completion_entries(_entries("审查旧函数"))
    original = second.detail_html_for_name("审查旧函数")
    first.set_completion_entries(_entries("审查新函数"))
    third.set_completion_entries(_entries("审查旧函数"))
    for completer in (second, third):
        assert completer.detail_for_name("审查旧函数") == "审查旧函数的说明"
        assert completer.detail_html_for_name("审查旧函数") == original
        assert completer.detail_for_name("审查新函数") == ""


def test_line_edit_completion_space_preserves_text_and_undo(qtbot):
    """候选列表中的空格对声明文本框使用正确接口，且不接受候选。"""
    editor = QLineEdit("审查")
    qtbot.addWidget(editor)
    editor.show()
    completer = SmartCompleter(editor)
    completer.setWidget(editor)
    completer.set_completion_entries(_entries("审查函数"))
    completer.setCompletionPrefix("审查")
    completer.complete()
    QTest.keyClick(completer.popup(), Qt.Key.Key_Space)
    assert editor.text() == "审查 "
    assert not completer.popup().isVisible()
    editor.undo()
    assert editor.text() == "审查"


def test_line_edit_typing_keeps_candidates_visible(qtbot):
    """真实输入后的光标通知不能关闭本次输入触发的候选。"""
    editor = QLineEdit()
    qtbot.addWidget(editor)
    editor.show()
    editor.setFocus()
    qtbot.waitUntil(editor.hasFocus)
    completer = configure_line_edit_completion(editor)
    QTest.keyClicks(editor, "rg")
    qtbot.waitUntil(completer.popup().isVisible)
    assert completer.proxy_model.rowCount() > 0
    QTest.keyClick(editor, Qt.Key.Key_Left)
    assert not completer.popup().isVisible()

    editor.setText("整数")
    editor.setCursorPosition(2)
    completer.setCompletionPrefix("整数型")
    completer.complete()
    completer.accept_current_completion()
    qtbot.wait(1)
    assert editor.text() == "整数型"
    assert not completer.popup().isVisible()


def test_line_edit_completion_replaces_suffix_positions_cursor_and_undoes(qtbot):
    """单词中间补全替换整个标识符，光标进入参数位置，撤销恢复原文。"""
    editor = QLineEdit("调用旧名")
    qtbot.addWidget(editor)
    completer = configure_line_edit_completion(editor)
    completer.set_completion_entries([
        ("调用", "调用", "函数", "", ("调用",), True, "", "调用 (, )", -4),
    ])
    editor.setCursorPosition(2)
    completer.setCompletionPrefix("调用")
    completer.accept_current_completion()
    assert editor.text() == "调用 (, )"
    assert editor.cursorPosition() == 3
    editor.undo()
    assert editor.text() == "调用旧名"


def test_completion_popup_width_does_not_measure_every_candidate(qtbot, monkeypatch):
    """宽度查询的开销不随候选数量增长，长名称由省略号和详情承载。"""
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = SmartCompleter(editor)
    completer.setWidget(editor)
    completer.set_completion_entries([
        (f"函数{index}", f"函数{index}", "函数", "", (f"test{index}",))
        for index in range(3000)
    ])
    completer.setCompletionPrefix("t")
    calls = []
    delegate = completer.popup().itemDelegate()
    original = delegate.sizeHint
    monkeypatch.setattr(delegate, "sizeHint", lambda *args: (calls.append(1), original(*args))[1])
    assert completer.popup().sizeHintForColumn(0) >= 420
    assert len(calls) <= 1


def test_tail_gutter_only_visits_clipped_lines(qtbot, monkeypatch):
    """完整高度正文的尾部重绘只访问可见区域附近的文本块。"""
    editor = CodeEditor(show_flow_guides=True)
    qtbot.addWidget(editor)
    editor.setPlainText("\n".join("处理数据(1)" for _ in range(5000)))
    editor.resize(1000, 150000)
    editor.show()
    qtbot.waitUntil(editor.isVisible)
    target = editor.document().findBlockByNumber(4500)
    top = round(editor.blockBoundingGeometry(target).translated(editor.contentOffset()).top())
    calls = []
    original = editor.blockBoundingRect
    monkeypatch.setattr(editor, "blockBoundingRect", lambda block: (calls.append(block.blockNumber()), original(block))[1])
    image = QPixmap(100, 700)
    painter = QPainter(image)
    try:
        editor.paint_line_numbers_at(painter, QRect(0, top, 100, 700), 100)
    finally:
        painter.end()
    assert len(calls) < 100
    assert 4500 in calls
    assert editor.block_number_at_y(top + 2) == 4500
    assert editor.cursorForPosition(QPoint(0, top + 2)).blockNumber() == 4500
    editor.stop_deferred_updates()


@pytest.mark.parametrize("paint", ["gutter", "flow"])
def test_partial_paint_matches_full_paint_at_nested_flow_tail(qtbot, paint):
    """外层裁剪绘制与全文绘制像素一致，保留隐藏分支及尾部箭头。"""
    from ui.table_code_editor import TableCodeEditor

    editor = TableCodeEditor(embedded=True)
    qtbot.addWidget(editor)
    editor.setPlainText("\n".join([
        *["处理数据(1)" for _ in range(120)],
        ".如果 (1)", "    .如果 (1)", "        处理数据(2)",
        "    .否则 ()", "        处理数据(3)", "    .如果结束 ()",
        ".否则 ()", "    处理数据(4)", ".如果结束 ()", "处理数据(5)",
    ]))
    editor.resize(800, editor.height())
    editor.show()
    qtbot.waitUntil(editor.isVisible)
    target = editor.document().findBlockByNumber(123)
    top = round(editor.blockBoundingGeometry(target).translated(editor.contentOffset()).top())
    full = QPixmap(800, editor.height())
    full.fill(Qt.GlobalColor.transparent)
    partial = QPixmap(800, 160)
    partial.fill(Qt.GlobalColor.transparent)
    for image, rect, offset in (
        (full, full.rect(), 0), (partial, QRect(0, top, 800, 160), -top),
    ):
        painter = QPainter(image)
        try:
            painter.translate(0, offset)
            painter.setClipRect(rect)
            painter.setFont(editor.font())
            if paint == "gutter":
                editor.paint_line_numbers_at(painter, rect, 100)
            else:
                editor._paint_flow_guides(painter, rect)
        finally:
            painter.end()
    assert partial.toImage() == full.toImage().copy(0, top, 800, 160)
    editor.stop_deferred_updates()


@pytest.mark.parametrize("kind", ["parameter", "variable"])
def test_tree_local_symbol_navigation_opens_owning_file(qtbot, monkeypatch, kind):
    """参数和变量叶节点通过文档公共接口定位文件，无须选中表格行。"""
    from state.document import ProjectDocument
    from ui.main_window import MainWindow

    program = create_project("console", "导航验证")
    routine = next(program.all_subroutines())
    node = Parameter(name="参数") if kind == "parameter" else Variable(name="变量")
    (routine.parameters if kind == "parameter" else routine.variables).append(node)
    window = MainWindow()
    qtbot.addWidget(window)
    monkeypatch.setattr(window, "_confirm_discard_or_save", lambda: True)
    monkeypatch.setattr(window, "_save_on_close", lambda: True)
    window._activate_project_document(ProjectDocument(program))
    window._on_node_selected(kind, node.id)
    assert window.current_page().code_file_id == program.code_file_for_subroutine(routine.id).id
    window._close_all_tabs_without_prompt()
    window.document.dirty = False
    window.close()


@pytest.mark.parametrize("entry", ["_启动子程序", "_启动窗口_创建完毕"])
def test_mfc_accepts_current_and_legacy_startup(entry):
    """两代窗口入口都在窗口显示和组件创建后调用一次。"""
    program = create_project("window", "入口验证")
    next(program.all_subroutines()).name = entry
    project = MfcProjectGenerator().generate(program)
    assert project.diagnostics == []
    application = next(file.content for file in project.files if file.relative_path == "SuMfcApplication.cpp")
    assert application.count(f"主程序集::{entry}();") == 1
    assert application.index("frame->UpdateWindow();") < application.index(f"主程序集::{entry}();")


def test_mfc_rejects_ambiguous_startup():
    """两种入口同时存在时必须诊断，不能静默选错函数。"""
    program = create_project("window", "重复入口")
    program.assemblies[0].subroutines.append(Subroutine(name="_启动子程序"))
    project = MfcProjectGenerator().generate(program)
    assert any("多个" in message for message in project.diagnostics)
    assert not any(file.relative_path == "SuMfcApplication.cpp" for file in project.files)


def test_full_page_load_reuses_assembly_snapshot(qtbot, monkeypatch):
    """一次完整页面加载只取固定数量的程序集快照，不按函数数重复深拷贝。"""
    from state.document import ProjectDocument
    from state.structure_editor import AssemblyEditor
    from ui.structured_editor import StructuredCodeEditor

    program = create_project("console", "快照验证")
    assembly = program.assemblies[0]
    assembly.subroutines = [
        Subroutine(name=f"函数{i}", statements=[Statement(text="打印输出(1)")])
        for i in range(20)
    ]
    calls = []
    original = AssemblyEditor.snapshot
    monkeypatch.setattr(AssemblyEditor, "snapshot", lambda self: (calls.append(1), original(self))[1])
    editor = StructuredCodeEditor(ProjectDocument(program), assembly.id)
    qtbot.addWidget(editor)
    assert len(editor.blocks) == 20
    assert len(calls) <= 4

    def unexpected_read():
        pytest.fail("无断点刷新不应序列化正文")

    for block in editor.blocks.values():
        monkeypatch.setattr(block.commands, "read_body", unexpected_read)
    editor._refresh_breakpoint_markers()
    editor.stop_timers()
