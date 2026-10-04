"""Provider 适配器注册、能力声明与客户端创建。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Protocol

from plugins.ai_agent.provider import (
    ChatProvider,
    CompatibleProvider,
    ProtocolTrace,
    ProviderCapabilities,
    ProviderConfig,
    ProviderErrorMapping,
    default_error_mapping,
)

CHAT_COMPLETIONS_PROTOCOL = "chat_completions"


class ProviderClient(ChatProvider, Protocol):
    @property
    def last_trace(self) -> ProtocolTrace: ...
    def list_models(self, stop) -> list[str]: ...


class ProviderAdapter(Protocol):
    protocol: str
    display_name: str
    capabilities: ProviderCapabilities

    def create(self, config: ProviderConfig) -> ProviderClient: ...


class ChatCompletionsAdapter:
    """当前通用 Chat Completions 协议适配器。"""

    protocol = CHAT_COMPLETIONS_PROTOCOL
    display_name = "Chat Completions（兼容）"
    capabilities = ProviderCapabilities()

    @staticmethod
    def map_error(status: int) -> ProviderErrorMapping:
        return default_error_mapping(status)

    def create(self, config: ProviderConfig) -> ProviderClient:
        return CompatibleProvider(config, capabilities=self.capabilities, error_mapper=self.map_error)


class ProviderRegistry:
    """按稳定协议标识选择适配器，支持后续并存厂商原生协议。"""

    def __init__(self, adapters: Iterable[ProviderAdapter] = ()):
        self._adapters: dict[str, ProviderAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: ProviderAdapter) -> None:
        protocol = adapter.protocol.strip()
        if not protocol:
            raise ValueError("Provider 协议标识不能为空")
        if protocol in self._adapters:
            raise ValueError(f"Provider 协议重复注册：{protocol}")
        self._adapters[protocol] = adapter

    def adapter(self, protocol: str) -> ProviderAdapter:
        value = protocol.strip()
        try:
            return self._adapters[value]
        except KeyError as error:
            raise ValueError(f"不支持的模型接口协议：{value or '未填写'}") from error

    def create(self, config: ProviderConfig) -> ProviderClient:
        """创建通用客户端，具体请求按适配器能力自行协商。"""
        return self.adapter(config.protocol).create(config)

    def create_agent(self, config: ProviderConfig) -> ProviderClient:
        """创建工具型 Agent 客户端，并在启动前协商流式工具能力。"""
        adapter = self.require_agent(config.protocol)
        negotiated = replace(
            config,
            stream=adapter.capabilities.effective_stream(config.stream, has_tools=True),
        )
        return adapter.create(negotiated)

    def require_agent(self, protocol: str) -> ProviderAdapter:
        """只校验协议和 Agent 必需能力，不创建客户端或访问网络。"""
        adapter = self.adapter(protocol)
        if not adapter.capabilities.tool_calls:
            raise ValueError(f"{adapter.display_name} 不支持工具调用，不能用于 Agent 任务")
        return adapter

    def capabilities(self, protocol: str) -> ProviderCapabilities:
        return self.adapter(protocol).capabilities

    def options(self) -> tuple[tuple[str, str], ...]:
        return tuple((item.protocol, item.display_name) for item in self._adapters.values())


DEFAULT_PROVIDER_REGISTRY = ProviderRegistry((ChatCompletionsAdapter(),))
