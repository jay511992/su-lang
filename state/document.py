from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable
from copy import deepcopy
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar, Literal
from uuid import uuid4

from model.ast import (
    Assembly,
    CodeFile,
    Constant,
    CppEmbed,
    DataType,
    ModuleReference,
    Parameter,
    Program,
    Statement,
    Subroutine,
    Variable,
)
from model.build_configuration import BuildConfiguration
from model.data_types import effective_return_type, resolve_type, type_label
from model.declarations import named_declarations
from model.identifiers import invalid_declaration_names
from model.project_metadata import (
    KEY_BUILD_CONFIGURATION,
    KEY_CPP_EMBEDS,
    KEY_DEBUG_BREAKPOINTS,
    KEY_SOURCE_FOLDERS,
    KEY_SPLIT_DECLARATION_FILES,
    KEY_WORKSPACE_SESSION,
    build_configuration,
    set_build_configuration,
)
from model.project_templates import PROJECT_METADATA_KEYS
from model.resources import ProjectResource
from model.validator import ModelValidator, ValidationIssue
from model.window_form import WindowForm
from project_formats import PROJECT_SUFFIX, SOURCE_SUFFIX, is_project_path, project_path, source_path
from state.breakpoint_binding import BreakpointBinding
from state.history import History, HistoryEntry
from state.node_matching import match_indices
from storage.atomic_file import atomic_write_text
from storage.project_baseline import ProjectBaseline, text_digest
from storage.project_lock import project_write_lock
from storage.project_store import ProjectStore
from storage.recovery_files import RecoveryFile, recovery_files
from storage.source_file_cache import SourceFileCache
from storage.source_file_store import SourceFileStore
from storage.source_identity import (
    cpp_embed_match_key,
    decode_index_value,
    mask_index_values,
    name_match_key,
    resource_fingerprint,
    resource_match_key,
    serialized_statement_key,
)
from storage.source_serializer import SourceSerializer


class ProjectDocument:
    """AST 状态与编辑器持久化的唯一事实来源。"""

    _WINDOWS_RESERVED_PATH_NAMES: ClassVar[frozenset[str]] = frozenset({
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    })
    _INVALID_PATH_CHARACTERS: ClassVar[frozenset[str]] = frozenset('<>:"|?*\0\r\n')

    def __init__(self, program: Program | None = None):
        self.program = program or Program.create_default()
        self.program.ensure_code_files()
        self.path: Path | None = None
        self.history = History(limit=50)
        self.store = ProjectStore()
        self._disk = ProjectBaseline()
        self._draft_owner = uuid4().hex
        self._owned_draft: tuple[Path, bytes] | None = None
        self._restored_draft: RecoveryFile | None = None
        self._restore_conflict: Path | None = None
        self.recovered_inputs: list[str] = []
        self.source_store = SourceFileStore()
        self.serializer = SourceSerializer()
        self._source_file_cache = SourceFileCache()
        self.validator = ModelValidator()
        self.breakpoint_binding = BreakpointBinding(self.serializer)
        self.dirty = False
        # 打开项目时仅记录源码解析/流程诊断，不阻止项目进入编辑器。
        self.load_diagnostics: list[str] = []
        self._migrate_debug_breakpoints()
        # 保存检查点独立于撤销栈；撤销回该状态时应恢复“已保存”标记。
        self._clean_program = self.snapshot()
        self._clean_digest: str | None = None

    def _append_load_diagnostic(self, message: str) -> None:
        """按文件载入批次去重诊断，避免同一错误在界面重复刷屏。"""
        text = str(message).strip()
        if text and text not in self.load_diagnostics:
            self.load_diagnostics.append(text)

    @classmethod
    def create_default(cls) -> ProjectDocument:
        return cls()

    @classmethod
    def load(cls, path: str | Path) -> ProjectDocument:
        document = cls()
        project_file = Path(path)
        if not is_project_path(project_file):
            raise ValueError("SuLang 项目清单必须使用 .suproj 扩展名")
        if not project_file.parent.is_dir():
            raise FileNotFoundError(f"找不到项目目录：{project_file.parent}")
        with project_write_lock(project_file.parent):
            manifest = project_file.read_text(encoding="utf-8")
            document.program = document.store.parse_manifest(manifest)
            document._disk.remember(project_file, manifest)
            document.program.ensure_code_files()
            document.path = project_file
            document._migrate_debug_breakpoints()
            from modules.loader import project_component_context

            with project_component_context(document.program, project_file.parent):
                document.reload_all_code_files(project_file.parent, require_all=True, strict=False)
        document.history.clear()
        document._mark_clean()
        return document

    def snapshot(self) -> Program:
        return Program.from_dict(self.program.to_dict())

    @staticmethod
    def _program_hash(data: dict) -> str:
        """生成确定性摘要，序列化仍需遍历全部数据。"""
        return hashlib.sha256(
            json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()

    def _mark_clean(self, saved: Program | None = None) -> None:
        """把当前项目记为磁盘一致状态。"""
        self._clean_program = self.snapshot() if saved is None else saved
        self._clean_digest = None
        self.dirty = False

    @classmethod
    def _content_digest(cls, data: dict) -> str:
        """标签会话不参与内容比较，不修改历史快照中的元数据。"""
        if KEY_WORKSPACE_SESSION in data["metadata"]:
            metadata = dict(data["metadata"])
            metadata.pop(KEY_WORKSPACE_SESSION)
            data = {**data, "metadata": metadata}
        return cls._program_hash(data)

    def _refresh_dirty_state(self, data: dict | None = None) -> None:
        if self._clean_digest is None:
            self._clean_digest = self._content_digest(self._clean_program.to_dict())
        self.dirty = self._content_digest(data if data is not None else self.program.to_dict()) != self._clean_digest
        if not self.dirty and not self.recovered_inputs:
            self.discard_owned_draft()

    def discard_owned_draft(self) -> None:
        """仅清理本窗口写入或明确恢复的版本，保留后续写入。"""
        targets = []
        if self._owned_draft:
            targets.append(self._owned_draft)
        if self._restored_draft:
            targets.append((self._restored_draft.path, self._restored_draft.digest))
        for path, digest in targets:
            try:
                with project_write_lock(path.parent):
                    if text_digest(path.read_text(encoding="utf-8")) == digest:
                        path.unlink()
            except (OSError, UnicodeError):
                continue
        self._owned_draft = None
        self._restored_draft = None
        self._restore_conflict = None
        self.recovered_inputs.clear()

    def autosave_path(self) -> Path | None:
        if not self.path:
            return None
        return self.path.with_name(f".{self.path.name}.{self._draft_owner}.autosave")

    def recovery_candidates(self) -> list[RecoveryFile]:
        return recovery_files(self.path, self.program.id) if self.path else []

    def autosave(self, *, snapshot: Program | None = None, pending: tuple[str, ...] = ()) -> Path | None:
        """每个窗口独立写入，不覆盖其他窗口的草稿。"""
        target = self.autosave_path()
        if target is None:
            return None
        if not self.dirty and snapshot is None and not pending and not self.recovered_inputs:
            self.discard_owned_draft()
            return None
        payload = {"format": self.store.FORMAT, "version": self.store.VERSION,
                   "program": (snapshot or self.program).to_dict(), "draft_id": uuid4().hex,
                   "pending_inputs": [*self.recovered_inputs, *pending],
                   "baseline": self._disk.fingerprint(target.parent),
                   "restore_conflict": self._restore_conflict is not None}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        with project_write_lock(target.parent):
            self._atomic_write(target, text)
        self._owned_draft = (target, text_digest(text))
        return target

    def clear_autosave(self, selected: RecoveryFile | None = None) -> None:
        if not self.path:
            return
        with project_write_lock(self.path.parent):
            candidates = self.recovery_candidates()
            if selected is None:
                selected = next((item for item in candidates if item.path == self.autosave_path()), None)
                if selected is None and len(candidates) == 1:
                    selected = candidates[0]
            if selected is not None:
                if selected not in candidates:
                    raise ValueError("草稿已更新，请重新选择")
                selected.path.unlink()

    def has_autosave(self) -> bool:
        return bool(self.recovery_candidates())

    def load_autosave(self, selected: RecoveryFile | None = None) -> bool:
        if not self.path:
            return False
        with project_write_lock(self.path.parent):
            return self._restore_locked(selected)

    def _restore_locked(self, selected: RecoveryFile | None) -> bool:
        """在发布内存状态前固定本窗口的恢复副本，避免其他窗口清理原稿。"""
        candidates = self.recovery_candidates()
        if selected is not None and selected not in candidates:
            raise ValueError("草稿已更新，请重新选择")
        target = self.autosave_path()
        if not candidates or target is None:
            return False
        selected = selected or candidates[0]
        text = selected.read()
        restored = self.store.parse_autosave(text)
        restored.ensure_code_files()
        payload = json.loads(text)
        inputs = payload.get("pending_inputs")
        baseline = self._disk.fingerprint(target.parent)
        changed = payload.get("baseline", baseline) != baseline
        if target != selected.path:
            if target.exists():
                raise ValueError("当前窗口已有草稿，请先保存或放弃修改")
            # 保留原始基线和未合并输入，旧格式也从本次恢复开始跟踪磁盘版本。
            payload.setdefault("baseline", baseline)
            payload["draft_id"] = uuid4().hex
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            self._atomic_write(target, text)
        self._owned_draft = (target, text_digest(text))
        self.recovered_inputs = [item for item in inputs if isinstance(item, str)] if isinstance(inputs, list) else []
        self._restore_conflict = target.parent.resolve() if changed or payload.get("restore_conflict") else None
        self._restored_draft = selected if selected.path != target else None
        self.program = restored
        self.dirty = True
        self.history.clear()
        return True

    def commit(self, description: str, operation: Callable[[Program], None]) -> bool:
        self._migrate_debug_breakpoints()
        # 只复制一份工作 AST 执行操作；序列化结果由历史接管并共享未变子树。
        before = self.program
        before_data = before.to_dict()
        working = Program.from_dict(before_data)
        try:
            operation(working)
            working.ensure_code_files()
            self._normalize_debug_breakpoints(working)
        except BaseException:
            self.program = before
            raise
        after = working
        after_data = after.to_dict()
        if after_data == before_data and self._program_hash(after_data) == self._program_hash(before_data):
            self.program = before
            return False
        # 历史不持有可变 AST，避免工作区会话等直接修改污染旧记录。
        self.history.record_data(before_data, after_data, description)
        self.program = after
        self.program.ensure_code_files()
        self._refresh_dirty_state(after_data)
        return True

    def commit_form_change(self, index: int, form: WindowForm, description: str) -> None:
        """记录已校验的窗体变更，复用源码和断点数据。"""
        before = self.program.to_dict()
        form_data = list(before["forms"])
        form_data[index] = form.to_dict()
        self.history.record_data(before, {**before, "forms": form_data}, description)
        forms = list(self.program.forms)
        forms[index] = form
        self.program = replace(self.program, forms=forms)
        # 先比较窗体，通常在此即可判断未保存，无需遍历全部源码。
        clean = self._clean_program
        self.dirty = forms != clean.forms or replace(
            self.program, forms=clean.forms,
            metadata={key: value for key, value in self.program.metadata.items() if key != KEY_WORKSPACE_SESSION},
        ) != replace(clean, metadata={key: value for key, value in clean.metadata.items() if key != KEY_WORKSPACE_SESSION})
        if not self.dirty and not self.recovered_inputs:
            self.discard_owned_draft()

    def append_form_event(self, form: WindowForm, routine: Subroutine) -> None:
        """原子记录新建事件和绑定，复用其余项目对象。"""
        self._migrate_debug_breakpoints()
        program = self.program
        before = program.to_dict()
        form_index = next(index for index, item in enumerate(program.forms) if item.id == form.id)
        assemblies = list(program.assemblies)
        assemblies_data = list(before["assemblies"])
        code_files = program.code_files
        assembly_index = next((index for index, item in enumerate(assemblies) if item.id == form.assembly_id), None)
        if assembly_index is not None:
            assembly = assemblies[assembly_index]
            assemblies[assembly_index] = replace(assembly, subroutines=[*assembly.subroutines, routine])
            assembly_data = assemblies_data[assembly_index]
            assemblies_data[assembly_index] = {
                **assembly_data, "subroutines": [*assembly_data["subroutines"], routine.to_dict()],
            }
        else:
            base_name = f"窗口程序集_{form.name.lstrip('_') or '窗口'}"
            names_list: list[Any] = [*assemblies, *code_files]
            names = {item.name.casefold() for item in names_list}
            paths = {self._normalized_code_file_path(item.relative_path).as_posix().casefold() for item in code_files}
            name = base_name
            suffix = 2
            while name.casefold() in names or f"{name}{SOURCE_SUFFIX}".casefold() in paths:
                name = f"{base_name}{suffix}"
                suffix += 1
            assembly = Assembly(name=name, subroutines=[routine])
            assemblies.append(assembly)
            assemblies_data.append(assembly.to_dict())
            form = replace(form, assembly_id=assembly.id)
        if program.code_file_for_assembly(assembly.id) is None:
            # 声明文件的程序集索引也在首个事件事务中同步，保留已有文件对象和 ID。
            code_files = list(code_files)
            if not assembly.is_class:
                for index, item in enumerate(code_files):
                    if item.file_kind in {"globals", "types"} and assembly.id not in item.assembly_ids:
                        code_files[index] = replace(item, assembly_ids=[*item.assembly_ids, assembly.id])
            file = CodeFile(
                name=assembly.name, relative_path=f"{assembly.name}{SOURCE_SUFFIX}", assembly_ids=[assembly.id],
            )
            declaration_index = next((i for i, item in enumerate(code_files) if item.file_kind != "code"), len(code_files))
            code_files.insert(declaration_index, file)
        forms = list(program.forms)
        forms[form_index] = form
        metadata = deepcopy(program.metadata) if program.metadata.get(KEY_DEBUG_BREAKPOINTS) else program.metadata
        after = replace(program, forms=forms, assemblies=assemblies, code_files=code_files, metadata=metadata)
        self._normalize_debug_breakpoints(after)
        forms_data = list(before["forms"])
        forms_data[form_index] = form.to_dict()
        self.history.record_data(before, {
            **before, "forms": forms_data, "assemblies": assemblies_data, "metadata": deepcopy(after.metadata),
            "code_files": before["code_files"] if code_files is program.code_files else [item.to_dict() for item in code_files],
        }, "创建并绑定组件事件")
        self.program = after
        self.dirty = True

    def insert_subroutine(self, assembly_id: str, routine: Subroutine, position: int) -> None:
        """在指定程序集中插入函数，复用现有函数对象及历史数据。"""
        self._commit_subroutine_change(assembly_id, routine, position, "新建子程序", insert=True)

    def replace_subroutine_declaration(
        self, assembly_id: str, routine: Subroutine, position: int, description: str,
    ) -> None:
        """保存函数声明变更，保留该函数的正文对象。"""
        self._commit_subroutine_change(assembly_id, routine, position, description, insert=False)

    def commit_declarations(
        self, description: str, *, assembly: Assembly | None = None,
        project_rows: (
            tuple[Literal["constants"], list[Constant]] | tuple[Literal["resources"], list[ProjectResource]] | None
        ) = None,
    ) -> None:
        """记录已校验的声明变更，复用未改动的正文、对象及历史数据。"""
        if assembly is not None:
            self._migrate_debug_breakpoints()
        current = self.program
        before = current.to_dict()
        if assembly is not None:
            index = next(i for i, item in enumerate(current.assemblies) if item.id == assembly.id)
            assemblies = list(current.assemblies)
            assemblies[index] = assembly
            updated = replace(current, assemblies=assemblies)
            assembly_data = list(before["assemblies"])
            # 声明层事务不修改子程序，保留其现有序列化快照。
            assembly_data[index] = {
                **replace(assembly, subroutines=[]).to_dict(),
                "subroutines": assembly_data[index]["subroutines"],
            }
            changes = {"assemblies": assembly_data}
        elif project_rows is not None:
            section = project_rows[0]
            if project_rows[0] == "constants":
                updated = replace(current, constants=project_rows[1])
                rows: Iterable[Constant | ProjectResource] = updated.constants
            else:
                updated = replace(current, resources=project_rows[1])
                rows = updated.resources
            changes = {section: [item.to_dict() for item in rows]}
        else:
            raise ValueError("声明变更缺少目标")
        # 全局变量、类型和类成员可能改变旧项目中同文件的源码行号。
        if assembly is not None and KEY_DEBUG_BREAKPOINTS in current.metadata:
            updated = replace(updated, metadata=deepcopy(current.metadata))
            self._normalize_debug_breakpoints(updated)
        after_data = {**before, **changes, "metadata": deepcopy(updated.metadata)}
        self.history.record_data(before, after_data, description)
        self.program = updated
        self._refresh_dirty_state(after_data)

    def _commit_subroutine_change(
        self, assembly_id: str, routine: Subroutine, position: int, description: str, *, insert: bool,
    ) -> None:
        self._migrate_debug_breakpoints()
        program = self.program
        before = program.to_dict()
        assembly_index = next(index for index, item in enumerate(program.assemblies) if item.id == assembly_id)
        assembly = program.assemblies[assembly_index]
        routines = list(assembly.subroutines)
        if insert:
            routines.insert(position, routine)
        else:
            routines[position] = routine
        updated_assembly = replace(assembly, subroutines=routines)
        assemblies = list(program.assemblies)
        assemblies[assembly_index] = updated_assembly
        after_assemblies = list(before["assemblies"])
        routine_data = list(after_assemblies[assembly_index]["subroutines"])
        if insert:
            routine_data.insert(position, routine.to_dict())
        else:
            # 紧邻的历史快照共享正文，只序列化函数声明和参数变量。
            routine_data[position] = {
                **replace(routine, statements=[]).to_dict(), "statements": routine_data[position]["statements"],
            }
        after_assemblies[assembly_index] = {**after_assemblies[assembly_index], "subroutines": routine_data}
        metadata = deepcopy(program.metadata) if program.metadata.get(KEY_DEBUG_BREAKPOINTS) else program.metadata
        after = replace(program, assemblies=assemblies, metadata=metadata)
        self._normalize_debug_breakpoints(after)
        after_data = {**before, "assemblies": after_assemblies, "metadata": deepcopy(after.metadata)}
        self.history.record_data(before, after_data, description)
        self.program = after
        self._refresh_dirty_state(after_data)

    def commit_validated(self, description: str, operation: Callable[[Program], None]) -> bool:
        def validated(program: Program) -> None:
            operation(program)
            self.validate_edit(self.program, program)

        return self.commit(description, validated)

    def validate_edit(self, previous: Program, program: Program) -> None:
        """按编辑期规则校验候选项目，允许原有的未命名声明。"""
        project_root = self.path.parent if self.path is not None else None
        previous_names = invalid_declaration_names(previous)
        program.ensure_code_files()
        remaining_names = invalid_declaration_names(program) if previous_names else {}
        errors = [
            issue.message
            for issue in self.validator.validate(
                program,
                project_root,
                validate_calls=False,
                # 编辑声明或正文时允许用户暂时还没有写完返回语句；
                # 文档检查、构建和导出仍使用严格的默认校验。
                validate_return_values=False,
            )
            if issue.level == "error" and not (
                issue.code == "invalid_name"
                and issue.node_id in previous_names
                and remaining_names.get(issue.node_id) == previous_names[issue.node_id]
            )
        ]
        if errors:
            raise ValueError("\n".join(errors))

    def coalesce_history_after(self, previous: HistoryEntry | None, description: str) -> bool:
        """把指定位置之后的多个相关修改合并为一个撤销步骤。"""
        return self.history.coalesce_after(previous, description)

    def replace_program(self, program: Program, description: str = "替换项目") -> bool:
        self._migrate_debug_breakpoints()
        # 快速路径：哈希一致时跳过完整快照和反序列化，避免大项目重复序列化。
        incoming_data = program.to_dict()
        if self._program_hash(incoming_data) == self._program_hash(self.program.to_dict()):
            return False
        before = self.snapshot()
        after = Program.from_dict(incoming_data)
        previous = {(str(item.get("file_id")), str(item.get("line"))): item.get("statement_id")
                    for item in self.get_debug_breakpoints() if item.get("statement_id")}
        incoming = after.metadata.get(KEY_DEBUG_BREAKPOINTS, [])
        if isinstance(incoming, list):
            for item in incoming:
                if isinstance(item, dict) and not item.get("statement_id"):
                    statement_id = previous.get((str(item.get("file_id")), str(item.get("line"))))
                    if statement_id:
                        item["statement_id"] = statement_id
        self.program = after
        self.program.ensure_code_files()
        self._normalize_debug_breakpoints(self.program)
        self.history.record(before, after, description)
        self._refresh_dirty_state()
        return True

    def undo(self) -> bool:
        restored = self.history.undo(self.program)
        if restored is None:
            return False
        self.program = restored
        self.program.ensure_code_files()
        self._normalize_debug_breakpoints(self.program)
        self._refresh_dirty_state()
        return True

    def redo(self) -> bool:
        restored = self.history.redo(self.program)
        if restored is None:
            return False
        self.program = restored
        self.program.ensure_code_files()
        self._normalize_debug_breakpoints(self.program)
        self._refresh_dirty_state()
        return True

    def _normalize_debug_breakpoints(self, program: Program | None = None, *, source_program: Program | None = None) -> None:
        """Refresh persisted breakpoint line fallbacks after document edits.

        Stable statement IDs remain authoritative; the line field is updated so
        older consumers and the UI table stay synchronized after rows move.
        Entries whose statement/file was removed are deleted in the same
        document transaction; undo restores both source and breakpoints.
        """
        target = program or self.program
        serialization = source_program or target
        self.breakpoint_binding.normalize(target, serialization)

    def _migrate_debug_breakpoints(self) -> None:
        """Bind old line-only breakpoints before source changes, without history."""
        self.breakpoint_binding.migrate(self.program, self.program)

    def read_source(self) -> str:
        return mask_index_values(self.serializer.serialize(self.program))

    def get_build_configuration(self) -> BuildConfiguration:
        return build_configuration(self.program.metadata)

    def set_build_configuration(self, configuration: BuildConfiguration) -> bool:
        if configuration == self.get_build_configuration():
            return False

        def operation(program: Program) -> None:
            set_build_configuration(program.metadata, configuration)

        return self.commit_validated("更新构建和运行环境", operation)

    def get_debug_breakpoints(self) -> list[dict[str, object]]:
        return self.breakpoint_binding.get(self.program)

    def get_statement_line_ranges(self, code_file_id: str) -> dict[str, tuple[int, int]]:
        """Return current serialized source line ranges keyed by statement id."""
        return self.breakpoint_binding.statement_line_ranges(self.program, code_file_id)

    def debug_breakpoint_line(self, breakpoint: dict[str, object]) -> int | None:
        """Resolve a persisted breakpoint to its current source line.

        Statement IDs are preferred because table edits can shift line numbers;
        the stored line remains a compatibility fallback for older projects.
        """
        return self.breakpoint_binding.line(self.program, breakpoint)

    def set_debug_breakpoints(self, breakpoints: list[dict[str, object]]) -> bool:
        def operation(program: Program) -> None:
            self.breakpoint_binding.set(program, breakpoints)

        return self.commit("更新断点", operation)

    def set_workspace_session(self, session: dict[str, object]) -> bool:
        """保存内容区标签会话，不写入撤销栈。"""
        if self.program.metadata.get(KEY_WORKSPACE_SESSION) == session:
            return False
        self.program.metadata[KEY_WORKSPACE_SESSION] = deepcopy(session)
        self._refresh_dirty_state()
        return True

    def write_source(self, source: str) -> None:
        parsed = self.serializer.deserialize(source)
        for key in (KEY_BUILD_CONFIGURATION, KEY_DEBUG_BREAKPOINTS, *PROJECT_METADATA_KEYS, KEY_SOURCE_FOLDERS):
            if key in self.program.metadata:
                parsed.metadata[key] = deepcopy(self.program.metadata[key])
        self._preserve_program_ids(self.program, parsed)
        self._resolve_program_types(parsed)
        self.replace_program(parsed, "写入源码")

    def read_subroutine_source(self, subroutine_id: str) -> str:
        found = self.program.find_subroutine(subroutine_id)
        if found is None:
            raise KeyError(f"找不到子程序：{subroutine_id}")
        assembly, subroutine = found
        return self.serializer.serialize_subroutine(
            subroutine,
            assembly.name,
            is_class=assembly.is_class,
        )

    def write_subroutine_source(self, subroutine_id: str, source: str) -> None:
        self.write_subroutine_sources({subroutine_id: source})

    def write_subroutine_sources(self, sources: dict[str, str]) -> bool:
        """Validate all source drafts before recording one atomic document change."""
        replacements: dict[str, Subroutine] = {}
        for subroutine_id, source in sources.items():
            target = self.get_subroutine(subroutine_id)
            if source == self.read_subroutine_source(subroutine_id):
                continue
            found = self.program.find_subroutine(subroutine_id)
            if found is None:
                raise KeyError(f"找不到子程序：{subroutine_id}")
            assembly, _ = found
            parsed = self.serializer.deserialize_subroutine(source, assembly.name)
            self._preserve_subroutine_ids(target, parsed)
            previous_nodes: tuple[Subroutine | Parameter | Variable, ...] = (
                target,
                *target.parameters,
                *target.variables,
            )
            old_nodes = {node.id: node for node in previous_nodes}
            parsed_nodes: tuple[Subroutine | Parameter | Variable, ...] = (
                parsed,
                *parsed.parameters,
                *parsed.variables,
            )
            for node in parsed_nodes:
                field = "return_type" if isinstance(node, Subroutine) else "type"
                previous = old_nodes.get(node.id)
                current_type = getattr(previous, field) if previous is not None else DataType("")
                declared = getattr(node, field)
                setattr(node, field, resolve_type(self.program, type_label(declared), current_type, field == "return_type"))
            replacements[subroutine_id] = parsed
        if not replacements:
            return False

        def operation(program: Program) -> None:
            for subroutine_id, parsed in replacements.items():
                current = program.find_subroutine(subroutine_id)
                if current is None:
                    raise KeyError(f"找不到子程序：{subroutine_id}")
                assembly, destination = current
                position = assembly.subroutines.index(destination)
                assembly.subroutines[position] = deepcopy(parsed)

        return self.commit_validated("写入子程序源码", operation)

    def save(self, path: str | Path | None = None, write_source_sidecar: bool = False, *, validate: bool = True) -> Path:
        target = project_path(path or self.path or f"{self.program.name}{PROJECT_SUFFIX}")
        if self._restore_conflict == target.parent.resolve():
            raise ValueError("草稿保存后项目已被外部修改，请另存到新目录，再核对两份项目")
        # 回滚只需要隔离的数据，失败时再重建项目对象。
        before = self.program.to_dict()
        previous_path = self.path
        previous_dirty = self.dirty
        try:
            self.program.ensure_code_files()
            if self._has_unresolved_source_identity():
                raise ValueError(
                    "项目源码尚未完整载入，不能保存内部索引占位值；请先检查错误列表中的源码载入诊断。"
                )
            self._migrate_debug_breakpoints()
            self._normalize_debug_breakpoints(self.program, source_program=self.program)
            if validate:
                # 保存只检查结构和资源完整性；函数调用由显式检查或构建线程统一校验。
                errors = [
                    issue for issue in self.validate(target.parent, validate_calls=False)
                    if issue.level == "error"
                ]
                if errors:
                    details = "\n".join(f"{issue.code}: {issue.message}" for issue in errors)
                    raise ValueError(f"项目校验失败：\n{details}")
            with project_write_lock(target.parent):
                self._disk, saved = self._save_project_transaction(target, write_source_sidecar)
        except BaseException:
            # 断点规范化属于保存事务；失败或中断都要恢复内存状态，
            # 然后原样抛出异常，不把用户中断转换成保存成功。
            self.program = Program.from_dict(before)
            self.path = previous_path
            self.dirty = previous_dirty
            raise
        self.path = target
        self._mark_clean(saved)
        self.discard_owned_draft()
        return target

    def _save_project_transaction(self, target: Path, write_source_sidecar: bool) -> tuple[ProjectBaseline, Program]:
        root = target.parent.resolve()
        root.mkdir(parents=True, exist_ok=True)
        # 稳定 ID 来自项目数据，不能直接进入临时目录名；随机后缀同时避免并发保存冲突。
        temporary_root = root / f".{target.stem}.sulang-save-{uuid4().hex}"
        temporary_root.mkdir(parents=True)
        transaction_error: BaseException | None = None
        preserve_transaction = False
        try:
            temporary_project = temporary_root / target.name
            stored_program = self.snapshot()
            baseline = ProjectBaseline()
            self._save_code_file_sidecars(temporary_project, stored_program, existing_root=root, baseline=baseline)
            # 汇总源码只由“导出源码”显式生成；普通项目保存仅发布清单和
            # code_files 中列出的单文件源码。该参数仅保留给兼容调用方。
            if write_source_sidecar:
                aggregate = root / target.with_suffix(SOURCE_SUFFIX).name
                if any(root / item.relative_path == aggregate for item in stored_program.code_files):
                    raise ValueError("汇总源码与项目代码文件同名，不能覆盖")
                exported = self.serializer.serialize(stored_program)
                self._disk.check(aggregate, exported)
                self._atomic_write(
                    temporary_project.with_suffix(SOURCE_SUFFIX),
                    exported,
                )
            self.store.save_manifest(stored_program, temporary_project)
            manifest = temporary_project.read_text(encoding="utf-8")
            self._disk.check(target, manifest)
            baseline.remember(target, manifest)
            staged_files = sorted(
                (path for path in temporary_root.rglob("*") if path.is_file()),
                key=lambda path: (
                    path == temporary_project,
                    path.relative_to(temporary_root).as_posix().casefold(),
                ),
            )
            backup_root = temporary_root / "__backup__"
            published: list[tuple[Path, Path | None]] = []
            created_directories: set[Path] = set()
            try:
                for staged in staged_files:
                    relative = staged.relative_to(temporary_root)
                    destination = root / relative
                    if destination == backup_root or backup_root in destination.parents:
                        continue
                    resolved_destination = destination.resolve(strict=False)
                    if root not in resolved_destination.parents:
                        raise ValueError(f"保存目标路径超出项目目录：{relative.as_posix()}")
                    created_directories.update(self._missing_parent_directories(root, destination.parent))
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    # 暂存期间磁盘仍可能变化，发布前再次核对将被替换的文件。
                    if staged == temporary_project:
                        baseline.verify_sources(target)
                    self._disk.check(destination, staged.read_text(encoding="utf-8"))
                    if destination.exists() or destination.is_symlink():
                        backup = backup_root / relative
                        backup.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            destination.replace(backup)
                        except BaseException:
                            # 极少数文件系统可能在操作完成后仍报告错误；只要备份
                            # 已出现，就纳入同一轮回滚，避免清理时误删旧内容。
                            if backup.exists() or backup.is_symlink():
                                published.append((destination, backup))
                            raise
                        published.append((destination, backup))
                    else:
                        published.append((destination, None))
                    staged.replace(destination)
                return baseline, stored_program
            except BaseException as error:
                # 开始恢复前先保留材料；回滚本身再次被中断，也不能让 finally
                # 删除尚未恢复的唯一备份。只有全部恢复成功才允许清理。
                preserve_transaction = True
                rollback_errors = self._rollback_saved_files(published, created_directories)
                if rollback_errors:
                    details = "；".join(rollback_errors)
                    self._add_exception_note(
                        error,
                        f"磁盘回滚未完全成功，恢复材料保留在 {temporary_root}：{details}",
                    )
                else:
                    preserve_transaction = False
                raise
        except BaseException as error:
            transaction_error = error
            raise
        finally:
            if temporary_root.exists() and not preserve_transaction:
                try:
                    self._remove_tree(temporary_root)
                except BaseException as cleanup_error:
                    # 发布或暂存已有主异常时，清理错误只能作为补充信息，不能
                    # 覆盖真正的保存失败；发布已成功时也不能把磁盘成功误报为失败。
                    if transaction_error is not None:
                        self._add_exception_note(
                            transaction_error,
                            f"保存暂存目录清理失败，残留目录为 {temporary_root}：{cleanup_error}",
                        )
                    elif not isinstance(cleanup_error, OSError):
                        raise

    @staticmethod
    def _missing_parent_directories(root: Path, parent: Path) -> set[Path]:
        """返回发布前不存在且位于项目根目录内的父目录。"""
        missing: set[Path] = set()
        current = parent
        while current != root and root in current.parents:
            if current.exists() or current.is_symlink():
                break
            missing.add(current)
            current = current.parent
        return missing

    @staticmethod
    def _rollback_saved_files(
        published: list[tuple[Path, Path | None]],
        created_directories: set[Path],
    ) -> list[str]:
        """逆序恢复已进入发布阶段的文件，并继续尝试所有目标。"""
        # 这里已处于失败恢复阶段；二次中断也作为恢复失败记录，交给调用方
        # 保留暂存材料并抛出原始异常，避免清理覆盖最初的失败原因。
        errors: list[str] = []
        for destination, backup in reversed(published):
            try:
                if destination.exists() or destination.is_symlink():
                    destination.unlink()
            except (OSError, KeyboardInterrupt, SystemExit) as error:
                errors.append(f"无法移除新文件 {destination}（{error}）")
                continue
            if backup is None or not (backup.exists() or backup.is_symlink()):
                continue
            try:
                destination.parent.mkdir(parents=True, exist_ok=True)
                backup.replace(destination)
            except (OSError, KeyboardInterrupt, SystemExit) as error:
                errors.append(f"无法恢复旧文件 {destination}（{error}）")
        for directory in sorted(created_directories, key=lambda path: len(path.parts), reverse=True):
            try:
                directory.rmdir()
            except FileNotFoundError:
                continue
            except (OSError, KeyboardInterrupt, SystemExit) as error:
                errors.append(f"无法清理新目录 {directory}（{error}）")
        return errors

    @staticmethod
    def _add_exception_note(error: BaseException, message: str) -> None:
        """在支持异常备注的 Python 中附加恢复信息，同时保持原始异常为主因。"""
        add_note = getattr(error, "add_note", None)
        if callable(add_note):
            add_note(message)
        elif error.args:
            error.args = (f"{error.args[0]}\n{message}", *error.args[1:])
        else:
            error.args = (message,)

    def save_source(self, path: str | Path) -> Path:
        target = source_path(path)
        if self.path is not None:
            managed = {(self.path.parent / item.relative_path).resolve() for item in self.program.code_files}
            if target.resolve() in managed:
                raise ValueError("导出汇总源码不能覆盖项目代码文件，请选择其他路径")
        with project_write_lock(self.path.parent if self.path else target.parent):
            self.source_store.write(target, self.read_source())
        return target

    def read_code_file_source(self, code_file_id: str) -> str:
        code_file = self.get_code_file(code_file_id)
        return mask_index_values(
            self.serializer.serialize_code_file(self.program, code_file.id)
        )

    def parse_code_file_source(
        self,
        code_file_id: str,
        source: str,
        *,
        validate: bool = True,
        base_program: Program | None = None,
        resolve_types: bool = True,
    ) -> Program:
        """解析代码文件；批量载入时可复用同一份工作快照。

        普通编辑仍为每次调用创建独立候选，保证事务隔离。项目打开时
        多个源码文件会连续合并，传入 ``base_program`` 可避免每个文件
        重复深拷贝整个项目；类型解析也延后到全部文件合并后统一执行。
        """
        code_file = self.get_code_file(code_file_id)
        parsed = self.serializer.deserialize_code_file(source, code_file.name)
        candidate = base_program if base_program is not None else self.snapshot()
        if code_file.file_kind == "resources":
            self._apply_parsed_resource_file(candidate, parsed)
        elif code_file.file_kind in {"globals", "types"}:
            self._apply_parsed_declaration_file(candidate, code_file_id, parsed)
        else:
            self._apply_parsed_code_file(candidate, code_file_id, parsed)
        if resolve_types:
            self._resolve_program_types(candidate)
        if validate:
            errors = [
                issue.message
                for issue in self.validator.validate(
                    candidate,
                    self.path.parent if self.path is not None else None,
                    validate_calls=False,
                )
                if issue.level == "error"
            ]
            if errors:
                raise ValueError("\n".join(errors))
        return candidate

    @staticmethod
    def _apply_parsed_resource_file(program: Program, parsed: Program) -> None:
        """使用资源源码替换项目资源，并尽量保留稳定 ID。"""
        ProjectDocument._preserve_resource_ids(program.resources, parsed.resources)
        program.resources = parsed.resources

    @staticmethod
    def _apply_parsed_declaration_file(
        program: Program,
        code_file_id: str,
        parsed: Program,
    ) -> None:
        """合并工程级声明文件，并按清单指纹恢复原程序集归属。"""
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        referenced = [
            assembly
            for assembly in program.assemblies
            if assembly.id in set(code_file.assembly_ids) and not assembly.is_class
        ]
        attribute = "global_variables" if code_file.file_kind == "globals" else "type_definitions"
        incoming = [
            declaration
            for assembly in parsed.assemblies
            for declaration in getattr(assembly, attribute)
        ]
        existing_with_owners = [
            (assembly, declaration)
            for assembly in referenced
            for declaration in getattr(assembly, attribute)
        ]
        existing = [declaration for _assembly, declaration in existing_with_owners]

        # 新格式不再记录程序集名称，优先复用原本承载同类声明的程序集；
        # 若文件是空的，则只清空旧声明，不为纯空白项目创建占位程序集。
        target = next((assembly for assembly in referenced if getattr(assembly, attribute)), None)
        target = target or next(iter(referenced), None)
        if target is None and incoming:
            target = next((item for item in program.assemblies if not item.is_class), None)
            if target is None:
                names = {item.name for item in program.assemblies}
                index = 1
                while f"程序集{index}" in names:
                    index += 1
                target = Assembly(name=f"程序集{index}")
                program.assemblies.append(target)
            if target.id not in code_file.assembly_ids:
                code_file.assembly_ids.append(target.id)

        matches = ProjectDocument._match_indices(
            existing,
            incoming,
            lambda item: name_match_key(item.name),
        )
        owners: dict[int, Assembly] = {}
        for old_index, new_index in matches:
            owner, old = existing_with_owners[old_index]
            new = incoming[new_index]
            owners[new_index] = owner
            new.id = old.id
            if code_file.file_kind == "types":
                for old_member, new_member in ProjectDocument._match_nodes(
                    old.members,
                    new.members,
                    lambda item: name_match_key(item.name),
                ):
                    new_member.id = old_member.id

        for assembly in referenced:
            setattr(assembly, attribute, [])
        if target is not None:
            for index, declaration in enumerate(incoming):
                owner = owners.get(index, target)
                getattr(owner, attribute).append(declaration)

    @staticmethod
    def _preserve_resource_ids(old_resources, new_resources) -> None:
        matched_old: set[str] = set()
        for new in new_resources:
            match = next((old for old in old_resources if old.id not in matched_old and (
                ProjectDocument._resource_names_match(old, new)
                or resource_match_key(old.name, old.resource_id)
                == resource_match_key(new.name, new.resource_id)
            )), None)
            if match is None:
                continue
            matched_old.add(match.id)
            new.id = match.id
            if not new.resource_id:
                new.resource_id = match.resource_id

        used_ids = {
            int(resource.resource_id)
            for resource in new_resources
            if resource.resource_id.isdecimal()
        }
        next_id = 2000
        for resource in new_resources:
            if resource.resource_id:
                continue
            while next_id in used_ids:
                next_id += 1
            resource.resource_id = str(next_id)
            used_ids.add(next_id)
            next_id += 1

    @staticmethod
    def _resource_names_match(old, new) -> bool:
        """按名称恢复旧资源；清单占位名称使用资源指纹编码。"""
        encoded = decode_index_value(old.name)
        if encoded:
            return encoded == resource_fingerprint(new.name, old.resource_id)
        return old.name.strip().casefold() == new.name.strip().casefold()

    @staticmethod
    def _apply_parsed_code_file(program: Program, code_file_id: str, parsed: Program) -> None:
        code_file = program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        old_assemblies = [
            assembly for assembly in program.assemblies
            if assembly.id in set(code_file.assembly_ids)
        ]
        old_positions = [
            index for index, assembly in enumerate(program.assemblies)
            if assembly.id in set(code_file.assembly_ids)
        ]
        replacements: list[Assembly] = []
        for index, new_assembly in enumerate(parsed.assemblies):
            old_assembly = next(
                (
                    candidate
                    for candidate in old_assemblies
                    if name_match_key(candidate.name) == name_match_key(new_assembly.name)
                    and candidate.id not in {item.id for item in replacements}
                ),
                old_assemblies[index] if index < len(old_assemblies) else None,
            )
            if old_assembly is not None:
                if program.metadata.get(KEY_SPLIT_DECLARATION_FILES) and not new_assembly.is_class:
                    # 函数文件不再重复保存全局变量和数据类型；载入函数文件
                    # 时保留清单索引或已载入声明文件中的对应节点。
                    new_assembly.global_variables = deepcopy(old_assembly.global_variables)
                    new_assembly.type_definitions = deepcopy(old_assembly.type_definitions)
                ProjectDocument._preserve_assembly_ids(old_assembly, new_assembly)
            replacements.append(new_assembly)
        if not replacements:
            raise ValueError(f"代码文件“{code_file.name}”中没有程序集声明")
        old_ids = set(code_file.assembly_ids)
        program.assemblies = [assembly for assembly in program.assemblies if assembly.id not in old_ids]
        insertion = min(old_positions, default=len(program.assemblies))
        insertion = min(insertion, len(program.assemblies))
        program.assemblies[insertion:insertion] = replacements
        code_file.assembly_ids = [assembly.id for assembly in replacements]
        parsed_embeds = [CppEmbed.from_dict(item) for item in parsed.metadata.get(KEY_CPP_EMBEDS, [])]
        ProjectDocument._preserve_cpp_embed_ids(code_file.cpp_embeds, parsed_embeds)
        code_file.cpp_embeds = parsed_embeds
        program.name = program.name or parsed.name

    @staticmethod
    def _resolve_program_types(program: Program) -> None:
        for assembly in program.assemblies:
            for variable in named_declarations((
                *assembly.global_variables,
                *assembly.assembly_variables,
            )):
                if (
                    decode_index_value(variable.name) is not None
                    or type_label(variable.type) in {"", "通用型"}
                ):
                    continue
                variable.type = resolve_type(program, type_label(variable.type), variable.type, False)
            for type_definition in named_declarations(assembly.type_definitions):
                for member in named_declarations(type_definition.members):
                    if (
                        decode_index_value(member.name) is not None
                        or type_label(member.type) in {"", "通用型"}
                    ):
                        continue
                    member.type = resolve_type(program, type_label(member.type), member.type, False)
            for subroutine in named_declarations(assembly.subroutines):
                # 文件解析失败时清单只剩内部索引，不能再解析其占位类型，
                # 否则会覆盖原始文件诊断并中断整个项目的非严格载入。
                if decode_index_value(subroutine.name) is not None:
                    continue
                subroutine.return_type = resolve_type(
                    program,
                    type_label(subroutine.return_type),
                    subroutine.return_type,
                    True,
                )
                for parameter in named_declarations(subroutine.parameters):
                    if decode_index_value(parameter.name) is not None:
                        continue
                    parameter.type = resolve_type(program, type_label(parameter.type), parameter.type, False)
                for variable in named_declarations(subroutine.variables):
                    if decode_index_value(variable.name) is not None:
                        continue
                    variable.type = resolve_type(program, type_label(variable.type), variable.type, False)

    @staticmethod
    def _preserve_cpp_embed_ids(old: list[CppEmbed], new: list[CppEmbed]) -> None:
        for old_embed, new_embed in ProjectDocument._match_nodes(
            old,
            new,
            lambda item: cpp_embed_match_key(item.mode, item.name, item.path),
        ):
            new_embed.id = old_embed.id
            new_embed.enabled = old_embed.enabled
            new_embed.compile_only = old_embed.compile_only

    @staticmethod
    def _preserve_assembly_ids(old: Assembly, new: Assembly) -> None:
        new.id = old.id
        for old_variables, new_variables in (
            (old.global_variables, new.global_variables),
            (old.assembly_variables, new.assembly_variables),
        ):
            for old_variable, new_variable in ProjectDocument._match_nodes(
                old_variables, new_variables, lambda item: name_match_key(item.name)
            ):
                new_variable.id = old_variable.id
                if new_variable.type.name == old_variable.type.name:
                    new_variable.type = old_variable.type
        for old_type, new_type in ProjectDocument._match_nodes(
            old.type_definitions, new.type_definitions, lambda item: name_match_key(item.name)
        ):
            new_type.id = old_type.id
            for old_member, new_member in ProjectDocument._match_nodes(
                old_type.members, new_type.members, lambda item: name_match_key(item.name)
            ):
                new_member.id = old_member.id
        for old_subroutine, new_subroutine in ProjectDocument._match_nodes(
            old.subroutines, new.subroutines, lambda item: name_match_key(item.name)
        ):
            ProjectDocument._preserve_subroutine_ids(old_subroutine, new_subroutine)

    def parse_code_file_sources(
        self, sources: dict[str, str], new_sources: dict[str, str] | None = None,
    ) -> Program:
        """在隔离快照中合并多份易代码，最后统一解析跨文件类型；不提交历史。"""
        candidate = self.snapshot()
        for file_id, source in sources.items():
            self.parse_code_file_source(
                file_id, source, validate=False, base_program=candidate, resolve_types=False,
            )
        for path, source in (new_sources or {}).items():
            normalized = self._normalized_code_file_path(path)
            if normalized.as_posix() != path:
                raise ValueError("新建源码必须使用规范的 .su 相对路径")
            self._ensure_unique_code_file_path(candidate, normalized)
            if not any(line.startswith((".程序集 ", ".类模块 ")) for line in source.splitlines()):
                raise ValueError("新建源码必须显式声明程序集或类模块")
            parsed = self.serializer.deserialize_code_file(source, normalized.stem)
            if len(parsed.assemblies) != 1:
                raise ValueError("新建代码文件必须包含一个程序集或类模块")
            code_file = CodeFile(name=normalized.stem, relative_path=path)
            candidate.code_files.append(code_file)
            self._apply_parsed_code_file(candidate, code_file.id, parsed)
        self._resolve_program_types(candidate)
        return candidate

    def write_code_file_source(self, code_file_id: str, source: str, *, validate: bool = True) -> bool:
        candidate = self.parse_code_file_source(code_file_id, source, validate=validate)
        return self.replace_program(candidate, "写入代码文件源码")

    def source_path_for_code_file(self, code_file_id: str, project_root: str | Path | None = None) -> Path:
        code_file = self.get_code_file(code_file_id)
        root = Path(project_root or (self.path.parent if self.path else Path.cwd())).resolve()
        relative = Path(code_file.relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"代码文件路径必须位于项目目录内：{code_file.relative_path}")
        target = (root / relative).resolve()
        if root not in target.parents and target != root:
            raise ValueError(f"代码文件路径超出项目目录：{code_file.relative_path}")
        return target

    def load_code_file_source(
        self,
        code_file_id: str,
        path: str | Path,
        *,
        strict: bool = True,
        validate_candidate: bool | None = None,
        collect_diagnostics: bool = True,
    ) -> bool:
        source_path = Path(path)
        try:
            source = source_path.read_text(encoding="utf-8")
            candidate = self.parse_code_file_source(
                code_file_id,
                source,
                validate=strict if validate_candidate is None else validate_candidate,
            )
        except (OSError, UnicodeError, ValueError, KeyError) as error:
            if strict:
                raise
            message = "文件不是有效的 UTF-8 文本" if isinstance(error, UnicodeError) else str(error)
            self._append_load_diagnostic(f"{source_path.name}：{message}")
            return False
        if not strict and collect_diagnostics:
            diagnostics = [
                issue.message
                for issue in self.validator.validate(
                    candidate,
                    self.path.parent if self.path is not None else None,
                    validate_calls=False,
                )
                if issue.level == "error"
            ]
            for message in diagnostics:
                self._append_load_diagnostic(f"{source_path.name}：{message}")
        changed = candidate.to_dict() != self.program.to_dict()
        if changed:
            self.program = candidate
        self._disk.remember(source_path, source)
        return changed

    def reload_code_file(self, code_file_id: str, path: str | Path, *, strict: bool = True) -> bool:
        return self.load_code_file_source(code_file_id, path, strict=strict)

    def reload_all_code_files(self, project_root: str | Path, require_all: bool = False, *, strict: bool = True) -> None:
        before = self.snapshot()
        loaded: dict[Path, str] = {}
        previous_diagnostics = list(self.load_diagnostics)
        self.load_diagnostics.clear()
        try:
            order = {"code": 0, "globals": 1, "types": 2, "resources": 3}
            code_files = sorted(
                self.program.code_files,
                key=lambda item: (order.get(item.file_kind, 99), item.relative_path.casefold()),
            )
            # 所有源码文件在同一份候选项目上顺序合并；旧实现每个文件都
            # snapshot 一次，项目函数越多，打开时重复深拷贝越明显。
            candidate = before
            for code_file in code_files:
                source_path = self.source_path_for_code_file(code_file.id, project_root)
                if not source_path.exists():
                    if require_all:
                        raise FileNotFoundError(f"找不到代码文件源码：{source_path}")
                    continue
                try:
                    source = source_path.read_text(encoding="utf-8")
                    candidate = self.parse_code_file_source(
                        code_file.id,
                        source,
                        validate=False,
                        base_program=candidate,
                        resolve_types=False,
                    )
                    loaded[source_path] = source
                except (OSError, UnicodeError, ValueError, KeyError) as error:
                    if strict:
                        raise
                    message = "文件不是有效的 UTF-8 文本" if isinstance(error, UnicodeError) else str(error)
                    self._append_load_diagnostic(f"{source_path.name}：{message}")
            # 独立文件可能互相引用数据类型，全部合并后再统一解析一次，
            # 避免函数或全局变量先于数据类型文件载入时丢失自定义类型关系。
            self._resolve_program_types(candidate)
            errors = [
                issue for issue in self.validator.validate(
                    candidate,
                    Path(project_root),
                    validate_calls=False,
                )
                if issue.level == "error"
            ]
            if strict and errors:
                raise ValueError("\n".join(issue.message for issue in errors))
            if not strict:
                for issue in errors:
                    self._append_load_diagnostic(issue.message)
            self.program = candidate
            for path, text in loaded.items():
                self._disk.remember(path, text)
        except Exception:
            self.program = before
            self.load_diagnostics[:] = previous_diagnostics
            raise

    def save_code_file_source(self, code_file_id: str, path: str | Path) -> Path:
        target = source_path(path)
        source = self.read_code_file_source(code_file_id)
        with project_write_lock(self.path.parent if self.path else target.parent):
            self._disk.check(target, source)
            self.source_store.write(target, source)
            self._disk.remember(target, source)
        return target

    def publish_module_sources(self, root: Path, files: Iterable[tuple[str, str]]) -> None:
        """导入模块也必须检查已有声明文件的磁盘版本，整批成功后才更新基线。"""
        with project_write_lock(root):
            self._publish_module_sources(root, files)

    def _publish_module_sources(self, root: Path, files: Iterable[tuple[str, str]]) -> None:
        root = root.resolve()
        pending: dict[Path, str] = {}
        for relative, source in files:
            target = (root / relative).resolve()
            if root not in target.parents or target.suffix.lower() != SOURCE_SUFFIX:
                raise ValueError(f"模块源码路径无效：{relative}")
            if target in pending and pending[target] != source:
                raise ValueError(f"模块源码重复：{relative}")
            self._disk.check(target, source)
            pending[target] = source
        written: list[tuple[Path, str | None]] = []
        try:
            for target, source in pending.items():
                if self._disk.check(target, source):
                    continue
                previous = target.read_text(encoding="utf-8") if target.is_file() else None
                self._atomic_write(target, source)
                written.append((target, previous))
        except BaseException:
            for target, previous in reversed(written):
                if previous is None:
                    target.unlink(missing_ok=True)
                else:
                    self._atomic_write(target, previous)
            raise
        for target, source in pending.items():
            self._disk.remember(target, source)

    def get_code_file(self, code_file_id: str) -> CodeFile:
        code_file = self.program.find_code_file(code_file_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{code_file_id}")
        return code_file

    def create_source_on_disk(self, root: Path, relative_path: str, *, is_class: bool = False) -> str:
        """新文件提交和写盘共用目录锁，写入失败恢复原有撤销和重做记录。"""
        with project_write_lock(root):
            before = self.program
            dirty = self.dirty
            past, future = self.history.past.copy(), self.history.future.copy()
            try:
                file_id = self.create_code_file(relative_path=relative_path, is_class=is_class)
                target = self.source_path_for_code_file(file_id, root)
                if target.exists() or target.is_symlink():
                    raise ValueError(f"代码文件已存在，不能覆盖：{target}")
                source = self.read_code_file_source(file_id)
                self.source_store.write(target, source)
                self._disk.remember(target, source)
                return file_id
            except BaseException:
                self.program = before
                self.dirty = dirty
                self.history.past[:] = past
                self.history.future[:] = future
                raise

    def code_file_for_node(self, node_id: str) -> CodeFile | None:
        code_file = self.program.find_code_file(node_id)
        if code_file is not None:
            return code_file
        return self.program.code_file_for_subroutine(node_id) or next(
            (item for item in self.program.code_files if node_id in item.assembly_ids),
            None,
        )

    def code_file_for_kind(self, file_kind: str) -> CodeFile | None:
        """返回指定类型的独立声明源码文件。"""
        return next((item for item in self.program.code_files if item.file_kind == file_kind), None)

    def create_code_file(
        self,
        name: str | None = None,
        relative_path: str | None = None,
        assembly_id: str | None = None,
        *,
        is_class: bool = False,
    ) -> str:
        """创建函数源码文件，可选择复用已有的声明程序集。"""
        names = {item.name.casefold() for item in self.program.code_files}
        requested_path = self._normalized_code_file_path(relative_path) if relative_path is not None else None
        if requested_path is not None:
            self._ensure_unique_code_file_path(self.program, requested_path)

        base_name = self._normalize_code_file_name(name or (requested_path.stem if requested_path else ("类" if is_class else "代码文件")))
        candidate_name = base_name
        number = 1 if name is None and requested_path is None else 2
        while candidate_name.casefold() in names:
            if name is not None or requested_path is not None:
                raise ValueError(f"代码文件名称重复：{candidate_name}")
            candidate_name = f"{base_name}{number}"
            number += 1
        normalized_path = requested_path or PurePosixPath(f"{candidate_name}{SOURCE_SUFFIX}")
        if normalized_path.stem != candidate_name:
            normalized_path = normalized_path.with_name(f"{candidate_name}{SOURCE_SUFFIX}")
        self._ensure_unique_code_file_path(self.program, normalized_path)

        if assembly_id is not None:
            assembly = next((item for item in self.program.assemblies if item.id == assembly_id), None)
            if assembly is None:
                raise KeyError(f"找不到程序集：{assembly_id}")
        else:
            assembly = Assembly(name=candidate_name if is_class else self._next_assembly_name(), is_class=is_class)
            if is_class:
                assembly.subroutines = [
                    Subroutine(name="_初始化", return_type=DataType(""), remark="当基于本类的对象被创建后，此方法会被自动调用"),
                    Subroutine(name="_销毁", return_type=DataType(""), remark="当基于本类的对象被销毁前，此方法会被自动调用"),
                ]
        code_file = CodeFile(
            name=candidate_name,
            relative_path=normalized_path.as_posix(),
            assembly_ids=[assembly.id],
        )

        def operation(program: Program) -> None:
            if assembly_id is None:
                program.assemblies.append(assembly)
            program.code_files.append(code_file)

        self.commit_validated("新建类" if is_class else "新建代码文件", operation)
        return code_file.id

    def create_source_folder(self, relative_path: str) -> str:
        normalized = self._normalize_source_folder(relative_path)
        folders = self.program.metadata.get(KEY_SOURCE_FOLDERS, [])
        if not isinstance(folders, list):
            raise ValueError("源码目录索引格式无效")  # noqa: TRY004
        if normalized in folders:
            return normalized

        def operation(program: Program) -> None:
            values = program.metadata.setdefault("source_folders", [])
            if normalized not in values:
                values.append(normalized)
                values.sort(key=lambda item: (item.casefold().count("/"), item.casefold()))

        self.commit_validated("新建源码文件夹", operation)
        return normalized

    def rename_source_folder(self, relative_path: str, name: str) -> str:
        """重命名源码文件夹，并同步其子目录和代码文件相对路径。"""
        source = self._normalize_source_folder(relative_path)
        leaf = str(name).strip()
        if not leaf or "/" in leaf or "\\" in leaf:
            raise ValueError("文件夹名称不能为空或包含目录分隔符")
        parent = PurePosixPath(source).parent
        target = self._normalize_source_folder(
            leaf if parent == PurePosixPath(".") else f"{parent.as_posix()}/{leaf}"
        )
        if self._path_key(source) == self._path_key(target):
            return source
        prefix = source + "/"

        def replace_prefix(value: str) -> str:
            normalized = value.replace("\\", "/")
            if self._path_key(normalized) == self._path_key(source):
                return target
            if normalized.casefold().startswith(prefix.casefold()):
                return target + "/" + normalized[len(prefix):]
            return normalized

        def operation(program: Program) -> None:
            folders = program.metadata.get(KEY_SOURCE_FOLDERS, [])
            if not isinstance(folders, list) or not any(
                self._path_key(item) == self._path_key(source)
                for item in folders
                if isinstance(item, str)
            ):
                raise KeyError(f"找不到源码文件夹：{source}")
            updated_folders = [replace_prefix(str(item)) for item in folders]
            folder_keys = [self._path_key(item) for item in updated_folders]
            if len(folder_keys) != len(set(folder_keys)):
                raise ValueError(f"目标源码文件夹已存在：{target}")
            updated_paths = [replace_prefix(item.relative_path) for item in program.code_files]
            path_keys = [self._path_key(item) for item in updated_paths]
            if len(path_keys) != len(set(path_keys)):
                raise ValueError(f"目标文件夹中存在同名代码文件：{target}")
            program.metadata[KEY_SOURCE_FOLDERS] = sorted(
                updated_folders,
                key=lambda item: (item.casefold().count("/"), item.casefold()),
            )
            for code_file, updated_path in zip(program.code_files, updated_paths, strict=True):
                code_file.relative_path = updated_path

        self.commit_validated("重命名源码文件夹", operation)
        return target

    def _has_unresolved_source_identity(self) -> bool:
        """检查清单内部占位值，防止源码载入失败后被写回用户文件。"""
        def is_placeholder(value: object) -> bool:
            return decode_index_value(str(value)) is not None

        for assembly in self.program.assemblies:
            if is_placeholder(assembly.name):
                return True
            for variable in (*assembly.global_variables, *assembly.assembly_variables):
                if is_placeholder(variable.name):
                    return True
            for definition in assembly.type_definitions:
                if is_placeholder(definition.name):
                    return True
                if any(is_placeholder(member.name) for member in definition.members):
                    return True
            for routine in assembly.subroutines:
                if is_placeholder(routine.name):
                    return True
                if any(is_placeholder(item.name) for item in routine.parameters):
                    return True
                if any(is_placeholder(item.name) for item in routine.variables):
                    return True
                if any(is_placeholder(statement.text) for statement in routine.statements):
                    return True
        return any(
            is_placeholder(resource.name)
            for resource in self.program.resources
        )

    def remove_empty_source_folder(self, relative_path: str) -> bool:
        """从项目索引移除空源码文件夹，不删除磁盘目录。"""
        source = self._normalize_source_folder(relative_path)
        prefix = source.casefold() + "/"

        def operation(program: Program) -> None:
            folders = program.metadata.get(KEY_SOURCE_FOLDERS, [])
            if not isinstance(folders, list):
                raise ValueError("源码目录索引格式无效")  # noqa: TRY004
            if any(
                isinstance(item, str)
                and item.casefold().startswith(prefix)
                for item in folders
            ) or any(
                item.relative_path.replace("\\", "/").casefold().startswith(prefix)
                for item in program.code_files
            ):
                raise ValueError("只能移除不包含子目录和代码文件的空文件夹")
            remaining = [
                item
                for item in folders
                if not isinstance(item, str)
                or self._path_key(item) != self._path_key(source)
            ]
            if len(remaining) == len(folders):
                raise KeyError(f"找不到源码文件夹：{source}")
            program.metadata[KEY_SOURCE_FOLDERS] = remaining

        return self.commit_validated("移除空源码文件夹", operation)

    @staticmethod
    def _path_key(value: str | PurePosixPath) -> str:
        return str(value).replace("\\", "/").casefold()

    @classmethod
    def _normalize_relative_path(cls, value: str, label: str, *, allow_empty: bool = False) -> str:
        """按跨平台项目清单规则规范化相对路径，并提前拒绝 Windows 无法落盘的名称。"""
        normalized = str(value).replace("\\", "/").strip()
        if not normalized:
            if allow_empty:
                return ""
            raise ValueError(f"{label}必须是项目内的相对路径")
        if normalized.startswith("/"):
            raise ValueError(f"{label}必须是项目内的相对路径")
        parts = normalized.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError(f"{label}必须是项目内的相对路径")
        for part in parts:
            if any(character in cls._INVALID_PATH_CHARACTERS or ord(character) < 32 for character in part):
                raise ValueError(f"{label}包含非法字符：{part}")
            if part.endswith((" ", ".")):
                raise ValueError(f"{label}不能以空格或句点结尾：{part}")
            windows_device_name = part.rstrip(" .").split(".", 1)[0].upper()
            if windows_device_name in cls._WINDOWS_RESERVED_PATH_NAMES:
                raise ValueError(f"{label}包含 Windows 保留名称：{part}")
        path = PurePosixPath(*parts)
        if path.is_absolute():
            raise ValueError(f"{label}必须是项目内的相对路径")
        return path.as_posix()

    @classmethod
    def _normalize_source_folder(cls, value: str, *, allow_empty: bool = False) -> str:
        return cls._normalize_relative_path(value, "源码目录", allow_empty=allow_empty)

    @classmethod
    def _normalize_code_file_name(cls, value: str) -> str:
        new_name = str(value).strip()
        if new_name.casefold().endswith(SOURCE_SUFFIX.casefold()):
            new_name = new_name[:-len(SOURCE_SUFFIX)].rstrip()
        if not new_name or new_name in {".", ".."} or any(separator in new_name for separator in ("/", "\\")):
            raise ValueError("代码文件名不能为空或包含目录分隔符")
        if new_name.endswith((" ", ".")):
            raise ValueError("代码文件名不能以空格或句点结尾")
        cls._normalize_relative_path(f"{new_name}{SOURCE_SUFFIX}", "代码文件名")
        return new_name

    @classmethod
    def _normalized_code_file_path(cls, value: str) -> PurePosixPath:
        normalized = cls._normalize_relative_path(value, "代码文件路径")
        return PurePosixPath(normalized).with_suffix(SOURCE_SUFFIX)

    @classmethod
    def _ensure_unique_code_file_path(
        cls,
        program: Program,
        relative_path: str | PurePosixPath,
        *,
        excluding_id: str | None = None,
    ) -> None:
        candidate = cls._path_key(relative_path)
        conflict = next((
            item for item in program.code_files
            if item.id != excluding_id and cls._path_key(item.relative_path) == candidate
        ), None)
        if conflict is not None:
            raise ValueError(f"代码文件路径重复：{PurePosixPath(relative_path).as_posix()}")

    def rename_code_file(self, code_file_id: str, name: str) -> bool:
        new_name = self._normalize_code_file_name(name)

        def operation(program: Program) -> None:
            target = program.find_code_file(code_file_id)
            if target is None:
                raise KeyError(f"找不到代码文件：{code_file_id}")
            if target.file_kind != "code":
                raise ValueError("系统声明文件使用固定名称，不能重命名")
            if any(item.id != code_file_id and item.name.casefold() == new_name.casefold()
                   for item in program.code_files):
                raise ValueError(f"代码文件名称重复：{new_name}")
            current_path = self._normalized_code_file_path(target.relative_path)
            renamed_path = current_path.with_name(f"{new_name}{SOURCE_SUFFIX}")
            self._ensure_unique_code_file_path(program, renamed_path, excluding_id=code_file_id)
            target.name = new_name
            target.relative_path = renamed_path.as_posix()

        return self.commit_validated("重命名代码文件", operation)

    def move_code_file(self, code_file_id: str, target_folder: str) -> bool:
        """把代码文件移动到项目内目录；仅更新清单关系，不直接删除或移动磁盘旧文件。"""
        normalized_folder = self._normalize_source_folder(target_folder, allow_empty=True)

        def operation(program: Program) -> None:
            target = program.find_code_file(code_file_id)
            if target is None:
                raise KeyError(f"找不到代码文件：{code_file_id}")
            if target.file_kind != "code":
                raise ValueError("系统声明文件位于项目根目录，不能移动")
            current_path = self._normalized_code_file_path(target.relative_path)
            moved_path = (
                PurePosixPath(normalized_folder, current_path.name)
                if normalized_folder
                else PurePosixPath(current_path.name)
            )
            self._ensure_unique_code_file_path(program, moved_path, excluding_id=code_file_id)
            target.relative_path = moved_path.as_posix()

        return self.commit_validated("移动代码文件", operation)

    def remove_code_file(self, code_file_id: str) -> bool:
        def operation(program: Program) -> None:
            target = program.find_code_file(code_file_id)
            if target is None:
                raise KeyError(f"找不到代码文件：{code_file_id}")
            if target.file_kind != "code":
                raise ValueError("全局变量、数据类型和资源声明文件不能从项目移除")
            owned_assembly_ids = set(target.assembly_ids)
            other_references = {
                assembly_id
                for code_file in program.code_files
                if code_file.id != code_file_id and code_file.file_kind == "code"
                for assembly_id in code_file.assembly_ids
            }
            if owned_assembly_ids & other_references:
                raise ValueError("代码文件包含被其他代码文件引用的程序集，无法移除")
            program.code_files[:] = [item for item in program.code_files if item.id != code_file_id]
            program.assemblies[:] = [item for item in program.assemblies if item.id not in owned_assembly_ids]
            for form in program.forms:
                if form.assembly_id in owned_assembly_ids:
                    form.assembly_id = ""

        return self.commit_validated("移除代码文件", operation)

    def rename_assembly(self, assembly_id: str, name: str) -> bool:
        """重命名程序集或类模块，并同步同名源码文件名。"""
        new_name = self._normalize_code_file_name(name)

        def operation(program: Program) -> None:
            assembly = next((item for item in program.assemblies if item.id == assembly_id), None)
            if assembly is None:
                raise KeyError(f"找不到程序集：{assembly_id}")
            if any(item.id != assembly_id and item.name.casefold() == new_name.casefold()
                   for item in program.assemblies):
                raise ValueError(f"程序集名称重复：{new_name}")
            old_name = assembly.name
            assembly.name = new_name
            # 只有“独占一个源码文件且文件名随程序集名”时才联动文件，
            # 避免把用户手工命名的文件强行改成程序集名。
            for code_file in program.code_files:
                if code_file.file_kind != "code" or code_file.assembly_ids != [assembly_id]:
                    continue
                if code_file.name.casefold() != old_name.casefold():
                    continue
                current_path = self._normalized_code_file_path(code_file.relative_path)
                renamed_path = current_path.with_name(f"{new_name}{SOURCE_SUFFIX}")
                self._ensure_unique_code_file_path(program, renamed_path, excluding_id=code_file.id)
                code_file.name = new_name
                code_file.relative_path = renamed_path.as_posix()

        return self.commit_validated("重命名程序集", operation)

    def delete_assembly(self, assembly_id: str) -> bool:
        """删除程序集或类模块，并移除仅由它使用的源码文件。"""

        def operation(program: Program) -> None:
            assembly = next((item for item in program.assemblies if item.id == assembly_id), None)
            if assembly is None:
                raise KeyError(f"找不到程序集：{assembly_id}")
            if not program.forms and not assembly.is_class and sum(not item.is_class for item in program.assemblies) <= 1:
                raise ValueError("项目至少保留一个程序集")
            self._ensure_assembly_types_unused(program, assembly)
            program.assemblies[:] = [item for item in program.assemblies if item.id != assembly_id]
            for form in program.forms:
                if form.assembly_id == assembly_id:
                    form.assembly_id = ""
            remaining_files = []
            for code_file in program.code_files:
                if assembly_id not in code_file.assembly_ids:
                    remaining_files.append(code_file)
                    continue
                if code_file.file_kind != "code":
                    # 系统声明文件不归属单个程序集，理论上不会命中，保留以防误删。
                    remaining_files.append(code_file)
                    continue
                code_file.assembly_ids = [
                    item for item in code_file.assembly_ids if item != assembly_id
                ]
                if code_file.assembly_ids:
                    remaining_files.append(code_file)
            program.code_files[:] = remaining_files

        return self.commit_validated("删除程序集", operation)

    @staticmethod
    def _ensure_assembly_types_unused(program: Program, assembly: Assembly) -> None:
        """数据类型或类仍被声明引用时拒绝删除，避免留下悬空类型。

        易语言在删除正在使用的数据类型时会提示先解除引用；这里同样在
        删除前检查变量、成员、参数和返回值，避免生成阶段才暴露未知类型。
        """
        owned: set[str] = set()
        if assembly.is_class:
            owned.add(assembly.name.casefold())
        for definition in named_declarations(assembly.type_definitions):
            owned.add(definition.name.casefold())
            owned.add(f"{assembly.name}.{definition.name}".casefold())
        if not owned:
            return
        users: list[str] = []
        for other in program.assemblies:
            groups: list[tuple[str, Iterable]] = [
                ("全局变量", other.global_variables),
                ("类成员" if other.is_class else "程序集变量", other.assembly_variables),
                *(("类型成员", definition.members) for definition in other.type_definitions),
            ]
            for label, items in groups:
                for item in named_declarations(items):
                    if type_label(item.type).casefold() in owned:
                        users.append(f"{label}“{item.name}”")
            for routine in named_declarations(other.subroutines):
                if type_label(effective_return_type(routine.return_type)).casefold() in owned:
                    users.append(f"子程序“{routine.name}”的返回值")
                for parameter in named_declarations(routine.parameters):
                    if type_label(parameter.type).casefold() in owned:
                        users.append(f"参数“{parameter.name}”")
                for variable in named_declarations(routine.variables):
                    if type_label(variable.type).casefold() in owned:
                        users.append(f"局部变量“{variable.name}”")
        if users:
            preview = "、".join(users[:5])
            more = f" 等 {len(users)} 处" if len(users) > 5 else ""
            raise ValueError(f"该程序集的数据类型仍被使用：{preview}{more}，请先修改这些声明")

    _MODULE_REFERENCE_EDITABLE_FIELDS: ClassVar[set[str]] = {
        "name", "kind", "path", "include_dirs", "library_dirs", "libraries",
        "compile_definitions", "headers", "sources", "runtime_files", "module_id",
        "module_version", "module_api_version", "module_ide_version", "module_manifest_version",
        "module_abi", "module_capabilities", "module_systems", "module_toolchains",
        "module_configurations", "module_component_mode", "module_component_runtime",
        "module_component_entry", "remark",
    }

    def add_module_reference(
        self,
        name: str | None = None,
        kind: str = "project",
        path: str = "",
        *,
        values: dict[str, object] | None = None,
    ) -> str:
        """原子添加模块引用；界面可一次提交全部字段，失败时不留半成品。"""
        submitted = dict(values or {})
        unknown_fields = set(submitted) - self._MODULE_REFERENCE_EDITABLE_FIELDS
        if unknown_fields:
            raise ValueError(f"不支持的模块引用字段：{', '.join(sorted(unknown_fields))}")
        names = {item.name.casefold() for item in self.program.module_references}
        base = (name or "模块引用").strip() or "模块引用"
        candidate = base
        number = 2
        while candidate.casefold() in names:
            candidate = f"{base}{number}"
            number += 1
        reference = ModuleReference(name=candidate, kind=kind, path=path)
        for field_name, value in submitted.items():
            setattr(reference, field_name, value)

        def operation(program: Program) -> None:
            program.module_references.append(reference)

        self.commit_validated("添加模块引用", operation)
        return reference.id

    def add_module_references(
        self,
        references: Iterable[ModuleReference],
        *,
        enable_reference_ids: Iterable[str] = (),
    ) -> list[str]:
        """以单次历史事务加入支持库引用，并可恢复已有引用的启用状态。"""
        additions = [deepcopy(reference) for reference in references]
        requested_enable_ids = tuple(dict.fromkeys(
            str(item) for item in enable_reference_ids if str(item)
        ))
        if not additions and not requested_enable_ids:
            return []
        existing_references = {
            item.id: item
            for item in self.program.module_references
        }
        missing_enable_id = next(
            (item for item in requested_enable_ids if item not in existing_references),
            None,
        )
        if missing_enable_id is not None:
            raise KeyError(f"找不到模块引用：{missing_enable_id}")
        existing_module_ids = {
            item.module_id.casefold()
            for item in self.program.module_references
            if item.module_id.strip()
        }
        incoming_ids: set[str] = set()
        for reference in additions:
            module_id = reference.module_id.strip().casefold()
            if module_id and (module_id in existing_module_ids or module_id in incoming_ids):
                raise ValueError(f"支持库已经加入项目：{reference.module_id}")
            if module_id:
                incoming_ids.add(module_id)

        used_names = {item.name.casefold() for item in self.program.module_references}
        for reference in additions:
            base = reference.name.strip() or reference.module_id or "支持库"
            candidate = base
            number = 2
            while candidate.casefold() in used_names:
                candidate = f"{base}{number}"
                number += 1
            reference.name = candidate
            used_names.add(candidate.casefold())

        enabled_ids = set(requested_enable_ids)
        program = self.program
        updated = replace(program, module_references=[
            *(replace(item, enabled=True) if item.id in enabled_ids else item for item in program.module_references),
            *additions,
        ])
        errors = [issue.message for issue in self.validator.validate_module_references(updated) if issue.level == "error"]
        if errors:
            raise ValueError("\n".join(errors))
        if updated.module_references == program.module_references:
            return []
        description = "添加支持库引用" if additions else "启用支持库引用"
        before = program.to_dict()
        self.history.record_data(before, {**before, "module_references": [
            item.to_dict() for item in updated.module_references
        ]}, description)
        self.program = updated
        if updated.module_references != self._clean_program.module_references:
            self.dirty = True
        else:
            self._refresh_dirty_state()
        return [reference.id for reference in additions]

    def update_module_reference(self, reference_id: str, values: dict[str, object]) -> bool:
        unknown_fields = set(values) - self._MODULE_REFERENCE_EDITABLE_FIELDS
        if unknown_fields:
            raise ValueError(f"不支持的模块引用字段：{', '.join(sorted(unknown_fields))}")

        def operation(program: Program) -> None:
            reference = next((item for item in program.module_references if item.id == reference_id), None)
            if reference is None:
                raise KeyError(f"找不到模块引用：{reference_id}")
            for field_name, value in values.items():
                setattr(reference, field_name, value)

        return self.commit_validated("配置模块引用", operation)

    def set_module_reference_enabled(self, reference_id: str, enabled: bool) -> bool:
        if not isinstance(enabled, bool):
            raise ValueError("模块启用状态必须是布尔值")  # noqa: TRY004

        def operation(program: Program) -> None:
            reference = next((item for item in program.module_references if item.id == reference_id), None)
            if reference is None:
                raise KeyError(f"找不到模块引用：{reference_id}")
            reference.enabled = bool(enabled)

        return self.commit_validated("切换模块引用", operation)

    def remove_module_reference(self, reference_id: str) -> bool:
        def operation(program: Program) -> None:
            if not any(item.id == reference_id for item in program.module_references):
                raise KeyError(f"找不到模块引用：{reference_id}")
            program.module_references[:] = [item for item in program.module_references if item.id != reference_id]

        return self.commit_validated("删除模块引用", operation)

    def add_cpp_embed(self, code_file_id: str, name: str | None = None, content: str = "") -> str:
        code_file = self.get_code_file(code_file_id)
        names = {item.name for item in code_file.cpp_embeds}
        base = (name or "NativeCode").strip() or "NativeCode"
        candidate = base
        number = 2
        while candidate in names:
            candidate = f"{base}{number}"
            number += 1
        embed = CppEmbed(name=candidate, content=content or "// 在这里编写 C++ 代码\n")

        def operation(program: Program) -> None:
            target = program.find_code_file(code_file_id)
            if target is None:
                raise KeyError(f"找不到代码文件：{code_file_id}")
            target.cpp_embeds.append(embed)

        self.commit_validated("添加 C++ 嵌入", operation)
        return embed.id

    def remove_cpp_embed(self, code_file_id: str, embed_id: str) -> bool:
        def operation(program: Program) -> None:
            target = program.find_code_file(code_file_id)
            if target is None:
                raise KeyError(f"找不到代码文件：{code_file_id}")
            if not any(item.id == embed_id for item in target.cpp_embeds):
                raise KeyError(f"找不到 C++ 嵌入：{embed_id}")
            target.cpp_embeds[:] = [item for item in target.cpp_embeds if item.id != embed_id]

        return self.commit_validated("删除 C++ 嵌入", operation)

    def _next_assembly_name(self) -> str:
        names = {assembly.name for assembly in self.program.assemblies}
        number = 1
        while f"Assembly{number}" in names:
            number += 1
        return f"Assembly{number}"

    def _save_code_file_sidecars(self, project_path: Path, program: Program, *, existing_root: Path,
                                 baseline: ProjectBaseline) -> None:
        root = project_path.parent.resolve()
        self._source_file_cache.prune(program)
        assemblies_by_file = self._source_file_cache.index_assemblies_by_file(program)
        for code_file in program.code_files:
            relative = Path(code_file.relative_path)
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError(f"代码文件路径必须位于项目目录内：{code_file.relative_path}")
            source = self._source_file_cache.serialize(
                self.serializer, program, code_file, assemblies_by_file.get(code_file.id, ()),
            )
            target = (root / relative).resolve()
            if root not in target.parents:
                raise ValueError(f"代码文件路径超出项目目录：{code_file.relative_path}")
            existing = existing_root / relative
            if existing_root not in existing.resolve(strict=False).parents:
                raise ValueError(f"代码文件路径超出项目目录：{code_file.relative_path}")
            baseline.remember(existing, source)
            if not self._disk.check(existing, source):
                self._atomic_write(target, source)

    @staticmethod
    def _remove_tree(path: Path) -> None:
        for child in sorted(path.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if child.is_file() or child.is_symlink():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        path.rmdir()

    @staticmethod
    def _atomic_write(target: Path, content: str) -> None:
        """复用存储层原子写入，避免临时文件清理错误遮蔽写入异常。"""
        atomic_write_text(target, content)

    def validate(
        self,
        project_root: str | Path | None = None,
        *,
        validate_calls: bool = True,
        validate_return_values: bool = True,
        excluded_call_assembly_ids: set[str] | frozenset[str] | None = None,
    ) -> list[ValidationIssue]:
        root = project_root
        if root is None and self.path is not None:
            root = self.path.parent
        return self.validator.validate(
            self.program,
            root,
            validate_calls=validate_calls,
            validate_return_values=validate_return_values,
            excluded_call_assembly_ids=excluded_call_assembly_ids,
        )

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
        old.ensure_code_files()
        new.ensure_code_files()
        new.id = old.id
        if not new.module_references:
            new.module_references = deepcopy(old.module_references)
        if not new.forms:
            new.forms = deepcopy(old.forms)
        if not new.resources:
            new.resources = deepcopy(old.resources)
        assembly_pairs = list(ProjectDocument._match_nodes(
            old.assemblies, new.assemblies, lambda item: name_match_key(item.name)
        ))
        assembly_id_map: dict[str, str] = {}
        for old_assembly, new_assembly in assembly_pairs:
            new_assembly.id = old_assembly.id
            assembly_id_map[old_assembly.id] = new_assembly.id
            for old_variables, new_variables in (
                (old_assembly.global_variables, new_assembly.global_variables),
                (old_assembly.assembly_variables, new_assembly.assembly_variables),
            ):
                for old_variable, new_variable in ProjectDocument._match_nodes(
                    old_variables, new_variables, lambda item: name_match_key(item.name)
                ):
                    new_variable.id = old_variable.id
            for old_type, new_type in ProjectDocument._match_nodes(
                old_assembly.type_definitions, new_assembly.type_definitions, lambda item: name_match_key(item.name)
            ):
                new_type.id = old_type.id
                for old_member, new_member in ProjectDocument._match_nodes(
                    old_type.members, new_type.members, lambda item: name_match_key(item.name)
                ):
                    new_member.id = old_member.id
            for old_subroutine, new_subroutine in ProjectDocument._match_nodes(
                old_assembly.subroutines, new_assembly.subroutines, lambda item: name_match_key(item.name)
            ):
                ProjectDocument._preserve_subroutine_ids(old_subroutine, new_subroutine)

        unmatched_files = list(new.code_files)
        new_assembly_ids = {assembly.id for assembly in new.assemblies}
        for file_index, old_file in enumerate(old.code_files):
            expected_assemblies = {
                assembly_id_map[assembly_id]
                for assembly_id in old_file.assembly_ids
                if assembly_id in assembly_id_map
            }
            new_file = next(
                (candidate for candidate in unmatched_files if expected_assemblies.intersection(candidate.assembly_ids)),
                None,
            )
            if new_file is None and file_index < len(unmatched_files):
                new_file = unmatched_files[file_index]
            if new_file is None:
                continue
            unmatched_files.remove(new_file)
            new_file.id = old_file.id
            new_file.name = old_file.name
            new_file.relative_path = old_file.relative_path
            if expected_assemblies:
                new_file.assembly_ids = [assembly_id for assembly_id in expected_assemblies if assembly_id in new_assembly_ids]
            ProjectDocument._preserve_cpp_embed_ids(old_file.cpp_embeds, new_file.cpp_embeds)
        new.normalize_code_files()

    @staticmethod
    def _preserve_subroutine_ids(old: Subroutine, new: Subroutine) -> None:
        new.id = old.id
        if new.return_type.name == old.return_type.name:
            new.return_type = old.return_type
        for old_parameter, new_parameter in ProjectDocument._match_nodes(
            old.parameters, new.parameters, lambda item: name_match_key(item.name)
        ):
            new_parameter.id = old_parameter.id
            if new_parameter.type.name == old_parameter.type.name:
                new_parameter.type = old_parameter.type
        for old_variable, new_variable in ProjectDocument._match_nodes(
            old.variables, new.variables, lambda item: name_match_key(item.name)
        ):
            new_variable.id = old_variable.id
            if new_variable.type.name == old_variable.type.name:
                new_variable.type = old_variable.type
        ProjectDocument._preserve_statement_ids(old.statements, new.statements)

    @staticmethod
    def _match_nodes(old_items: list, new_items: list, key: Callable) -> Iterable[tuple]:
        return [
            (old_items[old_index], new_items[new_index])
            for old_index, new_index in ProjectDocument._match_indices(old_items, new_items, key)
        ]

    @staticmethod
    def _match_indices(old_items: list, new_items: list, key: Callable) -> list[tuple[int, int]]:
        # 配对算法已抽到 state.node_matching，便于独立测试与复用；此处保留
        # 静态方法签名，兼容既有调用方与子类覆盖习惯。
        return match_indices(old_items, new_items, key)

    @staticmethod
    def _preserve_statement_ids(old_items: list[Statement], new_items: list[Statement]) -> None:
        for old_index, new_index in ProjectDocument._match_indices(
            old_items,
            new_items,
            ProjectDocument._statement_match_key,
        ):
            previous, current = old_items[old_index], new_items[new_index]
            current.id = previous.id
            # 语句类型、位置和内嵌源码元数据均由当前 .su 重新解析；项目
            # 清单只负责恢复稳定 ID，不能覆盖单文件源码内容。

    @staticmethod
    def _statement_match_key(statement: Statement) -> str:
        """按规范化源码匹配语句，避免括号样式变化导致 ID 丢失。"""
        return serialized_statement_key(statement.text)
