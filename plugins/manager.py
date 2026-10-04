"""显式注册和延迟加载系统插件，不执行项目目录中的任意插件代码。"""

from dataclasses import dataclass
from importlib import import_module
from typing import Any

from ide_api import API_VERSION, WorkspaceHost


@dataclass(frozen=True)
class PluginDescriptor:
    id: str
    title: str
    entry_point: str
    api_version: int = API_VERSION


AI_AGENT = PluginDescriptor("ai_agent", "AI Agent", "plugins.ai_agent.plugin:AgentPlugin")


class PluginManager:
    def __init__(self, host: WorkspaceHost):
        self.host = host
        self._loaded: dict[str, Any] = {}

    def load(self, descriptor: PluginDescriptor):
        if descriptor.api_version != API_VERSION:
            raise ValueError(f"插件接口版本不兼容：{descriptor.title}")
        if descriptor.id not in self._loaded:
            module, name = descriptor.entry_point.split(":", 1)
            factory = getattr(import_module(module), name)
            self._loaded[descriptor.id] = factory(self.host)
        return self._loaded[descriptor.id]

    def unload(self, plugin_id: str) -> None:
        plugin = self._loaded.pop(plugin_id, None)
        if plugin is not None:
            plugin.shutdown()

    def shutdown(self) -> None:
        for plugin_id in tuple(self._loaded):
            self.unload(plugin_id)
