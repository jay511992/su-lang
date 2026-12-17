from __future__ import annotations

import os
import subprocess

import pytest

from compiler.build_manager import BuildManager
from compiler.environment import detect_msvc_environment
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
    assert dll_page.commands.model().paste_source_rows(0, DLL_SOURCE)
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
    status = detect_msvc_environment(tmp_path, config)
    if status["error"]:
        pytest.skip(status["error"])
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
