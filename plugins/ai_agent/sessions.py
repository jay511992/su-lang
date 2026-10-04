"""独立会话存储；按项目隔离、原子写入，不依赖宿主存储模块。"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import time
from uuid import uuid4

from ide_api import ChangeSet, Diagnostic, SourceChange
from plugins.ai_agent.activity import normalize_entries

MAX_SESSIONS = 20
MAX_RECORD_BYTES = 12_000_000
MAX_TRANSCRIPT_CHARS = 250_000


@dataclass
class AgentSession:
    id: str = field(default_factory=lambda: uuid4().hex)
    title: str = "新会话"
    history: list[dict] = field(default_factory=list)
    transcript: str = ""
    entries: list[dict] = field(default_factory=list)
    draft: str = ""
    last_prompt: str = ""
    proposal: ChangeSet | None = None
    status: str = "就绪"
    retryable: bool = False
    updated: float = field(default_factory=time)

    @classmethod
    def from_dict(cls, data: dict) -> AgentSession:
        if data.get("version") != 1 or not re.fullmatch(r"[0-9a-f]{32}", str(data.get("id", ""))):
            raise ValueError("会话版本或标识无效")
        history = data.get("history", [])
        if not isinstance(history, list) or len(history) > 100:
            raise ValueError("会话消息格式无效")
        for message in history:
            if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
                raise ValueError("会话角色无效")
            if not isinstance(message.get("content"), str):
                raise TypeError("会话文本无效")
        proposal = data.get("proposal")
        change_set = None
        if proposal is not None:
            if not isinstance(proposal, dict) or not isinstance(proposal.get("changes"), list):
                raise ValueError("会话变更格式无效")
            if len(proposal["changes"]) > 30:
                raise ValueError("会话变更超过限制")
            changes = tuple(SourceChange(**item) for item in proposal["changes"])
            if any(not all(isinstance(value, str) for value in asdict(item).values())
                                      for item in changes):
                raise ValueError("会话源码内容无效")
            records = proposal.get("diagnostics", [])
            if not isinstance(records, list) or len(records) > 10_000:
                raise ValueError("会话诊断格式无效")
            diagnostics = tuple(Diagnostic(**item) for item in records)
            if any(not all(isinstance(value, str) for value in asdict(item).values()) for item in diagnostics):
                raise ValueError("会话诊断内容无效")
            if not isinstance(proposal.get("project_id"), str) or not isinstance(proposal.get("revision"), str):
                raise ValueError("会话项目版本无效")
            change_set = ChangeSet(proposal["project_id"], proposal["revision"], changes, diagnostics)
        updated = float(data.get("updated", 0))
        if not math.isfinite(updated):
            raise ValueError("会话时间无效")
        return cls(
            id=data["id"], title=str(data.get("title", "新会话"))[:80],
            history=[{"role": item["role"], "content": item["content"]} for item in history[-24:]],
            transcript=str(data.get("transcript", ""))[-MAX_TRANSCRIPT_CHARS:],
            entries=normalize_entries(data.get("entries", [])),
            draft=str(data.get("draft", ""))[:20_000], last_prompt=str(data.get("last_prompt", ""))[:20_000],
            proposal=change_set, status=str(data.get("status", "已恢复会话")),
            retryable=data.get("retryable") is True, updated=updated,
        )


class SessionStore:
    """目录为空或项目没有持久化身份时，只在内存保留会话。"""

    def __init__(self, root: Path | None):
        self.root = root

    def _directory(self, scope: str) -> Path | None:
        if self.root is None or not scope:
            return None
        digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()
        return self.root / digest

    def load(self, scope: str) -> list[AgentSession]:
        directory = self._directory(scope)
        if directory is None or not directory.is_dir():
            return []
        sessions = []
        for path in directory.glob("*.json"):
            if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
                continue
            try:
                if path.stat().st_size > MAX_RECORD_BYTES:
                    continue
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                session = AgentSession.from_dict(data)
                if session.id == path.stem:
                    sessions.append(session)
            except (OSError, ValueError, TypeError, KeyError):
                # 损坏记录保留在原位置，不能让单个记录阻止插件打开。
                continue
        return sorted(sessions, key=lambda item: item.updated, reverse=True)[:MAX_SESSIONS]

    def save(self, scope: str, session: AgentSession) -> None:
        directory = self._directory(scope)
        if directory is None:
            return
        if not re.fullmatch(r"[0-9a-f]{32}", session.id):
            raise ValueError("会话标识无效")
        record = {"version": 1, **asdict(session)}
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD_BYTES:
            raise ValueError("会话记录过大，暂未保存到磁盘")
        directory.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
            os.replace(temporary, directory / f"{session.id}.json")
        finally:
            Path(temporary).unlink(missing_ok=True)

    def delete(self, scope: str, session_id: str) -> None:
        directory = self._directory(scope)
        if directory is not None and re.fullmatch(r"[0-9a-f]{32}", session_id):
            (directory / f"{session_id}.json").unlink(missing_ok=True)
