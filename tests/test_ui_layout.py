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
