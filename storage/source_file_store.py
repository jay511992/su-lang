from __future__ import annotations

import os
from pathlib import Path


class SourceFileStore:
    """Safe UTF-8 source file access with atomic replacement."""

    encoding = "utf-8"

    def read(self, path: str | Path) -> str:
        return Path(path).read_text(encoding=self.encoding)

    def write(self, path: str | Path, content: str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.tmp")
        temporary.write_text(content, encoding=self.encoding)
        os.replace(temporary, target)
        return target
