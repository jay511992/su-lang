"""高亮器正则表达式的 Qt/PCRE2 兼容性回归。"""

from PySide6.QtWidgets import QApplication


def test_large_project_symbol_groups_color_before_event_loop(qtbot):
    from model.editor_symbols import EditorSymbolSet
    from ui.code_editor import CodeEditor

    names = tuple(f"项目函数{index:05d}用于验证大型符号集" for index in range(5000))
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.setPlainText(names[-1] + " ()")
    editor.set_project_symbols(EditorSymbolSet(user_functions=names))
    expected = editor.highlighter.user_function_format.foreground()

    def check(name):
        formats = editor.document().firstBlock().layout().formats()
        assert any(item.start == 0 and item.length == len(name) and item.format.foreground() == expected
                   for item in formats)

    check(names[-1])
    editor.setPlainText(names[0] + " ()")
    check(names[0])


def test_urls_and_remarks_keep_distinct_colors_after_emoji(qtbot):
    from ui.code_editor import CodeEditor
    from ui.text_ranges import qt_character_offset

    widget = CodeEditor()
    qtbot.addWidget(widget)
    text = '打印输出 ("😀https://example") // 备注\n/* 第一行\n结束 */ 123\n打印输出 (“甲//乙”) \' 注释'
    widget.setPlainText(text)
    highlighter = widget.highlighter

    def color(row, fragment):
        block = widget.document().findBlockByNumber(row)
        column = qt_character_offset(block.text(), block.text().index(fragment) + 1)
        return next(item.format.foreground().color() for item in block.layout().formats()
                    if item.start <= column < item.start + item.length)

    assert color(0, "//example") == highlighter.string_format.foreground().color()
    assert color(0, "// 备注") == highlighter.comment_format.foreground().color()
    assert color(2, "结束") == highlighter.comment_format.foreground().color()
    assert color(2, "123") == highlighter.number_format.foreground().color()
    assert color(3, "//乙") == highlighter.string_format.foreground().color()
    assert color(3, "注释") == highlighter.comment_format.foreground().color()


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


def test_symbol_changes_only_rehighlight_affected_lines(qtbot, monkeypatch):
    """新增无引用符号不遍历着色；后续输入及符号分类迁移仍实时生效。"""
    from unittest.mock import Mock

    from model.editor_symbols import EditorSymbolSet
    from ui.table_code_editor import TableCodeEditor

    widget = TableCodeEditor(embedded=True)
    qtbot.addWidget(widget)
    widget.setPlainText("变量\n普通行\n未来函数 ()")
    QApplication.processEvents()
    highlighter = widget.highlighter
    repaint = Mock(wraps=highlighter.rehighlightBlock)
    monkeypatch.setattr(highlighter, "rehighlightBlock", repaint)
    widget.set_project_symbols(EditorSymbolSet(user_functions=("不存在的函数",)))
    repaint.assert_not_called()
    widget.set_project_symbols(EditorSymbolSet(user_functions=("未来函数",), parameters=("变量",)))
    assert [call.args[0].blockNumber() for call in repaint.call_args_list] == [0, 2]

    def foreground():
        formats = widget.document().firstBlock().layout().formats()
        return formats[0].format.foreground().color()

    assert foreground() == highlighter.parameter_format.foreground().color()
    widget.set_project_symbols(EditorSymbolSet(local_variables=("变量",)))
    assert foreground() == highlighter.local_variable_format.foreground().color()
    widget.set_project_symbols(EditorSymbolSet())
    assert not widget.document().firstBlock().layout().formats()
    widget.set_project_symbols(EditorSymbolSet(user_functions=("新函数",)))
    widget.setPlainText("新函数 ()")
    QApplication.processEvents()
    assert foreground() == highlighter.user_function_format.foreground().color()
    widget.stop_deferred_updates()


def test_project_symbols_rehighlight_without_edit_notifications(qtbot):
    """颜色更新不生成草稿；实际输入、撤销和高亮仍然正常。"""
    from model.editor_symbols import EditorSymbolSet
    from ui.table_code_editor import TableCodeEditor

    widget = TableCodeEditor(embedded=True)
    qtbot.addWidget(widget)
    widget.setPlainText("测试函数 ()")
    QApplication.processEvents()
    changes = []
    widget.draft_changed.connect(lambda: changes.append(widget.toPlainText()))
    cursor = widget.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    widget.setTextCursor(cursor)
    widget.insertPlainText("1")
    assert changes
    changes.clear()
    text = widget.toPlainText()
    widget.set_project_symbols(EditorSymbolSet(user_functions=("测试函数",)))
    QApplication.processEvents()
    assert not changes
    assert widget.toPlainText() == text
    assert any(
        item.start == 0 and item.length == len("测试函数")
        for item in widget.document().firstBlock().layout().formats()
    )
    widget.undo()
    assert changes
    assert widget.toPlainText() == "测试函数 ()"
    widget.stop_deferred_updates()


def test_component_names_use_component_color(qtbot):
    """窗体组件实例名按独立组件色着色，并在颜色更新后立即生效。"""
    from PySide6.QtGui import QColor

    from model.editor_settings import EditorSettings
    from model.editor_symbols import EditorSymbolSet
    from ui.table_code_editor import TableCodeEditor

    widget = TableCodeEditor(embedded=True)
    qtbot.addWidget(widget)
    widget.apply_editor_settings(EditorSettings(component_color="#123456"))
    widget.set_project_symbols(EditorSymbolSet(components=("按钮1",)))
    widget.setPlainText("按钮1.内容 = \"222\"")
    QApplication.processEvents()

    formats = widget.document().firstBlock().layout().formats()
    assert any(
        item.start == 0
        and item.length == len("按钮1")
        and item.format.foreground().color() == QColor("#123456")
        for item in formats
    )
    widget.stop_deferred_updates()


def test_completion_insertion_rehighlights_candidate_block_immediately(qtbot):
    """表格正文确认候选后，插入文本所在块应立即获得语法颜色。"""
    from model.editor_symbols import EditorSymbolSet
    from ui.table_code_editor import TableCodeEditor

    widget = TableCodeEditor(embedded=True)
    qtbot.addWidget(widget)
    widget.set_project_symbols(EditorSymbolSet(user_functions=("用户函数",)))
    widget.setPlainText("用户")
    cursor = widget.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    widget.setTextCursor(cursor)

    widget._insert_completion("用户函数", category="用户函数")

    block = widget.document().firstBlock()
    formats = block.layout().formats()
    assert widget.toPlainText() == "用户函数"
    assert any(
        item.start == 0
        and item.length == len("用户函数")
        and item.format.foreground().color()
        == widget.highlighter.user_function_format.foreground().color()
        for item in formats
    )
    widget.stop_deferred_updates()
