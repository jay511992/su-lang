"""IDE 插件公共接口；不导出 Qt 控件或可变 AST。"""

from ide_api.contracts import (
    API_VERSION,
    BuildCheckResult,
    BuildCheckWorkspace,
    ChangeHunk,
    ChangeReview,
    ChangeSet,
    Diagnostic,
    MergeConflict,
    ProjectInstruction,
    ProjectInstructionWorkspace,
    SessionHost,
    SourceChange,
    SourceFile,
    SourceWorkspace,
    WorkspaceHost,
)

__all__ = [
    "API_VERSION", "BuildCheckResult", "BuildCheckWorkspace", "ChangeHunk", "ChangeReview", "ChangeSet", "Diagnostic", "MergeConflict", "ProjectInstruction",
    "ProjectInstructionWorkspace", "SessionHost", "SourceChange", "SourceFile", "SourceWorkspace", "WorkspaceHost",
]
