"""通用 Chat Completions 工具调用协议，支持普通 JSON 与 SSE 响应。"""

from __future__ import annotations

import http.client
import io
import json
import math
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Event, Lock
from time import monotonic
from typing import Any, Protocol
from urllib.parse import SplitResult, urlsplit

from plugins.ai_agent.usage import UsageSummary

MAX_RESPONSE_BYTES = 4_000_000


class CancelledError(Exception):
    """用户主动停止一次 Agent 任务。"""


class ProviderCapabilityError(ValueError):
    """所选协议不具备 Agent 当前操作需要的能力。"""


@dataclass(frozen=True)
class ProviderErrorMapping:
    """协议适配器提供的稳定错误分类和用户提示。"""

    category: str
    message: str


def default_error_mapping(status: int) -> ProviderErrorMapping:
    hints = {
        401: ("authentication", "密钥无效或已过期"),
        403: ("permission", "当前密钥无权访问该服务或模型"),
        404: ("not_found", "接口路径或模型不存在"),
        429: ("rate_limited", "请求频率过高或额度不足"),
        502: ("server_error", "服务网关暂时不可用"),
        503: ("server_error", "模型服务暂时繁忙"),
        504: ("server_error", "服务网关超时"),
    }
    category, message = hints.get(status, ("http_error", "请检查接口配置或服务状态"))
    return ProviderErrorMapping(category, message)


class ProviderError(ValueError):
    """保留可判定的 HTTP 状态，不传播可能含密钥的服务端响应正文。"""

    def __init__(self, status: int, retry_after: str = "", mapping: ProviderErrorMapping | None = None):
        resolved = mapping or default_error_mapping(status)
        super().__init__(f"模型接口返回 HTTP {status}：{resolved.message}")
        self.status = status
        self.category = resolved.category
        self.delay = min(5.0, max(0.2, float(retry_after))) if retry_after.isdecimal() else 1.0


class _CancellableReader(io.RawIOBase):
    """短周期读取底层套接字，避免 Windows 缓冲文件读取无法及时取消。"""

    def __init__(self, sock, owner, stop: Event, deadline: float):
        self._socket = sock
        self._owner = owner
        self._stop = stop
        self._deadline = deadline
        sock.settimeout(0.2)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        while True:
            if self._stop.is_set():
                raise CancelledError()
            if monotonic() >= self._deadline:
                raise TimeoutError("模型响应超时")
            try:
                return self._socket.recv_into(buffer)
            except TimeoutError:
                continue

    def close(self) -> None:
        self._owner.close()
        super().close()


class _CancellableResponse(http.client.HTTPResponse):
    def __init__(self, sock, stop: Event, deadline: float, **kwargs):
        super().__init__(sock, **kwargs)
        # 原始文件只持有套接字引用；所有读取经由可取消的 RawIOBase。
        self.fp = io.BufferedReader(_CancellableReader(sock, self.fp, stop, deadline))


@dataclass(frozen=True)
class ProviderConfig:
    base_url: str
    model: str
    api_key: str = field(default="", repr=False)
    stream: bool = True
    timeout: float = 45
    max_rounds: int = 16
    context_limit: int = 800_000
    protocol: str = "chat_completions"

    def validate(self, *, require_model: bool = True) -> SplitResult:
        """校验所有 Provider 共用的连接和任务限制，不附加具体协议路径。"""
        url = urlsplit(self.base_url.strip())
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("请输入 http(s) 接口地址，不要在地址中填写密钥")
        if url.query or url.fragment or (require_model and not self.model.strip()):
            raise ValueError("接口地址不应含查询参数；模型名称不能为空")
        if not self.protocol.strip():
            raise ValueError("接口协议不能为空")
        if any(ord(character) < 32 for character in self.base_url + self.api_key):
            raise ValueError("接口地址和密钥不能包含换行或控制字符")
        if not math.isfinite(self.timeout) or not 5 <= self.timeout <= 600:
            raise ValueError("请求超时须为 5～600 秒")
        if not 1 <= self.max_rounds <= 64 or not 16_000 <= self.context_limit <= 2_000_000:
            raise ValueError("工具轮数须为 1～64，上下文须为 16000～2000000 字符")
        return url

    def endpoint(self, *, require_model: bool = True) -> tuple[str, str, int | None, str]:
        """返回 Chat Completions 端点；其他协议由各自适配器解析地址。"""
        url = self.validate(require_model=require_model)
        host = url.hostname
        if host is None:
            raise AssertionError("已校验的接口地址必须包含主机")
        path = url.path.rstrip("/")
        if not path.endswith("/chat/completions"):
            path += "/chat/completions"
        return url.scheme, host, url.port, path


@dataclass(frozen=True)
class ProtocolTrace:
    """最近一次响应的脱敏协议统计，不保留请求或响应正文。"""

    response_format: str = ""
    sse_events: int = 0
    tool_argument_fragments: int = 0


@dataclass(frozen=True)
class ProviderCapabilities:
    """协议能力声明；调用方据此协商请求，不猜测服务行为。"""

    tool_calls: bool = True
    streaming_text: bool = True
    streaming_tool_calls: bool = True
    model_discovery: bool = True

    def effective_stream(self, requested: bool, *, has_tools: bool) -> bool:
        if not requested:
            return False
        return self.streaming_tool_calls if has_tools else self.streaming_text


DEFAULT_PROVIDER_CAPABILITIES = ProviderCapabilities()


class ChatProvider(Protocol):
    @property
    def capabilities(self) -> ProviderCapabilities: ...
    def complete(self, messages: list[dict], tools: list[dict], stop: Event,
                 emit: Callable[[str], None]) -> dict: ...
    def cancel(self) -> None: ...


class CompatibleProvider:
    """每次任务持有独立连接；取消时关闭套接字以中断读取。"""

    def __init__(self, config: ProviderConfig, *, capabilities: ProviderCapabilities = DEFAULT_PROVIDER_CAPABILITIES,
                 error_mapper: Callable[[int], ProviderErrorMapping] = default_error_mapping):
        config.endpoint(require_model=False)
        self.config = config
        self.capabilities = capabilities
        self._error_mapper = error_mapper
        self._lock = Lock()
        self._connection: http.client.HTTPConnection | None = None
        self._socket: socket.socket | None = None
        self._active_stop: Event | None = None
        self._last_trace = ProtocolTrace()

    @property
    def last_trace(self) -> ProtocolTrace:
        with self._lock:
            return self._last_trace

    def cancel(self) -> None:
        with self._lock:
            connection = self._connection
            active_socket = self._socket
            stop = self._active_stop
        if stop is not None:
            stop.set()
        if connection is not None:
            try:
                if active_socket:
                    active_socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def complete(self, messages: list[dict], tools: list[dict], stop: Event,
                 emit: Callable[[str], None]) -> dict:
        path = self.config.endpoint()[3]
        if tools and not self.capabilities.tool_calls:
            raise ProviderCapabilityError("当前接口协议不支持工具调用，不能执行 Agent 任务")
        stream = self.capabilities.effective_stream(self.config.stream, has_tools=bool(tools))
        payload = {"model": self.config.model.strip(), "messages": messages, "stream": stream}
        if tools:
            payload.update({"tools": tools, "tool_choice": "auto"})
        for attempt in range(3):
            try:
                return self._request("POST", path, payload, stop, emit)
            except ProviderError as error:
                # 仅重试尚未取得响应正文的限流/网关错误，不重复执行工具。
                if error.status not in {429, 502, 503, 504} or attempt == 2:
                    raise
                if stop.wait(min(5, error.delay * (attempt + 1))):
                    raise CancelledError() from None
        raise AssertionError("不可达的重试分支")

    def list_models(self, stop: Event) -> list[str]:
        if not self.capabilities.model_discovery:
            raise ProviderCapabilityError("当前接口协议不支持获取模型列表，请手动填写模型名称")
        path = self.config.endpoint(require_model=False)[3].removesuffix("/chat/completions") + "/models"
        data = self._request("GET", path, None, stop, lambda _: None)
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise ValueError("模型列表格式不受支持，可以手动填写模型名称")  # noqa: TRY004 - 对外统一配置/协议错误
        return sorted({item["id"] for item in data["data"]
                       if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]})[:1000]

    def _request(self, method: str, path: str, payload: dict | None, stop: Event,
                 emit: Callable[[str], None]) -> Any:
        if stop.is_set():
            raise CancelledError()
        scheme, host, port, _ = self.config.endpoint(require_model=False)
        connection_type = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
        connection = connection_type(host, port, timeout=self.config.timeout)
        deadline = monotonic() + self.config.timeout

        class Response(_CancellableResponse):
            def __init__(self, sock, **kwargs):
                super().__init__(sock, stop, deadline, **kwargs)

        connection.response_class = Response
        response = None
        with self._lock:
            self._connection = connection
            self._active_stop = stop
            self._last_trace = ProtocolTrace()
        try:
            connection.connect()
            with self._lock:
                self._socket = connection.sock
            if stop.is_set():
                raise CancelledError()
            headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
            if self.config.api_key:
                headers["Authorization"] = f"Bearer {self.config.api_key}"
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            if stop.is_set():
                raise CancelledError()
            if response.status != 200:
                # 错误页可能回显请求或密钥；日志仅显示状态码。
                raise ProviderError(
                    response.status,
                    response.getheader("Retry-After", ""),
                    self._error_mapper(response.status),
                )
            if method == "POST" and "text/event-stream" in response.getheader("Content-Type", ""):
                message, events, fragments = self._read_stream(response, stop, emit)
                with self._lock:
                    self._last_trace = ProtocolTrace("sse", events, fragments)
            else:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
                if stop.is_set():
                    raise CancelledError()
                if len(raw) > MAX_RESPONSE_BYTES:
                    raise ValueError("模型响应超过大小限制")
                data = json.loads(raw)
                with self._lock:
                    self._last_trace = ProtocolTrace("json")
                if method == "GET":
                    return data
                message = self._message(data)
                if message.get("content"):
                    emit(message["content"])
            if stop.is_set():
                raise CancelledError()
            return message
        except (OSError, http.client.HTTPException) as error:
            if stop.is_set():
                raise CancelledError() from None
            raise ValueError("模型连接失败或读取超时，请检查服务地址和网络后重试") from error
        except (KeyError, IndexError, TypeError, AttributeError, UnicodeError, json.JSONDecodeError) as error:
            raise ValueError("模型返回的内容不符合工具调用协议") from error
        finally:
            if response is not None:
                response.close()
            connection.close()
            with self._lock:
                self._connection = None
                self._socket = None
                self._active_stop = None

    @staticmethod
    def _message(data: dict) -> dict:
        choice = data["choices"][0]
        if choice.get("finish_reason") in {"length", "content_filter"}:
            raise ValueError("模型响应被截断，请缩小任务或调整模型服务限制")
        message = choice["message"]
        if message.get("refusal"):
            raise ValueError("模型未能处理此任务，请调整任务说明后重试")
        content = message.get("content")
        if content is None:
            content = ""
        if not isinstance(content, str):
            raise TypeError("模型文本响应格式不受支持")
        if not content and not message.get("tool_calls"):
            raise ValueError("模型返回了空响应，请检查模型是否支持工具调用")
        usage = UsageSummary.from_mapping(data.get("usage", {}))
        return {"role": "assistant", "content": content, "_usage": usage.to_dict(), **(
            {"tool_calls": message["tool_calls"]} if message.get("tool_calls") else {}
        )}

    def _read_stream(self, response, stop: Event, emit: Callable[[str], None]) -> tuple[dict, int, int]:
        content: list[str] = []
        calls: dict[int, dict] = {}
        size = 0
        finished = False
        done = False
        events = 0
        argument_fragments = 0
        usage: dict = {}
        deadline = monotonic() + self.config.timeout

        def consume(raw: bytes) -> None:
            nonlocal done, events, argument_fragments, finished, usage
            if raw == b"[DONE]":
                # 部分兼容服务不发送 finish_reason；[DONE] 仍是明确的正常结束标记。
                done = True
                return
            data = json.loads(raw)
            if isinstance(data.get("usage"), dict):
                usage = data["usage"]
            events += 1
            if data.get("error"):
                raise ValueError("模型服务在生成期间返回错误，请重试")
            for choice in data.get("choices", []):
                if choice.get("index", 0) != 0:
                    continue
                reason = choice.get("finish_reason")
                if reason in {"length", "content_filter"}:
                    raise ValueError("模型响应被截断，请缩小任务或调整模型服务限制")
                finished = finished or bool(reason)
                delta = choice.get("delta", {})
                if delta.get("refusal"):
                    raise ValueError("模型未能处理此任务，请调整任务说明后重试")
                text = delta.get("content")
                if text is None:
                    text = ""
                if not isinstance(text, str):
                    raise TypeError("模型流式文本格式不受支持")
                if text:
                    content.append(text)
                    emit(text)
                for fragment in delta.get("tool_calls", []):
                    index = int(fragment["index"])
                    if index < 0:
                        raise ValueError("模型工具调用索引无效")
                    call = calls.setdefault(index, {"id": "", "type": "function", "function": {
                        "name": "", "arguments": "",
                    }})
                    incoming_id = fragment.get("id") or ""
                    if incoming_id:
                        # 有些服务会在每个分片重复完整 ID，而不是仅在首分片发送。
                        if call["id"] and call["id"] != incoming_id:
                            raise ValueError("模型工具调用 ID 在流式分片中发生变化")
                        call["id"] = incoming_id
                    for key in ("name", "arguments"):
                        value = fragment.get("function", {}).get(key) or ""
                        call["function"][key] += value
                        if key == "arguments" and value:
                            argument_fragments += 1

        data_lines: list[bytes] = []
        while not stop.is_set() and not done:
            if monotonic() >= deadline:
                raise ValueError("本轮模型响应超时，请缩小任务或重试")
            line = response.readline(MAX_RESPONSE_BYTES + 1)
            size += len(line)
            if size > MAX_RESPONSE_BYTES:
                raise ValueError("模型响应超过大小限制")
            if not line:
                break
            line = line.rstrip(b"\r\n")
            if not line:
                if data_lines:
                    consume(b"\n".join(data_lines))
                    data_lines = []
                continue
            if line.startswith(b":"):
                continue  # SSE 注释/心跳
            field, separator, value = line.partition(b":")
            if not separator or field != b"data":
                continue
            data_lines.append(value[1:] if value.startswith(b" ") else value)
        if data_lines and not done:
            consume(b"\n".join(data_lines))
        if stop.is_set():
            raise CancelledError()
        if not finished and not done:
            raise ValueError("模型流意外中断，未生成可应用的变更")
        if not content and not calls:
            raise ValueError("模型返回了空响应，请检查模型是否支持工具调用")
        message = {"role": "assistant", "content": "".join(content), "_usage": UsageSummary.from_mapping(usage).to_dict(), **(
            {"tool_calls": [calls[i] for i in sorted(calls)]} if calls else {}
        )}
        return message, events, argument_fragments
