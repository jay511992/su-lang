from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.environment import resolve_toolchain_configuration
from model.ast import DataType, ModuleReference, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.dll_commands import dll_signatures
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from state.dll_declaration_editor import DllDeclarationEditor
from state.document import ProjectDocument

DLL_SOURCE = '''.版本 2

.DLL命令 InternetGetConnectedState, , "Wininet.dll", "InternetGetConnectedState"
    .参数 lpdwFlags, 整数型, 传址
    .参数 dwReserved, 整数型

.DLL命令 InternetOpenA, 整数型, "Wininet.dll", "InternetOpenA"
    .参数 lpszAgent, 文本型
    .参数 dwAccessType, 整数型
    .参数 lpszProxyName, 整数型
    .参数 lpszProxyBypass, 整数型
    .参数 dwFlags, 整数型

.DLL命令 InternetOpenUrlA, 整数型, "Wininet.dll", "InternetOpenUrlA"
    .参数 hInternet, 整数型
    .参数 lpszUrl, 文本型
    .参数 lpszHeaders, 文本型
    .参数 dwHeadersLength, 整数型
    .参数 dwFlags, 整数型
    .参数 dwContext, 整数型
'''


def test_dll_paste_and_call_validation_preserve_signature():
    document = ProjectDocument(create_project("console", "DLL声明"))
    DllDeclarationEditor(document).paste_source_rows("dll_commands", 0, DLL_SOURCE)
    commands = dll_signatures(document.program)
    assert [item.name for item in commands] == ["InternetGetConnectedState", "InternetOpenA", "InternetOpenUrlA"]
    assert [len(item.parameters) for item in commands] == [2, 5, 6]
    assert commands[0].parameters[0].by_ref and commands[0].return_type == "无返回值"
    routine = next(document.program.all_subroutines())
    routine.variables.append(Variable(name="flags", type=DataType("整数型")))
    routine.statements = [
        Statement(text="InternetGetConnectedState (flags, 0)"),
        Statement(text="InternetGetConnectedState (0, 0)"),
        Statement(text='InternetOpenA ("SuLang", 1)'),
        Statement(text='InternetOpenUrlA (0, 1, "", 0, 0, 0)'),
    ]
    issues = validate_function_calls(document.program)
    assert [(item.statement_id, item.code) for item in issues] == [
        (routine.statements[1].id, "call_argument_reference"),
        (routine.statements[2].id, "call_argument_count"),
        (routine.statements[3].id, "call_argument_type"),
    ]


def test_dll_completion_refreshes_open_code_page(qtbot):
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.autosave_timer.stop()
    window._activate_project_document(ProjectDocument(create_project("console", "DLL候选")))
    code_file = window.document.program.code_files[0]
    window.open_code_file(code_file.id)
    page = window.current_page()
    assert page is not None
    dll_page = window.open_dll_declarations()
    assert dll_page.active_table().model().paste_source_rows(0, DLL_SOURCE)
    assert [block.parameters.model().rowCount() for block in dll_page.blocks.values()] == [2, 5, 6]
    source = {entry[0]: entry for entry in page._source_base_entries}
    routine = next(window.document.program.all_subroutines())
    symbols, entries = page.structured._completion_provider(routine.id)
    body = {entry[0]: entry for entry in entries}
    for candidates in (source, body):
        entry = candidates["InternetOpenUrlA"]
        assert entry[7].startswith("InternetOpenUrlA (")
        assert "lpszUrl 文本型" in entry[9] and "Wininet.dll" in entry[9]
    assert "InternetOpenA" in symbols.user_functions
    fields, signature, _remark, library = window._call_fields("InternetGetConnectedState")
    assert fields[0].name == "lpdwFlags" and "传址" in fields[0].description
    assert signature.startswith("无返回值") and library == "Wininet.dll"
    window.undo_current()
    assert not any(entry[0] == "InternetOpenA" for entry in page._source_base_entries)


def test_relative_support_header_reaches_completion_and_call_validation(qtbot, tmp_path):
    from ui.code_page import CodePage

    header = tmp_path / "modules" / "sample" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text("// @name 本地支持函数\nint sample(int count);\n", encoding="utf-8")
    document = ProjectDocument(create_project("console", "支持库候选"))
    document.path = tmp_path / "支持库候选.suproj"
    document.program.module_references.append(ModuleReference(
        name="本地支持库", path="modules/sample/sample.sulib", headers=["sample.h"],
    ))
    routine = next(document.program.all_subroutines())
    routine.statements = [Statement(text='本地支持函数 ("文本")')]
    page = CodePage(document, document.program.code_files[0].id)
    qtbot.addWidget(page)
    assert any(entry[0] == "本地支持函数" for entry in page._source_base_entries)
    assert [item.code for item in validate_function_calls(document.program, tmp_path)] == ["call_argument_type"]


@pytest.mark.parametrize("platform", ["Win32", "x64"])
@pytest.mark.skipif(os.name != "nt", reason="Windows DLL 构建")
def test_wininet_dll_commands_build_and_run(tmp_path, platform):
    config = BuildConfiguration(platform=platform)
    config = resolve_toolchain_configuration(config, tmp_path)
    if not Path(config.compiler).is_file():
        pytest.skip("未安装 LLVM 工具链")
    handle_type = "整数型" if platform == "Win32" else "长整数型"
    source = DLL_SOURCE
    document = ProjectDocument(create_project("console", "DLLRuntime"))
    if platform == "x64":
        DllDeclarationEditor(document).paste_source_rows("dll_commands", 0, DLL_SOURCE)
        rejected = BuildManager().build(document.program, tmp_path, config)
        assert not rejected.success and "hInternet 需改为长整数型" in rejected.output
        assert document.undo()
    if platform == "x64":
        source = source.replace("InternetOpenA, 整数型", "InternetOpenA, 长整数型")
        source = source.replace("InternetOpenUrlA, 整数型", "InternetOpenUrlA, 长整数型")
        source = source.replace("hInternet, 整数型", "hInternet, 长整数型")
    source += f'\n.DLL命令 关闭连接, 逻辑型, "wininet.dll", "InternetCloseHandle"\n    .参数 句柄, {handle_type}'
    source += '\n.DLL命令 取系统时钟, 整数型, "Kernel32.dll", "GetTickCount"'
    source += '\n.DLL命令 测量文本, 整数型, "Kernel32.dll", "lstrlenA"\n    .参数 文本, 通用型'
    DllDeclarationEditor(document).paste_source_rows("dll_commands", 0, source)
    routine = next(document.program.all_subroutines())
    routine.variables = [Variable(name="flags", type=DataType("整数型")),
                         Variable(name="session", type=DataType(handle_type))]
    routine.statements = [Statement(text=text) for text in (
        "InternetGetConnectedState (flags, 0)",
        'session = InternetOpenA ("SuLang", 1, 0, 0, 0)',
        # 空地址用于验证导出与签名。该调用会在参数检查时返回，不访问网络。
        'InternetOpenUrlA (session, "", "", 0, 0, 0)',
        "关闭连接 (session)",
        "取系统时钟 ()",
        '测量文本 ("SuLang")',
    )]
    result = BuildManager().build(document.program, tmp_path, config)
    assert result.success, result.output
    assert result.output_path is not None
    process = subprocess.run([str(result.output_path)], cwd=tmp_path, capture_output=True, timeout=15, check=False)
    assert process.returncode == 0, process.stderr


def test_dll_block_enter_rename_move_and_undo(qtbot):
    from PySide6.QtCore import Qt

    from model.editor_settings import EditorSettings
    from ui.dll_declaration_page import DllDeclarationPage

    document = ProjectDocument.create_default()
    document.program.metadata["dll_commands"] = [
        {"name": "甲", "parameters": [{"name": "同名参数", "type": "文本型"}]},
        {"name": "乙"},
    ]
    page = DllDeclarationPage(document, EditorSettings())
    qtbot.addWidget(page)
    page.show()
    qtbot.waitExposed(page)
    first, second = page.blocks.values()
    assert second.parameters is None
    assert second.commands.edit_from_end(second.commands.model().index(0, 0))
    cell = second.commands.cell_delegate.active_editor
    cell.setText("改名")
    qtbot.keyClick(cell, Qt.Key.Key_Return)
    assert second.parameters is not None
    assert second.parameters.cell_delegate.active_editor is not None
    assert second.parameters.model().rowCount() == 1
    assert len(document.history.past) == 1
    second.parameters.cell_delegate.active_editor.setText("同名参数")
    page.sync()
    assert second.parameters.model().setData(second.parameters.model().index(0, 1), "整数型")
    assert first.parameters.model().index(0, 1).data() == "文本型"
    second.commands.select_rows([0])
    second.commands.move_selected(-1)
    assert list(page.blocks.values()) == [second, first]
    assert [c.parameters[0].type_name for c in dll_signatures(document.program)] == ["整数型", "文本型"]
    assert document.undo()
    page.refresh_from_document()
    assert list(page.blocks.values()) == [first, second]
    second.parameters.select_rows([0])
    second.parameters.delete_selected()
    assert second.parameters is None and first.parameters.isVisible()
    assert page.active_table() in page.tables
    assert second.commands.model().paste_source_rows(0, ".参数 缓冲区, 字节型, 传址 数组, 输出")
    assert second.parameters.model().index(0, 0).data() == "缓冲区"
    assert first.parameters.model().index(0, 0).data() == "同名参数"


def test_dll_block_clipboard_and_cross_command_selection(qtbot, monkeypatch):
    from PySide6.QtCore import QMimeData
    from PySide6.QtWidgets import QApplication

    from model.editor_settings import EditorSettings
    from ui.dll_declaration_page import DllDeclarationPage

    clipboard = QMimeData()
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    document = ProjectDocument.create_default()
    page = DllDeclarationPage(document, EditorSettings())
    qtbot.addWidget(page)
    page.show()
    qtbot.waitExposed(page)
    assert page.active_table().model().paste_source_rows(0, DLL_SOURCE)
    first, second, third = page.blocks.values()
    second.commands.select_all_rows()
    second.commands.copy()
    text = clipboard.text()
    assert text.count(".DLL命令") == 3 and text.count(".参数") == 13
    assert '.DLL命令 InternetOpenA, 整数型, "Wininet.dll", "InternetOpenA"' in text
    assert '    .参数 lpdwFlags, 整数型, 传址' in text
    copied = ProjectDocument.create_default()
    DllDeclarationEditor(copied).paste_source_rows("dll_commands", 0, text)
    assert dll_signatures(copied.program) == dll_signatures(document.program)
    page.selection.clear()
    page.selection._apply((first.parameters, 1), (second.commands, 0))
    assert page.selection.delete_composite_selection()
    assert list(page.blocks.values()) == [first, third]
    assert first.parameters.model().rowCount() == 1
    assert document.undo()
    page.refresh_from_document()
    assert dll_signatures(copied.program) == dll_signatures(document.program)
    assert third.commands.model().paste_source_rows(0, '.DLL命令 新命令, , "A.dll", "B", 公开, "文本,备注"')
    assert [item.name for item in dll_signatures(document.program)][2] == "新命令"
    assert third.commands.model().paste_cells(0, 5, [["末尾"]])
    assert dll_signatures(document.program)[-1].remark == "末尾"


def test_dll_block_scroll_edit_and_insert_at_end(qtbot):
    from model.editor_settings import EditorSettings
    from ui.dll_declaration_page import DllDeclarationPage

    document = ProjectDocument.create_default()
    document.program.metadata["dll_commands"] = [
        {"id": f"dll_{i}", "name": f"命令{i}", "parameters": [{"name": "参数", "type": "整数型"}]}
        for i in range(80)
    ]
    page = DllDeclarationPage(document, EditorSettings())
    qtbot.addWidget(page)
    page.resize(900, 600)
    page.show()
    qtbot.waitExposed(page)
    assert len(page.blocks) < 32 and "dll_79" not in page.blocks
    bar = page.verticalScrollBar()
    bar.setValue(bar.maximum())
    qtbot.waitUntil(lambda: "dll_79" in page.blocks)
    last = page.blocks["dll_79"]
    model = last.parameters.model()
    assert model.setData(model.index(0, 1), "文本型")
    rows = document.program.metadata["dll_commands"]
    assert rows[-1]["parameters"][0]["type"] == "文本型"
    assert rows[0]["parameters"][0]["type"] == "整数型"
    page.selection._apply((last.commands, 0), (last.parameters, 0))
    page.add_command(last)
    newest = document.program.metadata["dll_commands"][-1]["id"]
    assert len(page.display_index) == 81
    assert page.active_table() is page.blocks[newest].commands
    assert page.active_table().cell_delegate.active_editor is not None
