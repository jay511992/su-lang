import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor, QTextOption
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QPlainTextEdit

from model.ast import DataType, Parameter, Subroutine, TypeDefinition, Variable
from model.editor_settings import EditorSettings
from model.editor_symbols import EditorSymbolSet, collect_editor_symbols
from state.document import ProjectDocument
from storage.editor_settings import EditorSettingsStore
from ui.code_editor import CodeEditor
from ui.main_window import MainWindow
from ui.options_dialog import EditorOptionsDialog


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
    assert settings.flow_line_style == "solid"
    assert settings.flow_line_color == "#ffb000"
    assert settings.cursor_width == 1
    assert settings.user_function_color == "#4fc1ff"
    assert settings.comment_color == "#abcdef"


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
    dialog.close()


def test_code_editor_applies_display_completion_and_flow_settings(qapp):
    editor = CodeEditor(show_flow_guides=True)
    editor.resize(620, 360)
    editor.show()
    editor.setPlainText(".如果（）\n    第一行\n    第二行\n结束如果（）")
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

    editor.setPlainText(".如果（）\n    第一行\n    第二行\n结束如果（）")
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
    assert editor.toPlainText().endswith(".结束如果（）\n")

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


def _format_color(editor: CodeEditor, text: str, offset: int = 0) -> str:
    """返回指定字符位置的高亮前景色。"""
    block = editor.document().firstBlock()
    for text_format in block.layout().formats():
        if text_format.start <= offset < text_format.start + text_format.length:
            return text_format.format.foreground().color().name()
    return editor.palette().text().color().name()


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
