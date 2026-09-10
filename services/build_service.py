from __future__ import annotations
from pathlib import Path
from compiler.build_manager import BuildManager, BuildResult
from model.ast import Program
from model.build_configuration import BuildConfiguration
from dataclasses import dataclass
from time import monotonic

@dataclass(frozen=True, slots=True)
class BuildTask:
    status: str
    started_at: float
    elapsed: float
    result: BuildResult | None = None

class BuildService:
    def __init__(self, manager: BuildManager | None = None):
        self.manager = manager or BuildManager()
        self.task: BuildTask | None = None
    def build(self, program: Program, root: str | Path, configuration: BuildConfiguration | None = None,
              dry_run: bool = False, operation: str = "build") -> BuildResult:
        started = monotonic()
        self.task = BuildTask("running", started, 0.0)
        try:
            result = self.manager.build(program, root, configuration, dry_run, operation)
        except Exception:
            self.task = BuildTask("failed", started, monotonic() - started)
            raise
        self.task = BuildTask("succeeded" if result.success else "failed", started, monotonic() - started, result)
        return result

    def cancel(self) -> None:
        if self.task and self.task.status == "running":
            self.task = BuildTask("cancelled", self.task.started_at, monotonic() - self.task.started_at)

    def export_log(self, path: str | Path) -> Path:
        if not self.task or not self.task.result:
            raise ValueError("没有可导出的构建日志")
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.task.result.output or "", encoding="utf-8")
        return target
