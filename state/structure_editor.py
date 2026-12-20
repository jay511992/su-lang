from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import replace
from typing import Any, cast

from model import project_metadata
from model.ast import (
    Assembly,
    Constant,
    DataType,
    Parameter,
    Program,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.data_types import resolve_type
from model.declarations import is_blank_name, named_declarations
from model.identifiers import is_identifier
from model.project_entry import (
    STARTUP_NAME,
    has_project_entry_rule,
    is_window_project,
    startup_candidates,
    startup_routine,
)
from model.resources import RESOURCE_DIRECTIVE_KINDS, ProjectResource, normalize_resource_kind
from state.document import ProjectDocument

SECTION_FIELDS = {
    "assembly": ("name", "base_class", "remark"),
    "assembly_variables": ("name", "type", "is_static", "is_array", "remark"),
    "global_variables": ("name", "type", "is_static", "is_array", "remark"),
    "declaration": ("name", "return_type", "is_public", "remark"),
    "parameters": ("name", "type", "is_by_ref", "is_nullable", "is_array", "remark"),
    "variables": ("name", "type", "is_static", "is_array", "remark"),
    "type_definitions": ("name", "is_public", "remark"),
    "members": ("name", "type", "is_array", "remark"),
    "constants": ("name", "value", "is_public", "remark"),
    "statements": ("text",),
    "resources": ("name", "kind", "resource_id", "path", "is_public", "remark"),
    "dll_commands": ("name", "return_type", "library", "function", "is_public", "remark"),
    "dll_parameters": ("name", "type", "by_ref", "is_array", "remark"),
}
DECLARATION_DIRECTIVES = {
    ".版本", ".项目", ".说明", ".程序集", ".程序集变量", ".类模块", ".类成员",
    ".全局变量", ".子程序", ".参数", ".局部变量", ".数据类型", ".成员", ".资源",
    *(f".{name}" for name in RESOURCE_DIRECTIVE_KINDS),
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

    def _rows(self, routine: Subroutine | Assembly | TypeDefinition | Program, section: str) -> list[Any]:
        if section == "constants":
            if not isinstance(routine, Program):
                raise ValueError("常量表必须属于项目")
            return routine.constants
        if section == "resources":
            if not isinstance(routine, Program):
                raise ValueError("资源表必须属于项目")
            return routine.resources
        if isinstance(routine, Assembly):
            allowed = {"assembly", "assembly_variables", "global_variables", "type_definitions"}
        elif isinstance(routine, TypeDefinition):
            allowed = {"type_definitions", "members"}
        else:
            allowed = {"declaration", "parameters", "variables", "statements"}
        if section not in allowed:
            raise ValueError(f"不支持的表格区域：{section}")
        if section in {"assembly", "declaration"}:
            return [routine]
        if section == "type_definitions" and isinstance(routine, TypeDefinition):
            return [routine]
        return getattr(routine, section)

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
        elif field in {"name", "base_class"}:
            value = value.strip()
        elif section == "resources" and field == "kind":
            value = normalize_resource_kind(value)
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
                nodes: list[Subroutine | Parameter | Variable] = [
                    *assembly.global_variables,
                    *assembly.assembly_variables,
                ]
                for definition in assembly.type_definitions:
                    nodes.extend(definition.members)
                for routine in assembly.subroutines:
                    nodes.extend([routine, *routine.parameters, *routine.variables])
                for reference in nodes:
                    type_field = "return_type" if isinstance(reference, Subroutine) else "type"
                    data_type = getattr(reference, type_field)
                    if node.is_class and (data_type.qualified_name or data_type.name) == node.name:
                        setattr(reference, type_field, DataType(value, value, True))
                    if data_type.is_custom and data_type.qualified_name.startswith(prefix):
                        setattr(reference, type_field, DataType(data_type.name, value + "." + data_type.qualified_name[len(prefix):], True))
                if node.is_class:
                    for assembly in program.assemblies:
                        if assembly.base_class == node.name:
                            assembly.base_class = value
        setattr(node, field, value)

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        if (
            field in {"name", "base_class"}
            and isinstance(value, str)
            and not is_blank_name(value)
            and not is_identifier(value.strip())
        ):
                raise ValueError(f"名称只能包含汉字、英文字母、数字和半角下划线，且不能以数字开头：{value}")

        scope = self._existing_scope(self.document.program) if isinstance(self, DeclarationFileEditor) else None
        if scope is not None and section in {"global_variables", "type_definitions"}:
            return AssemblyEditor(self.document, scope.id).update_field(section, node_id, field, value)
        if self._uses_local_declaration_rows(section) and field in {
            "name", "remark", "type", "is_public", "is_by_ref", "is_nullable", "is_array", "is_static",
        }:
            program = self.document.program
            scope = self._scope(program)
            rows = list(self._rows(scope, section))
            node = next((item for item in rows if item.id == node_id), None)
            if node is None:
                raise KeyError(f"找不到表格行：{node_id}")
            updated_node = replace(node)
            self._assign(program, updated_node, section, field, value)
            if node == updated_node:
                return False
            if field == "name":
                self._validate_unique_name(rows, updated_node.name, node_id)
            if scope is node:
                updated = updated_node
            else:
                rows[rows.index(node)] = updated_node
                updated = replace(scope, **{section: rows})
            if isinstance(updated, Assembly) and updated.is_class and section == "assembly_variables" and field in {"type", "is_static"}:
                from model.class_symbols import class_dependency_order

                class_dependency_order(replace(program, assemblies=[
                    updated if item is scope else item for item in program.assemblies
                ]))
            if isinstance(updated, Subroutine) and section == "parameters" and field != "name":
                found = program.find_subroutine(updated.id)
                if found is not None and found[0].is_class:
                    from model.class_symbols import LIFECYCLE_METHODS

                    if updated.name in LIFECYCLE_METHODS and named_declarations(updated.parameters):
                        raise ValueError("生命周期方法不能声明参数或返回值")
            self._commit_declaration_scope(scope, updated, "修改表格单元格")
            return True

        def operation(program: Program) -> None:
            rows = self._rows(self._scope(program), section)
            node = next((item for item in rows if item.id == node_id), None)
            if node is None:
                raise KeyError(f"找不到表格行：{node_id}")
            if field == "name" and not is_blank_name(value):
                normalized = value.strip().casefold()
                if any(
                    item.id != node_id
                    and isinstance(getattr(item, "name", None), str)
                    and getattr(item, "name", "").strip().casefold() == normalized
                    for item in rows
                ):
                    raise ValueError(f"名称重复：{value.strip()}")
            self._assign(program, node, section, field, value)

        # 清空声明与插入空白占位行一致：记录撤销，但不启动项目校验。
        if field == "name" and is_blank_name(value):
            return self.document.commit("修改表格单元格", operation)
        if field == "name":
            return self.document.commit("修改表格单元格", operation)
        return self._commit("修改表格单元格", operation)

    @staticmethod
    def _validate_unique_name(rows: Sequence, name: str, node_id: str) -> None:
        normalized = name.strip().casefold()
        if normalized and any(
            item.id != node_id and isinstance(item.name, str) and item.name.strip().casefold() == normalized
            for item in rows
        ):
            raise ValueError(f"名称重复：{name.strip()}")

    def _new_row(
        self,
        routine: Subroutine | Assembly | TypeDefinition | Program,
        section: str,
        *,
        blank_name: bool = False,
    ) -> Statement | Parameter | Variable | TypeDefinition | ProjectResource | Constant:
        if section == "constants":
            if not isinstance(routine, Program):
                raise ValueError("常量表必须属于项目")
            used = {node.name.casefold() for node in routine.constants}
            suffix = 1
            while f"常量{suffix}".casefold() in used:
                suffix += 1
            return Constant(name="" if blank_name else f"常量{suffix}")
        if section == "resources":
            return ProjectResource()
        if section == "statements":
            return Statement()
        if section == "type_definitions":
            if not isinstance(routine, Assembly):
                raise ValueError("数据类型表必须属于程序集")
            used = {node.name.casefold() for node in routine.type_definitions}
            suffix = 1
            while f"数据类型{suffix}".casefold() in used:
                suffix += 1
            return TypeDefinition(
                name="" if blank_name else f"数据类型{suffix}",
                kind="" if blank_name else "struct",
            )
        if section not in {"parameters", "variables", "assembly_variables", "global_variables", "members"}:
            raise ValueError("不能插入子程序声明行")
        factory = Parameter if section == "parameters" else Variable
        if blank_name:
            return factory(name="", type=DataType(""))
        name_nodes: Sequence[Parameter | Variable]
        if section == "members":
            if not isinstance(routine, TypeDefinition):
                raise ValueError("成员表必须属于数据类型")
            name_nodes = routine.members
        elif isinstance(routine, Assembly):
            name_nodes = getattr(routine, section)
        elif isinstance(routine, Subroutine):
            name_nodes = (*routine.parameters, *routine.variables)
        else:
            raise ValueError("参数和变量表必须属于子程序")
        used = {node.name.casefold() for node in name_nodes}
        if section == "assembly_variables" and isinstance(routine, Assembly) and routine.is_class:
            used.add(routine.name.casefold())
            used.update(method.name.casefold() for method in routine.subroutines)
        prefix = {
            "parameters": "参数",
            "members": "成员",
            "assembly_variables": "类成员" if isinstance(routine, Assembly) and routine.is_class else "程序集变量",
            "global_variables": "全局变量",
        }.get(section, "变量")
        suffix = 1
        while f"{prefix}{suffix}".casefold() in used:
            suffix += 1
        return factory(
            name=f"{prefix}{suffix}", type=DataType("整数型"),
        )

    def insert_row(
        self,
        section: str,
        position: int | None = None,
        *,
        blank_name: bool = False,
    ) -> str:
        if isinstance(self, DeclarationFileEditor) and section in {"global_variables", "type_definitions"}:
            assembly = self._existing_scope(self.document.program)
            if assembly is not None:
                return AssemblyEditor(self.document, assembly.id).insert_row(section, position, blank_name=blank_name)
        if self._uses_local_declaration_rows(section) and section != "declaration" and not (
            isinstance(self, TypeDefinitionEditor) and section == "type_definitions"
        ):
            return self._edit_declaration_rows(section, position, blank_name=blank_name)
        inserted_id = ""

        def operation(program: Program) -> None:
            nonlocal inserted_id
            routine = self._scope(program)
            rows = self._rows(routine, section)
            offset = len(rows) if position is None else position
            if not 0 <= offset <= len(rows):
                raise ValueError("插入位置超出表格范围")
            node = self._new_row(routine, section, blank_name=blank_name)
            if section == "resources" and isinstance(node, ProjectResource):
                node.resource_id = self._next_resource_id(rows)
            rows.insert(offset, node)
            inserted_id = node.id

        # 特殊的“在函数名/数据类型名后回车新增”先创建空名称行，
        # 由随后打开的单元格编辑器填写名称；普通新增继续走完整校验。
        if blank_name:
            self.document.commit("插入表格行", operation)
        else:
            self._commit("插入表格行", operation)
        return inserted_id

    def update_name_and_insert(
        self,
        section: str,
        node_id: str,
        name: str,
        target_section: str,
        position: int,
    ) -> str:
        """回车时一次提交名称和下一空行，保留完整项目撤销快照。"""
        if not isinstance(name, str):
            raise TypeError("名称必须是文本")
        if not is_blank_name(name) and not is_identifier(name.strip()):
            raise ValueError(f"名称不符合标识符规则：{name}")
        if isinstance(self, DeclarationFileEditor) and section == target_section == "global_variables":
            assembly = self._existing_scope(self.document.program)
            if assembly is not None:
                return AssemblyEditor(self.document, assembly.id).update_name_and_insert(
                    section, node_id, name, target_section, position,
                )
        if (
            isinstance(self, AssemblyEditor) and section == target_section
            and section in {"global_variables", "assembly_variables"}
        ) or (
            isinstance(self, TypeDefinitionEditor) and target_section == "members"
            and section in {"type_definitions", "members"}
        ) or (
            isinstance(self, SubroutineEditor) and section == target_section and section in {"parameters", "variables"}
        ):
            return self._edit_declaration_rows(
                target_section, position, blank_name=True, renamed=(section, node_id, name),
            )
        inserted_id = ""

        def operation(program: Program) -> None:
            nonlocal inserted_id
            scope = self._scope(program)
            rows = self._rows(scope, section)
            node = next((item for item in rows if item.id == node_id), None)
            if node is None:
                raise KeyError(f"找不到表格行：{node_id}")
            normalized = name.strip().casefold()
            if normalized and any(
                item.id != node_id
                and getattr(item, "name", "").strip().casefold() == normalized
                for item in rows
            ):
                raise ValueError(f"名称重复：{name.strip()}")
            self._assign(program, node, section, "name", name)
            target_rows = self._rows(scope, target_section)
            if not 0 <= position <= len(target_rows):
                raise ValueError("插入位置超出表格范围")
            inserted = self._new_row(scope, target_section, blank_name=True)
            target_rows.insert(position, inserted)
            inserted_id = inserted.id

        self.document.commit("回车修改名称并插入表格行", operation)
        return inserted_id

    def _uses_local_declaration_rows(self, section: str) -> bool:
        return (
            isinstance(self, AssemblyEditor) and section in {"global_variables", "assembly_variables", "type_definitions"}
        ) or (isinstance(self, TypeDefinitionEditor) and section in {"type_definitions", "members"}) or (
            isinstance(self, SubroutineEditor) and section in {"declaration", "parameters", "variables"}
        )

    def _edit_declaration_rows(
        self, section: str, position: int | None, *, blank_name: bool,
        renamed: tuple[str, str, str] | None = None,
    ) -> str:
        """只复制受影响的声明列表，回车改名和新增仍是一笔事务。"""
        program = self.document.program
        scope = self._scope(program)
        rows = list(self._rows(scope, section))
        updated = replace(scope, **{section: rows})
        if renamed is not None:
            source_section, node_id, name = renamed
            if source_section == section:
                row = next((index for index, item in enumerate(rows) if item.id == node_id), None)
                if row is None:
                    raise KeyError(f"找不到表格行：{node_id}")
                self._validate_unique_name(rows, name, node_id)
                rows[row] = replace(rows[row])
                node = rows[row]
            else:
                if updated.id != node_id:
                    raise KeyError(f"找不到表格行：{node_id}")
                node = updated
            self._assign(program, node, source_section, "name", name)
        offset = len(rows) if position is None else position
        if not 0 <= offset <= len(rows):
            raise ValueError("插入位置超出表格范围")
        node = self._new_row(updated, section, blank_name=blank_name)
        rows.insert(offset, node)
        description = "回车修改名称并插入表格行" if renamed is not None else "插入表格行"
        self._commit_declaration_scope(scope, updated, description)
        return node.id

    def _commit_declaration_scope(self, scope, updated, description: str) -> None:
        program = self.document.program
        if isinstance(updated, Subroutine):
            found = program.find_subroutine(updated.id)
            assert found is not None
            assembly, routine = found
            self.document.replace_subroutine_declaration(
                assembly.id, updated, assembly.subroutines.index(routine), description,
            )
            return
        if isinstance(updated, TypeDefinition):
            assembly = next(item for item in program.assemblies if any(item_type is scope for item_type in item.type_definitions))
            updated = replace(assembly, type_definitions=[
                updated if item is scope else item for item in assembly.type_definitions
            ])
        self.document.commit_declarations(description, assembly=updated)

    def delete_rows(self, section: str, node_ids: Sequence[str]) -> bool:
        if section in {"assembly", "declaration"}:
            raise ValueError("不能删除子程序声明行")

        def operation(program: Program) -> None:
            routine = self._scope(program)
            if section == "type_definitions" and not isinstance(routine, Assembly):
                raise ValueError("不能删除数据类型声明行")
            rows = self._rows(routine, section)
            requested = set(node_ids)
            if not requested.issubset({node.id for node in rows}):
                raise KeyError("待删除的表格行已不存在")
            rows[:] = [node for node in rows if node.id not in requested]

        return self._commit("删除表格行", operation)

    def serialize_rows(self, section: str, node_ids: Sequence[str]) -> str:
        """按当前表格顺序把指定行导出为易源码。"""
        scope = self.snapshot()
        rows = self._rows(scope, section)
        requested = set(node_ids)
        if not requested:
            return ""
        if not requested.issubset({node.id for node in rows}):
            raise KeyError("待复制的表格行已不存在")
        return self.document.serializer.serialize_table_rows(
            section,
            [node for node in rows if node.id in requested],
            is_class=isinstance(scope, Assembly) and scope.is_class,
        )

    def move_row(self, section: str, node_id: str, direction: int) -> bool:
        if section in {"assembly", "declaration"} or direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(program: Program) -> None:
            routine = self._scope(program)
            if section == "type_definitions" and not isinstance(routine, Assembly):
                raise ValueError("不支持的数据类型移动操作")
            rows = self._rows(routine, section)
            index = next((offset for offset, node in enumerate(rows) if node.id == node_id), None)
            if index is None:
                raise KeyError("待移动的表格行已不存在")
            destination = index + direction
            if 0 <= destination < len(rows):
                rows.insert(destination, rows.pop(index))

        return self._commit("移动表格行", operation)

    def move_rows(self, section: str, node_ids: Sequence[str], direction: int) -> bool:
        """一次移动多条选中行，并保持它们原有的相对顺序。"""
        if section in {"assembly", "declaration"} or direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(program: Program) -> None:
            routine = self._scope(program)
            if section == "type_definitions" and not isinstance(routine, Assembly):
                raise ValueError("不支持的数据类型移动操作")
            rows = self._rows(routine, section)
            selected = set(node_ids)
            if not selected:
                return
            if not selected.issubset({node.id for node in rows}):
                raise KeyError("待移动的表格行已不存在")
            indexes = (
                range(1, len(rows))
                if direction < 0
                else range(len(rows) - 2, -1, -1)
            )
            for index in indexes:
                destination = index + direction
                if rows[index].id in selected and rows[destination].id not in selected:
                    rows[index], rows[destination] = rows[destination], rows[index]

        return self._commit("移动选中表格行", operation)

    def paste_source_rows(self, section: str, position: int, source: str) -> list[str]:
        """解析并原子插入易源码行；任一行无效时整体回滚。"""
        pasted_type_name = ""
        parsed: list[Any]
        if section == "members" and any(
            line.strip().startswith(".数据类型")
            for line in str(source).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        ):
            # 成员表也允许粘贴完整的数据类型代码。这样从数据类型表复制的
            # “.数据类型 + .成员”代码可以直接落到当前类型，而不必手动删掉
            # 类型声明行；类型名称用于校验粘贴目标，成员仍归当前类型维护。
            type_rows = self.document.serializer.deserialize_table_rows(
                "type_definitions", source
            )
            if len(type_rows) != 1:
                raise ValueError("成员表一次只能粘贴一个数据类型代码块")
            pasted_type_name = type_rows[0].name
            parsed = list(type_rows[0].members)
        else:
            scope = self.snapshot()
            parsed = list(self.document.serializer.deserialize_table_rows(
                section,
                source,
                is_class=isinstance(scope, Assembly) and scope.is_class,
            ))
        inserted_ids: list[str] = []

        def operation(program: Program) -> None:
            nonlocal inserted_ids
            routine = self._scope(program)
            rows = self._rows(routine, section)
            if not 0 <= position <= len(rows):
                raise ValueError("粘贴行超出范围")
            if section == "members" and pasted_type_name:
                if not isinstance(routine, TypeDefinition):
                    raise ValueError("成员表必须属于数据类型")
                if pasted_type_name != routine.name:
                    raise ValueError(
                        f"粘贴的数据类型“{pasted_type_name}”与当前类型“{routine.name}”不一致"
                    )
            if section in {"assembly", "declaration"} or (
                section == "type_definitions" and isinstance(routine, TypeDefinition)
            ):
                if position >= len(rows) or len(parsed) != 1:
                    raise ValueError("当前声明表一次只能替换一条声明")
                source_node = parsed[0]
                target = rows[position]
                for field in SECTION_FIELDS[section]:
                    value = getattr(source_node, field)
                    if isinstance(value, DataType):
                        value = value.name
                    self._assign(program, target, section, field, value)
                if section == "type_definitions" and isinstance(
                    source_node, TypeDefinition
                ):
                    # 数据类型声明表的行下方有独立成员表。粘贴完整类型代码
                    # 时保留声明字段，并把解析出的成员追加到当前类型，避免
                    # 原先只更新名称/类别而丢弃成员。
                    members = deepcopy(source_node.members)
                    if not is_blank_name(target.name):
                        for member in named_declarations(members):
                            member.type = resolve_type(
                                program, member.type.name, DataType(""), False
                            )
                    target.members.extend(members)
                inserted_ids = [target.id]
                return

            nodes = deepcopy(parsed)
            if section == "resources":
                used = {node.resource_id for node in rows if isinstance(node, ProjectResource)}
                next_id = int(self._next_resource_id(rows))
                for node in nodes:
                    if isinstance(node, ProjectResource) and not node.resource_id:
                        while str(next_id) in used:
                            next_id += 1
                        node.resource_id = str(next_id)
                        used.add(str(next_id))
                        next_id += 1
            for node in nodes:
                if isinstance(node, (Parameter, Variable, TypeDefinition)) and is_blank_name(node.name):
                    continue
                if isinstance(node, (Parameter, Variable)):
                    node.type = resolve_type(program, node.type.name, DataType(""), False)
                elif isinstance(node, TypeDefinition):
                    for member in named_declarations(node.members):
                        member.type = resolve_type(
                            program, member.type.name, DataType(""), False
                        )
                elif isinstance(node, Statement):
                    self._assign(program, node, "statements", "text", node.text)
                    node.source_position = None
            rows[position:position] = nodes
            inserted_ids = [node.id for node in nodes]

        self._commit("粘贴易源码行", operation)
        return inserted_ids

    @staticmethod
    def _next_resource_id(rows: Sequence[object]) -> str:
        used = {
            int(node.resource_id)
            for node in rows
            if isinstance(node, ProjectResource) and node.resource_id.isdecimal()
        }
        value = 2000
        while value in used:
            value += 1
        return str(value)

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
                    node = self._new_row(routine, section)
                    if section == "resources" and isinstance(node, ProjectResource):
                        node.resource_id = self._next_resource_id(rows)
                    rows.append(node)
                for field, value in zip(fields[column:], values):
                    assigned_value: object = value
                    if field.startswith("is_") and isinstance(value, str):
                        if value.strip().lower() not in {"1", "0", "true", "false", "是", "否", "", "✓"}:
                            raise ValueError("布尔列仅接受 1/0、true/false、是/否")
                        assigned_value = value.strip().lower() in {"1", "true", "是", "✓"}
                    self._assign(program, rows[row + offset], section, field, assigned_value)

        return self._commit("粘贴表格内容", operation)


class ResourceEditor(StructureEditor):
    """资源表命令适配器，复用结构表事务和撤销历史。"""

    def _scope(self, program: Program) -> Program:
        return program

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        if section != "resources":
            return super().update_field(section, node_id, field, value)
        program = self.document.program
        rows = list(program.resources)
        position = next((index for index, item in enumerate(rows) if item.id == node_id), None)
        if position is None:
            raise KeyError(f"找不到表格行：{node_id}")
        updated = replace(rows[position])
        self._assign(program, updated, section, field, value)
        if updated == rows[position]:
            return False
        if field == "name":
            if not is_blank_name(updated.name) and not is_identifier(updated.name):
                raise ValueError(f"资源名称不符合标识符规则：{updated.name}")
            self._validate_unique_name(rows, updated.name, node_id)
        elif field in {"kind", "path", "resource_id"}:
            root = self.document.path.parent if self.document.path is not None else None
            errors = [item.message for item in self.document.validator.validate_resource_edit(program, updated, root)
                      if item.level == "error"]
            if errors:
                raise ValueError("\n".join(errors))
        rows[position] = updated
        self.document.commit_declarations("修改表格单元格", project_rows=("resources", rows))
        return True

    def serialize_rows(self, section: str, node_ids: Sequence[str]) -> str:
        if section != "resources":
            return super().serialize_rows(section, node_ids)
        rows = [item for item in self.document.program.resources if item.id in set(node_ids)]
        return self.document.serializer.serialize_table_rows("resources", rows)


class ProjectConstantEditor(StructureEditor):
    """工程常量表命令适配器；模块常量只读，不进入工程常量表。"""

    def _scope(self, program: Program) -> Program:
        return program

    def _module_constant_ids(self, program: Program | None = None) -> set[str]:
        source = program or self.document.program
        mapping = source.metadata.get("module_constant_ids")
        if not isinstance(mapping, dict):
            return set()
        result: set[str] = set()
        for values in mapping.values():
            if isinstance(values, (list, tuple, set)):
                result.update(str(item) for item in values)
        return result

    def _rows(self, routine: Subroutine | Assembly | TypeDefinition | Program, section: str) -> list[Any]:
        rows = super()._rows(routine, section)
        if section != "constants":
            return rows
        # 父类在 constants 段已校验 routine 必为 Program，此处沿用同一契约。
        hidden = self._module_constant_ids(cast(Program, routine))
        return [item for item in rows if item.id not in hidden]

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        if section != "constants":
            return super().update_field(section, node_id, field, value)
        program = self.document.program
        rows = list(program.constants)
        position = next((index for index, item in enumerate(rows) if item.id == node_id), None)
        if position is None or node_id in self._module_constant_ids(program):
            raise KeyError(f"找不到表格行：{node_id}")
        updated = replace(rows[position])
        self._assign(program, updated, section, field, value)
        if field == "name":
            if not is_blank_name(updated.name) and not is_identifier(updated.name):
                raise ValueError(f"常量名称不符合标识符规则：{updated.name}")
            self._validate_unique_name(rows, updated.name, node_id)
        if updated == rows[position]:
            return False
        rows[position] = updated
        self.document.commit_declarations("修改表格单元格", project_rows=("constants", rows))
        return True

    def insert_row(
        self,
        section: str,
        position: int | None = None,
        *,
        blank_name: bool = False,
    ) -> str:
        if section != "constants":
            return super().insert_row(section, position, blank_name=blank_name)
        program = self.document.program
        visible = self._rows(program, section)
        offset = len(visible) if position is None else position
        if not 0 <= offset <= len(visible):
            raise ValueError("插入位置超出表格范围")
        node = cast(Constant, self._new_row(program, section, blank_name=blank_name))
        rows = list(program.constants)
        rows.insert(rows.index(visible[offset]) if offset < len(visible) else len(rows), node)
        self.document.commit_declarations("插入表格行", project_rows=("constants", rows))
        return node.id

    def update_name_and_insert(
        self, section: str, node_id: str, name: str, target_section: str, position: int,
    ) -> str:
        if section != "constants" or target_section != section:
            return super().update_name_and_insert(section, node_id, name, target_section, position)
        if not isinstance(name, str):
            raise TypeError("名称必须是文本")
        if not is_blank_name(name) and not is_identifier(name.strip()):
            raise ValueError(f"常量名称不符合标识符规则：{name}")
        program = self.document.program
        visible = self._rows(program, section)
        if not 0 <= position <= len(visible):
            raise ValueError("插入位置超出表格范围")
        current = next((item for item in visible if item.id == node_id), None)
        if current is None:
            raise KeyError(f"找不到表格行：{node_id}")
        self._validate_unique_name(program.constants, name, node_id)
        updated = replace(current)
        self._assign(program, updated, section, "name", name)
        rows = list(program.constants)
        offset = rows.index(visible[position]) if position < len(visible) else len(rows)
        rows[rows.index(current)] = updated
        added = Constant(name="")
        rows.insert(offset, added)
        self.document.commit_declarations("回车修改名称并插入表格行", project_rows=("constants", rows))
        return added.id

    def delete_rows(self, section: str, node_ids: Sequence[str]) -> bool:
        if section != "constants":
            return super().delete_rows(section, node_ids)
        requested = set(node_ids)

        def operation(program: Program) -> None:
            hidden = self._module_constant_ids(program)
            if requested & hidden:
                raise ValueError("模块常量只读，不能在工程常量表中删除")
            existing = {item.id for item in program.constants}
            if not requested.issubset(existing):
                raise KeyError("待删除的表格行已不存在")
            program.constants[:] = [
                item for item in program.constants if item.id not in requested
            ]

        return self._commit("删除表格行", operation)

    def paste_source_rows(self, section: str, position: int, source: str) -> list[str]:
        if section != "constants":
            return super().paste_source_rows(section, position, source)
        parsed = [cast(Constant, item) for item in self.document.serializer.deserialize_table_rows("constants", source)]
        if not parsed:
            raise ValueError("粘贴内容中没有可用的常量声明")
        inserted_ids: list[str] = []

        def operation(program: Program) -> None:
            nonlocal inserted_ids
            visible = self._rows(program, section)
            if not 0 <= position <= len(visible):
                raise ValueError("粘贴行超出范围")
            used = {item.name.strip().casefold() for item in program.constants}
            nodes = deepcopy(parsed)
            for node in nodes:
                normalized = node.name.strip().casefold()
                if normalized in used:
                    raise ValueError(f"名称重复：{node.name.strip()}")
                used.add(normalized)
            anchor = visible[position] if position < len(visible) else None
            offset = program.constants.index(anchor) if anchor is not None else len(program.constants)
            program.constants[offset:offset] = nodes
            inserted_ids = [node.id for node in nodes]

        self._commit("粘贴易源码行", operation)
        return inserted_ids

    def move_row(self, section: str, node_id: str, direction: int) -> bool:
        if section != "constants":
            return super().move_row(section, node_id, direction)
        if direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(program: Program) -> None:
            visible = self._rows(program, section)
            index = next(
                (offset for offset, item in enumerate(visible) if item.id == node_id),
                -1,
            )
            if index < 0:
                raise KeyError(f"找不到表格行：{node_id}")
            target = index + direction
            if not 0 <= target < len(visible):
                return
            node = visible[index]
            anchor = visible[target]
            program.constants.remove(node)
            if direction > 0:
                program.constants.insert(program.constants.index(anchor) + 1, node)
            else:
                program.constants.insert(program.constants.index(anchor), node)

        return self._commit("移动表格行", operation)


class SubroutineEditor(StructureEditor):
    def _scope(self, program: Program) -> Subroutine:
        found = program.find_subroutine(self.node_id)
        if found is None:
            raise KeyError(f"找不到子程序：{self.node_id}")
        return found[1]

    def update_name_and_insert(
        self, section: str, node_id: str, name: str, target_section: str, position: int,
    ) -> str:
        if section != "declaration" or target_section != "parameters" or self.node_id != node_id:
            return super().update_name_and_insert(section, node_id, name, target_section, position)
        if not isinstance(name, str):
            raise TypeError("名称必须是文本")
        if not is_blank_name(name) and not is_identifier(name.strip()):
            raise ValueError(f"名称不符合标识符规则：{name}")
        return self._edit_declaration_rows(
            target_section, position, blank_name=True, renamed=(section, node_id, name),
        )

    def read_body(self) -> str:
        return self._body_source(self.document.program)

    def _body_source(self, program: Program) -> str:
        # 正文读取只做序列化，不会修改 AST；直接读取当前作用域，
        # 避免每次创建正文编辑器都深拷贝整个子程序。
        routine = self._scope(program)
        return "\n".join(
            self.document.serializer.statement_source(node)
            for node in routine.statements
        )

    def replace_body(self, text: str) -> bool:
        return self._commit("编辑代码正文", lambda program: self.apply_body(program, text))

    def apply_body(self, program: Program, text: str, *, baseline: str | None = None) -> None:
        """在调用方的事务副本上应用一份正文，支持多份草稿共用一次校验。"""
        if not isinstance(text, str):
            raise ValueError("代码正文必须是字符串")  # noqa: TRY004
        current = self._body_source(program)
        if baseline is not None and current != baseline:
            raise ValueError("正文已由其他操作修改")
        if text == current:
            return
        routine = self._scope(program)
        statements = self.document.serializer.deserialize_statements(text)
        for statement in statements:
            self._assign(program, statement, "statements", "text", statement.text)
            statement.source_position = None
        self.document._preserve_statement_ids(routine.statements, statements)
        routine.statements = statements


class AssemblyEditor(StructureEditor):
    def _scope(self, program: Program) -> Assembly:
        assembly = next((node for node in program.assemblies if node.id == self.node_id), None)
        if assembly is None:
            raise KeyError(f"找不到程序集：{self.node_id}")
        return assembly

    def add_subroutine(
        self,
        name: str | None = None,
        *,
        position: int | None = None,
    ) -> str:
        routine = Subroutine()
        assembly = self._scope(self.document.program)
        used = {node.name for node in assembly.subroutines}
        offset = len(assembly.subroutines) if position is None else position
        requested_name = name.strip() if name is not None else ""
        program = self.document.program
        if not assembly.is_class and not is_window_project(program) and has_project_entry_rule(program):
            if name is None and not startup_candidates(program):
                requested_name = STARTUP_NAME
            if requested_name == STARTUP_NAME:
                routine = startup_routine(public=project_metadata.target_kind(program.metadata) != "executable")
        if name is not None or requested_name:
            if requested_name and requested_name in used:
                raise ValueError(f"子程序名称重复：{requested_name}")
            routine.name = requested_name
        else:
            prefix = "方法" if assembly.is_class else "子程序"
            suffix = 1
            while f"{prefix}{suffix}" in used:
                suffix += 1
            routine.name = f"{prefix}{suffix}"

        if not 0 <= offset <= len(assembly.subroutines):
            raise ValueError("子程序插入位置超出范围")
        if name is None or is_blank_name(name):
            self.document.insert_subroutine(assembly.id, routine, offset)
        else:
            self._commit("新建子程序", lambda program: self._scope(program).subroutines.insert(offset, routine))
        return routine.id

    def add_type_definition(
        self,
        name: str | None = None,
        *,
        position: int | None = None,
    ) -> str:
        assembly = self._scope(self.document.program)
        definitions = list(assembly.type_definitions)
        offset = len(definitions) if position is None else position
        if not 0 <= offset <= len(definitions):
            raise ValueError("数据类型插入位置超出范围")
        if name is None:
            definition = cast(TypeDefinition, self._new_row(assembly, "type_definitions"))
        else:
            requested = name.strip()
            if requested and not is_identifier(requested):
                raise ValueError(f"数据类型名称不符合标识符规则：{name}")
            if requested and any(item.name.casefold() == requested.casefold() for item in definitions):
                raise ValueError(f"数据类型名称重复：{requested}")
            definition = TypeDefinition(name=requested)
        definitions.insert(offset, definition)
        self.document.commit_declarations(
            "新建数据类型", assembly=replace(assembly, type_definitions=definitions),
        )
        return definition.id

    def delete_type_definition(self, definition_id: str) -> bool:
        """删除当前程序集中的数据类型及其成员。"""
        def operation(program: Program) -> None:
            assembly = self._scope(program)
            if not any(item.id == definition_id for item in assembly.type_definitions):
                raise KeyError("待删除的数据类型已不存在")
            assembly.type_definitions[:] = [
                item for item in assembly.type_definitions if item.id != definition_id
            ]

        return self._commit("删除数据类型", operation)

    def delete_subroutine(self, subroutine_id: str) -> bool:
        def operation(program: Program) -> None:
            assembly = self._scope(program)
            if not any(node.id == subroutine_id for node in assembly.subroutines):
                raise KeyError("待删除的子程序已不存在")
            assembly.subroutines[:] = [node for node in assembly.subroutines if node.id != subroutine_id]

        return self._commit("删除子程序", operation)


class DeclarationFileEditor(StructureEditor):
    """让尚未建立程序集的空白项目也能直接录入工程级声明。"""

    def _declaration_file(self, program: Program):
        code_file = program.find_code_file(self.node_id)
        if code_file is None or code_file.file_kind not in {"globals", "types"}:
            raise KeyError(f"找不到声明文件：{self.node_id}")
        return code_file

    @staticmethod
    def _next_assembly_name(program: Program) -> str:
        names = {assembly.name for assembly in program.assemblies}
        number = 1
        while f"Assembly{number}" in names:
            number += 1
        return f"Assembly{number}"

    def _existing_scope(self, program: Program) -> Assembly | None:
        code_file = self._declaration_file(program)
        assemblies = {assembly.id: assembly for assembly in program.assemblies}
        return next((assemblies[item] for item in code_file.assembly_ids if item in assemblies), None)

    def snapshot(self) -> Assembly:
        assembly = self._existing_scope(self.document.program)
        if assembly is None:
            return Assembly(name=self._next_assembly_name(self.document.program))
        return deepcopy(assembly)

    def _scope(self, program: Program) -> Assembly:
        code_file = self._declaration_file(program)
        assembly = self._existing_scope(program)
        if assembly is not None:
            return assembly
        if program.assemblies:
            assembly = program.assemblies[0]
        else:
            assembly = Assembly(name=self._next_assembly_name(program))
            program.assemblies.append(assembly)
        if assembly.id not in code_file.assembly_ids:
            code_file.assembly_ids.append(assembly.id)
        return assembly


class TypeDefinitionEditor(StructureEditor):
    """提供独立数据类型源码文件的表格编辑范围。"""

    def _scope(self, program: Program) -> TypeDefinition:
        for assembly in program.assemblies:
            definition = next((item for item in assembly.type_definitions if item.id == self.node_id), None)
            if definition is not None:
                return definition
        raise KeyError(f"找不到数据类型：{self.node_id}")
