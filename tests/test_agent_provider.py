"""使用本地 HTTP 服务验证真实请求、SSE 拼接、错误与中途取消。"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread

import pytest

from plugins.ai_agent.provider import (
    CancelledError,
    CompatibleProvider,
    ProviderCapabilities,
    ProviderCapabilityError,
    ProviderConfig,
    ProviderError,
    ProviderErrorMapping,
)

PROTOCOL_FIXTURE = Path(__file__).parent / "fixtures" / "agent_protocol_compatibility.json"


@pytest.fixture
def server():
    state = {"body": b"", "type": "application/json", "status": 200, "requests": [], "wait": False,
             "statuses": [], "retry_after": "0"}
    entered = Event()
    release = Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append((self.path, self.headers.get("Authorization"), data))
            self.respond()

        def do_GET(self):
            state["requests"].append((self.path, self.headers.get("Authorization"), None))
            self.respond()

        def respond(self):
            self.send_response(state["statuses"].pop(0) if state["statuses"] else state["status"])
            self.send_header("Content-Type", state["type"])
            self.send_header("Retry-After", state["retry_after"])
            self.end_headers()
            entered.set()
            if state["wait"]:
                release.wait(5)
            try:
                self.wfile.write(state["body"])
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{http.server_port}/v1", state, entered, release
    release.set()
    http.shutdown()
    http.server_close()
    thread.join(2)


def test_compatible_json_http_request_and_tool_protocol(server):
    url, state, *_ = server
    state["body"] = json.dumps({"choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": "完成",
    }}]}).encode()
    provider = CompatibleProvider(ProviderConfig(url, "test-model", "private-key", stream=False))
    output = []
    result = provider.complete([{"role": "user", "content": "你好"}], [], Event(), output.append)
    assert result["content"] == "完成"
    path, authorization, body = state["requests"][0]
    assert path == "/v1/chat/completions"
    assert authorization == "Bearer private-key"
    assert body["stream"] is False
    assert body["model"] == "test-model"
    assert "tools" not in body
    assert "tool_choice" not in body
    assert output == ["完成"]
    assert provider.last_trace.response_format == "json"
    assert "private-key" not in repr(provider.config)


def test_json_usage_uses_only_provider_returned_metadata(server):
    url, state, *_ = server
    state["body"] = json.dumps({
        "choices": [{"finish_reason": "stop", "message": {"content": "完成"}}],
        "usage": {
            "prompt_tokens": 120,
            "completion_tokens": 30,
            "total_tokens": 150,
            "prompt_tokens_details": {"cached_tokens": 80},
            "total_cost": 0.0015,
        },
    }).encode()

    result = CompatibleProvider(ProviderConfig(url, "test", stream=False)).complete(
        [], [], Event(), lambda _: None,
    )

    assert result["_usage"] == {
        "requests": 1,
        "prompt_tokens": 120,
        "completion_tokens": 30,
        "total_tokens": 150,
        "cached_tokens": 80,
        "cost": 0.0015,
    }


def test_missing_provider_usage_remains_unknown(server):
    url, state, *_ = server
    state["body"] = json.dumps({"choices": [{"message": {"content": "完成"}}]}).encode()

    usage = CompatibleProvider(ProviderConfig(url, "test", stream=False)).complete(
        [], [], Event(), lambda _: None,
    )["_usage"]

    assert usage["requests"] == 1
    assert usage["total_tokens"] is None
    assert usage["cached_tokens"] is None
    assert usage["cost"] is None


def test_sse_assembles_fragmented_tool_arguments(server):
    url, state, *_ = server
    state["type"] = "text/event-stream"
    deltas = [
        {"content": "正在读取"},
        {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "read_source", "arguments": '{"pa'}}]},
        {"tool_calls": [{"index": 0, "id": "call_1", "function": {"arguments": 'th":"主.su"}'}}]},
    ]
    lines = [json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}) for delta in deltas]
    lines.append(json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}))
    state["body"] = ("\n\n".join("data: " + line for line in lines) + "\n\ndata: [DONE]\n\n").encode()
    output = []
    provider = CompatibleProvider(ProviderConfig(url, "test"))
    result = provider.complete([], [], Event(), output.append)
    call = result["tool_calls"][0]
    assert call["id"] == "call_1"
    assert call["function"] == {"name": "read_source", "arguments": '{"path":"主.su"}'}
    assert output == ["正在读取"]
    assert provider.last_trace.response_format == "sse"
    assert provider.last_trace.sse_events == 4
    assert provider.last_trace.tool_argument_fragments == 2


def test_sse_multiline_event_and_done_without_finish_reason(server):
    url, state, *_ = server
    state["type"] = "text/event-stream"
    payload = json.dumps(
        {"choices": [{"index": 0, "delta": {"content": "完成"}, "finish_reason": None}]}, indent=2,
    )
    state["body"] = (
        "\n".join("data: " + line for line in payload.splitlines()) + "\r\n\r\n"
        + ": heartbeat\n\n"
        + "data: [DONE]\r\n\r\n"
    ).encode()
    output = []
    provider = CompatibleProvider(ProviderConfig(url, "test"))
    result = provider.complete([], [], Event(), output.append)

    assert result["content"] == "完成"
    assert output == ["完成"]
    assert result["_usage"]["requests"] == 1
    assert provider.last_trace.sse_events == 1


def test_sse_rejects_conflicting_tool_call_ids(server):
    url, state, *_ = server
    state["type"] = "text/event-stream"
    deltas = [
        {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "read_source", "arguments": ""}}]},
        {"tool_calls": [{"index": 0, "id": "call_2", "function": {"arguments": "{}"}}]},
    ]
    lines = [json.dumps({"choices": [{"index": 0, "delta": delta, "finish_reason": None}]}) for delta in deltas]
    state["body"] = ("\n\n".join("data: " + line for line in lines) + "\n\n").encode()
    provider = CompatibleProvider(ProviderConfig(url, "test"))

    with pytest.raises(ValueError, match="ID 在流式分片中发生变化"):
        provider.complete([], [], Event(), lambda _: None)


def test_incomplete_stream_and_http_errors_do_not_leak_response_body(server):
    url, state, *_ = server
    provider = CompatibleProvider(ProviderConfig(url, "test", "private-key"))
    state["type"] = "text/event-stream"
    state["body"] = b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
    with pytest.raises(ValueError, match="意外中断"):
        provider.complete([], [], Event(), lambda _: None)
    assert len(state["requests"]) == 1
    state["status"] = 401
    state["body"] = b"private-key"
    with pytest.raises(ValueError) as error:
        provider.complete([], [], Event(), lambda _: None)
    assert "401" in str(error.value)
    assert "private-key" not in str(error.value)
    assert len(state["requests"]) == 2


def test_cancel_interrupts_pending_response(server):
    url, state, entered, _ = server
    state["wait"] = True
    provider = CompatibleProvider(ProviderConfig(url, "test", stream=False, timeout=5))
    stop = Event()
    errors = []

    def request():
        try:
            provider.complete([], [], stop, lambda _: None)
        except (CancelledError, ValueError) as error:
            errors.append(error)

    thread = Thread(target=request, daemon=True)
    thread.start()
    assert entered.wait(2)
    stop.set()
    provider.cancel()
    thread.join(2)
    assert not thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], CancelledError)


@pytest.mark.parametrize("url", ["file:///x", "https://user:key@example.com/v1", "https://example.com/v1?key=x"])
def test_config_rejects_non_http_or_credentials_in_url(url):
    with pytest.raises(ValueError):
        ProviderConfig(url, "model").endpoint()


@pytest.mark.parametrize("suffix", ["", "/chat/completions"])
def test_models_discovery_requires_no_model_and_sends_no_project_data(server, suffix):
    url, state, *_ = server
    state["body"] = json.dumps({"data": [{"id": "模型B"}, {"id": "模型A"}, {"id": "模型B"},
                                        {"id": None}, {}]}).encode()
    provider = CompatibleProvider(ProviderConfig(url + suffix, "", "private-key"))
    assert provider.list_models(Event()) == ["模型A", "模型B"]
    assert state["requests"] == [("/v1/models", "Bearer private-key", None)]


@pytest.mark.parametrize("statuses,success", [([429, 503, 200], True), ([502, 504, 503], False)])
def test_transient_http_retry_has_bounded_attempts(server, statuses, success):
    url, state, *_ = server
    state["statuses"] = statuses
    state["body"] = json.dumps({"choices": [{"message": {"content": "完成"}}]}).encode()
    provider = CompatibleProvider(ProviderConfig(url, "test"))
    output = []
    if success:
        assert provider.complete([], [], Event(), output.append)["content"] == "完成"
        assert output == ["完成"]
    else:
        with pytest.raises(ValueError, match="503"):
            provider.complete([], [], Event(), output.append)
        assert not output
    assert len(state["requests"]) == 3


def test_cancel_interrupts_retry_backoff(server):
    url, state, entered, _ = server
    state["status"] = 429
    state["retry_after"] = "5"
    provider = CompatibleProvider(ProviderConfig(url, "test"))
    stop = Event()
    errors = []

    def request():
        try:
            provider.complete([], [], stop, lambda _: None)
        except CancelledError as error:
            errors.append(error)

    thread = Thread(target=request, daemon=True)
    thread.start()
    assert entered.wait(2)
    stop.set()
    provider.cancel()
    thread.join(2)
    assert not thread.is_alive()
    assert len(errors) == 1
    assert len(state["requests"]) == 1


def test_sanitized_error_fixture_maps_status_without_response_body(server):
    url, state, *_ = server
    fixture = json.loads(PROTOCOL_FIXTURE.read_text(encoding="utf-8"))
    case = next(item for item in fixture["cases"] if item["id"] == "sanitized_http_errors")
    provider = CompatibleProvider(ProviderConfig(url, "test", "private-key"))
    state["body"] = b"private-key response body"

    for response in case["responses"]:
        status = response["status"]
        state["statuses"] = [status] * (3 if status in {429, 502, 503, 504} else 1)
        with pytest.raises(ProviderError) as raised:
            provider.complete([], [], Event(), lambda _: None)
        assert raised.value.status == status
        assert "private-key" not in str(raised.value)


def test_capabilities_downgrade_streaming_tools_and_disable_model_discovery(server):
    url, state, *_ = server
    state["body"] = json.dumps({"choices": [{"message": {"content": None, "tool_calls": [{
        "id": "call_1", "type": "function", "function": {"name": "test", "arguments": "{}"},
    }]}}]}).encode()
    capabilities = ProviderCapabilities(streaming_tool_calls=False, model_discovery=False)
    provider = CompatibleProvider(ProviderConfig(url, "test", stream=True), capabilities=capabilities)

    result = provider.complete([], [{"type": "function", "function": {"name": "test"}}],
                               Event(), lambda _: None)

    assert result["tool_calls"][0]["function"]["name"] == "test"
    assert state["requests"][0][2]["stream"] is False
    with pytest.raises(ProviderCapabilityError, match="手动填写"):
        provider.list_models(Event())
    assert len(state["requests"]) == 1


def test_capabilities_reject_tools_and_adapter_maps_http_error(server):
    url, state, *_ = server
    provider = CompatibleProvider(
        ProviderConfig(url, "test"),
        capabilities=ProviderCapabilities(tool_calls=False),
    )
    with pytest.raises(ProviderCapabilityError, match="不支持工具调用"):
        provider.complete([], [{}], Event(), lambda _: None)
    assert not state["requests"]

    state["status"] = 418
    mapped = CompatibleProvider(
        ProviderConfig(url, "test", stream=False),
        error_mapper=lambda _status: ProviderErrorMapping("vendor_limit", "厂商自定义限制"),
    )
    with pytest.raises(ProviderError, match="厂商自定义限制") as raised:
        mapped.complete([], [], Event(), lambda _: None)
    assert raised.value.category == "vendor_limit"


@pytest.mark.parametrize("message,hint", [({}, "空响应"), ({"refusal": "拒绝"}, "未能处理"),
                                        ({"content": []}, "不符合工具调用协议")])
def test_empty_and_refused_response_has_actionable_error(server, message, hint):
    url, state, *_ = server
    state["body"] = json.dumps({"choices": [{"message": message}]}).encode()
    with pytest.raises(ValueError, match=hint):
        CompatibleProvider(ProviderConfig(url, "test")).complete([], [], Event(), lambda _: None)


@pytest.mark.parametrize("options", [{"timeout": float("nan")}, {"timeout": 0}, {"max_rounds": 65},
                                    {"context_limit": 0}, {"api_key": "key\nheader"}])
def test_config_rejects_invalid_limits(options):
    with pytest.raises(ValueError):
        ProviderConfig("http://localhost/v1", "model", **options).endpoint()
