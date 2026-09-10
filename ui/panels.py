from __future__ import annotations

from collections.abc import Iterable
from time import monotonic

from PySide6.QtCore import QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from model.build_configuration import BuildConfiguration
from model.ast import Program
from ui.breakpoint_panel import BreakpointPanel
from ui.icons import SolutionIcons
from ui.solution_tree import REFERENCE_CATEGORIES, SolutionNode, build_modern_solution_tree, source_path


NODE_ROLE = Qt.ItemDataRole.UserRole
SEARCH_ROLE = int(NODE_ROLE) + 1
DEFAULT_EXPANDED_ROLE = int(NODE_ROLE) + 2


def configure_table(table: QTableWidget, headers: list[str]) -> None:
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(28)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setStretchLastSection(True)


def walk_tree(tree: QTreeWidget) -> Iterable[QTreeWidgetItem]:
    pending = [tree.topLevelItem(index) for index in reversed(range(tree.topLevelItemCount()))]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(item.child(index) for index in reversed(range(item.childCount())))


class ProjectPanel(QWidget):
    node_selected = Signal(str, str)
    node_activated = Signal(str, str)
    context_node_selected = Signal(str, str)
    node_action_requested = Signal(str, str, str)
    locate_current_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("WorkspacePanel")
        self.icons = SolutionIcons()
        self._program: Program | None = None
        self._configuration = BuildConfiguration()
        self._program_id: str | None = None
        self._nodes: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._last_activation: tuple[str, str, float] | None = None
        self._unfiltered_expanded: dict[tuple[str, str], bool] | None = None
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.tabs.setDocumentMode(True)
        self.tree = QTreeWidget()
        self.tree.setObjectName("SolutionTree")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setAccessibleName("解决方案资源管理器")
        self.tree.currentItemChanged.connect(self._select_node)
        self.tree.itemActivated.connect(self._activate_node)
        self.tree.itemDoubleClicked.connect(self._activate_node)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.search = QLineEdit()
        self.search.setObjectName("SolutionSearch")
        self.search.setPlaceholderText("搜索文件、符号或路径…")
        self.search.setAccessibleName("搜索解决方案")
        self.search.addAction(self.icons.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_tree)
        self.toolbar = QToolBar()
        self.toolbar.setObjectName("SolutionToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(16, 16))
        self.locate_action = self.toolbar.addAction(self.icons.icon("locate"), "定位当前代码文件")
        self.locate_action.setToolTip("定位当前代码文件（清除筛选并展开所属目录）")
        self.locate_action.setEnabled(False)
        self.locate_action.triggered.connect(lambda: self.locate_current_requested.emit())
        self.collapse_action = self.toolbar.addAction(self.icons.icon("collapse"), "全部折叠")
        self.collapse_action.setToolTip("折叠所有分类，保留项目根节点（清除筛选）")
        self.collapse_action.triggered.connect(self.collapse_all)
        self.filter_hint = QLabel("没有匹配的文件或符号")
        self.filter_hint.setObjectName("PanelHint")
        self.filter_hint.setWordWrap(True)
        self.filter_hint.hide()
        folder_page = QWidget()
        folder_layout = QVBoxLayout(folder_page)
        folder_layout.setContentsMargins(6, 6, 6, 0)
        folder_layout.setSpacing(4)
        folder_layout.addWidget(self.toolbar)
        folder_layout.addWidget(self.search)
        folder_layout.addWidget(self.filter_hint)
        folder_layout.addWidget(self.tree, 1)
        self.tabs.addTab(folder_page, "解决方案")
        self.library_tree = QTreeWidget()
        self.library_tree.setHeaderHidden(True)
        self.library_tree.setUniformRowHeights(True)
        self._build_library()
        library_page = QWidget()
        library_page.setObjectName("LibraryPanel")
        library_layout = QVBoxLayout(library_page)
        library_layout.setContentsMargins(6, 6, 6, 0)
        library_layout.addWidget(self.library_tree, 1)
        library_hint = QLabel("命令参考 · 支持库与运行后端尚未接入")
        library_hint.setObjectName("PanelHint")
        library_hint.setWordWrap(True)
        library_layout.addWidget(library_hint)
        self.tabs.addTab(library_page, "支持库")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.setMinimumWidth(210)
        self.clear_project()

    def clear_project(self) -> None:
        """Reset project-specific state while keeping command reference content."""
        self._program = None
        self._program_id = None
        self._configuration = BuildConfiguration()
        self._last_activation = None
        self._unfiltered_expanded = None
        with QSignalBlocker(self.tree), QSignalBlocker(self.search):
            self._nodes.clear()
            self.tree.clear()
            self.search.clear()
        self.filter_hint.hide()
        self.tree.setEnabled(False)
        self.search.setEnabled(False)
        self.toolbar.setEnabled(False)
        self.locate_action.setEnabled(False)
        self.collapse_action.setEnabled(False)

    def _build_library(self) -> None:
        for title, commands in (
            ("流程控制", ("如果", "否则", "循环", "返回")),
            ("调试命令", ("调试输出",)),
            ("数据类型", ("整数型", "小数型", "文本型", "逻辑型", "字节集")),
        ):
            category = QTreeWidgetItem([title])
            self.library_tree.addTopLevelItem(category)
            for command in commands:
                item = QTreeWidgetItem([command])
                item.setToolTip(0, "仅供参考，不会自动修改代码。")
                category.addChild(item)
            category.setExpanded(True)

    def _select_node(self, item: QTreeWidgetItem | None, previous: QTreeWidgetItem | None) -> None:
        if item is not None:
            data = item.data(0, NODE_ROLE)
            if data:
                self.node_selected.emit(*data)

    def _activate_node(self, item: QTreeWidgetItem, _column: int) -> None:
        data = item.data(0, NODE_ROLE)
        if data:
            now = monotonic()
            if self._last_activation is not None:
                last_kind, last_id, last_time = self._last_activation
                if (last_kind, last_id) == data and now - last_time < 0.2:
                    return
            self._last_activation = (*data, now)
            self.node_activated.emit(*data)

    def _show_context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        data = item.data(0, NODE_ROLE)
        if not data:
            return
        with QSignalBlocker(self.tree):
            self.tree.setCurrentItem(item)
        self.context_node_selected.emit(*data)
        menu = self.build_context_menu(item)
        if menu.actions():
            menu.exec(self.tree.viewport().mapToGlobal(position))

    def build_context_menu(self, item: QTreeWidgetItem) -> QMenu:
        menu = QMenu(self.tree)
        data = item.data(0, NODE_ROLE)
        if not data:
            return menu
        kind, node_id = data

        def request(command: str, label: str, icon: str = ""):
            action = menu.addAction(self.icons.icon(icon or kind), label)
            action.setData(command)
            action.triggered.connect(lambda _checked=False, command=command: self.node_action_requested.emit(command, kind, node_id))
            return action

        if kind in {"program", "sources_root", "source_folder"}:
            request("new_code_file", "新建代码文件", "code_file")
            request("new_source_folder", "新建文件夹", "source_folder")
        if kind in {"program", "references_root", "reference_group"}:
            request("add_module_reference", "添加模块引用", "references_root")
        if kind == "code_file":
            if menu.actions():
                menu.addSeparator()
            request("open_code_file", "打开代码文件", "code_file")
            request("open_source", "打开源码视图", "code_file")
            request("new_subroutine", "新建子程序", "subroutine")
            menu.addSeparator()
            request("rename_code_file", "重命名…", "code_file")
            request("remove_code_file", "从项目移除", "code_file")
        if kind in {"assembly", "subroutine"}:
            if menu.actions():
                menu.addSeparator()
            request("open_code_page", "打开代码页", "subroutine" if kind == "subroutine" else "assembly")
            if kind == "assembly":
                request("new_subroutine", "新建子程序", "subroutine")
                request("add_global_variable", "添加全局变量", "global_variable")
            else:
                request("add_parameter", "添加参数", "parameter")
                request("add_variable", "添加局部变量", "variable")
                request("delete_subroutine", "删除子程序…", "subroutine")
        if kind == "subroutines":
            request("new_subroutine", "新建子程序", "subroutine")
        if kind in {"globals", "parameters", "variables"}:
            if kind == "globals":
                request("add_global_variable", "添加全局变量", "global_variable")
            else:
                request("add_parameter" if kind == "parameters" else "add_variable",
                        "添加参数" if kind == "parameters" else "添加局部变量",
                        "parameter" if kind == "parameters" else "variable")
        if kind in {"global_variable", "type_definition", "type_member", "parameter", "variable"}:
            if menu.actions():
                menu.addSeparator()
            request("open_symbol", "定位到声明", kind)
        if kind == "module_reference":
            request("configure_module_reference", "配置模块引用…", "references_root")
            reference = next((item for item in self._reference_items(node_id)), None)
            if reference is not None:
                label = "禁用模块引用" if reference.enabled else "启用模块引用"
                request("toggle_module_reference", label, "references_root")
            request("remove_module_reference", "移除模块引用…", "references_root")
        if kind in {"generated_root", "generated_cpp"}:
            request("generate_cpp", "生成 C++ 工程", "generated_root")
        if kind in {"build_root", "build_config"}:
            request("generate_cpp", "生成 C++ 工程", "generated_root")
            request("build_cpp", "编译（预演）" if self._configuration.dry_run else "编译", "build_root")
            request("configure_environment", "项目环境…", "settings")

        if item.childCount():
            if menu.actions():
                menu.addSeparator()
            expand_action = menu.addAction(self.icons.icon("locate"), "展开")
            expand_action.setEnabled(not item.isExpanded())
            expand_action.triggered.connect(lambda: item.setExpanded(True))
            collapse_action = menu.addAction(self.icons.icon("collapse"), "折叠")
            collapse_action.setEnabled(item.isExpanded())
            collapse_action.triggered.connect(lambda: item.setExpanded(False))
        if menu.actions():
            menu.addSeparator()
        properties_action = menu.addAction("属性")
        properties_action.triggered.connect(
            lambda: self.node_action_requested.emit("show_properties", kind, node_id)
        )
        menu.addSeparator()
        copy_action = menu.addAction("复制名称")
        copy_action.triggered.connect(lambda: QApplication.clipboard().setText(item.text(0)))
        return menu

    def _reference_items(self, node_id: str):
        program = getattr(self, "_program", None)
        if program is None:
            return ()
        return (item for item in program.module_references if item.id == node_id)

    def refresh(self, program: Program, configuration: BuildConfiguration | None = None) -> None:
        self._program = program
        self._configuration = configuration or BuildConfiguration.from_dict(program.metadata.get("build_configuration"))
        self.tree.setEnabled(True)
        self.search.setEnabled(True)
        self.toolbar.setEnabled(True)
        self.collapse_action.setEnabled(True)
        same_project = self._program_id == program.id
        expanded = self._expanded_state() if same_project else {}
        if not same_project:
            with QSignalBlocker(self.search):
                self.search.clear()
            self._unfiltered_expanded = None
        selected = self.tree.currentItem()
        selected_data = selected.data(0, NODE_ROLE) if same_project and selected else None
        scroll_position = self.tree.verticalScrollBar().value() if same_project else 0
        self._program_id = program.id
        with QSignalBlocker(self.tree):
            self._nodes.clear()
            self.tree.clear()
            root = self._item(build_modern_solution_tree(program, self._configuration))
            self.tree.addTopLevelItem(root)
            self._restore_expanded(expanded)
            if selected_data in self._nodes:
                self.tree.setCurrentItem(self._nodes[selected_data])
        self.filter_tree(self.search.text())
        self.tree.verticalScrollBar().setValue(scroll_position)

    def _item(self, node: SolutionNode) -> QTreeWidgetItem:
        item = QTreeWidgetItem([node.label])
        item.setData(0, NODE_ROLE, node.key)
        item.setData(0, SEARCH_ROLE, node.search_text)
        item.setData(0, DEFAULT_EXPANDED_ROLE, node.expanded)
        item.setToolTip(0, node.tooltip or node.label)
        item.setIcon(0, self.icons.icon(node.icon or node.kind, node.muted))
        if node.kind == "program":
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
        if node.muted:
            item.setForeground(0, QColor("#929298"))
        self._nodes[node.key] = item
        for child in node.children:
            item.addChild(self._item(child))
        return item

    def _expanded_state(self) -> dict[tuple[str, str], bool]:
        return {key: item.isExpanded() for key, item in self._nodes.items()}

    def _restore_expanded(self, state: dict[tuple[str, str], bool]) -> None:
        for key, item in self._nodes.items():
            item.setExpanded(state.get(key, bool(item.data(0, DEFAULT_EXPANDED_ROLE))))

    def select_node(self, kind: str, node_id: str, *, reveal: bool = False) -> None:
        item = self._nodes.get((kind, node_id))
        if item is None:
            return
        if reveal:
            self.search.clear()
            self.tabs.setCurrentIndex(0)
        with QSignalBlocker(self.tree):
            visible = not item.isHidden()
            ancestor = item.parent()
            while ancestor is not None:
                if reveal:
                    ancestor.setExpanded(True)
                visible = visible and ancestor.isExpanded() and not ancestor.isHidden()
                ancestor = ancestor.parent()
            self.tree.setCurrentItem(item)
            if visible:
                self.tree.scrollToItem(item)

    def collapse_all(self) -> None:
        self.search.clear()
        with QSignalBlocker(self.tree):
            self.tree.collapseAll()
            for index in range(self.tree.topLevelItemCount()):
                self.tree.topLevelItem(index).setExpanded(True)

    def filter_tree(self, text: str) -> None:
        if self._program is None:
            self.filter_hint.hide()
            return
        query = text.strip().replace("\\", "/").casefold()
        if query and self._unfiltered_expanded is None:
            self._unfiltered_expanded = self._expanded_state()
        if self._unfiltered_expanded is not None:
            self._restore_expanded(self._unfiltered_expanded)
            if not query:
                self._unfiltered_expanded = None

        def apply_filter(item: QTreeWidgetItem, parent_matches: bool = False) -> bool:
            matches = parent_matches or not query or query in item.data(0, SEARCH_ROLE)
            child_matches = [apply_filter(item.child(index), matches) for index in range(item.childCount())]
            visible = matches or any(child_matches)
            item.setHidden(not visible)
            if query and any(child_matches):
                item.setExpanded(True)
            return visible

        visible_roots = [apply_filter(self.tree.topLevelItem(index)) for index in range(self.tree.topLevelItemCount())]
        self.filter_hint.setVisible(bool(query) and not any(visible_roots))


class PropertyPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("PropertyPanel")
        self.setMinimumWidth(190)
        self.title = QLabel("未选择对象")
        self.title.setObjectName("PropertyTitle")
        self.title.setWordWrap(True)
        self.table = QTableWidget()
        configure_table(self.table, ["属性", "值"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.notice = QLabel()
        self.notice.setObjectName("PendingNotice")
        self.notice.setWordWrap(True)
        hint = QLabel("只读预览 · 声明请在代码区表格中编辑；保存项目后写入文件。")
        hint.setObjectName("PanelHint")
        hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.notice)
        layout.addWidget(hint)
        self.selection: tuple[str, str] | None = None

    def display(self, title: str, rows: list[tuple[str, object]]) -> None:
        self.title.setText(title)
        self.table.setRowCount(len(rows))
        for row_index, (label, value) in enumerate(rows):
            for column_index, text in enumerate((label, str(value))):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(row_index, column_index, item)

    def show_node(self, program: Program, kind: str, node_id: str) -> None:
        self.selection = (kind, node_id)
        self.set_pending(False)
        if kind == "fixed_file":
            category = node_id.rsplit(":", 1)[-1]
            labels = {
                "resources": ("资源.su", "项目固定资源文件入口"),
                "global_variables": ("全局变量.su", "项目固定全局变量文件入口"),
                "types": ("数据类型.su", "项目固定数据类型文件入口"),
            }
            title, description = labels.get(category, ("项目文件", "项目固定文件入口"))
            self.display(title, [("项目", program.name), ("用途", description),
                                 ("编辑", "双击树节点跳转到代码块")])
            return
        if kind == "program":
            self.display("项目", [("名称", program.name), ("代码文件", len(program.code_files)),
                                  ("程序集", len(program.assemblies)), ("子程序", len(list(program.all_subroutines()))),
                                  ("版本", program.schema_version)])
            return
        if kind in {"sources_root", "references_root", "generated_root", "generated_cpp", "build_root", "build_config",
                    "resources_root", "resource_files", "global_variables_root", "types_root", "modules_root"}:
            configuration = BuildConfiguration.from_dict(program.metadata.get("build_configuration"))
            labels = {
                "sources_root": ("源文件", [("数量", len(program.code_files)), ("格式", "纯文本 .su"), ("编辑方式", "表格 / 源码")]),
                "references_root": ("模块引用", [("数量", len(program.module_references)), ("用途", "C++ include / link / project")]),
                "generated_root": ("生成文件", [("目标目录", configuration.output_dir), ("生成器", "SuLang C++ Generator"), ("说明", "显示生成目标，不表示已生成")]),
                "build_root": ("构建配置", [("配置", configuration.name), ("平台", configuration.platform), ("生成器", configuration.cmake_generator), ("模式", "dry-run" if configuration.dry_run else "实际构建")]),
                "resources_root": ("资源", [("数量", 0), ("类型", "图标、图片和其他工程资源"), ("状态", "资源设计器尚未配置")]),
                "resource_files": ("资源文件", [("数量", 0), ("状态", "当前项目暂无资源文件")]),
                "global_variables_root": ("全局变量", [("数量", sum(len(assembly.global_variables) for assembly in program.assemblies)), ("作用域", "项目程序集声明")]),
                "types_root": ("数据类型", [("数量", sum(len(assembly.type_definitions) for assembly in program.assemblies)), ("作用域", "项目程序集声明")]),
                "modules_root": ("模块", [("数量", sum(item.kind in {"static_library", "dynamic_library", "package"} for item in program.module_references)), ("用途", "C++ 支持库和模块依赖")]),
            }
            title, rows = labels[{"generated_cpp": "generated_root", "build_config": "build_root"}.get(kind, kind)]
            self.display(title, rows)
            return
        if kind == "source_folder":
            folder = source_path(node_id)
            files = [item for item in program.code_files if source_path(item.relative_path).is_relative_to(folder)]
            self.display("源码目录", [("相对路径", folder.as_posix()), ("代码文件", len(files)), ("说明", "按工程清单归类，不扫描磁盘")])
            return
        if kind == "reference_group":
            label = REFERENCE_CATEGORIES.get(node_id, (f"其他引用 · {node_id}", ""))[0]
            references = [item for item in program.module_references if item.kind == node_id]
            self.display(label, [("类型", node_id), ("数量", len(references)), ("已启用", sum(item.enabled for item in references))])
            return
        if kind in {"globals", "types", "subroutines"}:
            assembly = next((item for item in program.assemblies if item.id == node_id), None)
            if assembly is not None:
                label, nodes = {
                    "globals": ("全局变量", assembly.global_variables),
                    "types": ("数据类型", assembly.type_definitions),
                    "subroutines": ("子程序", assembly.subroutines),
                }[kind]
                self.display(label, [("程序集", assembly.name), ("数量", len(nodes))])
                return
        if kind in {"parameters", "variables"}:
            found = program.find_subroutine(node_id)
            if found is not None:
                _, routine = found
                label, nodes = ("参数", routine.parameters) if kind == "parameters" else ("局部变量", routine.variables)
                self.display(label, [("子程序", routine.name), ("数量", len(nodes))])
                return
        if kind == "code_file":
            code_file = program.find_code_file(node_id)
            if code_file is not None:
                assemblies = [assembly.name for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
                self.display("代码文件", [("名称", code_file.name), ("相对路径", code_file.relative_path),
                                           ("程序集", ", ".join(assemblies)), ("程序集数量", len(assemblies)),
                                           ("源码内嵌 C++", len(code_file.cpp_embeds)), ("源码权威", ".su 纯文本")])
                return
        if kind == "module_reference":
            reference = next((item for item in program.module_references if item.id == node_id), None)
            if reference is not None:
                self.display("模块引用", [("名称", reference.name), ("类型", reference.kind), ("路径", reference.path),
                                           ("启用", "是" if reference.enabled else "否"),
                                           ("头文件目录", len(reference.include_dirs)), ("库目录", len(reference.library_dirs)),
                                           ("链接库", ", ".join(reference.libraries)), ("备注", reference.remark)])
                return
        for assembly in program.assemblies:
            if node_id == assembly.id:
                self.display("程序集", [("名称", assembly.name), ("子程序", len(assembly.subroutines)),
                                       ("全局变量", len(assembly.global_variables)),
                                       ("数据类型", len(assembly.type_definitions)), ("备注", assembly.remark)])
                return
            for variable in assembly.global_variables:
                if variable.id == node_id:
                    self._show_variable(variable, "全局变量", assembly.name)
                    return
            for definition in assembly.type_definitions:
                if definition.id == node_id:
                    self.display("数据类型", [("名称", definition.name), ("类别", definition.kind),
                                             ("成员", len(definition.members)), ("备注", definition.remark)])
                    return
                for member in definition.members:
                    if member.id == node_id:
                        self._show_variable(member, "类型成员", definition.name)
                        return
            for subroutine in assembly.subroutines:
                if subroutine.id == node_id:
                    self.display("子程序", [("名称", subroutine.name), ("返回类型", subroutine.return_type.name),
                                           ("公开", "是" if subroutine.is_public else "否"),
                                           ("参数", len(subroutine.parameters)), ("局部变量", len(subroutine.variables)),
                                           ("程序集", assembly.name), ("备注", subroutine.remark)])
                    return
                for parameter in subroutine.parameters:
                    if parameter.id == node_id:
                        self.display("参数", [("名称", parameter.name), ("类型", parameter.type.name),
                                            ("参考", "是" if parameter.is_by_ref else "否"),
                                            ("可空", "是" if parameter.is_nullable else "否"),
                                            ("数组", "是" if parameter.is_array else "否"),
                                            ("子程序", subroutine.name), ("备注", parameter.remark)])
                        return
                for variable in subroutine.variables:
                    if variable.id == node_id:
                        self._show_variable(variable, "局部变量", subroutine.name)
                        return
        self.selection = None
        self.display("未选择对象", [])
    def _show_variable(self, variable, kind: str, owner: str) -> None:
        self.display(kind, [("名称", variable.name), ("类型", variable.type.name),
                            ("静态", "是" if variable.is_static else "否"),
                            ("数组", "是" if variable.is_array else "否"),
                            ("所属", owner), ("备注", variable.remark)])

    def set_pending(self, pending: bool) -> None:
        self.notice.setText("当前代码有未同步编辑；此处显示文档属性。" if pending else "")
        self.notice.setVisible(pending)


class DiagnosticTextEdit(QPlainTextEdit):
    location_activated = Signal(str, int)

    def mouseDoubleClickEvent(self, event):
        cursor = self.cursorForPosition(event.position().toPoint())
        import re
        match = re.search(r"([^\s:]+\.(?:cpp|cc|cxx|h|hpp|su)):(\d+)", cursor.block().text())
        if match:
            self.location_activated.emit(match.group(1), int(match.group(2)))
        super().mouseDoubleClickEvent(event)


class OutputPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("OutputPanel")
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        for title in ("错误列表", "输出", "构建", "转换报告", "调用表", "监视表", "变量表", "编辑历史"):
            if title in {"调用表", "监视表", "变量表"}:
                page = QTableWidget()
                configure_table(page, ["名称", "值", "备注"])
            else:
                page = DiagnosticTextEdit()
                page.setReadOnly(True)
                page.setMaximumBlockCount(5000)
                page.setPlaceholderText("暂无记录")
            self.tabs.addTab(page, title)
        self.errors = self.tabs.widget(0)
        self.output = self.tabs.widget(1)
        self.build_log = self.tabs.widget(2)
        self.conversion_report = self.tabs.widget(3)
        self.call_stack = self.tabs.widget(4)
        self.watch = self.tabs.widget(5)
        self.variables = self.tabs.widget(6)
        self.edit_history = self.tabs.widget(7)
        self.breakpoints = BreakpointPanel()
        self.tabs.addTab(self.breakpoints, "断点")
        self.hints = self.tabs.widget(0)
        self.output.setPlainText("就绪。Ctrl+F7 生成 C++，Ctrl+Shift+B 构建，Ctrl+Alt+F7 检查项目。\nF5 配置调试；Ctrl+F5 运行已有程序。原生调试器尚未接入。")
        for table in (self.call_stack, self.watch, self.variables):
            table.setToolTip("调试适配器尚未接入，无运行时数据；不会用 AST 声明值模拟调试结果")
        self.clear_button = QToolButton()
        self.clear_button.setText("清空")
        self.clear_button.setToolTip("清空当前面板记录（不修改项目代码）")
        self.clear_button.clicked.connect(self.clear_current)
        self.tabs.setCornerWidget(self.clear_button, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(self._update_clear_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.setMinimumHeight(110)

    def show_tab(self, title: str) -> None:
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == title:
                self.tabs.setCurrentIndex(index)
                return

    def set_watch_rows(self, rows: list[tuple[str, str, str]]) -> None:
        self.watch.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.watch.setItem(row, column, QTableWidgetItem(value))

    def set_variable_rows(self, rows: list[tuple[str, str, str]]) -> None:
        self.variables.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.variables.setItem(row, column, QTableWidgetItem(value))

    def clear_current(self) -> None:
        page = self.tabs.currentWidget()
        if page is self.breakpoints:
            return
        if isinstance(page, QPlainTextEdit):
            page.clear()
        elif isinstance(page, QTableWidget):
            page.setRowCount(0)

    def _update_clear_button(self, _index: int) -> None:
        is_breakpoints = self.tabs.currentWidget() is self.breakpoints
        self.clear_button.setEnabled(not is_breakpoints)
        self.clear_button.setToolTip("请通过“调试 → 删除所有断点”清除断点" if is_breakpoints
                                    else "清空当前面板记录（不修改项目代码）")
