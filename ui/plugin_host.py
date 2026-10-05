"""把主窗口用例适配为插件宿主，插件本身不依赖主窗口或表格实现。"""

from ide_api import ChangeReview, ChangeSet, SourceWorkspace
from modules.core_syntax import CORE_SYNTAX
from modules.flow_commands import FLOW_COMMAND_REGISTRY
from plugins.ai_agent.settings import AgentSettings
from plugins.ai_agent.skills import SkillPackageManager
from services.agent_build import AgentBuildChecker
from services.source_workspace import (
    SourceWorkspaceService,
    apply_source_changes,
    load_project_instructions,
    review_source_changes,
)


class IdePluginHost:
    def __init__(self, window):
        self._window = window

    def project_key(self) -> str:
        window = self._window
        if not window.has_open_project:
            return ""
        return f"{window.document.program.id}:{id(window.document)}"

    def session_key(self) -> str:
        window = self._window
        if not window.has_open_project or window.document.path is None:
            return ""
        return f"{window.document.program.id}:{str(window.document.path.resolve()).casefold()}"

    def capture_workspace(self) -> SourceWorkspace:
        window = self._window
        if not window.has_open_project:
            raise ValueError("请先打开或创建项目")
        # 活动单元格可能尚未失焦，先统一提交草稿，再取源码快照。
        window.sync_all_pages(force=True)
        page = window.current_table_code_page()
        active_file_id = page.code_file_id if page is not None else ""
        help_lines = [f"{item.category} | {item.signature} | {item.description}" for item in CORE_SYNTAX]
        for spec in FLOW_COMMAND_REGISTRY.all():
            tail = FLOW_COMMAND_REGISTRY.by_key(spec.pair_key)
            if spec.starts_block and tail is not None:
                help_lines.append(f"流程配对 | {spec.source_name} → {tail.source_name}")
        for entries in window.syntax_registry.entries.values():
            for entry in entries:
                help_lines.append(f"{entry.category} | {entry.name} | {entry.description.replace(chr(10), ' ')}")
        instructions = (
            *load_project_instructions(window.document.path),
            *SkillPackageManager(AgentSettings().skill_directory).project_instructions(window.document.path),
        )
        build_checker = None
        if window.document.path is not None:
            build_checker = AgentBuildChecker(window.build_service, window.document.path.parent)
        return SourceWorkspaceService(
            window.document, active_file_id, "\n".join(help_lines), instructions, build_checker,
        )

    def review_changes(self, changes: ChangeSet,
                       selected_hunks: tuple[str, ...] | None = None) -> ChangeReview:
        window = self._window
        if not window.has_open_project:
            raise ValueError("项目已关闭")
        if window._execution_active():
            raise ValueError("请等待构建或调试结束后审阅源码变更")
        window.sync_all_pages(force=True)
        return review_source_changes(window.document, changes, selected_hunks)

    def apply_changes(self, changes: ChangeSet,
                      selected_hunks: tuple[str, ...] | None = None) -> bool:
        window = self._window
        if not window.has_open_project:
            raise ValueError("项目已关闭")
        if window._execution_active():
            raise ValueError("请等待构建或调试结束后应用源码变更")
        window.sync_all_pages(force=True)
        changed = apply_source_changes(window.document, changes, selected_hunks)
        if changed:
            window._on_document_changed()
            if changes.changes:
                first = changes.changes[0]
                target = next((item for item in window.document.program.code_files
                               if item.relative_path == first.path), None)
                if target is not None:
                    window.open_code_file(target.id, show_all=True)
                    page = window.current_table_code_page()
                    if page is not None:
                        page.set_mode("table")
            window.statusBar().showMessage("Agent 易代码已应用并渲染为表格，可使用撤销恢复", 6000)
        return changed
