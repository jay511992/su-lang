from __future__ import annotations

from pathlib import Path

from storage.atomic_file import atomic_write_text


class SourceFileStore:
    """Safe UTF-8 source file access with atomic replacement."""

    encoding = "utf-8"

    def read(self, path: str | Path) -> str:
        return Path(path).read_text(encoding=self.encoding)

    def write(self, path: str | Path, content: str) -> Path:
        return atomic_write_text(path, content, encoding=self.encoding)
