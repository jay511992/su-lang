"""验证 Provider 注册、能力声明与客户端选择。"""

import pytest

from plugins.ai_agent.provider import ProviderCapabilities, ProviderConfig
from plugins.ai_agent.provider_registry import (
    CHAT_COMPLETIONS_PROTOCOL,
    ChatCompletionsAdapter,
    ProviderRegistry,
)


class LimitedAdapter:
    protocol = "limited"
    display_name = "受限协议"
    capabilities = ProviderCapabilities(
        tool_calls=False,
        streaming_text=False,
        streaming_tool_calls=False,
        model_discovery=False,
    )

    def create(self, _config):
        raise AssertionError("不支持工具调用的适配器不应创建客户端")


def test_default_registry_exposes_stable_protocol_and_capabilities():
    registry = ProviderRegistry((ChatCompletionsAdapter(),))

    assert registry.options() == ((CHAT_COMPLETIONS_PROTOCOL, "Chat Completions（兼容）"),)
    assert registry.capabilities(CHAT_COMPLETIONS_PROTOCOL) == ProviderCapabilities()
    provider = registry.create(ProviderConfig("https://example.com/v1", "model"))
    assert provider.capabilities.tool_calls


def test_registry_rejects_unknown_duplicate_and_agent_incompatible_protocols():
    registry = ProviderRegistry((LimitedAdapter(),))

    with pytest.raises(ValueError, match="不支持工具调用"):
        registry.create_agent(ProviderConfig("https://example.com/v1", "model", protocol="limited"))
    with pytest.raises(ValueError, match="不支持的模型接口协议"):
        registry.adapter("missing")
    with pytest.raises(ValueError, match="重复注册"):
        registry.register(LimitedAdapter())


def test_registry_capability_validation_does_not_create_client():
    class Adapter(LimitedAdapter):
        protocol = "tool-capable"
        capabilities = ProviderCapabilities()

        def create(self, _config):
            raise AssertionError("纯能力校验不应创建客户端")

    registry = ProviderRegistry((Adapter(),))
    assert registry.require_agent("tool-capable").protocol == "tool-capable"


def test_native_adapter_can_use_base_url_without_chat_completions_path():
    created = []

    class NativeAdapter:
        protocol = "vendor_native"
        display_name = "厂商原生协议"
        capabilities = ProviderCapabilities()

        def create(self, config):
            created.append(config.validate().path)
            return object()

    config = ProviderConfig("https://example.com/native/messages", "model", protocol="vendor_native")
    provider = ProviderRegistry((ChatCompletionsAdapter(), NativeAdapter())).create(config)

    assert provider is not None
    assert created == ["/native/messages"]
    assert config.endpoint()[3] == "/native/messages/chat/completions"


def test_agent_client_negotiates_streaming_tool_capability_before_creation():
    received = []

    class Adapter:
        protocol = "json_tools"
        display_name = "仅 JSON 工具协议"
        capabilities = ProviderCapabilities(streaming_text=True, streaming_tool_calls=False)

        def create(self, config):
            received.append(config)
            return object()

    config = ProviderConfig("https://example.com/native", "model", stream=True, protocol="json_tools")
    ProviderRegistry((Adapter(),)).create_agent(config)

    assert config.stream is True
    assert received[0].stream is False
