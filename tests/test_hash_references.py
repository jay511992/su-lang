from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLineEdit

from compiler.cpp_generator import CppGenerator
from model.ast import Constant, Statement, TypeDefinition
from model.editor_symbols import collect_editor_symbols
from model.project_templates import create_project
from model.resources import ProjectResource
from modules.call_validation import (
    ValueType,
    _FunctionResolver,
    _infer_expression_type,
    _library_symbols,
)
from state.document import ProjectDocument
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.completion import (
    PROJECT_CONSTANT_CATEGORY,
    PROJECT_RESOURCE_CATEGORY,
    SUPPORT_LIBRARY_CONSTANT_CATEGORY,
    SmartCompleter,
    configure_line_edit_completion,
    constant_completion_context,
)


def make_program():
    program = create_project("console", name="井号引用测试")
    program.resources = [
        ProjectResource(name="图片1", resource_id="2000", path="a.bmp"),
        ProjectResource(name="应用图标", resource_id="APP_ICON", path="a.ico"),
    ]
    program.constants = [
        Constant(name="最大数量", value="100", is_public=True, remark="数组上限"),
        Constant(name="内部标记", value="1"),
    ]
    program.assemblies[0].type_definitions = [TypeDefinition(name="自定义类型")]
    return program


def test_resource_hash_aliases_are_replaced_without_touching_literals():
    program = make_program()
    startup = program.assemblies[0].subroutines[0]
    startup.statements = [
        Statement(text='打印输出（#图片1）'),
        Statement(text='打印输出（#APP_ICON）'),
        Statement(text='打印输出（“#图片1”）'),
    ]

    generated = CppGenerator().generate(program)
    source = next(item.content for item in generated.files if item.relative_path.endswith(".cpp"))

    assert "std::cout << 2000" in source
    assert "std::cout << APP_ICON" in source
    assert 'std::cout << "#图片1"' in source


def test_resource_symbols_are_available_to_editor_and_call_validation():
    program = make_program()
    symbols = collect_editor_symbols(program)
    assert symbols.resources == ("图片1", "2000", "应用图标", "APP_ICON")
    assert symbols.constants == ("最大数量", "内部标记")

    resolver = _FunctionResolver()
    _resolver, constant_types = _library_symbols(program, None)
    inferred = _infer_expression_type("#图片1", resolver, {}, constant_types)
    assert inferred == ValueType("整数型")
    text = "打印输出（#图片"
    assert constant_completion_context(text, len(text)) == ("图片", text.index("图片"), len(text))
    assert constant_completion_context("#200", 4) == ("200", 1, 4)
    assert PROJECT_RESOURCE_CATEGORY == "项目资源"
    entries = CodePage._symbol_completion_entries(symbols, program=program)
    resource_entries = [item for item in entries if item[2] == PROJECT_RESOURCE_CATEGORY]
    assert {item[0] for item in resource_entries} == {"图片1", "2000", "应用图标", "APP_ICON"}
    constant_entries = [item for item in entries if item[2] == PROJECT_CONSTANT_CATEGORY]
    assert {item[0] for item in constant_entries} == {"最大数量", "内部标记"}
    assert "值：100" in next(
        item[9] for item in constant_entries if item[0] == "最大数量"
    )
    type_entries = [item for item in entries if item[2] == "类型"]
    assert {item[0] for item in type_entries} == {"自定义类型"}


def test_embedded_c_markers_are_not_resource_symbols():
    program = create_project("console", name="嵌入标记")
    program.resources = [ProjectResource(name="嵌入C开始", resource_id="2000")]
    assert collect_editor_symbols(program).resources == ("2000",)


def test_project_constant_stays_colored_when_source_mode_loads(qtbot):
    program = make_program()
    routine = program.assemblies[0].subroutines[0]
    routine.statements = [Statement(text="打印输出 (#最大数量)")]
    page = CodePage(ProjectDocument(program), routine.id, defer_source_load=True)
    qtbot.addWidget(page)
    try:
        page.set_mode("e_source")
        editor = page.source_editor
        block = editor.document().findBlock(editor.toPlainText().index("#最大数量"))
        start = block.text().index("#最大数量")
        assert any(item.start == start and item.length == len("#最大数量")
                   and item.format.foreground() == editor.highlighter.constant_format.foreground()
                   for item in block.layout().formats())
    finally:
        page.shutdown()


def test_code_editor_hash_query_lists_only_constants_and_resources(qtbot):
    program = make_program()
    symbols = collect_editor_symbols(program)
    editor = CodeEditor()
    qtbot.addWidget(editor)
    entries = CodePage._symbol_completion_entries(symbols, program=program)
    entries.append(("真", "真", SUPPORT_LIBRARY_CONSTANT_CATEGORY, "逻辑常量"))
    editor.set_completion_entries(entries)
    editor.resize(800, 300)
    editor.show()
    editor.setFocus()
    qtbot.keyClicks(editor, "#")
    qtbot.wait(20)

    model = editor._completer.proxy_model
    categories = {
        model.index(row, 0).data(Qt.ItemDataRole.UserRole + 1)
        for row in range(model.rowCount())
    }
    names = {model.index(row, 0).data() for row in range(model.rowCount())}
    assert SUPPORT_LIBRARY_CONSTANT_CATEGORY in categories
    assert PROJECT_CONSTANT_CATEGORY in categories
    assert PROJECT_RESOURCE_CATEGORY in categories
    assert "类型" not in categories
    assert "自定义类型" not in names
    assert "真" in names
    assert {"图片1", "2000", "应用图标", "APP_ICON"}.issubset(names)

    editor._completer.set_completion_query("自定义", excluded_categories=(PROJECT_RESOURCE_CATEGORY, SUPPORT_LIBRARY_CONSTANT_CATEGORY))
    assert "自定义类型" in {
        editor._completer.completionModel().index(row, 0).data()
        for row in range(editor._completer.completionModel().rowCount())
    }


def test_completion_pages_sorted_results_and_resets_on_query(qtbot):
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = SmartCompleter(editor)
    completer.setWidget(editor)
    entries = [(f"候选{i:03}", f"候选{i:03}", PROJECT_RESOURCE_CATEGORY, "") for i in range(124, -1, -1)]
    completer.set_completion_entries(entries)
    completer.set_completion_query("", only_categories=(PROJECT_RESOURCE_CATEGORY,))
    model = completer.completionModel()
    assert completer.proxy_model.rowCount() == 125
    assert model.rowCount() == 50
    assert model.index(0, 0).data() == "候选000"
    assert model.index(49, 0).data() == "候选049"

    editor.resize(480, 40)
    editor.show()
    editor.setFocus()
    completer.complete(editor.cursorRect())
    scroll_bar = completer.popup().verticalScrollBar()
    qtbot.waitUntil(lambda: scroll_bar.maximum() > 0)
    previous_maximum = scroll_bar.maximum()
    scroll_bar.setValue(scroll_bar.maximum())
    assert model.rowCount() == 100
    qtbot.waitUntil(lambda: scroll_bar.maximum() > previous_maximum)
    scroll_bar.setValue(scroll_bar.maximum())
    assert model.rowCount() == 125
    assert model.index(100, 0).data() == "候选100"
    assert model.index(124, 0).data() == "候选124"

    completer.set_completion_query("候选12", only_categories=(PROJECT_RESOURCE_CATEGORY,))
    assert model.rowCount() == 5
    assert completer.page_model.limit == 50

    completer.set_completion_entries(entries[:60])
    completer.set_completion_query("", only_categories=(PROJECT_RESOURCE_CATEGORY,))
    assert model.rowCount() == 50
    assert completer.proxy_model.rowCount() == 60


def test_line_edit_hash_completion_excludes_types_and_inserts_resource(qtbot):
    editor = QLineEdit()
    qtbot.addWidget(editor)
    completer = configure_line_edit_completion(editor)
    completer.set_completion_entries([
        ("图片1", "图片1", PROJECT_RESOURCE_CATEGORY, ""),
        ("真", "真", SUPPORT_LIBRARY_CONSTANT_CATEGORY, ""),
        ("自定义类型", "自定义类型", "类型", ""),
    ])
    editor.show()
    editor.setFocus()
    qtbot.keyClicks(editor, "#")
    qtbot.wait(20)
    model = completer.completionModel()
    assert {model.index(row, 0).data() for row in range(model.rowCount())} == {"图片1", "真"}
    completer.popup().setCurrentIndex(next(
        model.index(row, 0) for row in range(model.rowCount()) if model.index(row, 0).data() == "图片1"
    ))
    completer.accept_current_completion()
    assert editor.text() == "#图片1"


def test_code_editor_accepts_resource_from_later_completion_page(qtbot):
    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.set_completion_entries([
        (f"图片{i:03}", f"图片{i:03}", PROJECT_RESOURCE_CATEGORY, "")
        for i in range(125)
    ])
    editor.show()
    editor.setFocus()
    qtbot.keyClicks(editor, "#")
    completer = editor._completer
    completer.load_next_page()
    completer.load_next_page()
    index = completer.completionModel().index(110, 0)
    assert index.data() == "图片110"
    editor._insert_completion_item(index)
    assert editor.toPlainText() == "#图片110"
