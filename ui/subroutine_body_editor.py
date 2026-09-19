"""子程序正文数据适配器。

通用表格代码框位于 :mod:`ui.table_code_editor`。本模块仅负责把它连接到
现有 ``SubroutineEditor``，避免通用控件依赖项目文档和序列化实现。
"""

from __future__ import annotations

from PySide6.QtCore import Signal

from modules.syntax_registry import SyntaxRegistry
from state.structure_editor import SubroutineEditor
from ui.table_code_editor import TableCodeEditor


class PlainBodyEditor(TableCodeEditor):
    """把通用表格代码框连接到子程序正文数据模型。"""

    committed = Signal()
    validation_failed = Signal(str)

    def __init__(
        self,
        commands: SubroutineEditor,
        syntax_registry: SyntaxRegistry | None = None,
        *,
        embedded: bool = False,
        source_file_id: str = "",
    ) -> None:
        super().__init__(syntax_registry, embedded=embedded)
        self.commands = commands
        self._source_context_file_id = str(source_file_id)
        self.setObjectName("PlainBodyEditor")
        self.setAccessibleName("子程序代码正文")
        self._baseline = commands.read_body()
        self.setPlainText(self._baseline)
        self.refresh_source_statement_mapping()
        self.document().setModified(False)

    def refresh_source_statement_mapping(self) -> None:
        """按正文序列化顺序建立语句 ID 到物理行的映射。"""
        statement_ids: dict[int, str] = {}
        row = 0
        for statement in self.commands.snapshot().statements:
            source = self.commands.document.serializer.statement_source(statement)
            statement_ids[row] = statement.id
            row += max(1, len(source.split("\n")))
        self.set_source_mapping_context(
            self._source_context_file_id or self.commands.node_id,
            statement_ids=statement_ids,
        )

    @property
    def pending(self) -> bool:
        return self.pending_source() is not None

    def pending_source(self) -> str | None:
        """返回未提交正文，正文未修改时返回空值。"""
        draft = self.to_source_text()
        if draft == self._baseline:
            return None
        return draft

    def sync(self) -> bool:
        """把当前草稿提交到子程序正文。"""
        # 编辑时允许先输入行尾空格；提交时再清理未形成代码内容的空格。
        trimmed = self.trim_trailing_whitespace()
        draft = self.pending_source()
        if draft is None:
            if trimmed:
                self.document().clearUndoRedoStacks()
                self.document().setModified(False)
            return False
        if self.commands.read_body() != self._baseline:
            raise ValueError("代码正文已被其他操作修改，当前草稿仍保留；请先复制草稿再重新载入")
        if self.table_mode_enabled:
            # 表格正文允许省略流程命令前导点；提交回项目时统一规范化。
            draft = self.commands.document.serializer.normalize_table_flow_source(draft)
        changed = self.commands.replace_body(draft)
        if draft != self.to_source_text():
            self.setPlainText(draft)
        self._baseline = draft
        self.refresh_source_statement_mapping()
        self.document().clearUndoRedoStacks()
        self.document().setModified(False)
        if changed:
            self.committed.emit()
        return changed

    def refresh(self) -> None:
        """在本地没有草稿时从项目文档刷新正文。"""
        if self.pending:
            return
        text = self.commands.read_body()
        if text == self._baseline:
            return
        position = self.textCursor().position()
        self.setPlainText(text)
        cursor = self.textCursor()
        cursor.setPosition(min(position, self.document().characterCount() - 1))
        self.setTextCursor(cursor)
        self.document().setModified(False)
        # ``setPlainText`` 会清理非空行尾随空白，基线必须跟随实际文本。
        self._baseline = self.to_source_text()
        self.refresh_source_statement_mapping()


__all__ = ["PlainBodyEditor"]
