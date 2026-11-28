"""跳转到子程序时，源码视图与表格视图都必须定位到目标位置。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from model.ast import Statement, Subroutine
from state.document import ProjectDocument
from ui.main_window import MainWindow


@pytest.fixture
def code_window(qapp):
    """打开包含多个子程序的主窗口，覆盖表格与两种源码视图。"""
    window = MainWindow()
    window.autosave_timer.stop()
    document = ProjectDocument.create_default()
    assembly = document.program.assemblies[0]
    assembly.subroutines = [
        Subroutine(name=f"函数{index}", statements=[Statement(text="输出调试文本 (1)")])
        for index in range(4)
    ]
    window.document = document
    window.open_code_file(document.program.code_files[0].id, show_all=True)
    window.show()
    QApplication.processEvents()
    try:
        yield window
    finally:
        for index in range(window.code_tabs.count()):
            page = window.code_tabs.widget(index)
            if hasattr(page, "shutdown"):
                page.shutdown()
        window.hide()
        window.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _target_routine(window):
    assembly = window.document.program.assemblies[0]
    return assembly.subroutines[-1]


def _declaration_line(lines: list[str], name: str, *, body: bool) -> int:
    """返回子程序声明或定义的 0 基行号。"""
    preferred = -1
    first = -1
    for index, text in enumerate(lines):
        if name not in text:
            continue
        if first < 0:
            first = index
        stripped = text.strip()
        if body:
            if "(" in stripped and "{" in stripped:
                preferred = index
        elif stripped.startswith(".子程序"):
            preferred = index
    return preferred if preferred >= 0 else first


def test_e_source_jump_moves_cursor_to_subroutine(code_window) -> None:
    """易源码视图跳转后光标应停在目标子程序的声明行，而不是文件开头。"""
    page = code_window.current_page()
    routine = _target_routine(code_window)
    assert page.set_mode("e_source")
    QApplication.processEvents()

    page.select_subroutine(routine.id)
    QApplication.processEvents()

    lines = page.source_editor.toPlainText().splitlines()
    expected = _declaration_line(lines, routine.name, body=False)
    assert expected >= 0
    assert page.source_editor.textCursor().blockNumber() == expected


def test_cpp_source_jump_targets_definition_line(code_window) -> None:
    """C++ 预览视图优先跳到带函数体的定义行，而不是前置声明。"""
    page = code_window.current_page()
    routine = _target_routine(code_window)
    assert page.set_mode("cpp_source")
    QApplication.processEvents()

    page.select_subroutine(routine.id)
    QApplication.processEvents()

    lines = page.cpp_source_editor.toPlainText().splitlines()
    expected = _declaration_line(lines, routine.name, body=True)
    assert expected >= 0
    assert page.cpp_source_editor.textCursor().blockNumber() == expected


def test_table_jump_reveals_routine_block(code_window) -> None:
    """表格视图跳转后目标函数块必须进入视口，并尽量对齐到顶部。"""
    page = code_window.current_page()
    routine = _target_routine(code_window)
    assert page.set_mode("table")
    QApplication.processEvents()

    page.select_subroutine(routine.id, focus=False)
    QApplication.processEvents()

    structured = page.structured
    block = structured._ensure_routine_block(routine.id)
    assert block is not None
    bar = structured.verticalScrollBar()
    top = block.mapTo(structured.content, block.rect().topLeft()).y()
    viewport_height = structured.viewport().height()
    assert bar.value() <= top
    assert top < bar.value() + viewport_height
    expected = max(0, min(bar.maximum(), top - 8))
    assert bar.value() == expected
