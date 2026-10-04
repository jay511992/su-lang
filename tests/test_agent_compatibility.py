"""验证兼容矩阵覆盖、结果脱敏和状态分类。"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from plugins.ai_agent.compatibility import (
    CompatibilityTarget,
    build_compatibility_report,
    summarize_protocol_fixture,
)
from plugins.ai_agent.provider import CancelledError, ProtocolTrace, ProviderConfig, ProviderError

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "agent_protocol_compatibility.json"


class FakeProvider:
    def __init__(self, config: ProviderConfig):
        self.config = config
        self.last_trace = ProtocolTrace()

    def complete(self, messages, tools, stop, emit):
        if self.config.api_key == "eide-compatibility-invalid-key":
            raise ProviderError(401)
        if stop.is_set():
            raise CancelledError()
        if tools:
            fragments = 2 if self.config.stream else 0
            self.last_trace = ProtocolTrace("sse" if self.config.stream else "json", 3, fragments)
            return {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_1",
                "type": "function",
                "function": {"name": "compatibility_echo", "arguments": '{"value":"probe"}'},
            }]}
        self.last_trace = ProtocolTrace("sse" if self.config.stream else "json", 2 if self.config.stream else 0)
        emit("OK")
        return {"role": "assistant", "content": "OK"}

    def list_models(self, _stop):
        self.last_trace = ProtocolTrace("json")
        return [self.config.model]

    def cancel(self):
        return


def fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_protocol_fixture_covers_required_success_error_and_cancel_cases():
    summary = summarize_protocol_fixture(fixture())

    assert summary["status"] == "verified"
    assert summary["case_count"] == 7
    assert {"json_text", "sse_text", "fragmented_tool_arguments", "http_504"} <= set(summary["capabilities"])


def test_report_contains_only_sanitized_remote_metadata_and_unconfigured_state():
    secret = "never-store-this-key"
    endpoint = "https://private.example.invalid/v1"
    model = "private-model-name"
    report = build_compatibility_report(
        [
            CompatibilityTarget("synthetic-remote", ProviderConfig(endpoint, model, secret)),
            CompatibilityTarget("unconfigured-remote", None),
        ],
        fixture=fixture(),
        generated_at=datetime(2026, 10, 4, tzinfo=timezone.utc),
        provider_factory=FakeProvider,
    )

    serialized = json.dumps(report, ensure_ascii=False)
    assert report["targets"][0]["status"] == "passed"
    assert report["targets"][0]["capabilities"]["http_401"]["status"] == "passed"
    assert report["targets"][0]["capabilities"]["fragmented_tool_arguments"]["status"] == "passed"
    assert report["targets"][1]["status"] == "not_configured"
    assert all(target["kind"] == "remote" for target in report["targets"])
    assert report["data_policy"]["remote_api_only"] is True
    assert report["data_policy"]["project_source_sent"] is False
    for private_value in (secret, endpoint, model, "Reply with the single word"):
        assert private_value not in serialized


def test_fixture_rejects_missing_required_capability():
    incomplete = fixture()
    incomplete["cases"] = incomplete["cases"][:-1]

    with pytest.raises(ValueError, match="http_401"):
        summarize_protocol_fixture(incomplete)
