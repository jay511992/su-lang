"""检查真实表格像素，防止原生网格与委托重复绘制。"""

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from model.ast import DataType, Parameter
from model.editor_settings import EditorSettings
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor, SubroutineEditor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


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
