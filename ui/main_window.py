from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QApplication, QDockWidget, QFileDialog, QLabel, QMainWindow, QMessageBox,
    QPushButton, QSizePolicy, QStackedWidget, QStatusBar, QStyle, QTabWidget,
    QToolBar, QVBoxLayout, QWidget,
)

from compiler import BuildConfiguration, BuildManager
from model.ast import Assembly, CodeFile, DataType, Statement, Subroutine
from state.document import ProjectDocument
from state.structure_editor import AssemblyEditor
from storage.source_serializer import SourceSerializer
from ui.code_editor import CodeEditor
from ui.code_page import CodePage
from ui.panels import NODE_ROLE, OutputPanel, ProjectPanel, PropertyPanel
from ui.project_dialogs import ModuleReferenceDialog


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.document = ProjectDocument.create_default()
        self.build_manager = BuildManager()
        self.current_file: Path | None = None
        self._syncing_page = False
        self.setObjectName("MainWindow")
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.setWindowTitle("EIDE · 易语言转 C++ IDE - 未命名项目")
        self.resize(1400, 900)
        self.setMinimumSize(920, 580)
        self.setStatusBar(QStatusBar())
        self._create_workspace()
        self._create_status_widgets()
        self._create_actions()
        self._create_menus()
        self._create_toolbar()
        self._apply_style()
        self.reset_layout()
        first_file = next(iter(self.document.program.code_files), None)
        if first_file:
            self.open_code_file(first_file.id)
        self._update_window_title()
        self.statusBar().showMessage("就绪", 3000)

    def _create_workspace(self):
        self.code_tabs = QTabWidget()
        self.code_tabs.setObjectName("CodeTabs")
        self.code_tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.code_tabs.setTabsClosable(True)
        self.code_tabs.setMovable(True)
        self.code_tabs.setDocumentMode(True)
        self.code_tabs.setUsesScrollButtons(True)
        self.code_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.code_tabs.tabCloseRequested.connect(self.close_code_tab)
        self.code_tabs.currentChanged.connect(self.on_code_tab_changed)
        self.empty_editor = self._make_empty_editor()
        self.editor_stack = QStackedWidget()
        self.editor_stack.setMinimumWidth(400)
        self.editor_stack.addWidget(self.empty_editor)
        self.editor_stack.addWidget(self.code_tabs)
        self.setCentralWidget(self.editor_stack)

        self.project_panel = ProjectPanel()
        self.project_tree = self.project_panel.tree
        self.left_tabs = self.project_panel.tabs
        self.library_tree = self.project_panel.library_tree
        self.project_panel.node_selected.connect(self._on_node_selected)
        self.project_dock = self._make_dock("解决方案资源管理器", "ProjectDock", self.project_panel)

        self.property_panel = PropertyPanel()
        self.property_dock = self._make_dock("属性", "PropertyDock", self.property_panel)

        self.output_panel = OutputPanel()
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
        self.document_status = QLabel("未保存到文件")
        self.cursor_status = QLabel("行 1，列 1")
        self.encoding_status = QLabel("UTF-8")
        self.runtime_status = QLabel(f"Python {sys.version_info.major}.{sys.version_info.minor}")
        for label in (self.document_status, self.cursor_status, self.encoding_status, self.runtime_status):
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
        self.resizeDocks([self.project_dock, self.property_dock], [230, 250], Qt.Orientation.Horizontal)
        self.resizeDocks([self.bottom_dock], [190], Qt.Orientation.Vertical)
        self.left_tabs.setCurrentIndex(0)



    def refresh_project_tree(self):
        self.project_panel.refresh(self.document.program)
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if isinstance(page, CodePage) and page.document is self.document:
                page.refresh_navigation()
        self._refresh_properties()

    def _refresh_properties(self) -> None:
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
        self.save_as_action = QAction("另存为…", self, shortcut="Ctrl+Shift+S", triggered=self.save_as_project)
        self.save_source_action = QAction("导出源码…", self, triggered=self.save_source_file)
        self.exit_action = QAction("退出", self, shortcut=QKeySequence.Quit, triggered=self.close)
        self.undo_action = QAction("撤销", self, shortcut=QKeySequence.Undo, triggered=self.undo_current)
        self.redo_action = QAction("重做", self, shortcut="Ctrl+Y", triggered=self.redo_current)
        self.cut_action = QAction("剪切", self, shortcut=QKeySequence.Cut, triggered=self.cut_current)
        self.copy_action = QAction("复制", self, shortcut=QKeySequence.Copy, triggered=self.copy_current)
        self.paste_action = QAction("粘贴", self, shortcut=QKeySequence.Paste, triggered=self.paste_current)
        self.run_action = QAction("检查项目", self, shortcut="F5", triggered=self.run_project)
        self.run_action.setToolTip("检查文档声明；不执行外部编译器")
        self.generate_cpp_action = QAction("生成 C++ 工程", self, shortcut="Ctrl+F7", triggered=self.generate_cpp_project)
        self.build_action = QAction("构建 C++（dry-run）", self, shortcut="Ctrl+Shift+B", triggered=self.build_cpp_project)
        self.stop_action = QAction("停止（未接入）", self, shortcut="Shift+F5")
        self.stop_action.setEnabled(False)
        self.new_page_action = QAction("新建子程序", self, shortcut="Ctrl+Shift+N", triggered=self.new_subroutine)
        self.new_file_action = QAction("新建代码文件", self, shortcut="Ctrl+Alt+N", triggered=self.new_code_file)
        self.add_reference_action = QAction("添加模块引用", self, shortcut="Ctrl+Alt+R", triggered=self.add_module_reference)
        self.add_cpp_embed_action = QAction("添加 C++ 嵌入", self, shortcut="Ctrl+Alt+C", triggered=self.add_cpp_embed)
        self.close_page_action = QAction("关闭代码页", self, shortcut="Ctrl+W", triggered=self.close_current_page)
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
            (self.generate_cpp_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.build_action, QStyle.StandardPixmap.SP_DialogApplyButton),
            (self.new_page_action, QStyle.StandardPixmap.SP_FileDialogNewFolder),
            (self.new_file_action, QStyle.StandardPixmap.SP_FileIcon),
        ):
            action.setIcon(self.style().standardIcon(standard_icon))
        for action in (self.new_action, self.open_action, self.save_action, self.new_file_action, self.new_page_action, self.generate_cpp_action, self.build_action):
            action.setToolTip(f"{action.text()}  {action.shortcut().toString()}")

    def close_current_page(self) -> None:
        if self.code_tabs.currentIndex() >= 0:
            self.close_code_tab(self.code_tabs.currentIndex())

    def cycle_page(self, direction: int) -> None:
        count = self.code_tabs.count()
        if count:
            self.code_tabs.setCurrentIndex((self.code_tabs.currentIndex() + direction) % count)

    def _create_menus(self):
        file_menu = self.menuBar().addMenu("文件(&F)")
        for action in (self.new_action, self.open_action, self.save_action, self.save_as_action, self.save_source_action):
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
        view_menu.addSeparator()
        view_menu.addAction(self.reset_layout_action)

        project_menu = self.menuBar().addMenu("项目(&P)")
        for action in (self.new_file_action, self.new_page_action, self.add_reference_action, self.add_cpp_embed_action):
            project_menu.addAction(action)
        project_menu.addSeparator()
        project_menu.addAction(self.save_source_action)

        build_menu = self.menuBar().addMenu("构建(&B)")
        build_menu.addAction(self.generate_cpp_action)
        build_menu.addAction(self.build_action)
        build_menu.addSeparator()
        build_menu.addAction(self.run_action)

        debug_menu = self.menuBar().addMenu("调试(&D)")
        debug_menu.addAction(self.run_action)
        debug_menu.addAction(self.stop_action)

        tools_menu = self.menuBar().addMenu("工具(&T)")
        tools_menu.addAction(self.add_reference_action)
        tools_menu.addAction(self.add_cpp_embed_action)

        window_menu = self.menuBar().addMenu("窗口(&W)")
        for action in (self.close_page_action, self.next_page_action, self.previous_page_action):
            window_menu.addAction(action)
        self.menuBar().addMenu("帮助(&H)").addAction(self.about_action)

    def _create_toolbar(self):
        self.toolbar = QToolBar("标准工具栏", self)
        self.toolbar.setObjectName("MainToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(16, 16))
        self.toolbar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        for group in (
            (self.new_action, self.open_action, self.save_action),
            (self.undo_action, self.redo_action),
            (self.new_file_action, self.new_page_action, self.add_reference_action, self.add_cpp_embed_action),
        ):
            if self.toolbar.actions():
                self.toolbar.addSeparator()
            for action in group:
                self.toolbar.addAction(action)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.toolbar.addWidget(spacer)
        mode_label = QLabel("EIDE · 表格声明 / 源码 / C++")
        mode_label.setObjectName("RuntimeLabel")
        self.toolbar.addWidget(mode_label)
        self.addToolBar(self.toolbar)

        self.build_toolbar = QToolBar("构建工具栏", self)
        self.build_toolbar.setObjectName("BuildToolbar")
        self.build_toolbar.setMovable(False)
        self.build_toolbar.setIconSize(QSize(16, 16))
        for action in (self.generate_cpp_action, self.build_action, self.run_action, self.stop_action):
            self.build_toolbar.addAction(action)
        self.build_toolbar.addSeparator()
        self.build_toolbar.addWidget(QLabel("配置：Debug"))
        self.build_toolbar.addWidget(QLabel("平台：x64"))
        self.addToolBar(self.build_toolbar)

    def on_tree_item_clicked(self, item, _column):
        data = item.data(0, NODE_ROLE)
        if data:
            self._on_node_selected(*data)

    def _on_node_selected(self, kind: str, node_id: str) -> None:
        if kind == "code_file":
            self.open_code_file(node_id)
        elif kind in {"assembly", "subroutine"}:
            self.open_code_page(node_id)
        elif kind == "module_reference":
            self.property_panel.show_node(self.document.program, kind, node_id)
        elif kind == "cpp_embed":
            code_file = next((item for item in self.document.program.code_files if any(embed.id == node_id for embed in item.cpp_embeds)), None)
            if code_file is not None:
                self.open_code_file(code_file.id)
                page = self.current_page()
                if page is not None:
                    page.set_mode("source")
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
        index = self.code_tabs.addTab(page, page.page_name)
        self.code_tabs.setTabToolTip(index, page.page_name)
        return page

    def close_code_tab(self, index):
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
        self.editor_stack.setCurrentWidget(self.code_tabs if page else self.empty_editor)
        if page and page.document is self.document:
            page.refresh_navigation()
            kind, node_id = ("subroutine", page.subroutine_id) if page.subroutine_id else ("assembly", page.assembly_id)
            self.project_panel.select_node(kind, node_id)
            self.property_panel.show_node(self.document.program, kind, node_id)
            self.property_panel.set_pending(page.has_pending)
        else:
            self.property_panel.show_node(self.document.program, "program", self.document.program.id)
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
        self._update_tab_titles()
        self._update_window_title()

    def new_code_file(self):
        try:
            code_file_id = self.document.create_code_file()
            self.refresh_project_tree()
            self.open_code_file(code_file_id)
            self.output_message(f"已新建代码文件：{self.document.get_code_file(code_file_id).name}")
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "新建代码文件失败", str(error))

    def new_subroutine(self):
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
        if not self._confirm_discard_or_save():
            return
        self.document = ProjectDocument.create_default()
        self.current_file = None
        self._close_all_tabs_without_prompt()
        self.refresh_project_tree()
        first_file = next(iter(self.document.program.code_files), None)
        if first_file:
            self.open_code_file(first_file.id)
        self._update_window_title()
        self.output_message("已新建项目")

    def open_project(self):
        if not self._confirm_discard_or_save():
            return
        file_name, _ = QFileDialog.getOpenFileName(self, "打开项目或源码", "", "项目 (*.eproj *.e);;所有文件 (*.*)")
        if not file_name:
            return
        path = Path(file_name)
        try:
            if path.suffix.lower() == ".e":
                source = path.read_text(encoding="utf-8")
                document = ProjectDocument(SourceSerializer().deserialize(source))
                document.path = path.with_suffix(".eproj")
            else:
                document = ProjectDocument.load(path)
            self.document = document
            self.current_file = document.path
            self._close_all_tabs_without_prompt()
            self.refresh_project_tree()
            first_file = next(iter(self.document.program.code_files), None)
            if first_file:
                self.open_code_file(first_file.id)
            self._update_window_title()
            self.output_message(f"已打开：{path}")
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "打开失败", str(error))

    def save_project(self):
        if self.current_file is None:
            self.save_as_project()
            return
        self._save_to(self.current_file)

    def save_as_project(self):
        file_name, _ = QFileDialog.getSaveFileName(self, "保存项目", "项目.eproj", "易语言项目 (*.eproj)")
        if file_name:
            self._save_to(Path(file_name).with_suffix(".eproj"))

    def _save_to(self, path: Path):
        try:
            self.sync_all_pages()
            saved = self.document.save(path)
            self.current_file = saved
            for index in range(self.code_tabs.count()):
                self.code_tabs.widget(index).mark_saved()
            self._update_tab_titles()
            self._update_window_title()
            self.output_message(f"项目已保存：{saved}")
            self.statusBar().showMessage("项目已保存")
        except (OSError, ValueError, KeyError) as error:
            QMessageBox.critical(self, "保存失败", str(error))

    def save_source_file(self):
        try:
            self.sync_all_pages()
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "导出源码失败", str(error))
            return
        file_name, _ = QFileDialog.getSaveFileName(self, "保存源码", "项目.e", "易语言源码 (*.e)")
        if file_name:
            try:
                saved = self.document.save_source(file_name)
                self.output_message(f"源码已保存：{saved}")
            except OSError as error:
                QMessageBox.critical(self, "保存源码失败", str(error))

    def _close_all_tabs_without_prompt(self):
        while self.code_tabs.count():
            page = self.code_tabs.widget(0)
            if page:
                page.shutdown()
            self.code_tabs.removeTab(0)
            if page:
                page.deleteLater()

    def _confirm_discard_or_save(self) -> bool:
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
        self.bottom_dock.show()
        self.bottom_tabs.setCurrentIndex(1)
        try:
            self.sync_all_pages()
            errors = [issue for issue in self.document.validate() if issue.level == "error"]
            if errors:
                for issue in errors:
                    self.output_message(f"[错误] {issue.message}")
                self.statusBar().showMessage("文档检查未通过", 5000)
                return
            self.output_message(f"[检查] {self.document.program.name}：声明检查通过。")
            self.output_message("[说明] 仅检查文档结构；尚未执行或编译代码。")
            self.statusBar().showMessage("文档检查通过", 5000)
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "文档检查失败", str(error))

    def stop_project(self):
        self.output_message("[说明] 运行后端尚未接入，没有正在运行的程序。")

    def _project_root(self) -> Path:
        if self.current_file is not None:
            return self.current_file.parent.resolve()
        return Path.cwd().resolve()

    def add_module_reference(self) -> None:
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

    def add_cpp_embed(self) -> None:
        page = self.current_page()
        code_file_id = page.code_file_id if page is not None else next(iter(self.document.program.code_files), None).id if self.document.program.code_files else ""
        if not code_file_id:
            QMessageBox.warning(self, "添加 C++ 嵌入", "当前项目没有可用的代码文件。")
            return
        try:
            embed_id = self.document.add_cpp_embed(code_file_id)
            self.refresh_project_tree()
            self.refresh_open_pages()
            self.output_message(f"[C++] 已添加嵌入区块：{embed_id}")
            self._update_window_title()
            if page is not None:
                page.set_mode("source")
        except (KeyError, ValueError) as error:
            QMessageBox.critical(self, "添加 C++ 嵌入失败", str(error))

    def generate_cpp_project(self) -> None:
        self.bottom_dock.show()
        self.bottom_tabs.setCurrentWidget(self.output_panel.conversion_report)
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
            project, generated = self.build_manager.generate(self.document.program, self._project_root())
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
            QMessageBox.critical(self, "生成 C++ 工程失败", str(error))

    def build_cpp_project(self) -> None:
        self.bottom_dock.show()
        self.bottom_tabs.setCurrentWidget(self.output_panel.build_log)
        try:
            self.sync_all_pages()
            result = self.build_manager.build(
                self.document.program,
                self._project_root(),
                BuildConfiguration(),
                dry_run=True,
            )
            self.output_panel.build_log.clear()
            self.output_panel.build_log.appendPlainText("命令：" + " ".join(result.command))
            self.output_panel.build_log.appendPlainText(result.output)
            for target in result.generated:
                self.output_panel.build_log.appendPlainText(f"[生成] {target}")
            self.output_panel.build_log.appendPlainText("[dry-run] 未执行外部编译器；请确认后续 CMake/MSBuild 配置。")
            self.statusBar().showMessage("C++ 构建 dry-run 完成", 5000)
        except (OSError, KeyError, ValueError) as error:
            self.output_panel.build_log.appendPlainText(f"[错误] {error}")
            QMessageBox.critical(self, "C++ 构建失败", str(error))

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
        name = self.current_file.name if self.current_file else self.document.program.name
        marker = " *" if self.document.dirty else ""
        self.setWindowTitle(f"EIDE · 易语言转 C++ IDE - {name}{marker}")
        if hasattr(self, "document_status"):
            self.document_status.setText("未保存修改" if self.document.dirty else ("已保存" if self.current_file else "未保存到文件"))
            self.document_status.setToolTip(str(self.current_file) if self.current_file else "项目尚未保存到文件")

    def show_about(self):
        QMessageBox.about(self, "关于", "易语言风格 IDE\nPython 3.14 + PySide6\nAST 驱动项目编辑器")

    def closeEvent(self, event):
        if self._confirm_discard_or_save():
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
        self.setStyleSheet(Path(__file__).with_name("theme.qss").read_text(encoding="utf-8-sig"))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("EIDE")
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    return app.exec()
