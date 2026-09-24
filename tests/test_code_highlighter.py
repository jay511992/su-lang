"""高亮器正则表达式的 Qt/PCRE2 兼容性回归。"""

from PySide6.QtWidgets import QApplication


def test_sulang_operator_pattern_is_valid_and_matches_without_warning(qtbot):
    """运算符高亮不能使用 Qt 不支持的 Python Unicode 转义。"""
    # 通过真实编辑器创建高亮器，覆盖初始化、重建模式和逐行匹配路径。
    from ui.table_code_editor import TableCodeEditor

    widget = TableCodeEditor(embedded=True)
    qtbot.addWidget(widget)
    widget.setPlainText("中文变量 + 1\n英文变量 >= 2")
    QApplication.processEvents()
    expressions = [expression for expression, _formats in widget.highlighter._patterns]
    assert expressions
    assert all(expression.isValid() for expression in expressions)
    assert any("\\p{L}" in expression.pattern() for expression in expressions)
    widget.stop_deferred_updates()
