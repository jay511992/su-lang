"""主窗口和底部输出栏的布局契约。"""

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionHeader

from ui.diagnostic_panel import DiagnosticListWidget
from ui.main_window import MainWindow
from ui.panels import OutputPanel


def test_diagnostic_append_batches_table_rebuilds(qtbot, monkeypatch):
    panel = DiagnosticListWidget()
    qtbot.addWidget(panel)
    calls = []
    rebuild = panel._rebuild

    def tracked_rebuild():
        calls.append(True)
        rebuild()

    monkeypatch.setattr(panel, "_rebuild", tracked_rebuild)
    panel.appendPlainText("第一行\n第二行\n第三行")

    assert len(calls) == 1
    assert panel.rowCount() == 3


def test_output_diagnostic_actions_share_tab_bar_corner(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.show()
    QApplication.processEvents()

    assert panel.tabs.cornerWidget(Qt.Corner.TopRightCorner) is panel.tab_actions
    assert panel.error_panel.layout().count() == 1
    assert panel.error_filters.itemAt(0).widget() is panel.error_count
    assert list(panel.error_filter_buttons) == ["error", "warning", "message"]
    assert panel.error_filters.itemAt(panel.error_filters.count() - 1).widget() is panel.clear_button

    panel.show_tab("错误列表")
    assert not panel.error_count.isHidden()
    assert all(not button.isHidden() for button in panel.error_filter_buttons.values())

    panel.show_tab("输出")
    assert panel.error_count.isHidden()
    assert all(button.isHidden() for button in panel.error_filter_buttons.values())
    assert not panel.clear_button.isHidden()
    assert panel.clear_button.isEnabled()

    panel.show_tab("断点")
    assert not panel.clear_button.isEnabled()


def test_main_window_default_docks_have_usable_minimums(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.minimumWidth() >= 960
    assert window.project_dock.minimumWidth() >= 210
    assert window.property_dock.minimumWidth() >= 190
    assert window.bottom_dock.minimumHeight() >= 140


@pytest.mark.parametrize("themed", [False, True])
def test_error_list_header_keeps_chinese_title_inside_compact_height(qtbot, themed):
    """检查原生与主窗口主题下的实际绘制区域，避免样式存在但未生效。"""
    if themed:
        window = MainWindow()
        panel = window.output_panel.errors
    else:
        window = panel = DiagnosticListWidget()
    qtbot.addWidget(window)
    window.resize(1100, 700)
    window.show()
    panel.appendPlainText("[错误] 程序启动.su:5:1: 无法识别的语句：12321345来了")
    QApplication.processEvents()
    header = panel.horizontalHeader()
    assert header.height() == 20
    assert header.defaultAlignment() == Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
    for column, title in enumerate(("序号", "错误行", "说明", "文件")):
        assert header.model().headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) == title
        option = QStyleOptionHeader()
        header.initStyleOptionForIndex(option, column)
        option.rect = QRect(0, 0, header.sectionSize(column), header.height())
        label = header.style().subElementRect(QStyle.SubElement.SE_HeaderLabel, option, header)
        assert label.height() >= header.fontMetrics().height()
        assert label.width() >= header.fontMetrics().horizontalAdvance(title)
        assert option.rect.contains(label)


def test_debug_toolbar_wraps_and_recovers_without_hiding_controls(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.resize(960, 720)
    window.show()
    QApplication.processEvents()
    bar = window.debug_toolbar
    assert window.toolBarBreak(bar)
    for action in (window.build_action, window.step_out_action, window.show_breakpoints_action):
        assert bar.widgetForAction(action).isVisible()
    window.resize(1600, 850)
    QApplication.processEvents()
    assert not window.toolBarBreak(bar)
    assert window.toolbar.geometry().top() == bar.geometry().top()


def test_recent_same_name_projects_show_distinct_directories(qtbot, tmp_path):
    from storage.recent_projects import RecentProjects
    from ui.startup_page import StartupPage

    history = RecentProjects(tmp_path / "最近.json")
    for name in ("甲", "乙"):
        folder = tmp_path / name
        folder.mkdir()
        project = folder / "同名.suproj"
        project.touch()
        history.add(project)
    page = StartupPage(history)
    qtbot.addWidget(page)
    assert page.projects.item(0).text() != page.projects.item(1).text()
    assert all(not page.projects.item(i).icon().isNull() for i in range(2))
    page.resize(520, 500)
    page.show()
    QApplication.processEvents()
    assert page.brand.isHidden()
    assert page.action_cards[0].geometry().bottom() < page.action_cards[1].geometry().top()


def test_long_diagnostic_path_keeps_message_and_navigation(qtbot):
    panel = DiagnosticListWidget()
    qtbot.addWidget(panel)
    panel.resize(760, 180)
    panel.show()
    path = "子目录/" * 50 + "入口.su"
    panel.appendPlainText(f"[错误] {path}:12:3: 参数缺失")
    QApplication.processEvents()
    assert panel.horizontalScrollBar().maximum() == 0
    assert panel.columnWidth(2) > panel.columnWidth(3)
    assert panel.item(0, 3).toolTip() == path
    with qtbot.waitSignal(panel.location_position_activated) as hit:
        panel.itemDoubleClicked.emit(panel.item(0, 3))
    assert hit.args == [path, 12, 3]


def test_incremental_diagnostics_keep_selection_filters_and_document(qtbot):
    panel = DiagnosticListWidget()
    qtbot.addWidget(panel)
    panel.appendPlainText("[错误] 第一行")
    panel.set_filter("warning", False)
    panel.setCurrentCell(0, 2)
    first = panel.currentItem()
    panel.appendPlainText("[警告] 第二行")
    panel.appendPlainText("第三行")
    assert first is panel.currentItem()
    assert panel.document().toPlainText() == "[错误] 第一行\n第三行"
    assert panel.item(1, 0).text() == "2"
    assert panel.counts() == {"error": 1, "warning": 1, "message": 1}
    panel.set_filter("warning", True)
    assert panel.document().blockCount() == panel.rowCount() == 3
    panel.clear()
    assert panel.document().isEmpty() and not any(panel.counts().values())


def test_debug_tables_show_meaningful_columns_and_full_values(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)
    panel.show_tab("调用表")
    assert panel.tabs.currentWidget() is panel.call_stack
    assert panel.tabs.tabText(panel.tabs.currentIndex()) == "调用栈"
    assert [panel.call_stack.horizontalHeaderItem(i).text() for i in range(3)] == ["帧", "函数", "源码位置"]
    location = "目录/" * 36 + "启动.su:55"
    panel.set_call_stack_rows([("#0", "启动", location)])
    assert panel.call_stack.item(0, 2).toolTip() == location
    value = "完整变量值" * 40
    panel.set_variable_rows([("返回文本", value, "局部变量")])
    assert panel.variables.item(0, 1).toolTip() == value
    assert panel.variables.horizontalHeader().sectionResizeMode(1) == panel.variables.horizontalHeader().ResizeMode.Stretch


def test_long_cursor_status_keeps_full_text_in_tooltip(qtbot, monkeypatch):
    from state.document import ProjectDocument

    window = MainWindow()
    qtbot.addWidget(window)
    window._activate_project_document(ProjectDocument.create_default())
    full_text = "窗体设计 · " + "很长的名称" * 40
    monkeypatch.setattr(window.current_page(), "cursor_text", lambda: full_text)
    window._update_cursor_status()
    label = window.cursor_status
    assert label.toolTip() == full_text
    assert label.fontMetrics().horizontalAdvance(label.text()) <= 211
    window.statusBar().showMessage(full_text)
    assert window.statusBar().toolTip() == full_text


def test_diagnostic_append_respects_scrolled_position(qtbot):
    panel = DiagnosticListWidget()
    qtbot.addWidget(panel)
    panel.resize(640, 140)
    panel.show()
    panel.appendPlainText("\n".join(f"第 {n} 行" for n in range(80)))
    QApplication.processEvents()
    scroll = panel.verticalScrollBar()
    assert scroll.maximum() > 0
    panel.scrollToTop()
    panel.appendPlainText("[警告] 新增记录")
    QApplication.processEvents()
    assert scroll.value() == 0
    panel.scrollToBottom()
    panel.appendPlainText("[错误] 继续追加")
    QApplication.processEvents()
    assert scroll.value() == scroll.maximum()
