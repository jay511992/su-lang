from __future__ import annotations

from pathlib import Path

from state.document import ProjectDocument


class RecoveryService:

    def save(self, document: ProjectDocument) -> Path | None:
        return document.autosave()

    def available(self, document: ProjectDocument) -> bool:
        return document.has_autosave()

    def recover(self, document: ProjectDocument) -> bool:
        return document.load_autosave()

    def discard(self, document: ProjectDocument) -> None:
        document.clear_autosave()
