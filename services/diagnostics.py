from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Diagnostic:
    level: str
    code: str
    message: str
    file: str = ""
    line: int | None = None
    suggestion: str = ""
