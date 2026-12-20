"""每份文档独立写入恢复文件，兼容原有单文件格式。"""

import json
from dataclasses import dataclass
from pathlib import Path

from storage.project_baseline import text_digest


@dataclass(frozen=True)
class RecoveryFile:
    path: Path
    modified_ns: int
    digest: bytes

    def read(self) -> str:
        text = self.path.read_text(encoding="utf-8")
        if text_digest(text) != self.digest:
            raise ValueError("草稿在选择后已更新，请重新打开项目选择恢复版本")
        return text


def recovery_files(project: Path, project_id: str) -> list[RecoveryFile]:
    """按最近写入排序。不同窗口的草稿可能早于另一个窗口的正常保存。"""
    prefix = f".{project.name}."
    legacy = project.with_name(f".{project.name}.autosave")
    candidates = []
    if not project.parent.is_dir():
        return []
    for path in project.parent.iterdir():
        if not path.name.startswith(prefix) or not path.name.endswith(".autosave"):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if path != legacy:
            owner = path.name[len(prefix):-len(".autosave")]
            if len(owner) != 32 or any(char not in "0123456789abcdef" for char in owner):
                continue
        try:
            modified = path.stat().st_mtime_ns
            if path == legacy and project.is_file() and modified <= project.stat().st_mtime_ns:
                continue
            text = path.read_text(encoding="utf-8")
        except (FileNotFoundError, UnicodeError):
            continue
        # 只向当前工程展示对应的恢复记录，不能误删同名旧项目的草稿。
        if project.is_file():
            try:
                payload = json.loads(text)
                if payload["program"]["id"] != project_id:
                    continue
            except (ValueError, TypeError, KeyError):
                continue
        candidates.append(RecoveryFile(path, modified, text_digest(text)))
    return sorted(candidates, key=lambda item: (item.modified_ns, item.path.name), reverse=True)
