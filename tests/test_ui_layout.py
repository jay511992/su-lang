"""主窗口和底部输出栏的布局契约。"""

from PySide6.QtCore import Qt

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


def test_output_diagnostic_toolbar_keeps_summary_before_filters(qtbot):
    panel = OutputPanel()
    qtbot.addWidget(panel)

    assert panel.error_filters.itemAt(0).widget() is panel.error_count
    assert list(panel.error_filter_buttons) == ["error", "warning", "message"]


def test_main_window_default_docks_have_usable_minimums(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)

    assert window.minimumWidth() >= 960
    assert window.project_dock.minimumWidth() >= 210
    assert window.property_dock.minimumWidth() >= 190
    assert window.bottom_dock.minimumHeight() >= 140


def test_error_list_header_keeps_chinese_title_inside_compact_height(qtbot):
    """错误列表表头取消纵向内边距，中文标题不能被 20px 高度裁切。"""
    panel = DiagnosticListWidget()
    qtbot.addWidget(panel)
    panel.show()
    panel.resize(500, 160)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    header = panel.horizontalHeader()
    assert header.height() == 20
    assert header.fontMetrics().height() <= header.height() - 2
    assert "padding: 0 4px" in header.styleSheet()
    for column, title in enumerate(("序号", "错误行", "说明", "文件")):
        assert header.model().headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) == title
