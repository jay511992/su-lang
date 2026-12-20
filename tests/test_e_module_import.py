"""易模块解包结果并入当前项目的回归。"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from model.ast import (
    Assembly,
    CodeFile,
    Constant,
    DataType,
    Program,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.project_templates import create_project
from services.e_module_import import EModuleImportError, merge_e_module
from services.e_project_import import EProjectConversion
from state.document import ProjectDocument
from storage.source_serializer import SourceSerializer


def _module_program(*, include_startup: bool = False) -> Program:
    assembly = Assembly(name="模块程序集", subroutines=[
        Subroutine(name="取模块文本", is_public=True),
    ])
    if include_startup:
        assembly.subroutines.insert(0, Subroutine(name="_启动子程序"))
    program = Program(name="文本模块")
    program.assemblies.append(assembly)
    program.code_files.append(CodeFile(
        name="模块程序集",
        relative_path="模块程序集.su",
        assembly_ids=[assembly.id],
    ))
    return program


def test_disabled_nested_conditions_preserve_outer_tail_and_indent(tmp_path):
    module = _module_program()
    lines = [
        ".如果真 (真)", "    .' 如果真 ( ≥ 2)", "        .' 如果 ( ≠ 0)",
        "            ' 保留", "        .否则", "        .如果结束",
        "    .如果真结束", ".如果真结束",
    ]
    module.assemblies[0].subroutines[0].statements = [Statement(text=line) for line in lines]
    result = merge_e_module(create_project("blank", "主项目"), EProjectConversion(program=module), "测试", tmp_path)
    assert any("取模块文本（3）" in message for message in result.warnings)
    expected = lines[:4] + ["        ' .否则", "        ' .如果结束", "    ' .如果真结束", ".如果真结束"]
    project = ProjectDocument(result.program).save(tmp_path / "demo.suproj")
    reopened = ProjectDocument.load(project)
    assert not reopened.load_diagnostics
    assert [s.text for s in reopened.program.assemblies[1].subroutines[0].statements] == expected


@pytest.mark.parametrize("lines", [
    [".否则", ".如果结束"],
    [".' 如果 (真)", ".否则"],
    [".' 如果 (真)", ".否则", "    返回 ()", ".如果结束"],
    [".' 如果真 (真)", "    .如果真结束"],
    [".' 如果真 (真)", ".如果结束"],
    [".' 如果真 (真)", "    .如果真 (真)", "    .如果真结束", ".如果真结束"],
])
def test_ambiguous_module_conditions_remain_for_validation(lines):
    from services.e_module_flow import repair_disabled_conditions

    routine = Subroutine(statements=[Statement(text=line) for line in lines])
    warnings = []
    repair_disabled_conditions(Assembly(subroutines=[routine]), warnings)
    assert not warnings
    assert [s.text for s in routine.statements] == lines


def test_merge_module_adds_code_reference_and_source(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    conversion = EProjectConversion(program=_module_program())

    result = merge_e_module(project, conversion, "文本模块", tmp_path)

    assert result.reference.kind == "module_library"
    assert result.reference.path == "modules/文本模块"
    assert result.reference.module_id == "e-module-文本模块"
    assert result.reference in result.program.module_references
    assert [item.name for item in result.program.assemblies] == ["MainAssembly", "模块程序集"]
    imported = next(
        item for item in result.program.code_files if item.id in result.code_file_ids
    )
    assert imported.relative_path == "modules/文本模块/模块程序集.su"
    assert len(result.files) == 1
    relative, source = result.files[0]
    assert relative == "modules/文本模块/模块程序集.su"
    assert ".子程序 取模块文本" in source
    assert result.code_file_ids == [imported.id]


def test_merge_module_skips_startup_entry(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    conversion = EProjectConversion(program=_module_program(include_startup=True))
    conversion.program.assemblies[0].subroutines.append(Subroutine(name="_startup"))

    result = merge_e_module(project, conversion, "带启动模块", tmp_path)

    assert [item.name for item in result.program.assemblies[0].subroutines] == ["_启动子程序"]
    names = [item.name for item in result.program.assemblies[1].subroutines]
    assert names == ["取模块文本", "_startup"]
    assert any("模块启动入口" in line for line in result.warnings)


def test_merge_module_rebuilds_ids_and_round_trips_source(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    conversion = EProjectConversion(program=_module_program())
    original_assembly_id = conversion.program.assemblies[0].id

    result = merge_e_module(project, conversion, "文本模块", tmp_path)

    assert result.program.assemblies[1].id != original_assembly_id
    source = result.files[0][1]
    parsed = SourceSerializer().deserialize(source)
    assert [item.name for item in parsed.assemblies] == ["模块程序集"]


def test_module_assemblies_are_grouped_under_reference_not_class_modules(tmp_path: Path) -> None:
    from ui.solution_tree import build_modern_solution_tree

    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=_module_program()),
        "文本模块",
        tmp_path,
    )
    module_ids = result.program.metadata["module_assembly_ids"]
    imported_ids = module_ids[result.reference.module_id]
    assert imported_ids == [item.id for item in result.program.assemblies if item.name == "模块程序集"]

    tree = build_modern_solution_tree(result.program)
    classes = next(node for node in tree.children if node.kind == "classes_root")
    assert all(module_id not in {item.node_id for item in classes.children} for module_id in imported_ids)

    modules = next(node for node in tree.children if node.kind == "modules_root")
    reference = next(node for node in modules.children if node.node_id == result.reference.id)
    assert reference.label == result.reference.name
    assert reference.children == []


def test_module_constants_stay_under_module_reference(tmp_path: Path) -> None:
    """模块常量只挂在模块引用下，不进入工程常量表。"""
    from ui.solution_tree import build_modern_solution_tree

    program = _module_program()
    program.constants.append(Constant(name="模块常量", value="42"))
    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=program),
        "文本模块",
        tmp_path,
    )
    constant_ids = result.program.metadata["module_constant_ids"][result.reference.module_id]
    assert len(constant_ids) == 1

    tree = build_modern_solution_tree(result.program)
    constants_root = next(node for node in tree.children if node.kind == "constants_root")
    assert constants_root.children == []
    modules = next(node for node in tree.children if node.kind == "modules_root")
    reference = next(node for node in modules.children if node.node_id == result.reference.id)
    assert reference.children == []
    assert [item.name for item in result.program.constants if item.id in constant_ids] == ["模块常量"]


def test_constant_table_nodes_open_lists_without_tree_children(qtbot, tmp_path: Path) -> None:
    """工程常量打开可编辑表格，模块常量保持只读列表。"""
    from ui.code_page import CodePage
    from ui.constant_table_page import ConstantTablePage
    from ui.main_window import MainWindow

    project = create_project("blank", "主项目")
    project.constants.append(Constant(name="工程常量", value="9", is_public=True))
    module = _module_program()
    module.constants.append(Constant(name="模块常量", value="42"))
    result = merge_e_module(
        project,
        EProjectConversion(program=module),
        "常量模块",
        tmp_path,
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document.replace_program(result.program, "test")
    page = window.support_library_page

    window._on_node_selected("constants_root", result.program.id)
    constant_page = window.code_tabs.currentWidget()
    assert isinstance(constant_page, ConstantTablePage)
    assert window.editor_stack.currentWidget() is window.code_tabs
    assert window.code_tabs.tabText(window.code_tabs.currentIndex()) == "常量表"
    assert window.property_panel.title.text() == "常量表"
    assert window.property_panel.table.item(0, 0).text() == "范围"
    assert window.property_panel.table.item(1, 1).text() == "1"
    assert constant_page.model.rowCount() == 1
    assert constant_page.model.index(0, 0).data() == "工程常量"
    assert constant_page.model.index(0, 1).data() == "9"
    assert "支持库信息" in page.browser.toPlainText()

    window._on_node_selected("module_constants", result.reference.id)
    model = page.detail_tables.currentWidget().model()
    assert model.rowCount() == 1
    assert model.index(0, 0).data() == "模块常量"
    assert "模块常量" in window.code_tabs.tabText(window.code_tabs.currentIndex())
    assert not any(
        isinstance(window.code_tabs.widget(index), CodePage)
        for index in range(window.code_tabs.count())
    )
    window.close()


def test_constant_name_enter_is_single_local_transaction(qtbot, monkeypatch) -> None:
    from ui.constant_table_page import ConstantTablePage

    document = ProjectDocument.create_default()
    document.program.constants = [Constant(name="常量甲", value="1")]
    page = ConstantTablePage(document)
    qtbot.addWidget(page)
    page.show()
    qtbot.waitExposed(page)

    def fail(*_args, **_kwargs):
        pytest.fail("常量单元格不应提交整个项目")

    monkeypatch.setattr(document, "commit", fail)
    assert page.model.setData(page.model.index(0, 1), "2")
    assert page.table.edit_from_end(page.model.index(0, 0))
    editor = page.table.cell_delegate.active_editor
    editor.setText("新常量")
    qtbot.keyClick(editor, Qt.Key.Key_Return)

    assert [(item.name, item.value) for item in document.program.constants] == [("新常量", "2"), ("", "")]
    assert len(document.history.past) == 2
    assert page.table.currentIndex().row() == 1
    assert page.table.cell_delegate.active_editor is not None
    assert page.table.submit()
    assert document.undo()
    assert [(item.name, item.value) for item in document.program.constants] == [("常量甲", "2")]


def test_project_constant_table_edits_only_project_constants(qtbot, tmp_path: Path) -> None:
    """工程常量表格支持改名、改值、增删行，模块常量保持只读。"""
    from ui.constant_table_page import ConstantTablePage
    from ui.main_window import MainWindow

    project = create_project("blank", "主项目")
    project.constants.append(Constant(name="工程常量", value="9", is_public=True))
    module = _module_program()
    module.constants.append(Constant(name="模块常量", value="42"))
    result = merge_e_module(
        project,
        EProjectConversion(program=module),
        "常量模块",
        tmp_path,
    )
    module_constant = next(
        item for item in result.program.constants if item.name == "模块常量"
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document.replace_program(result.program, "test")
    window._on_node_selected("constants_root", result.program.id)
    page = window.code_tabs.currentWidget()
    assert isinstance(page, ConstantTablePage)
    model = page.model
    assert model.rowCount() == 1

    assert model.setData(model.index(0, 0), "工程常量2")
    assert model.setData(model.index(0, 1), "10")
    assert model.setData(
        model.index(0, 2), Qt.CheckState.Unchecked,
        Qt.ItemDataRole.CheckStateRole,
    )
    edited = next(item for item in window.document.program.constants if item.name == "工程常量2")
    assert edited.value == "10"
    assert not edited.is_public
    assert module_constant.value == "42"
    assert module_constant.is_public is False
    copied = model.serialize_rows([0])
    assert '.常量 工程常量2, "10"' in copied
    assert "模块常量" not in copied

    inserted_id = model.insert_row(1)
    assert inserted_id
    assert model.rowCount() == 2
    assert any(item.id == inserted_id for item in window.document.program.constants)

    inserted_row = next(
        row for row in range(model.rowCount()) if model.node_id(row) == inserted_id
    )
    assert model.delete_rows([inserted_row])
    assert model.rowCount() == 1
    assert not any(item.id == inserted_id for item in window.document.program.constants)
    assert any(item.id == module_constant.id for item in window.document.program.constants)

    pasted = model.paste_source_rows(1, '.常量 粘贴常量, "abc", 公开')
    assert pasted
    assert model.rowCount() == 2
    pasted_constant = next(
        item for item in window.document.program.constants if item.name == "粘贴常量"
    )
    assert pasted_constant.value == "abc"
    assert pasted_constant.is_public
    assert model.index(1, 0).data() == "粘贴常量"
    window.close()


def test_constants_property_count_excludes_module_constants(qtbot, tmp_path: Path) -> None:
    """右侧属性栏的工程常量数量只统计工程常量，不把模块常量算进去。"""
    from ui.panels import PropertyPanel

    project = create_project("blank", "主项目")
    project.constants.append(Constant(name="工程常量", value="9", is_public=True))
    module = _module_program()
    module.constants.append(Constant(name="模块常量", value="42"))
    result = merge_e_module(
        project,
        EProjectConversion(program=module),
        "常量模块",
        tmp_path,
    )

    panel = PropertyPanel()
    qtbot.addWidget(panel)
    panel.show_node(result.program, "constants_root", result.program.id)

    assert panel.table.item(0, 0).text() == "数量"
    assert panel.table.item(0, 1).text() == "1"


def test_module_function_selection_shows_declarations_without_code(qtbot, tmp_path: Path) -> None:
    """点击模块函数只显示签名和参数，不创建模块源码页。"""
    from ui.code_page import CodePage
    from ui.main_window import MainWindow

    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=_module_program()),
        "文本模块",
        tmp_path,
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document.replace_program(result.program, "test")
    routine = next(item for item in result.program.all_subroutines() if item.name == "取模块文本")
    before = [
        window.code_tabs.widget(index)
        for index in range(window.code_tabs.count())
        if isinstance(window.code_tabs.widget(index), CodePage)
    ]

    window._on_node_selected("module_subroutine", routine.id)

    assert window.code_tabs.currentWidget() is window.support_library_page
    after = [
        window.code_tabs.widget(index)
        for index in range(window.code_tabs.count())
        if isinstance(window.code_tabs.widget(index), CodePage)
    ]
    assert after == before
    tabs = window.support_library_page.detail_tables
    assert tabs.tabText(1) == "参数"
    model = tabs.widget(0).model()
    values = [model.index(row, 0).data() for row in range(model.rowCount())]
    assert "取模块文本" in values
    window.close()


def test_module_double_click_opens_structure_and_readonly_code(qtbot, tmp_path: Path, monkeypatch) -> None:
    from ui.main_window import MainWindow
    from ui.module_code_view_dialog import ModuleCodeViewDialog
    from ui.structured_editor import StructuredCodeEditor

    program = _module_program()
    program.assemblies[0].subroutines[0].variables.append(Variable(name="模块局部变量"))
    program.assemblies[0].subroutines[0].statements.append(Statement(text='返回 ("模块")'))
    program.assemblies[0].subroutines.append(Subroutine(name="其他函数"))
    program.constants.append(Constant(name="模块常量", value="42"))
    program.constants.append(Constant(name="另一个常量", value="43"))
    program.metadata["dll_commands"] = [
        {"name": "模块DLL命令", "library": "test.dll", "function": "Test"},
    ]
    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=program),
        "文本模块",
        tmp_path,
    )
    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window.document = ProjectDocument(result.program)
    window.refresh_project_tree()
    before = window.code_tabs.currentWidget()
    monkeypatch.setattr(window, "_manifest_for_reference", lambda _reference: pytest.fail("不应读取源码模块清单"))

    project_item = window.project_panel._nodes[("module_reference", result.reference.id)]
    window.project_tree.setCurrentItem(project_item)
    assert not window.findChildren(ModuleCodeViewDialog)
    window.project_tree.itemDoubleClicked.emit(project_item, 0)

    viewer, = window.findChildren(ModuleCodeViewDialog)
    assert window.code_tabs.currentWidget() is before
    assert viewer.windowTitle() == "模块查看"
    module_item = viewer.tree.topLevelItem(0)
    assembly_item = module_item.child(0)
    assert module_item.text(0) == "文本模块"
    assert assembly_item.text(0) == "模块程序集"
    assert assembly_item.icon(0).cacheKey() == viewer.tree.icons.icon("assembly").cacheKey()
    assert viewer.tree.currentItem() is module_item
    assert "程序集 1 项" in viewer._header.text()
    assert "常量 2 项" in viewer._header.text()
    assert viewer._structured is None
    viewer.tree.setCurrentItem(assembly_item)
    assert viewer._structured is None
    assert "函数 2 项" in viewer._header.text()
    assert viewer.tables.count() == 0

    assert assembly_item.childCount() == 0
    viewer.tree.itemActivated.emit(assembly_item, 0)
    assert assembly_item.childCount() == 2
    routine_item = assembly_item.child(0)
    assert routine_item.text(0) == "取模块文本"
    assert routine_item.icon(0).cacheKey() == viewer.tree.icons.icon("subroutine").cacheKey()
    viewer.tree.setCurrentItem(routine_item)
    preview = viewer._views.currentWidget()
    assert isinstance(preview, StructuredCodeEditor)
    block, = preview.blocks.values()
    assert preview.shared_line_number_area.isHidden()
    assert not block.body.flow_folding_enabled()
    declaration = block.tables["declaration"].model().index(0, 0)
    assert declaration.data() == "取模块文本"
    assert not declaration.flags() & Qt.ItemFlag.ItemIsEditable
    assert not declaration.model().setData(declaration, "修改模块")
    qtbot.keyClick(block.tables["declaration"], Qt.Key.Key_Delete)
    assert declaration.data() == "取模块文本"
    assert block.tables["variables"].model().index(0, 0).data() == "模块局部变量"
    assert block.body.table_mode_enabled and block.body.isReadOnly()
    assert block.body.document().firstBlock().layout().formats()
    assert not preview.grab().isNull()
    viewer.tree.setCurrentItem(module_item.child(1))
    assert viewer.tables.tabText(0) == "常量"
    constants_table = viewer.tables.widget(0)
    assert constants_table.model().index(0, 1).data() == "42"
    assert constants_table.model().rowCount() == 2
    dll_item = module_item.child(2)
    assert dll_item.text(0) == "DLL命令"
    viewer.tree.setCurrentItem(dll_item)
    assert viewer.tables.widget(0) is constants_table
    assert viewer.tables.widget(0).model().index(0, 2).data() == "test.dll"
    viewer.tree.setCurrentItem(assembly_item)
    assert viewer._structured is None and viewer.tables.count() == 0
    viewer.close()
    window.close()


def test_module_candidates_respect_public_flag(tmp_path: Path) -> None:
    """模块来源的函数、常量和类型只有公开项进入候选。"""
    from model.editor_symbols import collect_editor_symbols
    from ui.code_page import CodePage

    module = _module_program()
    assembly = module.assemblies[0]
    assembly.subroutines.append(Subroutine(name="内部函数"))
    assembly.type_definitions.extend([
        TypeDefinition(name="公开类型", is_public=True),
        TypeDefinition(name="内部类型"),
    ])
    module.constants.extend([
        Constant(name="公开常量", value="1", is_public=True),
        Constant(name="内部常量", value="2"),
    ])
    project = create_project("blank", "主项目")
    project.assemblies.append(Assembly(
        name="主程序集",
        subroutines=[Subroutine(name="项目私有函数")],
    ))
    project.constants.append(Constant(name="项目私有常量", value="3"))
    result = merge_e_module(
        project,
        EProjectConversion(program=module),
        "候选模块",
        tmp_path,
    )

    entries = CodePage._symbol_completion_entries(
        collect_editor_symbols(result.program),
        program=result.program,
    )
    names = {entry[0] for entry in entries}

    assert {"取模块文本", "公开类型", "公开常量"} <= names
    assert not {"内部函数", "内部类型", "内部常量"} & names
    assert {"项目私有函数", "项目私有常量"} <= names


def test_merge_module_rejects_name_conflict(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    project.assemblies.append(Assembly(name="模块程序集"))
    conversion = EProjectConversion(program=_module_program())

    with pytest.raises(EModuleImportError, match="程序集与当前项目重名"):
        merge_e_module(project, conversion, "文本模块", tmp_path)


def test_merge_module_rejects_duplicate_subroutine(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    project.assemblies.append(Assembly(
        name="主程序集",
        subroutines=[Subroutine(name="取模块文本")],
    ))
    conversion = EProjectConversion(program=_module_program())

    with pytest.raises(EModuleImportError, match="子程序与当前项目重名"):
        merge_e_module(project, conversion, "文本模块", tmp_path)


def test_module_type_moves_into_project_declarations(tmp_path: Path) -> None:
    module = _module_program()
    module.assemblies[0].type_definitions.append(TypeDefinition(
        name="模块类型",
        members=[Variable(name="值", type=DataType("整数型"))],
    ))
    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=module),
        "类型模块",
        tmp_path,
    )

    assert any(
        item.name == "模块类型"
        for assembly in result.program.assemblies
        for item in assembly.type_definitions
    )
    assert not any(
        assembly.name == "模块程序集" and assembly.type_definitions
        for assembly in result.program.assemblies
    )

    project_file = tmp_path / "主项目.suproj"
    ProjectDocument(result.program).save(project_file)
    loaded = ProjectDocument.load(project_file).program
    assert any(
        item.name == "模块类型"
        for assembly in loaded.assemblies
        for item in assembly.type_definitions
    )


def test_module_constants_merge_and_survive_round_trip(tmp_path: Path) -> None:
    module = _module_program()
    module.constants.append(Constant(
        name="JSON_OK", value="0", is_public=True, remark="成功",
    ))
    result = merge_e_module(
        create_project("blank", "主项目"),
        EProjectConversion(program=module),
        "常量模块",
        tmp_path,
    )

    assert [(item.name, item.value, item.is_public) for item in result.program.constants] == [
        ("JSON_OK", "0", True)
    ]
    assert result.stats["constants"] == 1

    project_file = tmp_path / "主项目.suproj"
    ProjectDocument(result.program).save(project_file)
    loaded = ProjectDocument.load(project_file).program
    assert [(item.name, item.value, item.remark) for item in loaded.constants] == [
        ("JSON_OK", "0", "成功")
    ]


def test_merge_module_rejects_duplicate_constant(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    project.constants.append(Constant(name="JSON_OK", value="1"))
    module = _module_program()
    module.constants.append(Constant(name="JSON_OK", value="0"))

    with pytest.raises(EModuleImportError, match="常量与当前项目重名"):
        merge_e_module(project, EProjectConversion(program=module), "常量模块", tmp_path)


def test_merged_module_survives_project_round_trip(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    conversion = EProjectConversion(program=_module_program())

    result = merge_e_module(project, conversion, "文本模块", tmp_path)
    project_file = tmp_path / "主项目.suproj"
    ProjectDocument(result.program).save(project_file)

    loaded = ProjectDocument.load(project_file).program
    assert [item.name for item in loaded.assemblies] == ["MainAssembly", "模块程序集"]
    assert [item.name for item in loaded.assemblies[1].subroutines] == ["取模块文本"]
    assert loaded.module_references[0].path == "modules/文本模块"


def test_merge_module_keeps_existing_program_copy_untouched(tmp_path: Path) -> None:
    project = create_project("blank", "主项目")
    before = project.to_dict()
    conversion = EProjectConversion(program=_module_program())

    merge_e_module(project, conversion, "文本模块", tmp_path)

    assert project.to_dict() == before
