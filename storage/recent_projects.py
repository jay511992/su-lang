from __future__ import annotations

import json
from pathlib import Path

from storage.atomic_file import atomic_write_text


class RecentProjects:
    """Small user-level history store; project files remain pure project data."""

    def __init__(self, path: str | Path | None = None, limit: int = 12):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("最近项目数量限制必须是正整数")
        self.path = Path(path) if path else Path.home() / ".sulang" / "recent-projects.json"
        self.limit = limit

    def load(self) -> list[dict[str, object]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(data, list):
            return []
        result = []
        seen: set[str] = set()
        for item in data:
            if isinstance(item, dict) and str(item.get("path", "")).strip():
                path = str(item["path"])
                key = path.casefold()
                if key in seen:
                    continue
                seen.add(key)
                result.append({"path": path, "pinned": bool(item.get("pinned", False))})
        return sorted(result, key=lambda item: not bool(item.get("pinned", False)))[:self.limit]

    def _save(self, items: list[dict[str, object]]) -> None:
        atomic_write_text(
            self.path,
            json.dumps(items[:self.limit], ensure_ascii=False, indent=2),
        )

    def add(self, project_path: str | Path) -> None:
        path = str(Path(project_path).resolve())
        items = self.load()
        existing = next((item for item in items if str(item["path"]).casefold() == path.casefold()), None)
        items = [item for item in items if str(item["path"]).casefold() != path.casefold()]
        items.insert(0, {"path": path, "pinned": bool(existing and existing.get("pinned", False))})
        self._save(items)

    def remove(self, project_path: str | Path) -> None:
        path = str(Path(project_path).resolve())
        self._save([item for item in self.load() if str(item["path"]).casefold() != path.casefold()])

    def clear(self) -> None:
        self._save([])

    def remove_missing(self) -> int:
        """Remove entries whose project file is no longer available."""
        entries = self.load()
        valid = [item for item in entries if Path(str(item["path"])).is_file()]
        if len(valid) == len(entries):
            return 0
        self._save(valid)
        return len(entries) - len(valid)

    def toggle_pin(self, project_path: str | Path) -> None:
        path = str(Path(project_path).resolve())
        items = self.load()
        for item in items:
            if str(item["path"]).casefold() == path.casefold():
                item["pinned"] = not bool(item.get("pinned", False))
        self._save(items)
