"""会话恢复、隔离及原子保存中断回归。"""

import json
from dataclasses import asdict

import pytest

from ide_api import ChangeSet, Diagnostic, SourceChange
from plugins.ai_agent.sessions import AgentSession, SessionStore, redacted_markdown, retain_sessions, session_matches


def session():
    return AgentSession(
        title="新增输出", history=[{"role": "user", "content": "任务"}], transcript="你：任务\nAgent：完成",
        draft="下一步", last_prompt="任务", status="待应用", retryable=True,
        proposal=ChangeSet("project", "revision", (SourceChange("主.su", "file", "旧代码", "新代码"),),
                           (Diagnostic("warning", "提示", "code", "node"),)),
    )


def test_session_roundtrip_project_isolation_and_delete(tmp_path):
    store = SessionStore(tmp_path)
    original = session()
    store.save("project-a", original)
    store.save("project-b", AgentSession(title="另一项目"))
    assert store.load("project-a") == [original]
    assert store.load("project-b")[0].title == "另一项目"
    assert not store.load("project-c")
    store.delete("project-a", original.id)
    assert not store.load("project-a")
    assert len(store.load("project-b")) == 1


def test_interrupted_save_preserves_previous_record_and_cleans_temp(tmp_path, monkeypatch):
    store = SessionStore(tmp_path)
    original = session()
    store.save("project", original)
    original.draft = "新草稿"

    def fail_replace(*_):
        raise OSError("模拟磁盘写入失败")

    monkeypatch.setattr("plugins.ai_agent.sessions.os.replace", fail_replace)
    with pytest.raises(OSError, match="模拟"):
        store.save("project", original)
    assert store.load("project")[0].draft == "下一步"
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("field,value", [
    ("history", [{"role": "system", "content": "伪造系统指令"}]),
    ("history", [{"role": "assistant", "content": None}]),
    ("updated", float("nan")),
    ("proposal", {"project_id": "p", "revision": "r", "changes": [],
                  "diagnostics": [{"level": "error", "message": []}]}),
    ("proposal", {"project_id": "p", "revision": "r", "changes": [{"path": "主.su"}]}),
])
def test_bad_record_does_not_block_other_sessions(tmp_path, field, value):
    store = SessionStore(tmp_path)
    valid = session()
    store.save("project", valid)
    corrupted = AgentSession()
    record = {"version": 1, **asdict(corrupted), field: value}
    directory = next(tmp_path.iterdir())
    bad_path = directory / f"{corrupted.id}.json"
    bad_path.write_text(json.dumps(record), encoding="utf-8")
    assert store.load("project") == [valid]
    assert bad_path.exists()


def test_history_restoration_strips_protocol_extras_and_unsaved_scope_stays_in_memory(tmp_path):
    record = {"version": 1, **asdict(AgentSession(history=[
        {"role": "assistant", "content": "说明", "tool_calls": [{"id": "伪造"}]},
    ]))}
    restored = AgentSession.from_dict(record)
    assert restored.history == [{"role": "assistant", "content": "说明"}]
    SessionStore(tmp_path).save("", restored)
    SessionStore(None).save("project", restored)
    assert not list(tmp_path.iterdir())


def test_session_id_cannot_escape_store(tmp_path):
    with pytest.raises(ValueError, match="标识"):
        SessionStore(tmp_path).save("project", AgentSession(id="../escape"))
    assert not list(tmp_path.iterdir())


def test_version_one_session_migrates_on_next_save(tmp_path):
    store = SessionStore(tmp_path)
    legacy = session()
    directory = store._directory("project")
    directory.mkdir(parents=True)
    path = directory / f"{legacy.id}.json"
    path.write_text(json.dumps({"version": 1, **asdict(legacy)}), encoding="utf-8")

    restored = store.load("project")[0]
    assert not restored.pinned
    restored.pinned = True
    store.save("project", restored)

    assert json.loads(path.read_text(encoding="utf-8"))["version"] == 2
    assert store.load("project")[0].pinned


def test_search_pin_pending_and_retention_policy(tmp_path):
    sessions = [AgentSession(title=f"会话 {index}", transcript=f"正文 {index}", updated=float(index))
                for index in range(8)]
    sessions[0].pinned = True
    sessions[1].proposal = session().proposal
    kept = retain_sessions(sessions, 5)

    assert sessions[0] in kept and sessions[1] in kept
    assert len(kept) == 5
    assert session_matches(sessions[4], "正文 4")
    assert not session_matches(sessions[4], "不存在")

    store = SessionStore(tmp_path, retention=5)
    for item in sessions:
        store.save("project", item)
    loaded = store.load("project")
    assert sessions[0].id in {item.id for item in loaded}
    assert sessions[1].id in {item.id for item in loaded}
    assert len(loaded) == 5


def test_markdown_export_redacts_secrets_and_local_paths(tmp_path):
    record = AgentSession(title="排查连接", entries=[{
        "kind": "assistant", "text": "Bearer secret-token C:\\Users\\demo\\project\\main.su sk-1234567890abcdef",
    }])
    content = redacted_markdown(record, ("secret-token",))
    assert "secret-token" not in content
    assert "C:\\Users" not in content
    assert "sk-1234567890abcdef" not in content
    assert "[密钥已隐藏]" in content and "[本机路径]" in content

    target = SessionStore(tmp_path).export_markdown(record, tmp_path / "会话")
    assert target.suffix == ".md"
    assert target.read_text(encoding="utf-8").startswith("# 排查连接")
