"""UI 公共入口，使用延迟导入避免加载无关页面模块。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ui.code_editor import CodeEditor
    from ui.code_page import CodePage
    from ui.main_window import MainWindow
    from ui.table_code_editor import TableCodeEditor
    from ui.table_code_page import TableCodePage

__all__ = ["CodeEditor", "CodePage", "MainWindow", "TableCodeEditor", "TableCodePage"]


def __getattr__(name: str):
    """按实际访问加载控件，避免导入轻量编辑器时初始化主窗口。"""
    if name == "CodeEditor":
        from ui.code_editor import CodeEditor

        return CodeEditor
    if name == "TableCodeEditor":
        from ui.table_code_editor import TableCodeEditor

        return TableCodeEditor
    if name == "CodePage":
        from ui.code_page import CodePage

        return CodePage
    if name == "MainWindow":
        from ui.main_window import MainWindow

        return MainWindow
    if name == "TableCodePage":
        from ui.table_code_page import TableCodePage

        return TableCodePage
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
