"""DLL 声明表的编辑事务，沿用导入和构建使用的项目元数据。"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any, cast

from model.ast import Assembly, Program, Subroutine, TypeDefinition, new_id
from model.dll_commands import dll_commands, dll_source_slot, module_dll_names, project_dll_commands
from model.identifiers import is_identifier
from model.project_metadata import KEY_DLL_COMMANDS
from state.document import ProjectDocument
from state.structure_editor import SECTION_FIELDS, StructureEditor

_BOOLEAN_FIELDS = {"is_public", "by_ref", "is_array"}


def _indexed_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """导入记录首次编辑前用原有名称定位，无须在打开时修改文档。"""
    occurrences: dict[str, int] = {}
    persisted_ids = {str(row["id"]) for row in rows if row.get("id")}
    indexed = {}
    for row in rows:
        if row.get("id"):
            indexed[str(row["id"])] = row
            continue
        name = str(row.get("name", "")).strip().casefold()
        occurrence = occurrences.get(name, 0)
        while f"imported:{occurrence}:{name}" in persisted_ids:
            occurrence += 1
        occurrences[name] = occurrence + 1
        indexed[f"imported:{occurrence}:{name}"] = row
    return indexed


class DllDeclarationEditor(StructureEditor):
    def __init__(self, document: ProjectDocument, command_id: str | None = None):
        super().__init__(document, document.program.id)
        self.command_id = command_id
        # 页面批量刷新时共用一次索引；编辑事务仍在工作副本中定位记录。
        self.display_index: dict[str, dict[str, Any]] | None = None

    def command_index(self, program: Program) -> dict[str, dict[str, Any]]:
        return _indexed_rows(project_dll_commands(program, include_unnamed=True))

    def _command_position(self, program: Program, row: int) -> int:
        """将声明块内的行号转换为工程命令列表中的位置。"""
        if self.command_id is None:
            return row
        ids = list(self.command_index(program))
        if self.command_id not in ids:
            raise ValueError("DLL 命令已被删除")
        return ids.index(self.command_id) + row

    def _scope(self, program: Program) -> Program:
        return program

    def _records(self, program: Program, section: str) -> list[dict[str, Any]]:
        commands = project_dll_commands(program, include_unnamed=True)
        if section == "dll_commands":
            return commands
        command = _indexed_rows(commands).get(self.command_id or "", {})
        parameters = command.get("parameters")
        return [item for item in parameters if isinstance(item, dict)] if isinstance(parameters, list) else []

    def _rows(self, routine: Subroutine | Assembly | TypeDefinition | Program, section: str) -> list[SimpleNamespace]:
        # 只接受 Program；父类签名更宽以兼容其他编辑器，此处收窄。
        program = cast(Program, routine)
        if self.command_id is None:
            indexed = _indexed_rows(self._records(program, section))
        else:
            commands = self.display_index if self.display_index is not None else self.command_index(program)
            record = commands.get(self.command_id)
            if section == "dll_commands":
                indexed = {self.command_id: record} if record is not None else {}
            else:
                params = record.get("parameters") if record else None
                indexed = _indexed_rows([item for item in params if isinstance(item, dict)] if isinstance(params, list) else [])
        return [
            SimpleNamespace(id=row_id, **{
                field: bool(row.get(field)) if field in _BOOLEAN_FIELDS else str(row.get(field, "") or "")
                for field in SECTION_FIELDS[section]
            })
            for row_id, row in indexed.items()
        ]

    def _edit(
        self, section: str, description: str,
        operation: Callable[[Program, list[dict[str, Any]]], None],
    ) -> bool:
        def commit(program: Program) -> None:
            original = self._records(program, section)
            rows = [dict(row) for row in original]
            operation(program, rows)
            if rows == original:
                return
            if section == "dll_parameters":
                commands = _indexed_rows(self._records(program, "dll_commands"))
                command = commands.get(self.command_id or "")
                if command is None:
                    raise ValueError("请先选择 DLL 命令")
                command["parameters"] = rows
                program.metadata[KEY_DLL_COMMANDS] = dll_commands(program)
                return
            # 仅替换工程记录，保留模块记录及其相对次序。
            persisted = dll_commands(program)
            owned = {id(row) for row in original}
            remaining = iter(rows)
            combined = []
            for record in persisted:
                if id(record) not in owned:
                    combined.append(record)
                elif (replacement := next(remaining, None)) is not None:
                    combined.append(replacement)
            combined.extend(remaining)
            program.metadata[KEY_DLL_COMMANDS] = combined

        return self.document.commit(description, commit)

    @staticmethod
    def _set_field(row: dict[str, Any], field: str, value: Any) -> None:
        if field in _BOOLEAN_FIELDS:
            if isinstance(value, str):
                flag = value.strip().casefold()
                if flag not in {"", "1", "0", "true", "false", "是", "否", "✓"}:
                    raise ValueError("布尔列仅接受 1/0、true/false、是/否")
                value = flag in {"1", "true", "是", "✓"}
            row[field] = bool(value)
        else:
            row[field] = str(value) if field == "remark" else str(value).strip()

    @staticmethod
    def _check_name(program: Program, section: str, rows: list[dict[str, Any]], row: dict[str, Any]) -> None:
        name = row.get("name", "")
        if not name:
            return
        if not is_identifier(name):
            raise ValueError(f"名称不符合标识符规则：{name}")
        key = name.casefold()
        if section == "dll_commands" and key in module_dll_names(program):
            raise ValueError(f"名称已由模块使用：{name}")
        if any(item is not row and str(item.get("name", "")).strip().casefold() == key for item in rows):
            raise ValueError(f"名称重复：{name}")

    def _new_record(
        self, program: Program, section: str, rows: list[dict[str, Any]], *, blank_name: bool = False,
    ) -> dict[str, Any]:
        command = section == "dll_commands"
        row: dict[str, Any] = {"id": new_id("dll" if command else "dll_param"), "name": ""}
        if command:
            row["parameters"] = []
        elif not blank_name:
            row["type"] = "整数型"
        if not blank_name:
            used = {str(item.get("name", "")).strip().casefold() for item in rows}
            if command:
                used.update(module_dll_names(program))
            prefix = "DLL命令" if command else "参数"
            suffix = 1
            while f"{prefix}{suffix}".casefold() in used:
                suffix += 1
            row["name"] = f"{prefix}{suffix}"
        return row

    def update_field(self, section: str, node_id: str, field: str, value: Any) -> bool:
        if field not in SECTION_FIELDS[section]:
            raise ValueError(f"不允许修改字段：{field}")

        def operation(program: Program, rows: list[dict[str, Any]]) -> None:
            row = _indexed_rows(rows)[node_id]
            self._set_field(row, field, value)
            if field == "name":
                self._check_name(program, section, rows, row)
                row.setdefault("id", node_id)

        return self._edit(section, "修改 DLL 声明", operation)

    def insert_row(self, section: str, position: int | None = None, *, blank_name: bool = False) -> str:
        inserted_id = ""

        def operation(program: Program, rows: list[dict[str, Any]]) -> None:
            nonlocal inserted_id
            offset = len(rows) if position is None else position
            if section == "dll_commands" and position is not None:
                offset = self._command_position(program, position)
            if not 0 <= offset <= len(rows):
                raise ValueError("插入位置超出表格范围")
            row = self._new_record(program, section, rows, blank_name=blank_name)
            rows.insert(offset, row)
            inserted_id = row["id"]

        self._edit(section, "新建 DLL 声明行", operation)
        return inserted_id

    def update_name_and_insert(self, section: str, node_id: str, name: str, target_section: str, position: int) -> str:
        add_parameter = section == "dll_commands" and target_section == "dll_parameters"
        if target_section != section and not add_parameter:
            raise ValueError("DLL 声明插入位置无效")
        inserted_id = ""

        def operation(program: Program, rows: list[dict[str, Any]]) -> None:
            nonlocal inserted_id
            row = _indexed_rows(rows)[node_id]
            self._set_field(row, "name", name)
            self._check_name(program, section, rows, row)
            row.setdefault("id", node_id)
            if add_parameter:
                # 名称与首个参数同一次提交，撤销时同时恢复。
                target = list(row.get("parameters") or [])
                row["parameters"] = target
            else:
                target = rows
            inserted = self._new_record(program, target_section, target, blank_name=True)
            target.insert(position, inserted)
            inserted_id = inserted["id"]

        self._edit(section, "修改名称并新建 DLL 声明行", operation)
        return inserted_id

    def delete_selection(self, commands: set[str], parameters: dict[str, set[str]]) -> bool:
        """一次事务删除跨表选区，保留部分选中命令的其余参数。"""
        def operation(_program: Program, rows: list[dict[str, Any]]) -> None:
            indexed = _indexed_rows(rows)
            for command_id, selected in parameters.items():
                record = indexed[command_id]
                items = _indexed_rows(record.get("parameters") or [])
                record["parameters"] = [item for key, item in items.items() if key not in selected]
            rows[:] = [record for key, record in indexed.items() if key not in commands]

        return self._edit("dll_commands", "删除 DLL 声明选区", operation)

    def delete_rows(self, section: str, node_ids: Sequence[str]) -> bool:
        def operation(_program: Program, rows: list[dict[str, Any]]) -> None:
            selected = set(node_ids)
            rows[:] = [row for row_id, row in _indexed_rows(rows).items() if row_id not in selected]

        return self._edit(section, "删除 DLL 声明行", operation)

    def move_row(self, section: str, node_id: str, direction: int) -> bool:
        return self.move_rows(section, [node_id], direction)

    def move_rows(self, section: str, node_ids: Sequence[str], direction: int) -> bool:
        if direction not in {-1, 1}:
            raise ValueError("不支持的行移动操作")

        def operation(_program: Program, rows: list[dict[str, Any]]) -> None:
            selected = set(node_ids)
            ordered = list(_indexed_rows(rows).items())
            indexes = range(1, len(ordered)) if direction < 0 else range(len(ordered) - 2, -1, -1)
            for index in indexes:
                destination = index + direction
                if ordered[index][0] in selected and ordered[destination][0] not in selected:
                    ordered[index], ordered[destination] = ordered[destination], ordered[index]
            rows[:] = [row for _, row in ordered]

        return self._edit(section, "移动 DLL 声明行", operation)

    def paste_cells(self, section: str, row: int, column: int, matrix: Sequence[Sequence[Any]]) -> bool:
        fields = SECTION_FIELDS[section]
        if section == "dll_commands":
            row = self._command_position(self.document.program, row)

        def operation(program: Program, rows: list[dict[str, Any]]) -> None:
            if not 0 <= row <= len(rows) or not 0 <= column < len(fields):
                raise ValueError("粘贴位置超出表格范围")
            renamed = []
            row_ids = list(_indexed_rows(rows))
            for index, values in enumerate(matrix, row):
                if not values or column + len(values) > len(fields):
                    raise ValueError("粘贴列数超出表格范围")
                if index == len(rows):
                    rows.append(self._new_record(program, section, rows))
                record = rows[index]
                for field, value in zip(fields[column:], values):
                    self._set_field(record, field, value)
                if column == 0:
                    if index < len(row_ids):
                        record.setdefault("id", row_ids[index])
                    renamed.append(record)
            for record in renamed:
                self._check_name(program, section, rows, record)

        return self._edit(section, "粘贴 DLL 声明单元格", operation)

    def serialize_rows(self, section: str, node_ids: Sequence[str]) -> str:
        lines: list[str] = []

        def slot(value: str, *, quoted: bool = False) -> str:
            value = str(value or "")
            if value and (quoted or value != value.strip() or any(c in value for c in ',"\r\n')):
                return '"' + value.replace('"', '""') + '"'
            return value

        def write_parameter(parameter: dict[str, Any], indent: str = "") -> None:
            flags = " ".join(label for field, label in (("by_ref", "传址"), ("is_array", "数组"))
                             if parameter.get(field))
            lines.append(indent + ", ".join((
                f".参数 {parameter.get('name', '')}", parameter.get("type") or "", flags,
                slot(parameter.get("remark", "")),
            )))

        selected = set(node_ids)
        for row_id, record in _indexed_rows(self._records(self.document.program, section)).items():
            if row_id not in selected:
                continue
            if section == "dll_parameters":
                write_parameter(record)
                continue
            if lines:
                lines.append("")
            lines.append(", ".join((
                f".DLL命令 {record.get('name', '')}", record.get("return_type") or "",
                slot(dll_source_slot(record.get("library") or ""), quoted=True),
                slot(dll_source_slot(record.get("function") or ""), quoted=True),
                "公开" if record.get("is_public") else "", slot(record.get("remark", "")),
            )))
            for parameter in record.get("parameters") or []:
                if isinstance(parameter, dict):
                    write_parameter(parameter, "    ")
        return "\r\n".join(lines)

    def paste_source_rows(self, section: str, position: int, source: str) -> list[str]:
        inserted: list[dict[str, Any]] = []
        commands = section == "dll_commands"
        try:
            for directive, *values in (line for line in csv.reader(io.StringIO(source), strict=True,
                                                                 skipinitialspace=True) if line):
                kind, _, name = directive.strip().partition(" ")
                if kind == ".参数" and commands and not inserted and self.command_id is not None:
                    # 无参数时没有子表，允许在命令行直接粘贴参数声明。
                    commands = False
                    section = "dll_parameters"
                    position = len(self._records(self.document.program, section))
                if kind == ".DLL命令" and commands:
                    result, library, function, public, *remark = values + [""] * max(0, 5 - len(values))
                    inserted.append({"id": new_id("dll"), "name": name.strip(), "return_type": result.strip(),
                                     "library": dll_source_slot(library), "function": dll_source_slot(function),
                                     "is_public": public.strip() == "公开",
                                     "remark": ",".join(remark), "parameters": []})
                elif kind == ".参数" and (not commands or inserted):
                    dtype, flags, *remark = values + [""] * max(0, 3 - len(values))
                    parameter = {"id": new_id("dll_param"), "name": name.strip(), "type": dtype.strip(),
                                 "by_ref": "传址" in flags, "is_array": "数组" in flags, "remark": ",".join(remark)}
                    (inserted[-1]["parameters"] if commands else inserted).append(parameter)
                elif kind != ".版本":
                    raise ValueError("粘贴内容与当前 DLL 声明表不匹配")
        except csv.Error as error:
            raise ValueError(f"DLL 声明格式不正确：{error}") from error

        def operation(program: Program, rows: list[dict[str, Any]]) -> None:
            offset = self._command_position(program, position) if commands else position
            rows[offset:offset] = inserted
            for record in inserted:
                self._check_name(program, section, rows, record)
                for parameter in record.get("parameters", []):
                    self._check_name(program, "dll_parameters", record["parameters"], parameter)

        self._edit(section, "粘贴 DLL 声明行", operation)
        return [record["id"] for record in inserted]
