"""检查真实表格像素，防止原生网格与委托重复绘制。"""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage, QTextLayout
from PySide6.QtWidgets import QApplication, QWidget

from model.ast import DataType, Parameter, TypeDefinition, Variable
from model.editor_settings import EditorSettings
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor, TypeDefinitionEditor
from ui.declaration_file_page import DeclarationFilePage
from ui.structured_editor import StructuredCodeEditor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


@pytest.mark.parametrize("font_size", [10, 22, 36])
def test_table_rows_reserve_space_for_chinese_fallback(qtbot, font_size):
    """声明表的统一行高须容纳中文回退字体以及原有上下内边距。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    routine.parameters = [Parameter(name=name) for name in ("ABC123", "中文参数", "混排ABC")]
    table = StructureTableView(StructureTableModel(SubroutineEditor(document, routine.id), "parameters"))
    qtbot.addWidget(table)
    table.apply_editor_settings(EditorSettings(font_size=font_size))
    table.show()
    QApplication.processEvents()
    heights = []
    for row, parameter in enumerate(routine.parameters):
        layout = QTextLayout(parameter.name, table.font())
        layout.beginLayout()
        line = layout.createLine()
        line.setLeadingIncluded(True)
        line.setLineWidth(10000)
        heights.append(table.rowHeight(row))
        assert table.rowHeight(row) >= line.height() + 8
        layout.endLayout()
    assert len(set(heights)) == 1


@pytest.mark.parametrize("state", ["normal", "selected", "editing"])
@pytest.mark.parametrize("font_size", [10, 18])
def test_table_grid_is_one_pixel_in_all_states(qtbot, state, font_size):
    """内部分隔线、表头与外框等宽，选中和输入不能叠加边框。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("线宽检查")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name=f"参数{row}", type=DataType("整数型")) for row in range(3)
    ]
    model = StructureTableModel(SubroutineEditor(document, routine_id), "parameters")
    table = StructureTableView(model)
    qtbot.addWidget(table)
    settings = EditorSettings(font_size=font_size, table_grid="#ed176a")
    # 重复应用设置不能重新打开 Qt 的第二层网格。
    table.apply_editor_settings(settings)
    table.apply_editor_settings(settings)
    table.show()
    QApplication.processEvents()
    if state == "selected":
        table.select_rows([0, 1, 2], header_selection=True)
    elif state == "editing":
        assert table.edit_from_end(model.index(0, 0))
    QApplication.processEvents()
    image = QImage(table.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    table.render(image)
    grid = QColor(settings.table_grid)
    origin = table.viewport().mapTo(table, QPoint())
    header_origin = table.horizontalHeader().viewport().mapTo(table, QPoint())

    def check_line(x, y, dx, dy):
        """横切一条线，只有中心像素允许使用网格颜色。"""
        assert [image.pixelColor(x + offset * dx, y + offset * dy) == grid
                for offset in (-1, 0, 1)] == [False, True, False]

    for column in range(model.columnCount() - 1):
        x = origin.x() + table.columnViewportPosition(column + 1) - 1
        check_line(x, origin.y() + 3, 1, 0)
        check_line(x, header_origin.y() + 3, 1, 0)
    for row in range(model.rowCount() - 1):
        y = origin.y() + table.rowViewportPosition(row + 1) - 1
        check_line(origin.x() + 3, y, 0, 1)
    check_line(origin.x() + 3, origin.y() - 1, 0, 1)
    # 外框邻接的内部像素不应再画一次网格。
    for edge, inside in [(0, 1), (image.width() - 1, image.width() - 2)]:
        assert image.pixelColor(edge, origin.y() + 3) == grid
        assert image.pixelColor(inside, origin.y() + 3) != grid
    for edge, inside in [(0, 1), (image.height() - 1, image.height() - 2)]:
        assert image.pixelColor(origin.x() + 3, edge) == grid
        assert image.pixelColor(origin.x() + 3, inside) != grid


def test_header_right_edge_is_one_pixel(qtbot):
    """表头最后一列右边线与表格外框保持同样的一像素宽度。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("HeaderBorder")
    table = StructureTableView(
        StructureTableModel(SubroutineEditor(document, routine_id), "parameters")
    )
    qtbot.addWidget(table)
    settings = EditorSettings(table_grid="#ed176a")
    table.apply_editor_settings(settings)
    table.show()
    QApplication.processEvents()
    image = QImage(table.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    table.render(image)
    grid = QColor(settings.table_grid)
    header_origin = table.horizontalHeader().viewport().mapTo(table, QPoint())
    right = table.width() - 1
    for y in (header_origin.y() + 3, header_origin.y() + table.horizontalHeader().height() - 2):
        assert image.pixelColor(right, y) == grid
        assert image.pixelColor(right - 1, y) != grid


def test_selected_header_last_column_fills_to_outer_border(qtbot):
    """多行选中时最后一列表头不能在外框内侧露出原生黑线。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("SelectedHeaderBorder")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name=f"parameter_{row}") for row in range(3)
    ]
    table = StructureTableView(
        StructureTableModel(SubroutineEditor(document, routine_id), "parameters")
    )
    qtbot.addWidget(table)
    settings = EditorSettings(table_grid="#ed176a", table_selection_background="#2688cc")
    table.apply_editor_settings(settings)
    table.show()
    QApplication.processEvents()
    table.select_rows([0, 1, 2], header_selection=True)
    QApplication.processEvents()
    image = QImage(table.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    table.render(image)
    header = table.horizontalHeader().viewport()
    right = header.mapTo(table, QPoint(header.width() - 1, 0)).x()
    y = header.mapTo(table, QPoint(0, header.height() // 2)).y()
    assert image.pixelColor(right, y) == image.pixelColor(right - 1, y)
    assert image.pixelColor(right, y) == QColor(settings.table_selection_background)
    assert image.pixelColor(right + 1, y) == QColor(settings.table_grid)
    top = header.mapTo(table, QPoint(0, 0)).y()
    grid = QColor(settings.table_grid)
    selected = QColor(settings.table_selection_background)
    for column in range(table.model().columnCount()):
        x = header.mapTo(table, QPoint(table.columnViewportPosition(column) + 12, 0)).x()
        assert image.pixelColor(x, top - 1) == grid
        assert image.pixelColor(x, top) == selected
        bottom = top + header.height() - 1
        assert image.pixelColor(x, bottom) == grid
        assert image.pixelColor(x, bottom - 1) == selected


@pytest.mark.parametrize("section", ["parameters", "global_variables", "members"])
def test_existing_last_row_keeps_content_geometry_after_add(qtbot, section):
    """新增行后，原最后一行的文字和编辑框不能缩小一像素。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    if section == "parameters":
        routine_id = AssemblyEditor(document, assembly.id).add_subroutine("GeometryRoutine")
        document.get_subroutine(routine_id).parameters = [Parameter(name="existing")]
        commands = SubroutineEditor(document, routine_id)
    elif section == "global_variables":
        assembly.global_variables = [Variable(name="existing")]
        commands = AssemblyEditor(document, assembly.id)
    else:
        assembly.type_definitions = [TypeDefinition(
            name="GeometryType", members=[Variable(name="existing")],
        )]
        commands = TypeDefinitionEditor(document, assembly.type_definitions[0].id)
    table = StructureTableView(StructureTableModel(commands, section))
    qtbot.addWidget(table)
    table.show()
    QApplication.processEvents()
    index = table.model().index(0, 0)
    before_row_height = table.rowHeight(0)
    before_content = table.cell_delegate._content_rect(table.visualRect(index), index)
    assert table.edit_from_end(index)
    before_editor = table.cell_delegate.active_editor.geometry()
    assert table.submit()

    table.add_row(1, blank_name=True)
    assert table.model().rowCount() == 2
    assert table.submit()
    index = table.model().index(0, 0)
    after_content = table.cell_delegate._content_rect(table.visualRect(index), index)
    assert table.edit_from_end(index)
    assert table.rowHeight(0) == before_row_height
    assert after_content == before_content
    assert table.cell_delegate.active_editor.geometry() == before_editor


def test_contiguous_table_headers_keep_top_border(qtbot):
    """参数表和成员表的表头顶边必须可见且保持单像素。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("TopBorder")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name="p", type=DataType("整数型")),
    ]
    table = StructureTableView(
        StructureTableModel(SubroutineEditor(document, routine_id), "parameters")
    )
    table.set_outer_border_sides(bottom=False)
    qtbot.addWidget(table)
    settings = EditorSettings(table_grid="#ed176a")
    table.apply_editor_settings(settings)
    table.show()
    QApplication.processEvents()
    image = QImage(table.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    table.render(image)
    grid = QColor(settings.table_grid)
    header_origin = table.horizontalHeader().viewport().mapTo(table, QPoint())
    assert image.pixelColor(header_origin.x() + 3, header_origin.y() - 1) == grid


def test_type_tables_keep_bottom_borders(qtbot):
    """数据类型成员表保留底边，声明表底边与成员表顶边共享接缝。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    definition = TypeDefinition(
        name="BorderType",
        members=[Variable(name="member_1")],
    )
    assembly.type_definitions = [definition]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.show()
    QApplication.processEvents()
    tables = [table for table in page.tables if table.model().section in {"type_definitions", "members"}]
    assert tables
    declaration = next(table for table in tables if table.model().section == "type_definitions")
    members = next(table for table in tables if table.model().section == "members")
    assert declaration._show_bottom_border is False
    assert members._show_bottom_border is True


def test_routine_name_and_parameters_share_seam(qtbot):
    """函数名与参数表贴合，由参数表顶边绘制唯一接缝。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("SeamRoutine")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name="parameter", type=DataType("整数型")),
    ]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.move(0, 0)
    editor.resize(1000, 700)
    editor.show()
    QApplication.processEvents()

    block = editor.blocks[routine_id]
    declaration = block.tables["declaration"]
    parameters = block.tables["parameters"]
    assert parameters._show_top_border is True
    assert declaration._show_bottom_border is False
    assert parameters.geometry().top() == declaration.geometry().bottom() + 1


def test_selected_routine_declaration_has_no_dark_seam_before_parameters(qtbot):
    """跨表多选后，函数名与参数表之间仍保留清晰网格线。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("SelectedSeam")
    document.get_subroutine(routine_id).parameters = [Parameter(name="parameter")]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.resize(1000, 700)
    editor.show()
    QApplication.processEvents()
    block = editor.blocks[routine_id]
    declaration = block.tables["declaration"]
    parameters = block.tables["parameters"]
    editor._apply_composite_selection((declaration, -1), (parameters, 0))
    QApplication.processEvents()
    group = declaration.parentWidget()
    image = QImage(group.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    group.render(image)
    x = declaration.geometry().left() + 12
    seam = declaration.geometry().bottom()
    assert image.pixelColor(x, seam) == image.pixelColor(x, seam - 1)
    assert image.pixelColor(x, seam + 1) == QColor(editor.editor_settings.table_grid)
    assert image.pixelColor(x, seam + 2) == QColor(
        editor.editor_settings.table_selection_background
    )


def test_parameter_table_keeps_complete_bottom_border(qtbot):
    """参数表与变量表分开后，参数表始终保留完整底边。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("PartialSeam")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name=f"parameter_{row}") for row in range(3)
    ]
    document.get_subroutine(routine_id).variables = [Variable(name="local")]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.resize(1000, 700)
    editor.show()
    QApplication.processEvents()
    parameters = editor.blocks[routine_id].tables["parameters"]
    assert parameters._show_bottom_border
    parameters.select_rows([0])
    QApplication.processEvents()
    image = QImage(parameters.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    parameters.render(image)
    assert image.pixelColor(12, parameters.height() - 1) == QColor(
        editor.editor_settings.table_grid
    )


@pytest.mark.parametrize("with_parameters", [False, True])
def test_variable_table_keeps_top_spacing(qtbot, with_parameters):
    """无论是否有参数，局部变量表前都保留固定纵向间距。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("VariableGap")
    routine = document.get_subroutine(routine_id)
    if with_parameters:
        routine.parameters = [Parameter(name="parameter")]
    routine.variables = [Variable(name="local")]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.show()
    QApplication.processEvents()
    block = editor.blocks[routine_id]
    previous = (
        block.tables["parameters"] if with_parameters
        else block.tables["declaration"]
    )
    variables = block.tables["variables"]
    assert variables.geometry().top() == previous.geometry().bottom() + 1 + 4
    assert variables._show_top_border and variables._show_bottom_border


def test_function_tables_share_width_and_stretch_last_column(qtbot):
    """函数声明、参数和局部变量表宽度一致，最后一列填充剩余宽度。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("WidthRoutine")
    document.get_subroutine(routine_id).parameters = [
        Parameter(name="parameter_name", type=DataType("整数型")),
    ]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.show()
    QApplication.processEvents()
    tables = editor.blocks[routine_id].tables
    assert len({table.width() for table in tables.values()}) == 1
    for table in tables.values():
        last = table.model().columnCount() - 1
        assert table.horizontalHeader().sectionSize(last) >= table.model().columns[last].width


def test_function_table_width_stays_synced_after_content_growth(qtbot):
    """编辑任一函数表后，声明、参数和局部变量表继续共用宽度。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("RuntimeWidth")
    routine = document.get_subroutine(routine_id)
    routine.parameters = [Parameter(name="p", type=DataType("整数型"))]
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.show()
    QApplication.processEvents()

    tables = editor.blocks[routine_id].tables
    declaration = tables["declaration"]
    name_column = next(
        column for column, item in enumerate(declaration.model().columns)
        if item.field == "name"
    )
    assert declaration.model().setData(
        declaration.model().index(0, name_column),
        "RuntimeWidthWithANameThatNeedsMoreSpace",
    )
    QApplication.processEvents()
    assert len({table.width() for table in tables.values()}) == 1


def test_type_table_width_stays_synced_after_member_growth(qtbot):
    """编辑数据类型或成员后，两张表继续共用宽度。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    definition = TypeDefinition(
        name="RuntimeType",
        members=[Variable(name="member")],
    )
    assembly.type_definitions = [definition]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.show()
    QApplication.processEvents()

    tables = [
        table for table in page.tables
        if table.model().section in {"type_definitions", "members"}
    ]
    assert len(tables) == 2
    members = next(table for table in tables if table.model().section == "members")
    name_column = next(
        column for column, item in enumerate(members.model().columns)
        if item.field == "name"
    )
    assert members.model().setData(
        members.model().index(0, name_column),
        "MemberNameThatNeedsMoreSpace",
    )
    QApplication.processEvents()
    assert len({table.width() for table in tables}) == 1


def test_empty_type_member_table_has_no_virtual_data_row(qtbot):
    """空成员表默认只显示表头，不伪造一行成员。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    definition_id = AssemblyEditor(document, assembly.id).add_type_definition()
    table = StructureTableView(
        StructureTableModel(
            TypeDefinitionEditor(document, definition_id),
            "members",
        )
    )
    qtbot.addWidget(table)
    table.show()
    QApplication.processEvents()
    assert table.model().rowCount() == 0
    assert not table._show_empty_row
    assert table.height() == table.horizontalHeader().height() + table.frameWidth()


@pytest.mark.parametrize("section", ["assembly_variables", "global_variables"])
def test_empty_variable_tables_only_render_header(qtbot, section):
    """程序集变量、类成员和全局变量空表不保留无法定位的空白数据行。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    if section == "assembly_variables":
        commands = AssemblyEditor(document, assembly.id)
    else:
        commands = AssemblyEditor(document, assembly.id)
    table = StructureTableView(StructureTableModel(commands, section))
    qtbot.addWidget(table)
    table.show()
    QApplication.processEvents()
    assert table.model().rowCount() == 0
    assert table.height() == table.horizontalHeader().height() + table.frameWidth()
    assert table.viewport().height() == 0


def test_empty_routine_variable_table_is_hidden_without_extra_gap(qtbot):
    """函数未声明参数或局部变量时，表格隐藏且函数名表保持连续布局。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    routine_id = AssemblyEditor(document, assembly.id).add_subroutine("EmptyRoutine")
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show_all_subroutines()
    editor.show()
    QApplication.processEvents()
    block = editor.blocks[routine_id]
    declaration = block.tables["declaration"]
    assert declaration.isVisible()
    assert not block.tables["parameters"].isVisible()
    assert not block.tables["variables"].isVisible()
    assert declaration._show_bottom_border


@pytest.mark.parametrize("is_class", [False, True])
def test_structured_header_hides_empty_assembly_variable_table(qtbot, is_class):
    """类或程序集没有成员变量时，名称下方不显示空表头。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.is_class = is_class
    editor = StructuredCodeEditor(document, assembly.id)
    qtbot.addWidget(editor)
    editor.show()
    QApplication.processEvents()
    declaration = editor.tables["assembly"]
    variables = editor.tables["assembly_variables"]
    assert not variables.isVisible()
    assert declaration._show_bottom_border


def test_type_tables_are_contiguous_and_resize_with_members(qtbot):
    """数据类型声明表和成员表相接，成员增删后外层块高度同步变化。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    definition_id = AssemblyEditor(document, assembly.id).add_type_definition()
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.resize(1000, 800)
    page.show()
    QApplication.processEvents()

    declaration = next(item for item in page.tables if item.model().section == "type_definitions")
    block = declaration.parentWidget()
    assert page.content_layout.spacing() == 8
    assert block.layout().spacing() == 0
    assert not any(
        item.model().section == "members"
        and item.model().commands.node_id == definition_id
        for item in page.tables
    )
    initial_height = block.height()

    TypeDefinitionEditor(document, definition_id).insert_row("members")
    page.refresh_from_document()
    QApplication.processEvents()
    declaration = next(item for item in page.tables if item.model().section == "type_definitions")
    members = next(
        item for item in page.tables
        if item.model().section == "members" and item.model().commands.node_id == definition_id
    )
    assert members.model().rowCount() == 1
    assert members.geometry().top() == declaration.geometry().bottom() + 1
    assert declaration.parentWidget().height() > initial_height

    TypeDefinitionEditor(document, definition_id).delete_rows(
        "members", [members.model().node_id(0)]
    )
    page.refresh_from_document()
    QApplication.processEvents()
    assert not any(
        item.model().section == "members"
        and item.model().commands.node_id == definition_id
        for item in page.tables
    )
    final_declaration = next(
        item for item in page.tables if item.model().section == "type_definitions"
    )
    assert final_declaration.parentWidget().height() == initial_height


def test_member_table_uses_shared_seam_border(qtbot):
    """数据类型名称表与成员表的接缝不叠加顶边。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.type_definitions = [
        TypeDefinition(name="SeamType", members=[Variable(name="member")]),
    ]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.move(0, 0)
    page.resize(900, 600)
    page.show()
    QApplication.processEvents()

    declaration = next(table for table in page.tables if table.model().section == "type_definitions")
    members = next(table for table in page.tables if table.model().section == "members")
    assert members._show_top_border is True
    block = declaration.parentWidget()
    seam_y = members.geometry().top()
    image = QImage(block.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    block.render(image)
    grid = QColor(page.editor_settings.table_grid)
    x = declaration.geometry().left() + 5
    assert image.pixelColor(x, seam_y) == grid
    assert image.pixelColor(x, seam_y + 1) != grid


def test_type_member_multi_delete_updates_document_and_selection(qtbot):
    """成员表多选删除应一次删除所有选中成员并清空旧选区。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.type_definitions = [
        TypeDefinition(
            name="DeleteType",
            members=[Variable(name=f"member_{index}") for index in range(4)],
        ),
    ]
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.show()
    QApplication.processEvents()
    members = next(table for table in page.tables if table.model().section == "members")
    members.select_rows([1, 2])
    members.delete_selected()
    QApplication.processEvents()
    assert [item.name for item in document.program.assemblies[0].type_definitions[0].members] == [
        "member_0", "member_3",
    ]
    refreshed = next(table for table in page.tables if table.model().section == "members")
    assert refreshed.model().rowCount() == 2
    assert refreshed.selected_rows() == []


@pytest.mark.parametrize("file_kind, section", [
    ("globals", "global_variables"),
    ("types", "members"),
])
def test_declaration_multi_delete_refreshes_table_geometry(qtbot, file_kind, section):
    """多行删除后模型和视图的行高立即与剩余内容一致。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    rows = [Variable(name=f"item_{index}") for index in range(5)]
    if file_kind == "globals":
        assembly.global_variables = rows
    else:
        assembly.type_definitions = [TypeDefinition(name="DeleteType", members=rows)]
    page = DeclarationFilePage(document, document.code_file_for_kind(file_kind).id)
    qtbot.addWidget(page)
    page.show()
    QApplication.processEvents()
    table = next(item for item in page.tables if item.model().section == section)
    original_height = table.height()
    table.select_rows([1, 2, 3])
    table.delete_selected()
    QApplication.processEvents()

    assert table.model().rowCount() == 2
    assert table.verticalHeader().length() == 2 * table.rowHeight(0)
    assert table.height() == original_height - 3 * table.rowHeight(0)
    assert table.rowAt(2 * table.rowHeight(0) + 1) == -1
    assert [
        table.model().data(table.model().index(row, 0)) for row in range(2)
    ] == ["item_0", "item_4"]


def test_type_definition_blocks_keep_window_gap(qtbot):
    """相邻数据类型块之间保留与窗口函数一致的视觉间隔。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    AssemblyEditor(document, assembly.id).add_type_definition()
    AssemblyEditor(document, assembly.id).add_type_definition()
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.resize(1000, 800)
    page.show()
    QApplication.processEvents()

    blocks = page.content.findChildren(QWidget, "TypeDefinitionBlock")
    assert len(blocks) == 2
    assert page.content_layout.spacing() == 8
    assert blocks[1].geometry().top() == blocks[0].geometry().bottom() + 1 + 8


@pytest.mark.parametrize("file_kind", ["globals", "types"])
def test_declaration_page_scrolls_when_content_exceeds_window(qtbot, file_kind):
    """全局变量和数据类型内容超出窗口时由声明页滚动区承载。"""
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    if file_kind == "globals":
        assembly.global_variables = [
            Variable(name=f"global_{index}") for index in range(50)
        ]
    else:
        assembly.type_definitions = [
            TypeDefinition(
                name=f"Type_{index}",
                members=[Variable(name=f"member_{member}") for member in range(8)],
            )
            for index in range(8)
        ]
    page = DeclarationFilePage(document, document.code_file_for_kind(file_kind).id)
    qtbot.addWidget(page)
    page.resize(700, 400)
    page.show()
    QApplication.processEvents()

    scroll = page.content_scroll
    assert page.height() == 400
    assert scroll.verticalScrollBar().maximum() > 0
    assert page.content.height() > scroll.viewport().height()
