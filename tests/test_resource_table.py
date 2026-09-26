from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt

from model.ast import CodeFile, Program
from model.resources import ProjectResource
from state.document import ProjectDocument
from state.structure_editor import ResourceEditor
from ui.resource_editor import ResourceEditorPage
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


def make_document(tmp_path: Path) -> ProjectDocument:
    program = Program(
        name="资源测试",
        metadata={"split_declaration_files": True},
        code_files=[CodeFile(name="资源", relative_path="资源.su", file_kind="resources")],
        resources=[
            ProjectResource(name="图片1", kind="bitmap", resource_id="2000", path="resources/a.bmp", remark="示例"),
        ],
    )
    path = tmp_path / "项目.suproJ"
    (tmp_path / "resources").mkdir()
    (tmp_path / "resources" / "a.bmp").write_bytes(b"test")
    document = ProjectDocument(program)
    document.path = path
    return document


def test_resource_table_model_exposes_columns_and_readonly_path(tmp_path):
    document = make_document(tmp_path)
    model = StructureTableModel(ResourceEditor(document, "resource-file"), "resources")

    assert [model.headerData(i, Qt.Orientation.Horizontal) for i in range(model.columnCount())] == [
        "名称", "类型", "资源 ID", "文件", "公开", "备注",
    ]
    assert model.data(model.index(0, 1)) == "图片"
    assert not model.flags(model.index(0, 3)) & Qt.ItemFlag.ItemIsEditable
    assert model.data(model.index(0, 3)) == "resources/a.bmp"


def test_resource_table_edits_use_document_history(tmp_path):
    document = make_document(tmp_path)
    model = StructureTableModel(ResourceEditor(document, "resource-file"), "resources")

    assert model.setData(model.index(0, 0), "新名称")
    assert model.setData(model.index(0, 1), "icon")
    assert model.setData(model.index(0, 2), "APP_ICON")
    assert document.program.resources[0].name == "新名称"
    assert document.program.resources[0].kind == "icon"
    assert document.program.resources[0].resource_id == "APP_ICON"
    assert document.undo()


def test_resource_serializer_round_trip(tmp_path):
    document = make_document(tmp_path)
    resource_file = document.code_file_for_kind("resources")
    assert resource_file is not None
    source = document.read_code_file_source(resource_file.id)
    assert ".资源 图片1, 图片, resources/a.bmp, , 示例" in source
    parsed = document.serializer.deserialize(source)
    assert parsed.resources[0].kind == "bitmap"
    assert parsed.resources[0].path == "resources/a.bmp"
    assert parsed.resources[0].resource_id == ""
    assert parsed.resources[0].remark == "示例"


def test_resource_serializer_reads_new_public_field_and_legacy_format(tmp_path):
    document = make_document(tmp_path)
    source = ".版本 2\n\n.资源 图片1, 图片, resources/a.bmp, 公开, 示例\n"
    parsed = document.serializer.deserialize(source)
    assert parsed.resources[0].is_public is True
    assert parsed.resources[0].kind == "bitmap"
    legacy = document.serializer.deserialize(".版本 2\n.图片 图片1, 2000, resources/a.bmp // 示例\n")
    assert legacy.resources[0].resource_id == "2000"
    assert legacy.resources[0].remark == "示例"


def test_resource_source_reuses_and_allocates_build_ids(tmp_path):
    document = make_document(tmp_path)
    resource_file = document.code_file_for_kind("resources")
    assert resource_file is not None
    source = (
        ".版本 2\n\n"
        ".资源 图片1, 图片, resources/a.bmp, 公开, 示例\n"
        ".资源 图片2, 图片, resources/b.bmp, , 新资源\n"
    )
    updated = document.parse_code_file_source(resource_file.id, source, validate=False)
    assert [resource.resource_id for resource in updated.resources] == ["2000", "2001"]
    assert updated.resources[0].is_public is True


def test_resource_page_uses_shared_table_editor(tmp_path, qtbot):
    document = make_document(tmp_path)
    page = ResourceEditorPage(document)
    qtbot.addWidget(page)
    page.show()

    assert isinstance(page.table, StructureTableView)
    assert page.table.model().section == "resources"
    assert [page.table.model().headerData(i, Qt.Orientation.Horizontal) for i in range(6)] == [
        "名称", "类型", "资源 ID", "文件", "公开", "备注",
    ]
    page.select_resource(document.program.resources[0].id)
    assert page.selected_resource_id() == document.program.resources[0].id


def test_resource_path_double_click_opens_picker_and_copies_file(tmp_path, qtbot, monkeypatch):
    document = make_document(tmp_path)
    selected = tmp_path / "picked.bmp"
    selected.write_bytes(b"picked")
    page = ResourceEditorPage(document)
    qtbot.addWidget(page)
    page.resize(900, 500)
    page.show()
    qtbot.waitExposed(page)

    monkeypatch.setattr(
        "ui.resource_editor.QFileDialog.getOpenFileName",
        lambda *args, **kwargs: (str(selected), ""),
    )
    table = page.table
    path_index = table.model().index(0, 3)
    qtbot.mouseDClick(
        table.viewport(),
        Qt.MouseButton.LeftButton,
        pos=table.visualRect(path_index).center(),
    )

    assert document.program.resources[0].path == "resources/picked.bmp"
    assert (tmp_path / "resources" / "picked.bmp").read_bytes() == b"picked"
    assert table.model().data(path_index) == "resources/picked.bmp"
