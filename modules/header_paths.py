"""按项目和引用位置解析支持库头文件。"""

from __future__ import annotations

from pathlib import Path


def resolve_reference_header(
    reference_path: str, header: str, project_root: str | Path | None,
) -> Path | None:
    header_path = Path(header)
    root = Path(project_root) if project_root is not None else Path.cwd()
    base = root / reference_path
    if base.is_file() or (not base.exists() and base.suffix):
        base = base.parent
    for candidate in dict.fromkeys((base / header_path, root / header_path)):
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved
    return None
