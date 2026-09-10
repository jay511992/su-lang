from __future__ import annotations

from pathlib import Path

from model.ast import Program
from storage.project_store import ProjectStore


class ManifestStore:
    """Text manifest adapter kept separate from UI and document state."""

    def __init__(self, store: ProjectStore | None = None):
        self.store = store or ProjectStore()

    def save(self, program: Program, path: str | Path) -> Path:
        return self.store.save_manifest(program, path)

    def load(self, path: str | Path) -> tuple[Program, bool]:
        return self.store.load_manifest(path)

    def save_json(self, program: Program, path: str | Path) -> Path:
        return self.store.save_json(program, path)

    def load_json(self, path: str | Path) -> Program:
        return self.store.load_json(path)
