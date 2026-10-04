"""插件与宿主之间的版本化源码契约。"""

from __future__ import annotations

from dataclasses import dataclass
from threading import Event
from typing import Protocol, runtime_checkable

API_VERSION = 1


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
    level: str
    message: str
    code: str = ""
    node_id: str = ""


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
    def apply_changes(self, changes: ChangeSet) -> bool: ...


class SessionHost(Protocol):
    """可选能力：已保存项目的稳定会话身份；空字符串表示仅保留内存会话。"""

    def session_key(self) -> str: ...
