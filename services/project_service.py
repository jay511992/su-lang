from __future__ import annotations

from pathlib import Path

from state.document import ProjectDocument
from services.recovery_service import RecoveryService


class ProjectService:
    """Project lifecycle operations used by UI and future non-Qt frontends."""

    def create(self) -> ProjectDocument:
        return ProjectDocument.create_default()

    def open(self, path: str | Path) -> ProjectDocument:
        return ProjectDocument.load(path)

    def save(self, document: ProjectDocument, path: str | Path | None = None) -> Path:
        return document.save(path)

    def autosave(self, document: ProjectDocument) -> Path | None:
        return self.recovery.save(document)

    def recover(self, document: ProjectDocument) -> bool:
        return self.recovery.recover(document)

    def discard_recovery(self, document: ProjectDocument) -> None:
        self.recovery.discard(document)
    def __init__(self, recovery: RecoveryService | None = None):
        self.recovery = recovery or RecoveryService()
