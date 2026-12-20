from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path

from model.ast import Program
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from storage.recovery_files import RecoveryFile


@dataclass(frozen=True)
class BodyDraft:
    page: str
    node: str
    baseline: str
    source: str
    table_mode: bool

    def apply(self, draft: ProjectDocument, program: Program) -> None:
        text = draft.serializer.normalize_table_flow_source(self.source) if self.table_mode else self.source
        SubroutineEditor(draft, self.node).apply_body(program, text, baseline=self.baseline)

    def failure(self, program: Program, error: Exception) -> str:
        found = program.find_subroutine(self.node)
        name = found[1].name if found else self.node
        return f"{self.page} 子程序「{name}」正文未合并（{error}）\n{self.source}"


RecoveryEdit = BodyDraft | Callable[[ProjectDocument], str | None]


def _replay_bodies(document: ProjectDocument, previous: Program, bodies: list[BodyDraft],
                   pending: list[str]) -> Program:
    """仅复制正文写入、文件规范化和断点迁移涉及的对象。"""
    nodes = {body.node for body in bodies}
    # apply_body 整体替换语句列表，旧语句只用于读取原文和匹配 ID。
    candidate = replace(
        previous,
        metadata=deepcopy(previous.metadata),
        code_files=deepcopy(previous.code_files),
        assemblies=[
            replace(assembly, subroutines=[
                replace(routine) if routine.id in nodes else routine
                for routine in assembly.subroutines
            ])
            for assembly in previous.assemblies
        ],
    )
    rejected: list[str] = []
    try:
        document.breakpoint_binding.migrate(candidate, candidate)
        for body in bodies:
            found = candidate.find_subroutine(body.node)
            original = found[1].statements if found else []
            try:
                body.apply(document, candidate)
                if found and len(bodies) > 1:
                    issues = document.validator.validate_body(found[1], validate_return_values=False)
                    errors = [issue.message for issue in issues if issue.level == "error"]
                    if errors:
                        raise ValueError("\n".join(errors))
            except (ValueError, KeyError, IndexError) as error:
                if found:
                    found[1].statements = original
                rejected.append(body.failure(previous, error))
        if len(rejected) == len(bodies):
            pending.extend(rejected)
            return previous
        document.validate_edit(previous, candidate)
        document.breakpoint_binding.normalize(candidate, candidate)
        pending.extend(rejected)
        return candidate
    except (ValueError, KeyError, IndexError) as error:
        if len(bodies) == 1:
            pending.append(bodies[0].failure(previous, error))
            return previous
    # 在异常处理结束后再拆分，释放失败候选中的临时引用。
    middle = len(bodies) // 2
    first = _replay_bodies(document, previous, bodies[:middle], pending)
    return _replay_bodies(document, first, bodies[middle:], pending)


class RecoveryService:

    def save(self, document: ProjectDocument,
             edits: tuple[RecoveryEdit, ...] = ()) -> Path | None:
        if not edits:
            return document.autosave()
        pending: list[str] = []
        bodies = [edit for edit in edits if isinstance(edit, BodyDraft)]
        if len(bodies) == len(edits):
            program = _replay_bodies(document, document.program, bodies, pending)
            return document.autosave(snapshot=program, pending=tuple(pending))
        # 单元格命令可能修改声明和跨表引用，仍需完整隔离的文档。
        draft = ProjectDocument(document.snapshot())
        draft.path = document.path
        bodies.clear()
        # 单元格可能重命名子程序或修改声明，不能跨过它重排正文。
        for edit in edits:
            if isinstance(edit, BodyDraft):
                bodies.append(edit)
                continue
            if bodies:
                draft.program = _replay_bodies(draft, draft.program, bodies, pending)
                bodies.clear()
            if (message := edit(draft)) is not None:
                pending.append(message)
        if bodies:
            draft.program = _replay_bodies(draft, draft.program, bodies, pending)
        return document.autosave(snapshot=draft.program, pending=tuple(pending))

    def available(self, document: ProjectDocument) -> bool:
        return document.has_autosave()

    def recover(self, document: ProjectDocument, selected: RecoveryFile | None = None) -> bool:
        return document.load_autosave(selected)

    def discard(self, document: ProjectDocument, selected: RecoveryFile | None = None) -> None:
        document.clear_autosave(selected)
