from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from copy import deepcopy
from typing import Any

from model.ast import Assembly, DataType, Parameter, Program, Statement, Subroutine, Variable
from model.data_types import resolve_type
from state.document import ProjectDocument

SECTION_FIELDS = {
    "assembly": ("name", "remark"),
    "global_variables": ("name", "type", "is_static", "is_array", "remark"),
    "declaration": ("name", "return_type", "is_public", "remark"),
    "parameters": ("name", "type", "is_by_ref", "is_nullable", "is_array", "remark"),
    "variables": ("name", "type", "is_static", "is_array", "remark"),
    "statements": ("text",),
}
DECLARATION_DIRECTIVES = {
    ".版本", ".项目", ".说明", ".程序集", ".子程序", ".参数", ".局部变量",
    ".全局变量", ".数据类型", ".成员",
}


class StructureEditor(ABC):
    """不依赖 Qt、通过稳定 ID 定位文档节点且带校验的编辑命令。"""

    def __init__(self, document: ProjectDocument, node_id: str):
        self.document = document
        self.node_id = node_id

    def snapshot(self):
        return deepcopy(self._scope(self.document.program))

    @abstractmethod
    def _scope(self, program: Program):
        """根据稳定节点 ID 解析可编辑范围。"""
        raise NotImplementedError

    def _rows(self, routine: Subroutine | Assembly, section: str) -> list:
        allowed = {"assembly", "global_variables"} if isinstance(routine, Assembly) else {"declaration", "parameters", "variables", "statements"}
        if section not in allowed:
            raise ValueError(f"不支持的表格区域：{section}")
        return [routine] if section in {"assembly", "declaration"} else getattr(routine, section)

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
                node.kind = self.document.serializer.classify_statement(value.strip())
                node.source_position = None
        if section == "assembly" and field == "name" and node.name != value:
            prefix = node.name + "."
            for assembly in program.assemblies:
                nodes: list[Subroutine | Parameter | Variable] = list(assembly.global_variables)
                for definition in assembly.type_definitions:
                    nodes.extend(definition.members)
                for routine in assembly.subroutines:
                    nodes.extend([routine, *routine.parameters, *routine.variables])
                for reference in nodes:
                    type_field = "return_type" if isinstance(reference, Subroutine) else "type"
                    data_type = getattr(reference, type_field)
                    if data_type.is_custom and data_type.qualified_name.startswith(prefix):
                        setattr(reference, type_field, DataType(data_type.name, value + "." + data_type.qualified_name[len(prefix):], True))
        setattr(node, field, value)

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        def operation(program: Program) -> None:
            rows = self._rows(self._scope(program), section)
            node = next((item for item in rows if item.id == node_id), None)
            if node is None:
                raise KeyError(f"找不到表格行：{node_id}")
            self._assign(program, node, section, field, value)

        return self._commit("修改表格单元格", operation)

    def _new_row(self, routine: Subroutine | Assembly, section: str) -> Statement | Parameter | Variable:
        if section == "statements":
            return Statement()
        if section not in {"parameters", "variables", "global_variables"}:
            raise ValueError("不能插入子程序声明行")
        if isinstance(routine, Assembly):
            name_nodes: Sequence[Parameter | Variable] = routine.global_variables
        else:
            name_nodes = (*routine.parameters, *routine.variables)
        used = {node.name for node in name_nodes}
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
            routine = self._scope(program)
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
        if section in {"assembly", "declaration"}:
            raise ValueError("不能删除子程序声明行")

        def operation(program: Program) -> None:
            rows = self._rows(self._scope(program), section)
            requested = set(node_ids)
            if not requested.issubset({node.id for node in rows}):
                raise KeyError("待删除的表格行已不存在")
            rows[:] = [node for node in rows if node.id not in requested]

        return self._commit("删除表格行", operation)

    def move_row(self, section: str, node_id: str, direction: int) -> bool:
        if section in {"assembly", "declaration"} or direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(program: Program) -> None:
            rows = self._rows(self._scope(program), section)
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
            routine = self._scope(program)
            rows = self._rows(routine, section)
            if not 0 <= row <= len(rows):
                raise ValueError("粘贴行超出范围")
            for offset, values in enumerate(matrix):
                if not values or column + len(values) > len(fields):
                    raise ValueError("粘贴列数超出表格范围")
                if row + offset == len(rows):
                    rows.append(self._new_row(routine, section))
                for field, value in zip(fields[column:], values):
                    assigned_value: object = value
                    if field.startswith("is_") and isinstance(value, str):
                        if value.strip().lower() not in {"1", "0", "true", "false", "是", "否", "", "✓"}:
                            raise ValueError("布尔列仅接受 1/0、true/false、是/否")
                        assigned_value = value.strip().lower() in {"1", "true", "是", "✓"}
                    self._assign(program, rows[row + offset], section, field, assigned_value)

        return self._commit("粘贴表格内容", operation)


class SubroutineEditor(StructureEditor):
    def _scope(self, program: Program) -> Subroutine:
        found = program.find_subroutine(self.node_id)
        if found is None:
            raise KeyError(f"找不到子程序：{self.node_id}")
        return found[1]

    def read_body(self) -> str:
        return "\n".join(self.document.serializer.statement_source(node) for node in self.snapshot().statements)

    def replace_body(self, text: str) -> bool:
        if not isinstance(text, str):
            raise ValueError("代码正文必须是字符串")  # noqa: TRY004

        def operation(program: Program) -> None:
            routine = self._scope(program)
            if text == self.read_body():
                return
            statements = self.document.serializer.deserialize_statements(text)
            for statement in statements:
                self._assign(program, statement, "statements", "text", statement.text)
                statement.source_position = None
            self.document._preserve_statement_ids(routine.statements, statements)
            routine.statements = statements

        return self._commit("编辑代码正文", operation)


class AssemblyEditor(StructureEditor):
    def _scope(self, program: Program) -> Assembly:
        assembly = next((node for node in program.assemblies if node.id == self.node_id), None)
        if assembly is None:
            raise KeyError(f"找不到程序集：{self.node_id}")
        return assembly

    def add_subroutine(self, name: str | None = None) -> str:
        routine = Subroutine()

        def operation(program: Program) -> None:
            assembly = self._scope(program)
            used = {node.name for node in assembly.subroutines}
            requested_name = name.strip() if name is not None else ""
            if (
                name is None
                and program.metadata.get("project_template") == "blank"
                and program.metadata.get("target_kind", "executable") == "executable"
                and not any(program.all_subroutines())
            ):
                requested_name = "_启动子程序"
            if name is not None or requested_name:
                if not requested_name:
                    raise ValueError("子程序名称不能为空")
                if requested_name in used:
                    raise ValueError(f"子程序名称重复：{requested_name}")
                routine.name = requested_name
                assembly.subroutines.append(routine)
                return
            suffix = 1
            while f"子程序{suffix}" in used:
                suffix += 1
            routine.name = f"子程序{suffix}"
            assembly.subroutines.append(routine)

        self._commit("新建子程序", operation)
        return routine.id

    def delete_subroutine(self, subroutine_id: str) -> bool:
        def operation(program: Program) -> None:
            assembly = self._scope(program)
            if not any(node.id == subroutine_id for node in assembly.subroutines):
                raise KeyError("待删除的子程序已不存在")
            assembly.subroutines[:] = [node for node in assembly.subroutines if node.id != subroutine_id]

        return self._commit("删除子程序", operation)
