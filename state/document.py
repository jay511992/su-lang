from __future__ import annotations

from copy import deepcopy
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable

from model.ast import Assembly, Parameter, Program, Statement, Subroutine, Variable
from model.validator import ModelValidator, ValidationIssue
from state.history import History
from storage.project_store import ProjectStore
from storage.source_serializer import SourceSerializer


class ProjectDocument:
    """Single source of truth for AST state and editor persistence."""

    def __init__(self, program: Program | None = None):
        self.program = program or Program.create_default()
        self.path: Path | None = None
        self.history = History(limit=50)
        self.store = ProjectStore()
        self.serializer = SourceSerializer()
        self.validator = ModelValidator()
        self.dirty = False

    @classmethod
    def create_default(cls) -> "ProjectDocument":
        return cls(Program.create_default())

    @classmethod
    def load(cls, path: str | Path) -> "ProjectDocument":
        document = cls()
        document.program = document.store.load_json(path)
        document.path = Path(path).with_suffix(".eproj")
        document.history.clear()
        document.dirty = False
        return document

    def snapshot(self) -> Program:
        return Program.from_dict(self.program.to_dict())

    def commit(self, description: str, operation: Callable[[Program], None]) -> bool:
        before = self.snapshot()
        try:
            operation(self.program)
        except Exception:
            self.program = before
            raise
        after = self.snapshot()
        if after.to_dict() == before.to_dict():
            return False
        self.program = after
        self.history.record(before, after, description)
        self.dirty = True
        return True

    def commit_validated(self, description: str, operation: Callable[[Program], None]) -> bool:
        def validated(program: Program) -> None:
            operation(program)
            errors = [issue.message for issue in self.validator.validate(program) if issue.level == "error"]
            if errors:
                raise ValueError("\n".join(errors))

        return self.commit(description, validated)

    def replace_program(self, program: Program, description: str = "替换项目") -> bool:
        before = self.snapshot()
        after = Program.from_dict(program.to_dict())
        if after.to_dict() == before.to_dict():
            return False
        self.program = after
        self.history.record(before, after, description)
        self.dirty = True
        return True

    def undo(self) -> bool:
        restored = self.history.undo(self.program)
        if restored is None:
            return False
        self.program = restored
        self.dirty = True
        return True

    def redo(self) -> bool:
        restored = self.history.redo(self.program)
        if restored is None:
            return False
        self.program = restored
        self.dirty = True
        return True

    def read_source(self) -> str:
        return self.serializer.serialize(self.program)

    def write_source(self, source: str) -> None:
        parsed = self.serializer.deserialize(source)
        self._preserve_program_ids(self.program, parsed)
        self.replace_program(parsed, "写入源码")

    def read_subroutine_source(self, subroutine_id: str) -> str:
        found = self.program.find_subroutine(subroutine_id)
        if found is None:
            raise KeyError(f"找不到子程序：{subroutine_id}")
        assembly, subroutine = found
        return self.serializer.serialize_subroutine(subroutine, assembly.name)

    def write_subroutine_source(self, subroutine_id: str, source: str) -> None:
        target = self.get_subroutine(subroutine_id)
        assembly, _ = self.program.find_subroutine(subroutine_id)
        parsed_subroutine = self.serializer.deserialize_subroutine(source, assembly.name)
        self._preserve_subroutine_ids(target, parsed_subroutine)

        def operation(program: Program) -> None:
            current = program.find_subroutine(subroutine_id)
            if current is None:
                raise KeyError(f"找不到子程序：{subroutine_id}")
            _, destination = current
            destination.name = parsed_subroutine.name
            destination.return_type = parsed_subroutine.return_type
            destination.is_public = parsed_subroutine.is_public
            destination.is_package = parsed_subroutine.is_package
            destination.remark = parsed_subroutine.remark
            destination.parameters = deepcopy(parsed_subroutine.parameters)
            destination.variables = deepcopy(parsed_subroutine.variables)
            destination.statements = deepcopy(parsed_subroutine.statements)

        self.commit_validated(f"写入子程序源码：{target.name}", operation)

    def save(self, path: str | Path | None = None, write_source_sidecar: bool = True) -> Path:
        target = Path(path or self.path or f"{self.program.name}.eproj").with_suffix(".eproj")
        errors = [issue for issue in self.validate() if issue.level == "error"]
        if errors:
            details = "\n".join(f"{issue.code}: {issue.message}" for issue in errors)
            raise ValueError(f"项目校验失败：\n{details}")
        self.store.save_json(self.program, target)
        if write_source_sidecar:
            source_path = target.with_suffix(".e")
            temporary = source_path.with_suffix(source_path.suffix + ".tmp")
            temporary.write_text(self.read_source(), encoding="utf-8")
            temporary.replace(source_path)
        self.store.rebuild_index(self.program, target)
        self.path = target
        self.dirty = False
        return target

    def save_source(self, path: str | Path) -> Path:
        target = Path(path).with_suffix(".e")
        temporary = target.with_suffix(target.suffix + ".tmp")
        temporary.write_text(self.read_source(), encoding="utf-8")
        temporary.replace(target)
        return target

    def validate(self) -> list[ValidationIssue]:
        return self.validator.validate(self.program)

    def get_subroutine(self, subroutine_id: str) -> Subroutine:
        found = self.program.find_subroutine(subroutine_id)
        if found is None:
            raise KeyError(f"找不到子程序：{subroutine_id}")
        return found[1]

    def update_statement(self, subroutine_id: str, statement_id: str, text: str) -> None:
        def operation(program: Program) -> None:
            found = program.find_subroutine(subroutine_id)
            if found is None:
                raise KeyError(f"找不到子程序：{subroutine_id}")
            statement = next((item for item in found[1].statements if item.id == statement_id), None)
            if statement is None:
                raise KeyError(f"找不到语句：{statement_id}")
            statement.text = text

        self.commit("修改代码行", operation)

    @staticmethod
    def _preserve_program_ids(old: Program, new: Program) -> None:
        new.id = old.id
        for old_assembly, new_assembly in ProjectDocument._match_nodes(old.assemblies, new.assemblies, lambda item: item.name):
            new_assembly.id = old_assembly.id
            for old_variable, new_variable in ProjectDocument._match_nodes(old_assembly.global_variables, new_assembly.global_variables, lambda item: item.name):
                new_variable.id = old_variable.id
            for old_type, new_type in ProjectDocument._match_nodes(old_assembly.type_definitions, new_assembly.type_definitions, lambda item: item.name):
                new_type.id = old_type.id
                for old_member, new_member in ProjectDocument._match_nodes(old_type.members, new_type.members, lambda item: item.name):
                    new_member.id = old_member.id
            for old_subroutine, new_subroutine in ProjectDocument._match_nodes(old_assembly.subroutines, new_assembly.subroutines, lambda item: item.name):
                ProjectDocument._preserve_subroutine_ids(old_subroutine, new_subroutine)

    @staticmethod
    def _preserve_subroutine_ids(old: Subroutine, new: Subroutine) -> None:
        new.id = old.id
        if new.return_type.name == old.return_type.name:
            new.return_type = old.return_type
        for old_parameter, new_parameter in ProjectDocument._match_nodes(old.parameters, new.parameters, lambda item: item.name):
            new_parameter.id = old_parameter.id
            if new_parameter.type.name == old_parameter.type.name:
                new_parameter.type = old_parameter.type
        for old_variable, new_variable in ProjectDocument._match_nodes(old.variables, new.variables, lambda item: item.name):
            new_variable.id = old_variable.id
            if new_variable.type.name == old_variable.type.name:
                new_variable.type = old_variable.type
        ProjectDocument._preserve_statement_ids(old.statements, new.statements)

    @staticmethod
    def _match_nodes(old_items: list, new_items: list, key: Callable) -> Iterable[tuple]:
        used: set[int] = set()
        pairs: list[tuple] = []
        for index, new_item in enumerate(new_items):
            match_index = next((candidate for candidate, old_item in enumerate(old_items) if candidate not in used and key(old_item) == key(new_item)), None)
            if match_index is None and index < len(old_items) and index not in used:
                match_index = index
            if match_index is not None:
                used.add(match_index)
                pairs.append((old_items[match_index], new_item))
        return pairs

    @staticmethod
    def _preserve_statement_ids(old_items: list[Statement], new_items: list[Statement]) -> None:
        old_text = [item.text for item in old_items]
        new_text = [item.text for item in new_items]
        matcher = SequenceMatcher(a=old_text, b=new_text, autojunk=False)
        mapped: dict[int, int] = {}
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            if tag == "equal":
                for offset in range(new_end - new_start):
                    mapped[new_start + offset] = old_start + offset
            elif tag == "replace":
                for old_index, new_index in zip(range(old_start, old_end), range(new_start, new_end)):
                    mapped[new_index] = old_index
        for new_index, old_index in mapped.items():
            previous, current = old_items[old_index], new_items[new_index]
            current.id = previous.id
            current.metadata = deepcopy(previous.metadata)
            if current.text == previous.text:
                current.kind = previous.kind
                current.source_position = previous.source_position
