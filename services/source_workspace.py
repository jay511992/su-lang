"""把文档能力适配为隔离的源码工作区，供 Agent 和后续系统插件共用。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from threading import Event

from ide_api import BuildCheckResult, ChangeSet, Diagnostic, ProjectInstruction, SourceChange, SourceFile
from model.ast import Program
from state.document import ProjectDocument

MAX_SOURCE_CHARS = 256_000
MAX_CHANGE_CHARS = 1_000_000
MAX_PROJECT_INSTRUCTION_BYTES = 32_768
PROJECT_INSTRUCTION_FILE = "AGENTS.md"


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
        return next((item for item in (*self._files, *self._created) if item.casefold() == path.casefold()), path)

    def read_source(self, path: str) -> str:
        path = self._existing_path(path)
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
        matches = []
        for item in self.list_files():
            for line, content in enumerate(self.read_source(item.path).splitlines(), 1):
                if text.casefold() in content.casefold():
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
        self.read_source(path)
        target = self._created if path in self._created else self._staged
        target[path] = self._check_source(path, source)

    def create_source(self, path: str, source: str) -> None:
        path = source_path(path)
        if PurePosixPath(path).suffix != ".su":
            raise ValueError("新建源码使用 .su 扩展名")
        if any(item.path.casefold() == path.casefold() for item in self.list_files()):
            raise ValueError(f"源码已存在：{path}")
        # 使用文档的路径规则检查保留名和非法字符；暂存期间不创建磁盘文件。
        ProjectDocument._normalized_code_file_path(path)
        if self._document.path is not None:
            root = self._document.path.parent.resolve()
            target = (root / path).resolve()
            if root not in target.parents or target.exists():
                raise ValueError("新建路径已被磁盘文件占用或位于项目目录之外")
        self._created[path] = self._check_source(path, source)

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
            lines = [line for line in lines if query.casefold() in line.casefold()]
        return "\n".join(lines[:100])[:20_000]

    def changes(self) -> ChangeSet:
        changes = [SourceChange(path, self._files[path].id, self._original[path], text)
                   for path, text in self._staged.items() if text != self._original[path]]
        changes.extend(SourceChange(path, "", "", text) for path, text in self._created.items())
        return ChangeSet(self.project_id, self.revision, tuple(changes), self.diagnostics())


def apply_source_changes(document: ProjectDocument, proposal: ChangeSet) -> bool:
    """重新验证变更并一次提交，任何错误均不修改文档和撤销栈。"""
    if document.program.id != proposal.project_id or revision_of(document) != proposal.revision:
        raise ValueError("项目已发生变化，请重新生成变更，避免覆盖人工修改")
    workspace = SourceWorkspaceService(document)
    seen: set[str] = set()
    for change in proposal.changes:
        path = source_path(change.path)
        if path.casefold() in seen:
            raise ValueError(f"重复变更：{path}")
        seen.add(path.casefold())
        if change.file_id:
            item = document.get_code_file(change.file_id)
            if item.relative_path != path or workspace.read_source(path) != change.before:
                raise ValueError(f"源码版本不一致：{path}")
            workspace.stage_source(path, change.after)
        else:
            if change.before:
                raise ValueError("新文件不能含有旧源码")
            workspace.create_source(path, change.after)
    candidate = workspace._candidate()
    root = document.path.parent if document.path else None
    errors = [i.message for i in document.validator.validate(candidate, root) if i.level == "error"]
    if errors:
        raise ValueError("\n".join(errors[:30]))
    return document.replace_program(candidate, "应用 Agent 易代码变更")
