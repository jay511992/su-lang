import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
)

from model.ast import (
    Assembly,
    DataType,
    Parameter,
    Program,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.project_templates import create_project
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor, TypeDefinitionEditor
from storage.source_identity import encode_index_value
from ui.declaration_file_page import DeclarationFilePage
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


def _parameter_table(qapp):
    routine = Subroutine(
        name="测试",
        parameters=[
            Parameter(name="参数1", type=DataType("文本型"), is_by_ref=True),
            Parameter(name="参数2", type=DataType("整数型"), is_array=True),
            Parameter(name="参数3", type=DataType("逻辑型")),
        ],
    )
    assembly = Assembly(name="程序集1", subroutines=[routine])
    document = ProjectDocument(Program(name="表格测试", assemblies=[assembly]))
    table = StructureTableView(
        StructureTableModel(SubroutineEditor(document, routine.id), "parameters")
    )
    table.show()
    qapp.processEvents()
    return document, routine.id, table


def _active_line_editor(table):
    editor = table.cell_delegate.active_editor
    assert editor is not None
    return table.cell_delegate._line_editor(editor)


def test_table_hides_manifest_identity_placeholder_names(qapp):
    """源码未恢复时，表格不能把清单内部指纹当成用户名称显示。"""
    placeholder = encode_index_value("a" * 64)
    routine = Subroutine(name="测试", parameters=[Parameter(name=placeholder)])
    document = ProjectDocument(Program(name="表格测试", assemblies=[Assembly(name="程序集1", subroutines=[routine])]))
    model = StructureTableModel(SubroutineEditor(document, routine.id), "parameters")

    name_index = model.index(0, 0)

    assert model.data(name_index, Qt.ItemDataRole.DisplayRole) == ""
    assert model.data(name_index, Qt.ItemDataRole.ToolTipRole) == ""


def test_table_add_row_edits_default_name_at_end_without_row_selection(qapp):
    """新建参数或变量后应续写默认名称，不应留下整行选择。"""
    document, routine_id, table = _parameter_table(qapp)

    table.add_row()
    qapp.processEvents()

    line_editor = _active_line_editor(table)
    expected = document.get_subroutine(routine_id).parameters[-1].name
    assert line_editor.text() == expected
    assert line_editor.cursorPosition() == len(expected)
    assert not line_editor.hasSelectedText()
    assert table.selectedIndexes() == []
    table.close()


def test_table_enter_adds_blank_row_below_current_parameter(qapp):
    """参数表未打开编辑器时按回车，应在当前行下插入空名称行。"""
    document, routine_id, table = _parameter_table(qapp)
    table.setCurrentIndex(table.model().index(0, 0))
    table.setFocus()

    QTest.keyClick(table, Qt.Key.Key_Return)
    qapp.processEvents()

    parameters = document.get_subroutine(routine_id).parameters
    assert [item.name for item in parameters] == ["参数1", "", "参数2", "参数3"]
    assert parameters[1].type.name == ""
    assert table.currentIndex().row() == 1
    assert _active_line_editor(table).text() == ""
    assert table.selected_rows() == []
    table.close()


def test_table_enter_in_name_editor_adds_next_blank_parameter(qapp):
    """参数名称编辑器按回车，应提交当前行并继续编辑下一条空名称行。"""
    document, routine_id, table = _parameter_table(qapp)
    index = table.model().index(1, 0)
    assert table.edit_from_end(index)
    editor = _active_line_editor(table)

    QTest.keyClick(editor, Qt.Key.Key_Return)
    qapp.processEvents()

    parameters = document.get_subroutine(routine_id).parameters
    assert [item.name for item in parameters] == ["参数1", "参数2", "", "参数3"]
    assert parameters[2].type.name == ""
    assert table.currentIndex().row() == 2
    assert _active_line_editor(table).text() == ""
    table.close()


@pytest.mark.parametrize("section", ["parameters", "variables", "global_variables", "members"])
def test_consecutive_enter_keeps_multiple_unnamed_rows_editable(qapp, qtbot, section):
    """连续回车保留多条空声明，提交空名称时不弹出重复错误。"""
    routine = Subroutine(name="测试")
    definition = TypeDefinition(name="用户信息")
    assembly = Assembly(name="程序集1", subroutines=[routine], type_definitions=[definition])
    document = ProjectDocument(Program(name="空行录入", assemblies=[assembly]))
    if section == "members":
        commands = TypeDefinitionEditor(document, definition.id)
    elif section == "global_variables":
        commands = AssemblyEditor(document, assembly.id)
    else:
        commands = SubroutineEditor(document, routine.id)
    table = StructureTableView(StructureTableModel(commands, section))
    qtbot.addWidget(table)
    errors = []
    table.model().validation_failed.connect(errors.append)
    table.show()
    table.setFocus()
    qapp.processEvents()
    try:
        for expected_count in range(1, 4):
            target = _active_line_editor(table) if table.cell_delegate.active_editor is not None else table
            QTest.keyClick(target, Qt.Key.Key_Return)
            qapp.processEvents()
            assert table.model().rowCount() == expected_count
            assert table.currentIndex().row() == expected_count - 1
            assert table.currentIndex().column() == 0
            assert _active_line_editor(table).text() == ""
        assert table.submit()
        assert [(item.name, item.type.name) for item in getattr(commands.snapshot(), section)] == [
            ("", ""), ("", ""), ("", ""),
        ]
        assert errors == []
    finally:
        table.cell_delegate.cancel()


def test_type_name_enter_adds_only_one_blank_member(qapp):
    """数据类型名称按回车只新增成员，不应额外新增数据类型。"""
    program = create_project("console", "类型名称回车")
    program.assemblies[0].type_definitions = [TypeDefinition(name="用户信息")]
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()

    declaration = next(
        table for table in page.tables if table.model().section == "type_definitions"
    )
    assert declaration.edit_from_end(declaration.model().index(0, 0))
    QTest.keyClick(_active_line_editor(declaration), Qt.Key.Key_Return)
    qapp.processEvents()

    assert len(document.program.assemblies[0].type_definitions) == 1
    definition = document.program.assemblies[0].type_definitions[0]
    assert definition.kind == "struct"
    assert [(member.name, member.type.name) for member in definition.members] == [("", "")]
    member_table = next(
        table for table in page.tables
        if table.model().section == "members"
        and table.model().commands.node_id == definition.id
    )
    assert page.active_table() is member_table
    assert _active_line_editor(member_table).text() == ""
    page.shutdown()
    page.close()


def test_empty_type_table_enter_adds_blank_name_and_kind(qapp):
    """空数据类型表按回车后，名称和类别都保持为空并聚焦名称格。"""
    document = ProjectDocument(create_project("blank", "空数据类型回车"))
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    table = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    table.setFocus()

    QTest.keyClick(table, Qt.Key.Key_Return)
    qapp.processEvents()

    definition = document.program.assemblies[0].type_definitions[0]
    assert (definition.name, definition.kind) == ("", "")
    assert table.currentIndex().column() == 0
    assert _active_line_editor(table).text() == ""
    page.shutdown()
    page.close()


def test_member_name_enter_adds_next_blank_member(qapp):
    """数据类型成员名称按回车，应继续新增下一条空名称成员。"""
    program = create_project("console", "成员名称回车")
    program.assemblies[0].type_definitions = [
        TypeDefinition(name="用户信息", members=[Variable(name="编号")]),
    ]
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()

    member_table = next(
        table for table in page.tables if table.model().section == "members"
    )
    assert member_table.edit_from_end(member_table.model().index(0, 0))
    QTest.keyClick(_active_line_editor(member_table), Qt.Key.Key_Return)
    qapp.processEvents()

    members = document.program.assemblies[0].type_definitions[0].members
    assert [member.name for member in members] == ["编号", ""]
    assert members[1].type.name == ""
    assert member_table.currentIndex().row() == 1
    assert _active_line_editor(member_table).text() == ""
    page.shutdown()
    page.close()


@pytest.mark.parametrize("file_kind", ["globals", "types"])
def test_declaration_add_row_edits_name_at_end_without_row_selection(
    qapp, file_kind
):
    """新建全局变量或数据类型后直接编辑名称末尾。"""
    document = ProjectDocument(create_project("blank", f"新建{file_kind}"))
    code_file = document.code_file_for_kind(file_kind)
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()

    page.add_row()
    qapp.processEvents()

    table = page.active_table()
    assert table is not None
    line_editor = _active_line_editor(table)
    assert line_editor.cursorPosition() == len(line_editor.text())
    assert not line_editor.hasSelectedText()
    assert table.selectedIndexes() == []
    page.shutdown()
    page.close()


def test_declaration_add_member_edits_name_at_end_without_row_selection(qapp):
    """新建数据类型成员后直接编辑成员名称末尾。"""
    program = create_project("blank", "新建成员")
    program.assemblies.append(Assembly(name="程序集1"))
    program.assemblies[0].type_definitions.append(
        TypeDefinition(name="用户信息")
    )
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    type_table = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    type_table.setCurrentIndex(type_table.model().index(0, 0))
    page._set_active_table(type_table)

    page.add_member()
    qapp.processEvents()

    table = page.active_table()
    assert table is not None and table.model().section == "members"
    line_editor = _active_line_editor(table)
    assert line_editor.text() == "成员1"
    assert line_editor.cursorPosition() == len("成员1")
    assert not line_editor.hasSelectedText()
    assert table.selectedIndexes() == []
    page.shutdown()
    page.close()


def test_data_type_page_groups_each_declaration_with_its_members(qapp):
    """数据类型页应像函数块一样按“声明、成员”连续排列。"""
    program = create_project("console", "数据类型声明块")
    program.assemblies[0].type_definitions = [
        TypeDefinition(
            name="数据类型1",
            members=[Variable(name="成员1"), Variable(name="成员2")],
        ),
        TypeDefinition(
            name="数据类型2",
            members=[Variable(name="成员3")],
        ),
    ]
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()

    assert [table.model().section for table in page.tables] == [
        "type_definitions", "members", "type_definitions", "members",
    ]
    assert [page.tables[0].model().data(page.tables[0].model().index(0, 0))] == [
        "数据类型1"
    ]
    assert [
        page.tables[1].model().data(page.tables[1].model().index(row, 0))
        for row in range(page.tables[1].model().rowCount())
    ] == ["成员1", "成员2"]
    assert [page.tables[2].model().data(page.tables[2].model().index(0, 0))] == [
        "数据类型2"
    ]
    assert not any(
        label.text() in {"数据类型1", "数据类型2"}
        for label in page.findChildren(QLabel)
    )
    page.shutdown()
    page.close()


def test_data_type_declaration_block_delete_removes_whole_type(qapp):
    """删除数据类型声明行时应删除其完整声明块。"""
    program = create_project("console", "删除数据类型声明块")
    program.assemblies[0].type_definitions = [
        TypeDefinition(name="类型1", members=[Variable(name="成员1")]),
        TypeDefinition(name="类型2", members=[Variable(name="成员2")]),
    ]
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    declaration = page.tables[0]
    declaration.select_rows([0])

    declaration.delete_selected()
    qapp.processEvents()

    assert [
        definition.name for definition in document.program.assemblies[0].type_definitions
    ] == ["类型2"]
    assert [table.model().section for table in page.tables] == [
        "type_definitions", "members",
    ]
    assert page.tables[0].model().data(page.tables[0].model().index(0, 0)) == "类型2"
    page.shutdown()
    page.close()


def test_member_table_paste_full_type_source_adds_members_to_current_type(qapp):
    """成员表格粘贴完整数据类型源码时，应自动解析并加入当前类型。"""
    program = create_project("console", "成员表格粘贴代码")
    program.assemblies[0].type_definitions.append(TypeDefinition(name="用户信息"))
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()

    member_table = next(
        table for table in page.tables if table.model().section == "members"
    )
    member_table.setCurrentIndex(member_table.model().index(0, 0))
    QApplication.clipboard().setText(
        ".版本 2\n\n.数据类型 用户信息\n"
        ".成员 编号, 整数型\n.成员 启用, 逻辑型"
    )

    member_table.paste()
    qapp.processEvents()

    definition = document.program.assemblies[0].type_definitions[0]
    assert [(member.name, member.type.name) for member in definition.members] == [
        ("编号", "整数型"),
        ("启用", "逻辑型"),
    ]
    assert member_table.model().rowCount() == 2
    page.shutdown()
    page.close()


def test_resource_add_name_editor_uses_end_cursor(monkeypatch, qapp, tmp_path):
    """资源新增到当前行之后，并从默认名称末尾开始编辑。"""
    from model.resources import ProjectResource
    from ui.resource_editor import ResourceEditorPage

    source = tmp_path / "app.ico"
    source.write_bytes(b"icon")
    document = ProjectDocument(create_project("window", "新建资源"))
    first = ProjectResource(name="资源一", path="resources/first.ico", resource_id="2001")
    last = ProjectResource(name="资源三", path="resources/last.ico", resource_id="2003")
    document.program.resources = [first, last]
    document.path = tmp_path / "项目.suproject"
    document.path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        "ui.resource_editor.QFileDialog.getOpenFileName",
        lambda *_args, **_kwargs: (str(source), "资源文件 (*.ico *.bmp *.cur)"),
    )
    page = ResourceEditorPage(document)
    page.show()
    qapp.processEvents()
    page.select_resource(first.id)

    page.add_resource()
    qapp.processEvents()

    assert document.program.resources[0].id == first.id
    assert document.program.resources[2].id == last.id
    assert document.program.resources[1].name == "app"
    editor = next(
        child for child in page.table.findChildren(QLineEdit)
        if child.isVisible()
    )
    assert editor.cursorPosition() == len(editor.text())
    assert not editor.hasSelectedText()
    page.close()


def test_table_ctrl_a_selects_whole_rows_and_copy_exports_e_source(qapp):
    """Ctrl+A 选择全部结构行，复制结果为参数易源码。"""
    _document, _routine_id, table = _parameter_table(qapp)
    assert table.selectionBehavior() == QAbstractItemView.SelectionBehavior.SelectRows

    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    table.copy()

    assert table.selected_rows() == [0, 1, 2]
    assert QApplication.clipboard().text() == (
        ".参数 参数1, 文本型, 参考\n"
        ".参数 参数2, 整数型, 数组\n"
        ".参数 参数3, 逻辑型"
    )
    table.close()


def test_table_context_menu_contains_common_edit_commands(qapp):
    """表格右键菜单应提供常用编辑和代码块命令。"""
    _document, _routine_id, table = _parameter_table(qapp)
    menu = table.build_context_menu(
        table.visualRect(table.model().index(0, 0)).center()
    )
    labels = [action.text() for action in menu.actions()]
    assert "U.撤销\tCtrl+Z" in labels
    assert "C.复制\tCtrl+C" in labels
    assert "T.剪切\tCtrl+X" in labels
    assert "P.粘贴\tCtrl+V" in labels
    assert "F.全选\tCtrl+A" in labels
    assert "E.删除行\tF10" in labels
    assert "I.插入新行\tIns" in labels
    assert "K.编辑当前行\tShift+Enter" in labels
    assert "A.收缩" in labels
    assert "X.展开子程序" in labels
    assert "D.展开所有子程序" in labels
    submenus = {
        action.text() for action in menu.actions() if action.menu() is not None
    }
    assert "L.加到当前块首尾" in submenus
    assert "H.转换为 ->" in submenus
    assert "R.相对双击移动" in submenus
    menu.deleteLater()
    table.close()


@pytest.mark.parametrize(
    ("file_kind", "section", "new_label"),
    [
        ("globals", "global_variables", "N.新建全局变量\tCtrl+N"),
        ("types", "type_definitions", "N.新建数据类型\tCtrl+N"),
    ],
)
def test_declaration_file_context_menu_hides_code_only_commands(
    qapp, file_kind, section, new_label
):
    """独立声明文件只显示基础编辑命令，首项按声明类型命名。"""
    document = ProjectDocument(create_project("blank", "声明菜单测试"))
    code_file = document.code_file_for_kind(file_kind)
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    table = next(item for item in page.tables if item.model().section == section)

    menu = table.build_context_menu(table.viewport().rect().center())
    labels = [action.text() for action in menu.actions()]

    assert labels[0] == new_label
    assert "U.撤销\tCtrl+Z" in labels
    assert "K.编辑当前行\tShift+Enter" in labels
    assert "L.加到当前块首尾" not in labels
    assert "H.转换为 ->" not in labels
    assert "R.相对双击移动" not in labels
    assert "A.收缩" not in labels
    assert "X.展开子程序" not in labels
    assert "D.展开所有子程序" not in labels
    menu.deleteLater()
    page.shutdown()
    page.close()


def test_declaration_context_menu_new_action_uses_current_section(qapp):
    """数据类型成员表右键的新建命令应新增成员，而不是新增数据类型。"""
    document = ProjectDocument(create_project("console", "声明新增测试"))
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    type_table = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    type_menu = type_table.build_context_menu(type_table.viewport().rect().center())

    type_menu.actions()[0].trigger()
    qapp.processEvents()

    type_table = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    member_table = next(item for item in page.tables if item.model().section == "members")
    assert type_table.model().rowCount() == 1
    member_menu = member_table.build_context_menu(member_table.viewport().rect().center())
    assert member_menu.actions()[0].text() == "N.新建成员\tCtrl+N"

    member_menu.actions()[0].trigger()
    qapp.processEvents()

    type_table = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    member_table = next(item for item in page.tables if item.model().section == "members")
    assert type_table.model().rowCount() == 1
    assert member_table.model().rowCount() == 1
    type_menu.deleteLater()
    member_menu.deleteLater()
    page.shutdown()
    page.close()


def test_declaration_context_menu_inserts_after_current_row(qapp):
    """声明页右键新建应插入当前全局变量和成员的下一行。"""
    program = create_project("console", "声明插入测试")
    assembly = program.assemblies[0]
    first_global = Variable(name="全局一")
    last_global = Variable(name="全局三")
    definition = TypeDefinition(
        name="记录",
        members=[Variable(name="成员一"), Variable(name="成员三")],
    )
    assembly.global_variables = [first_global, last_global]
    assembly.type_definitions = [definition]
    document = ProjectDocument(program)

    globals_file = document.code_file_for_kind("globals")
    assert globals_file is not None
    globals_page = DeclarationFilePage(document, globals_file.id)
    globals_table = globals_page.tables[0]
    globals_table.setCurrentIndex(globals_table.model().index(0, 0))
    globals_menu = globals_table.build_context_menu(
        globals_table.visualRect(globals_table.model().index(0, 0)).center()
    )
    globals_menu.actions()[0].trigger()
    qapp.processEvents()
    assert document.program.assemblies[0].global_variables[0].id == first_global.id
    assert document.program.assemblies[0].global_variables[2].id == last_global.id

    types_file = document.code_file_for_kind("types")
    assert types_file is not None
    types_page = DeclarationFilePage(document, types_file.id)
    member_table = next(
        table for table in types_page.tables
        if table.model().section == "members"
    )
    member_table.setCurrentIndex(member_table.model().index(0, 0))
    member_menu = member_table.build_context_menu(
        member_table.visualRect(member_table.model().index(0, 0)).center()
    )
    member_menu.actions()[0].trigger()
    qapp.processEvents()
    members = document.program.assemblies[0].type_definitions[0].members
    assert members[0].name == "成员一"
    assert members[2].name == "成员三"

    globals_menu.deleteLater()
    member_menu.deleteLater()
    globals_page.shutdown()
    types_page.shutdown()
    globals_page.close()
    types_page.close()


def test_table_multi_row_cut_and_paste_each_use_one_history_entry(qapp):
    """多选剪切和易源码粘贴都应是单次文档事务。"""
    document, routine_id, table = _parameter_table(qapp)
    selection = table.selectionModel()
    for row in (0, 1):
        selection.select(
            table.model().index(row, 0),
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )

    table.cut()

    assert [item.name for item in document.get_subroutine(routine_id).parameters] == ["参数3"]
    assert len(document.history.past) == 1
    table.setCurrentIndex(table.model().index(0, 0))
    table.paste()
    assert [item.name for item in document.get_subroutine(routine_id).parameters] == [
        "参数1", "参数2", "参数3",
    ]
    assert len(document.history.past) == 2
    table.close()


def test_table_multi_row_cut_undo_restores_all_rows(qapp):
    """多行剪切应能通过一次文档撤销恢复全部声明。"""
    document, routine_id, table = _parameter_table(qapp)
    selected_ids = [table.model().node_id(row) for row in (0, 1)]
    table.select_node_ids(selected_ids)

    table.cut()
    assert document.undo()
    table.refresh_from_document()

    assert [item.name for item in document.get_subroutine(routine_id).parameters] == [
        "参数1", "参数2", "参数3",
    ]
    table.close()


def test_table_delete_key_removes_all_selected_rows(qapp):
    """Delete 和 Backspace 对非声明表执行整行删除。"""
    document, routine_id, table = _parameter_table(qapp)
    selection = table.selectionModel()
    for row in (1, 2):
        selection.select(
            table.model().index(row, 0),
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )
    table.setFocus()

    QTest.keyClick(table, Qt.Key.Key_Delete)

    assert [item.name for item in document.get_subroutine(routine_id).parameters] == ["参数1"]
    table.close()


def test_delete_middle_parameter_keeps_cursor_on_successor_row(qapp):
    """删除第二行参数后，光标应停在原第三行，而不是跳回第一行。"""
    document, routine_id, table = _parameter_table(qapp)
    table.setCurrentIndex(table.model().index(1, 0))
    table.selectionModel().select(
        table.model().index(1, 0),
        QItemSelectionModel.SelectionFlag.Select
        | QItemSelectionModel.SelectionFlag.Rows,
    )

    table.delete_selected()
    qapp.processEvents()

    assert [item.name for item in document.get_subroutine(routine_id).parameters] == [
        "参数1", "参数3",
    ]
    assert table.currentIndex().row() == 1
    assert table.currentIndex().data() == "参数3"
    assert table.selected_rows() == []
    table.close()


def test_table_tsv_paste_remains_compatible(qapp):
    """没有易源码指令的旧制表符内容继续按单元格矩阵粘贴。"""
    document, routine_id, table = _parameter_table(qapp)
    table.setCurrentIndex(table.model().index(0, 0))
    QApplication.clipboard().setText("新参数1\t文本型\n新参数2\t整数型")

    table.paste()

    parameters = document.get_subroutine(routine_id).parameters
    assert [(item.name, item.type.name) for item in parameters[:2]] == [
        ("新参数1", "文本型"),
        ("新参数2", "整数型"),
    ]
    table.close()


def test_active_cell_without_text_selection_copies_whole_source_row(qapp):
    """单元格处于编辑状态但未选中文字时，Ctrl+C 应复制整行易源码。"""
    _document, _routine_id, table = _parameter_table(qapp)
    index = table.model().index(0, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert editor is not None
    editor.deselect()
    editor.setCursorPosition(2)

    QTest.keyClick(editor, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)

    assert QApplication.clipboard().text() == ".参数 参数1, 文本型, 参考"
    assert table.cell_delegate.active_editor is None
    table.close()


def test_active_cell_ctrl_a_selects_all_table_rows(qapp):
    """单元格编辑状态下 Ctrl+A 仍应执行表格全选。"""
    _document, _routine_id, table = _parameter_table(qapp)
    index = table.model().index(0, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert editor is not None

    QTest.keyClick(editor, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)

    assert table.selected_rows() == [0, 1, 2]
    assert table.cell_delegate.active_editor is None
    table.close()


def test_active_cell_text_selection_only_copies_selected_text(qapp):
    """单元格内存在文本选区时，复制仍保持普通文本编辑语义。"""
    _document, _routine_id, table = _parameter_table(qapp)
    index = table.model().index(0, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert editor is not None
    editor.setSelection(0, 2)

    QTest.keyClick(editor, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)

    assert QApplication.clipboard().text() == "参数"
    assert table.cell_delegate.active_editor is editor
    table.close()


def test_active_type_combo_without_selection_copies_whole_source_row(qapp):
    """类型下拉框的内部文本编辑器也应支持整行易源码快捷复制。"""
    _document, _routine_id, table = _parameter_table(qapp)
    index = table.model().index(0, 1)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    line_editor = editor.lineEdit()
    assert line_editor is not None
    line_editor.deselect()

    QTest.keyClick(line_editor, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)

    assert QApplication.clipboard().text() == ".参数 参数1, 文本型, 参考"
    assert table.cell_delegate.active_editor is None
    table.close()


def test_active_type_combo_ctrl_a_selects_all_table_rows(qapp):
    """类型下拉的内部文本框按 Ctrl+A 时也应选中整张表。"""
    _document, _routine_id, table = _parameter_table(qapp)
    index = table.model().index(0, 1)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert isinstance(editor, QComboBox)
    line_editor = editor.lineEdit()
    assert line_editor is not None

    QTest.keyClick(line_editor, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)

    assert table.selected_rows() == [0, 1, 2]
    assert table.cell_delegate.active_editor is None
    table.close()


def test_active_cell_without_text_selection_cuts_whole_source_row(qapp):
    """单元格未选中文字时，Ctrl+X 应复制并删除整条结构行。"""
    document, routine_id, table = _parameter_table(qapp)
    index = table.model().index(1, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert editor is not None
    editor.deselect()

    QTest.keyClick(editor, Qt.Key.Key_X, Qt.KeyboardModifier.ControlModifier)

    assert QApplication.clipboard().text() == ".参数 参数2, 整数型, 数组"
    assert [item.name for item in document.get_subroutine(routine_id).parameters] == [
        "参数1", "参数3",
    ]
    table.close()


def test_single_directive_paste_bypasses_active_cell_text_editor(qapp):
    """单行易源码在单元格编辑时也应按结构插入，不能写成单元格文本。"""
    document, routine_id, table = _parameter_table(qapp)
    index = table.model().index(1, 0)
    table.setCurrentIndex(index)
    table.edit(index)
    qapp.processEvents()
    editor = table.cell_delegate.active_editor
    assert editor is not None
    editor.deselect()
    QApplication.clipboard().setText(".参数 新参数, 小数型")

    QTest.keyClick(editor, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)

    assert [item.name for item in document.get_subroutine(routine_id).parameters] == [
        "参数1", "新参数", "参数2", "参数3",
    ]
    table.close()


def test_table_refresh_preserves_multiple_selected_rows(qapp):
    """模型刷新后应按稳定 ID 恢复全部选中行和当前行。"""
    _document, _routine_id, table = _parameter_table(qapp)
    selected_ids = [table.model().node_id(row) for row in (0, 2)]
    table.select_node_ids(selected_ids, 1, current_node_id=selected_ids[1])

    table.refresh_from_document()

    assert table.selected_rows() == [0, 2]
    assert table.model().node_id(table.currentIndex().row()) == selected_ids[1]
    assert table.currentIndex().column() == 1
    table.close()


def test_declaration_page_refresh_preserves_multiple_selected_rows(qapp):
    """声明页重建所有表格后不应把多选状态压缩成一行。"""
    program = create_project("console", "声明多选刷新")
    program.assemblies[0].global_variables.extend([
        Variable(name="标题", type=DataType("文本型")),
        Variable(name="数量", type=DataType("整数型")),
        Variable(name="启用", type=DataType("逻辑型")),
    ])
    document = ProjectDocument(program)
    code_file = document.code_file_for_kind("globals")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    table = page.tables[0]
    selected_ids = [table.model().node_id(row) for row in (0, 2)]
    table.select_node_ids(selected_ids, 1, current_node_id=selected_ids[1])
    page._set_active_table(table)

    page.refresh_from_document()
    qapp.processEvents()

    refreshed = page.active_table()
    assert refreshed is not None
    assert refreshed.selected_rows() == [0, 2]
    assert refreshed.model().node_id(refreshed.currentIndex().row()) == selected_ids[1]
    assert refreshed.currentIndex().column() == 1
    page.close()


def test_empty_declaration_file_accepts_source_paste_and_duplicate_rolls_back(qapp):
    """空白项目可直接粘贴声明，重复名称失败时不得留下部分数据。"""
    document = ProjectDocument(create_project("blank", "空白声明粘贴"))
    code_file = document.code_file_for_kind("globals")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    table = page.tables[0]
    QApplication.clipboard().setText(".版本 2\n\n.全局变量 标题, 文本型")

    table.paste()

    assert [item.name for item in document.program.assemblies[0].global_variables] == ["标题"]
    selected_ids = [table.model().node_id(0)]
    page._set_active_table(table)
    page.refresh_from_document()
    refreshed = page.active_table()
    assert refreshed is not None
    assert refreshed.selected_rows() == [0]
    assert refreshed.model().node_id(0) == selected_ids[0]
    history_count = len(document.history.past)
    table = refreshed
    table.setCurrentIndex(table.model().index(0, 0))
    QApplication.clipboard().setText(".全局变量 标题, 文本型\n.全局变量 数量, 整数型")

    table.paste()

    assert [item.name for item in document.program.assemblies[0].global_variables] == ["标题"]
    assert len(document.history.past) == history_count
    assert "名称重复" in table.model().last_error
    page.close()


def test_empty_type_file_accepts_type_and_member_source_paste(qapp):
    """空白项目的数据类型文件可直接粘贴类型及其成员声明。"""
    document = ProjectDocument(create_project("blank", "空白类型粘贴"))
    code_file = document.code_file_for_kind("types")
    assert code_file is not None
    page = DeclarationFilePage(document, code_file.id)
    page.show()
    qapp.processEvents()
    table = page.tables[0]
    QApplication.clipboard().setText(
        ".版本 2\n\n.数据类型 用户信息\n.成员 编号, 整数型"
    )

    table.paste()

    definition = document.program.assemblies[0].type_definitions[0]
    assert definition.name == "用户信息"
    assert [(item.name, item.type.name) for item in definition.members] == [
        ("编号", "整数型"),
    ]
    page.close()


def test_main_window_clipboard_actions_route_to_declaration_table(qapp, qtbot):
    """主菜单剪贴板命令应转发到当前声明表格并保持易源码语义。"""
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    program = create_project("console", "声明菜单剪贴板")
    program.assemblies[0].global_variables.extend([
        Variable(name="标题", type=DataType("文本型")),
        Variable(name="数量", type=DataType("整数型")),
    ])
    document = window.project_service.create(program)
    window._activate_project_document(document)
    code_file = document.code_file_for_kind("globals")
    assert code_file is not None
    window.open_code_file(code_file.id)
    page = window.current_declaration_page()
    assert page is not None
    table = page.tables[0]
    table.select_node_ids([table.model().node_id(0)])
    page._set_active_table(table)

    window.copy_current()
    assert QApplication.clipboard().text() == ".全局变量 标题, 文本型"
    window.cut_current()
    assert [item.name for item in document.program.assemblies[0].global_variables] == ["数量"]
    window.paste_current()
    assert [item.name for item in document.program.assemblies[0].global_variables] == [
        "标题", "数量",
    ]
    document.dirty = False
    window.close()
