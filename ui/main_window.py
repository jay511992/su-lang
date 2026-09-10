from __future__ import annotations

import sys
import subprocess
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPalette, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QDialog, QDockWidget, QFileDialog, QLabel, QMainWindow, QMenu, QMessageBox,
    QInputDialog, QPushButton, QStackedWidget, QStatusBar, QStyle, QTabWidget,
    QToolBar, QToolButton, QVBoxLayout, QWidget, QInputDialog,
)

from compiler import BuildConfiguration, BuildManager, CProjectExporter, ExportProjectOptions
from compiler.environment import (environment_report, process_environment, resolve_executable,
                                  tool_environment, resolve_toolchain_configuration,
                                  detect_toolchain, ide_tools_root, inspect_bundled_toolchain)
from debug.breakpoints import BreakpointManager
from debug.session import DebugEvent, DebugState, MiDebuggerSession
from debug.source_map import SourceMap
from model.ast import Assembly, CodeFile, DataType, Program, Statement, Subroutine
from model.project_templates import create_project, template_by_id
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor
from storage.source_serializer import SourceSerializer
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.panels import NODE_ROLE, OutputPanel, ProjectPanel, PropertyPanel
from ui.project_dialogs import ModuleReferenceDialog
from ui.build_environment_dialog import BuildConfigurationDialog
from ui.icons import SolutionIcons
from ui.process_runner import ProcessRunner
from ui.startup_page import StartupPage
from ui.project_template_dialog import ProjectTemplateDialog
from ui.new_code_file_dialog import NewCodeFileDialog
from storage.recent_projects import RecentProjects
from ui.toolbar_controls import ToolbarComboBox
from project_formats import PROJECT_SUFFIX, SOURCE_SUFFIX, is_source_path, project_path


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._startup_document = ProjectDocument(Program(name=""))
        self.document = self._startup_document
        self.build_manager = BuildManager()
        self.build_configuration = BuildConfiguration.from_dict(
            self.document.program.metadata.get("build_configuration")
        )
        self.current_file: Path | None = None
        self._syncing_page = False
        self.process_runner = ProcessRunner(self)
        self._process_kind = ""
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._pending_debug_configuration = None
        self._pending_debug_source_map = None
        self._last_run_request: tuple[list[list[str]], Path, dict[str, str]] | None = None
        self.breakpoints = BreakpointManager()
        self.debug_session: MiDebuggerSession | None = None
        self.debug_source_map = SourceMap()
        self.debug_poll_timer = QTimer(self)
        self.debug_poll_timer.setInterval(80)
        self.debug_poll_timer.timeout.connect(self._poll_debug_events)
        self.recent_projects = RecentProjects()
        self.process_runner.active_changed.connect(lambda _active: self._update_debug_actions())
        self.process_runner.command_started.connect(self._on_process_command)
        self.process_runner.output.connect(self._on_process_output)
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
        self.project_panel.node_selected.connect(self._on_node_selected)
        self.project_panel.node_activated.connect(self._on_node_activated)
        self.project_panel.context_node_selected.connect(self._on_context_node_selected)
        self.project_panel.node_action_requested.connect(self._on_project_node_action)
        self.project_panel.locate_current_requested.connect(self.locate_current_code_file)
        self.project_dock = self._make_dock("解决方案资源管理器", "ProjectDock", self.project_panel)

        self.property_panel = PropertyPanel()
        self.property_dock = self._make_dock("属性", "PropertyDock", self.property_panel)

        self.output_panel = OutputPanel()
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

    def _effective_build_configuration(self) -> BuildConfiguration:
        configuration = self.document.get_build_configuration()
        try:
            return resolve_toolchain_configuration(configuration, self._project_root())
        except (OSError, ValueError):
            return configuration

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
        self.run_action = QAction("启动调试", self, shortcut="F5", triggered=self.run_project)
        self.start_without_debug_action = QAction("开始执行（不调试）", self, shortcut="Ctrl+F5", triggered=self.start_without_debug)
        self.check_action = QAction("检查项目", self, shortcut="Ctrl+Alt+F7", triggered=self.check_project)
        self.generate_cpp_action = QAction("生成 C++ 工程", self, shortcut="Ctrl+F7", triggered=self.generate_cpp_project)
        self.export_cpp_action = QAction("导出 C++ 项目…", self, triggered=self.export_cpp_project)
        self.build_action = QAction("构建 C++（dry-run）", self, shortcut="Ctrl+Shift+B", triggered=self.build_cpp_project)
        self.rebuild_action = QAction("重新构建", self, triggered=lambda: self.build_cpp_project("rebuild"))
        self.clean_action = QAction("清理构建", self, triggered=lambda: self.build_cpp_project("clean"))
        self.preview_action = QAction("仅构建预演（dry-run）", self, checkable=True)
        self.preview_action.toggled.connect(self._preview_changed)
        self.restart_debug_action = QAction("重新启动（不调试）", self, shortcut="Ctrl+Shift+F5", triggered=self.restart_debug)
        self.break_debug_action = QAction("中断调试", self, triggered=self.break_debug)
        self.stop_action = QAction("停止运行 / 取消构建", self, shortcut="Shift+F5", triggered=self.stop_project)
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
        self.show_call_stack_action = QAction("调用堆栈", self, triggered=lambda: self.show_output_tab("调用表"))
        self.show_watch_action = QAction("监视", self, triggered=lambda: self.show_output_tab("监视表"))
        self.show_variables_action = QAction("局部变量", self, triggered=lambda: self.show_output_tab("变量表"))
        self.show_breakpoints_action = QAction("断点", self, shortcut="Ctrl+Alt+B",
                                               triggered=lambda: self.show_output_tab("断点"))
        self.evaluate_action = QAction("求值表达式…", self, triggered=self.evaluate_debug_expression)
        self.set_value_action = QAction("修改变量值…", self, triggered=self.set_debug_value)
        self.show_errors_action = QAction("错误列表", self, triggered=lambda: self.show_output_tab("错误列表"))
        self.show_build_log_action = QAction("构建输出", self, triggered=lambda: self.show_output_tab("构建"))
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
            (self.preview_action, "preview"),
            (self.environment_action, "settings"), (self.detect_environment_action, "search"),
            (self.show_call_stack_action, "assembly"), (self.show_watch_action, "watch"), (self.show_variables_action, "variable"),
        ):
            action.setIcon(icons.icon(icon))
            action.setToolTip(f"{action.text()}  {action.shortcut().toString()}".strip())
        self.run_action.setToolTip("F5 · 使用当前配置启动调试，进度和错误显示在输出日志")
        for action in (self.break_debug_action, self.step_over_action, self.step_into_action,
                       self.step_out_action):
            action.setToolTip(f"{action.text()}：需要配置调试适配器（GDB/LLDB）")
        self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        self.remove_breakpoints_action.setToolTip("删除当前工程全部断点")
        self.preview_action.setToolTip("预演生成 C++ 并显示命令，不运行 CMake 或程序")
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

        view_menu = self.menuBar().addMenu("视图(&V)")
        for action in (self.project_panel_action, self.property_panel_action, self.bottom_panel_action):
            view_menu.addAction(action)
        view_menu.addAction(self.show_errors_action)
        view_menu.addAction(self.show_build_log_action)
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
        build_menu.addAction(self.preview_action)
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
        debug_windows_menu.addAction(self.show_watch_action)
        debug_windows_menu.addAction(self.show_variables_action)
        debug_windows_menu.addAction(self.evaluate_action)
        debug_windows_menu.addAction(self.set_value_action)
        debug_menu.addSeparator()
        debug_menu.addAction(self.environment_action)

        tools_menu = self.menuBar().addMenu("工具(&T)")
        tools_menu.addAction(self.add_reference_action)
        tools_menu.addAction(self.environment_action)
        tools_menu.addAction(self.detect_environment_action)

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
        for action in (self.cut_action, self.copy_action, self.paste_action):
            self.toolbar.addAction(action)
        self.toolbar.addSeparator()

        self.configuration_combo = ToolbarComboBox()
        self.configuration_combo.setObjectName("BuildConfigurationCombo")
        self.configuration_combo.addItems(BuildConfiguration.CONFIGURATIONS)
        self.configuration_combo.setToolTip("选择当前构建和调试配置")
        self.configuration_combo.setAccessibleName("活动构建配置")
        self.configuration_combo.currentTextChanged.connect(self._configuration_changed)
        self.toolbar.addWidget(self.configuration_combo)
        self.platform_combo = ToolbarComboBox()
        self.platform_combo.setObjectName("BuildPlatformCombo")
        self.platform_combo.addItems(BuildConfiguration.PLATFORMS)
        self.platform_combo.setToolTip("选择目标平台")
        self.platform_combo.setAccessibleName("目标平台")
        self.platform_combo.currentTextChanged.connect(self._platform_changed)
        self.toolbar.addWidget(self.platform_combo)
        self.toolbar.addSeparator()

        for action in (self.generate_cpp_action, self.build_action, self.rebuild_action,
                       self.clean_action, self.check_action, self.preview_action):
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
        self.run_button = self._add_toolbar_menu(self.debug_toolbar, self.run_action, (
            self.run_action, self.start_without_debug_action,
        ))
        for action in (self.start_without_debug_action, self.restart_debug_action, self.stop_action):
            self.debug_toolbar.addAction(action)
        self.debug_toolbar.addSeparator()
        for action in (self.break_debug_action, self.step_over_action, self.step_into_action, self.step_out_action):
            self.debug_toolbar.addAction(action)
        self.debug_toolbar.addSeparator()
        for action in (self.breakpoint_action, self.remove_breakpoints_action):
            self.debug_toolbar.addAction(action)
        self.addToolBarBreak(Qt.ToolBarArea.TopToolBarArea)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.debug_toolbar)
        self._sync_build_controls()
        self._update_debug_actions()

    def show_startup_page(self) -> None:
        self.editor_stack.setCurrentWidget(self.startup_page)
        self.startup_page.refresh()

    def _debug_session_active(self) -> bool:
        return (self.debug_session is not None and
                self.debug_session.state not in {DebugState.IDLE, DebugState.EXITED, DebugState.FAILED})

    def _execution_active(self) -> bool:
        """Build/run and native debugging share the same project and tools."""
        return self.process_runner.active or self._debug_session_active()

    def open_project_path(self, file_name: str) -> bool:
        path = Path(file_name)
        if not path.exists():
            QMessageBox.warning(self, "项目不存在", f"找不到项目文件：{path}")
            return False
        if self._execution_active() or not self._confirm_discard_or_save():
            return False
        try:
            if is_source_path(path):
                source = path.read_text(encoding="utf-8")
                document = ProjectDocument(SourceSerializer().deserialize(source))
                document.path = project_path(path)
            else:
                document = ProjectDocument.load(path)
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
            self.recent_projects.add(path)
            self.startup_page.refresh()
            self._update_window_title()
            self.output_message(f"已打开：{path}")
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

    def _sync_build_controls(self) -> None:
        if not hasattr(self, "configuration_combo"):
            return
        self._updating_build_controls = True
        try:
            for combo, value in (
                (self.configuration_combo, self.build_configuration.name),
                (self.platform_combo, self.build_configuration.platform),
            ):
                if combo.findText(value) < 0:
                    combo.addItem(value)
                combo.setCurrentText(value)
        finally:
            self._updating_build_controls = False
        with QSignalBlocker(self.preview_action):
            self.preview_action.setChecked(self.build_configuration.dry_run)
        self.build_action.setText("构建 C++（dry-run）" if self.build_configuration.dry_run else "构建 C++")
        self.build_action.setToolTip(f"{self.build_action.text()}  Ctrl+Shift+B\n"
                                     f"{self.build_configuration.name} · {self.build_configuration.platform}\n"
                                     "使用工具栏独立按钮重新构建、清理、检查项目和切换预演")
        self._update_debug_actions()

    def _configuration_changed(self, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        configuration.name = value
        self._apply_build_configuration(configuration)

    def _platform_changed(self, value: str) -> None:
        if self._updating_build_controls or not value:
            return
        configuration = self.document.get_build_configuration()
        configuration.platform = value
        self._apply_build_configuration(configuration)

    def _apply_build_configuration(self, configuration: BuildConfiguration) -> bool:
        if not self.has_open_project:
            return False
        try:
            if self._execution_active():
                raise ValueError("请先停止当前构建或程序，再修改环境")
            configuration.resolve_directories(self._project_root())
            changed = self.document.set_build_configuration(configuration)
            self.refresh_project_tree()
            self._update_window_title()
            if changed:
                self.output_message(f"[配置] 当前环境：{configuration.name} · {configuration.platform}")
            return True
        except ValueError as error:
            self._sync_build_controls()
            QMessageBox.warning(self, "环境配置无效", str(error))
            return False

    def _preview_changed(self, checked: bool) -> None:
        configuration = self.document.get_build_configuration()
        configuration.dry_run = checked
        self._apply_build_configuration(configuration)

    def configure_build_environment(self, _checked: bool = False, *, tab: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            self._launch_debug_after_config = False
            return
        dialog = BuildConfigurationDialog(self.document.get_build_configuration(), self, self._project_root(), tab)
        try:
            dialog.auto_detect_tools()
            if dialog.exec() == dialog.DialogCode.Accepted:
                self._apply_build_configuration(dialog.values())
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "环境配置无效", str(error))
        finally:
            self._launch_debug_after_config = False
            dialog.deleteLater()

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
                       self.preview_action, self.export_cpp_action, self.save_action, self.save_all_action,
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
                       self.cut_action, self.copy_action, self.paste_action):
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
            self.platform_combo.setEnabled(project_open and not active and not self.build_configuration.auto_toolchain)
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
        if kind == "program":
            relative_directory = ""
        elif kind == "sources_root":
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
            section = "global_variables_root"
        elif category == "types":
            assembly = next((item for item in assemblies if item.type_definitions), None)
            section = "types_root"
        else:
            assembly = next(iter(assemblies), None)
            section = "resources_root"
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
        page = CodePage(self.document, node_id)
        page.navigate_requested.connect(self.open_code_page)
        page.history_requested.connect(lambda redo: self.redo_current() if redo else self.undo_current())
        page.draft_changed.connect(lambda page_ref=page: self.on_page_modified(page_ref, page_ref.has_pending))
        page.document_changed.connect(self._on_document_changed)
        page.selection_changed.connect(self._on_editor_selection)
        page.cursor_changed.connect(self._update_cursor_status)
        page.validation_failed.connect(lambda message: self.statusBar().showMessage(message, 7000))
        page.breakpoint_requested.connect(self._on_breakpoint_requested)
        page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        index = self.code_tabs.addTab(page, page.page_name)
        self.code_tabs.setTabToolTip(index, page.page_name)
        return page

    def _on_breakpoint_requested(self, file_id: str, line: int) -> None:
        try:
            ranges = self.document.get_statement_line_ranges(file_id)
        except (KeyError, ValueError):
            return
        statement_id = next((node_id for node_id, (start, end) in ranges.items() if start <= line <= end), "")
        if not statement_id:
            self.statusBar().showMessage("请在子程序代码行设置断点", 3000)
            return
        line = ranges[statement_id][0]
        self.breakpoints = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        breakpoint = self.breakpoints.toggle(file_id, line, statement_id)
        self.document.set_debug_breakpoints(self.breakpoints.to_list())
        self._refresh_breakpoint_markers()
        self._update_window_title()
        self.statusBar().showMessage(f"断点{'已设置' if breakpoint else '已删除'}：第 {line} 行", 3000)

    def _refresh_breakpoint_markers(self) -> None:
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if (isinstance(page, CodePage) and page.document is self.document
                    and self.document.program.find_code_file(page.code_file_id) is not None):
                page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        self._refresh_breakpoint_list()

    def _refresh_breakpoint_list(self) -> None:
        statements = {
            statement.id: (f"{assembly.name}.{routine.name}", statement)
            for assembly in self.document.program.assemblies
            for routine in assembly.subroutines for statement in routine.statements
        }
        rows = []
        for breakpoint in self.breakpoints.all():
            code_file = self.document.program.find_code_file(breakpoint.file_id)
            if code_file is None:
                continue
            routine_name, statement = statements.get(breakpoint.statement_id, ("", None))
            code = self.document.serializer.statement_source(statement) if statement else ""
            if statement is None:
                source_lines = self.document.read_code_file_source(code_file.id).splitlines()
                if 1 <= breakpoint.line <= len(source_lines):
                    code = source_lines[breakpoint.line - 1]
            rows.append({"id": breakpoint.id, "file_id": breakpoint.file_id, "line": breakpoint.line,
                         "enabled": breakpoint.enabled, "file_path": code_file.relative_path,
                         "routine_name": routine_name, "code": " ".join(code.splitlines()).strip()})
        self.output_panel.breakpoints.set_breakpoints(rows)

    def _navigate_to_breakpoint(self, file_id: str, line: int) -> None:
        breakpoint = self.breakpoints.get(file_id, line)
        if breakpoint is None or self.document.program.find_code_file(file_id) is None:
            return
        self.open_code_file(file_id)
        page = self.current_page()
        if page is None or page.code_file_id != file_id:
            return
        try:
            self.sync_page_to_document(page)
            if not page.set_mode("source"):
                return
            # Synchronizing a draft may move or delete the selected statement.
            current = next((item for item in self.breakpoints.all() if item.id == breakpoint.id), None)
            if current is None:
                return
            block = page.source_editor.document().findBlockByNumber(current.line - 1)
            if block.isValid():
                cursor = QTextCursor(block)
                page.source_editor.setTextCursor(cursor)
                page.source_editor.centerCursor()
                page.source_editor.setFocus()
        except (KeyError, ValueError) as error:
            page.show_error(str(error))

    def toggle_current_breakpoint(self) -> None:
        page = self.current_page()
        if page is not None:
            page.request_current_breakpoint()

    def remove_all_breakpoints(self) -> None:
        if not self.has_open_project:
            return
        self.breakpoints.clear()
        self.document.set_debug_breakpoints([])
        self._refresh_breakpoint_markers()
        self._update_window_title()
        self.statusBar().showMessage("已删除所有断点", 3000)

    def close_code_tab(self, index):
        if index < 0:
            return
        page = self.code_tabs.widget(index)
        if page is None:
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
        self.editor_stack.setCurrentWidget(self.code_tabs if page else
                                          self.empty_editor if self.has_open_project else self.startup_page)
        self.project_panel.locate_action.setEnabled(page is not None and page.document is self.document)
        if page and page.document is self.document:
            page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
            page.refresh_navigation()
            kind, node_id = ("subroutine", page.subroutine_id) if page.subroutine_id else ("assembly", page.assembly_id)
            self.project_panel.select_node("code_file", page.code_file_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(page.has_pending)
        else:
            self._refresh_properties()
        if hasattr(self, "close_page_action"):
            for action in (self.close_page_action, self.next_page_action, self.previous_page_action,
                           self.cut_action, self.copy_action, self.paste_action):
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

    def sync_page_to_document(self, page: CodePage) -> None:
        if self._syncing_page:
            return
        self._syncing_page = True
        try:
            page.sync()
        finally:
            self._syncing_page = False
        self.refresh_project_tree()
        self._update_tab_titles()
        self._update_window_title()

    def sync_all_pages(self) -> None:
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage):
                self.sync_page_to_document(page)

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
                default_name = f"{relative_directory.rstrip('/\\')}/{default_name}"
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
            document = ProjectDocument(program)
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

    def _save_to(self, path: Path):
        if not self.has_open_project:
            return
        try:
            self.sync_all_pages()
            saved = self.document.save(path)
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
            if page:
                page.shutdown()
            self.code_tabs.removeTab(index)
            if page:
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
            self.save_project()
            return not self.document.dirty
        return True

    def run_project(self):
        if not self.has_open_project or self._execution_active():
            return
        self._clear_pending_debug()
        self.show_output_tab("构建")
        self.output_panel.build_log.clear()
        try:
            self.sync_all_pages()
            errors = [issue.message for issue in self.document.validate() if issue.level == "error"]
            if errors:
                self._report_execution_error("调试前检查失败：\n" + "\n".join(errors), tab="构建")
                return
            if self.current_file is not None and self.document.dirty:
                self._save_to(self.current_file)
                if self.document.dirty:
                    self._report_execution_error("项目保存失败，已取消调试构建。", tab="构建")
                    return
            elif self.current_file is None:
                self.output_panel.build_log.appendPlainText("[提示] 项目尚未保存到文件，将使用当前编辑内容构建。")
            configuration = replace(self._effective_build_configuration(), dry_run=False)
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                return
            root = self._project_root()
            generated_project, _generated = self.build_manager.generate(self.document.program, root, configuration)
            source_positions = {}
            for code_file in self.document.program.code_files:
                for statement_id, (line, _end) in self.document.get_statement_line_ranges(code_file.id).items():
                    source_positions[statement_id] = (code_file.id, line)
            self._pending_debug_source_map = SourceMap.from_generated(generated_project.files, source_positions)
            plan = self.build_manager.plan(root, configuration, "build")
            cmake = resolve_executable(configuration.cmake_path, root, plan.environment)
            if not cmake:
                raise ValueError("未找到 CMake，请检查项目环境")
            # Ensure a concrete launch target will be available after build;
            # this avoids entering the debugger with a stale or unrelated binary.
            expected = self.build_manager.executable_path(self.document.program, root, configuration)
            if expected is None:
                raise ValueError("当前项目没有可调试的可执行目标")
            self._pending_debug_configuration = configuration
            self.output_panel.build_log.appendPlainText(f"[配置] {configuration.name} · {configuration.platform} · {configuration.cmake_generator}")
            self.output_panel.build_log.appendPlainText(f"[开始] 调试前构建\n[工具] {cmake}\n[目录] {plan.build_dir}")
            self._process_kind = "debug_build"
            self.process_runner.start([[cmake, *command[1:]] for command in plan.commands], root, plan.environment)
        except (OSError, KeyError, ValueError) as error:
            self._clear_pending_debug()
            self._report_execution_error(f"调试前构建失败：{error}", tab="构建")

    def _clear_pending_debug(self) -> None:
        self._pending_debug_configuration = None
        self._pending_debug_source_map = None

    def _start_debug_session(self):
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("输出")
        self.output_message(f"[调试] 正在启动：{self.document.program.name}")
        try:
            configuration = self._pending_debug_configuration or self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                self._clear_pending_debug()
                return
            environment = tool_environment(self._project_root(), process_environment(configuration.environment))
            debugger = resolve_executable(configuration.debugger, self._project_root(), environment)
            executable = self.build_manager.launch_executable(self.document.program, self._project_root(), configuration)
            if not debugger:
                self._clear_pending_debug()
                self._report_execution_error("未检测到 GDB/LLDB，未启动进程；请打开“项目环境 → 环境变量”，点击“安装 IDE 构建与调试环境”。")
                return
            if not executable:
                self._clear_pending_debug()
                self._report_execution_error("当前活动配置尚未生成可执行程序，请先构建；IDE 会自动选择构建目标。")
                return
            directory = configuration.resolve_working_directory(self._project_root())
            if not configuration.working_directory:
                directory.mkdir(parents=True, exist_ok=True)
            if not directory.is_dir():
                raise ValueError(f"调试工作目录不存在：{directory}")
            self.debug_source_map = self._pending_debug_source_map or SourceMap()
            self.debug_session = MiDebuggerSession(debugger)
            pairs = []
            for item in self.breakpoints.all():
                if not item.enabled:
                    continue
                matches = self.debug_source_map.generated_for_source(item.file_id, item.line)
                for match in matches[:1]:
                    pairs.append((str((self._project_root() / configuration.output_dir / match.generated_file).resolve()), match.generated_line))
            self.debug_session.start(executable, configuration.arguments, directory, environment, pairs)
            self.debug_poll_timer.start()
            self._process_kind = "debug"
            self.output_message(f"[调试] 已启动：{debugger}")
            self._update_debug_actions()
            self._clear_pending_debug()
        except (OSError, KeyError, ValueError, TimeoutError) as error:
            self._close_debug_session()
            self._clear_pending_debug()
            self._report_execution_error(f"无法启动调试器：{error}")

    def check_project(self) -> bool:
        if not self.has_open_project:
            return False
        self.show_output_tab("输出")
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            if errors:
                for issue in errors:
                    self.output_message(f"[错误] {issue.message}")
                self.statusBar().showMessage("文档检查未通过", 5000)
                return False
            self.output_message(f"[检查] {self.document.program.name}：声明检查通过。")
            self.output_message("[说明] 仅检查文档结构；尚未执行或编译代码。")
            self.statusBar().showMessage("文档检查通过", 5000)
            return True
        except (KeyError, ValueError) as error:
            self._report_execution_error(f"文档检查失败：{error}")
            return False

    def stop_project(self):
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._clear_pending_debug()
        self._close_debug_session()
        self.process_runner.stop()

    def _close_debug_session(self) -> None:
        """Stop polling and release the native debugger process safely."""
        self.debug_poll_timer.stop()
        session, self.debug_session = self.debug_session, None
        if session is not None:
            session.close()
        if self._process_kind == "debug":
            self._process_kind = ""
        self._update_debug_actions()

    def break_debug(self) -> None:
        if self.debug_session:
            self.debug_session.pause()
            self._update_debug_actions()

    def debug_step(self, operation: str) -> None:
        if not self.debug_session:
            return
        {"单步跳过": self.debug_session.step_over, "单步执行": self.debug_session.step_into,
         "跳出函数": self.debug_session.step_out}.get(operation, lambda: None)()

    def evaluate_debug_expression(self) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("请先启动调试并暂停程序", 4000)
            return
        expression, accepted = QInputDialog.getText(self, "求值表达式", "C/C++ 表达式：")
        if not accepted or not expression.strip():
            return
        try:
            value = self.debug_session.evaluate(expression.strip())
            self.output_panel.set_watch_rows([(expression.strip(), value, "当前暂停帧")])
            self.show_output_tab("监视表")
        except (ValueError, TimeoutError) as error:
            QMessageBox.warning(self, "求值失败", str(error))

    def set_debug_value(self) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("只有程序暂停时才能修改变量", 4000)
            return
        expression, accepted = QInputDialog.getText(self, "修改变量值", "变量或表达式：")
        if not accepted or not expression.strip():
            return
        value, accepted = QInputDialog.getText(self, "修改变量值", "新值：")
        if not accepted:
            return
        try:
            self.debug_session.set_value(expression.strip(), value)
            self.output_message(f"[调试] 已写入 {expression.strip()} = {value}")
        except (ValueError, TimeoutError) as error:
            QMessageBox.warning(self, "修改失败", str(error))

    def _poll_debug_events(self) -> None:
        if not self.debug_session:
            return
        for event in self.debug_session.poll_events():
            self._handle_debug_event(event)
        self._update_debug_actions()

    def _handle_debug_event(self, event: DebugEvent) -> None:
        if event.kind == "console":
            if event.payload.get("text"):
                self.output_message("[调试] " + event.payload["text"])
        elif event.kind == "stopped":
            self.output_message("[调试] 已暂停：" + event.payload.get("reason", "断点或单步"))
            try:
                rows = [(name, value, "局部变量") for name, value in self.debug_session.list_variables()] if self.debug_session else []
                self.output_panel.set_variable_rows(rows)
            except (ValueError, TimeoutError):
                self.output_panel.set_variable_rows([])
            self._locate_debug_frame(event.payload)
        elif event.kind == "exited":
            self.output_message("[调试] 进程已退出")
            self._close_debug_session()

    def _locate_debug_frame(self, payload: dict[str, str]) -> None:
        file_name = payload.get("fullname", "")
        try:
            line = int(payload.get("line", "0") or 0)
        except (TypeError, ValueError):
            return
        if not file_name or not line:
            return
        # GDB may return a Windows path, a POSIX path, or a path relative to
        # the generated output directory.  SourceMap stores POSIX relative
        # paths, so normalize all forms before looking up the frame.  The
        # basename fallback also handles adapters that strip the directory.
        generated = Path(file_name)
        output_root = (self._project_root() / self.build_configuration.output_dir).resolve()
        try:
            relative = generated.resolve().relative_to(output_root).as_posix()
        except (OSError, ValueError):
            relative = str(file_name).replace("\\", "/").lstrip("./")
        entry = self.debug_source_map.by_generated(relative, line)
        if entry is None:
            basename = Path(relative).name
            entry = next((item for item in self.debug_source_map.entries
                          if Path(item.generated_file).name == basename
                          and item.generated_line == line), None)
        if entry is None:
            return
        code_file = self.document.get_code_file(entry.source_file_id)
        if code_file is None:
            return
        page = next((self.code_tabs.widget(index) for index in range(self.code_tabs.count())
                     if isinstance(self.code_tabs.widget(index), CodePage) and self.code_tabs.widget(index).code_file_id == code_file.id), None)
        if page is None:
            page = self._create_code_page(code_file.id)
        self.code_tabs.setCurrentWidget(page)
        if not page.set_mode("source"):
            return
        cursor = page.source_editor.textCursor()
        block = page.source_editor.document().findBlockByLineNumber(entry.source_line - 1)
        if not block.isValid():
            return
        cursor.setPosition(block.position())
        page.source_editor.setTextCursor(cursor)
        page.source_editor.centerCursor()
        page.source_editor.ensureCursorVisible()
        # setCurrentWidget/set_mode can synchronously rebuild the page.  Queue
        # one final focus pass so the editor remains focused after a stop event
        # even when the debugger poll timer and tab-change signal overlap.
        page.source_editor.setFocus(Qt.FocusReason.OtherFocusReason)
        QTimer.singleShot(0, lambda editor=page.source_editor: editor.setFocus(Qt.FocusReason.OtherFocusReason))
        self.output_message(f"[调试] 已定位源码第 {entry.source_line} 行")

    def restart_debug(self) -> None:
        if self.process_runner.active and self._process_kind == "run":
            self._restart_requested = True
            self.process_runner.stop()
        elif not self._execution_active():
            self.start_without_debug()

    def _restart_last_run(self) -> None:
        if not self._restart_requested or self._last_run_request is None:
            return
        self._restart_requested = False
        commands, directory, environment = self._last_run_request
        try:
            self._process_kind = "run"
            self.process_runner.start(commands, directory, environment)
        except ValueError as error:
            self.output_message(f"[错误] 重新启动失败：{error}")
            self._process_kind = ""

    def start_without_debug(self) -> None:
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("输出")
        self.output_message(f"[运行] 正在启动：{self.document.program.name}")
        try:
            configuration = self._effective_build_configuration()
            environment = tool_environment(self._project_root(), process_environment(configuration.environment))
            executable = self.build_manager.launch_executable(self.document.program, self._project_root(), configuration)
            if not executable:
                raise ValueError("当前活动配置尚未生成可执行程序，请先构建；IDE 会自动选择构建目标")
            directory = configuration.resolve_working_directory(self._project_root())
            if not configuration.working_directory:
                directory.mkdir(parents=True, exist_ok=True)
            if not directory.is_dir():
                raise ValueError(f"工作目录不存在：{directory}")
            if any(self.code_tabs.widget(index).has_pending for index in range(self.code_tabs.count())) or self.document.dirty:
                self.output_message("[警告] 项目有未保存修改，本次运行已有程序，未自动保存或重新构建。")
            self.output_message(f"[运行] {executable}")
            self._restart_requested = False
            self._last_run_request = ([[executable, *configuration.arguments]], directory, environment)
            self._process_kind = "run"
            self.process_runner.start(*self._last_run_request)
        except (OSError, ValueError) as error:
            self._process_kind = ""
            self._update_debug_actions()
            self._report_execution_error(f"无法启动程序：{error}")

    def show_output_tab(self, title: str) -> None:
        if title == "断点":
            self._refresh_breakpoint_list()
        self.bottom_dock.show()
        self.output_panel.show_tab(title)

    def _report_execution_error(self, message: str, *, tab: str = "输出") -> None:
        self.show_output_tab(tab)
        target = {"输出": self.output, "构建": self.output_panel.build_log,
                  "转换报告": self.output_panel.conversion_report}[tab]
        text = f"[错误] {message}"
        target.appendPlainText(text)
        self.output_panel.errors.appendPlainText(text)
        self.statusBar().showMessage(message.splitlines()[0], 7000)

    def detect_build_environment(self) -> None:
        self.show_output_tab("输出")
        self.output_message(f"[IDE] Python {sys.version.split()[0]} · {sys.executable}")
        for line in environment_report(self.document.get_build_configuration(), self._project_root()):
            self.output_message(f"[环境] {line}")

    def _on_process_command(self, command: str) -> None:
        target = self.output if self._process_kind == "run" else self.output_panel.build_log
        target.appendPlainText(f"[命令] {command}\n")

    def _on_process_output(self, text: str) -> None:
        target = self.output if self._process_kind == "run" else self.output_panel.build_log
        cursor = target.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        target.setTextCursor(cursor)
        target.ensureCursorVisible()

    def _on_process_finished(self, successful: bool, cancelled: bool) -> None:
        process_kind = self._process_kind
        state = "已取消" if cancelled else "成功" if successful else "失败"
        target = self.output if self._process_kind == "run" else self.output_panel.build_log
        target.appendPlainText(f"[完成] {state}")
        self.statusBar().showMessage(f"进程{state}", 5000)
        self._process_kind = ""
        self._update_debug_actions()
        if process_kind == "debug_build":
            if successful and not cancelled:
                QTimer.singleShot(0, self._start_debug_session)
            else:
                self._clear_pending_debug()
            return
        if self._restart_requested:
            QTimer.singleShot(0, self._restart_last_run)

    def _project_root(self) -> Path:
        if self.current_file is not None:
            return self.current_file.parent.resolve()
        return Path.cwd().resolve()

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

    def generate_cpp_project(self) -> None:
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("转换报告")
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            self.output_panel.conversion_report.clear()
            if errors:
                self.output_panel.conversion_report.appendPlainText("转换前校验失败：")
                for issue in errors:
                    self.output_panel.conversion_report.appendPlainText(f"[错误] {issue.code}: {issue.message}")
                self.statusBar().showMessage("C++ 转换未执行", 5000)
                return
            project, generated = self.build_manager.generate(self.document.program, self._project_root(), self.build_configuration)
            self.output_panel.conversion_report.appendPlainText(f"项目：{project.name}")
            for diagnostic in project.diagnostics:
                self.output_panel.conversion_report.appendPlainText(f"[警告] {diagnostic}")
            for target in generated:
                self.output_panel.conversion_report.appendPlainText(f"[生成] {target}")
            self.output_panel.conversion_report.appendPlainText("[完成] C++ 工程已生成，可使用 CMake 构建。")
            self.refresh_project_tree()
            self.statusBar().showMessage("C++ 工程生成完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self.output_panel.conversion_report.appendPlainText(f"[错误] {error}")
            self._report_execution_error(f"生成 C++ 工程失败：{error}", tab="转换报告")

    def export_cpp_project(self) -> None:
        if not self.has_open_project or self._execution_active():
            return
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            if errors:
                self._report_execution_error("导出前检查失败：\n" + "\n".join(issue.message for issue in errors), tab="转换报告")
                return
            directory = QFileDialog.getExistingDirectory(self, "选择 C++ 导出目录", str(self._project_root() / "export"))
            if not directory:
                return
            result = CProjectExporter().export(self.document.program, ExportProjectOptions(Path(directory)))
            self.show_output_tab("转换报告")
            self.output_panel.conversion_report.clear()
            self.output_panel.conversion_report.appendPlainText("\n".join(result.report))
            self.output_panel.conversion_report.appendPlainText(f"[完成] C++ 项目已导出：{result.output_dir}")
            self.statusBar().showMessage("C++ 项目导出完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"导出 C++ 项目失败：{error}", tab="转换报告")

    def build_cpp_project(self, operation: str = "build") -> None:
        if not self.has_open_project or self._execution_active():
            return
        if isinstance(operation, bool):
            operation = "build"
        self.show_output_tab("构建")
        try:
            self.sync_all_pages()
            errors = [issue.message for issue in self.document.validate() if issue.level == "error"]
            if errors:
                raise ValueError("\n".join(errors))
            configuration = self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=False):
                return
            root = self._project_root()
            plan = self.build_manager.plan(root, configuration, operation)
            self.output_panel.build_log.clear()
            self.output_panel.build_log.appendPlainText(f"[配置] {configuration.name} · {configuration.platform} · {configuration.cmake_generator}")
            if configuration.dry_run:
                result = self.build_manager.build(self.document.program, root, configuration, dry_run=True, operation=operation)
                for command in result.commands:
                    self.output_panel.build_log.appendPlainText("[预演命令] " + subprocess.list2cmdline(command))
                self.output_panel.build_log.appendPlainText(result.output)
                self.statusBar().showMessage("C++ 构建预演完成，未执行编译器", 5000)
                return
            if self.current_file is None:
                raise ValueError("请先保存项目，再执行实际构建")
            cmake = resolve_executable(configuration.cmake_path, root, plan.environment)
            if not cmake:
                raise ValueError("未找到 CMake，请检查项目环境")
            if operation == "clean" and not (plan.build_dir / "CMakeCache.txt").is_file():
                raise ValueError("当前配置尚未生成构建缓存，无需清理")
            if configuration.compiler and not resolve_executable(configuration.compiler, root, plan.environment):
                raise ValueError("未找到配置的 C++ 编译器")
            label = {"build": "构建", "rebuild": "重新构建", "clean": "清理构建产物"}[operation]
            self.output_panel.build_log.appendPlainText(f"[开始] {label}\n[工具] {cmake}\n[目录] {plan.build_dir}")
            if operation != "clean":
                self.build_manager.generate(self.document.program, root, configuration)
            self._process_kind = "build"
            self.process_runner.start([[cmake, *command[1:]] for command in plan.commands], root, plan.environment)
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"C++ 构建失败：{error}", tab="构建")

    def _ensure_managed_tool_directory(self, configuration: BuildConfiguration, *, require_debugger: bool) -> bool:
        """Ensure auto-managed builds/debugging have the shared IDE tools.

        A missing portable bundle is surfaced before CMake/GDB is launched,
        with a direct path to the environment dialog where it can be installed.
        Manual profiles retain their existing PATH/custom-tool behavior.
        """
        if not configuration.auto_toolchain:
            return True
        tools_root = ide_tools_root().resolve()
        bundle = inspect_bundled_toolchain(tools_root)
        if not bundle["exists"]:
            message = (f"未找到 IDE 公共构建/调试环境目录：{tools_root}\n"
                       "请在“项目环境 → 环境变量”中安装或指定该目录后重试。")
            self._report_execution_error(message, tab="输出" if require_debugger else "构建")
            return False
        # Auto-managed mode is deliberately tied to the single portable
        # bundle.  Do not silently fall back to PATH: that defeats the goal of
        # a project that opens and builds without machine-specific setup.
        required = ["cmake_path", "compiler", "ninja_path"]
        if require_debugger:
            required.append("debugger")
        missing = [name for name in required if name in bundle["missing"]]
        if missing:
            labels = {"cmake_path": "CMake", "compiler": "C++ 编译器", "ninja_path": "Ninja", "debugger": "GDB/lldb-mi"}
            names = "、".join(labels.get(item, item) for item in missing)
            self._report_execution_error(
                f"IDE 公共工具目录缺少：{names}\n目录：{tools_root}\n"
                "请打开项目环境安装或修复工具后重试。",
                tab="输出" if require_debugger else "构建",
            )
            return False
        return True

    def output_message(self, message: str):
        self.output.appendPlainText(message)
        if message.startswith("[错误]"):
            self.output_panel.errors.appendPlainText(message)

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

    def _update_window_title(self):
        name = (self.current_file.name if self.current_file else self.document.program.name) if self.has_open_project else "未打开项目"
        marker = " *" if self.document.dirty else ""
        self.setWindowTitle(f"SuLang IDE · 速语言转 C++ - {name}{marker}")
        if hasattr(self, "document_status"):
            self.document_status.setText("未打开项目" if not self.has_open_project else "未保存修改" if self.document.dirty else ("已保存" if self.current_file else "未保存到文件"))
            self.document_status.setToolTip("未打开项目" if not self.has_open_project else str(self.current_file) if self.current_file else "项目尚未保存到文件")
        self._update_debug_actions()

    def show_about(self):
        QMessageBox.about(self, "关于", "SuLang（速语言）IDE\nPython 3.14 + PySide6\nAST 驱动项目编辑器")

    def closeEvent(self, event):
        if self._execution_active():
            answer = QMessageBox.question(self, "退出 IDE", "仍有构建或程序运行，停止并退出？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self._confirm_discard_or_save():
            self._restart_requested = False
            self._launch_debug_after_config = False
            self._close_debug_session()
            self.process_runner.shutdown()
            for index in range(self.code_tabs.count()):
                self.code_tabs.widget(index).shutdown()
            event.accept()
        else:
            event.ignore()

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


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SuLang IDE")
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    return app.exec()
