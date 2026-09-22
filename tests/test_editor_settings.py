import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QFontDatabase, QTextOption
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialogButtonBox,
    QLineEdit,
    QPlainTextEdit,
    QStyle,
    QStyleOptionViewItem,
)

from model.ast import DataType, Parameter, Subroutine, TypeDefinition, Variable
from model.editor_settings import EditorSettings
from model.editor_styles import builtin_editor_styles, load_editor_style
from model.editor_symbols import EditorSymbolSet, collect_editor_symbols
from state.document import ProjectDocument
from storage.editor_settings import EditorSettingsStore
from ui.code_editor import CodeEditor
from ui.font_controls import FONT_COMBO_VISIBLE_ROWS, LimitedFontComboBox
from ui.main_window import MainWindow
from ui.options_dialog import EditorOptionsDialog
from ui.structured_editor import StructuredCodeEditor
from ui.table_view import TABLE_CELL_HORIZONTAL_PADDING, TABLE_CELL_VERTICAL_PADDING


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_editor_settings_validate_persisted_values():
    settings = EditorSettings.from_mapping({
        "font_family": "",
        "font_size": 99,
        "tab_width": 0,
        "word_wrap": "true",
        "auto_completion": "false",
        "flow_line_style": "unknown",
        "flow_line_color": "invalid",
        "cursor_width": -5,
        "user_function_color": "broken",
        "comment_color": "#ABCDEF",
    })

    assert settings.font_family == "Consolas"
    assert settings.font_size == 36
    assert settings.tab_width == 2
    assert settings.word_wrap
    assert not settings.auto_completion
    assert settings.flow_line_style == "dot"
    assert settings.flow_line_color == "#ffb000"
    assert settings.cursor_width == 1
    assert settings.user_function_color == "#4fc1ff"
    assert settings.comment_color == "#abcdef"


def test_user_and_library_type_colors_are_unified():
    settings = EditorSettings.from_mapping({
        "user_type_color": "#123456",
        "library_type_color": "#abcdef",
    })
    assert settings.user_type_color == "#123456"
    assert settings.library_type_color == "#123456"


def test_editor_styles_include_two_presets_and_validate_custom_json(tmp_path):
    styles = builtin_editor_styles()
    assert [style.style_id for style in styles] == ["dark", "light"]
    style_file = tmp_path / "custom.json"
    style_file.write_text(
        '{"id":"custom-blue","name":"蓝色","editor_background":"#123456",'
        '"table_grid":"bad-color"}',
        encoding="utf-8",
    )
    style = load_editor_style(style_file)
    assert style.style_id == "custom-blue"
    assert style.name == "蓝色"
    assert style.editor_background == "#123456"
    assert style.table_grid == styles[0].table_grid
    settings = style.to_settings(EditorSettings(line_spacing=1.25))
    assert settings.style_id == "custom-blue"
    assert settings.line_spacing == 1.25
    assert settings.editor_background == "#123456"


def test_editor_settings_normalizes_style_colors_and_line_spacing():
    settings = EditorSettings.from_mapping({
        "line_spacing": 99,
        "editor_background": "invalid",
        "table_grid": "#ABCDEF",
    })
    assert settings.line_spacing == 2.0
    assert settings.editor_background == "#1e1e1e"
    assert settings.table_grid == "#abcdef"


def test_editor_settings_store_round_trip(tmp_path):
    backend = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    store = EditorSettingsStore(backend)
    expected = EditorSettings(
        font_family="Courier New",
        font_size=14,
        tab_width=2,
        show_line_numbers=False,
        auto_completion=False,
        flow_line_style="dash",
        flow_line_color="#123456",
        user_function_color="#224466",
        builtin_type_color="#335577",
        global_variable_color="#446688",
    )

    store.save(expected)
    assert store.load() == expected
    assert store.reset() == EditorSettings.defaults()
    assert store.load() == EditorSettings.defaults()


def test_options_dialog_applies_all_editor_groups(qapp):
    applied = []
    dialog = EditorOptionsDialog(EditorSettings.defaults(), apply_callback=applied.append)
    assert isinstance(dialog.font_family, LimitedFontComboBox)
    assert dialog.font_family.maxVisibleItems() == FONT_COMBO_VISIBLE_ROWS
    assert "combobox-popup: 0" in dialog.font_family.styleSheet()
    dialog.font_size.setValue(15)
    dialog.tab_width.setValue(2)
    dialog.word_wrap.setChecked(True)
    dialog.auto_completion.setChecked(False)
    dialog.show_flow_guides.setChecked(True)
    dialog.flow_style.setCurrentIndex(dialog.flow_style.findData("dash"))
    dialog.flow_color.set_color("#336699")
    row = next(
        index
        for index in range(dialog.syntax_color_items.count())
        if dialog.syntax_color_items.item(index).data(Qt.ItemDataRole.UserRole)
        == "user_function_color"
    )
    dialog.syntax_color_items.setCurrentRow(row)
    dialog.syntax_color.set_color("#123abc")

    QTest.mouseClick(
        dialog.buttons.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )

    assert len(applied) == 1
    assert applied[0].font_size == 15
    assert applied[0].tab_width == 2
    assert applied[0].word_wrap
    assert not applied[0].auto_completion
    assert applied[0].flow_line_style == "dash"
    assert applied[0].flow_line_color == "#336699"
    assert applied[0].user_function_color == "#123abc"
    assert "支持库数据类型" not in [
        dialog.syntax_color_items.item(index).text()
        for index in range(dialog.syntax_color_items.count())
    ]
    assert "数据类型" in [
        dialog.syntax_color_items.item(index).text()
        for index in range(dialog.syntax_color_items.count())
    ]
    dialog.close()


def test_code_editor_applies_display_completion_and_flow_settings(qapp):
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(620, 360)
    editor.show()
    editor.setPlainText(".如果（）\n    第一行\n    第二行\n如果结束（）")
    settings = EditorSettings(
        font_size=13,
        tab_width=2,
        word_wrap=True,
        show_line_numbers=False,
        show_breakpoint_gutter=False,
        highlight_current_line=False,
        show_whitespace=True,
        auto_completion=False,
        flow_line_style="dash",
        flow_line_width=2,
        flow_line_color="#336699",
        cursor_color="#abcdef",
        cursor_width=3,
    )
    editor.apply_editor_settings(settings)
    qapp.processEvents()

    assert editor.font().pointSize() == 13
    assert editor.lineWrapMode() == QPlainTextEdit.LineWrapMode.WidgetWidth
    assert editor.document().defaultTextOption().flags() & QTextOption.Flag.ShowTabsAndSpaces
    assert editor.line_number_width() == editor.fold_marker_gutter_width()
    assert editor._flow_line_style == "dash"
    assert editor._flow_line_width == 2
    assert editor._cursor_color == "#abcdef"

    editor.clear()
    editor.setFocus()
    QTest.keyClicks(editor, "ru")
    qapp.processEvents()
    assert not editor._completer.popup().isVisible()
    QTest.keyClick(editor, Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
    qapp.processEvents()
    assert editor._completer.popup().isVisible()

    editor.setPlainText(".如果（）\n    第一行\n    第二行\n如果结束（）")
    qapp.processEvents()
    image = editor.viewport().grab().toImage()
    configured = QColor("#336699")
    assert any(
        image.pixelColor(x, y) == configured
        for y in range(image.height())
        for x in range(min(80, image.width()))
    )

    editor.apply_editor_settings(EditorSettings(auto_indent=False, show_flow_guides=True))
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Return)
    assert editor.toPlainText().endswith(".如果结束（）\n")

    editor.apply_editor_settings(EditorSettings(trim_trailing_whitespace_on_save=False))
    editor.setPlainText("代码")
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    QTest.keyClick(editor, Qt.Key.Key_Space)
    assert not editor.trim_trailing_whitespace()
    assert editor.toPlainText() == "代码 "
    editor.stop_deferred_updates()
    editor.close()


def test_line_spacing_changes_real_layout_and_survives_text_reload(qapp):
    """行间距必须改变纯文本实际几何，批量载入后也要继续生效。"""
    editor = CodeEditor()
    editor.resize(480, 260)
    editor.show()
    editor.setPlainText("第一行\n第二行\n第三行")
    qapp.processEvents()
    default_height = editor.blockBoundingGeometry(
        editor.document().firstBlock()
    ).height()

    editor.apply_editor_settings(EditorSettings(line_spacing=1.5))
    qapp.processEvents()
    spaced_height = editor.blockBoundingGeometry(
        editor.document().firstBlock()
    ).height()
    assert spaced_height == pytest.approx(default_height * 1.5)

    editor.setPlainText("新第一行\n新第二行")
    qapp.processEvents()
    reloaded_height = editor.blockBoundingGeometry(
        editor.document().firstBlock()
    ).height()
    assert reloaded_height == pytest.approx(spaced_height)
    editor.stop_deferred_updates()
    editor.close()


def test_color_items_reflow_with_dialog_width(qapp):
    """颜色项列数按可用宽度计算，不能固定为三列或固定行数。"""
    dialog = EditorOptionsDialog(EditorSettings.defaults())
    dialog.show()
    dialog.categories.setCurrentRow(1)
    dialog.resize(760, 680)
    qapp.processEvents()
    narrow_rows = {
        button.parentWidget().geometry().y()
        for button in dialog.syntax_color_buttons.values()
    }

    dialog.resize(1200, 680)
    qapp.processEvents()
    wide_rows = {
        button.parentWidget().geometry().y()
        for button in dialog.syntax_color_buttons.values()
    }
    assert len(wide_rows) < len(narrow_rows)
    dialog.close()


def test_structured_tables_and_line_numbers_apply_system_font_settings(qapp):
    """字体名称和大小必须覆盖全部声明表格、编辑框及共享行号。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine = assembly.subroutines[0]
    assembly.global_variables.append(Variable(name="全局值"))
    routine.parameters.append(Parameter(name="输入参数", type=DataType("整数型")))
    routine.variables.append(Variable(name="局部值"))
    editor = StructuredCodeEditor(document, assembly.id)
    theme_path = Path(__file__).parents[1] / "ui" / "theme.qss"
    editor.setStyleSheet(
        theme_path.read_text(encoding="utf-8-sig").replace(
            "${UI_ASSETS}",
            (theme_path.parent / "assets").as_posix(),
        )
    )
    editor.resize(1000, 600)
    editor.show()
    qapp.processEvents()

    # 必须在真实主题下检查标题字形，而不是只检查 header.font()；Qt 的
    # QHeaderView::section 样式曾让控件字体为 18pt、实际标题仍绘制为 9pt。
    assembly_table = editor.tables["assembly"]
    small_header_image = assembly_table.horizontalHeader().grab().toImage()
    small_header_rows = {
        y
        for y in range(2, small_header_image.height() - 2)
        for x in range(2, assembly_table.columnWidth(0) - 2)
        if small_header_image.pixelColor(x, y).lightness() >= 90
    }
    assert small_header_rows
    small_header_ink_height = max(small_header_rows) - min(small_header_rows) + 1

    # 先打开一个文本单元格，再应用设置，覆盖设置即时更新活动编辑框的路径。
    variable_table = editor.blocks[routine.id].tables["variables"]
    variable_table.edit(variable_table.model().index(0, 0))
    qapp.processEvents()
    active_text_editor = variable_table.cell_delegate.active_editor
    assert isinstance(active_text_editor, QLineEdit)

    font_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    settings = EditorSettings(font_family=font_family, font_size=18)
    editor.apply_editor_settings(settings)
    qapp.processEvents()

    large_header_image = assembly_table.horizontalHeader().grab().toImage()
    large_header_rows = {
        y
        for y in range(2, large_header_image.height() - 2)
        for x in range(2, assembly_table.columnWidth(0) - 2)
        if large_header_image.pixelColor(x, y).lightness() >= 90
    }
    assert large_header_rows
    large_header_ink_height = max(large_header_rows) - min(large_header_rows) + 1
    assert large_header_ink_height >= small_header_ink_height + 5

    tables = editor._all_tables()
    assert {table.model().section for table in tables} == {
        "assembly",
        "declaration",
        "parameters",
        "variables",
    }
    for table in tables:
        expected_height = max(
            24,
            table.fontMetrics().height() + 2 * TABLE_CELL_VERTICAL_PADDING + 2,
        )
        assert table.font().family() == font_family
        assert table.font().pointSize() == 18
        assert table.horizontalHeader().font().family() == font_family
        assert table.horizontalHeader().font().pointSize() == 18
        assert table.horizontalHeader().height() == expected_height
        assert table.verticalHeader().defaultSectionSize() == expected_height

    assert active_text_editor.font().family() == font_family
    assert active_text_editor.font().pointSize() == 18
    assert active_text_editor.property("smart_completer") is None

    variable_table.cell_delegate.cancel()
    qapp.processEvents()
    variable_table.edit(variable_table.model().index(0, 1))
    qapp.processEvents()
    active_type_editor = variable_table.cell_delegate.active_editor
    assert isinstance(active_type_editor, QComboBox)
    assert active_type_editor.font().family() == font_family
    assert active_type_editor.font().pointSize() == 18
    assert active_type_editor.lineEdit() is not None
    assert active_type_editor.lineEdit().font().family() == font_family
    assert active_type_editor.lineEdit().font().pointSize() == 18
    assert active_type_editor.completer() is None
    assert active_type_editor.lineEdit().property("smart_completer") is None

    body = editor.blocks[routine.id].body
    assert body.font().family() == font_family
    assert body.font().pointSize() == 18
    assert editor.shared_line_number_area.font().family() == font_family
    assert editor.shared_line_number_area.font().pointSize() == 18
    editor.stop_timers()
    editor.close()


def test_current_line_background_covers_flow_margin(qapp):
    """流程线编辑框的当前行背景要覆盖左侧留白，与正文颜色连续。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(620, 180)
    editor.setPlainText(".如果（）\n    内容\n如果结束（）")
    editor.show()
    editor.setFocus()
    qapp.processEvents()

    image = editor.viewport().grab().toImage()
    block = editor.textCursor().block()
    top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    assert image.pixelColor(0, top + 2) == QColor("#2a2d2e")
    assert image.pixelColor(image.width() - 3, top + 2) == QColor("#2a2d2e")
    editor.stop_deferred_updates()
    editor.close()


def test_current_line_background_and_gutter_share_fractional_spacing_geometry(qapp):
    """小数行距下正文和行号栏按同一块坐标绘制，空白行距不染色。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(620, 220)
    editor.setPlainText("第一行\n第二行\n第三行\n第四行\n第五行")
    editor.apply_editor_settings(EditorSettings(line_spacing=1.5))
    editor.show()
    block = editor.document().findBlockByNumber(2)
    cursor = editor.textCursor()
    cursor.setPosition(block.position())
    editor.setTextCursor(cursor)
    editor.setFocus()
    qapp.processEvents()

    body_image = editor.viewport().grab().toImage()
    gutter_image = editor.line_number_area.grab().toImage()
    top = round(editor.blockBoundingGeometry(block).translated(editor.contentOffset()).top())
    text_height = editor._block_text_height(block)
    next_top = round(
        editor.blockBoundingGeometry(block.next()).translated(editor.contentOffset()).top()
    )
    current = QColor(editor._current_line_background)
    base = editor.viewport().palette().base().color()

    for y in range(top, top + text_height):
        assert body_image.pixelColor(2, y) == current
        assert gutter_image.pixelColor(2, y) == current
    assert next_top > top + text_height
    assert body_image.pixelColor(2, top + text_height) == base
    assert gutter_image.pixelColor(2, top + text_height) == base

    editor.stop_deferred_updates()
    editor.close()


def test_table_columns_keep_minimum_width_and_expand_to_text(qapp):
    """表格普通列保留最小宽度，长文本变化后自动扩展或收回。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.name = "超长程序集名称测试文本一二三四五六七八九十"
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(1000, 600)
    editor.show()
    qapp.processEvents()

    table = editor.tables["assembly"]
    name_column = table.model().columns[0]
    long_width = table.columnWidth(0)
    assert long_width > name_column.width
    assert table.horizontalHeader().sectionResizeMode(0).name == "Fixed"

    index = table.model().index(0, 0)
    assert table.model().setData(index, "短")
    qapp.processEvents()
    assert table.columnWidth(0) == name_column.width

    editor.stop_timers()
    editor.close()


def test_structured_table_text_keeps_padding_while_displaying_and_editing(qapp):
    """表格文字在显示和编辑状态下均应保留一致的四向间距。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine = assembly.subroutines[0]
    routine.variables.append(Variable(name="局部值", remark="备注"))
    editor = StructuredCodeEditor(document, assembly.id)
    editor.resize(1000, 500)
    editor.show()
    qapp.processEvents()

    table = editor.blocks[routine.id].tables["variables"]
    index = table.model().index(0, 0)
    cell_rect = table.visualRect(index)
    option = QStyleOptionViewItem()
    option.rect = cell_rect
    option.widget = table
    table.cell_delegate.initStyleOption(option, index)
    text_rect = table.style().subElementRect(
        QStyle.SubElement.SE_ItemViewItemText,
        option,
        table,
    )
    assert text_rect.left() - cell_rect.left() >= TABLE_CELL_HORIZONTAL_PADDING
    assert cell_rect.right() - text_rect.right() >= TABLE_CELL_HORIZONTAL_PADDING
    assert text_rect.top() - cell_rect.top() >= TABLE_CELL_VERTICAL_PADDING
    assert cell_rect.bottom() - text_rect.bottom() >= TABLE_CELL_VERTICAL_PADDING

    table.edit(index)
    qapp.processEvents()
    active_editor = table.cell_delegate.active_editor
    assert isinstance(active_editor, QLineEdit)
    margins = active_editor.textMargins()
    assert margins.left() >= TABLE_CELL_HORIZONTAL_PADDING
    assert margins.top() >= TABLE_CELL_VERTICAL_PADDING - 1
    assert margins.right() >= TABLE_CELL_HORIZONTAL_PADDING
    editor.stop_timers()
    editor.close()


def _format_color(editor: CodeEditor, text: str, offset: int = 0) -> str:
    """返回指定字符位置的高亮前景色。"""
    block = editor.document().firstBlock()
    for text_format in block.layout().formats():
        if text_format.start <= offset < text_format.start + text_format.length:
            return text_format.format.foreground().color().name()
    return editor.palette().text().color().name()


def _format_weight(editor: CodeEditor, offset: int = 0) -> int:
    """返回指定字符位置的高亮字体粗细。"""
    block = editor.document().firstBlock()
    for text_format in block.layout().formats():
        if text_format.start <= offset < text_format.start + text_format.length:
            return text_format.format.fontWeight()
    return editor.font().weight()


@pytest.mark.parametrize("text", ("如果（）", "如果结束（）", "返回（1）"))
def test_flow_and_keyword_coloring_keeps_normal_font_weight(qapp, text):
    """流程命令与关键字只改变颜色，不应比普通代码更粗。"""
    editor = CodeEditor(show_flow_guides=True)
    editor.setPlainText(text)
    editor.highlighter.rehighlight()
    qapp.processEvents()

    assert _format_weight(editor) == editor.font().weight()
    editor.stop_deferred_updates()
    editor.close()


@pytest.mark.parametrize(
    ("text", "symbols", "setting_name", "expected"),
    (
        ("我的函数（）", EditorSymbolSet(user_functions=("我的函数",)), "user_function_color", "#102030"),
        ("自定义类型", EditorSymbolSet(user_types=("自定义类型",)), "user_type_color", "#203040"),
        ("输入参数", EditorSymbolSet(parameters=("输入参数",)), "parameter_color", "#304050"),
        ("局部值", EditorSymbolSet(local_variables=("局部值",)), "local_variable_color", "#405060"),
        ("全局值", EditorSymbolSet(global_variables=("全局值",)), "global_variable_color", "#506070"),
        ("成员值", EditorSymbolSet(member_variables=("成员值",)), "member_variable_color", "#607080"),
        ("库函数（）", EditorSymbolSet(library_functions=("库函数",)), "library_function_color", "#708090"),
    ),
)
def test_code_highlighter_uses_independent_project_symbol_colors(
    qapp, text, symbols, setting_name, expected
):
    editor = CodeEditor()
    editor.set_project_symbols(symbols)
    editor.apply_editor_settings(EditorSettings(**{setting_name: expected}))
    editor.setPlainText(text)
    editor.highlighter.rehighlight()
    qapp.processEvents()

    assert _format_color(editor, text) == expected
    editor.stop_deferred_updates()
    editor.close()


def test_constant_highlight_requires_hash_prefix(qapp):
    """常量颜色只应用到完整的井号引用，裸常量名不应伪装成合法引用。"""
    editor = CodeEditor()
    editor.set_project_symbols(EditorSymbolSet(constants=("换行符",)))
    editor.apply_editor_settings(EditorSettings(constant_color="#123456"))
    editor.setPlainText("#换行符 换行符")
    editor.highlighter.rehighlight()
    qapp.processEvents()

    assert _format_color(editor, editor.toPlainText(), 0) == "#123456"
    assert _format_color(editor, editor.toPlainText(), 1) == "#123456"
    assert _format_color(editor, editor.toPlainText(), len("#换行符 ")) != "#123456"
    editor.stop_deferred_updates()
    editor.close()


def test_string_and_comment_colors_override_symbols(qapp):
    editor = CodeEditor()
    editor.set_project_symbols(EditorSymbolSet(user_functions=("我的函数",)))
    editor.apply_editor_settings(EditorSettings(
        user_function_color="#102030",
        string_color="#405060",
        comment_color="#708090",
    ))
    editor.setPlainText('"我的函数" // 我的函数')
    editor.highlighter.rehighlight()
    qapp.processEvents()

    assert _format_color(editor, editor.toPlainText(), 1) == "#405060"
    assert _format_color(editor, editor.toPlainText(), editor.toPlainText().rfind("我的函数")) == "#708090"
    editor.stop_deferred_updates()
    editor.close()


def test_project_symbol_does_not_highlight_inside_longer_chinese_identifier(qapp):
    editor = CodeEditor()
    editor.set_project_symbols(EditorSymbolSet(local_variables=("计数",)))
    editor.apply_editor_settings(EditorSettings(local_variable_color="#102030"))
    editor.setPlainText("总计数值")
    editor.highlighter.rehighlight()
    qapp.processEvents()

    assert _format_color(editor, editor.toPlainText(), 1) == editor.editor_settings.text_color
    editor.stop_deferred_updates()
    editor.close()


def test_collect_editor_symbols_respects_routine_scope():
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.global_variables.append(Variable(name="全局值"))
    assembly.type_definitions.append(TypeDefinition(
        name="用户类型",
        members=[Variable(name="成员值")],
    ))
    first = assembly.subroutines[0]
    first.name = "函数一"
    first.parameters.append(Parameter(name="参数一", type=DataType("整数型")))
    first.variables.append(Variable(name="局部一"))
    second = Subroutine(name="函数二", variables=[Variable(name="局部二")])
    assembly.subroutines.append(second)

    symbols = collect_editor_symbols(document.program, routine_ids=(first.id,))

    assert symbols.user_functions == ("函数一", "函数二")
    assert symbols.user_types == ("用户类型",)
    assert symbols.parameters == ("参数一",)
    assert symbols.local_variables == ("局部一",)
    assert symbols.global_variables == ("全局值",)
    assert symbols.member_variables == ("成员值",)


def test_main_window_tools_menu_exposes_options_and_updates_open_pages(qapp, monkeypatch):
    backend = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "SuLangTests", "EditorOptions")
    backend.clear()
    monkeypatch.setattr(
        "ui.main_window.EditorSettingsStore",
        lambda: EditorSettingsStore(backend),
    )
    window = MainWindow()
    tools_menu = next(
        action.menu()
        for action in window.menuBar().actions()
        if action.text().startswith("工具")
    )
    assert window.options_action in tools_menu.actions()

    window.document = ProjectDocument.create_default()
    code_file = window.document.program.code_files[0]
    page = window._create_code_page(code_file.id)
    updated = EditorSettings(font_size=16, flow_line_style="dash", auto_completion=False)
    window.apply_editor_settings(updated)

    assert page.source_editor.editor_settings == updated
    assert all(block.body.editor_settings == updated for block in page.structured.blocks.values())
    assert EditorSettingsStore(backend).load() == updated
    window.close()
    backend.clear()
