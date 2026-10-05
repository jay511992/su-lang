"""Agent 外部工具、隔离插件和版本化技能包的权限边界回归。"""

import base64
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import pytest

from plugins.ai_agent.external_plugins import (
    AgentPluginManifest,
    ExternalAgentPluginRegistry,
    ExternalAgentRunner,
    load_verified_plugin,
)
from plugins.ai_agent.external_tools import (
    ApprovalPolicy,
    ExternalAuthorization,
    ExternalServerSpec,
    ExternalToolRegistry,
    ExternalToolResult,
    ExternalToolSpec,
    ToolCapability,
)
from plugins.ai_agent.skills import (
    SkillLock,
    SkillManifest,
    SkillPackageManager,
    _content_digest,
    inspect_skill,
    read_skill_locks,
    rollback_skill_lock,
    update_skill_lock,
)


class Invoker:
    def __init__(self, output="完成"):
        self.output = output
        self.calls = []

    def invoke(self, tool_name, arguments, timeout, output_limit):
        self.calls.append((tool_name, arguments, timeout, output_limit))
        return ExternalToolResult(self.output)


def test_external_tool_requires_each_capability_and_audit_has_no_arguments():
    authorization = ExternalAuthorization()
    registry = ExternalToolRegistry(authorization)
    invoker = Invoker()
    server = ExternalServerSpec("docs", "文档服务", "team", (
        ExternalToolSpec("lookup", "查询文档", {"type": "object"}, (
            ToolCapability.NETWORK, ToolCapability.FILE_READ,
        )),
    ), timeout=12, output_limit=4096)
    registry.register(server, invoker)
    assert not registry.definitions()

    authorization.set_policy("docs", "lookup", ToolCapability.NETWORK, ApprovalPolicy.ALLOW)
    authorization.set_policy("docs", "lookup", ToolCapability.FILE_READ, ApprovalPolicy.ASK)
    assert registry.definitions()[0]["function"]["name"] == "external__docs__lookup"
    with pytest.raises(PermissionError, match="未批准"):
        registry.invoke("external__docs__lookup", {"query": "secret-value"})

    registry.approval = lambda *_args: True
    result = registry.invoke("external__docs__lookup", {"query": "secret-value"})
    assert result.output == "完成"
    assert invoker.calls == [("lookup", {"query": "secret-value"}, 12, 4096)]
    assert "secret-value" not in repr(registry.audit())


def test_external_tool_never_inherits_source_write_and_enforces_output_limit():
    registry = ExternalToolRegistry()
    invoker = Invoker("x" * 10_000)
    registry.register(ExternalServerSpec("writer", "写入", "team", (
        ExternalToolSpec("change", "修改", {"type": "object"}, (ToolCapability.SOURCE_WRITE,)),
    ), output_limit=1024), invoker)

    with pytest.raises(PermissionError, match="source_write"):
        registry.invoke("external__writer__change", {})

    registry.authorization.set_policy("writer", "change", ToolCapability.SOURCE_WRITE, ApprovalPolicy.ALLOW)
    result = registry.invoke("external__writer__change", {})
    assert result.truncated
    assert len(result.output.encode()) <= 1024


class Verifier:
    def verify(self, source, payload, signature):
        return source == "team" and signature == base64.b64encode(hashlib.sha256(payload).digest()).decode()


def write_plugin(root: Path) -> None:
    executable = root / "worker.bin"
    executable.write_bytes(b"isolated plugin")
    manifest = AgentPluginManifest(
        "team.agent", "团队 Agent", "1.2.0", 1, 1, "team", "worker.bin", (),
        (ToolCapability.NETWORK,), hashlib.sha256(executable.read_bytes()).hexdigest(), "pending",
    )
    signature = base64.b64encode(hashlib.sha256(manifest.signed_payload()).digest()).decode()
    record = asdict(manifest)
    record["capabilities"] = [item.value for item in manifest.capabilities]
    record["signature"] = signature
    (root / "agent-plugin.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")


def test_external_plugin_requires_trusted_source_signature_version_and_digest(tmp_path):
    write_plugin(tmp_path)
    verified = load_verified_plugin(tmp_path, Verifier(), {"team"})
    assert verified.manifest.version == "1.2.0"
    assert verified.executable.parent == tmp_path

    with pytest.raises(ValueError, match="来源"):
        load_verified_plugin(tmp_path, Verifier(), {"other"})
    verified.executable.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="摘要"):
        load_verified_plugin(tmp_path, Verifier(), {"team"})


def test_external_plugin_registry_unload_and_runner_timeout_do_not_touch_host_state(tmp_path, monkeypatch):
    write_plugin(tmp_path)
    registry = ExternalAgentPluginRegistry(Verifier(), {"team"})
    plugin = registry.load(tmp_path)
    document_state = {"source": "人工源码"}

    class TimeoutProcess:
        def communicate(self, *_args, **kwargs):
            if kwargs.get("timeout"):
                import subprocess
                raise subprocess.TimeoutExpired("worker", kwargs["timeout"])
            return b"", b""

        def kill(self):
            pass

    monkeypatch.setattr("plugins.ai_agent.external_plugins.subprocess.Popen", lambda *_args, **_kwargs: TimeoutProcess())
    runner = ExternalAgentRunner(plugin, timeout=1)
    with pytest.raises(TimeoutError, match="超时"):
        runner.request({}, {ToolCapability.NETWORK})
    assert document_state == {"source": "人工源码"}
    assert registry.unload("team.agent")
    assert not registry.ids()


def write_skill(root: Path, version: str, instructions: str) -> None:
    root.mkdir(parents=True)
    initial = SkillManifest(
        "review", "代码审阅", version, "team", {"type": "object"},
        ("read_source", "diagnostics"), {"type": "string"}, "0" * 64,
    )
    digest = _content_digest(initial, instructions)
    manifest = SkillManifest(
        initial.id, initial.title, initial.version, initial.source,
        initial.inputs, initial.tools, initial.output, digest,
    )
    record = asdict(manifest)
    record["tools"] = list(manifest.tools)
    (root / "skill.json").write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    (root / "instructions.md").write_text(instructions, encoding="utf-8")


def test_skill_install_lock_diff_and_rollback_are_offline_and_versioned(tmp_path):
    source_v1 = tmp_path / "source-v1"
    source_v2 = tmp_path / "source-v2"
    write_skill(source_v1, "1.0.0", "先读取源码，再给出审阅结果。")
    write_skill(source_v2, "1.1.0", "先读取源码和诊断，再给出审阅结果。")
    manager = SkillPackageManager(tmp_path / "installed")
    first = manager.install(source_v1, {"team"})
    second = manager.install(source_v2, {"team"})
    assert "诊断" in manager.preview_upgrade(first, second)

    project = tmp_path / "project" / "demo.suproj"
    project.parent.mkdir()
    project.write_text("{}", encoding="utf-8")
    update_skill_lock(project, first)
    assert manager.project_instructions(project)[0].content == first.instructions
    update_skill_lock(project, second)
    assert read_skill_locks(project)[0].version == "1.1.0"
    assert rollback_skill_lock(project)
    assert read_skill_locks(project)[0].version == "1.0.0"

    missing = SkillLock("review", "9.0.0", "team", "0" * 64)
    with pytest.raises(ValueError, match="不会自动下载"):
        manager.resolve(missing)


def test_skill_package_rejects_untrusted_or_tampered_content(tmp_path):
    package = tmp_path / "skill"
    write_skill(package, "1.0.0", "团队规则")
    with pytest.raises(ValueError, match="来源"):
        inspect_skill(package, trusted_sources={"other"})
    (package / "instructions.md").write_text("内容已被替换", encoding="utf-8")
    with pytest.raises(ValueError, match="摘要"):
        inspect_skill(package, trusted_sources={"team"})
