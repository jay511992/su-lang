"""按区段数据模型创建表格或代码正文编辑器。"""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from model.editor_settings import EditorSettings
from modules.syntax_registry import SyntaxRegistry
from state.structure_editor import StructureEditor, SubroutineEditor
from ui.subroutine_body_editor import PlainBodyEditor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView


def create_table_editor(
    model: StructureTableModel,
    parent: QWidget,
    syntax_registry: SyntaxRegistry,
    editor_settings: EditorSettings,
    selection_controller,
    *, fit_content: bool = True,
) -> StructureTableView:
    """模型决定表头和单元格，视图统一负责编辑、快捷键与表内事件。"""
    table = StructureTableView(model, parent, syntax_registry, read_only=model.read_only, fit_content=fit_content)
    table.set_selection_controller(selection_controller)
    table.apply_editor_settings(editor_settings)
    return table


def create_section_editor(
    section: str,
    commands: StructureEditor,
    parent: QWidget,
    syntax_registry: SyntaxRegistry,
    editor_settings: EditorSettings,
    selection_controller,
    *,
    model_parent: QWidget | None = None,
    source_file_id: str = "",
    read_only: bool = False,
) -> StructureTableView | PlainBodyEditor:
    """由区段类型决定视图；声明由表格模型解析，语句由正文适配器解析。"""
    if section == "statements":
        if not isinstance(commands, SubroutineEditor):
            raise TypeError("代码正文需要子程序数据模型")
        body = PlainBodyEditor(
            commands, syntax_registry, embedded=True, source_file_id=source_file_id, read_only=read_only,
        )
        body.setParent(parent)
        body.set_selection_controller(selection_controller)
        body.apply_editor_settings(editor_settings)
        body.set_selection_colors(
            editor_settings.table_selection_background,
            editor_settings.table_selection_foreground,
        )
        return body
    model = StructureTableModel(
        commands, section, model_parent, syntax_registry=syntax_registry, read_only=read_only,
    )
    return create_table_editor(
        model, parent, syntax_registry, editor_settings, selection_controller,
    )
