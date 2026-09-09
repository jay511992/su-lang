from __future__ import annotations

from pathlib import Path

from project_formats import index_path, is_legacy_project_path, project_path, source_path


class ProjectPaths:
    """Canonical SuLang project paths with legacy EIDE compatibility."""

    def __init__(self, project_file: str | Path):
        self.project_file = project_path(project_file)
        self.source_file = source_path(self.project_file, ".e" if is_legacy_project_path(self.project_file) else ".su")
        self.index_file = index_path(self.project_file)

    @classmethod
    def from_project_file(cls, path: str | Path) -> "ProjectPaths":
        return cls(path)

    def ensure_parent(self) -> None:
        self.project_file.parent.mkdir(parents=True, exist_ok=True)
