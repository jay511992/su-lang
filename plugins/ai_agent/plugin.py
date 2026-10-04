"""AI Agent 插件生命周期入口，宿主仅需提供 WorkspaceHost。"""

from ide_api import WorkspaceHost
from plugins.ai_agent.web_panel import AgentWebPanel


class AgentPlugin:
    def __init__(self, host: WorkspaceHost):
        self.host = host
        self.panel: AgentWebPanel | None = None

    def widget(self, parent=None) -> AgentWebPanel:
        if self.panel is None:
            self.panel = AgentWebPanel(self.host, parent)
        return self.panel

    def shutdown(self) -> None:
        if self.panel is not None:
            self.panel.shutdown()
            self.panel.deleteLater()
            self.panel = None
