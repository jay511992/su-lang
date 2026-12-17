"""把文档能力适配为隔离的源码工作区，供 Agent 和后续系统插件共用。"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path, PurePosixPath
from threading import Event

from ide_api import (
    BuildCheckResult,
    ChangeHunk,
    ChangeReview,
    ChangeSet,
    Diagnostic,
    MergeConflict,
    ProjectInstruction,
    SourceChange,
    SourceFile,
)
from model.ast import Program
from services.source_merge import apply_hunk_selection, source_hunks, three_way_merge
from state.document import ProjectDocument

MAX_SOURCE_CHARS = 256_000
MAX_CHANGE_CHARS = 1_000_000
MAX_PROJECT_INSTRUCTION_BYTES = 32_768
PROJECT_INSTRUCTION_FILE = "AGENTS.md"
_DECLARATION_NAME = re.compile(
    r"^\s*\.(?:子程序|类模块|数据类型|全局变量|程序集变量)\s+([^,\s]+)",
)


def revision_of(document: ProjectDocument) -> str:
    data = document.program.to_dict()
    # 标签和导航状态不属于源码冲突；其他模型变化采用保守的项目级检测。
    data.get("metadata", {}).pop("workspace_session", None)
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def source_path(value: str) -> str:
    path = value.replace("\\", "/")
    if not path or path.startswith("/") or any(
        part in {"", ".", ".."} or ":" in part for part in path.split("/")
    ):
        raise ValueError("请使用项目内的相对易代码路径")
    if PurePosixPath(path).suffix.casefold() not in {".su", ".e"}:
        raise ValueError("插件只能编辑 .su 或 .e 易代码文件")
    return path


def load_project_instructions(project_file: Path | None) -> tuple[ProjectInstruction, ...]:
    """只读取项目根目录约定文件，不跟随指向项目外部的链接。"""
    if project_file is None:
        return ()
    try:
        root = project_file.parent.resolve(strict=True)
        candidate = root / PROJECT_INSTRUCTION_FILE
        if not candidate.is_file():
            return ()
        resolved = candidate.resolve(strict=True)
        if resolved.parent != root:
            return ()
        with resolved.open("rb") as stream:
            raw = stream.read(MAX_PROJECT_INSTRUCTION_BYTES + 1)
    except OSError:
        return ()
    if len(raw) > MAX_PROJECT_INSTRUCTION_BYTES:
        return ()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ()
    content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    return (ProjectInstruction(PROJECT_INSTRUCTION_FILE, content),) if content else ()


class SourceWorkspaceService:
    """只在创建时复制模型；网络和工具循环使用这份私有副本。"""

    def __init__(self, document: ProjectDocument, active_file_id: str = "", language: str = "",
                 project_instructions: tuple[ProjectInstruction, ...] = (),
                 build_checker: Callable[[Program, Event], BuildCheckResult] | None = None):
        self.project_id = document.program.id
        self.active_file_id = active_file_id
        self.revision = revision_of(document)
        self._document = ProjectDocument(document.snapshot())
        self._document.path = document.path
        self._files = {
            item.relative_path: SourceFile(item.id, item.relative_path, item.file_kind)
            for item in self._document.program.code_files
        }
        self._paths_by_key: dict[str, str] = {}
        for path in self._files:
            self._paths_by_key.setdefault(path.casefold(), path)
        # 按工具实际访问序列化源码，避免打开会话时展开全部代码文件。
        self._original: dict[str, str] = {}
        self._staged: dict[str, str] = {}
        self._created: dict[str, str] = {}
        self._language = language
        self._project_instructions = project_instructions
        self._build_checker = build_checker

    def project_instructions(self) -> tuple[ProjectInstruction, ...]:
        return self._project_instructions

    def supports_build_check(self) -> bool:
        return self._build_checker is not None

    def check_build(self, cancellation: Event) -> BuildCheckResult:
        if self._build_checker is None:
            raise ValueError("当前项目不支持构建检查，请先保存项目")
        return self._build_checker(self._candidate(), cancellation)

    def list_files(self) -> tuple[SourceFile, ...]:
        return (*self._files.values(), *(SourceFile("", path, "code") for path in self._created))

    def _existing_path(self, value: str) -> str:
        path = source_path(value)
        return self._paths_by_key.get(path.casefold(), path)

    def read_source(self, path: str) -> str:
        return self._read_source(self._existing_path(path))

    def _read_source(self, path: str) -> str:
        if path in self._created:
            return self._created[path]
        if path not in self._files:
            raise ValueError(f"找不到项目源码：{path}")
        if path not in self._original:
            self._original[path] = self._document.read_code_file_source(self._files[path].id)
        return self._staged.get(path, self._original[path])

    def search(self, text: str) -> list[dict]:
        if not text or len(text) > 200:
            raise ValueError("检索文本长度须为 1～200 字符")
        query = text.casefold()
        matches = []
        for item in self.list_files():
            path = self._paths_by_key[item.path.casefold()]
            for line, content in enumerate(self._read_source(path).splitlines(), 1):
                if query in content.casefold():
                    matches.append({"path": item.path, "line": line, "text": content[:500]})
                    if len(matches) >= 80:
                        return matches
        return matches

    def _check_source(self, path: str, source: str) -> str:
        source = source.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
        if len(source) > MAX_SOURCE_CHARS:
            raise ValueError("单个源码文件超过 256000 字符限制")
        if not source.startswith(".版本 2\n"):
            raise ValueError("请提交以 .版本 2 开始的完整易代码，不要包含 Markdown 围栏")
        all_sources = {**self._staged, **self._created, path: source}
        if sum(map(len, all_sources.values())) > MAX_CHANGE_CHARS or len(all_sources) > 30:
            raise ValueError("单次变更最多 30 个文件、1000000 字符")
        return source

    def stage_source(self, path: str, source: str) -> None:
        path = self._existing_path(path)
        self._read_source(path)
        target = self._created if path in self._created else self._staged
        target[path] = self._check_source(path, source)

    def create_source(self, path: str, source: str) -> None:
        path = source_path(path)
        if PurePosixPath(path).suffix != ".su":
            raise ValueError("新建源码使用 .su 扩展名")
        key = path.casefold()
        if key in self._paths_by_key:
            raise ValueError(f"源码已存在：{path}")
        # 使用文档的路径规则检查保留名和非法字符；暂存期间不创建磁盘文件。
        ProjectDocument._normalized_code_file_path(path)
        if self._document.path is not None:
            root = self._document.path.parent.resolve()
            target = (root / path).resolve()
            if root not in target.parents or target.exists():
                raise ValueError("新建路径已被磁盘文件占用或位于项目目录之外")
        self._created[path] = self._check_source(path, source)
        self._paths_by_key[key] = path

    def _candidate(self):
        return self._document.parse_code_file_sources(
            {self._files[path].id: text for path, text in self._staged.items()}, self._created,
        )

    def diagnostics(self) -> tuple[Diagnostic, ...]:
        try:
            candidate = self._candidate()
            root = self._document.path.parent if self._document.path else None
            return tuple(Diagnostic(i.level, i.message, i.code, i.node_id)
                         for i in self._document.validator.validate(candidate, root))
        except (ValueError, KeyError, TypeError) as error:
            return (Diagnostic("error", str(error), "source_parse"),)

    def describe_language(self, query: str = "") -> str:
        lines = self._language.splitlines()
        if query:
            folded_query = query.casefold()
            lines = [line for line in lines if folded_query in line.casefold()]
        return "\n".join(lines[:100])[:20_000]

    def changes(self) -> ChangeSet:
        changes = [SourceChange(path, self._files[path].id, self._original[path], text)
                   for path, text in self._staged.items() if text != self._original[path]]
        changes.extend(SourceChange(path, "", "", text) for path, text in self._created.items())
        return ChangeSet(self.project_id, self.revision, tuple(changes), self.diagnostics())


def _prepare_source_changes(
    document: ProjectDocument,
    proposal: ChangeSet,
    selected_hunks: tuple[str, ...] | None,
) -> tuple[Program | None, ChangeReview]:
    """在当前项目副本上合并并校验选择，不接触活动文档和历史。"""
    if document.program.id != proposal.project_id:
        raise ValueError("项目已发生变化或已切换，不能应用其他项目的 Agent 变更")
    current_revision = revision_of(document)
    all_hunks = tuple(
        hunk
        for change in proposal.changes
        for hunk in source_hunks(change.path, change.before, change.after)
    )
    all_ids = {item.id for item in all_hunks}
    selected = all_ids if selected_hunks is None else set(selected_hunks)
    if selected - all_ids:
        raise ValueError("变更块标识已失效，请重新生成 Agent 方案")

    workspace = SourceWorkspaceService(document)
    conflicts: list[MergeConflict] = []
    changed_files: list[str] = []
    seen: set[str] = set()
    current_files = {item.path.casefold(): item for item in workspace.list_files()}
    for change in proposal.changes:
        path = source_path(change.path)
        folded = path.casefold()
        if folded in seen:
            raise ValueError(f"重复变更：{path}")
        seen.add(folded)
        file_hunks = source_hunks(path, change.before, change.after)
        file_ids = {item.id for item in file_hunks}
        chosen = selected & file_ids
        if not chosen:
            continue
        selected_source, _hunks = apply_hunk_selection(path, change.before, change.after, chosen)
        if change.file_id:
            try:
                item = document.get_code_file(change.file_id)
                current = workspace.read_source(item.relative_path)
            except (KeyError, ValueError):
                conflicts.append(MergeConflict(
                    path, change.before, "", selected_source, "人工已删除或移动 Agent 修改的源码文件",
                ))
                continue
            if item.relative_path != path:
                conflicts.append(MergeConflict(
                    path, change.before, current, selected_source, "人工已重命名 Agent 修改的源码文件",
                ))
                continue
            if current_revision == proposal.revision and current != change.before:
                raise ValueError(f"源码版本不一致（基线与项目摘要不匹配）：{path}")
            merged, file_conflicts = three_way_merge(change.before, current, selected_source, path)
            conflicts.extend(file_conflicts)
            if not file_conflicts and merged != current:
                workspace.stage_source(path, merged)
                changed_files.append(path)
        else:
            if change.before:
                raise ValueError("新文件不能含有旧源码")
            occupied = current_files.get(folded)
            if occupied is not None:
                current = workspace.read_source(occupied.path)
                conflicts.append(MergeConflict(
                    path, "", current, selected_source, "人工已创建同路径源码文件",
                ))
                continue
            workspace.create_source(path, selected_source)
            changed_files.append(path)

    diagnostics: tuple[Diagnostic, ...] = ()
    candidate: Program | None = None
    if not conflicts:
        try:
            candidate = workspace._candidate()
            root = document.path.parent if document.path else None
            diagnostics = tuple(
                Diagnostic(item.level, item.message, item.code, item.node_id)
                for item in document.validator.validate(candidate, root)
            )
            diagnostics += _selection_dependency_diagnostics(proposal, all_hunks, selected)
        except (ValueError, KeyError, TypeError) as error:
            diagnostics = (Diagnostic("error", str(error), "source_parse"),)
    review = ChangeReview(
        all_hunks,
        tuple(conflicts),
        diagnostics,
        tuple(item.id for item in all_hunks if item.id in selected),
        tuple(changed_files),
    )
    return candidate, review


def _selection_dependency_diagnostics(
    proposal: ChangeSet,
    all_hunks: tuple[ChangeHunk, ...],
    selected: set[str],
) -> tuple[Diagnostic, ...]:
    """识别引用了未选中新增声明的变更，补足语法校验无法判断的组合依赖。"""
    if not all_hunks or len(selected) == len(all_hunks):
        return ()
    hunk_by_path = {
        change.path: source_hunks(change.path, change.before, change.after)
        for change in proposal.changes
    }
    selected_additions: list[str] = []
    missing: dict[str, str] = {}
    for change in proposal.changes:
        before_lines = change.before.splitlines()
        after_lines = change.after.splitlines()
        before_names = {
            match.group(1).casefold()
            for line in before_lines
            if (match := _DECLARATION_NAME.match(line)) is not None
        }
        hunks = hunk_by_path[change.path]
        for line_number, line in enumerate(after_lines, 1):
            match = _DECLARATION_NAME.match(line)
            if match is None or match.group(1).casefold() in before_names:
                continue
            owner = next((item for item in hunks if (
                item.after_count > 0
                and item.after_start <= line_number < item.after_start + item.after_count
            )), None)
            if owner is not None and owner.id not in selected:
                missing[match.group(1).casefold()] = match.group(1)
        matcher = SequenceMatcher(None, before_lines, after_lines, autojunk=False)
        for tag, _start, _end, new_start, new_end in matcher.get_opcodes():
            if tag == "equal":
                continue
            owner = next((item for item in hunks if (
                item.after_start - 1 <= new_start
                and new_end <= item.after_start - 1 + item.after_count
            )), None)
            if owner is not None and owner.id in selected:
                selected_additions.extend(after_lines[new_start:new_end])
    added_text = "\n".join(selected_additions)
    dependencies = [name for folded, name in missing.items()
                    if re.search(rf"(?<![\w\u4e00-\u9fff]){re.escape(name)}(?![\w\u4e00-\u9fff])", added_text,
                                 re.IGNORECASE)]
    if not dependencies:
        return ()
    return (Diagnostic(
        "error",
        "所选变更引用了未选中的新增声明：" + "、".join(sorted(dependencies)),
        "partial_selection_dependency",
    ),)


def review_source_changes(
    document: ProjectDocument,
    proposal: ChangeSet,
    selected_hunks: tuple[str, ...] | None = None,
) -> ChangeReview:
    """三方合并所选变更块并返回完整项目诊断，供审阅界面即时预检。"""
    return _prepare_source_changes(document, proposal, selected_hunks)[1]


def apply_source_changes(
    document: ProjectDocument,
    proposal: ChangeSet,
    selected_hunks: tuple[str, ...] | None = None,
) -> bool:
    """重新合并、验证并一次提交；失败时项目和撤销栈保持不变。"""
    candidate, review = _prepare_source_changes(document, proposal, selected_hunks)
    if review.conflicts:
        details = "\n".join(f"{item.path}：{item.message}" for item in review.conflicts[:30])
        raise ValueError("项目已发生变化，发现需要人工处理的三方合并冲突：\n" + details)
    errors = [item.message for item in review.diagnostics if item.level == "error"]
    if errors:
        raise ValueError("所选变更无法构成有效项目：\n" + "\n".join(errors[:30]))
    if candidate is None or not review.changed_files:
        return False
    return document.replace_program(candidate, "应用 Agent 易代码变更")
