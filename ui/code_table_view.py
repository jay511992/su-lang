"""用代码编辑器的声明表格绘制只读数据。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import QTabWidget

from model.editor_settings import EditorSettings
from modules.manifest import ModuleManifest
from modules.syntax_registry import SyntaxRegistry
from ui.table_models import TableColumn
from ui.table_view import StructureTableView

_INVALID_INDEX = QModelIndex()


def dll_directory_rows(manifest: ModuleManifest) -> Iterable[tuple[str, str]]:
    for label, entries in (
        ("库目录", manifest.library_dirs), ("链接库", manifest.libraries), ("运行时文件", manifest.runtime_files),
    ):
        for value in entries:
            yield label, value


class _ReferenceRows(QAbstractTableModel):
    section = "reference"

    def __init__(self):
        super().__init__()
        self.columns: tuple[TableColumn, ...] = ()
        self.rows: list[tuple[str, ...]] = []

    def replace(self, headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
        values = [tuple(str(value) for value in row) for row in rows]
        self.beginResetModel()
        self.columns = tuple(TableColumn(title, "", "text", 64) for title in headers)
        self.rows = values
        self.endResetModel()

    def clear_rows(self) -> None:
        if self.rows:
            self.beginRemoveRows(_INVALID_INDEX, 0, len(self.rows) - 1)
            self.rows = []
            self.endRemoveRows()

    def rowCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=_INVALID_INDEX) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.columns[section].title if 0 <= section < len(self.columns) else None
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return self.rows[index.row()][index.column()]
        return None

    def column_for_index(self, index) -> TableColumn:
        return self.columns[index.column()]

    def serialize_rows(self, rows: list[int]) -> str:
        return "\n".join("\t".join(self.rows[row]) for row in rows)


class CodeTableView(StructureTableView):
    def __init__(self, settings: EditorSettings, parent=None, *, syntax_registry: SyntaxRegistry | None = None):
        self._reference_rows = _ReferenceRows()
        super().__init__(self._reference_rows, parent, syntax_registry, read_only=True, fit_content=False)
        self._reference_rows.setParent(self)
        self.apply_editor_settings(settings)

    def set_rows(self, headers: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
        self._reference_rows.replace(headers, rows)
        self.scrollToTop()

    def clear_rows(self) -> None:
        self._reference_rows.clear_rows()

    def _text_content_width(self, value: object) -> int:
        # 说明和签名可能很长，完整内容仍可用悬停或复制查看。
        return min(480, super()._text_content_width(value))


class ReferenceTableTabs(QTabWidget):
    """切换详情时复用只读表格。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._available_tables: list[CodeTableView] = []

    def clear_tables(self) -> None:
        while self.count():
            view = self.widget(self.count() - 1)
            self.removeTab(self.count() - 1)
            if isinstance(view, CodeTableView):
                view.clear_rows()
                self._available_tables.append(view)
            elif view is not None:
                view.deleteLater()

    def add_table(self, title: str, columns: Sequence[str], rows: Iterable[Sequence[object]],
                  settings: EditorSettings, *, syntax_registry: SyntaxRegistry | None = None) -> None:
        if self._available_tables:
            table = self._available_tables.pop()
        else:
            table = CodeTableView(settings, self, syntax_registry=syntax_registry)
        table.set_rows(columns, rows)
        self.addTab(table, title)
