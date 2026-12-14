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
from plugins.ai_agent.usage import UsageSummary

MAX_SESSIONS = 100
DEFAULT_RETENTION = 20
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
    selected_hunks: list[str] | None = None
    status: str = "就绪"
    retryable: bool = False
    pinned: bool = False
    usage: dict[str, object] = field(default_factory=lambda: UsageSummary().to_dict())
    context_characters: int = 0
    updated: float = field(default_factory=time)

    @classmethod
    def from_dict(cls, data: dict) -> AgentSession:
        if data.get("version") not in {1, 2} or not re.fullmatch(r"[0-9a-f]{32}", str(data.get("id", ""))):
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
            # level/message/code/node_id 等文本字段必须为字符串；line/column
            # 是可选的结构化数值字段，允许为 None 或整数，不能一并要求 str。
            _TEXT_FIELDS = ("level", "message", "code", "node_id", "file", "suggestion", "source")
            if any(
                not all(isinstance(getattr(item, name), str) for name in _TEXT_FIELDS)
                or (
                    item.line is not None and (
                        isinstance(item.line, bool) or not isinstance(item.line, int)
                    )
                )
                or (
                    item.column is not None and (
                        isinstance(item.column, bool) or not isinstance(item.column, int)
                    )
                )
                for item in diagnostics
            ):
                raise ValueError("会话诊断内容无效")
            if not isinstance(proposal.get("project_id"), str) or not isinstance(proposal.get("revision"), str):
                raise ValueError("会话项目版本无效")
            change_set = ChangeSet(proposal["project_id"], proposal["revision"], changes, diagnostics)
        updated = float(data.get("updated", 0))
        if not math.isfinite(updated):
            raise ValueError("会话时间无效")
        selected_hunks = data.get("selected_hunks") if data.get("version") == 2 else None
        if (selected_hunks is not None and (
            not isinstance(selected_hunks, list) or len(selected_hunks) > 100
            or any(not isinstance(item, str) for item in selected_hunks)
        )):
            raise ValueError("会话变更块选择无效")
        raw_usage = data.get("usage") if data.get("version") == 2 else None
        usage = UsageSummary.from_mapping(raw_usage) if raw_usage else UsageSummary()
        context_characters = data.get("context_characters", 0) if data.get("version") == 2 else 0
        if not isinstance(context_characters, int) or isinstance(context_characters, bool) or context_characters < 0:
            raise ValueError("会话上下文统计无效")
        return cls(
            id=data["id"], title=str(data.get("title", "新会话"))[:80],
            history=[{"role": item["role"], "content": item["content"]} for item in history[-24:]],
            transcript=str(data.get("transcript", ""))[-MAX_TRANSCRIPT_CHARS:],
            entries=normalize_entries(data.get("entries", [])),
            draft=str(data.get("draft", ""))[:20_000], last_prompt=str(data.get("last_prompt", ""))[:20_000],
            proposal=change_set, selected_hunks=selected_hunks,
            status=str(data.get("status", "已恢复会话")),
            retryable=data.get("retryable") is True,
            pinned=data.get("pinned") is True if data.get("version") == 2 else False,
            usage=usage.to_dict(), context_characters=context_characters,
            updated=updated,
        )


def session_matches(session: AgentSession, query: str) -> bool:
    """标题、聊天正文和草稿使用同一大小写不敏感检索规则。"""
    needle = " ".join(query.split()).casefold()
    if not needle:
        return True
    content = "\n".join((
        session.title,
        session.transcript,
        session.draft,
        *(str(item.get("content", "")) for item in session.history),
    )).casefold()
    return needle in content


def retain_sessions(sessions: list[AgentSession], limit: int) -> list[AgentSession]:
    """保留固定和待审阅会话，其余按更新时间应用数量策略。"""
    limit = min(MAX_SESSIONS, max(5, int(limit)))
    ordered = sorted(sessions, key=lambda item: (not item.pinned, -item.updated))
    protected = [item for item in ordered if item.pinned or item.proposal is not None]
    regular = [item for item in ordered if item not in protected]
    return [*protected, *regular[:max(0, limit - len(protected))]]


def redacted_markdown(session: AgentSession, secrets: tuple[str, ...] = ()) -> str:
    """导出可读聊天记录，并隐藏凭据和常见本机绝对路径。"""
    entries = session.entries or [
        {"kind": item["role"], "text": item["content"]} for item in session.history
    ]
    lines = [f"# {session.title}", ""]
    roles = {"user": "用户", "assistant": "Agent", "activity": "执行状态", "review": "变更审阅"}
    for item in entries:
        kind = str(item.get("kind", ""))
        text = str(item.get("text", "")).strip()
        detail = str(item.get("detail", "")).strip()
        if not text and not detail:
            continue
        lines.extend((f"## {roles.get(kind, '记录')}", "", text))
        if detail:
            lines.extend(("", detail))
        lines.append("")
    content = "\n".join(lines).rstrip() + "\n"
    for secret in secrets:
        if secret:
            content = content.replace(secret, "[密钥已隐藏]")
    content = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [密钥已隐藏]", content)
    content = re.sub(r"(?i)\b(?:sk|key)-[A-Za-z0-9_-]{12,}", "[密钥已隐藏]", content)
    content = re.sub(r"(?i)\b[A-Z]:[\\/](?:[^\s`\"'<>|]+[\\/])*[^\s`\"'<>|]*", "[本机路径]", content)
    content = re.sub(r"(?<!\w)/(?:home|Users)/[^\s`\"'<>]+", "[本机路径]", content)
    return content


class SessionStore:
    """目录为空或项目没有持久化身份时，只在内存保留会话。"""

    def __init__(self, root: Path | None, retention: int = DEFAULT_RETENTION):
        self.root = root
        self.retention = min(MAX_SESSIONS, max(5, int(retention)))

    def _directory(self, scope: str) -> Path | None:
        if self.root is None or not scope:
            return None
        digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()
        return self.root / digest

    def _records(self, scope: str) -> list[tuple[Path, AgentSession]]:
        directory = self._directory(scope)
        if directory is None or not directory.is_dir():
            return []
        records: list[tuple[Path, AgentSession]] = []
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
                    records.append((path, session))
            except (OSError, ValueError, TypeError, KeyError):
                # 损坏记录保留在原位置，不能让单个记录阻止插件打开。
                continue
        return records

    def load(self, scope: str) -> list[AgentSession]:
        return retain_sessions([session for _path, session in self._records(scope)], self.retention)

    def save(self, scope: str, session: AgentSession) -> None:
        directory = self._directory(scope)
        if directory is None:
            return
        if not re.fullmatch(r"[0-9a-f]{32}", session.id):
            raise ValueError("会话标识无效")
        record = {"version": 2, **asdict(session)}
        raw = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_RECORD_BYTES:
            raise ValueError("会话记录过大，暂未保存到磁盘")
        directory.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".session-", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
            os.replace(temporary, directory / f"{session.id}.json")
            self.prune(scope)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def delete(self, scope: str, session_id: str) -> None:
        directory = self._directory(scope)
        if directory is not None and re.fullmatch(r"[0-9a-f]{32}", session_id):
            (directory / f"{session_id}.json").unlink(missing_ok=True)

    def search(self, scope: str, query: str) -> list[AgentSession]:
        return [item for item in self.load(scope) if session_matches(item, query)]

    def prune(self, scope: str) -> None:
        directory = self._directory(scope)
        if directory is None or not directory.is_dir():
            return
        records = self._records(scope)
        keep = {item.id for item in retain_sessions(
            [session for _path, session in records], self.retention,
        )}
        for path, session in records:
            if session.id not in keep:
                path.unlink(missing_ok=True)

    def export_markdown(self, session: AgentSession, target: Path,
                        secrets: tuple[str, ...] = ()) -> Path:
        target = target.with_suffix(".md") if target.suffix.casefold() != ".md" else target
        target.write_text(redacted_markdown(session, secrets), encoding="utf-8")
        return target
