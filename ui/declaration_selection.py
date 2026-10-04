"""声明页跨表格选择与剪贴板协调。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

from state.structure_editor import TypeDefinitionEditor
from ui.table_view import StructureTableView


class DeclarationSelectionController:
    """在独立的类型名称表和成员表之间维护连续选区。"""

    def __init__(self, page):
        self.page = page
        self._applying = False
        self._mouse_applying = False
        self._suppress_native_drag = False
        self.anchor: tuple[StructureTableView, int] | None = None
        self.mouse_anchor: tuple[StructureTableView, int] | None = None
        self.selection_range: tuple[
            tuple[StructureTableView, int], tuple[StructureTableView, int]
        ] | None = None

    def _tables(self) -> list[StructureTableView]:
        return [table for table in self.page.tables if table.isVisible() and table.model().rowCount()]

    @staticmethod
    def _distance_from_table(table: StructureTableView, y: int) -> int:
        top = table.mapToGlobal(QPoint()).y()
        return max(top - y, y - top - table.height() + 1, 0)

    def _point(self, position: QPoint) -> tuple[StructureTableView, int] | None:
        tables = self._tables()
        if not tables:
            return None
        table = min(tables, key=lambda item: self._distance_from_table(item, position.y()))
        local = table.viewport().mapFromGlobal(position)
        if local.y() < 0 and table.horizontalHeader().isVisible():
            return table, -1
        return table, table._row_at_global_position(position)

    def clear(self) -> None:
        self.page._type_viewport.clear_selection()
        for table in self.page.tables:
            if table.selectedIndexes():
                table.selectionModel().clearSelection()
        self.anchor = None
        self.mouse_anchor = None
        self.selection_range = None
        self._mouse_applying = False
        self._suppress_native_drag = False

    def _apply(self, anchor: tuple[StructureTableView, int], target: tuple[StructureTableView, int]) -> None:
        self.page._type_viewport.ensure_range(anchor[0], target[0])
        tables = self._tables()
        if anchor[0] not in tables or target[0] not in tables:
            return
        start, end = sorted((anchor, target), key=lambda item: (tables.index(item[0]), item[1]))
        first_index, last_index = tables.index(start[0]), tables.index(end[0])
        selected_range = (start, end)
        if self.selection_range == selected_range:
            return
        self._applying = True
        try:
            for index, table in enumerate(tables):
                if first_index <= index <= last_index:
                    first = max(0, start[1]) if index == first_index else 0
                    last = end[1] if index == last_index else table.model().rowCount() - 1
                    table.select_rows(
                        list(range(first, last + 1)),
                        header_selection=index > first_index or start[1] == -1,
                    )
                elif table.selectedIndexes():
                    table.selectionModel().clearSelection()
        finally:
            self._applying = False
        self.anchor = anchor
        self.selection_range = selected_range if first_index != last_index else None

    def selection_rows_set(self, table: StructureTableView) -> None:
        if self._applying or self._mouse_applying or self.selection_range is None:
            return
        for other in self.page.tables:
            if other is not table and other.selectedIndexes():
                other.selectionModel().clearSelection()
        self.anchor = None
        self.selection_range = None
        self.mouse_anchor = None
        self.page._type_viewport.clear_selection()

    def selection_mouse_press(self, _table, position: QPoint, modifiers) -> None:
        point = self._point(position)
        if point is None:
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self.anchor is not None:
            self.mouse_anchor = self.anchor
            self._apply(self.anchor, point)
            return
        self.clear()
        self.anchor = point
        self.mouse_anchor = point

    def selection_mouse_pressed(self, _table, position: QPoint, modifiers) -> None:
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self.mouse_anchor is not None:
            point = self._point(position)
            if point is not None:
                self._apply(self.mouse_anchor, point)

    def selection_mouse_move(self, _table, position: QPoint) -> None:
        if self.mouse_anchor is None:
            return
        point = self._point(position)
        if point is not None:
            self._apply(self.mouse_anchor, point)
            self._mouse_applying = self.selection_range is not None
            self._suppress_native_drag = self._mouse_applying

    def selection_mouse_release(self, table, position: QPoint) -> None:
        if self.mouse_anchor is not None and self.selection_range is not None:
            self.selection_mouse_move(table, position)
        self.mouse_anchor = None
        self._mouse_applying = False
        self._suppress_native_drag = False

    def has_composite_selection(self) -> bool:
        return self.selection_range is not None

    def select_all_content(self) -> None:
        self.page._type_viewport.all_selected = True
        self.page._type_viewport.refresh()
        tables = self._tables()
        if tables and all(table.submit() for table in tables):
            self._apply((tables[0], -1), (tables[-1], tables[-1].model().rowCount() - 1))

    def has_selection_in_table(self, table: StructureTableView) -> bool:
        return self.has_composite_selection() and bool(table.selected_rows())

    def select_all_rows(self, table: StructureTableView) -> None:
        del table
        self.select_all_content()

    def copy_composite_selection(self) -> bool:
        definitions = {table.model().node_id(row) for table in self._tables()
                       if table.model().section == "type_definitions" for row in table.selected_rows()}
        parts = [table.model().serialize_rows(table.selected_rows())
                 for table in self._tables() if table.selected_rows() and not (
                     table.model().section == "members" and table.model().commands.node_id in definitions
                 )]
        if not parts:
            return False
        QApplication.clipboard().setText("\n".join(filter(None, parts)))
        return True

    def cut_composite_selection(self) -> None:
        if self.copy_composite_selection():
            self.delete_composite_selection()

    def delete_composite_selection(self) -> bool:
        selected = [(table, [table.model().node_id(row) for row in table.selected_rows()])
                    for table in self._tables() if table.selected_rows()]
        if not selected or not all(table.submit() for table, _ids in selected):
            return False
        definitions = {node_id for table, ids in selected
                       if table.model().section == "type_definitions" for node_id in ids}

        def operation(program) -> None:
            for table, ids in selected:
                section = table.model().section
                if section == "members" and table.model().commands.node_id in definitions:
                    continue
                if section == "type_definitions" and isinstance(table.model().commands, TypeDefinitionEditor):
                    assembly_id = self.page._table_locations[table][0]
                    assembly = next((item for item in program.assemblies if item.id == assembly_id), None)
                    if assembly is None:
                        raise KeyError("待删除的数据类型所属程序集已不存在")
                    rows = assembly.type_definitions
                else:
                    scope = table.model().commands._scope(program)
                    rows = table.model().commands._rows(scope, section)
                requested = set(ids)
                if not requested.issubset({row.id for row in rows}):
                    raise KeyError("待删除的表格行已不存在")
                rows[:] = [row for row in rows if row.id not in requested]

        try:
            changed = self.page.document.commit_validated("删除声明选区", operation)
        except (KeyError, ValueError) as error:
            self.page.show_error(str(error))
            return False
        if changed:
            self.clear()
            self.page.refresh_from_document()
            self.page.document_changed.emit()
        return changed

    def handle_selection_key(self, _table, event) -> bool:
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_all_content()
            return True
        if not self.has_composite_selection():
            return False
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy_composite_selection()
        elif event.matches(QKeySequence.StandardKey.Cut):
            self.cut_composite_selection()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.clear()
            return False
        elif event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}:
            self.delete_composite_selection()
        else:
            return False
        return True

    def should_handle_composite_paste(self, _table, _text: str) -> bool:
        return False
