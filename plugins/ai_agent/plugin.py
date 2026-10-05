"""AI Agent 插件生命周期入口，宿主仅需提供 WorkspaceHost。"""

from ide_api import WorkspaceHost
from plugins.ai_agent.external_tools import ExternalToolRegistry
from plugins.ai_agent.web_panel import AgentWebPanel


class AgentPlugin:
    def __init__(self, host: WorkspaceHost):
        self.host = host
        self.external_tools = ExternalToolRegistry()
        self.panel: AgentWebPanel | None = None

    def register_external_server(self, server, invoker) -> None:
        """由宿主显式注册已审阅的外部工具，不从项目文件自动发现。"""
        self.external_tools.register(server, invoker)

    def widget(self, parent=None) -> AgentWebPanel:
        if self.panel is None:
            self.panel = AgentWebPanel(self.host, parent, external_registry=self.external_tools)
        return self.panel

    def shutdown(self) -> None:
        if self.panel is not None:
            self.panel.shutdown()
            self.panel.deleteLater()
            self.panel = None
