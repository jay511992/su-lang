"""真实模型兼容性探测；仅生成脱敏能力结论。"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from threading import Event, Thread
from time import monotonic, sleep
from typing import Any

from plugins.ai_agent.provider import (
    CancelledError,
    ProtocolTrace,
    ProviderConfig,
    ProviderError,
)
from plugins.ai_agent.provider_registry import DEFAULT_PROVIDER_REGISTRY, ProviderClient

REPORT_SCHEMA_VERSION = 1
PROBE_VERSION = "1"
REQUIRED_FIXTURE_CAPABILITIES = frozenset({
    "json_text",
    "sse_text",
    "json_tool_call",
    "sse_tool_call",
    "fragmented_tool_arguments",
    "models",
    "cancel",
    "http_401",
    "http_429",
    "http_502",
    "http_503",
    "http_504",
})
CORE_CAPABILITIES = ("json_text", "sse_text", "json_tool_call", "sse_tool_call")
PROBE_TOOL = {
    "type": "function",
    "function": {
        "name": "compatibility_echo",
        "description": "Return one synthetic compatibility value without side effects.",
        "parameters": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
    },
}


@dataclass(frozen=True)
class CompatibilityTarget:
    """探测目标；配置只在内存中使用，报告不会序列化这些字段。"""

    service: str
    config: ProviderConfig | None


class _ProbeFailure(RuntimeError):
    def __init__(self, category: str):
        super().__init__(category)
        self.category = category


def _duration(started: float) -> int:
    return max(0, round((monotonic() - started) * 1000))


def _failure(error: Exception, started: float) -> dict[str, object]:
    outcome: dict[str, object] = {"status": "failed", "duration_ms": _duration(started)}
    if isinstance(error, ProviderError):
        outcome["http_status"] = error.status
        outcome["error_category"] = error.category
    elif isinstance(error, _ProbeFailure):
        outcome["error_category"] = error.category
    elif isinstance(error, CancelledError):
        outcome["error_category"] = "cancelled"
    elif isinstance(error, TimeoutError):
        outcome["error_category"] = "timeout"
    else:
        # Provider 的公开异常不包含响应正文；报告仍只保存稳定分类。
        outcome["error_category"] = "connection_or_protocol"
    return outcome


class CompatibilityProbe:
    """使用合成消息检查兼容协议，不读取或发送项目源码。"""

    def __init__(self, provider_factory: Callable[[ProviderConfig], ProviderClient] = DEFAULT_PROVIDER_REGISTRY.create):
        self._provider_factory = provider_factory

    def _run(self, callback: Callable[[], Mapping[str, object] | None]) -> dict[str, object]:
        started = monotonic()
        try:
            details = callback() or {}
        except Exception as error:  # noqa: BLE001 - 兼容报告必须把第三方客户端异常收敛为分类
            return _failure(error, started)
        return {"status": "passed", "duration_ms": _duration(started), **details}

    @staticmethod
    def _require_format(provider: ProviderClient, expected: str) -> ProtocolTrace:
        trace = provider.last_trace
        if trace.response_format != expected:
            raise _ProbeFailure("response_format_mismatch")
        return trace

    def _text(self, config: ProviderConfig, *, stream: bool) -> Mapping[str, object]:
        provider = self._provider_factory(replace(config, stream=stream))
        chunks: list[str] = []
        message = provider.complete(
            [{"role": "user", "content": "Reply with the single word OK. This is a synthetic protocol test."}],
            [],
            Event(),
            chunks.append,
        )
        if not isinstance(message.get("content"), str) or not message["content"].strip() or not chunks:
            raise _ProbeFailure("text_response_missing")
        trace = self._require_format(provider, "sse" if stream else "json")
        return {"response_format": trace.response_format, "sse_events": trace.sse_events}

    def _tool(self, config: ProviderConfig, *, stream: bool) -> Mapping[str, object]:
        provider = self._provider_factory(replace(config, stream=stream))
        message = provider.complete(
            [{
                "role": "user",
                "content": "Call compatibility_echo exactly once with value set to probe. Do not answer with text.",
            }],
            [PROBE_TOOL],
            Event(),
            lambda _chunk: None,
        )
        calls = message.get("tool_calls")
        if not isinstance(calls, list) or len(calls) != 1:
            raise _ProbeFailure("tool_call_missing")
        function = calls[0].get("function", {}) if isinstance(calls[0], dict) else {}
        if function.get("name") != "compatibility_echo":
            raise _ProbeFailure("tool_name_mismatch")
        try:
            arguments = json.loads(function.get("arguments", ""))
        except (TypeError, json.JSONDecodeError) as error:
            raise _ProbeFailure("tool_arguments_invalid") from error
        if arguments != {"value": "probe"}:
            raise _ProbeFailure("tool_arguments_mismatch")
        trace = self._require_format(provider, "sse" if stream else "json")
        return {
            "response_format": trace.response_format,
            "sse_events": trace.sse_events,
            "tool_argument_fragments": trace.tool_argument_fragments,
        }

    def _models(self, config: ProviderConfig) -> dict[str, object]:
        started = monotonic()
        provider = self._provider_factory(config)
        try:
            models = provider.list_models(Event())
        except ProviderError as error:
            if error.status == 404:
                return {
                    "status": "unsupported",
                    "duration_ms": _duration(started),
                    "http_status": 404,
                    "error_category": "optional_endpoint_missing",
                }
            return _failure(error, started)
        except Exception as error:  # noqa: BLE001 - 第三方协议错误统一分类
            return _failure(error, started)
        return {
            "status": "passed",
            "duration_ms": _duration(started),
            "response_format": provider.last_trace.response_format,
            "model_count": len(models),
        }

    def _cancel(self, config: ProviderConfig) -> dict[str, object]:
        started = monotonic()
        provider = self._provider_factory(replace(config, stream=True))
        stop = Event()
        errors: list[Exception] = []

        def request() -> None:
            try:
                provider.complete(
                    [{"role": "user", "content": "Reply with OK. This is a synthetic cancellation test."}],
                    [],
                    stop,
                    lambda _chunk: None,
                )
            except Exception as error:  # noqa: BLE001 - 由主线程分类
                errors.append(error)

        thread = Thread(target=request, name="agent-compat-cancel", daemon=True)
        thread.start()
        sleep(0.1)
        if not thread.is_alive():
            return {
                "status": "inconclusive",
                "duration_ms": _duration(started),
                "error_category": "completed_before_cancel",
            }
        stop.set()
        provider.cancel()
        thread.join(2)
        if thread.is_alive():
            return {
                "status": "failed",
                "duration_ms": _duration(started),
                "error_category": "cancel_timeout",
            }
        if errors and isinstance(errors[0], CancelledError):
            return {"status": "passed", "duration_ms": _duration(started)}
        if errors:
            return _failure(errors[0], started)
        return {
            "status": "inconclusive",
            "duration_ms": _duration(started),
            "error_category": "completed_during_cancel",
        }

    def _authentication(self, config: ProviderConfig) -> dict[str, object]:
        if not config.api_key:
            return {"status": "not_run", "error_category": "api_key_not_configured"}
        started = monotonic()
        provider = self._provider_factory(replace(config, api_key="eide-compatibility-invalid-key", stream=False))
        try:
            provider.complete(
                [{"role": "user", "content": "Synthetic authentication check."}],
                [],
                Event(),
                lambda _chunk: None,
            )
        except ProviderError as error:
            outcome = _failure(error, started)
            if error.status == 401:
                outcome["status"] = "passed"
            return outcome
        except Exception as error:  # noqa: BLE001 - 第三方协议错误统一分类
            return _failure(error, started)
        return {
            "status": "failed",
            "duration_ms": _duration(started),
            "error_category": "invalid_key_accepted",
        }

    def run(self, target: CompatibilityTarget) -> dict[str, object]:
        """运行一个目标并返回可直接序列化的脱敏矩阵行。"""
        base: dict[str, object] = {"kind": "remote", "service": target.service}
        if target.config is None:
            return {**base, "status": "not_configured", "transport": "unknown", "capabilities": {}}
        config = target.config
        try:
            scheme = config.endpoint()[0]
        except ValueError as error:
            return {
                **base,
                "status": "failed",
                "transport": "unknown",
                "capabilities": {},
                "error_category": _failure(error, monotonic())["error_category"],
            }

        capabilities: dict[str, dict[str, object]] = {
            "json_text": self._run(lambda: self._text(config, stream=False)),
            "sse_text": self._run(lambda: self._text(config, stream=True)),
            "json_tool_call": self._run(lambda: self._tool(config, stream=False)),
            "sse_tool_call": self._run(lambda: self._tool(config, stream=True)),
            "models": self._models(config),
            "cancel": self._cancel(config),
        }
        sse_tool = capabilities["sse_tool_call"]
        fragment_value = sse_tool.get("tool_argument_fragments", 0)
        fragments = fragment_value if isinstance(fragment_value, int) else 0
        capabilities["fragmented_tool_arguments"] = (
            {"status": "passed", "observed_fragments": fragments}
            if sse_tool["status"] == "passed" and fragments > 1
            else {
                "status": "inconclusive",
                "observed_fragments": fragments,
                "error_category": "fragmentation_not_observed",
            }
        )
        capabilities["http_401"] = self._authentication(config)
        for http_status in (429, 502, 503, 504):
            capabilities[f"http_{http_status}"] = {
                "status": "fixture_only",
                "error_category": "cannot_safely_induce_on_live_service",
            }
        core_statuses = [capabilities[name]["status"] for name in CORE_CAPABILITIES]
        if all(status == "passed" for status in core_statuses):
            target_status = "passed"
        elif any(status == "passed" for status in core_statuses):
            target_status = "partial"
        else:
            target_status = "failed"
        return {**base, "status": target_status, "transport": scheme, "capabilities": capabilities}


def summarize_protocol_fixture(fixture: Mapping[str, Any]) -> dict[str, object]:
    """校验夹具覆盖范围，报告中不复制原始协议正文。"""
    if fixture.get("schema_version") != 1 or not isinstance(fixture.get("cases"), list):
        raise ValueError("Agent 协议夹具格式无效")
    capabilities: set[str] = set()
    case_ids: list[str] = []
    for item in fixture["cases"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise TypeError("Agent 协议夹具用例无效")
        case_ids.append(item["id"])
        values = item.get("covers", [])
        if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            raise TypeError("Agent 协议夹具覆盖字段无效")
        capabilities.update(values)
    missing = sorted(REQUIRED_FIXTURE_CAPABILITIES - capabilities)
    if missing:
        raise ValueError(f"Agent 协议夹具缺少覆盖项：{', '.join(missing)}")
    return {
        "status": "verified",
        "schema_version": fixture["schema_version"],
        "case_count": len(case_ids),
        "capabilities": sorted(capabilities),
    }


def build_compatibility_report(
    targets: list[CompatibilityTarget],
    *,
    fixture: Mapping[str, Any],
    generated_at: datetime | None = None,
    provider_factory: Callable[[ProviderConfig], ProviderClient] = DEFAULT_PROVIDER_REGISTRY.create,
) -> dict[str, object]:
    """建立兼容矩阵；返回值不包含 URL、模型、密钥、提示词或响应正文。"""
    timestamp = generated_at or datetime.now(timezone.utc)
    probe = CompatibilityProbe(provider_factory)
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "probe_version": PROBE_VERSION,
        "generated_at": timestamp.replace(microsecond=0).isoformat(),
        "data_policy": {
            "remote_api_only": True,
            "synthetic_messages_only": True,
            "project_source_sent": False,
            "credentials_stored": False,
            "response_content_stored": False,
            "endpoint_or_model_stored": False,
        },
        "protocol_fixture": summarize_protocol_fixture(fixture),
        "targets": [probe.run(target) for target in targets],
    }
