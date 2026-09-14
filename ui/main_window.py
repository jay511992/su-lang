from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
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
from debug.session import DebugState
from model.ast import Assembly, Program
from model.editor_settings import EditorSettings
from model.project_templates import create_project, template_by_id
from modules.core_syntax import syntax_by_name
from modules.loader import ModuleLoader
from modules.syntax_registry import build_syntax_registry
from project_formats import PROJECT_SUFFIX, SOURCE_SUFFIX, project_path
from services.build_service import BuildService
from services.debug_service import DebugService
from services.project_service import ProjectService
from state.structure_editor import AssemblyEditor
from storage.editor_settings import EditorSettingsStore
from storage.recent_projects import RecentProjects
from ui.build_mixin import BuildMixin
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.debug_mixin import DebugMixin
from ui.icons import SolutionIcons
from ui.new_code_file_dialog import NewCodeFileDialog
from ui.options_dialog import EditorOptionsDialog
from ui.panels import NODE_ROLE, OutputPanel, ProjectPanel, PropertyPanel, SupportLibraryPage
from ui.process_runner import ProcessRunner
from ui.project_dialogs import ModuleReferenceDialog
from ui.project_template_dialog import ProjectTemplateDialog
from ui.startup_page import StartupPage
from ui.toolbar_controls import ToolbarComboBox


class MainWindow(QMainWindow, BuildMixin, DebugMixin):
    def __init__(self):
        super().__init__()
        self.project_service = ProjectService()
        self.build_service = BuildService()
        self._startup_document = self.project_service.create(Program(name=""))
        self.document = self._startup_document
        self.module_loader = ModuleLoader()
        self.module_registry = self.module_loader.discover(
            self.module_loader.default_directories(
                application_root=ide_application_root()
            )
        )
        self.syntax_registry = build_syntax_registry(self.module_registry)
        self.build_configuration = BuildConfiguration.from_dict(
            self.document.program.metadata.get("build_configuration")
        )
        self.current_file: Path | None = None
        self._syncing_page = False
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
        self._preserve_debug_output = False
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
        self.process_runner.active_changed.connect(lambda _active: self._update_debug_actions())
        self.process_runner.command_started.connect(self._on_process_command)
        self.process_runner.output.connect(self._on_process_output)
        self.process_runner.diagnostic.connect(lambda code, message: self.output_message(f"[{code}] {message}"))
        self.process_runner.finished.connect(self._on_process_finished)
        self._updating_build_controls = False
        self.setObjectName("MainWindow")
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.setWindowTitle("SuLang IDE · 速语言转 C++ - 未打开项目")
        self.resize(1400, 900)
        self.setMinimumSize(920, 580)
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

    def _autosave_document(self) -> None:
        if not self.has_open_project or not self.document.dirty:
            return
        try:
            self.document.autosave()
        except OSError as error:
            self.statusBar().showMessage(f"自动保存失败：{error}", 5000)

    def _apply_runtime_configuration(self) -> None:
        self.autosave_timer.setInterval(self.build_configuration.autosave_interval * 1000)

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
        self.support_library_page = SupportLibraryPage(self.module_registry, self)
        self._support_library_tab_index = -1
        self._ensure_support_library_tab()
        self.home_tab_button = QToolButton(self.code_tabs)
        self.home_tab_button.setObjectName("HomeTabButton")
        self.home_tab_button.setAutoRaise(True)
        self.home_tab_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_DirHomeIcon))
        self.home_tab_button.setIconSize(QSize(16, 16))
        self.home_tab_button.setToolTip("首页")
        self.home_tab_button.setAccessibleName("首页")
        self.home_tab_button.clicked.connect(self.show_startup_page)
        self.code_tabs.setCornerWidget(self.home_tab_button, Qt.Corner.BottomLeftCorner)
        self.setCentralWidget(self.editor_stack)

        self.project_panel = ProjectPanel()
        self.project_tree = self.project_panel.tree
        self.left_tabs = self.project_panel.tabs
        self.library_tree = self.project_panel.library_tree
        self.project_panel.set_support_libraries(list(self.module_registry.modules.values()))
        self.project_panel.support_library_selected.connect(self._show_support_library)
        self.project_panel.core_syntax_selected.connect(self._show_core_syntax)
        self.project_panel.node_selected.connect(self._on_node_selected)
        self.project_panel.node_activated.connect(self._on_node_activated)
        self.project_panel.context_node_selected.connect(self._on_context_node_selected)
        self.project_panel.node_action_requested.connect(self._on_project_node_action)
        self.project_panel.locate_current_requested.connect(self.locate_current_code_file)
        self.project_dock = self._make_dock("解决方案资源管理器", "ProjectDock", self.project_panel)

        self.property_panel = PropertyPanel()
        self.property_dock = self._make_dock("属性", "PropertyDock", self.property_panel)

        self.output_panel = OutputPanel()
        for page in (self.output_panel.errors, self.output_panel.output):
            page.location_activated.connect(self._open_diagnostic_location)
        self.output_panel.breakpoints.breakpoint_activated.connect(self._navigate_to_breakpoint)
        self.bottom_tabs = self.output_panel.tabs
        self.output = self.output_panel.output
        self.bottom_dock = self._make_dock("输出", "OutputDock", self.output_panel)
        self.output_dock = self.bottom_dock
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.BottomDockWidgetArea)

        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.refresh_project_tree()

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
        for dock, area in (
            (self.project_dock, Qt.DockWidgetArea.LeftDockWidgetArea),
            (self.property_dock, Qt.DockWidgetArea.RightDockWidgetArea),
            (self.bottom_dock, Qt.DockWidgetArea.BottomDockWidgetArea),
        ):
            dock.setFloating(False)
            self.removeDockWidget(dock)
            self.addDockWidget(area, dock)
            dock.show()
        self.resizeDocks([self.project_dock, self.property_dock], [280, 250], Qt.Orientation.Horizontal)
        self.resizeDocks([self.bottom_dock], [190], Qt.Orientation.Vertical)
        self.left_tabs.setCurrentIndex(0)
        self.toolbar.show()
        self.debug_toolbar.show()

    def refresh_project_tree(self):
        self.build_configuration = self._effective_build_configuration()
        if self.has_open_project:
            self.project_panel.refresh(self.document.program, self.build_configuration)
        else:
            self.project_panel.clear_project()
        self.breakpoints = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage) and page.document is self.document:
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
        page = self.current_page()
        if page and self.property_panel.selection == ("subroutine", page.subroutine_id):
            self.property_panel.set_pending(page.has_pending)

    def _create_actions(self):
        self.new_action = QAction("新建项目", self, shortcut=QKeySequence.New, triggered=self.new_project)
        self.open_action = QAction("打开项目…", self, shortcut=QKeySequence.Open, triggered=self.open_project)
        self.save_action = QAction("保存", self, shortcut=QKeySequence.Save, triggered=self.save_project)
        self.save_all_action = QAction("全部保存", self, shortcut="Ctrl+Shift+S", triggered=self.save_project)
        self.save_as_action = QAction("另存为…", self, triggered=self.save_as_project)
        self.save_source_action = QAction("导出源码…", self, triggered=self.save_source_file)
        self.exit_action = QAction("退出", self, shortcut=QKeySequence.Quit, triggered=self.close)
        self.undo_action = QAction("撤销", self, shortcut=QKeySequence.Undo, triggered=self.undo_current)
        self.redo_action = QAction("重做", self, shortcut="Ctrl+Y", triggered=self.redo_current)
        self.cut_action = QAction("剪切", self, shortcut=QKeySequence.Cut, triggered=self.cut_current)
        self.copy_action = QAction("复制", self, shortcut=QKeySequence.Copy, triggered=self.copy_current)
        self.paste_action = QAction("粘贴", self, shortcut=QKeySequence.Paste, triggered=self.paste_current)
        self.rename_action = QAction("重命名标识符", self, shortcut="Ctrl+R", triggered=self.rename_current)
        self.format_action = QAction("格式化代码", self, shortcut="Ctrl+K, Ctrl+F", triggered=self.format_current)
        self.run_action = QAction("启动调试", self, shortcut="F5", triggered=self.run_project)
        self.start_without_debug_action = QAction("开始执行（不调试）", self, shortcut="Ctrl+F5", triggered=self.start_without_debug)
        self.check_action = QAction("检查项目", self, shortcut="Ctrl+Alt+F7", triggered=self.check_project)
        self.generate_cpp_action = QAction("生成 C++ 工程", self, shortcut="Ctrl+F7", triggered=self.generate_cpp_project)
        self.export_cpp_action = QAction("导出 C++ 项目…", self, triggered=self.export_cpp_project)
        self.build_action = QAction("编译", self, shortcut="Ctrl+Shift+B", triggered=self.build_cpp_project)
        self.rebuild_action = QAction("重新构建", self, triggered=lambda: self.build_cpp_project("rebuild"))
        self.clean_action = QAction("清理构建", self, triggered=lambda: self.build_cpp_project("clean"))
        self.restart_debug_action = QAction("重新启动（不调试）", self, shortcut="Ctrl+Shift+F5", triggered=self.restart_debug)
        self.break_debug_action = QAction("中断调试", self, triggered=self.break_debug)
        self.stop_action = QAction("停止", self, shortcut="Shift+F5", triggered=self.stop_project)
        self.stop_action.setEnabled(False)
        self.step_over_action = QAction("单步跳过", self, shortcut="F10", triggered=lambda: self.debug_step("单步跳过"))
        self.step_into_action = QAction("单步执行", self, shortcut="F11", triggered=lambda: self.debug_step("单步执行"))
        self.step_out_action = QAction("跳出函数", self, shortcut="Shift+F11", triggered=lambda: self.debug_step("跳出函数"))
        self.breakpoint_action = QAction("切换断点", self, shortcut="F9")
        self.breakpoint_action.triggered.connect(self.toggle_current_breakpoint)
        self.remove_breakpoints_action = QAction("删除所有断点", self, shortcut="Ctrl+Shift+F9")
        self.remove_breakpoints_action.triggered.connect(self.remove_all_breakpoints)
        self.environment_action = QAction("项目环境…", self, shortcut="Alt+Enter", triggered=self.configure_build_environment)
        self.detect_environment_action = QAction("检测开发环境", self, triggered=self.detect_build_environment)
        self.options_action = QAction("选项…", self, triggered=self.show_options)
        self.show_call_stack_action = QAction("调用堆栈", self, triggered=lambda: self.show_output_tab("调用表"))
        self.show_variables_action = QAction("局部变量", self, triggered=lambda: self.show_output_tab("变量表"))
        self.show_breakpoints_action = QAction("断点", self, shortcut="Ctrl+Alt+B",
                                               triggered=lambda: self.show_output_tab("断点"))
        self.evaluate_action = QAction("求值表达式…", self, triggered=self.evaluate_debug_expression)
        self.set_value_action = QAction("修改变量值…", self, triggered=self.set_debug_value)
        self.show_errors_action = QAction("错误列表", self, triggered=lambda: self.show_output_tab("错误列表"))
        self.new_page_action = QAction("新建子程序", self, shortcut="Ctrl+Shift+N", triggered=self.new_subroutine)
        self.new_file_action = QAction("新建代码文件", self, shortcut="Ctrl+Alt+N", triggered=lambda: self.new_code_file())
        self.add_reference_action = QAction("添加模块引用", self, shortcut="Ctrl+Alt+R", triggered=self.add_module_reference)
        self.close_page_action = QAction("关闭代码页", self, shortcut="Ctrl+W", triggered=self.close_current_page)
        self.startup_action = QAction("启动页", self, shortcut="Ctrl+Alt+Home", triggered=self.show_startup_page)
        self.next_page_action = QAction("下一个代码页", self, shortcut="Ctrl+Tab", triggered=lambda: self.cycle_page(1))
        self.previous_page_action = QAction("上一个代码页", self, shortcut="Ctrl+Shift+Tab", triggered=lambda: self.cycle_page(-1))
        self.about_action = QAction("关于", self, triggered=self.show_about)
        self.project_panel_action = self.project_dock.toggleViewAction()
        self.project_panel_action.setShortcut("Ctrl+B")
        self.property_panel_action = self.property_dock.toggleViewAction()
        self.property_panel_action.setShortcut("Ctrl+Shift+F")
        self.bottom_panel_action = self.bottom_dock.toggleViewAction()
        self.bottom_panel_action.setShortcut("Ctrl+`")
        self.reset_layout_action = QAction("恢复默认布局", self, triggered=self.reset_layout)
        for action, standard_icon in (
            (self.new_action, QStyle.StandardPixmap.SP_FileIcon),
            (self.open_action, QStyle.StandardPixmap.SP_DirOpenIcon),
            (self.save_action, QStyle.StandardPixmap.SP_DialogSaveButton),
            (self.undo_action, QStyle.StandardPixmap.SP_ArrowBack),
            (self.redo_action, QStyle.StandardPixmap.SP_ArrowForward),
            (self.run_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.start_without_debug_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.check_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.generate_cpp_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.build_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.restart_debug_action, QStyle.StandardPixmap.SP_BrowserReload),
            (self.stop_action, QStyle.StandardPixmap.SP_DialogCancelButton),
            (self.new_page_action, QStyle.StandardPixmap.SP_FileDialogNewFolder),
            (self.new_file_action, QStyle.StandardPixmap.SP_FileIcon),
        ):
            action.setIcon(self.style().standardIcon(standard_icon))
        for action in (self.new_action, self.open_action, self.save_action, self.new_file_action, self.new_page_action,
                       self.generate_cpp_action, self.build_action, self.run_action, self.check_action):
            action.setToolTip(f"{action.text()}  {action.shortcut().toString()}")
        icons = SolutionIcons()
        for action, icon in (
            (self.new_action, "code_file"), (self.open_action, "source_folder"),
            (self.save_action, "save"), (self.save_all_action, "save_all"), (self.save_source_action, "generated_root"),
            (self.undo_action, "undo"), (self.redo_action, "redo"),
            (self.cut_action, "cut"), (self.copy_action, "copy"), (self.paste_action, "paste"),
            (self.new_file_action, "code_file"), (self.new_page_action, "subroutine"), (self.add_reference_action, "references_root"),
            (self.run_action, "run"), (self.start_without_debug_action, "run"), (self.stop_action, "stop"),
            (self.restart_debug_action, "restart"), (self.break_debug_action, "pause"),
            (self.step_over_action, "step_over"), (self.step_into_action, "step_into"), (self.step_out_action, "step_out"),
            (self.breakpoint_action, "breakpoint"), (self.remove_breakpoints_action, "breakpoint"),
            (self.show_breakpoints_action, "breakpoint"),
            (self.build_action, "build_root"), (self.rebuild_action, "restart"), (self.clean_action, "clean"),
            (self.check_action, "check"), (self.generate_cpp_action, "generated_root"),
            (self.environment_action, "settings"), (self.detect_environment_action, "search"),
            (self.options_action, "settings"),
            (self.show_call_stack_action, "assembly"), (self.show_variables_action, "variable"),
        ):
            action.setIcon(icons.icon(icon))
            action.setToolTip(f"{action.text()}  {action.shortcut().toString()}".strip())
        self.run_action.setToolTip("F5 · 使用当前配置启动调试，进度和错误显示在输出日志")
        self.stop_action.setToolTip("Shift+F5 · 停止当前调试、运行或构建")
        for action in (self.break_debug_action, self.step_over_action, self.step_into_action,
                       self.step_out_action):
            action.setToolTip(f"{action.text()}：需要配置调试适配器（GDB/LLDB）")
        self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        self.remove_breakpoints_action.setToolTip("删除当前工程全部断点")
        self.start_without_debug_action.setToolTip("Ctrl+F5 · 执行环境设置中的已有程序，不自动构建")

    def close_current_page(self) -> None:
        index = self.code_tabs.currentIndex()
        if index >= 0:
            self.close_code_tab(index)

    def cycle_page(self, direction: int) -> None:
        count = self.code_tabs.count()
        if count:
            self.code_tabs.setCurrentIndex((self.code_tabs.currentIndex() + direction) % count)

    def _create_menus(self):
        file_menu = self.menuBar().addMenu("文件(&F)")
        for action in (self.new_action, self.open_action, self.save_action, self.save_all_action, self.save_as_action, self.save_source_action):
            file_menu.addAction(action)
        file_menu.addSeparator()
        file_menu.addAction(self.exit_action)

        edit_menu = self.menuBar().addMenu("编辑(&E)")
        for action in (self.undo_action, self.redo_action):
            edit_menu.addAction(action)
        edit_menu.addSeparator()
        for action in (self.cut_action, self.copy_action, self.paste_action):
            edit_menu.addAction(action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.format_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.rename_action)

        view_menu = self.menuBar().addMenu("视图(&V)")
        for action in (self.project_panel_action, self.property_panel_action, self.bottom_panel_action):
            view_menu.addAction(action)
        view_menu.addAction(self.show_errors_action)
        view_menu.addAction(self.startup_action)
        self.toolbars_menu = view_menu.addMenu("工具栏")
        self.toolbars_menu.addAction(self.toolbar.toggleViewAction())
        self.toolbars_menu.addAction(self.debug_toolbar.toggleViewAction())
        view_menu.addSeparator()
        view_menu.addAction(self.reset_layout_action)

        project_menu = self.menuBar().addMenu("项目(&P)")
        for action in (self.new_file_action, self.new_page_action, self.add_reference_action):
            project_menu.addAction(action)
        project_menu.addSeparator()
        project_menu.addAction(self.save_source_action)
        project_menu.addAction(self.environment_action)

        build_menu = self.menuBar().addMenu("构建(&B)")
        build_menu.addAction(self.generate_cpp_action)
        build_menu.addAction(self.export_cpp_action)
        build_menu.addAction(self.build_action)
        build_menu.addAction(self.rebuild_action)
        build_menu.addAction(self.clean_action)
        build_menu.addAction(self.stop_action)
        build_menu.addSeparator()
        build_menu.addAction(self.check_action)
        build_menu.addAction(self.environment_action)

        debug_menu = self.menuBar().addMenu("调试(&D)")
        debug_menu.addAction(self.run_action)
        debug_menu.addAction(self.start_without_debug_action)
        debug_menu.addAction(self.restart_debug_action)
        debug_menu.addAction(self.break_debug_action)
        debug_menu.addAction(self.stop_action)
        debug_menu.addSeparator()
        debug_menu.addAction(self.step_over_action)
        debug_menu.addAction(self.step_into_action)
        debug_menu.addAction(self.step_out_action)
        debug_menu.addSeparator()
        debug_menu.addAction(self.breakpoint_action)
        debug_menu.addAction(self.remove_breakpoints_action)
        debug_windows_menu = debug_menu.addMenu("窗口")
        debug_windows_menu.addAction(self.show_breakpoints_action)
        debug_windows_menu.addAction(self.show_call_stack_action)
        debug_windows_menu.addAction(self.show_variables_action)
        debug_windows_menu.addAction(self.evaluate_action)
        debug_windows_menu.addAction(self.set_value_action)
        debug_menu.addSeparator()
        debug_menu.addAction(self.environment_action)

        tools_menu = self.menuBar().addMenu("工具(&T)")
        tools_menu.addAction(self.add_reference_action)
        tools_menu.addAction(self.environment_action)
        tools_menu.addAction(self.detect_environment_action)
        tools_menu.addSeparator()
        tools_menu.addAction(self.options_action)

        window_menu = self.menuBar().addMenu("窗口(&W)")
        for action in (self.close_page_action, self.next_page_action, self.previous_page_action):
            window_menu.addAction(action)
        self.menuBar().addMenu("帮助(&H)").addAction(self.about_action)

    def _create_toolbar(self):
        self.toolbar = QToolBar("主工具栏", self)
        self.toolbar.setObjectName("MainToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setFloatable(False)
        self.toolbar.setAllowedAreas(Qt.ToolBarArea.TopToolBarArea)
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.new_button = self._add_toolbar_menu(self.toolbar, self.new_action, (
            self.new_action, self.new_file_action, self.new_page_action, None, self.add_reference_action,
        ))
        for action in (self.open_action, self.save_action, self.save_all_action):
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
        self.configuration_combo.setToolTip("调试/发布模式")
        self.platform_combo = ToolbarComboBox()
        self.platform_combo.setObjectName("BuildPlatformCombo")
        self.platform_combo.addItems(("32 位", "64 位"))
        self.platform_combo.setToolTip("选择目标平台")
        self.platform_combo.setAccessibleName("目标平台")
        self.platform_combo.currentTextChanged.connect(self._platform_changed)
        self.platform_combo.setToolTip("目标系统位数")
        self.toolbar.addSeparator()

        for action in (self.generate_cpp_action, self.build_action, self.rebuild_action,
                       self.clean_action, self.check_action):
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
        self.debug_toolbar.addAction(self.stop_action)
        self.debug_toolbar.addAction(self.build_action)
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
        self.startup_page.refresh()

    def _show_support_library(self, module_id: str, symbol_kind: str = "library", symbol_name: str = "") -> None:
        """在中央编辑区域打开支持库详情，避免把复杂信息塞进右侧属性栏。"""
        manifest = self.module_registry.get(module_id)
        if manifest is None:
            self.support_library_page.show_empty()
            return
        if symbol_kind in {"library", "group"}:
            self.support_library_page.show_manifest(manifest)
        else:
            self.support_library_page.show_symbol(manifest, symbol_kind, symbol_name)
        self._ensure_support_library_tab()
        self.code_tabs.setCurrentWidget(self.support_library_page)
        self.property_panel.display("支持库", [("名称", manifest.name), ("ID", manifest.id),
                                             ("版本", manifest.version), ("类型", manifest.kind)])

    def _show_core_syntax(self, name: str) -> None:
        syntax = syntax_by_name(name)
        if syntax is None:
            return
        self.support_library_page.show_syntax(syntax)
        self._ensure_support_library_tab()
        self.code_tabs.setCurrentWidget(self.support_library_page)
        self.property_panel.display("系统语法", [("命令名称", syntax.name), ("英文名称", syntax.english_name),
                                                  ("命令类别", syntax.category)])

    def _ensure_support_library_tab(self) -> None:
        """确保信息页作为中央标签存在，不覆盖其他代码标签。"""
        # 项目切换会移除信息标签，但页面对象需要复用，不能 deleteLater。
        index = self.code_tabs.indexOf(self.support_library_page)
        if index < 0:
            index = self.code_tabs.addTab(self.support_library_page, "支持库信息")
            self.code_tabs.setTabToolTip(index, "支持库和系统语法详细信息")
        self._support_library_tab_index = index

    def open_project_path(self, file_name: str) -> bool:
        path = Path(file_name)
        if not path.exists():
            QMessageBox.warning(self, "项目不存在", f"找不到项目文件：{path}")
            return False
        if self._execution_active() or not self._confirm_discard_or_save():
            return False
        try:
            document = self.project_service.open(path)
            if document.has_autosave():
                answer = QMessageBox.question(
                    self,
                    "发现自动保存草稿",
                    f"检测到项目存在自动保存草稿，是否恢复？\n{document.autosave_path()}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if answer == QMessageBox.StandardButton.Yes:
                    self.project_service.recover(document)
                    self.statusBar().showMessage("已恢复自动保存草稿，请保存项目", 5000)
                else:
                    self.project_service.discard_recovery(document)
            self._launch_debug_after_config = False
            self._clear_pending_debug()
            self.document = document
            self.current_file = document.path
            if document.load_diagnostics:
                self.output_panel.errors.clear()
                self.output_panel.errors.appendPlainText("项目打开时发现代码问题（未阻止打开）：")
                self.output_panel.errors.appendPlainText("\n".join(
                    f"[代码] {message}" for message in document.load_diagnostics
                ))
            # 项目目录中的 modules/lib 也参与支持库和语法注册，便于项目携带
            # 私有支持库；全局同 ID 支持库保持 IDE 版本优先。
            project_registry = self.module_loader.discover(
                self.module_loader.default_directories(
                    project_root=path.parent,
                    application_root=ide_application_root(),
                )
            )
            for module_id, manifest in project_registry.modules.items():
                if self.module_registry.get(module_id) is None:
                    self.module_registry.register(manifest)
            self.syntax_registry = build_syntax_registry(self.module_registry)
            if hasattr(self, "project_panel"):
                self.project_panel.set_support_libraries(list(self.module_registry.modules.values()))
            self._close_all_tabs_without_prompt()
            self.refresh_project_tree()
            first_file = next(iter(self.document.program.code_files), None)
            if first_file:
                self.open_code_file(first_file.id)
            else:
                self.on_code_tab_changed(-1)
            self.recent_projects.add(path)
            self.startup_page.refresh()
            self._update_window_title()
            self.output_message(f"已打开：{path}")
            if document.load_diagnostics:
                self.show_output_tab("错误列表")
            return True
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "打开失败", str(error))
            return False

    def _add_toolbar_menu(
        self, toolbar: QToolBar, action: QAction, entries: tuple[QAction | None, ...],
    ) -> QToolButton:
        toolbar.addAction(action)
        button = toolbar.widgetForAction(action)
        menu = QMenu(button)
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
        self.stop_action.setEnabled(active)
        self.restart_debug_action.setEnabled(project_open and (not active or self._process_kind == "run") and (bool(self.build_configuration.executable) or self.document.program.metadata.get("target_kind", "executable") == "executable"))
        for action in (self.run_action, self.start_without_debug_action, self.build_action, self.rebuild_action,
                       self.clean_action, self.generate_cpp_action, self.check_action, self.environment_action,
                       self.export_cpp_action, self.save_action, self.save_all_action,
                       self.save_as_action, self.save_source_action, self.new_file_action, self.new_page_action,
                       self.add_reference_action, self.undo_action, self.redo_action):
            action.setEnabled(project_open and not active)
        for action in (self.new_action, self.open_action):
            action.setEnabled(not active)
        stopped = debug_active and self.debug_session.state == DebugState.STOPPED
        self.break_debug_action.setEnabled(debug_active and not stopped)
        for action in (self.step_over_action, self.step_into_action, self.step_out_action):
            action.setEnabled(stopped)
            if not debug_active:
                action.setToolTip(f"{action.text()}：需要配置调试适配器（GDB/LLDB）")
        current_page = self.current_page()
        for action in (self.close_page_action, self.next_page_action, self.previous_page_action,
                       self.cut_action, self.copy_action, self.paste_action, self.rename_action):
            action.setEnabled(project_open and current_page is not None)
        # Breakpoints can be inspected/edited while a debugger is paused,
        # matching Visual Studio's behavior; while the target is running the
        # source model remains locked.
        breakpoint_editable = (not self.process_runner.active and
                               current_page is not None and current_page.current_editor() is not None and
                               (not debug_active or stopped))
        self.breakpoint_action.setEnabled(breakpoint_editable)
        if not self.breakpoint_action.isEnabled():
            self.breakpoint_action.setToolTip("F9：请打开代码页，并在程序停止或暂停时设置断点")
        else:
            self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        self.remove_breakpoints_action.setEnabled(project_open and not self.process_runner.active and (not debug_active or stopped))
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
        page = self.current_page()
        if page is not None and page.document is self.document:
            self.project_dock.show()
            self.project_dock.raise_()
            self.project_panel.select_node("code_file", page.code_file_id, reveal=True)
            self.property_panel.show_node(self.document.program, "code_file", page.code_file_id)
            self.property_panel.set_pending(page.has_pending)
            self.project_tree.setFocus()

    def _on_context_node_selected(self, kind: str, node_id: str) -> None:
        self.property_panel.show_node(self.document.program, kind, node_id)
        page = self.current_page()
        self.property_panel.set_pending(bool(page and page.has_pending))

    def _on_project_node_action(self, command: str, kind: str, node_id: str) -> None:
        if not self.has_open_project:
            return
        try:
            if command == "open_code_file":
                self.open_code_file(node_id)
            elif command == "open_source":
                self.open_code_file(node_id)
                page = self.current_page()
                if page is not None:
                    page.set_mode("source")
            elif command == "open_code_page":
                self.open_code_page(node_id)
            elif command == "open_symbol":
                self.open_symbol_from_tree(kind, node_id)
            elif command == "show_properties":
                self.property_dock.show()
                self.property_dock.raise_()
                self.property_panel.show_node(self.document.program, kind, node_id)
            elif command == "new_code_file":
                self.new_code_file_for_node(kind, node_id)
            elif command == "new_source_folder":
                self.new_source_folder_for_node(kind, node_id)
            elif command == "add_module_reference":
                self.add_module_reference()
            elif command == "new_subroutine":
                self.new_subroutine_for_node(kind, node_id)
            elif command in {"add_global_variable", "add_parameter", "add_variable"}:
                section = {
                    "add_global_variable": "global_variables",
                    "add_parameter": "parameters",
                    "add_variable": "variables",
                }[command]
                self.add_declaration_for_node(kind, node_id, section)
            elif command == "rename_code_file":
                self.rename_code_file(node_id)
            elif command == "remove_code_file":
                self.remove_code_file(node_id)
            elif command == "delete_subroutine":
                self.delete_subroutine_from_tree(node_id)
            elif command == "configure_module_reference":
                self.configure_module_reference(node_id)
            elif command == "toggle_module_reference":
                self.toggle_module_reference(node_id)
            elif command == "remove_module_reference":
                self.remove_module_reference(node_id)
            elif command == "generate_cpp":
                self.generate_cpp_project()
            elif command == "build_cpp":
                self.build_cpp_project()
            elif command == "configure_environment":
                self.configure_build_environment()
        except (KeyError, ValueError, OSError) as error:
            QMessageBox.critical(self, "解决方案操作失败", str(error))

    def new_subroutine_for_node(self, kind: str, node_id: str) -> None:
        assembly_id = node_id if kind in {"assembly", "subroutines"} else None
        if assembly_id is None and kind == "code_file":
            code_file = self.document.get_code_file(node_id)
            assembly_id = code_file.assembly_ids[0] if code_file.assembly_ids else None
        if assembly_id is None:
            self.new_subroutine()
            return
        self.sync_all_pages()
        node_id = AssemblyEditor(self.document, assembly_id).add_subroutine()
        self.refresh_project_tree()
        self.open_code_page(node_id)
        self._update_window_title()

    def add_declaration_for_node(self, kind: str, node_id: str, section: str) -> None:
        if kind in {"assembly", "globals"}:
            assembly_id = node_id
            code_file = self.document.program.code_file_for_assembly(assembly_id)
            if code_file is None:
                raise KeyError(f"找不到程序集所属代码文件：{assembly_id}")
            self.open_code_file(code_file.id)
        else:
            routine = self.document.program.find_subroutine(node_id)
            if routine is None:
                raise KeyError(f"找不到子程序：{node_id}")
            self.open_code_page(node_id)
        page = self.current_page()
        if page is None:
            raise KeyError("无法打开目标代码页")
        page.add_row(section)
        self._update_window_title()

    def new_code_file_for_node(self, kind: str, node_id: str) -> None:
        if kind == "program" or kind == "sources_root":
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

    def open_symbol_from_tree(self, kind: str, node_id: str) -> None:
        if kind in {"parameter", "variable"}:
            self._on_node_selected(kind, node_id)
            return
        owner = None
        for assembly in self.document.program.assemblies:
            if kind == "global_variable" and any(item.id == node_id for item in assembly.global_variables):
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
        code_file = self.document.code_file_for_subroutine(subroutine_id)
        if code_file is None:
            raise KeyError(f"找不到子程序所属代码文件：{subroutine_id}")
        self.open_code_page(subroutine_id)
        page = self.current_page()
        if page is not None:
            page.delete_subroutine()

    def configure_module_reference(self, reference_id: str) -> None:
        reference = next((item for item in self.document.program.module_references if item.id == reference_id), None)
        if reference is None:
            raise KeyError(f"找不到模块引用：{reference_id}")
        dialog = ModuleReferenceDialog(reference, self)
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        self.document.update_module_reference(reference_id, dialog.values())
        self.refresh_project_tree()
        self._update_window_title()

    def toggle_module_reference(self, reference_id: str) -> None:
        reference = next((item for item in self.document.program.module_references if item.id == reference_id), None)
        if reference is None:
            raise KeyError(f"找不到模块引用：{reference_id}")
        self.document.set_module_reference_enabled(reference_id, not reference.enabled)
        self.refresh_project_tree()
        self._update_window_title()

    def remove_module_reference(self, reference_id: str) -> None:
        reference = next((item for item in self.document.program.module_references if item.id == reference_id), None)
        if reference is None:
            raise KeyError(f"找不到模块引用：{reference_id}")
        answer = QMessageBox.question(
            self, "移除模块引用", f"确定移除模块引用“{reference.name}”吗？可通过撤销恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.document.remove_module_reference(reference_id)
            self.refresh_project_tree()
            self._update_window_title()

    def _on_node_selected(self, kind: str, node_id: str) -> None:
        if kind == "code_file":
            self.open_code_file(node_id)
        elif kind == "fixed_file":
            self._open_fixed_file(node_id)
        elif kind in {"assembly", "subroutine"}:
            self.open_code_page(node_id)
        elif kind == "module_reference":
            self.property_panel.show_node(self.document.program, kind, node_id)
        elif kind in {"parameter", "variable"}:
            for routine in self.document.program.all_subroutines():
                if any(node.id == node_id for node in [*routine.parameters, *routine.variables]):
                    self.open_code_page(routine.id)
                    page = self.current_page()
                    if page.mode == "table":
                        section = "parameters" if kind == "parameter" else "variables"
                        table = page.structured.blocks[routine.id].tables[section]
                        for row in range(table.model().rowCount()):
                            if table.model().node_id(row) == node_id:
                                table.setCurrentIndex(table.model().index(row, 0))
                                table.setFocus()
                                page.structured.ensureWidgetVisible(table)
                                break
                    break
        self._on_editor_selection(kind, node_id)

    def _on_node_activated(self, kind: str, node_id: str) -> None:
        """Open the editor or the relevant designer for an activated tree node."""
        if kind in {"code_file", "assembly", "subroutine"}:
            self.open_code_page(node_id)
            return
        if kind == "fixed_file":
            self._open_fixed_file(node_id)
            return
        if kind in {"global_variable", "type_definition", "type_member"}:
            self.open_symbol_from_tree(kind, node_id)
            return
        if kind in {"parameter", "variable"}:
            self._on_node_selected(kind, node_id)
            return
        if kind in {"globals", "types", "subroutines"}:
            code_file = self.document.program.code_file_for_assembly(node_id)
            if code_file is not None:
                self.open_code_file(code_file.id)
                page = self.current_page()
                if page is not None:
                    page.set_mode("table")
            self._on_editor_selection(kind, node_id)
            return
        if kind in {"global_variables_root", "types_root"}:
            selector = (lambda assembly: bool(assembly.global_variables)) if kind == "global_variables_root" else (lambda assembly: bool(assembly.type_definitions))
            assembly = next((item for item in self.document.program.assemblies if selector(item)), None)
            if assembly is not None:
                code_file = self.document.program.code_file_for_assembly(assembly.id)
                if code_file is not None:
                    self.open_code_file(code_file.id)
                    page = self.current_page()
                    if page is not None:
                        page.set_mode("table")
            self._on_editor_selection(kind, node_id)
            return
        if kind == "module_reference":
            self._open_default_code_page()
            self._on_editor_selection(kind, node_id)
            return
        if kind in {"program", "sources_root", "source_folder", "references_root", "reference_group",
                    "global_variables_root", "types_root", "modules_root", "module_group",
                    "resources_root", "resource_files", "generated_root", "generated_cpp",
                    "build_root", "build_config"}:
            self._open_default_code_page()
            self._on_editor_selection(kind, node_id)

    def _open_fixed_file(self, node_id: str) -> None:
        """Open the source block represented by a project fixed-file node.

        Fixed files are stable project entry points, not duplicate AST storage.
        Route them to the first suitable owning code file and select the matching
        declaration section when one exists.
        """
        category = node_id.rsplit(":", 1)[-1]
        assemblies = self.document.program.assemblies
        if category == "global_variables":
            assembly = next((item for item in assemblies if item.global_variables), None)
        elif category == "types":
            assembly = next((item for item in assemblies if item.type_definitions), None)
        else:
            assembly = next(iter(assemblies), None)
        if assembly is None:
            self._on_editor_selection("fixed_file", node_id)
            return
        code_file = self.document.program.code_file_for_assembly(assembly.id)
        if code_file is not None:
            self.open_code_file(code_file.id)
            page = self.current_page()
            if page is not None:
                page.set_mode("table" if category == "global_variables" else "source")
                if category == "global_variables":
                    table = page.structured.tables.get("global_variables")
                    if table is not None and table.model().rowCount():
                        table.setCurrentIndex(table.model().index(0, 0))
                        page.structured.ensureWidgetVisible(table)
        self._on_editor_selection("fixed_file", node_id)

    def _open_default_code_page(self) -> CodePage | None:
        """Open the current code page, or the first source page when none is open."""
        page = self.current_page()
        if page is not None:
            return page
        code_file = next(iter(self.document.program.code_files), None)
        if code_file is None:
            return None
        self.open_code_file(code_file.id)
        return self.current_page()

    def _on_editor_selection(self, kind: str, node_id: str) -> None:
        self.project_panel.select_node(kind, node_id)
        self.property_panel.show_node(self.document.program, kind, node_id)
        page = self.current_page()
        self.property_panel.set_pending(bool(page and page.has_pending))
        self._update_cursor_status()

    def _on_document_changed(self) -> None:
        if self._syncing_page:
            return
        self.refresh_project_tree()
        self.refresh_open_pages()

    def open_code_file(self, code_file_id: str):
        try:
            code_file = self.document.get_code_file(code_file_id)
            page = next((self.code_tabs.widget(index) for index in range(self.code_tabs.count())
                         if isinstance(self.code_tabs.widget(index), CodePage)
                         and self.code_tabs.widget(index).code_file_id == code_file.id), None)
            if page is None:
                page = self._create_code_page(code_file.id)
            index = self.code_tabs.indexOf(page)
            self.code_tabs.setCurrentIndex(index)
            self.on_code_tab_changed(index)
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "打开代码页失败", str(error))

    def _open_diagnostic_location(self, file_name: str, line: int) -> None:
        candidate = Path(file_name)
        for code_file in self.document.program.code_files:
            source = Path(code_file.relative_path)
            if source.name != candidate.name and source.as_posix() != candidate.as_posix():
                continue
            self.open_code_file(code_file.id)
            page = self.current_page()
            editor = getattr(page, "source_editor", None) if page else None
            if editor is not None:
                cursor = editor.textCursor()
                cursor.movePosition(cursor.MoveOperation.Start)
                cursor.movePosition(cursor.MoveOperation.Down, cursor.MoveMode.MoveAnchor, max(0, line - 1))
                editor.setTextCursor(cursor)
                editor.ensureCursorVisible()
            return

    def open_code_page(self, node_id: str):
        code_file = self.document.code_file_for_node(node_id)
        if code_file is not None:
            self.open_code_file(code_file.id)
            page = self.current_page()
            if page and self.document.program.find_subroutine(node_id):
                page.select_subroutine(node_id)
            return
        self.open_code_file(node_id)

    def _create_code_page(self, node_id: str) -> CodePage:
        page = CodePage(self.document, node_id, self.syntax_registry, self.editor_settings)
        page.navigate_requested.connect(self.open_code_page)
        page.history_requested.connect(lambda redo: self.redo_current() if redo else self.undo_current())
        page.draft_changed.connect(lambda page_ref=page: self.on_page_modified(page_ref, page_ref.has_pending))
        page.document_changed.connect(self._on_document_changed)
        page.selection_changed.connect(self._on_editor_selection)
        page.cursor_changed.connect(self._update_cursor_status)
        page.validation_failed.connect(lambda message, page_ref=page: self._on_page_validation_failed(page_ref, message))
        page.breakpoint_requested.connect(self._on_breakpoint_requested)
        page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        index = self.code_tabs.addTab(page, page.page_name)
        self.code_tabs.setTabToolTip(index, page.page_name)
        return page

    def show_options(self) -> None:
        """打开 IDE 级选项，并把修改即时应用到所有代码页。"""
        dialog = EditorOptionsDialog(self.editor_settings, self, self.apply_editor_settings)
        dialog.exec()

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """保存并应用跨项目编辑器设置。"""
        self.editor_settings = settings.normalized()
        self.editor_settings_store.save(self.editor_settings)
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                page.apply_editor_settings(self.editor_settings)
        self._update_cursor_status()
        self.statusBar().showMessage("编辑器设置已应用", 3000)

    def _on_page_validation_failed(self, page: CodePage, message: str) -> None:
        """把代码页校验错误同步到统一的底部错误列表。"""
        text = f"[代码] {page.page_name}：{message}"
        self.output_panel.errors.appendPlainText(text)
        self.statusBar().showMessage(message, 7000)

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
        if isinstance(page, CodePage) and page.has_pending:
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
        if isinstance(page, CodePage):
            page.shutdown()
        self.code_tabs.removeTab(index)
        page.deleteLater()
        self.on_code_tab_changed(self.code_tabs.currentIndex())

    def on_code_tab_changed(self, _index):
        page = self.current_page()
        is_support_info = self.code_tabs.currentWidget() is getattr(self, "support_library_page", None)
        self.editor_stack.setCurrentWidget(self.code_tabs if page or is_support_info else
                                          self.empty_editor if self.has_open_project else self.startup_page)
        # 支持库信息标签在工作区初始化阶段创建，项目面板可能尚未建立。
        if not hasattr(self, "project_panel"):
            return
        self.project_panel.locate_action.setEnabled(page is not None and page.document is self.document)
        if page and page.document is self.document:
            page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
            page.refresh_navigation()
            kind, node_id = ("subroutine", page.subroutine_id) if page.subroutine_id else ("assembly", page.assembly_id)
            self.project_panel.select_node("code_file", page.code_file_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(page.has_pending)
        elif not is_support_info:
            self._refresh_properties()
        if hasattr(self, "close_page_action"):
            for action in (self.close_page_action, self.next_page_action, self.previous_page_action,
                           self.cut_action, self.copy_action, self.paste_action, self.rename_action):
                action.setEnabled(page is not None)
        self._update_cursor_status()

    def _update_cursor_status(self) -> None:
        if not hasattr(self, "cursor_status"):
            return
        page = self.current_page()
        self.cursor_status.setText(page.cursor_text() if page else "未打开代码页")
        self._update_debug_actions()

    def on_page_modified(self, page: CodePage, changed: bool):
        if self._syncing_page:
            return
        self.document.dirty = self.document.dirty or changed
        self._update_tab_titles()
        self.property_panel.set_pending(page.has_pending)
        self._update_window_title()

    def current_page(self) -> CodePage | None:
        page = self.code_tabs.currentWidget()
        return page if isinstance(page, CodePage) else None

    def current_editor(self) -> CodeEditor | None:
        page = self.current_page()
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

    def sync_page_to_document(self, page: CodePage, *, validate: bool = True) -> None:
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
        self.refresh_project_tree()
        self._update_tab_titles()
        self._update_window_title()

    def sync_all_pages(self, *, validate: bool = True) -> None:
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                self.sync_page_to_document(page, validate=validate)

    def _update_tab_titles(self):
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                self.code_tabs.setTabText(index, page.page_name + (" *" if page.is_modified else ""))
                self.code_tabs.setTabToolTip(index, page.page_name)
                page.refresh_navigation()
        self._refresh_properties()

    def _local_history(self, redo: bool) -> bool:
        page = self.current_page()
        if page is None:
            return False
        table = page.active_table()
        if table and table.cell_delegate.active_editor is not None:
            editor = table.cell_delegate.active_editor
            target = editor.lineEdit() if hasattr(editor, "lineEdit") else editor
            getattr(target, "redo" if redo else "undo")()
            return True
        editor = page.current_editor()
        if editor is None:
            return False
        pending = page.has_source_drafts if page.mode == "source" else getattr(editor, "pending", False)
        available = editor.document().isRedoAvailable() if redo else editor.document().isUndoAvailable()
        if available and (redo or pending):
            getattr(editor, "redo" if redo else "undo")()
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

    def refresh_open_pages(self):
        code_file_ids = {item.id for item in self.document.program.code_files}
        for index in reversed(range(self.code_tabs.count())):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                if page.code_file_id not in code_file_ids:
                    page.shutdown()
                    self.code_tabs.removeTab(index)
                    page.deleteLater()
                else:
                    page.refresh_from_document()
        self._refresh_breakpoint_markers()
        self._update_tab_titles()
        self._update_window_title()

    def new_code_file(self, relative_directory: str = "", *, use_name_dialog: bool = False):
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
            default_name = f"代码文件{SOURCE_SUFFIX}"
            if relative_directory:
                clean_directory = relative_directory.rstrip("/\\")
                default_name = f"{clean_directory}/{default_name}"
            if target is None:
                selected, _ = QFileDialog.getSaveFileName(
                    self, "新建代码文件", str(root / default_name),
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
            code_file_id = self.document.create_code_file(relative_path=relative_path)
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
            self.document.commit_validated("新建程序集", lambda program: program.assemblies.append(Assembly()))
        commands = AssemblyEditor(self.document, self.document.program.assemblies[0].id)
        node_id = commands.add_subroutine()
        self.refresh_project_tree()
        self.open_code_page(node_id)
        self._update_window_title()

    def new_project(self):
        self.new_project_from_template()

    def new_project_from_template(self, dialog_parent=None) -> bool:
        if self._execution_active():
            return False
        dialog = ProjectTemplateDialog(dialog_parent or self)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            values = dialog.values()
            template_id, name = values[:2]
            location = Path(values[2]).expanduser().resolve() if len(values) > 2 else None
            program = create_project(template_id, name)
            program.metadata["source_format"] = "cpp"
            document = self.project_service.create(program)
            if self._execution_active() or not self._confirm_discard_or_save():
                return False
            project_path = None
            if location is not None:
                project_path = location / name / f"{name}{PROJECT_SUFFIX}"
                if project_path.exists():
                    QMessageBox.warning(self, "新建项目", f"项目已存在，未覆盖：{project_path}")
                    return False
                document.save(project_path)
            self._launch_debug_after_config = False
            self._clear_pending_debug()
            self.document = document
            self.current_file = document.path
            self._close_all_tabs_without_prompt()
            self.refresh_project_tree()
            first_file = next(iter(self.document.program.code_files), None)
            if first_file:
                self.open_code_file(first_file.id)
            else:
                self.on_code_tab_changed(-1)
            if project_path is not None:
                self.recent_projects.add(project_path)
                self.startup_page.refresh()
            self._update_window_title()
            self.output_message(f"已新建项目：{name}（{template_by_id(template_id).name}）")
            return True
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "新建项目失败", str(error))
            return False
        finally:
            dialog.deleteLater()

    def open_project(self):
        if self._execution_active():
            return
        if not self._confirm_discard_or_save():
            return
        file_name, _ = QFileDialog.getOpenFileName(self, "打开项目或源码", "", "SuLang 项目/源码 (*.suproj *.su *.eproj *.e);;所有文件 (*.*)")
        if not file_name:
            return
        self.open_project_path(file_name)

    def save_project(self):
        if not self.has_open_project:
            return
        if self.current_file is None:
            self.save_as_project()
            return
        self._save_to(self.current_file)

    def save_as_project(self):
        if not self.has_open_project:
            return
        file_name, _ = QFileDialog.getSaveFileName(self, "保存项目", f"项目{PROJECT_SUFFIX}", "SuLang 项目 (*.suproj);;旧版项目 (*.eproj);;所有文件 (*.*)")
        if file_name:
            self._save_to(project_path(file_name))

    def _save_to(self, path: Path, *, validate: bool = True):
        if not self.has_open_project:
            return
        try:
            self.sync_all_pages(validate=validate)
            saved = self.document.save(path, validate=validate)
            self.current_file = saved
            self.recent_projects.add(saved)
            self.startup_page.refresh()
            for index in range(self.code_tabs.count()):
                self.code_tabs.widget(index).mark_saved()
            self._update_tab_titles()
            self._update_window_title()
            self.output_message(f"项目已保存：{saved}")
            self.statusBar().showMessage("项目已保存")
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.critical(self, "保存失败", str(error))

    def save_source_file(self):
        if not self.has_open_project:
            return
        try:
            self.sync_all_pages()
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "导出源码失败", str(error))
            return
        file_name, _ = QFileDialog.getSaveFileName(self, "保存源码", f"项目{SOURCE_SUFFIX}", "SuLang 源码 (*.su);;旧版源码 (*.e);;所有文件 (*.*)")
        if file_name:
            try:
                saved = self.document.save_source(file_name)
                self.output_message(f"源码已保存：{saved}")
            except OSError as error:
                QMessageBox.critical(self, "保存源码失败", str(error))

    def _close_all_tabs_without_prompt(self):
        while self.code_tabs.count():
            index = 0
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                page.shutdown()
            self.code_tabs.removeTab(index)
            if page and page is not getattr(self, "support_library_page", None):
                page.deleteLater()

    def _confirm_discard_or_save(self) -> bool:
        if not self.has_open_project:
            return True
        if not self.document.dirty and not any(
            isinstance(self.code_tabs.widget(index), CodePage) and self.code_tabs.widget(index).has_pending
            for index in range(self.code_tabs.count())
        ):
            return True
        result = QMessageBox.question(self, "未保存修改", "项目有未保存修改，是否保存？", QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if result == QMessageBox.StandardButton.Cancel:
            return False
        if result == QMessageBox.StandardButton.Save:
            # 项目切换属于关闭流程，允许保留尚未通过校验的编辑草稿。
            if self.current_file is not None:
                self._save_to(self.current_file, validate=False)
            elif self.document.dirty:
                self.document.autosave()
            return True
        return True


    def add_module_reference(self) -> None:
        if not self.has_open_project:
            return
        from model.ast import ModuleReference

        try:
            draft = ModuleReference()
            dialog = ModuleReferenceDialog(draft, self)
            if dialog.exec() != dialog.DialogCode.Accepted:
                return
            values = dialog.values()
            reference_id = self.document.add_module_reference(
                str(values.get("name") or "模块引用"),
                str(values.get("kind") or "project"),
                str(values.get("path") or ""),
            )
            self.document.update_module_reference(reference_id, values)
            self.refresh_project_tree()
            self._update_window_title()
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "模块引用失败", str(error))


    def cut_current(self):
        page = self.current_page()
        if page:
            page.clipboard_action("cut")

    def copy_current(self):
        page = self.current_page()
        if page:
            page.clipboard_action("copy")

    def paste_current(self):
        page = self.current_page()
        if page:
            page.clipboard_action("paste")

    def rename_current(self):
        page = self.current_page()
        if page:
            page.rename_at_cursor()

    def _update_window_title(self):
        name = (self.current_file.name if self.current_file else self.document.program.name) if self.has_open_project else "未打开项目"
        marker = " *" if self.document.dirty else ""
        self.setWindowTitle(f"SuLang IDE · 速语言转 C++ - {name}{marker}")
        if hasattr(self, "document_status"):
            self.document_status.setText("未打开项目" if not self.has_open_project else "未保存修改" if self.document.dirty else ("已保存" if self.current_file else "未保存到文件"))
            self.document_status.setToolTip("未打开项目" if not self.has_open_project else str(self.current_file) if self.current_file else "项目尚未保存到文件")
        self._update_debug_actions()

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
            worker = getattr(self, "_build_worker", None)
            if worker is not None and worker.isRunning():
                worker.requestInterruption()
                worker.wait(1500)
        if not self._save_on_close():
            event.ignore()
            return
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._close_debug_session()
        self.process_runner.shutdown()
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                page.shutdown()
        event.accept()

    def _save_on_close(self) -> bool:
        """Persist editor changes automatically before the window exits."""
        if not self.has_open_project:
            return True
        try:
            self.sync_all_pages(validate=False)
            if self.current_file is not None and (self.document.dirty or any(
                isinstance(self.code_tabs.widget(index), CodePage) and self.code_tabs.widget(index).has_pending
                for index in range(self.code_tabs.count())
            )):
                self._save_to(self.current_file, validate=False)
                return True
            if self.current_file is None and self.document.dirty:
                # A project without a path cannot be committed to a manifest;
                # keep a recovery copy so closing never loses editor content.
                self.document.autosave()
            return True
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.critical(self, "自动保存失败", str(error))
            return False

    def _apply_style(self):
        palette = self.palette()
        for role, color in (
            (QPalette.ColorRole.Window, "#252526"),
            (QPalette.ColorRole.WindowText, "#d4d4d4"),
            (QPalette.ColorRole.Base, "#1e1e1e"),
            (QPalette.ColorRole.AlternateBase, "#29292b"),
            (QPalette.ColorRole.Text, "#d4d4d4"),
            (QPalette.ColorRole.Button, "#333337"),
            (QPalette.ColorRole.ButtonText, "#d4d4d4"),
            (QPalette.ColorRole.Highlight, "#094771"),
            (QPalette.ColorRole.HighlightedText, "#ffffff"),
        ):
            palette.setColor(role, QColor(color))
        self.setPalette(palette)
        theme_path = Path(__file__).with_name("theme.qss")
        stylesheet = theme_path.read_text(encoding="utf-8-sig")
        self.setStyleSheet(stylesheet.replace("${UI_ASSETS}", (theme_path.parent / "assets").as_posix()))

