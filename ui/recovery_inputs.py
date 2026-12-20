"""读取结构表格、子程序正文和属性面板草稿，不改变焦点或提交状态。"""

from collections.abc import Callable
from copy import copy
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QComboBox, QTabWidget

from services.recovery_service import BodyDraft, RecoveryEdit
from state.document import ProjectDocument
from state.form_editor import apply_form_property
from ui.subroutine_body_editor import PlainBodyEditor
from ui.table_models import StructureTableModel
from ui.table_view import StructureTableView

if TYPE_CHECKING:
    from ui.panels import PropertyPanel


def _pending_edit(table: StructureTableView, page_name: str) -> Callable[[ProjectDocument], str | None] | None:
    model = table.model()
    delegate = table.cell_delegate
    editor = delegate.active_editor
    index = delegate.editing_index
    if not isinstance(model, StructureTableModel) or editor is None or not index.isValid() or not delegate.pending:
        return None
    if isinstance(editor, QComboBox):
        value = editor.currentData() if editor.property("resource_kind_editor") else editor.currentText()
    else:
        value = editor.text()
    row = index.row()
    node = model.node_id(row)
    column = model.column_for_index(index)
    section = model.section
    commands = copy(model.commands)

    def replay(draft: ProjectDocument) -> str | None:
        commands.document = draft
        try:
            commands.update_field(section, node, column.field, value)
        except (ValueError, KeyError, IndexError) as error:
            return f"{page_name} 第 {row + 1} 行「{column.title}」输入为「{value}」（{error}）"
        return None

    return replay


def _pending_body(body: PlainBodyEditor, page_name: str) -> BodyDraft | None:
    if body.isReadOnly() or (source := body.pending_source()) is None:
        return None
    return BodyDraft(page_name, body.commands.node_id, body.baseline_source, source, body.table_mode_enabled)


def _property_draft(kind: str, node: str, field: str, value: object, valid: bool) -> Callable[[ProjectDocument], str | None]:
    def replay(document: ProjectDocument) -> str | None:
        try:
            if not valid:
                raise ValueError("数字尚未输入完整")
            apply_form_property(document, kind, node, field, value)
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            return f"窗体对象「{node}」属性「{field}」输入为「{value}」（{error}）"
        return None

    return replay


def pending_edits(tabs: QTabWidget, panel: "PropertyPanel | None" = None) -> tuple[RecoveryEdit, ...]:
    edits: list[RecoveryEdit] = []
    for index in range(tabs.count()):
        page = tabs.widget(index)
        if page is None:
            continue
        for table in page.findChildren(StructureTableView):
            if edit := _pending_edit(table, tabs.tabText(index)):
                edits.append(edit)
        for body in page.findChildren(PlainBodyEditor):
            if draft := _pending_body(body, tabs.tabText(index)):
                edits.append(draft)
    if panel is not None:
        active = panel.content.currentWidget()
        if active is panel.form_editor and panel.form_editor.selection:
            kind, node = panel.form_editor.selection
            for field, value, valid in panel.form_editor.pending_properties():
                edits.append(_property_draft(kind, node, field, value, valid))
        elif active is panel.call_editor:
            if messages := panel.call_editor.pending_arguments():
                edits.append(lambda _: "\n".join(messages))
    return tuple(edits)
