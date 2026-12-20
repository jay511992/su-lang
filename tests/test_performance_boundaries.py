"""性能优化需要保留的缓存隔离、懒加载和保存边界。"""

import os
import subprocess
import sys

import pytest
from PySide6.QtWidgets import QApplication

from model.ast import Assembly, CodeFile, Program, Statement, TypeDefinition, Variable
from modules.header_parser import HeaderParser
from state.document import ProjectDocument
from storage.source_file_cache import SourceFileCache
from storage.source_serializer import SourceSerializer
from ui.declaration_file_page import DeclarationFilePage


def test_header_cache_isolated_and_invalidated(tmp_path, monkeypatch):
    header = tmp_path / "api.h"
    header.write_text("int first();", encoding="utf-8")
    parser = HeaderParser()
    calls = 0
    parse_text = HeaderParser.parse_text

    def parse(self, text):
        nonlocal calls
        calls += 1
        return parse_text(self, text)

    monkeypatch.setattr(HeaderParser, "parse_text", parse)
    first = parser.parse_file(header)
    first.functions.clear()
    assert parser.parse_file(header).functions[0].name == "first"
    assert calls == 1
    header.write_text("int other();", encoding="utf-8")
    os.utime(header, ns=(header.stat().st_atime_ns, header.stat().st_mtime_ns + 1000000))
    assert parser.parse_file(header).functions[0].name == "other"
    assert calls == 2


def test_unsupported_annotated_header_reports_location(tmp_path):
    header = tmp_path / "api.h"
    header.write_text("// @name 回调\nvoid (*callback)(int);", encoding="utf-8")
    result = HeaderParser().parse_file(header)
    assert len(result.diagnostics) == 1
    assert str(header.resolve()) in result.diagnostics[0]
    assert "第 2 行" in result.diagnostics[0]


def test_app_import_defers_workspace():
    result = subprocess.run([sys.executable, "-c",
                             ("import app, sys; assert 'ui.main_window' not in sys.modules; "
                              "from app import StartupWindow; assert 'ui.main_window' not in sys.modules")],
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, result.stderr


def test_save_unchanged_sources_are_not_published(tmp_path):
    document = ProjectDocument.create_default()
    target = document.save(tmp_path / "project.suproj")
    paths = list(tmp_path.rglob("*.su"))
    for path in paths:
        os.utime(path, ns=(1000000000, 1000000000))
    document.save(target)
    assert all(path.stat().st_mtime_ns == 1000000000 for path in paths)
    paths[0].write_bytes(b"external modification")
    with pytest.raises(ValueError, match="外部"):
        document.save(target)
    assert paths[0].read_bytes() == b"external modification"
    paths[0].unlink()
    with pytest.raises(ValueError, match="外部"):
        document.save(target)
    assert not paths[0].exists()


def test_statement_serialization_does_not_share_metadata():
    statement = Statement(metadata={"values": [1]})
    data = statement.to_dict()
    data["metadata"]["values"].append(2)
    assert statement.metadata == {"values": [1]}


def test_large_type_page_bounds_tables_and_selects_distant_node(qtbot):
    document = ProjectDocument.create_default()
    definitions = [TypeDefinition(name=f"Type{index}", members=[Variable(name="value")]) for index in range(100)]
    document.program.assemblies[0].type_definitions = definitions
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.resize(900, 600)
    page.show()
    QApplication.processEvents()
    assert len(page.tables) < 40
    page.select_node(definitions[-1].id)
    QApplication.processEvents()
    assert page.active_table().model().commands.node_id == definitions[-1].id
    assert len(page.tables) < 60
    page._selection_controller.select_all_content()
    assert len(page.tables) == 200
    assert page._selection_controller.copy_composite_selection()
    text = QApplication.clipboard().text()
    assert "Type0" in text and "Type50" in text and "Type99" in text
    assert text.count(".成员 value") == 100
    page.clear_table_selection()
    QApplication.processEvents()
    assert len(page.tables) < 60


def test_save_cache_skips_unchanged_serialization(tmp_path, monkeypatch):
    document = ProjectDocument.create_default()
    target = document.save(tmp_path / "project.suproj")
    calls = []
    serialize = document.serializer.serialize_resolved_code_file

    def record(program, code_file, assemblies):
        calls.append(code_file.id)
        return serialize(program, code_file, assemblies)

    monkeypatch.setattr(document.serializer, "serialize_resolved_code_file", record)
    document.save(target)
    assert calls == []
    routine = next(document.program.all_subroutines())
    routine.remark = "直接修改后也要失效"
    document.save(target)
    assert len(calls) == 1
    assert "直接修改后也要失效" in ProjectDocument.load(target).read_source()


def test_batch_source_serialization_preserves_project_order_and_shared_declarations():
    first = Assembly(name="第一", global_variables=[Variable(name="全局甲")])
    second = Assembly(name="第二", global_variables=[Variable(name="全局乙")])
    ids = [second.id, first.id, first.id]
    files = [
        CodeFile(assembly_ids=ids),
        CodeFile(assembly_ids=ids, file_kind="globals"),
        CodeFile(file_kind="types"),
        CodeFile(assembly_ids=ids, file_kind="resources"),
    ]
    program = Program(assemblies=[first, second], code_files=files, metadata={"split_declaration_files": True})
    serializer = SourceSerializer()
    cache = SourceFileCache()
    resolved = cache.index_assemblies_by_file(program)
    assert resolved[files[0].id] == resolved[files[1].id] == [first, second]
    assert [cache.serialize(serializer, program, item, resolved.get(item.id, ())) for item in files] == [
        serializer.serialize_code_file(program, item.id) for item in files
    ]


def test_distant_type_height_refresh_and_cross_range_selection(qtbot):
    document = ProjectDocument.create_default()
    definitions = [TypeDefinition(name=f"Type{index}", members=[Variable(name="value")]) for index in range(80)]
    document.program.assemblies[0].type_definitions = definitions
    page = DeclarationFilePage(document, document.code_file_for_kind("types").id)
    qtbot.addWidget(page)
    page.resize(900, 600)
    page.show()
    QApplication.processEvents()
    key = next(key for key in page._type_viewport.placeholders if key[1] == definitions[50].id)
    height = page._type_viewport.placeholders[key].height()
    definitions[50].members.extend(Variable(name=f"more{index}") for index in range(8))
    page.refresh_from_document()
    assert page._type_viewport.placeholders[key].height() > height
    first = page.tables[0]
    page._selection_controller.anchor = (first, 0)
    page._type_viewport.forced.add(definitions[0].id)
    page.select_node(definitions[50].id)
    page._selection_controller._apply((first, 0), (page.active_table(), 0))
    assert page._selection_controller.copy_composite_selection()
    text = QApplication.clipboard().text()
    assert "Type25" in text and "Type50" in text and "Type51" not in text
    assert page._selection_controller.delete_composite_selection()
    assert len(document.program.assemblies[0].type_definitions) == 29
    assert document.undo()
    page.refresh_from_document()
    assert len(document.program.assemblies[0].type_definitions) == 80


def test_completion_detail_is_built_only_on_demand(qtbot, monkeypatch):
    from ui import completion

    completion._COMPLETION_MODEL_CACHE.clear()
    completion._detail_html.cache_clear()
    calls = []
    original = completion.format_completion_detail

    def format_detail(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(completion, "format_completion_detail", format_detail)
    completer = completion.SmartCompleter()
    completer.set_completion_entries([
        ("测试函数", "测试函数", "函数", "说明", ("测试函数", "test_function"), True,
         "库", "测试函数 ()", -1, "详细说明"),
    ])
    assert calls == []
    assert "详细说明" in completer.detail_html_for_name("测试函数")
    assert completer.detail_html_for_name("test_function") == completer.detail_html_for_name("测试函数")
    assert len(calls) == 1
    completer.deleteLater()


def test_flow_lookup_cache_invalidates_registered_names():
    from dataclasses import replace

    from modules.flow_commands import FlowCommandRegistry

    registry = FlowCommandRegistry()
    previous = registry.spec("如果")
    assert registry.spec("自定义如果") is None
    registry.register(replace(previous, canonical_name="自定义如果"), replace=True)
    assert registry.spec("自定义如果").key == previous.key
    assert registry.spec("如果") is None
