from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from model.ast import DataType, Parameter, Program, Statement, Subroutine, Variable
from model.data_types import resolve_type
from state.document import ProjectDocument


SECTION_FIELDS = {
    "declaration": ("name", "return_type", "is_public", "is_package", "remark"),
    "parameters": ("name", "type", "is_by_ref", "is_nullable", "is_array", "remark"),
    "variables": ("name", "type", "is_static", "is_array", "remark"),
    "statements": ("text",),
}
DECLARATION_DIRECTIVES = {
    ".版本", ".项目", ".说明", ".程序集", ".子程序", ".参数", ".局部变量",
    ".全局变量", ".数据类型", ".成员",
}


class SubroutineEditor:
    """Qt-independent, validated commands addressing document nodes by stable ID."""

    def __init__(self, document: ProjectDocument, subroutine_id: str):
        self.document = document
        self.subroutine_id = subroutine_id

    def snapshot(self) -> Subroutine:
        return Subroutine.from_dict(self.document.get_subroutine(self.subroutine_id).to_dict())

    def _routine(self, program: Program) -> Subroutine:
        found = program.find_subroutine(self.subroutine_id)
        if found is None:
            raise KeyError(f"找不到子程序：{self.subroutine_id}")
        return found[1]

    def _rows(self, routine: Subroutine, section: str) -> list:
        if section not in SECTION_FIELDS:
            raise ValueError(f"不支持的表格区域：{section}")
        return [routine] if section == "declaration" else getattr(routine, section)

    def _commit(self, description: str, operation: Callable[[Program], None]) -> bool:
        return self.document.commit_validated(description, operation)

    def _assign(self, program: Program, node: Any, section: str, field: str, value: Any) -> None:
        if field not in SECTION_FIELDS[section]:
            raise ValueError(f"不允许修改字段：{field}")
        if field.startswith("is_"):
            if not isinstance(value, bool):
                raise ValueError("标志字段必须是布尔值")
        elif not isinstance(value, str):
            raise ValueError("文本字段必须是字符串")
        elif "\n" in value or "\r" in value:
            raise ValueError("单元格只能包含一行；多行代码请使用粘贴或插入代码行")
        elif field in {"type", "return_type"}:
            value = resolve_type(program, value, getattr(node, field), field == "return_type")
        elif field == "name":
            value = value.strip()
        elif field == "text":
            directive = value.strip().split(maxsplit=1)
            if directive and directive[0] in DECLARATION_DIRECTIVES:
                raise ValueError("声明不能作为代码行，请在声明、参数或变量表中编辑")
            if value != node.text:
                node.kind = self.document.serializer._statement_kind(value.strip())
                node.source_position = None
        setattr(node, field, value)

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        def operation(program: Program) -> None:
            rows = self._rows(self._routine(program), section)
            node = next((item for item in rows if item.id == node_id), None)
            if node is None:
                raise KeyError(f"找不到表格行：{node_id}")
            self._assign(program, node, section, field, value)

        return self._commit("修改表格单元格", operation)

    def _new_row(self, routine: Subroutine, section: str):
        if section == "statements":
            return Statement()
        if section not in {"parameters", "variables"}:
            raise ValueError("不能插入子程序声明行")
        used = {node.name for node in [*routine.parameters, *routine.variables]}
        prefix = "参数" if section == "parameters" else "变量"
        suffix = 1
        while f"{prefix}{suffix}" in used:
            suffix += 1
        factory = Parameter if section == "parameters" else Variable
        return factory(name=f"{prefix}{suffix}", type=DataType("整数型"))

    def insert_row(self, section: str, position: int | None = None) -> str:
        inserted_id = ""

        def operation(program: Program) -> None:
            nonlocal inserted_id
            routine = self._routine(program)
            rows = self._rows(routine, section)
            offset = len(rows) if position is None else position
            if not 0 <= offset <= len(rows):
                raise ValueError("插入位置超出表格范围")
            node = self._new_row(routine, section)
            rows.insert(offset, node)
            inserted_id = node.id

        self._commit("插入表格行", operation)
        return inserted_id

    def delete_rows(self, section: str, node_ids: Sequence[str]) -> bool:
        if section == "declaration":
            raise ValueError("不能删除子程序声明行")

        def operation(program: Program) -> None:
            rows = self._rows(self._routine(program), section)
            requested = set(node_ids)
            if not requested.issubset({node.id for node in rows}):
                raise KeyError("待删除的表格行已不存在")
            rows[:] = [node for node in rows if node.id not in requested]

        return self._commit("删除表格行", operation)

    def move_row(self, section: str, node_id: str, direction: int) -> bool:
        if section == "declaration" or direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(program: Program) -> None:
            rows = self._rows(self._routine(program), section)
            index = next((offset for offset, node in enumerate(rows) if node.id == node_id), None)
            if index is None:
                raise KeyError("待移动的表格行已不存在")
            destination = index + direction
            if 0 <= destination < len(rows):
                rows.insert(destination, rows.pop(index))

        return self._commit("移动表格行", operation)

    def paste_cells(self, section: str, row: int, column: int, matrix: Sequence[Sequence[Any]]) -> bool:
        fields = SECTION_FIELDS.get(section)
        if fields is None or not 0 <= column < len(fields):
            raise ValueError("粘贴位置无效")

        def operation(program: Program) -> None:
            routine = self._routine(program)
            rows = self._rows(routine, section)
            if not 0 <= row <= len(rows):
                raise ValueError("粘贴行超出范围")
            for offset, values in enumerate(matrix):
                if not values or column + len(values) > len(fields):
                    raise ValueError("粘贴列数超出表格范围")
                if row + offset == len(rows):
                    rows.append(self._new_row(routine, section))
                for field, value in zip(fields[column:], values):
                    if field.startswith("is_") and isinstance(value, str):
                        if value.strip().lower() not in {"1", "0", "true", "false", "是", "否", "", "✓"}:
                            raise ValueError("布尔列仅接受 1/0、true/false、是/否")
                        value = value.strip().lower() in {"1", "true", "是", "✓"}
                    self._assign(program, rows[row + offset], section, field, value)

        return self._commit("粘贴表格内容", operation)
