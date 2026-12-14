"""插件与宿主之间的版本化源码契约。"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from typing import Protocol, runtime_checkable

API_VERSION = 2


@dataclass(frozen=True)
class SourceFile:
    id: str
    path: str
    kind: str


@dataclass(frozen=True)
class ProjectInstruction:
    """建立源码快照时读取的项目级 Agent 指令。"""

    source: str
    content: str


@dataclass(frozen=True)
class BuildCheckResult:
    """宿主受控构建检查的有限反馈，不包含可执行程序。"""

    success: bool
    cancelled: bool
    output: str
    truncated: bool = False


@dataclass(frozen=True)
class Diagnostic:
    """跨层统一的诊断契约。

    前四个字段（level / message / code / node_id）为插件 API 既有顺序，保持兼容；
    其余字段补齐自 AI 会话序列化用到的诊断结构，使两条链路共用同一类型。
    """

    level: str
    message: str
    code: str = ""
    node_id: str = ""
    file: str = ""
    line: int | None = None
    suggestion: str = ""
    column: int | None = None
    source: str = ""


@dataclass(frozen=True)
class SourceChange:
    path: str
    file_id: str
    before: str
    after: str


@dataclass(frozen=True)
class ChangeSet:
    project_id: str
    revision: str
    changes: tuple[SourceChange, ...]
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class ChangeHunk:
    """一段可独立选择的源码变更块。"""

    id: str
    path: str
    before_start: int
    before_count: int
    after_start: int
    after_count: int


@dataclass(frozen=True)
class MergeConflict:
    """同一源码区域同时被人工和 Agent 修改时的三方内容。"""

    path: str
    base: str
    current: str
    agent: str
    message: str


@dataclass(frozen=True)
class ChangeReview:
    """重新构建并诊断后的待审阅结果，不持有可变项目对象。"""

    hunks: tuple[ChangeHunk, ...] = ()
    conflicts: tuple[MergeConflict, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    selected_hunks: tuple[str, ...] = ()
    changed_files: tuple[str, ...] = ()

    @property
    def can_apply(self) -> bool:
        return bool(self.selected_hunks or self.changed_files) and not self.conflicts and not any(
            item.level == "error" for item in self.diagnostics
        )


class SourceWorkspace(Protocol):
    """线程独占的源码快照；写操作只暂存文本，不触碰实际项目。"""

    project_id: str
    active_file_id: str

    def list_files(self) -> tuple[SourceFile, ...]: ...
    def read_source(self, path: str) -> str: ...
    def search(self, text: str) -> list[dict]: ...
    def stage_source(self, path: str, source: str) -> None: ...
    def create_source(self, path: str, source: str) -> None: ...
    def diagnostics(self) -> tuple[Diagnostic, ...]: ...
    def describe_language(self, query: str = "") -> str: ...
    def changes(self) -> ChangeSet: ...


@runtime_checkable
class ProjectInstructionWorkspace(Protocol):
    """可选能力：提供建立快照时读取的项目级指令。"""

    def project_instructions(self) -> tuple[ProjectInstruction, ...]: ...


@runtime_checkable
class BuildCheckWorkspace(Protocol):
    """可选能力：编译候选源码用于检查，但不运行生成程序。"""

    def supports_build_check(self) -> bool: ...
    def check_build(self, cancellation: Event) -> BuildCheckResult: ...


class WorkspaceHost(Protocol):
    """仅在界面线程调用的宿主接口，实际提交由宿主维护事务与刷新。"""

    def project_key(self) -> str: ...
    def capture_workspace(self) -> SourceWorkspace: ...
    def apply_changes(self, changes: ChangeSet, selected_hunks: tuple[str, ...] | None = None) -> bool: ...

    def review_changes(self, changes: ChangeSet,
                       selected_hunks: tuple[str, ...] | None = None) -> ChangeReview: ...


class SessionHost(Protocol):
    """可选能力：已保存项目的稳定会话身份；空字符串表示仅保留内存会话。"""

    def session_key(self) -> str: ...
