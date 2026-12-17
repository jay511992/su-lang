from __future__ import annotations

import inspect
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QStyle,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from compiler import BuildConfiguration
from compiler.environment import ide_application_root
from debug.breakpoints import BreakpointManager
from debug.session import DebugSession, DebugState
from debug.source_map import SourceMap
from model import project_metadata
from model.ast import Assembly, Parameter, Program, TypeDefinition, Variable
from model.dll_commands import dll_signatures
from model.editor_settings import EditorSettings
from model.reference_kinds import MODULE_CATEGORY, SUPPORT_LIBRARY_CATEGORY, reference_category
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowForm
from modules.core_syntax import syntax_by_name
from modules.loader import ModuleLoader
from modules.manifest import ModuleManifest
from modules.syntax_registry import build_syntax_registry
from project_formats import SOURCE_SUFFIX
from services.build_service import BuildService
from services.debug_service import DebugService
from services.project_service import ProjectService
from state.form_editor import FormEditor
from state.structure_editor import AssemblyEditor, SubroutineEditor, TypeDefinitionEditor
from storage.editor_settings import EditorSettingsStore
from storage.project_assets import (
    IMAGE_FILE_FILTER,
    copy_into_resources,
    relative_resource_path,
)
from storage.recent_projects import RecentProjects
from storage.source_identity import visible_value
from ui import themes
from ui.build_mixin import BuildMixin, _BuildWorker
from ui.call_property_editor import CallPropertyTarget
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.constant_table_page import ConstantTablePage
from ui.debug_mixin import DebugMixin
from ui.declaration_file_page import DeclarationFilePage
from ui.dll_declaration_page import DllDeclarationPage
from ui.form_designer import FormDesignerPage
from ui.icons import SolutionIcons
from ui.inline_parameters import ParameterField, call_expression_at
from ui.menu_actions import add_menu_groups
from ui.module_code_view_dialog import ModuleCodeViewDialog
from ui.module_reference_mixin import ModuleReferenceMixin
from ui.new_code_file_dialog import NewCodeFileDialog
from ui.options_dialog import EditorOptionsDialog
from ui.panels import NODE_ROLE, OutputPanel, ProjectPanel, PropertyPanel, SupportLibraryPage
from ui.process_runner import ProcessRunner
from ui.project_lifecycle import ProjectLifecycleMixin
from ui.resource_editor import ResourceEditorPage
from ui.solution_tree import named_project_references
from ui.source_line_map import FlowDisplayMode
from ui.startup_page import StartupPage
from ui.table_code_page import TableCodePage
from ui.table_view import StructureTableView
from ui.text_ranges import mapped_character_column, qt_character_offset
from ui.toolbar_controls import ToolbarComboBox


class MainWindow(QMainWindow, BuildMixin, DebugMixin, ProjectLifecycleMixin, ModuleReferenceMixin):
    """IDE 主窗口，只负责 Qt 编排并把业务操作转交给服务和文档。"""

    DEFAULT_WINDOW_WIDTH = 1400
    DEFAULT_WINDOW_HEIGHT = 900
    MIN_WINDOW_WIDTH = 960
    MIN_WINDOW_HEIGHT = 580
    DEFAULT_PROJECT_DOCK_WIDTH = 250
    DEFAULT_PROPERTY_DOCK_WIDTH = 220
    DEFAULT_OUTPUT_DOCK_HEIGHT = 165
    MIN_PROJECT_DOCK_WIDTH = 210
    MIN_PROPERTY_DOCK_WIDTH = 190
    MIN_OUTPUT_DOCK_HEIGHT = 140

    _pending_debug_configuration: BuildConfiguration | None
    _pending_debug_source_map: SourceMap | None
    _build_worker: _BuildWorker | None
    _last_run_request: tuple[list[list[str]], Path, dict[str, str]] | None
    debug_session: DebugSession | None
    _module_registry_bootstrap_root: Path | None

    def __init__(self, project_root: Path | None = None):
        super().__init__()
        self.project_service = ProjectService()
        self.build_service = BuildService()
        self._startup_document = self.project_service.create(Program(name=""))
        self.document = self._startup_document
        self.module_loader = ModuleLoader()
        self._module_registry_bootstrap_root = project_root.resolve() if project_root is not None else None
        self._module_registry_directories: tuple[Path, ...] = ()
        bootstrap_directories = self.module_loader.default_directories(
            project_root=project_root,
            application_root=ide_application_root(),
        )
        self._module_registry_directories = tuple(
            path.resolve() for path in bootstrap_directories if path.is_dir()
        )
        self.module_registry = self.module_loader.discover(
            self._module_registry_directories
        )
        self.syntax_registry = build_syntax_registry(self.module_registry, ())
        self.build_configuration = self.document.get_build_configuration()
        self.current_file: Path | None = None
        self._syncing_page = False
        self._workspace_location_history: list[QWidget] = []
        self._current_workspace_location: QWidget | None = None
        self._restoring_workspace_location = False
        self.process_runner = ProcessRunner(self)
        self.debug_service = DebugService(self.build_service, process_runner=self.process_runner)
        self._process_kind = ""
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._pending_debug_configuration = None
        self._pending_debug_source_map = None
        self._build_worker = None
        self._build_task_active = False
        self._launch_after_build = False
        self._start_debug_after_build = False
        self._startup_dock_visibility: dict[QDockWidget, bool] | None = None
        self._last_run_request: tuple[list[list[str]], Path, dict[str, str]] | None = None
        self.breakpoints = BreakpointManager()
        self.debug_session = None
        self.debug_source_map = self.debug_service.source_map
        self._gdb_breakpoint_numbers = self.debug_service.breakpoint_numbers
        self.debug_poll_timer = QTimer(self)
        self.debug_poll_timer.setInterval(80)
        self.debug_poll_timer.timeout.connect(self._poll_debug_events)
        self.autosave_timer = QTimer(self)
        self.autosave_timer.setInterval(self.build_configuration.autosave_interval * 1000)
        self.autosave_timer.timeout.connect(self._autosave_document)
        self.autosave_timer.start()
        self.recent_projects = RecentProjects()
        self.editor_settings_store = EditorSettingsStore()
        self.editor_settings = self.editor_settings_store.load()
        self.theme_id = themes.load_theme_id()
        themes.set_current_semantic(self.theme_id)
        self.process_runner.active_changed.connect(lambda _active: self._update_debug_actions())
        self.process_runner.command_started.connect(self._on_process_command)
        self.process_runner.output.connect(self._on_process_output)
        self.process_runner.diagnostic.connect(lambda code, message: self.output_message(f"[{code}] {message}"))
        self.process_runner.finished.connect(self._on_process_finished)
        self._updating_build_controls = False
        self.setObjectName("MainWindow")
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.setWindowTitle("SuLang IDE · 速语言转 C++ - 未打开项目")
        self.resize(self.DEFAULT_WINDOW_WIDTH, self.DEFAULT_WINDOW_HEIGHT)
        self.setMinimumSize(self.MIN_WINDOW_WIDTH, self.MIN_WINDOW_HEIGHT)
        self.setDockNestingEnabled(True)
        self.setStatusBar(QStatusBar())
        self._create_workspace()
        self._create_status_widgets()
        self._create_actions()
        self._create_toolbar()
        self._create_menus()
        self._apply_style()
        self.reset_layout()
        self.show_startup_page()
        self._update_window_title()
        self.statusBar().showMessage("就绪", 3000)

    @property
    def has_open_project(self) -> bool:
        return self.document is not self._startup_document

    def _create_workspace(self):
        self.code_tabs = QTabWidget()
        self.code_tabs.setObjectName("CodeTabs")
        self.code_tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.code_tabs.setTabsClosable(True)
        self.code_tabs.setMovable(True)
        self.code_tabs.setDocumentMode(True)
        self.code_tabs.setUsesScrollButtons(True)
        self.code_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.code_tabs.setIconSize(QSize(14, 14))
        self._code_tab_icons = SolutionIcons()
        self.empty_editor = self._make_empty_editor()
        self.editor_stack = QStackedWidget()
        self.editor_stack.setMinimumWidth(400)
        self.startup_page = StartupPage(self.recent_projects, self)
        self.startup_page.open_project_requested.connect(self.open_project_path)
        self.startup_page.new_project_requested.connect(self.new_project_from_template)
        self.startup_page.check_environment_requested.connect(self.detect_build_environment)
        self.code_tabs.currentChanged.connect(self.on_code_tab_changed)
        self.code_tabs.tabCloseRequested.connect(self.close_code_tab)
        self.editor_stack.addWidget(self.empty_editor)
        self.editor_stack.addWidget(self.startup_page)
        self.editor_stack.addWidget(self.code_tabs)
        self.editor_stack.currentChanged.connect(lambda _index: self._update_debug_actions())
        self.support_library_page = SupportLibraryPage(self.module_registry, self)
        self.support_library_page.add_to_project_requested.connect(self.add_support_library)
        self.support_library_page.edit_module_requested.connect(self.edit_sulang_module)
        self.support_library_page.open_module_requested.connect(self.open_sulang_module_directory)
        self.support_library_page.set_project_state(False, {})
        self._support_library_tab_index = -1
        self._ensure_support_library_tab()
        self.home_tab_button = QToolButton(self.code_tabs)
        self.home_tab_button.setObjectName("HomeTabButton")
        self.home_tab_button.setAutoRaise(True)
        self.home_tab_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon))
        self.home_tab_button.setIconSize(QSize(14, 14))
        self.home_tab_button.setToolTip("首页")
        self.home_tab_button.setAccessibleName("首页")
        self.home_tab_button.clicked.connect(self.show_startup_page)
        self.code_tabs.setCornerWidget(self.home_tab_button, Qt.Corner.BottomLeftCorner)
        self.setCentralWidget(self.editor_stack)

        self.project_panel = ProjectPanel()
        self.project_tree = self.project_panel.tree
        self.left_tabs = self.project_panel.tabs
        self.library_tree = self.project_panel.library_tree
        self.project_panel.set_support_libraries(
            self.module_registry.modules.values(),
            self.module_registry.component_definitions.values(),
            self.module_registry.component_event_definitions,
        )
        self.project_panel.support_library_selected.connect(self._show_support_library)
        self.project_panel.support_library_enabled_changed.connect(
            self.set_support_library_enabled
        )
        self.project_panel.core_syntax_selected.connect(self._show_core_syntax)
        self.project_panel.node_selected.connect(self._on_node_selected)
        self.project_panel.node_activated.connect(self._on_node_activated)
        self.project_panel.context_node_selected.connect(self._on_context_node_selected)
        self.project_panel.node_action_requested.connect(self._on_project_node_action)
        self.project_panel.locate_current_requested.connect(self.locate_current_code_file)
        self.project_dock = self._make_dock("项目", "ProjectDock", self.project_panel)

        self.property_panel = PropertyPanel()
        self.property_panel.form_property_changed.connect(self._on_form_property_changed)
        self.property_panel.form_target_selected.connect(self._on_property_form_target_selected)
        self.property_panel.form_image_pick_requested.connect(
            self._on_form_image_pick_requested
        )
        self.property_panel.form_event_handler_requested.connect(
            self._create_component_event_handler
        )
        self.property_panel.call_argument_changed.connect(self._on_call_argument_changed)
        self.property_dock = self._make_dock("属性", "PropertyDock", self.property_panel)

        self.output_panel = OutputPanel()
        self._diagnostic_source_map = SourceMap()
        self.output_panel.errors.set_location_resolver(self._resolve_diagnostic_location)
        for page in (self.output_panel.errors, self.output_panel.output):
            page.location_position_activated.connect(self._open_diagnostic_location)
        self.output_panel.breakpoints.breakpoint_activated.connect(self._navigate_to_breakpoint)
        self.bottom_tabs = self.output_panel.tabs
        self.output = self.output_panel.output
        self.bottom_dock = self._make_dock("输出", "OutputDock", self.output_panel)
        self.output_dock = self.bottom_dock
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)

        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.refresh_project_tree()

    def _resolve_diagnostic_location(self, generated_file: str, line: int) -> tuple[str, int] | None:
        entry = self._diagnostic_source_map.by_generated(generated_file, line)
        if entry is None:
            return None
        code_file = self.document.program.find_code_file(entry.source_file_id)
        return (code_file.relative_path if code_file is not None else entry.source_file_id, entry.source_line)

    def _validation_source_cache(self) -> tuple[dict[str, dict[str, tuple[int, int]]], dict[str, list[str]]]:
        """按当前程序快照缓存源码行号与行文本。

        一次预检可能产生数百条问题，逐条序列化整个源码文件会让调试按钮
        阻塞数分钟；程序对象在每次提交后都会替换，用对象身份即可安全失效。
        """
        program = self.document.program
        if getattr(self, "_validation_source_cache_program", None) is not program:
            self._validation_source_cache_program = program
            self._validation_line_ranges: dict[str, dict[str, tuple[int, int]]] = {}
            self._validation_source_lines: dict[str, list[str]] = {}
        return self._validation_line_ranges, self._validation_source_lines

    def _project_validation_errors(self, *, reuse_call_checks: bool = False) -> list[str]:
        """返回当前项目可直接展示的预检错误。

        模块引用引入的程序集属于外部依赖，模块内部调用诊断不进入当前
        项目错误列表；同时限制单次展示数量，避免数百条问题把界面拖住。
        """
        issues = [
            issue for issue in self._run_project_validation(reuse_call_checks=reuse_call_checks)
            if getattr(issue, "level", "error") == "error"
        ]
        limit = 80
        messages = [self._format_validation_issue(issue) for issue in issues[:limit]]
        if len(issues) > limit:
            messages.append(f"另有 {len(issues) - limit} 个问题未列出。")
        return messages

    def _run_project_validation(self, *, reuse_call_checks: bool):
        """构建和调试复用同一份调用预检，构建时仍核对刷新后的支持库。"""
        validate = self.document.validate
        try:
            parameters = inspect.signature(validate).parameters
        except (TypeError, ValueError):
            return validate()
        if reuse_call_checks and "validate_calls" in parameters:
            issues = validate(validate_calls=False)
            return [*issues, *self.build_service.validate_calls(self.document.program, self._project_root())]
        if "excluded_call_assembly_ids" not in parameters:
            return validate()
        mapping = self.document.program.metadata.get("module_assembly_ids")
        excluded: set[str] = set()
        if isinstance(mapping, dict):
            for values in mapping.values():
                if isinstance(values, list):
                    excluded.update(item for item in values if isinstance(item, str))
        return validate(excluded_call_assembly_ids=excluded)

    def _format_validation_issue(self, issue) -> str:
        """把模型校验问题补齐为错误列表可识别的源码位置。"""
        message = str(getattr(issue, "message", issue))
        # 模型校验用 node_id，调用预检用 statement_id；两种问题都要能
        # 映射回源码，否则构建错误列表会出现“文件”列为空、无法双击。
        node_id = str(
            getattr(issue, "node_id", "")
            or getattr(issue, "statement_id", "")
        )
        column = getattr(issue, "column", None)
        source_text = ""
        if node_id:
            found_subroutine = self.document.program.find_subroutine(node_id)
            if found_subroutine is None:
                found_subroutine = next(
                    (
                        (assembly, subroutine)
                        for assembly in self.document.program.assemblies
                        for subroutine in assembly.subroutines
                        if any(statement.id == node_id for statement in subroutine.statements)
                    ),
                    None,
                )
            if found_subroutine is not None:
                _, owner = found_subroutine
                code_file = self.document.code_file_for_node(owner.id)
                if code_file is not None:
                    # 表格模式的编号会隐藏流程尾部等不可见行，优先从已打开
                    # 的结构化页面读取最终显示行号，避免退回易源码物理行号。
                    local_line = 1
                    for statement in owner.statements:
                        if statement.id == node_id:
                            source_text = statement.text
                            break
                        # 表格正文按语句显示，一条语句对应一行；不能使用
                        # 易源码序列化后的物理行数，否则多行展开会把表格行号推大。
                        local_line += 1
                    for index in range(self.code_tabs.count()):
                        page = self.code_tabs.widget(index)
                        structured = getattr(page, "structured", None)
                        block = getattr(structured, "blocks", {}).get(owner.id) if structured is not None else None
                        if block is not None:
                            column_text = ""
                            if column is not None:
                                text_block = block.body.document().findBlockByNumber(local_line - 1)
                                display_column = mapped_character_column(source_text, text_block.text(), column)
                                column_text = f":{display_column}"
                            return f"{code_file.relative_path}:{block.body.display_line_number(local_line - 1)}{column_text}: {message}"
            line_ranges_cache, source_lines_cache = self._validation_source_cache()
            target_files = []
            owner_file = self.document.code_file_for_node(node_id)
            if owner_file is not None:
                target_files.append(owner_file)
            target_files.extend(
                item for item in self.document.program.code_files if item is not owner_file
            )
            for code_file in target_files:
                ranges = line_ranges_cache.get(code_file.id)
                if ranges is None:
                    ranges = self.document.get_statement_line_ranges(code_file.id)
                    line_ranges_cache[code_file.id] = ranges
                source_range = ranges.get(node_id)
                if source_range is not None:
                    column_text = ""
                    if column is not None:
                        line_text = source_text
                        if not line_text:
                            source_lines = source_lines_cache.get(code_file.id)
                            if source_lines is None:
                                source_lines = self.document.read_code_file_source(code_file.id).splitlines()
                                source_lines_cache[code_file.id] = source_lines
                            line_text = source_lines[source_range[0] - 1]
                        display_column = mapped_character_column(source_text, line_text, column)
                        column_text = f":{display_column}"
                    return f"{code_file.relative_path}:{source_range[0]}{column_text}: {message}"
        return message

    def _make_empty_editor(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("EmptyEditor")
        layout = QVBoxLayout(panel)
        layout.addStretch(1)
        title = QLabel("开始编写代码")
        title.setObjectName("EmptyTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("从左侧工作夹打开子程序，或新建一个子程序。")
        hint.setObjectName("MutedLabel")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        create_button = QPushButton("新建子程序    Ctrl+Shift+N")
        create_button.setObjectName("PrimaryButton")
        create_button.clicked.connect(self.new_subroutine)
        layout.addWidget(title)
        layout.addSpacing(6)
        layout.addWidget(hint)
        layout.addSpacing(18)
        layout.addWidget(create_button, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return panel

    def _make_dock(self, title: str, name: str, widget: QWidget) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setWidget(widget)
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        return dock

    def _create_status_widgets(self) -> None:
        self.debug_status = QLabel("调试就绪")
        self.debug_status.setObjectName("RuntimeLabel")
        self.debug_status.setToolTip("不调试运行可用；断点和单步需要原生调试适配器")
        self.document_status = QLabel("未保存到文件")
        self.cursor_status = QLabel("未打开代码页")
        self.encoding_status = QLabel("UTF-8")
        self.runtime_status = QLabel(f"Python {sys.version_info.major}.{sys.version_info.minor}")
        for label in (self.debug_status, self.document_status, self.cursor_status, self.encoding_status, self.runtime_status):
            self.statusBar().addPermanentWidget(label)

    def reset_layout(self) -> None:
        self._startup_dock_visibility = None
        self.project_dock.setMinimumWidth(self.MIN_PROJECT_DOCK_WIDTH)
        self.property_dock.setMinimumWidth(self.MIN_PROPERTY_DOCK_WIDTH)
        self.bottom_dock.setMinimumHeight(self.MIN_OUTPUT_DOCK_HEIGHT)
        for dock, area in (
            (self.project_dock, Qt.DockWidgetArea.LeftDockWidgetArea),
            (self.property_dock, Qt.DockWidgetArea.RightDockWidgetArea),
            (self.bottom_dock, Qt.DockWidgetArea.BottomDockWidgetArea),
        ):
            dock.setFloating(False)
            self.removeDockWidget(dock)
            self.addDockWidget(area, dock)
            dock.show()
        self.resizeDocks(
            [self.project_dock, self.property_dock],
            [self.DEFAULT_PROJECT_DOCK_WIDTH, self.DEFAULT_PROPERTY_DOCK_WIDTH],
            Qt.Orientation.Horizontal,
        )
        self.resizeDocks(
            [self.bottom_dock],
            [self.DEFAULT_OUTPUT_DOCK_HEIGHT],
            Qt.Orientation.Vertical,
        )
        self.bottom_dock.show()
        self.left_tabs.setCurrentIndex(0)
        self.toolbar.show()
        self.debug_toolbar.show()
        if self.editor_stack.currentWidget() is self.startup_page and not self.has_open_project:
            self._hide_workspace_panels_for_startup()

    def _hide_workspace_panels_for_startup(self) -> None:
        """未打开项目时保留支持库入口，并隐藏项目属性和输出面板。"""
        if self._startup_dock_visibility is None:
            self._startup_dock_visibility = {
                dock: not dock.isHidden()
                for dock in (self.project_dock, self.property_dock, self.bottom_dock)
            }
        self.project_panel.show_project()
        self.project_dock.show()
        self.property_dock.hide()
        self.bottom_dock.show()

    def _restore_workspace_panels(self) -> None:
        """进入项目后恢复显示启动页前的停靠面板状态。"""
        if self._startup_dock_visibility is None:
            return
        visibility = self._startup_dock_visibility
        self._startup_dock_visibility = None
        for dock, visible in visibility.items():
            dock.setVisible(visible)

    def refresh_project_tree(self, *, skip_page: TableCodePage | None = None, refresh_pages: bool = True):
        self.build_configuration = self._effective_build_configuration()
        if self.has_open_project:
            self.project_panel.refresh(self.document.program, self.build_configuration)
        else:
            self.project_panel.clear_project()
        self.breakpoints = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        if refresh_pages:
            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if (
                    isinstance(page, TableCodePage)
                    and page.document is self.document
                    and page is not skip_page
                ):
                    page.refresh_navigation()
            self._refresh_breakpoint_markers()
            self._refresh_properties()
        self._sync_build_controls()

    def _refresh_properties(self) -> None:
        if not self.has_open_project:
            self.property_panel.selection = None
            self.property_panel.display("未打开项目", [])
            self.property_panel.set_pending(False)
            return
        selection = self.property_panel.selection
        if selection:
            self.property_panel.show_node(self.document.program, *selection)
        else:
            self.property_panel.show_node(self.document.program, "program", self.document.program.id)
        designer = self.current_form_designer()
        if designer is not None:
            kind = "form_component" if designer.selected_component_id else "form"
            node_id = designer.selected_component_id or designer.form_id
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(False)
            return
        page = self.current_page()
        if page and self.property_panel.selection == ("subroutine", page.subroutine_id):
            self.property_panel.set_pending(page.has_pending)

    def _create_actions(self):
        standard = QKeySequence.StandardKey
        self.new_action = self._action("新建项目", self.new_project, standard.New)
        self.open_action = self._action("打开项目…", self.open_project, standard.Open)
        self.save_action = self._action("保存", self.save_project, standard.Save)
        self.save_as_action = self._action("另存为…", self.save_as_project, "Ctrl+Shift+S")
        self.save_source_action = self._action("导出源码…", self.save_source_file)
        self.exit_action = self._action("退出", self.close, standard.Quit)
        self.undo_action = self._action("撤销", self.undo_current, standard.Undo)
        self.redo_action = self._action("重做", self.redo_current, "Ctrl+Y")
        self.cut_action = self._action("剪切", self.cut_current, standard.Cut)
        self.copy_action = self._action("复制", self.copy_current, standard.Copy)
        self.paste_action = self._action("粘贴", self.paste_current, standard.Paste)
        self.rename_action = self._action("重命名标识符", self.rename_current, "Ctrl+R")
        self.format_action = self._action("格式化代码", self.format_current, "Ctrl+K, Ctrl+F")
        self.run_action = self._action("启动调试", self.run_project, "F5")
        self.start_without_debug_action = self._action("开始执行（不调试）", self.start_without_debug, "Ctrl+F5")
        self.check_action = self._action("检查项目", self.check_project, "Ctrl+Alt+F7")
        self.export_cpp_action = self._action("导出 C++ 项目…", self.export_cpp_project)
        self.build_action = self._action("编译", self.build_cpp_project, "Ctrl+Shift+B")
        self.rebuild_action = self._action("重新构建", lambda: self.build_cpp_project("rebuild"))
        self.clean_action = self._action("清理构建", lambda: self.build_cpp_project("clean"))
        self.cancel_build_action = self._action("取消构建", self.stop_project)
        self.restart_debug_action = self._action("重新启动", self.restart_debug, "Ctrl+Shift+F5")
        self.continue_debug_action = self._action("继续", self.continue_debug, "F5")
        self.break_debug_action = self._action("中断调试", self.break_debug)
        self.stop_action = self._action("停止", self.stop_project, "Shift+F5")
        self.stop_action.setEnabled(False)
        self.step_over_action = self._action("单步跳过", lambda: self.debug_step("单步跳过"), "F10")
        self.step_into_action = self._action("单步执行", lambda: self.debug_step("单步执行"), "F11")
        self.step_out_action = self._action("跳出函数", lambda: self.debug_step("跳出函数"), "Shift+F11")
        self.breakpoint_action = self._action("切换断点", self.toggle_current_breakpoint, "F9")
        self.remove_breakpoints_action = self._action("删除所有断点", self.remove_all_breakpoints, "Ctrl+Shift+F9")
        self.environment_action = self._action("项目环境…", self.configure_build_environment, "Alt+Enter")
        self.detect_environment_action = self._action("检测开发环境", self.detect_build_environment)
        self.options_action = self._action("选项…", self.show_options)
        self.show_call_stack_action = self._action("调用表", lambda: self.show_output_tab("调用表"))
        self.show_variables_action = self._action("变量表", lambda: self.show_output_tab("变量表"))
        self.show_breakpoints_action = self._action("断点", lambda: self.show_output_tab("断点"), "Ctrl+Alt+B")
        self.evaluate_action = self._action("求值表达式…", self.evaluate_debug_expression)
        self.set_value_action = self._action("修改变量值…", self.set_debug_value)
        self.show_errors_action = self._action("错误列表", lambda: self.show_output_tab("错误列表"))
        self.new_form_action = self._action("新建窗口", self.new_form)
        self.new_page_action = self._action("新建子程序", self.new_subroutine, "Ctrl+Shift+N")
        self.new_file_action = self._action("新建代码文件", self.new_code_file, "Ctrl+Alt+N")
        self.new_class_action = self._action("新建类", lambda: self.new_code_file(is_class=True))
        self.add_reference_action = self._action(
            "添加引用…", lambda: self.add_module_reference(), "Ctrl+Alt+R"
        )
        self.import_e_module_action = self._action(
            "从易模块解包并引用…", self.import_e_module
        )
        self.close_page_action = self._action("关闭当前标签", self.close_current_page, "Ctrl+W")
        self.startup_action = self._action("启动页", self.show_startup_page, "Ctrl+Alt+Home")
        self.next_page_action = self._action("下一个标签", lambda: self.cycle_page(1), "Ctrl+Tab")
        self.previous_page_action = self._action("上一个标签", lambda: self.cycle_page(-1), "Ctrl+Shift+Tab")
        self.agent_action = self._action("AI Agent", self.show_agent, "Ctrl+Alt+A")
        self.about_action = self._action("关于", self.show_about)
        self.project_panel_action = self.project_dock.toggleViewAction()
        self.project_panel_action.setShortcut("Ctrl+B")
        self.property_panel_action = self.property_dock.toggleViewAction()
        self.property_panel_action.setShortcut("Ctrl+Shift+F")
        self.bottom_panel_action = self.bottom_dock.toggleViewAction()
        self.bottom_panel_action.setShortcut("Ctrl+`")
        self.reset_layout_action = self._action("恢复默认布局", self.reset_layout)
        self._action_icons = SolutionIcons()
        self._action_icon_names = {
            self.new_action: "program", self.open_action: "source_folder",
            self.save_action: "save", self.save_as_action: "save_as",
            self.save_source_action: "export", self.export_cpp_action: "export", self.exit_action: "exit",
            self.rename_action: "rename", self.format_action: "format",
            self.project_panel_action: "program", self.property_panel_action: "settings",
            self.bottom_panel_action: "terminal", self.show_errors_action: "warning_list",
            self.startup_action: "home", self.agent_action: "agent", self.reset_layout_action: "panel",
            self.new_form_action: "form", self.import_e_module_action: "library",
            self.close_page_action: "clear", self.next_page_action: "forward", self.previous_page_action: "back",
            self.evaluate_action: "watch", self.set_value_action: "rename", self.about_action: "info",
            self.cancel_build_action: "stop",
            self.undo_action: "undo", self.redo_action: "redo",
            self.cut_action: "cut", self.copy_action: "copy", self.paste_action: "paste",
            self.new_file_action: "code_file", self.new_class_action: "class",
            self.new_page_action: "subroutine", self.add_reference_action: "references_root",
            self.run_action: "run", self.start_without_debug_action: "run", self.stop_action: "stop",
            self.restart_debug_action: "restart", self.continue_debug_action: "continue", self.break_debug_action: "pause",
            self.step_over_action: "step_over", self.step_into_action: "step_into", self.step_out_action: "step_out",
            self.breakpoint_action: "breakpoint", self.remove_breakpoints_action: "breakpoint_remove_all",
            self.show_breakpoints_action: "breakpoint_list",
            self.build_action: "build", self.rebuild_action: "restart", self.clean_action: "clean",
            self.check_action: "check", self.environment_action: "settings", self.detect_environment_action: "search",
            self.options_action: "settings", self.show_call_stack_action: "assembly", self.show_variables_action: "variable",
        }
        for action in self._action_icon_names:
            action.setToolTip(f"{action.text()}  {action.shortcut().toString()}".strip())
        self.run_action.setToolTip("F5 · 使用当前配置启动调试，进度和错误显示在输出日志")
        self.continue_debug_action.setToolTip("F5 · 从当前断点或单步位置继续运行")
        self.stop_action.setToolTip("Shift+F5 · 停止当前调试、运行或构建")
        for action in (self.break_debug_action, self.step_over_action, self.step_into_action,
                       self.step_out_action):
            action.setToolTip(f"{action.text()}：需要启动调试会话")
        self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        self.remove_breakpoints_action.setToolTip("Ctrl+Shift+F9 · 删除当前工程全部断点")
        self.show_breakpoints_action.setToolTip("Ctrl+Alt+B · 打开断点列表")
        self.start_without_debug_action.setToolTip("Ctrl+F5 · 执行环境设置中的已有程序，不自动构建")

    def _refresh_action_icons(self) -> None:
        for action, icon_name in self._action_icon_names.items():
            action.setIcon(self._action_icons.icon(icon_name))
            action.setIconVisibleInMenu(True)

    def _action(
        self,
        text: str,
        callback: Callable[..., Any] | None = None,
        shortcut: QKeySequence.StandardKey | QKeySequence | str | None = None,
    ) -> QAction:
        """统一创建动作，避免构造参数与信号连接分散在菜单定义中。"""
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(shortcut)
        if callback is not None:
            action.triggered.connect(callback)
        return action

    def close_current_page(self) -> None:
        index = self.code_tabs.currentIndex()
        if index >= 0:
            self.close_code_tab(index)

    def cycle_page(self, direction: int) -> None:
        count = self.code_tabs.count()
        if count:
            self.code_tabs.setCurrentIndex((self.code_tabs.currentIndex() + direction) % count)

    def jump_to_previous_location(self) -> None:
        """按实际访问顺序回到上一个仍然打开的工作区标签。"""
        current = self.code_tabs.currentWidget()
        while self._workspace_location_history:
            target = self._workspace_location_history.pop()
            if target is current or self.code_tabs.indexOf(target) < 0:
                continue
            self._restoring_workspace_location = True
            try:
                self.code_tabs.setCurrentWidget(target)
            finally:
                self._restoring_workspace_location = False
            return

    def _create_menus(self) -> None:
        bar = self.menuBar()
        bar.setObjectName("MainMenuBar")
        bar.setNativeMenuBar(False)

        def menu(title: str, parent: QMenu | None = None) -> QMenu:
            owner = bar if parent is None else parent
            popup = owner.addMenu(title)
            popup.setObjectName("MainCommandMenu")
            return popup

        file_menu = menu("文件(&F)")
        add_menu_groups(
            file_menu, (self.new_action, self.open_action),
            (self.save_action, self.save_as_action, self.close_page_action),
            (self.save_source_action, self.export_cpp_action), (self.exit_action,),
        )
        edit_menu = menu("编辑(&E)")
        add_menu_groups(
            edit_menu, (self.undo_action, self.redo_action),
            (self.cut_action, self.copy_action, self.paste_action),
            (self.rename_action, self.format_action),
        )

        view_menu = menu("视图(&V)")
        self.toolbars_menu = menu("工具栏", view_menu)
        primary_toolbar = self.toolbar.toggleViewAction()
        debug_toolbar = self.debug_toolbar.toggleViewAction()
        self.toolbars_menu.addActions((primary_toolbar, debug_toolbar))
        panels = menu("调试窗口", view_menu)
        panels.addActions((self.show_breakpoints_action, self.show_call_stack_action, self.show_variables_action))
        tabs = menu("标签导航", view_menu)
        tabs.addActions((self.next_page_action, self.previous_page_action))
        add_menu_groups(
            view_menu,
            (self.project_panel_action, self.property_panel_action, self.bottom_panel_action, self.show_errors_action,
             panels.menuAction(), self.toolbars_menu.menuAction()),
            (self.startup_action, tabs.menuAction(), self.agent_action, self.reset_layout_action),
        )

        project_menu = menu("项目(&P)")
        add_menu_groups(
            project_menu, (self.new_file_action, self.new_class_action, self.new_page_action, self.new_form_action),
            (self.add_reference_action, self.import_e_module_action), (self.environment_action,),
        )
        build_menu = menu("构建(&B)")
        add_menu_groups(
            build_menu, (self.check_action,),
            (self.build_action, self.rebuild_action, self.clean_action, self.cancel_build_action),
        )
        debug_menu = menu("调试(&D)")
        add_menu_groups(
            debug_menu, (self.run_action, self.start_without_debug_action, self.restart_debug_action),
            (self.continue_debug_action, self.break_debug_action, self.stop_action,
             self.step_over_action, self.step_into_action, self.step_out_action),
            (self.breakpoint_action, self.remove_breakpoints_action),
            (self.evaluate_action, self.set_value_action),
        )
        add_menu_groups(menu("工具(&T)"), (self.detect_environment_action, self.options_action))
        menu("帮助(&H)").addAction(self.about_action)

        self._action_icon_names.update({
            self.toolbars_menu.menuAction(): "panel",
            panels.menuAction(): "watch",
            tabs.menuAction(): "component_tabs",
            primary_toolbar: "toolbox_list",
            debug_toolbar: "run",
        })

    def _create_toolbar(self):
        self.toolbar = QToolBar("主工具栏", self)
        self.toolbar.setObjectName("MainToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.setAllowedAreas(Qt.ToolBarArea.TopToolBarArea)
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.new_button = self._add_toolbar_menu(self.toolbar, self.new_action, (
            self.new_action, self.new_file_action, self.new_class_action, self.new_page_action, self.new_form_action,
        ))
        for action in (self.open_action, self.save_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        for action in (self.undo_action, self.redo_action):
            self.toolbar.addAction(action)
        for action in (self.cut_action, self.copy_action, self.paste_action, self.rename_action):
            self.toolbar.addAction(action)
        self.toolbar.addAction(self.format_action)
        self.toolbar.addSeparator()

        self.configuration_combo = ToolbarComboBox()
        self.configuration_combo.setObjectName("BuildConfigurationCombo")
        self.configuration_combo.addItems(BuildConfiguration.CONFIGURATIONS)
        self.configuration_combo.setToolTip("选择当前构建和调试配置")
        self.configuration_combo.setAccessibleName("活动构建配置")
        self.configuration_combo.currentTextChanged.connect(self._configuration_changed)
        self.platform_combo = ToolbarComboBox()
        self.platform_combo.setObjectName("BuildPlatformCombo")
        self.platform_combo.addItems(("32 位", "64 位"))
        self.platform_combo.setToolTip("选择目标平台")
        self.platform_combo.setAccessibleName("目标平台")
        self.platform_combo.currentTextChanged.connect(self._platform_changed)
        self.toolbar.addSeparator()

        for action in (self.build_action, self.rebuild_action, self.clean_action, self.check_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()
        for action in (self.environment_action, self.detect_environment_action):
            self.toolbar.addAction(action)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)

        self.debug_toolbar = QToolBar("调试工具栏", self)
        self.debug_toolbar.setObjectName("DebugToolbar")
        self.debug_toolbar.setMovable(False)
        self.debug_toolbar.setFloatable(False)
        self.debug_toolbar.setAllowedAreas(Qt.ToolBarArea.TopToolBarArea)
        self.debug_toolbar.setOrientation(Qt.Orientation.Horizontal)
        self.debug_toolbar.setIconSize(QSize(16, 16))
        self.debug_toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        debug_spacer = QWidget()
        debug_spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.debug_toolbar.addWidget(debug_spacer)
        self.debug_toolbar.addWidget(self.configuration_combo)
        self.debug_toolbar.addWidget(self.platform_combo)
        self.debug_toolbar.addSeparator()
        self.debug_toolbar.addAction(self.run_action)
        self.debug_toolbar.addAction(self.continue_debug_action)
        self.debug_toolbar.addAction(self.break_debug_action)
        self.debug_toolbar.addAction(self.stop_action)
        self.debug_toolbar.addAction(self.restart_debug_action)
        self.debug_toolbar.addSeparator()
        for action in (
            self.step_over_action,
            self.step_into_action,
            self.step_out_action,
        ):
            self.debug_toolbar.addAction(action)
        self.debug_toolbar.addSeparator()
        self.debug_toolbar.addAction(self.build_action)
        self.debug_toolbar.addSeparator()
        for action in (
            self.breakpoint_action,
            self.remove_breakpoints_action,
            self.show_breakpoints_action,
        ):
            self.debug_toolbar.addAction(action)
        self.run_button = self.debug_toolbar.widgetForAction(self.run_action)
        for action in (self.run_action, self.stop_action, self.build_action):
            widget = self.debug_toolbar.widgetForAction(action)
            if widget is not None:
                widget.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.debug_toolbar)
        self._sync_build_controls()
        self._update_debug_actions()

    def show_startup_page(self) -> None:
        self.editor_stack.setCurrentWidget(self.startup_page)
        if not self.has_open_project:
            self._hide_workspace_panels_for_startup()
        self.startup_page.refresh()

    def _show_support_library(
        self,
        module_id: str,
        symbol_kind: str = "library",
        symbol_name: object = "",
    ) -> None:
        """在中央编辑区域打开支持库详情，避免把复杂信息塞进右侧属性栏。"""
        manifest = self.module_registry.get(module_id)
        if manifest is None:
            self.support_library_page.show_empty()
            return
        if symbol_kind == "library":
            self.support_library_page.show_manifest(
                manifest, statistics=self.project_panel.support_library_statistics(module_id),
            )
        elif symbol_kind == "group":
            category = str(symbol_name)
            self.support_library_page.show_group(
                manifest, category, statistics=self.project_panel.support_library_statistics(module_id, category),
            )
        else:
            self.support_library_page.show_symbol(manifest, symbol_kind, symbol_name)
        self._ensure_support_library_tab()
        self.code_tabs.setCurrentWidget(self.support_library_page)
        self.editor_stack.setCurrentWidget(self.code_tabs)
        self.property_panel.display("支持库", [("名称", manifest.name), ("ID", manifest.id),
                                             ("版本", manifest.version), ("类型", manifest.kind)])

    def _open_project_reference_viewer(self, node_id: str) -> None:
        if not self.has_open_project:
            return
        reference = self._module_reference(node_id)
        category = reference_category(reference.kind, reference.module_id)
        if category == SUPPORT_LIBRARY_CATEGORY:
            self.project_dock.show()
            self.project_dock.raise_()
            if not self.project_panel.locate_support_library(reference.module_id):
                self.statusBar().showMessage(f"支持库未找到：{reference.name}", 5000)
            return
        if category != MODULE_CATEGORY:
            return
        viewer = ModuleCodeViewDialog(
            self.document.program, named_project_references(self.document.program, MODULE_CATEGORY),
            self._manifest_for_reference, self.syntax_registry, self.editor_settings, self,
        )
        viewer.open_reference(reference.id)
        viewer.setWindowModality(Qt.WindowModality.WindowModal)
        viewer.show()

    def _is_module_assembly_node(self, node_id: str) -> bool:
        """判断程序集或子程序是否来自模块引用。"""
        mapping = self.document.program.metadata.get("module_assembly_ids")
        if not isinstance(mapping, dict):
            return False
        module_ids = {
            item for values in mapping.values() if isinstance(values, list)
            for item in values if isinstance(item, str)
        }
        for assembly in self.document.program.assemblies:
            if assembly.id == node_id:
                return node_id in module_ids
            if any(routine.id == node_id for routine in assembly.subroutines):
                return assembly.id in module_ids
        return False

    def _module_name_for_assembly(self, assembly_id: str) -> str:
        """返回模块程序集所属的模块引用名称。"""
        mapping = self.document.program.metadata.get("module_assembly_ids")
        if isinstance(mapping, dict):
            for module_id, values in mapping.items():
                if isinstance(values, list) and assembly_id in values:
                    reference = next(
                        (
                            item for item in self.document.program.module_references
                            if item.module_id == module_id
                        ),
                        None,
                    )
                    if reference is not None:
                        return visible_value(reference.name)
        return "模块引用"

    def _module_name_for_constant(self, constant_id: str) -> str:
        mapping = self.document.program.metadata.get("module_constant_ids")
        if isinstance(mapping, dict):
            for module_id, values in mapping.items():
                if isinstance(values, list) and constant_id in values:
                    reference = next(
                        (
                            item for item in self.document.program.module_references
                            if item.module_id == module_id
                        ),
                        None,
                    )
                    if reference is not None:
                        return visible_value(reference.name)
        return "模块引用"

    def _show_module_assembly(self, node_id: str, *, function: bool) -> None:
        """在模块树中只展示程序集或函数声明，不打开模块源码页。"""
        found = self.document.program.find_subroutine(node_id)
        assembly: Assembly | None
        routine: Any
        if found is not None:
            assembly, routine = found
        else:
            assembly = next(
                (item for item in self.document.program.assemblies if item.id == node_id),
                None,
            )
            routine = None
        if assembly is None:
            return
        module_name = self._module_name_for_assembly(assembly.id)
        self.support_library_page.show_module_assembly(
            module_name,
            assembly,
            routine if function else None,
        )
        self._ensure_support_library_tab("模块声明")
        self.code_tabs.setCurrentWidget(self.support_library_page)
        if routine is not None and function:
            self.property_panel.display("模块函数", [
                ("所属模块", module_name),
                ("所属程序集", visible_value(assembly.name)),
                ("函数名称", visible_value(routine.name)),
                ("返回值", visible_value(routine.return_type.name)),
                ("参数数量", len(routine.parameters)),
            ])
        else:
            from model.class_symbols import class_methods

            method_count = (
                len(class_methods(self.document.program, assembly))
                if assembly.is_class else len(assembly.subroutines)
            )
            rows = [
                ("所属模块", module_name),
                ("名称", visible_value(assembly.name)),
                ("函数数量", method_count),
            ]
            if assembly.is_class and assembly.base_class:
                rows.insert(1, ("基类", visible_value(assembly.base_class)))
            self.property_panel.display(
                "类模块" if assembly.is_class else "模块程序集",
                rows,
            )

    def _show_module_constant(self, node_id: str) -> None:
        """在模块树中展示模块常量，不打开工程常量表或源码。"""
        constant = next(
            (item for item in self.document.program.constants if item.id == node_id),
            None,
        )
        if constant is None:
            return
        module_name = self._module_name_for_constant(constant.id)
        self.support_library_page.show_module_constant(module_name, constant)
        self._ensure_support_library_tab("模块声明")
        self.code_tabs.setCurrentWidget(self.support_library_page)
        self.property_panel.display("模块常量", [
            ("所属模块", module_name),
            ("常量名称", visible_value(constant.name)),
            ("引用格式", "#" + visible_value(constant.name)),
            ("值", constant.value),
        ])

    def _show_project_constants(self) -> None:
        """打开工程常量表格；模块常量只读，不进入这张表。"""
        self._open_constant_table()
        self._display_project_constants_properties()

    def _project_constants(self) -> list:
        """返回工程级常量，排除模块常量与空名称占位。"""
        mapping = self.document.program.metadata.get("module_constant_ids")
        module_ids: set[str] = set()
        if isinstance(mapping, dict):
            for values in mapping.values():
                if isinstance(values, list):
                    module_ids.update(values)
        return [
            item for item in self.document.program.constants
            if item.id not in module_ids and visible_value(item.name).strip()
        ]

    def _display_project_constants_properties(self) -> None:
        """右侧属性栏统一显示工程常量范围与公开/私有数量。"""
        constants = self._project_constants()
        self.property_panel.display("常量表", [
            ("范围", "工程常量"),
            ("常量数量", len(constants)),
            ("公开", sum(1 for item in constants if item.is_public)),
            ("私有", sum(1 for item in constants if not item.is_public)),
        ])

    def _open_constant_table(self) -> ConstantTablePage:
        """复用同一个常量表格标签，重复点击只刷新不叠加页面。"""
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, ConstantTablePage):
                page.refresh_from_document()
                self.code_tabs.setCurrentIndex(index)
                self.editor_stack.setCurrentWidget(self.code_tabs)
                return page
        page = ConstantTablePage(
            self.document,
            self,
            syntax_registry=self.syntax_registry,
            editor_settings=self.editor_settings,
        )
        page.document_changed.connect(lambda: self._on_document_changed(origin=page, refresh_navigation=False))
        page.validation_failed.connect(
            lambda message: self._on_page_validation_failed(page, message)
        )
        page.selection_changed.connect(self._on_editor_selection)
        page.cursor_changed.connect(self._update_cursor_status)
        index = self._add_code_tab(page, page.page_name, "constants_root")
        self.code_tabs.setTabToolTip(index, "工程常量表 · 双击单元格编辑")
        self.code_tabs.setCurrentIndex(index)
        self.editor_stack.setCurrentWidget(self.code_tabs)
        return page

    def _show_module_constants(self, reference_id: str) -> None:
        """打开某个模块引用的常量列表，不展开树形常量节点。"""
        reference = self._module_reference(reference_id)
        if reference is None:
            return
        mapping = self.document.program.metadata.get("module_constant_ids")
        ids = (
            mapping.get(reference.module_id, [])
            if isinstance(mapping, dict) else []
        )
        constants = [
            item for item in self.document.program.constants
            if item.id in ids and visible_value(item.name).strip()
        ]
        self.support_library_page.show_constant_list(
            constants,
            title="模块常量",
            subtitle=f"{visible_value(reference.name)} · 模块常量",
        )
        self._ensure_support_library_tab("模块常量")
        self.code_tabs.setCurrentWidget(self.support_library_page)
        self.property_panel.display("模块常量", [
            ("所属模块", visible_value(reference.name)),
            ("模块 ID", reference.module_id),
            ("常量数量", len(constants)),
            ("公开", sum(1 for item in constants if item.is_public)),
            ("私有", sum(1 for item in constants if not item.is_public)),
        ])

    def _manifest_for_reference(self, reference: Any) -> ModuleManifest | None:
        """优先从引用路径读取清单，避免注册表与项目内引用不同步。"""
        raw_path = str(reference.path or "").strip()
        if not raw_path:
            return self.module_registry.get(reference.module_id) if reference.module_id else None
        path = Path(raw_path)
        if not path.is_absolute():
            base = self.current_file.parent if self.current_file else Path.cwd()
            path = base / path
        candidates: list[Path] = []
        if path.is_file() and path.suffix.casefold() in {".sulib", ".sumod"}:
            candidates.append(path)
        elif path.is_dir():
            if reference.module_id:
                candidates.append(path / f"{reference.module_id}.sulib")
            candidates.extend(sorted(path.glob("*.sulib")))
        for candidate in candidates:
            if not candidate.is_file():
                continue
            try:
                return ModuleManifest.load(candidate)
            except (OSError, TypeError, ValueError):
                continue
        if reference.module_id:
            return self.module_registry.get(reference.module_id)
        return None

    def _show_core_syntax(self, name: str) -> None:
        syntax = syntax_by_name(name)
        if syntax is None:
            return
        self.support_library_page.show_syntax(syntax)
        self._ensure_support_library_tab()
        self.code_tabs.setCurrentWidget(self.support_library_page)
        is_data_type = syntax.category == "数据类型"
        is_keyword = syntax.category == "系统关键词"
        self.property_panel.display("系统语法", [
            ("类型名称" if is_data_type else "关键词" if is_keyword else "命令名称", syntax.name),
            ("C++ 类型" if is_data_type else "C++ 转换" if is_keyword else "英文名称", syntax.english_name),
            ("语法类别", syntax.category),
        ])

    def _ensure_support_library_tab(self, title: str = "支持库信息") -> None:
        """确保信息页作为中央标签存在，不覆盖其他代码标签。"""
        # 项目切换会移除信息标签，但页面对象需要复用，不能 deleteLater。
        index = self.code_tabs.indexOf(self.support_library_page)
        if index < 0:
            index = self._add_code_tab(self.support_library_page, title, "support_library")
            self.code_tabs.setTabToolTip(index, "支持库和系统语法详细信息")
        self.code_tabs.setTabText(index, title)
        self._support_library_tab_index = index

    def _add_code_tab(self, page: QWidget, title: str, icon_name: str) -> int:
        index = self.code_tabs.addTab(page, self._code_tab_icons.icon(icon_name), title)
        self.code_tabs.tabBar().setTabData(index, icon_name)
        return index

    def open_dll_declarations(self) -> DllDeclarationPage:
        """在代码区打开工程 DLL 命令，重复选择时复用当前标签。"""
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, DllDeclarationPage):
                page.refresh_from_document()
                self.code_tabs.setCurrentIndex(index)
                self.editor_stack.setCurrentWidget(self.code_tabs)
                return page
        page = DllDeclarationPage(self.document, self.editor_settings, self, syntax_registry=self.syntax_registry)
        page.document_changed.connect(lambda: self._on_document_changed(origin=page, refresh_navigation=False))
        page.validation_failed.connect(lambda message: self._on_page_validation_failed(page, message))
        index = self._add_code_tab(page, page.page_name, "dll_commands_root")
        self.code_tabs.setTabToolTip(index, "工程 DLL 命令表 · 点击单元格编辑")
        self.code_tabs.setCurrentIndex(index)
        self.editor_stack.setCurrentWidget(self.code_tabs)
        return page

    def _add_toolbar_menu(
        self, toolbar: QToolBar, action: QAction, entries: tuple[QAction | None, ...],
    ) -> QToolButton:
        toolbar.addAction(action)
        button = toolbar.widgetForAction(action)
        menu = QMenu(button)
        menu.setObjectName("MainCommandMenu")
        menu.setToolTipsVisible(True)
        for entry in entries:
            if entry is None:
                menu.addSeparator()
            else:
                menu.addAction(entry)
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        return button

    def _update_debug_actions(self) -> None:
        if not hasattr(self, "run_action"):
            return
        debug_active = self._debug_session_active()
        active = self._execution_active()
        project_open = self.has_open_project
        executable = project_metadata.target_kind(self.document.program.metadata) == "executable"
        run_target = bool(self.build_configuration.executable) or executable
        self.cancel_build_action.setEnabled(self._build_task_active)
        self.stop_action.setEnabled(active)
        self.restart_debug_action.setEnabled(
            project_open
            and (not active or self._process_kind in {"run", "debug"})
            and run_target
        )
        self.run_action.setEnabled(project_open and not active and run_target)
        self.start_without_debug_action.setEnabled(project_open and not active and run_target)
        is_window_project = project_open and project_metadata.ui_framework(self.document.program.metadata) == "dui"
        self.new_form_action.setVisible(is_window_project)
        self.new_form_action.setEnabled(is_window_project and not active)
        for action in (self.build_action, self.rebuild_action,
                       self.clean_action, self.check_action, self.environment_action,
                       self.export_cpp_action, self.save_action,
                       self.save_as_action, self.save_source_action, self.new_file_action, self.new_class_action, self.new_page_action,
                       self.add_reference_action, self.import_e_module_action, self.undo_action, self.redo_action):
            action.setEnabled(project_open and not active)
        for action in (self.new_action, self.open_action):
            action.setEnabled(not active)
        stopped = (
            debug_active
            and self.debug_session is not None
            and self.debug_session.state == DebugState.STOPPED
        )
        self.continue_debug_action.setEnabled(stopped)
        self.break_debug_action.setEnabled(debug_active and not stopped)
        self.evaluate_action.setEnabled(stopped)
        self.set_value_action.setEnabled(stopped)
        for action in (self.step_over_action, self.step_into_action, self.step_out_action):
            action.setEnabled(stopped)
            if stopped:
                action.setToolTip(f"{action.text()}  {action.shortcut().toString()}".strip())
            elif not debug_active:
                action.setToolTip(f"{action.text()}：需要启动调试会话")
            else:
                action.setToolTip(f"{action.text()}：请先中断程序或等待断点命中")
        current_page = self.current_page()
        current_table_page = self.current_table_code_page()
        current_designer = self.current_form_designer()
        declaration_table = self._current_standalone_declaration_table()
        tabs_visible = self.editor_stack.currentWidget() is self.code_tabs
        self.close_page_action.setEnabled(tabs_visible and self.code_tabs.currentIndex() >= 0)
        for action in (self.next_page_action, self.previous_page_action):
            action.setEnabled(tabs_visible and self.code_tabs.count() > 1)
        self.copy_action.setEnabled(
            tabs_visible and (current_table_page is not None or current_designer is not None or declaration_table is not None)
        )
        # 表格代码页（包括资源页）统一由 TableCodePage 分派剪贴板和编辑操作；
        # 声明源码预览只读，不能误显示为可编辑代码页。
        editable_content = tabs_visible and (
            current_table_page is not None and current_table_page.mode == "table"
            or current_designer is not None
            or declaration_table is not None
        )
        self.cut_action.setEnabled(project_open and editable_content and (not active or stopped))
        self.paste_action.setEnabled(project_open and editable_content and (not active or stopped))
        self.rename_action.setEnabled(
            project_open and tabs_visible and not active
            and (
                current_page is not None and current_page.mode == "table"
                or current_designer is not None
            )
        )
        self.format_action.setEnabled(
            project_open and tabs_visible and current_page is not None and current_page.mode == "table" and not active
        )
        # 调试暂停时允许编辑断点；程序运行期间保持源码和断点状态稳定。
        breakpoint_editable = (not self.process_runner.active and
                               current_page is not None and current_page.current_editor() is not None and
                               current_page.mode != "cpp_source" and
                               (not debug_active or stopped))
        self.breakpoint_action.setEnabled(breakpoint_editable)
        if not self.breakpoint_action.isEnabled():
            self.breakpoint_action.setToolTip("F9：请打开代码页，并在程序停止或暂停时设置断点")
        else:
            self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        has_breakpoints = bool(self.breakpoints.all())
        self.remove_breakpoints_action.setEnabled(
            project_open
            and has_breakpoints
            and not self.process_runner.active
            and (not debug_active or stopped)
        )
        if not project_open:
            remove_breakpoints_tooltip = "请先打开项目"
        elif not has_breakpoints:
            remove_breakpoints_tooltip = "当前工程没有断点"
        elif self.process_runner.active or (debug_active and not stopped):
            remove_breakpoints_tooltip = "请在程序停止或调试暂停时删除全部断点"
        else:
            remove_breakpoints_tooltip = "Ctrl+Shift+F9 · 删除当前工程全部断点"
        self.remove_breakpoints_action.setToolTip(remove_breakpoints_tooltip)
        self.show_breakpoints_action.setEnabled(project_open)
        self.show_call_stack_action.setEnabled(project_open)
        self.show_variables_action.setEnabled(project_open)
        if hasattr(self, "configuration_combo"):
            self.configuration_combo.setEnabled(project_open and not active)
            self.platform_combo.setEnabled(project_open and not active)
        if hasattr(self, "debug_status"):
            self.debug_status.setText("未打开项目" if not project_open else "调试已暂停" if stopped else "调试运行中" if debug_active
                                      else "程序运行中（未调试）" if active and self._process_kind == "run"
                                      else "构建执行中" if active else "调试就绪")

    def on_tree_item_clicked(self, item, _column):
        data = item.data(0, NODE_ROLE)
        if data:
            self._on_node_selected(*data)

    def locate_current_code_file(self) -> None:
        target = self.current_table_code_page()
        if target is not None and target.document is self.document:
            self.project_dock.show()
            self.project_dock.raise_()
            if target.file_kind != "code":
                kind = (
                    "global_variables_root"
                    if target.file_kind == "globals"
                    else "types_root"
                )
                self.project_panel.select_node(kind, self.document.program.id, reveal=True)
            else:
                self.project_panel.select_node("code_file", target.code_file_id, reveal=True)
            self.property_panel.show_node(self.document.program, "code_file", target.code_file_id)
            self.property_panel.set_pending(target.has_pending)
            self.project_tree.setFocus()

    def _on_context_node_selected(self, kind: str, node_id: str) -> None:
        self.property_panel.show_node(self.document.program, kind, node_id)
        page = self.current_table_code_page()
        self.property_panel.set_pending(bool(page and page.has_pending))

    def _on_project_node_action(self, command: str, kind: str, node_id: str) -> None:
        if not self.has_open_project:
            return
        try:
            if command == "open_code_file":
                self.open_code_file(node_id, show_all=True)
            elif command == "open_source":
                self.open_code_file(node_id)
                page = self.current_table_code_page()
                if page is not None:
                    page.set_mode("source")
            elif command == "open_code_page":
                self.open_code_page(node_id)
            elif command == "open_symbol":
                self.open_symbol_from_tree(kind, node_id)
            elif command == "view_project_reference" and kind == "module_reference":
                self._open_project_reference_viewer(node_id)
            elif command == "open_module_structure":
                self._show_module_assembly(node_id, function=kind == "module_subroutine")
            elif command == "open_module_constant":
                self._show_module_constant(node_id)
            elif command == "open_form_designer":
                self.open_form_designer(node_id)
            elif command == "open_resource_editor":
                self.open_resource_editor(node_id)
            elif command == "open_declaration_file":
                self.open_declaration_file_for_node(kind)
            elif command == "open_dll_declarations":
                self.open_dll_declarations()
            elif command == "add_dll_command":
                self.open_dll_declarations().add_command()
            elif command == "open_constant_table":
                self._show_project_constants()
            elif command == "add_constant":
                self._open_constant_table().add_constant()
            elif command == "show_properties":
                if kind in {"module_assembly", "module_subroutine"}:
                    self._show_module_assembly(node_id, function=kind == "module_subroutine")
                elif kind == "module_constant":
                    self._show_module_constant(node_id)
                else:
                    self.property_dock.show()
                    self.property_dock.raise_()
                    self.property_panel.show_node(self.document.program, kind, node_id)
            elif command == "new_code_file":
                self.new_code_file_for_node(kind, node_id)
            elif command == "new_class":
                self.new_code_file(node_id if kind == "source_folder" else "", is_class=True)
            elif command == "new_source_folder":
                self.new_source_folder_for_node(kind, node_id)
            elif command == "rename_source_folder":
                self.rename_source_folder(node_id)
            elif command == "remove_source_folder":
                self.remove_source_folder(node_id)
            elif command == "add_module_reference":
                self.add_module_reference_for_node(kind, node_id)
            elif command == "import_e_module":
                self.import_e_module()
            elif command == "import_sulang_module":
                self.import_sulang_module()
            elif command == "import_support_library":
                self.import_support_library()
            elif command == "new_form":
                self.new_form()
            elif command == "new_subroutine":
                self.new_subroutine_for_node(kind, node_id)
            elif command in {"add_global_variable", "add_assembly_variable", "add_parameter", "add_variable"}:
                section = {
                    "add_global_variable": "global_variables",
                    "add_assembly_variable": "assembly_variables",
                    "add_parameter": "parameters",
                    "add_variable": "variables",
                }[command]
                self.add_declaration_for_node(kind, node_id, section)
            elif command == "add_type_definition":
                self.add_type_definition_from_tree()
            elif command == "add_type_member":
                self.add_type_member_from_tree(node_id)
            elif command == "add_resource":
                self.open_resource_editor()
                resource_page = self.current_resource_editor()
                if resource_page is not None:
                    resource_page.add_resource()
            elif command == "rename_node":
                self.rename_solution_node(kind, node_id)
            elif command == "delete_node":
                self.delete_solution_node(kind, node_id)
            elif command == "rename_code_file":
                self.rename_code_file(node_id)
            elif command == "move_code_file":
                self.move_code_file(node_id)
            elif command == "remove_code_file":
                self.remove_code_file(node_id)
            elif command == "delete_subroutine":
                self.delete_subroutine_from_tree(node_id)
            elif command == "configure_module_reference":
                self.configure_module_reference(node_id)
            elif command == "edit_sulang_module":
                reference = self._module_reference(node_id)
                if reference.module_id:
                    self.edit_sulang_module(reference.module_id)
            elif command == "open_sulang_module_directory":
                reference = self._module_reference(node_id)
                if reference.module_id:
                    self.open_sulang_module_directory(reference.module_id)
            elif command == "toggle_module_reference":
                self.toggle_module_reference(node_id)
            elif command == "remove_module_reference":
                self.remove_module_reference(node_id)
            elif command == "build_cpp":
                self.build_cpp_project()
            elif command == "rebuild_cpp":
                self.build_cpp_project("rebuild")
            elif command == "clean_cpp":
                self.build_cpp_project("clean")
            elif command == "save_project":
                self.save_project()
            elif command == "check_project":
                self.check_project()
            elif command == "run_project":
                self.run_project()
            elif command == "start_without_debug":
                self.start_without_debug()
            elif command == "configure_environment":
                self.configure_build_environment()
            elif command == "refresh_project":
                self.refresh_project_tree()
        except (KeyError, ValueError, OSError) as error:
            QMessageBox.critical(self, "项目操作失败", str(error))

    def open_declaration_file_for_node(self, kind: str) -> None:
        """打开项目树中的项目级声明文件。"""
        file_kind = "globals" if kind == "global_variables_root" else "types"
        code_file = self.document.code_file_for_kind(file_kind)
        if code_file is None:
            raise KeyError(f"找不到{file_kind}声明文件")
        self.open_code_file(code_file.id)

    def add_type_definition_from_tree(self) -> None:
        """从数据类型根节点新建类型，并进入名称编辑。"""
        code_file = self.document.code_file_for_kind("types")
        if code_file is None:
            raise KeyError("找不到数据类型声明文件")
        self.open_code_file(code_file.id)
        page = self.current_declaration_page()
        if page is None:
            raise KeyError("无法打开数据类型声明表格")
        page.add_row()

    def add_type_member_from_tree(self, definition_id: str) -> None:
        """从数据类型节点新增成员，并把光标放到成员名称末尾。"""
        code_file = self.document.code_file_for_kind("types")
        if code_file is None:
            raise KeyError("找不到数据类型声明文件")
        self.open_code_file(code_file.id)
        page = self.current_declaration_page()
        if page is None:
            raise KeyError("无法打开数据类型声明表格")
        page.add_member_for_type(definition_id)

    def new_form(self) -> None:
        """创建一个空白 DUI 窗口并立即打开设计器。"""
        if project_metadata.ui_framework(self.document.program.metadata) != "dui":
            raise ValueError("当前项目不是 DUI 窗口项目")
        used = {item.name for item in self.document.program.forms}
        number = 1
        while f"窗口{number}" in used:
            number += 1
        form = WindowForm(name=f"窗口{number}", title=f"窗口{number}")
        self.document.commit_validated(
            "新建窗口",
            lambda program: program.forms.append(form),
        )
        self.refresh_project_tree()
        self.open_form_designer(form.id)
        self._update_window_title()

    def rename_solution_node(self, kind: str, node_id: str) -> None:
        """重命名项目树中的可编辑声明、函数、窗口或资源。"""
        current = self._solution_node_name(kind, node_id)
        name, accepted = QInputDialog.getText(
            self,
            "重命名",
            "新名称：",
            text=current,
        )
        value = name.strip()
        if not accepted or not value or value == current:
            return
        self.sync_all_pages()
        if kind == "subroutine":
            found = self.document.program.find_subroutine(node_id)
            if found is None:
                raise KeyError(f"找不到子程序：{node_id}")
            SubroutineEditor(self.document, node_id).update_field(
                "declaration", node_id, "name", value
            )
        elif kind in {"global_variable", "assembly_variable", "class_member",
                      "type_definition", "type_member", "parameter", "variable"}:
            self._rename_declaration_node(kind, node_id, value)
        elif kind == "form":
            FormEditor(self.document, node_id).update_form(name=value)
        elif kind == "assembly":
            self.document.rename_assembly(node_id, value)
        elif kind == "resource":
            def rename_resource(program) -> None:
                resource = program.find_resource(node_id)
                if resource is None:
                    raise KeyError(f"找不到资源：{node_id}")
                resource.name = value
            self.document.commit_validated("重命名资源", rename_resource)
        else:
            raise ValueError("当前节点不支持重命名")
        self.refresh_project_tree()
        self.refresh_open_pages()

    def _rename_declaration_node(self, kind: str, node_id: str, value: str) -> None:
        """通过所属结构编辑器重命名声明节点。"""
        for assembly in self.document.program.assemblies:
            if kind == "global_variable" and any(item.id == node_id for item in assembly.global_variables):
                AssemblyEditor(self.document, assembly.id).update_field("global_variables", node_id, "name", value)
                return
            if kind in {"assembly_variable", "class_member"} and any(
                item.id == node_id for item in assembly.assembly_variables
            ):
                AssemblyEditor(self.document, assembly.id).update_field(
                    "assembly_variables", node_id, "name", value,
                )
                return
            if kind == "type_definition" and any(item.id == node_id for item in assembly.type_definitions):
                AssemblyEditor(self.document, assembly.id).update_field("type_definitions", node_id, "name", value)
                return
            for definition in assembly.type_definitions:
                if kind == "type_member" and any(item.id == node_id for item in definition.members):
                    TypeDefinitionEditor(self.document, definition.id).update_field("members", node_id, "name", value)
                    return
            for routine in assembly.subroutines:
                section = "parameters" if kind == "parameter" else "variables"
                if kind in {"parameter", "variable"} and any(
                    item.id == node_id for item in getattr(routine, section)
                ):
                    SubroutineEditor(self.document, routine.id).update_field(section, node_id, "name", value)
                    return
        raise KeyError(f"找不到待重命名声明：{node_id}")

    def delete_solution_node(self, kind: str, node_id: str) -> None:
        """删除树形声明、窗口或资源，并保留文档撤销记录。"""
        name = self._solution_node_name(kind, node_id)
        answer = QMessageBox.question(
            self,
            "删除项目项",
            f"确定删除“{name}”吗？可通过撤销恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.sync_all_pages()
        if kind in {"global_variable", "assembly_variable", "class_member",
                    "type_definition", "type_member", "parameter", "variable"}:
            self._delete_declaration_node(kind, node_id)
        elif kind == "form":
            if len(self.document.program.forms) <= 1:
                raise ValueError("窗口项目至少保留一个窗口")
            self.document.commit_validated(
                "删除窗口",
                lambda program: setattr(
                    program,
                    "forms",
                    [item for item in program.forms if item.id != node_id],
                ),
            )
        elif kind == "assembly":
            self.document.delete_assembly(node_id)
        elif kind == "resource":
            self.document.commit_validated(
                "移除资源",
                lambda program: setattr(
                    program,
                    "resources",
                    [item for item in program.resources if item.id != node_id],
                ),
            )
        else:
            raise ValueError("当前节点不支持删除")
        self.refresh_project_tree()
        self.refresh_open_pages()

    def _delete_declaration_node(self, kind: str, node_id: str) -> None:
        """通过稳定 ID 删除声明节点。"""
        for assembly in self.document.program.assemblies:
            if kind == "global_variable" and any(item.id == node_id for item in assembly.global_variables):
                AssemblyEditor(self.document, assembly.id).delete_rows("global_variables", [node_id])
                return
            if kind in {"assembly_variable", "class_member"} and any(
                item.id == node_id for item in assembly.assembly_variables
            ):
                AssemblyEditor(self.document, assembly.id).delete_rows("assembly_variables", [node_id])
                return
            if kind == "type_definition" and any(item.id == node_id for item in assembly.type_definitions):
                AssemblyEditor(self.document, assembly.id).delete_type_definition(node_id)
                return
            for definition in assembly.type_definitions:
                if kind == "type_member" and any(item.id == node_id for item in definition.members):
                    TypeDefinitionEditor(self.document, definition.id).delete_rows("members", [node_id])
                    return
            for routine in assembly.subroutines:
                section = "parameters" if kind == "parameter" else "variables"
                if kind in {"parameter", "variable"} and any(
                    item.id == node_id for item in getattr(routine, section)
                ):
                    SubroutineEditor(self.document, routine.id).delete_rows(section, [node_id])
                    return
        raise KeyError(f"找不到待删除声明：{node_id}")

    def _solution_node_name(self, kind: str, node_id: str) -> str:
        """解析树形节点当前名称。"""
        if kind == "subroutine":
            found = self.document.program.find_subroutine(node_id)
            if found is not None:
                return found[1].name
        if kind == "form":
            form = self.document.program.find_form(node_id)
            if form is not None:
                return form.name
        if kind == "resource":
            resource = self.document.program.find_resource(node_id)
            if resource is not None:
                return resource.name
        if kind == "assembly":
            assembly = next((item for item in self.document.program.assemblies if item.id == node_id), None)
            if assembly is not None:
                return assembly.name
        for assembly in self.document.program.assemblies:
            groups: tuple[Sequence[Parameter | Variable | TypeDefinition], ...] = (
                assembly.global_variables,
                assembly.assembly_variables,
                assembly.type_definitions,
                *(definition.members for definition in assembly.type_definitions),
                *(routine.parameters for routine in assembly.subroutines),
                *(routine.variables for routine in assembly.subroutines),
            )
            for group in groups:
                found_node = next((item for item in group if item.id == node_id), None)
                if found_node is not None:
                    return found_node.name
        raise KeyError(f"找不到项目项：{node_id}")

    def new_subroutine_for_node(self, kind: str, node_id: str) -> None:
        assembly_id = node_id if kind in {"assembly", "subroutines"} else None
        anchor_id = ""
        if kind == "subroutine":
            found = self.document.program.find_subroutine(node_id)
            if found is None:
                raise KeyError(f"找不到子程序：{node_id}")
            assembly_id = found[0].id
            anchor_id = node_id
        if assembly_id is None and kind == "code_file":
            code_file = self.document.get_code_file(node_id)
            if code_file.file_kind != "code":
                raise ValueError("声明文件不能创建子程序")
            assembly_id = code_file.assembly_ids[0] if code_file.assembly_ids else None
        if assembly_id is None:
            self.new_subroutine()
            return
        self.sync_all_pages()
        assembly = next(
            item for item in self.document.program.assemblies
            if item.id == assembly_id
        )
        page = self.current_page()
        if (
            not anchor_id
            and page is not None
            and page.assembly_id == assembly_id
        ):
            anchor_id = page.structured.active_id
        position = next((
            index + 1
            for index, routine in enumerate(assembly.subroutines)
            if routine.id == anchor_id
        ), len(assembly.subroutines))
        node_id = AssemblyEditor(self.document, assembly_id).add_subroutine(
            position=position
        )
        self._open_new_subroutine_for_edit(node_id)

    def _open_new_subroutine_for_edit(self, node_id: str) -> None:
        """打开新建函数并把名称输入光标置于默认名称末尾。"""
        self.refresh_project_tree()
        self.open_code_page(node_id, select_table_item=False)
        page = self.current_page()
        if page is not None:
            page.structured.focus_subroutine(node_id, cursor_at_name_end=True)
        self._update_window_title()

    def add_declaration_for_node(self, kind: str, node_id: str, section: str) -> None:
        if section == "assembly_variables":
            assembly_id = node_id
            if kind in {"assembly_variables", "class_members"}:
                assembly_id = node_id
            assembly = next((item for item in self.document.program.assemblies if item.id == assembly_id), None)
            if assembly is None:
                raise KeyError("找不到程序集所属代码文件")
            code_file = self.document.program.code_file_for_assembly(assembly.id)
            if code_file is None:
                raise KeyError(f"找不到程序集所属代码文件：{assembly.name}")
            self.open_code_file(code_file.id)
            page = self.current_page()
            if page is None:
                raise KeyError("无法打开目标代码页")
            node_id = AssemblyEditor(self.document, assembly.id).insert_row("assembly_variables")
            table = page.structured.tables["assembly_variables"]
            table.select_node_ids([node_id])
            row = next(
                (index for index in range(table.model().rowCount())
                 if table.model().node_id(index) == node_id),
                -1,
            )
            if row >= 0:
                table.edit(table.model().index(row, 0))
            self._update_window_title()
            return
        if section == "global_variables":
            assembly_id = node_id if kind in {"assembly", "globals"} else ""
            declaration_file = self.document.code_file_for_kind("globals")
            if declaration_file is not None:
                self.open_code_file(declaration_file.id)
                declaration_page = self.current_declaration_page()
                if declaration_page is None:
                    raise KeyError("无法打开全局变量声明表格")
                if kind == "global_variables_root":
                    declaration_page.add_row()
                    self._update_window_title()
                    return
                if not assembly_id:
                    raise KeyError("找不到全局变量所属程序集")
                node_id = AssemblyEditor(self.document, assembly_id).insert_row("global_variables")
                declaration_page.refresh_from_document()
                declaration_page.select_node(node_id, edit_name_at_end=True)
                declaration_page.document_changed.emit()
                self._update_window_title()
                return
        if kind in {"assembly", "globals"}:
            assembly_id = node_id
            code_file = self.document.program.code_file_for_assembly(assembly_id)
            if code_file is None:
                raise KeyError(f"找不到程序集所属代码文件：{assembly_id}")
            self.open_code_file(code_file.id)
        else:
            current_page = self.current_page()
            insertion = (
                current_page.insertion_position(section, node_id)
                if current_page is not None
                else None
            )
            routine = self.document.program.find_subroutine(node_id)
            if routine is None:
                raise KeyError(f"找不到子程序：{node_id}")
            self.open_code_page(node_id)
        page = self.current_page()
        if page is None:
            raise KeyError("无法打开目标代码页")
        page.add_row(section, insertion if kind not in {"assembly", "globals"} else None)
        self._update_window_title()

    def new_code_file_for_node(self, kind: str, node_id: str) -> None:
        if kind in {"program", "sources_root", "assemblies_root"}:
            relative_directory = ""
        elif kind == "source_folder":
            relative_directory = node_id
        else:
            return
        self.new_code_file(relative_directory, use_name_dialog=True)

    def new_source_folder_for_node(self, kind: str, node_id: str) -> None:
        parent = node_id if kind == "source_folder" else ""
        default = f"{parent}/新文件夹" if parent else "新文件夹"
        name, accepted = QInputDialog.getText(self, "新建文件夹", "文件夹名称：", text=default.rsplit("/", 1)[-1])
        if not accepted:
            return
        value = name.strip()
        relative_path = f"{parent.rstrip('/')}/{value}" if parent else value
        try:
            self.document.create_source_folder(relative_path)
            self.refresh_project_tree()
            self.output_message(f"已新建源码文件夹：{relative_path}")
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "新建文件夹失败", str(error))

    def rename_source_folder(self, relative_path: str) -> None:
        """重命名项目源码目录并刷新所有已打开代码页。"""
        current = PurePosixPath(relative_path).name
        name, accepted = QInputDialog.getText(
            self,
            "重命名源码文件夹",
            "文件夹名称：",
            text=current,
        )
        if not accepted or not name.strip() or name.strip() == current:
            return
        self.sync_all_pages()
        target = self.document.rename_source_folder(relative_path, name)
        self.refresh_project_tree()
        self.refresh_open_pages()
        self.output_message(f"已更新源码文件夹路径：{relative_path} → {target}")

    def remove_source_folder(self, relative_path: str) -> None:
        """从项目索引移除空源码目录，保留磁盘内容。"""
        answer = QMessageBox.question(
            self,
            "移除源码文件夹",
            f"确定从项目移除空文件夹“{relative_path}”吗？\n磁盘目录不会被删除。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.document.remove_empty_source_folder(relative_path)
        self.refresh_project_tree()
        self._update_window_title()

    def open_symbol_from_tree(
        self, kind: str, node_id: str, *, select_table_item: bool = True
    ) -> None:
        if kind in {"parameter", "variable"}:
            self._on_node_selected(kind, node_id)
            return
        owner = None
        for assembly in self.document.program.assemblies:
            if kind == "global_variable" and any(item.id == node_id for item in assembly.global_variables):
                owner = assembly
                break
            if kind in {"assembly_variable", "class_member"} and any(
                item.id == node_id for item in assembly.assembly_variables
            ):
                owner = assembly
                break
            if kind == "type_definition" and any(item.id == node_id for item in assembly.type_definitions):
                owner = assembly
                break
            if kind == "type_member" and any(
                member.id == node_id for definition in assembly.type_definitions for member in definition.members
            ):
                owner = assembly
                break
        if owner is None:
            raise KeyError(f"找不到声明所属程序集：{node_id}")
        if kind in {"assembly_variable", "class_member"}:
            code_file = self.document.program.code_file_for_assembly(owner.id)
            if code_file is None:
                raise KeyError(f"找不到程序集所属代码文件：{owner.name}")
            self.open_code_file(code_file.id)
            page = self.current_page()
            if page is not None:
                table = page.structured.tables.get("assembly_variables")
                if table is not None and select_table_item:
                    table.select_node_ids([node_id])
            self._on_editor_selection(kind, node_id)
            return
        file_kind = "globals" if kind == "global_variable" else "types"
        declaration_file = self.document.code_file_for_kind(file_kind)
        if declaration_file is not None:
            self.open_code_file(declaration_file.id)
            declaration_page = self.current_declaration_page()
            if declaration_page is not None:
                if select_table_item:
                    declaration_page.select_node(node_id)
                else:
                    declaration_page.clear_table_selection()
            self._on_editor_selection(kind, node_id)
            return
        code_file = self.document.program.code_file_for_assembly(owner.id)
        if code_file is None:
            raise KeyError(f"找不到程序集所属代码文件：{owner.name}")
        self.open_code_file(code_file.id)
        page = self.current_page()
        if page is not None:
            page.set_mode("table")
        self._on_editor_selection(kind, node_id)

    def rename_code_file(self, code_file_id: str) -> None:
        code_file = self.document.get_code_file(code_file_id)
        name, accepted = QInputDialog.getText(self, "重命名代码文件", "文件名（不含扩展名）：", text=code_file.name)
        if not accepted or not name.strip() or name.strip() == code_file.name:
            return
        self.sync_all_pages()
        self.document.rename_code_file(code_file_id, name)
        self.refresh_project_tree()
        self.refresh_open_pages()
        self._update_window_title()

    def move_code_file(self, code_file_id: str) -> None:
        code_file = self.document.get_code_file(code_file_id)
        current_folder = PurePosixPath(code_file.relative_path.replace("\\", "/")).parent
        default_folder = "" if current_folder == PurePosixPath(".") else current_folder.as_posix()
        folder, accepted = QInputDialog.getText(
            self,
            "移动代码文件",
            "项目内目标文件夹（留空表示项目根目录）：",
            text=default_folder,
        )
        if not accepted:
            return
        self.sync_all_pages()
        if not self.document.move_code_file(code_file_id, folder):
            return
        moved = self.document.get_code_file(code_file_id)
        self.refresh_project_tree()
        self.refresh_open_pages()
        self._update_window_title()
        self.output_message(
            f"已更新代码文件路径：{moved.relative_path}；原磁盘源码不会自动删除，将在下次保存时写入新路径。"
        )

    def remove_code_file(self, code_file_id: str) -> None:
        code_file = self.document.get_code_file(code_file_id)
        answer = QMessageBox.question(
            self, "从项目移除代码文件",
            f"确定从当前项目移除“{code_file.name}”吗？\n磁盘上的 .su 源码文件不会被删除，可通过撤销恢复项目关系。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.sync_all_pages()
        self.document.remove_code_file(code_file_id)
        self.refresh_project_tree()
        self.refresh_open_pages()
        self._update_window_title()

    def delete_subroutine_from_tree(self, subroutine_id: str) -> None:
        code_file = self.document.code_file_for_node(subroutine_id)
        if code_file is None:
            raise KeyError(f"找不到子程序所属代码文件：{subroutine_id}")
        self.open_code_page(subroutine_id)
        page = self.current_page()
        if page is not None:
            page.delete_subroutine()

    def _on_node_selected(self, kind: str, node_id: str) -> None:
        if kind == "code_file":
            self.open_code_file(node_id, show_all=True)
        elif kind in {"resource_editor", "resource"} or kind == "resources_root":
            self.open_resource_editor()
            resource_page = self.current_resource_editor()
            if resource_page is not None:
                resource_page.clear_selection()
        elif kind in {"module_assembly", "module_subroutine"}:
            self._show_module_assembly(node_id, function=kind == "module_subroutine")
        elif kind == "module_constant":
            self._show_module_constant(node_id)
        elif kind == "constants_root":
            self._show_project_constants()
            self.project_panel.select_node(kind, node_id)
            return
        elif kind == "dll_commands_root":
            self.open_dll_declarations()
        elif kind == "module_constants":
            self._show_module_constants(node_id)
        elif kind in {"assembly", "subroutine"}:
            if self._is_module_assembly_node(node_id):
                self._show_module_assembly(node_id, function=kind == "subroutine")
            else:
                self.open_code_page(node_id, select_table_item=False)
        elif kind in {"form", "form_component"}:
            self.open_form_designer(node_id)
        elif kind in {"global_variables_root", "types_root"}:
            file_kind = "globals" if kind == "global_variables_root" else "types"
            code_file = self.document.code_file_for_kind(file_kind)
            if code_file is not None:
                self.open_code_file(code_file.id)
                page = self.current_declaration_page()
                if page is not None:
                    page.clear_table_selection()
        elif kind in {"globals", "types"}:
            file_kind = "globals" if kind == "globals" else "types"
            code_file = self.document.code_file_for_kind(file_kind)
            if code_file is not None:
                self.open_code_file(code_file.id)
                page = self.current_declaration_page()
                if page is not None:
                    page.clear_table_selection()
        elif kind == "fixed_file":
            self._open_fixed_file(node_id)
            return
        elif kind == "subroutines":
            code_file = self.document.program.code_file_for_assembly(node_id)
            if code_file is not None:
                self.open_code_file(code_file.id, show_all=True)
        elif kind in {"parameters", "variables"}:
            self.open_code_page(node_id)
        elif kind in {"global_variable", "assembly_variable", "class_member",
                      "type_definition", "type_member"}:
            self.open_symbol_from_tree(kind, node_id, select_table_item=False)
        elif kind in {"parameter", "variable"}:
            for routine in self.document.program.all_subroutines():
                found_parameter = any(node.id == node_id for node in routine.parameters)
                found_variable = any(node.id == node_id for node in routine.variables)
                if found_parameter or found_variable:
                    code_file = self.document.code_file_for_node(routine.id)
                    if code_file is not None:
                        self.open_code_file(code_file.id)
                        page = self.current_page()
                        if page is not None:
                            page.select_subroutine(routine.id, focus=False, select_table_item=False)
                    break
        self._on_editor_selection(kind, node_id)

    def _on_node_activated(self, kind: str, node_id: str) -> None:
        """激活模块打开代码查看窗口，激活支持库定位到支持库页。"""
        if kind == "module_reference":
            self._open_project_reference_viewer(node_id)
            return
        if kind in {"modules_root", "support_libraries_root"}:
            return
        self._on_node_selected(kind, node_id)

    def _open_fixed_file(self, node_id: str) -> None:
        """Open the source block represented by a project fixed-file node.

        Fixed files are stable project entry points, not duplicate AST storage.
        Route them to the first suitable owning code file and select the matching
        declaration section when one exists.
        """
        category = node_id.rsplit(":", 1)[-1]
        file_kind = {
            "global_variables": "globals",
            "globals": "globals",
            "types": "types",
            "resources": "resources",
        }.get(category)
        code_file = self.document.code_file_for_kind(file_kind) if file_kind else None
        if code_file is not None:
            self.open_code_file(code_file.id)
        self._on_editor_selection("fixed_file", node_id)

    def _on_editor_selection(self, kind: str, node_id: str) -> None:
        self.project_panel.select_node(kind, node_id)
        self.property_panel.show_node(self.document.program, kind, node_id)
        page = self.current_table_code_page()
        self.property_panel.set_pending(bool(page and page.has_pending))
        self._update_cursor_status()

    def _call_fields(self, name: str, editor=None) -> tuple[tuple[ParameterField, ...], str, str, str] | None:
        """从系统、支持库或项目函数解析参数与说明。"""
        page = self.current_page()
        resolved = (
            page.resolve_object_method(name, editor)
            if page is not None and editor is not None
            else None
        )
        if resolved is not None:
            owner, method = resolved
            fields = tuple(ParameterField(item.name, item.type.name, item.remark) for item in method.parameters if item.name)
            signature = f"{method.return_type.name} {method.name}({', '.join(field.name for field in fields)})"
            return fields, signature, method.remark, f"类：{owner.name}"
        command = next((item for item in dll_signatures(self.document.program)
                        if item.name.casefold() == name.casefold()), None)
        if command is not None:
            fields = tuple(ParameterField(
                item.name, item.type_name + ("数组" if item.is_array else ""),
                "，".join(filter(None, ("传址" if item.by_ref else "", item.remark))),
            ) for item in command.parameters)
            signature = f"{command.return_type} {command.name}({', '.join(field.name for field in fields)})"
            return fields, signature, command.remark, command.library or "DLL 命令"
        core = syntax_by_name(name)
        if core is not None and core.category != "系统关键词":
            return (
                tuple(ParameterField(*value) for value in core.parameters),
                core.signature, core.description, "系统函数",
            )
        for entry in self.syntax_registry.entries.get("library_function", ()):
            if name.casefold() not in {alias.casefold() for alias in entry.names}:
                continue
            module_id = entry.source.split(":", 1)[1] if ":" in entry.source else ""
            manifest = self.module_registry.get(module_id)
            if manifest is None:
                continue
            try:
                symbols = manifest.parse_symbols()
            except (OSError, ValueError):
                continue
            function = next((
                item for item in symbols.functions
                if name.casefold() in {
                    item.name.casefold(), (item.display_name or item.name).casefold(),
                }
            ), None)
            if function is None:
                continue
            fields = tuple(ParameterField(
                item.label,
                item.display_type or item.type,
                item.description,
            ) for item in function.parameters)
            return fields, function.display_signature(), function.description or function.remark, manifest.name
        routine = next((
            item for assembly in self.document.program.assemblies if not assembly.is_class
            for item in assembly.subroutines
            if name.casefold() in {item.name.casefold(), f"{assembly.name}.{item.name}".casefold()}
        ), None)
        if routine is None:
            return None
        fields = tuple(ParameterField(item.name, item.type.name, item.remark) for item in routine.parameters)
        signature = f"{routine.return_type.name} {routine.name}({', '.join(item.name for item in routine.parameters)})"
        return fields, signature, routine.remark, "项目函数"

    def _show_call_for_editor(self, editor, *, refresh_only: bool = False) -> bool:
        """点击代码调用后在属性栏展示该调用，不切换代码页焦点。"""
        page = self.current_page()
        if page is None or editor is page.cpp_source_editor or editor.isReadOnly() or not editor.isVisible():
            return False
        cursor = editor.textCursor()
        expression = call_expression_at(cursor.block().text(), cursor.positionInBlock())
        if expression is None or (not refresh_only and cursor.positionInBlock() > expression.name_end):
            return False
        details = self._call_fields(expression.name, editor)
        if details is None:
            return False
        fields, signature, description, source = details
        target = CallPropertyTarget(
            editor, cursor.blockNumber(), expression, fields, signature, description, source,
        )
        self.property_panel.show_call(target)
        if not refresh_only:
            self.property_dock.show()
        return True

    def _on_call_argument_changed(self, target: CallPropertyTarget, index: int, value: str) -> None:
        """只替换原调用片段，保留当前行其它代码与撤销历史。"""
        editor = target.editor
        try:
            page = self.current_page()
            if page is None or not page.isAncestorOf(editor):
                self.statusBar().showMessage("调用所属代码页已切换，请重新点击函数调用", 5000)
                return
            if editor.isReadOnly():
                self.statusBar().showMessage("当前是只读源码预览，请在表格正文中修改调用参数", 5000)
                return
            block = editor.document().findBlockByNumber(target.block_number)
            expression = target.expression
            if not block.isValid():
                self.statusBar().showMessage("调用位置已变化，请重新点击函数调用", 5000)
                return
            current = call_expression_at(block.text(), expression.start)
            # 正文失焦会规范括号和逗号间距；参数及名称未变时仍是同一个调用。
            if current is None or (
                current.name, current.start, current.arguments
            ) != (expression.name, expression.start, expression.arguments):
                self.statusBar().showMessage("调用位置已变化，请重新点击函数调用", 5000)
                return
            values = list(current.arguments)
            while len(values) <= index:
                values.append("")
            values[index] = value
            replacement = f"{current.name}({','.join(values)})"
            cursor = editor.textCursor()
            cursor.setPosition(block.position() + qt_character_offset(block.text(), current.start + 1))
            cursor.setPosition(
                block.position() + qt_character_offset(block.text(), current.end + 1), cursor.MoveMode.KeepAnchor,
            )
            cursor.insertText(replacement)
            editor.setTextCursor(cursor)
            updated = call_expression_at(cursor.block().text(), current.start)
            if updated is not None:
                self.property_panel.call_editor.show_call(CallPropertyTarget(
                    editor, target.block_number, updated, target.fields,
                    target.signature, target.description, target.source,
                ))
        except RuntimeError:
            self.statusBar().showMessage("代码编辑器已关闭，请重新打开函数调用", 5000)

    def _on_document_changed(
        self, *, origin: TableCodePage | ConstantTablePage | DllDeclarationPage | FormDesignerPage | None = None,
        refresh_navigation: bool = True,
    ) -> None:
        if self._syncing_page:
            return
        # 代码页已在本地更新结构；重复载入会重建整页布局，还会打断活动单元格。
        # 属性面板等外部修改仍走完整刷新，其他已打开页面也继续同步。
        skip_page = origin if isinstance(origin, FormDesignerPage) or getattr(origin, "mode", "") == "table" else None
        if refresh_navigation:
            self.refresh_project_tree(refresh_pages=False)
        self.refresh_open_pages(skip_page=skip_page)


    def _on_property_form_target_selected(self, kind: str, node_id: str) -> None:
        """从属性栏顶部对象下拉同步窗体设计器、项目树和属性页。"""
        if kind not in {"form", "form_component"}:
            return
        self.open_form_designer(node_id)
        self._on_editor_selection(kind, node_id)

    def _on_form_property_changed(self, kind: str, node_id: str, field: str, value: object) -> None:
        """通过文档事务提交右侧属性面板中的窗体修改。"""
        try:
            form = self.document.program.find_form(node_id) if kind == "form" else next(
                (item for item in self.document.program.forms if item.find_component(node_id)),
                None,
            )
            if form is None:
                raise KeyError(f"找不到窗体属性对象：{node_id}")
            editor = FormEditor(self.document, form.id)
            if kind == "form":
                if field.startswith("property:"):
                    properties = dict(form.properties)
                    properties[field.split(":", 1)[1]] = value
                    changed = editor.update_form(properties=properties)
                elif field in {"width", "height"}:
                    # 属性面板直接改尺寸与拖动边框走同一入口：缩小窗体时同步钳制组件。
                    numeric = int(float(str(value)))
                    changed = editor.resize_form(
                        numeric if field == "width" else form.width,
                        numeric if field == "height" else form.height,
                    )
                else:
                    mapped_field = "title" if field == "text" else field
                    changed = editor.update_form(**{mapped_field: value})
            elif kind == "form_component":
                if field == "default_event":
                    component = form.find_component(node_id)
                    if component is None:
                        raise KeyError(f"找不到窗体组件：{node_id}")
                    events = dict(component.events)
                    supported_events = COMPONENT_DEFINITION_BY_KEY[component.kind].events
                    if supported_events:
                        if value:
                            events[supported_events[0]] = str(value)
                        else:
                            events.pop(supported_events[0], None)
                    changed = editor.update_component(node_id, events=events)
                elif field.startswith("event:"):
                    event_name = field.split(":", 1)[1]
                    component = form.find_component(node_id)
                    if component is None:
                        raise KeyError(f"找不到窗体组件：{node_id}")
                    events = dict(component.events)
                    if value:
                        events[event_name] = str(value)
                    else:
                        events.pop(event_name, None)
                    changed = editor.update_component(node_id, events=events)
                elif field.startswith("property:"):
                    property_name = field.split(":", 1)[1]
                    component = form.find_component(node_id)
                    if component is None:
                        raise KeyError(f"找不到窗体组件：{node_id}")
                    properties = dict(component.properties)
                    properties[property_name] = value
                    changed = editor.update_component(node_id, properties=properties)
                else:
                    changed = editor.update_component(node_id, **{field: value})
            else:
                return
        except (KeyError, TypeError, ValueError) as error:
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.statusBar().showMessage(str(error), 7000)
            return
        if changed:
            self._on_document_changed()

    def _on_form_image_pick_requested(self) -> None:
        """属性面板「浏览…」：选图片、复制进项目 resources、写回相对路径。"""
        selection = self.property_panel.selection
        if selection is None or selection[0] != "form_component":
            return
        node_id = selection[1]
        form = next(
            (item for item in self.document.program.forms if item.find_component(node_id)),
            None,
        )
        component = form.find_component(node_id) if form is not None else None
        if form is None or component is None or component.kind != "picture":
            return
        if self.document.path is None:
            self.statusBar().showMessage("请先保存项目，再选择图片文件", 7000)
            return
        project_root = self.document.path.parent
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "选择图片框图片",
            str(project_root),
            IMAGE_FILE_FILTER,
        )
        if not selected:
            return
        try:
            target = copy_into_resources(Path(selected), project_root)
            relative = relative_resource_path(target, project_root)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "选择图片", f"复制图片失败：{error}")
            return
        self._on_form_property_changed("form_component", node_id, "property:image", relative)
        # 属性面板只在选择变化时重建，这里主动回填一次，路径框立刻显示新图片。
        self.property_panel.show_node(self.document.program, "form_component", node_id)
        self.statusBar().showMessage(f"图片框已设置图片：{relative}", 5000)

    def _create_component_event_handler(self, node_id: str, event_name: str) -> None:
        """从属性面板入口创建并绑定事件处理子程序（组件或窗体）。"""
        form = next(
            (item for item in self.document.program.forms if item.find_component(node_id)),
            None,
        )
        if form is None:
            form = self.document.program.find_form(node_id)
        if form is None:
            self.statusBar().showMessage(f"找不到窗体或组件：{node_id}", 7000)
            return
        self._create_form_event_handler(form.id, node_id, event_name)

    def _create_form_event_handler(
        self,
        form_id: str,
        component_id: str,
        event_name: str,
    ) -> None:
        """创建事件处理函数、写入绑定并定位到生成的代码。"""
        try:
            subroutine_id, handler_name, changed = FormEditor(
                self.document,
                form_id,
            ).create_event_handler(component_id, event_name)
            if changed:
                self.refresh_project_tree(refresh_pages=False)
                self._update_window_title()
            with self.project_panel.defer_selection():
                self.open_code_page(subroutine_id, select_table_item=False, show_all=False)
                page = self.current_page()
                if page is not None and page.subroutine_id == subroutine_id and page.set_mode("table"):
                    page.structured.focus_body_line(subroutine_id, 0)
            action = "创建并绑定" if changed else "已绑定"
            self.statusBar().showMessage(f"{action}事件处理函数：{handler_name}", 5000)
        except (KeyError, TypeError, ValueError) as error:
            self.statusBar().showMessage(str(error), 7000)

    def open_code_file(self, code_file_id: str, *, show_all: bool = False):
        try:
            code_file = self.document.get_code_file(code_file_id)
            if code_file.file_kind == "resources":
                self.open_resource_editor()
                return
            page = next((widget for index in range(self.code_tabs.count())
                         if isinstance((widget := self.code_tabs.widget(index)), TableCodePage)
                         and widget.document is self.document and widget.code_file_id == code_file.id), None)
            if page is None:
                page = self._create_code_page(code_file.id)
            if show_all:
                page.show_code_file()
            index = self.code_tabs.indexOf(page)
            if index == self.code_tabs.currentIndex():
                self.on_code_tab_changed(index)
            else:
                self.code_tabs.setCurrentIndex(index)
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "打开代码页失败", str(error))

    def open_form_designer(self, node_id: str) -> None:
        """打开窗体或组件所属的独立设计页。"""
        form = self.document.program.find_form(node_id)
        component_id = ""
        if form is None:
            form = next((item for item in self.document.program.forms if item.find_component(node_id)), None)
            component_id = node_id if form is not None else ""
        if form is None:
            return
        page = next((
            widget for index in range(self.code_tabs.count())
            if isinstance((widget := self.code_tabs.widget(index)), FormDesignerPage)
            and widget.form_id == form.id
        ), None)
        if page is None:
            page = FormDesignerPage(self.document, form.id, self)
            page.document_changed.connect(lambda origin=page: self._on_document_changed(origin=origin))
            page.component_added.connect(self._on_form_component_added)
            page.geometry_changed.connect(self._update_window_title)
            page.selection_changed.connect(self._on_editor_selection)
            page.history_requested.connect(lambda redo: self.redo_current() if redo else self.undo_current())
            page.event_handler_requested.connect(self._create_form_event_handler)
            page.support_library_requested.connect(self.add_support_library)
            page.placed_component_library_requested.connect(
                lambda module_id: self.add_support_library(module_id, defer_refresh=True)
            )
            page.support_library_detail_requested.connect(self._show_support_library)
            page.code_page_requested.connect(self.open_code_page)
            page.previous_location_requested.connect(self.jump_to_previous_location)
            index = self._add_code_tab(page, page.page_name, "form")
            self.code_tabs.setTabToolTip(index, f"DUI 窗体设计器 · {form.title}")
        self.code_tabs.setCurrentWidget(page)
        if component_id:
            page.select_component(component_id)
        self.on_code_tab_changed(self.code_tabs.indexOf(page))

    def _on_form_component_added(self) -> None:
        """新增组件只更新项目树和符号，已打开的代码页保留布局和光标。"""
        self.refresh_project_tree()
        designer = self.current_form_designer()
        if designer is not None:
            self.project_panel.select_node("form_component", designer.selected_component_id)
        self._update_window_title()

    def open_resource_editor(self, node_id: str = "") -> None:
        """打开项目资源编辑页，并按需选中树中的资源。"""
        page = next((
            widget for index in range(self.code_tabs.count())
            if isinstance((widget := self.code_tabs.widget(index)), ResourceEditorPage)
            and widget.document is self.document
        ), None)
        if page is None:
            page = ResourceEditorPage(self.document, self)
            self._connect_table_code_page(page)
            index = self._add_code_tab(page, page.page_name, "resource")
            self.code_tabs.setTabToolTip(index, "项目资源编辑器")
        self.code_tabs.setCurrentWidget(page)
        if self.document.program.find_resource(node_id) is not None:
            page.select_resource(node_id)
        self.on_code_tab_changed(self.code_tabs.indexOf(page))

    def _open_diagnostic_location(self, file_name: str, line: int, column: int = 1) -> None:
        candidate = Path(file_name.strip().strip('"'))
        normalized = candidate.as_posix().casefold()
        exact = None
        basename_matches = []
        for code_file in self.document.program.code_files:
            source = Path(code_file.relative_path)
            source_name = source.name.casefold()
            source_path = source.as_posix().casefold()
            if source_path == normalized or normalized.endswith("/" + source_path):
                exact = code_file
                break
            if source_name == candidate.name.casefold():
                basename_matches.append(code_file)
        matched = exact or (basename_matches[0] if len(basename_matches) == 1 else None)
        if matched is not None:
            with self.project_panel.defer_selection():
                self.open_code_file(matched.id)
                page = self.current_table_code_page()
                if page is not None and self._focus_table_diagnostic(page, line, column):
                    # 同一函数重复定位不会发出 active_changed，仍需同步最终树节点。
                    if isinstance(page, CodePage):
                        self._on_editor_selection("subroutine", page.subroutine_id)
                    return
                if page is not None and page.set_mode("e_source"):
                    editor = page.source_editor
                    text_block = editor.document().findBlockByNumber(max(0, line - 1))
                    if not text_block.isValid():
                        return
                    cursor = editor.textCursor()
                    cursor.setPosition(text_block.position() + qt_character_offset(text_block.text(), int(column)))
                    editor.setTextCursor(cursor)
                    editor.ensureCursorVisible()
                    editor.setFocus()
            return
        # 构建产物或其他现有文件交给系统默认程序；不把任意日志文字当作命令执行。
        path = candidate if candidate.is_absolute() else self._project_root() / candidate
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    @staticmethod
    def _focus_table_diagnostic(page: TableCodePage, line: int, column: int = 1) -> bool:
        """按表格可见行号定位正文语句，避免诊断跳到易源码预览。"""
        structured = getattr(page, "structured", None)
        if structured is None:
            return False
        for block in getattr(structured, "blocks", {}).values():
            body = getattr(block, "body", None)
            if body is None:
                continue
            for block_number in range(body.blockCount()):
                reference = body.source_line_map.editor_to_source(block_number)
                # 隐藏的否则/尾部与后续正文可能共享显示编号，不能命中它们。
                if reference is not None and reference.display_mode == FlowDisplayMode.FLOW_ONLY:
                    continue
                if body.display_line_number(block_number) != int(line):
                    continue
                if page.mode != "table" and not page.set_mode("table"):
                    return False
                return structured.focus_body_line(block.subroutine_id, block_number, column)
        return False

    def open_code_page(self, node_id: str, *, select_table_item: bool = True, show_all: bool = True):
        code_file = self.document.code_file_for_node(node_id)
        if code_file is not None:
            found = self.document.program.find_subroutine(node_id)
            if found is not None and not show_all and not any(
                isinstance(page := self.code_tabs.widget(index), CodePage)
                and page.document is self.document and page.code_file_id == code_file.id
                for index in range(self.code_tabs.count())
            ):
                created = self._create_code_page(node_id)
                if self.code_tabs.currentWidget() is not created:
                    self.code_tabs.setCurrentWidget(created)
            elif not (
                found is not None and not show_all
                and (active := self.current_page()) is not None
                and active.document is self.document and active.code_file_id == code_file.id
            ):
                self.open_code_file(code_file.id)
            page = self.current_page()
            if page and found is not None:
                page.select_subroutine(
                    node_id,
                    select_table_item=select_table_item,
                    show_all=show_all,
                )
                if not select_table_item:
                    page.structured.clear_table_selection()
            return
        self.open_code_file(node_id)

    def _create_code_page(self, node_id: str) -> TableCodePage:
        """按文件类型创建统一表格页，仅函数布局额外连接断点功能。"""
        code_file = self.document.program.find_code_file(node_id) or self.document.code_file_for_node(node_id)
        if code_file is None:
            raise KeyError(f"找不到代码文件：{node_id}")
        if node_id != code_file.id and self.document.program.find_subroutine(node_id) is not None:
            page: TableCodePage = CodePage(
                self.document, node_id, self.syntax_registry, self.editor_settings,
                parent=self, defer_source_load=True,
            )
        else:
            page = TableCodePage.create_for_file(
                self.document, code_file.id, self,
                syntax_registry=self.syntax_registry, editor_settings=self.editor_settings,
                # 表格页按需读取易源码，避免打开大型文件时同步序列化。
                defer_source_load=True,
            )
        self._connect_table_code_page(page)
        if isinstance(page, CodePage):
            page.breakpoint_requested.connect(self._on_breakpoint_requested)
            page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        icon_name = {
            "globals": "global_variable",
            "types": "type_definition",
        }.get(code_file.file_kind, "code_file")
        if code_file.file_kind == "code" and any(
            assembly.is_class and assembly.id in code_file.assembly_ids for assembly in self.document.program.assemblies
        ):
            icon_name = "class"
        index = self._add_code_tab(page, page.page_name, icon_name)
        self.code_tabs.setTabToolTip(index, f"{page.profile.title} · {page.page_name}")
        return page

    def _connect_table_code_page(self, page: TableCodePage) -> None:
        """所有表格代码页统一接入文档、历史、定位与错误提示。"""
        page.navigate_requested.connect(self.open_code_page)
        page.history_requested.connect(lambda redo: self.redo_current() if redo else self.undo_current())
        page.draft_changed.connect(lambda: self.on_page_modified(page, page.has_pending))
        page.document_changed.connect(lambda: self._on_document_changed(origin=page))
        page.navigation_changed.connect(
            lambda changed: self._on_document_changed(
                origin=page, refresh_navigation=changed
            )
        )
        page.selection_changed.connect(self._on_editor_selection)
        if isinstance(page, CodePage):
            page.call_clicked.connect(self._show_call_for_editor)
        page.cursor_changed.connect(self._update_cursor_status)
        page.validation_failed.connect(lambda message: self._on_page_validation_failed(page, message))

    def show_options(self) -> None:
        """打开 IDE 级选项，并把修改即时应用到所有代码页。"""
        dialog = EditorOptionsDialog(
            self.editor_settings,
            self,
            self.apply_editor_settings,
            theme_id=self.theme_id,
            theme_callback=self.apply_interface_theme,
        )
        dialog.exec()

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """保存并应用跨项目编辑器设置。"""
        self.editor_settings = settings.normalized()
        self.editor_settings_store.save(self.editor_settings)
        self._apply_style()
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, (TableCodePage, ConstantTablePage, DllDeclarationPage)):
                page.apply_editor_settings(self.editor_settings)
        self._update_cursor_status()
        self.statusBar().showMessage("编辑器设置已应用", 3000)

    def _on_page_validation_failed(
        self, page: TableCodePage | ConstantTablePage | DllDeclarationPage, message: str,
    ) -> None:
        """把代码页校验错误同步到统一的底部错误列表。"""
        # 表格单元格提交失败时，错误信号是在活动编辑器仍然存在的同步
        # 调用链中发出的。切换底部错误页会让 Qt 暂时把焦点交给停靠栏，
        # 如果不恢复焦点，用户修正非法名称时键盘输入会落到错误列表。
        focused = QApplication.focusWidget()
        restore_focus = None
        if focused is not None:
            try:
                if focused is page or page.isAncestorOf(focused):
                    restore_focus = focused
            except RuntimeError:
                # 页面正在关闭时 Qt 包装对象可能已经失效，不能阻断错误上报。
                restore_focus = None
        text = f"[代码] {page.page_name}：{message}"
        # 同一轮焦点切换可能触发多次提交失败；重复追加错误文本会迅速
        # 放大底部编辑器的布局开销，看起来像整个代码页被冻结。
        if not self._last_diagnostic_text(text, self.output_panel.errors):
            self.output_panel.errors.appendPlainText(text)
        # 活动声明编辑器提交失败时不能切换到底部错误页：切换会触发
        # 编辑框 FocusOut，再次提交同一非法文本，形成重复报错和焦点抖动，
        # 最终表现为代码页像卡死。错误仍记录到错误列表，但保持当前页。
        active_cell_editor = (
            isinstance(restore_focus, QLineEdit)
            and restore_focus.property("original_value") is not None
        )
        if not active_cell_editor:
            self.show_output_tab("错误列表")
        # 仅在输入层没有拦截时提示；提交错误由编辑器自身保持焦点，
        # 避免每次 FocusOut/提交失败重复播放提示音。
        if not active_cell_editor:
            QApplication.beep()
        if restore_focus is not None and QApplication.focusWidget() is not restore_focus:
            def _restore_editor_focus(widget=restore_focus) -> None:
                try:
                    if widget.isVisible() and widget.isEnabled():
                        widget.setFocus(Qt.FocusReason.OtherFocusReason)
                except RuntimeError:
                    # 页面关闭或编辑器销毁后忽略恢复请求。
                    return

            # 只有错误处理确实改变了焦点时才延后一轮事件恢复。
            QTimer.singleShot(0, _restore_editor_focus)
        self.statusBar().showMessage(message, 7000)

    @staticmethod
    def _last_diagnostic_text(text: str, target) -> bool:
        """判断诊断页末尾是否已经记录相同消息。"""
        document = target.document()
        last = document.lastBlock().text()
        return last == text

    def close_code_tab(self, index):
        if index < 0:
            return
        page = self.code_tabs.widget(index)
        if page is None:
            return
        if page is getattr(self, "support_library_page", None):
            self.code_tabs.removeTab(index)
            self._support_library_tab_index = -1
            if self.support_library_page is not None:
                self.support_library_page.show_empty()
            self.on_code_tab_changed(self.code_tabs.currentIndex())
            return
        if isinstance(page, (TableCodePage, DllDeclarationPage)) and page.has_pending:
            result = QMessageBox.question(
                self, "关闭代码页", f"代码页“{page.page_name}”有尚未同步的输入，是否保存项目？\n放弃仅丢弃当前草稿；已提交到项目的结构修改仍然保留。",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if result == QMessageBox.StandardButton.Cancel:
                return
            if result == QMessageBox.StandardButton.Save:
                self.save_project()
                if self.document.dirty or page.has_pending:
                    return
        if isinstance(page, (TableCodePage, ConstantTablePage, DllDeclarationPage)):
            page.shutdown()
        self.code_tabs.removeTab(index)
        page.deleteLater()
        self.on_code_tab_changed(self.code_tabs.currentIndex())

    def on_code_tab_changed(self, _index):
        current_widget = self.code_tabs.currentWidget()
        previous_widget = self._current_workspace_location
        if current_widget is not previous_widget:
            if (
                not self._restoring_workspace_location
                and previous_widget is not None
                and self.code_tabs.indexOf(previous_widget) >= 0
            ):
                self._workspace_location_history.append(previous_widget)
            self._current_workspace_location = current_widget
        page = self.current_page()
        designer = self.current_form_designer()
        resource_editor = self.current_resource_editor()
        declaration_page = self.current_declaration_page()
        constant_page = self.current_constant_page()
        dll_page = isinstance(current_widget, DllDeclarationPage)
        is_support_info = self.code_tabs.currentWidget() is getattr(self, "support_library_page", None)
        if self.has_open_project:
            self._restore_workspace_panels()
        self.editor_stack.setCurrentWidget(self.code_tabs if page or designer or resource_editor or declaration_page or constant_page or dll_page or is_support_info else
                                          self.empty_editor if self.has_open_project else self.startup_page)
        # 支持库信息标签在工作区初始化阶段创建，项目面板可能尚未建立。
        if not hasattr(self, "project_panel"):
            return
        self.project_panel.locate_action.setEnabled(
            (page is not None and page.document is self.document)
            or (declaration_page is not None and declaration_page.document is self.document)
        )
        if page and page.document is self.document:
            page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
            page.refresh_navigation()
            kind, node_id = ("subroutine", page.subroutine_id) if page.subroutine_id else ("assembly", page.assembly_id)
            self.project_panel.select_node("code_file", page.code_file_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(page.has_pending)
        elif designer is not None:
            kind = "form_component" if designer.selected_component_id else "form"
            node_id = designer.selected_component_id or designer.form_id
            self.project_panel.select_node(kind, node_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(False)
        elif resource_editor is not None:
            resource_id = resource_editor.selected_resource_id()
            kind, node_id = ("resource", resource_id) if resource_id else ("resource_editor", self.document.program.id)
            self.project_panel.select_node(kind, node_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(False)
        elif declaration_page is not None:
            declaration_kind = (
                "global_variables_root"
                if declaration_page.code_file.file_kind == "globals"
                else "types_root"
            )
            self.project_panel.select_node(declaration_kind, self.document.program.id)
            self.property_panel.show_node(self.document.program, "code_file", declaration_page.code_file_id)
            self.property_panel.set_pending(declaration_page.has_pending)
        elif constant_page is not None:
            self.project_panel.select_node("constants_root", self.document.program.id)
            self._display_project_constants_properties()
            self.property_panel.set_pending(False)
        elif dll_page:
            self.project_panel.select_node("dll_commands_root", self.document.program.id)
            self.property_panel.show_node(self.document.program, "dll_commands_root", self.document.program.id)
            self.property_panel.set_pending(False)
        elif not is_support_info:
            self._refresh_properties()
        self._update_cursor_status()

    def _update_cursor_status(self) -> None:
        if not hasattr(self, "cursor_status"):
            return
        page = self.current_page()
        designer = self.current_form_designer()
        declaration = self.current_declaration_page()
        self.cursor_status.setText(
            page.cursor_text() if page else
            f"窗体设计 · {designer.editor.form.name}" if designer else
            "资源编辑" if self.current_resource_editor() is not None else
            {
                "table": "声明表格",
                "e_source": "声明易源码",
                "cpp_source": "声明 C++ 源码",
            }.get(declaration.mode, "声明表格") if declaration is not None else
            "未打开代码页"
        )
        self._update_debug_actions()

    def on_page_modified(self, page: TableCodePage, changed: bool):
        if self._syncing_page:
            return
        self.document.dirty = self.document.dirty or changed
        index = self.code_tabs.indexOf(page)
        if index >= 0:
            self.code_tabs.setTabText(index, page.page_name + (" *" if page.is_modified else ""))
        self.property_panel.set_pending(page.has_pending)
        self._update_window_title()

    def current_page(self) -> CodePage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, CodePage) else None

    def current_form_designer(self) -> FormDesignerPage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, FormDesignerPage) else None

    def current_resource_editor(self) -> ResourceEditorPage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, ResourceEditorPage) else None

    def current_declaration_page(self) -> DeclarationFilePage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, DeclarationFilePage) else None

    def current_constant_page(self) -> ConstantTablePage | None:
        """当前标签为工程常量表时返回该页，供工作区切换判断。"""
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, ConstantTablePage) else None

    def current_table_code_page(self) -> TableCodePage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, TableCodePage) else None

    def current_editor(self) -> CodeEditor | None:
        page = self.current_table_code_page()
        return page.current_editor() if page else None

    def format_current(self) -> None:
        """格式化当前代码页，并将结果留在草稿中供用户撤销或保存。"""
        page = self.current_page()
        if page is None:
            return
        try:
            if page.format_code():
                self.document.dirty = True
                page.draft_changed.emit()
                self._update_tab_titles()
                self.statusBar().showMessage("代码已格式化", 2500)
            else:
                self.statusBar().showMessage("代码已是规范格式", 1800)
        except (TypeError, ValueError) as error:
            page.show_error(str(error))

    def read_current_code_source(self) -> str:
        page = self.current_page()
        if page is None:
            return ""
        return page.read_source()

    def write_current_code_source(self, source: str) -> None:
        page = self.current_page()
        if page is None:
            raise RuntimeError("当前没有打开的代码页")
        page.write_source(source)
        self.refresh_project_tree()

    def sync_page_to_document(
        self,
        page: TableCodePage | ConstantTablePage | DllDeclarationPage,
        *,
        validate: bool = True,
        refresh_ui: bool = True,
    ) -> None:
        if self._syncing_page:
            return
        self._syncing_page = True
        try:
            try:
                page.sync(validate=validate)
            except (OSError, ValueError, KeyError) as error:
                if validate:
                    raise
                # 关闭或切换项目时保留无法解析的草稿，不阻止后续操作。
                self.output_panel.errors.appendPlainText(f"[代码] 关闭时未同步 {page.page_name}：{error}")
        finally:
            self._syncing_page = False
        if refresh_ui:
            self.refresh_project_tree()
            self._update_tab_titles()
            self._update_window_title()

    def sync_all_pages(self, *, validate: bool = True, force: bool = False) -> None:
        changed = False
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, (TableCodePage, ConstantTablePage, DllDeclarationPage)):
                # 页面结构已经实时提交到文档时无需再次遍历所有表格和正文。
                # 运行/编译前只提交确实存在编辑草稿的页面，避免大型项目
                # 每次 F5 都触发完整编辑器同步。
                pending = page.has_pending
                changed = changed or pending
                if not pending and not force:
                    continue
                self.sync_page_to_document(page, validate=validate, refresh_ui=False)
        if changed:
            self.refresh_project_tree()
            self._update_tab_titles()
            self._update_window_title()

    def _update_tab_titles(self, *, refresh_navigation: bool = True):
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, TableCodePage):
                self.code_tabs.setTabText(index, page.page_name + (" *" if page.is_modified else ""))
                self.code_tabs.setTabToolTip(index, f"{page.profile.title} · {page.page_name}")
                if refresh_navigation:
                    page.refresh_navigation()
            elif isinstance(page, FormDesignerPage):
                self.code_tabs.setTabText(index, page.page_name)
                self.code_tabs.setTabToolTip(index, f"DUI 窗体设计器 · {page.editor.form.title}")
            elif isinstance(page, ConstantTablePage):
                self.code_tabs.setTabText(index, page.page_name)
                self.code_tabs.setTabToolTip(index, "工程常量表 · 双击单元格编辑")
            elif isinstance(page, ResourceEditorPage):
                self.code_tabs.setTabText(index, page.page_name)
                self.code_tabs.setTabToolTip(index, "项目资源编辑器")
        self._refresh_properties()

    def _local_history(self, redo: bool) -> bool:
        page = self.current_table_code_page()
        table = page.active_table() if page is not None else self._current_standalone_declaration_table()
        if table and table.cell_delegate.active_editor is not None:
            editor = table.cell_delegate.active_editor
            target = editor.lineEdit() if hasattr(editor, "lineEdit") else editor
            getattr(target, "redo" if redo else "undo")()
            return True
        if page is None or page.file_kind != "code":
            return False
        code_editor = page.current_editor()
        if code_editor is None:
            return False
        pending = page.has_source_drafts if page.mode == "source" else getattr(code_editor, "pending", False)
        available = code_editor.document().isRedoAvailable() if redo else code_editor.document().isUndoAvailable()
        if available and (redo or pending):
            getattr(code_editor, "redo" if redo else "undo")()
            return True
        return False

    def undo_current(self):
        if not self.has_open_project:
            return
        if self._local_history(False):
            return
        try:
            self.sync_all_pages()
            if self.document.undo():
                self.refresh_project_tree()
                self.refresh_open_pages()
                self.output_message("已撤销")
        except (KeyError, ValueError) as error:
            self.statusBar().showMessage(str(error), 7000)

    def redo_current(self):
        if not self.has_open_project:
            return
        if self._local_history(True):
            return
        try:
            self.sync_all_pages()
            if self.document.redo():
                self.refresh_project_tree()
                self.refresh_open_pages()
                self.output_message("已重做")
        except (KeyError, ValueError) as error:
            self.statusBar().showMessage(str(error), 7000)

    def refresh_open_pages(self, *, skip_page: QWidget | None = None):
        code_file_ids = {item.id for item in self.document.program.code_files}
        for index in reversed(range(self.code_tabs.count())):
            page = self.code_tabs.widget(index)
            if isinstance(page, TableCodePage):
                if page.code_file_id not in code_file_ids:
                    page.shutdown()
                    self.code_tabs.removeTab(index)
                    page.deleteLater()
                elif page is not skip_page:
                    page.refresh_from_document()
            elif isinstance(page, FormDesignerPage):
                if self.document.program.find_form(page.form_id) is None:
                    self.code_tabs.removeTab(index)
                    page.deleteLater()
                elif page is not skip_page:
                    page.refresh_from_document()
            elif isinstance(page, (ConstantTablePage, DllDeclarationPage)) and page is not skip_page:
                page.refresh_from_document()
        self._refresh_breakpoint_markers()
        self._update_tab_titles(refresh_navigation=False)
        self._update_window_title()

    def new_code_file(self, relative_directory: str = "", *, use_name_dialog: bool = False, is_class: bool = False):
        if not self.has_open_project:
            return
        try:
            self.sync_all_pages()
            root = self._project_root().resolve()
            directory = (root / relative_directory).resolve()
            if root not in directory.parents and directory != root:
                raise ValueError("代码文件目录必须位于当前项目目录内")
            if use_name_dialog:
                dialog = NewCodeFileDialog(directory, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                target = dialog.target_path.resolve()
                if target.exists():
                    raise ValueError(f"代码文件已存在，不能覆盖：{target}")
            else:
                target = None
            default_name = f"{'类1' if is_class else '代码文件'}{SOURCE_SUFFIX}"
            if relative_directory:
                clean_directory = relative_directory.rstrip("/\\")
                default_name = f"{clean_directory}/{default_name}"
            if target is None:
                selected, _ = QFileDialog.getSaveFileName(
                    self, "新建类" if is_class else "新建代码文件", str(root / default_name),
                    f"SuLang 源码 (*{SOURCE_SUFFIX});;旧版源码 (*.e);;所有文件 (*.*)",
                )
                if not selected:
                    return
                target = Path(selected).resolve()
            if target.suffix.casefold() not in {SOURCE_SUFFIX, ".e"}:
                target = target.with_suffix(SOURCE_SUFFIX)
            if not target.is_relative_to(root):
                raise ValueError("代码文件必须保存到当前项目目录内")
            if target.exists():
                raise ValueError(f"代码文件已存在，不能覆盖：{target}")
            relative_path = target.relative_to(root).as_posix()
            code_file_id = self.document.create_code_file(relative_path=relative_path, is_class=is_class)
            target.parent.mkdir(parents=True, exist_ok=True)
            self.document.save_code_file_source(code_file_id, target)
            self.refresh_project_tree()
            self.open_code_file(code_file_id)
            self.output_message(f"已新建代码文件：{self.document.get_code_file(code_file_id).name}")
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "新建代码文件失败", str(error))

    def new_subroutine(self):
        if not self.has_open_project:
            return
        page = self.current_page()
        if page:
            page.add_subroutine()
            return
        if not self.document.program.assemblies:
            code_file_id = self.document.create_code_file(
                name="程序启动",
                relative_path="程序启动.su",
            )
            code_file = self.document.get_code_file(code_file_id)
            assembly = next(
                item for item in self.document.program.assemblies
                if item.id in code_file.assembly_ids
            )
            routine_name = (
                "_startup"
                if project_metadata.target_kind(self.document.program.metadata) == "executable"
                else None
            )
            node_id = AssemblyEditor(self.document, assembly.id).add_subroutine(routine_name)
            self._open_new_subroutine_for_edit(node_id)
            return
        # 空白项目可以先录入全局变量或数据类型，此时程序集已经存在，
        # 但还没有函数源码文件。复用该程序集创建首个函数文件，避免子程序无归属。
        declaration_assembly = next((
            assembly for assembly in self.document.program.assemblies
            if self.document.program.code_file_for_assembly(assembly.id) is None
        ), None)
        if declaration_assembly is not None:
            code_file_id = self.document.create_code_file(
                name="程序启动",
                relative_path="程序启动.su",
                assembly_id=declaration_assembly.id,
            )
            node_id = AssemblyEditor(self.document, declaration_assembly.id).add_subroutine(
                "_startup"
                if project_metadata.target_kind(self.document.program.metadata) == "executable"
                else None
            )
            self._open_new_subroutine_for_edit(node_id)
            return
        commands = AssemblyEditor(self.document, self.document.program.assemblies[0].id)
        node_id = commands.add_subroutine()
        self._open_new_subroutine_for_edit(node_id)

    def _close_all_tabs_without_prompt(self):
        while self.code_tabs.count():
            index = 0
            page = self.code_tabs.widget(index)
            if isinstance(page, TableCodePage):
                page.shutdown()
            self.code_tabs.removeTab(index)
            if page and page is not getattr(self, "support_library_page", None):
                page.deleteLater()


    def _current_standalone_declaration_table(self) -> StructureTableView | None:
        page = self.code_tabs.currentWidget()
        return page.active_table() if isinstance(page, (ConstantTablePage, DllDeclarationPage)) else None

    def cut_current(self):
        page = self.current_table_code_page()
        if page:
            page.clipboard_action("cut")
        elif (designer := self.current_form_designer()) is not None:
            designer.clipboard_action("cut")
        elif (table := self._current_standalone_declaration_table()) is not None:
            table.cut()

    def copy_current(self):
        page = self.current_table_code_page()
        if page:
            page.clipboard_action("copy")
        elif (designer := self.current_form_designer()) is not None:
            designer.clipboard_action("copy")
        elif (table := self._current_standalone_declaration_table()) is not None:
            table.copy()

    def paste_current(self):
        page = self.current_table_code_page()
        if page:
            page.clipboard_action("paste")
        elif (designer := self.current_form_designer()) is not None:
            designer.clipboard_action("paste")
        elif (table := self._current_standalone_declaration_table()) is not None:
            table.paste()

    def rename_current(self):
        page = self.current_page()
        if page:
            page.rename_at_cursor()
        elif self.current_form_designer() is not None:
            self.property_dock.show()
            self.property_dock.raise_()
            self.property_panel.focus_form_name()

    def _update_window_title(self):
        name = (self.current_file.name if self.current_file else self.document.program.name) if self.has_open_project else "未打开项目"
        marker = " *" if self.document.dirty else ""
        self.setWindowTitle(f"SuLang IDE · 速语言转 C++ - {name}{marker}")
        if hasattr(self, "document_status"):
            self.document_status.setText("未打开项目" if not self.has_open_project else "未保存修改" if self.document.dirty else ("已保存" if self.current_file else "未保存到文件"))
            self.document_status.setToolTip("未打开项目" if not self.has_open_project else str(self.current_file) if self.current_file else "项目尚未保存到文件")
        self._update_debug_actions()

    def show_agent(self) -> None:
        """首次打开时才加载系统插件，保持欢迎页启动成本稳定。"""
        if not hasattr(self, "plugin_manager"):
            from plugins.manager import PluginManager
            from ui.plugin_host import IdePluginHost

            self.plugin_manager = PluginManager(IdePluginHost(self))
        if not hasattr(self, "agent_dock"):
            from plugins.manager import AI_AGENT

            previous_updates = self.updatesEnabled()
            self.setUpdatesEnabled(False)
            dock = None
            try:
                plugin = self.plugin_manager.load(AI_AGENT)
                dock = QDockWidget("AI Agent", self)
                dock.setObjectName("AgentDock")
                # 停靠区与主窗口同时延迟恢复绘制，避免 WebEngine 首次启动触发中间帧闪烁。
                dock.setUpdatesEnabled(False)
                dock.setWidget(plugin.widget(dock))
                self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
                self.tabifyDockWidget(self.property_dock, dock)
                # 完整挂载成功后再发布属性，避免异常后留下无法重新打开的空停靠区。
                self.agent_dock = dock
            except Exception:
                # 插件可能已经创建了面板；卸载后再次打开才能获得完整的新实例。
                self.plugin_manager.unload(AI_AGENT.id)
                if dock is not None:
                    self.removeDockWidget(dock)
                    dock.deleteLater()
                raise
            finally:
                QTimer.singleShot(0, lambda: self._restore_agent_updates(previous_updates))
        self.agent_dock.show()
        self.agent_dock.raise_()

    def _restore_agent_updates(self, enabled: bool = True) -> None:
        """恢复 Agent 停靠区和主窗口绘制，确保首次打开只提交一次可见布局。"""
        if hasattr(self, "agent_dock"):
            self.agent_dock.setUpdatesEnabled(True)
        self.setUpdatesEnabled(enabled)
        self.update()

    def show_about(self):
        QMessageBox.about(self, "关于",
                          f"SuLang（速语言）IDE\nPython {sys.version_info.major}.{sys.version_info.minor} + PySide6\nAST 驱动项目编辑器")

    def closeEvent(self, event):
        if self._execution_active():
            answer = QMessageBox.question(self, "退出 IDE", "仍有构建或程序运行，停止并退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            # 统一走构建线程的生命周期入口：中断、等待并在安全时释放引用。
            # 清理超时仍保留窗口，避免销毁正在运行的 QThread。
            if not self._shutdown_build_worker():
                self.statusBar().showMessage("构建仍在执行，已取消关闭；任务结束后可再次退出", 5000)
                event.ignore()
                return
        if not self._save_on_close():
            event.ignore()
            return
        if hasattr(self, "plugin_manager"):
            self.plugin_manager.shutdown()
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._close_debug_session()
        self.process_runner.shutdown()
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, TableCodePage):
                page.shutdown()
        event.accept()

    def _apply_style(self):
        """应用当前界面主题；编辑器配色仍允许用户在选项里单独覆盖。"""
        palette = themes.apply_theme(
            self,
            self.theme_id,
            themes.with_editor_overrides(self.theme_id, "", self.editor_settings),
        )
        self.theme_palette = palette
        self._refresh_action_icons()
        self.property_panel.apply_editor_settings(self.editor_settings)
        self.support_library_page.apply_editor_settings(self.editor_settings)
        for index in range(self.code_tabs.count()):
            name = self.code_tabs.tabBar().tabData(index)
            if isinstance(name, str):
                self.code_tabs.setTabIcon(index, self._code_tab_icons.icon(name))

    def apply_interface_theme(self, theme_id: str) -> None:
        """切换浅色/深色主题：持久化、刷新界面，编辑器配色未自定义时跟随主题。"""
        if theme_id not in themes.theme_ids():
            raise ValueError(f"未知主题：{theme_id}")
        follow_defaults = any(
            themes.editor_colors_match_defaults(self.editor_settings, candidate)
            for candidate in themes.theme_ids()
        )
        themes.save_theme_id(theme_id)
        self.theme_id = theme_id
        if follow_defaults:
            defaults = themes.editor_defaults(theme_id)
            self.editor_settings = replace(
                self.editor_settings, **defaults
            )
            self.editor_settings_store.save(self.editor_settings)
            for index in range(self.code_tabs.count()):
                page = self.code_tabs.widget(index)
                if isinstance(page, (TableCodePage, ConstantTablePage, DllDeclarationPage)):
                    page.apply_editor_settings(self.editor_settings)
        themes.set_current_semantic(theme_id)
        self._apply_style()
        for tree in (self.project_tree, self.library_tree, self.project_panel.syntax_tree):
            tree.refresh_node_icons()


