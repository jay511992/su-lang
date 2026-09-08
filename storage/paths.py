from __future__ import annotations

from pathlib import Path


class ProjectPaths:
    """Canonical project paths; all generated files stay beside the .eproj."""

    def __init__(self, project_file: str | Path):
        self.project_file = Path(project_file).with_suffix(".eproj")
        self.source_file = self.project_file.with_suffix(".e")
        self.index_file = self.project_file.with_suffix(".eindex.sqlite")

    @classmethod
    def from_project_file(cls, path: str | Path) -> "ProjectPaths":
        return cls(path)

    def ensure_parent(self) -> None:
        self.project_file.parent.mkdir(parents=True, exist_ok=True)
