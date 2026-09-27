"""代码上下文候选与声明表类型下拉回归。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QFont, QPalette, QTextLayout
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QStyleOptionViewItem, QWidget

from model.ast import Parameter, TypeDefinition, Variable
from model.editor_settings import EditorSettings
from model.resources import ProjectResource
from modules.code_context import in_protected_code
from state.document import ProjectDocument
from state.structure_editor import ResourceEditor
from ui.code_editor import CodeEditor
from ui.completion import SmartCompleter, _update_line_edit_completion, configure_line_edit_completion
from ui.declaration_file_page import DeclarationFilePage
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


@pytest.mark.parametrize("suffix", ["", " (123)"])
def test_line_completion_enters_empty_or_existing_call(qtbot, suffix):
    """表格行内补全同样进入调用括号，并保留已有参数。"""
    from modules.code_punctuation import empty_call_completion
    from ui.completion import _replace_line_edit_completion

    line = QLineEdit()
    qtbot.addWidget(line)
    line.setText("函" + suffix)
    line.setCursorPosition(1)
    completer = SmartCompleter(line)
    insertion, offset = empty_call_completion("函数", 0)
    completer.set_completion_entries([("函数", "函数", "函数", "", ("函数",), True, "函数", insertion, offset)])
    _replace_line_edit_completion(line, completer.completionModel().index(0, 0))
    assert line.text() == ("函数 (123)" if suffix else "函数 ()")
    assert line.cursorPosition() == line.text().index("(") + 1


@pytest.mark.parametrize("background", ["#1e1e1e", "#394550"])
def test_type_cell_click_and_edit_keep_table_colors(qtbot, background):
    """真实主题下点击和编辑类型，背景与文字选区不应回退到平台白色。"""
    from state.structure_editor import SubroutineEditor

    parent = QWidget()
    qtbot.addWidget(parent)
    theme_path = Path(__file__).resolve().parents[1] / "ui" / "theme.qss"
    parent.setStyleSheet(theme_path.read_text(encoding="utf-8").replace(
        "${UI_ASSETS}", (theme_path.parent / "assets").as_posix(),
    ))
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name="输入")]
    table = StructureTableView(StructureTableModel(SubroutineEditor(document, routine.id), "parameters"), parent)
    settings = EditorSettings(table_background=background, table_selection_background="#264960")
    table.apply_editor_settings(settings)
    parent.resize(1000, 160)
    parent.show()
    QApplication.processEvents()
    column = next(index for index, item in enumerate(table.model().columns) if item.kind == "type")
    index = table.model().index(0, column)
    rect = table.visualRect(index)
    qtbot.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    QApplication.processEvents()
    image = table.viewport().grab().toImage()
    assert image.pixelColor(rect.left() + 2, rect.top() + 2) == QColor(background)
    # 三角形内部必须着色；半透明灰色与背景混合后的像素应落在两色之间。
    arrow = image.pixelColor(rect.right() - 10, rect.center().y())
    expected = QColor(background)
    for actual, base in zip(arrow.getRgb()[:3], expected.getRgb()[:3], strict=True):
        assert abs(actual - round(160 * 0.6 + base * 0.4)) <= 2
    qtbot.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
    QApplication.processEvents()
    combo = table.cell_delegate.active_editor
    assert isinstance(combo, QComboBox)
    line = combo.lineEdit()
    line.selectAll()
    QApplication.processEvents()
    assert line.palette().color(QPalette.ColorRole.Base) == QColor(background)
    assert line.palette().color(QPalette.ColorRole.Highlight) == QColor(settings.table_selection_background)
    type_color = index.data(Qt.ItemDataRole.ForegroundRole)
    assert line.palette().color(QPalette.ColorRole.Text) == type_color
    assert line.palette().color(QPalette.ColorRole.HighlightedText) == type_color
    image = combo.grab().toImage()
    point = line.mapTo(combo, QPoint(1, 1))
    assert image.pixelColor(point) == QColor(background)
    # 检查实际选中文字像素，防止调色板正确但仍被祖先样式覆盖。
    text_image = line.grab().toImage()
    distance = min(
        sum(abs(actual - expected) for actual, expected in zip(
            text_image.pixelColor(x, y).getRgb()[:3], type_color.getRgb()[:3], strict=True,
        )) for x in range(text_image.width()) for y in range(text_image.height())
    )
    assert distance < 35
    assert combo.lineEdit() is line
    combo.showPopup()
    QApplication.processEvents()
    assert combo.view().palette().color(QPalette.ColorRole.Text) == type_color
    assert combo.view().palette().color(QPalette.ColorRole.HighlightedText) == type_color
    item = combo.model().index(combo.findText("文本型"), 0)
    combo.view().scrollTo(item)
    qtbot.mouseClick(combo.view().viewport(), Qt.MouseButton.LeftButton,
                     pos=combo.view().visualRect(item).center())
    QApplication.processEvents()
    assert combo.currentText() == "文本型"
    assert combo.lineEdit() is line
    assert line.palette().color(QPalette.ColorRole.Text) == type_color
    assert line.palette().color(QPalette.ColorRole.Base) == QColor(background)


@pytest.mark.parametrize("font_size", [10, 22])
def test_type_combo_popup_fits_longest_name(qtbot, font_size):
    """实际展开窄列下拉框，验证大字号和自定义长类型不会被截断。"""
    from state.structure_editor import SubroutineEditor

    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name="输入")]
    document.program.assemblies[0].type_definitions = [TypeDefinition(name="订单明细扩展记录类型")]
    table = StructureTableView(StructureTableModel(SubroutineEditor(document, routine.id), "parameters"))
    qtbot.addWidget(table)
    table.apply_editor_settings(EditorSettings(font_size=font_size))
    table.resize(800, 160)
    table.show()
    QApplication.processEvents()
    column = next(index for index, item in enumerate(table.model().columns) if item.kind == "type")
    assert table.edit_from_end(table.model().index(0, column))
    combo = table.cell_delegate.active_editor
    assert isinstance(combo, QComboBox)
    combo.showPopup()
    QApplication.processEvents()
    view = combo.view()
    assert view.isVisible()
    assert view.font().pointSize() == font_size
    for row in range(combo.count()):
        item = combo.model().index(row, 0)
        rect = view.visualRect(item)
        assert rect.width() >= view.fontMetrics().horizontalAdvance(combo.itemText(row)) + 16
        layout = QTextLayout(combo.itemText(row), view.font())
        layout.beginLayout()
        line = layout.createLine()
        line.setLeadingIncluded(True)
        line.setLineWidth(10000)
        assert rect.height() >= line.height() + 6
        layout.endLayout()
    combo.hidePopup()


@pytest.mark.parametrize("font_size", [10, 22, 36])
def test_completion_rows_fit_chinese_and_latin_at_same_height(qtbot, font_size):
    """候选按实际字体留足空间，中英文条目不能改变行高。"""
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = SmartCompleter(editor)
    completer.setWidget(editor)
    completer.set_completion_entries([
        (name, name, "数据类型", "") for name in ("ABC123", "中文类型", "A中123")
    ])
    popup = completer.popup()
    popup.setFont(QFont("Consolas", font_size))
    option = QStyleOptionViewItem()
    option.font = popup.font()
    heights = []
    for row in range(completer.completionModel().rowCount()):
        index = completer.completionModel().index(row, 0)
        height = popup.itemDelegate().sizeHint(option, index).height()
        heights.append(height)
        layout = QTextLayout(index.data(), option.font)
        layout.beginLayout()
        line = layout.createLine()
        line.setLeadingIncluded(True)
        line.setLineWidth(10000)
        assert height >= line.height() + 4
        layout.endLayout()
    assert len(set(heights)) == 1


@pytest.mark.parametrize("editor_kind", ["source", "type"])
def test_completion_font_and_icons_follow_live_editor_settings(qtbot, editor_kind):
    """普通源码和类型首拼候选均跟随用户调整，类别图标不因字号变化而改变。"""
    from ui.completion import configure_type_combo_completion
    from ui.text_metrics import mixed_text_height

    if editor_kind == "source":
        editor = CodeEditor()
        line = editor
        completer = editor._completer
    else:
        editor = QComboBox()
        editor.setEditable(True)
        editor.addItems(["文本型", "整数型"])
        line = editor.lineEdit()
        completer = configure_type_combo_completion(editor, ["文本型", "整数型"])
    qtbot.addWidget(editor)
    completer.set_completion_entries([
        ("整数型", "整数型", "数据类型", ""),
        ("文本型", "文本型", "数据类型", ""),
        ("函数一", "函数一", "函数", ""),
    ])
    model = completer.completionModel()
    icons = {model.index(i, 0).data(): model.index(i, 0).data(Qt.ItemDataRole.DecorationRole).cacheKey()
             for i in range(model.rowCount())}
    assert icons["整数型"] == icons["文本型"]
    assert icons["整数型"] != icons["函数一"]
    for font_size in (10, 22, 36, 10):
        line.setFont(QFont("Consolas", font_size))
        QApplication.processEvents()
        popup = completer.popup()
        assert popup.font().family() == line.font().family()
        assert popup.font().pointSize() == font_size
        assert popup.iconSize().height() == mixed_text_height(line.font())
        option = QStyleOptionViewItem()
        option.font = popup.font()
        assert popup.itemDelegate().sizeHint(option, model.index(0, 0)).height() >= popup.iconSize().height() + 4
        assert icons == {model.index(i, 0).data(): model.index(i, 0).data(Qt.ItemDataRole.DecorationRole).cacheKey()
                         for i in range(model.rowCount())}


@pytest.mark.parametrize("text,protected", [
    ('输出（"提示：如果', True),
    ('输出（“提示：如果', True),
    ('输出（"//并非备注"）', False),
    ('输出（"结束"） // 如果', True),
    ("输出（）'如果", True),
    ("输出（）'已结束'如果", True),
    ("输出（） ' 如果", True),
    ("/* 如果", True),
    ("/* 已结束 */ 如果", False),
    ("输出（\"结束\"） + 如果", False),
])
def test_protected_completion_context(text, protected):
    assert in_protected_code(text, len(text)) is protected


@pytest.mark.parametrize("source", ['输出（"如果', '输出（“如果', '输出（） // 如果', "输出（） ' 如果", "输出（）'如果"])
def test_code_editor_suppresses_popup_in_text_and_remarks(qtbot, source):
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.resize(700, 220)
    editor.show()
    editor.setFocus()
    editor.setPlainText(source)
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    editor._update_completion(force=True)
    assert not editor._completer.popup().isVisible()


@pytest.mark.parametrize("source", ['"文本型', '“文本型', '//文本型', "'文本型"])
def test_table_line_edit_suppresses_popup_in_text_and_remarks(qtbot, source):
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = configure_line_edit_completion(editor)
    completer.set_completion_entries([("文本型", "文本型", "数据类型", "")])
    editor.show()
    editor.setFocus()
    editor.setText(source)
    editor.setCursorPosition(len(source))
    _update_line_edit_completion(editor, completer, source)
    assert not completer.popup().isVisible()


@pytest.mark.parametrize("section", ["global_variables", "members", "parameters", "variables", "declaration"])
def test_type_cells_show_dropdown_and_match_initials(qtbot, section):
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.global_variables = [Variable(name="全局1")]
    assembly.type_definitions = [TypeDefinition(name="记录", members=[Variable(name="成员1")])]
    routine = assembly.subroutines[0]
    routine.parameters = [Parameter(name="参数1")]
    routine.variables = [Variable(name="局部1")]
    file_kind = "types" if section == "members" else "globals" if section == "global_variables" else "code"
    if file_kind == "code":
        from state.structure_editor import SubroutineEditor
        from ui.table_models import StructureTableModel
        from ui.table_view import StructureTableView

        commands = SubroutineEditor(document, routine.id)
        table = StructureTableView(StructureTableModel(commands, section))
    else:
        page = DeclarationFilePage(document, document.code_file_for_kind(file_kind).id)
        qtbot.addWidget(page)
        page.resize(800, 450)
        page.show()
        table = next(item for item in page.tables if item.model().section == section)
    if table.parent() is None:
        qtbot.addWidget(table)
    table.resize(750, 120)
    table.show()
    table.window().activateWindow()
    QApplication.processEvents()
    column = next(index for index, item in enumerate(table.model().columns) if item.kind == "type")
    assert table.edit_from_end(table.model().index(0, column))
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    assert editor.isEditable()
    assert editor.findText("文本型") >= 0
    original_line = editor.lineEdit()
    line = editor.lineEdit()
    assert line is original_line
    line.setFocus()
    assert line.hasFocus()
    line.selectAll()
    qtbot.keyClicks(line, "wbx")
    qtbot.wait(30)
    completer = editor.property("smart_completer")
    assert completer is not None
    assert "文本型" in [
        completer.completionModel().index(row, 0).data()
        for row in range(completer.completionModel().rowCount())
    ]
    assert completer.popup().isVisible()
    candidate = next(
        completer.completionModel().index(row, 0)
        for row in range(completer.completionModel().rowCount())
        if completer.completionModel().index(row, 0).data() == "文本型"
    )
    completer._accept_index(candidate)
    assert editor.currentText() == "文本型"
    assert editor.lineEdit() is original_line


def test_resource_kind_matches_initials_and_keeps_underlying_key(qtbot):
    document = ProjectDocument.create_default()
    document.program.resources = [ProjectResource(name="图片1", kind="bitmap")]
    table = StructureTableView(StructureTableModel(ResourceEditor(document, "resource-file"), "resources"))
    qtbot.addWidget(table)
    table.resize(750, 120)
    table.show()
    table.window().activateWindow()
    QApplication.processEvents()
    assert table.edit_from_end(table.model().index(0, 1))
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    line = editor.lineEdit()
    line.setFocus()
    line.selectAll()
    qtbot.keyClicks(line, "tp")
    qtbot.wait(20)
    completer = editor.property("smart_completer")
    assert completer.popup().isVisible()
    candidate = next(
        completer.completionModel().index(row, 0)
        for row in range(completer.completionModel().rowCount())
        if completer.completionModel().index(row, 0).data() == "图片"
    )
    completer._accept_index(candidate)
    assert editor.currentData() == "bitmap"
