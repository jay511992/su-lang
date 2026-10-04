"""Agent 构建检查适配；只编译候选程序，不启动生成产物。"""

from __future__ import annotations

import re
from pathlib import Path, PureWindowsPath
from threading import Event

from compiler.process_executor import CancellationToken
from ide_api import BuildCheckResult
from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.build_service import BuildService

MAX_BUILD_FEEDBACK_CHARS = 20_000
_WINDOWS_ABSOLUTE_PATH = re.compile(r"(?<![\w:/])[A-Za-z]:[\\/][^\r\n:*?\"<>|]+")
_UNC_ABSOLUTE_PATH = re.compile(r"(?<![\w\\])\\\\[^\\\r\n]+\\[^:\r\n*?\"<>|]+")
_POSIX_ABSOLUTE_PATH = re.compile(r"(?<![\w:/>])/(?!/)[^:\r\n]+")


def _external_path_label(value: str) -> str:
    normalized = value.rstrip("\\/")
    windows_path = re.match(r"^[A-Za-z]:", normalized) or normalized.startswith("\\\\")
    name = PureWindowsPath(normalized).name if windows_path else Path(normalized).name
    return f"<外部路径>/{name}" if name else "<外部路径>"


def sanitize_build_feedback(output: str, project_root: Path) -> tuple[str, bool]:
    """隐藏本机绝对路径并限制传回模型的构建输出。"""
    text = str(output or "").replace("\r\n", "\n").replace("\r", "\n")
    root = str(project_root.resolve()).rstrip("\\/")
    for value in {root, root.replace("\\", "/")}:
        text = re.sub(re.escape(value), "<项目>", text, flags=re.IGNORECASE)
    text = _UNC_ABSOLUTE_PATH.sub(lambda match: _external_path_label(match.group()), text)
    text = _WINDOWS_ABSOLUTE_PATH.sub(lambda match: _external_path_label(match.group()), text)
    text = _POSIX_ABSOLUTE_PATH.sub(lambda match: _external_path_label(match.group()), text)
    if len(text) <= MAX_BUILD_FEEDBACK_CHARS:
        return text, False
    marker = "\n\n……构建输出过长，已省略中间内容……\n\n"
    tail_size = MAX_BUILD_FEEDBACK_CHARS // 3
    head_size = MAX_BUILD_FEEDBACK_CHARS - tail_size - len(marker)
    return text[:head_size] + marker + text[-tail_size:], True


class AgentBuildChecker:
    """把候选程序交给宿主构建服务，返回脱敏后的有限反馈。"""

    def __init__(self, service: BuildService, project_root: Path):
        self._service = service
        self._project_root = project_root.resolve()

    def __call__(self, program: Program, cancellation: Event) -> BuildCheckResult:
        token = CancellationToken(cancellation)
        try:
            configuration = BuildConfiguration.from_dict(program.metadata.get("build_configuration"))
            result = self._service.check(
                program,
                self._project_root,
                configuration,
                cancellation=token,
            )
            output, truncated = sanitize_build_feedback(result.output, self._project_root)
            return BuildCheckResult(result.success, result.cancelled, output, truncated)
        except (OSError, TypeError, ValueError) as error:
            output, truncated = sanitize_build_feedback(str(error), self._project_root)
            return BuildCheckResult(False, cancellation.is_set(), output, truncated)
