"""诊断契约与归一化工具。

诊断数据类统一定义在 :mod:`ide_api.contracts`，供插件、Agent 会话、源码工作区
与界面共用。本模块重导出该类并集中提供各层诊断源到统一契约的适配函数，
避免界面层散落格式归一化逻辑。
"""
from __future__ import annotations

from dataclasses import replace

from ide_api.contracts import Diagnostic

__all__ = ["Diagnostic", "normalize_diagnostic"]


def normalize_diagnostic(issue: object, *, source: str = "") -> Diagnostic:
    """把各层诊断对象归一化为统一 ``Diagnostic``。

    支持本项目现存的诊断类型（ValidationIssue、CallValidationIssue、
    SourceSyntaxIssue、FlowDiagnostic、ConnectorDiagnostic、Diagnostic），
    对未知对象做保守降级（保留文本，不猜测语义）。
    """
    if isinstance(issue, Diagnostic):
        return issue if not source or issue.source else replace(issue, source=source)

    level = str(getattr(issue, "level", "error") or "error")
    code = str(getattr(issue, "code", "") or "")
    message = str(getattr(issue, "message", issue) or issue)
    file = str(getattr(issue, "file", "") or "")
    line = getattr(issue, "line", None)
    if line is not None:
        try:
            line = int(line)
        except (TypeError, ValueError):
            line = None
    column = getattr(issue, "column", None)
    if column is not None:
        try:
            column = int(column)
        except (TypeError, ValueError):
            column = None
    node_id = str(
        getattr(issue, "node_id", "")
        or getattr(issue, "statement_id", "")
        or ""
    )
    suggestion = str(getattr(issue, "suggestion", "") or "")
    return Diagnostic(
        level=level,
        message=message,
        code=code,
        node_id=node_id,
        file=file,
        line=line,
        suggestion=suggestion,
        column=column,
        source=source,
    )
