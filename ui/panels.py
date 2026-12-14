from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from html import escape
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.e_language_colors import e_language_property_grid_colors
from model.editor_settings import EditorSettings
from model.reference_kinds import (
    MODULE_CATEGORY,
    NATIVE_DEPENDENCY_CATEGORY,
    REFERENCE_CATEGORY,
    SUPPORT_LIBRARY_CATEGORY,
    category_label,
    reference_category,
)
from model.window_form import component_property_names
from modules.core_syntax import CORE_SYNTAX, CORE_SYNTAX_CATEGORIES
from storage.source_identity import visible_value
from ui import themes
from ui.breakpoint_panel import BreakpointPanel
from ui.call_property_editor import CallPropertyEditor, CallPropertyTarget
from ui.diagnostic_panel import DiagnosticListWidget, DiagnosticTextEdit
from ui.form_property_editor import FormPropertyEditor
from ui.icons import SolutionIcons
from ui.solution_tree import REFERENCE_CATEGORIES, SolutionNode, build_modern_solution_tree, source_path
from ui.tree_widgets import ConnectableTreeWidget

NODE_ROLE = Qt.ItemDataRole.UserRole
SEARCH_ROLE = int(NODE_ROLE) + 1
DEFAULT_EXPANDED_ROLE = int(NODE_ROLE) + 2
SUPPORT_LIBRARY_TOOLTIP_ROLE = int(NODE_ROLE) + 3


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
    pending = [
        item
        for index in reversed(range(tree.topLevelItemCount()))
        if (item := tree.topLevelItem(index)) is not None
    ]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(
            child
            for index in reversed(range(item.childCount()))
            if (child := item.child(index)) is not None
        )


class ProjectPanel(QWidget):
    node_selected = Signal(str, str)
    node_activated = Signal(str, str)
    context_node_selected = Signal(str, str)
    node_action_requested = Signal(str, str, str)
    locate_current_requested = Signal()
    # module_id、节点类型、节点标识；组件接口使用 (component_key, interface_key)。
    support_library_selected = Signal(str, str, object)
    support_library_enabled_changed = Signal(str, bool)
    core_syntax_selected = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("WorkspacePanel")
        self.icons = SolutionIcons()
        self._program: Program | None = None
        self._configuration = BuildConfiguration()
        self._program_id: str | None = None
        self._nodes: dict[tuple[str, str], QTreeWidgetItem] = {}
        self._selection_defer_depth = 0
        self._pending_selection: tuple[str, str, bool] | None = None
        self._last_activation: tuple[str, str, float] | None = None
        self._unfiltered_expanded: dict[tuple[str, str], bool] | None = None
        self._support_library_has_project = False
        self._support_library_project_states: dict[str, bool] = {}
        self.tabs = QTabWidget()
        self.tabs.setObjectName("WorkspaceTabs")
        self.tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.tabs.setDocumentMode(True)
        # 左侧停靠栏允许缩窄，三个入口仍应同时可见，不能被滚动按钮遮住。
        self.tabs.setUsesScrollButtons(False)
        self.tabs.tabBar().setExpanding(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tree = ConnectableTreeWidget()
        self.tree.setObjectName("ProjectTree")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(16)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.setAccessibleName("项目")
        self.tree.setToolTip("右键空白处可保存、构建或配置当前项目")
        self.tree.currentItemChanged.connect(self._select_node)
        self.tree.itemActivated.connect(self._activate_node)
        self.tree.itemDoubleClicked.connect(self._activate_node)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        self.search = QLineEdit()
        self.search.setObjectName("ProjectSearch")
        self.search.setPlaceholderText("搜索文件、符号或路径…")
        self.search.setAccessibleName("搜索项目")
        self.search.addAction(self.icons.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_tree)
        self.toolbar = QToolBar()
        self.toolbar.setObjectName("ProjectToolbar")
        self.toolbar.setMovable(False)
        self.toolbar.setIconSize(QSize(16, 16))
        self.locate_action = self.toolbar.addAction(self.icons.icon("locate"), "定位当前代码文件")
        self.locate_action.setToolTip("定位当前代码文件（清除筛选并展开所属目录）")
        self.locate_action.setEnabled(False)
        self.locate_action.triggered.connect(lambda: self.locate_current_requested.emit())
        self.collapse_action = self.toolbar.addAction(self.icons.icon("collapse"), "全部折叠")
        self.collapse_action.setToolTip("折叠所有分类（清除筛选）")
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
        self.project_tab_index = self.tabs.addTab(folder_page, "项目")
        self.library_tree = ConnectableTreeWidget()
        self.library_tree.setHeaderHidden(True)
        self.library_tree.setUniformRowHeights(True)
        self.library_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.library_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.library_tree.setMouseTracking(True)
        self.library_tree.itemChanged.connect(self._support_library_item_changed)
        self.library_tree.currentItemChanged.connect(self._select_library)
        self.library_tree.itemActivated.connect(lambda item, _column: self._select_library(item, None))
        self.syntax_tree = ConnectableTreeWidget()
        self.syntax_tree.setHeaderHidden(True)
        self.syntax_tree.setUniformRowHeights(True)
        self.syntax_tree.currentItemChanged.connect(self._select_syntax)
        self.syntax_tree.itemClicked.connect(lambda item, _column: self._select_syntax(item, None))
        self.syntax_tree.itemDoubleClicked.connect(lambda item, _column: self._select_syntax(item, None))
        self.syntax_tree.itemPressed.connect(lambda item, _column: self._select_syntax(item, None))
        library_page = QWidget()
        library_page.setObjectName("LibraryPanel")
        library_layout = QVBoxLayout(library_page)
        library_layout.setContentsMargins(6, 6, 6, 0)
        library_layout.addWidget(self.library_tree, 1)
        library_hint = QLabel("命令参考 · 支持库通过 .sulib 清单、头文件和 C/C++ 库接入")
        library_hint.setObjectName("PanelHint")
        library_hint.setWordWrap(True)
        library_layout.addWidget(library_hint)
        self.support_library_tab_index = self.tabs.addTab(library_page, "支持库")
        syntax_page = QWidget()
        syntax_layout = QVBoxLayout(syntax_page)
        syntax_layout.setContentsMargins(6, 6, 6, 0)
        syntax_layout.addWidget(self.syntax_tree, 1)
        syntax_hint = QLabel("系统固定语法与数据类型 · 中文名称用于 SuLang，英文名称对应 C++")
        syntax_hint.setObjectName("PanelHint")
        syntax_hint.setWordWrap(True)
        syntax_layout.addWidget(syntax_hint)
        self.core_syntax_tab_index = self.tabs.addTab(syntax_page, "系统语法")
        self._build_core_syntax()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.setMinimumWidth(190)
        self.clear_project()

    def clear_project(self) -> None:
        """Reset project-specific state while keeping command reference content."""
        self._program = None
        self._program_id = None
        self._configuration = BuildConfiguration()
        self._last_activation = None
        self._unfiltered_expanded = None
        self._support_library_has_project = False
        self._support_library_project_states = {}
        self._sync_support_library_items()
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

    def show_support_libraries(self) -> None:
        """显示支持库选择页，供启动页和视图入口直接调用。"""
        self.tabs.setCurrentIndex(self.support_library_tab_index)

    def show_project(self) -> None:
        """显示项目页，作为软件启动和项目工作的默认入口。"""
        self.tabs.setCurrentIndex(self.project_tab_index)

    def _build_core_syntax(self) -> None:
        category_icons = {
            "流程控制": "flow_control",
            "系统关键词": "syntax_command",
            "数据类型": "type_definition",
            "核心函数": "syntax_command",
        }
        categories: dict[str, QTreeWidgetItem] = {}
        category: QTreeWidgetItem | None
        for name in CORE_SYNTAX_CATEGORIES:
            category = QTreeWidgetItem([name])
            category.setIcon(0, self.icons.icon(category_icons[name]))
            self.syntax_tree.addTopLevelItem(category)
            categories[name] = category
        for syntax in CORE_SYNTAX:
            category = categories.get(syntax.category)
            if category is None:
                category = QTreeWidgetItem([syntax.category])
                category.setIcon(0, self.icons.icon("syntax_command"))
                self.syntax_tree.addTopLevelItem(category)
                categories[syntax.category] = category
            # 内部头、分支和尾节点不开放入口，由公开命令补全配套结构。
            if syntax.hidden:
                continue
            item = QTreeWidgetItem([syntax.name])
            icon_name = "type_definition" if syntax.category == "数据类型" else "syntax_command"
            item.setIcon(0, self.icons.icon(icon_name))
            english_label = (
                "C++ 类型" if syntax.category == "数据类型"
                else "C++ 转换" if syntax.category == "系统关键词"
                else "英文名称"
            )
            item.setToolTip(0, f"{english_label}：{syntax.english_name}\n{syntax.signature}")
            item.setData(0, NODE_ROLE, syntax.name)
            category.addChild(item)
        for category in categories.values():
            category.setExpanded(False)

    def _select_syntax(self, item: QTreeWidgetItem | None, _previous) -> None:
        item = item or self.syntax_tree.currentItem()
        if item is None:
            return
        name = item.data(0, NODE_ROLE)
        if name:
            self.core_syntax_selected.emit(str(name))

    def _parse_library_symbols(self, manifest):
        """解析支持库符号并在失败时返回可展示的诊断信息。

        参数：
            manifest: 待解析的支持库清单。
        返回：
            符号集合和可选的解析异常。
        """
        try:
            return manifest.parse_symbols(), None
        except (OSError, ValueError) as error:
            return None, error

    @staticmethod
    def _component_interface_label(
        interface_kind: str,
        interface_key: str,
        event_definitions: dict,
        component_definition=None,
    ) -> str:
        """返回组件接口的中文节点文字；稳定 key 仅保存在节点数据中。"""
        if interface_kind == "component_property" and component_definition is not None:
            interface = component_definition.property_interface(interface_key)
            display_name = getattr(interface, "display_name", "")
        elif interface_kind == "component_method" and component_definition is not None:
            interface = component_definition.method_interface(interface_key)
            display_name = getattr(interface, "display_name", "")
        else:
            definition = event_definitions.get(interface_key)
            display_name = getattr(definition, "display_name", "")
        return display_name or "未设置中文名称"

    def _append_component_nodes(
        self,
        library_item: QTreeWidgetItem,
        manifest,
        component_definitions: list,
        event_definitions: dict,
    ) -> None:
        """把一个支持库注册的组件及其公开接口加入树。"""
        definitions = sorted(
            (
                definition
                for definition in component_definitions
                if definition.module_id == manifest.id
                and str(definition.display_name).strip()
            ),
            key=lambda definition: (definition.display_name.casefold(), definition.key.casefold()),
        )
        if not definitions:
            return
        components_group = QTreeWidgetItem([f"组件 ({len(definitions)})"])
        components_group.setIcon(0, self.icons.icon("component"))
        components_group.setData(
            0,
            NODE_ROLE,
            ("support_library_group", manifest.id, "components"),
        )
        library_item.addChild(components_group)
        interface_groups = (
            ("属性", "component_property", "variable", "properties"),
            ("方法", "component_method", "library_function", "methods"),
            ("事件", "component_event", "syntax_command", "events"),
        )
        for definition in definitions:
            component_item = QTreeWidgetItem([definition.display_name])
            component_item.setIcon(0, self.icons.icon("component"))
            component_item.setToolTip(
                0,
                f"{definition.description or '未填写说明'}\n"
                f"默认尺寸：{definition.default_width} × {definition.default_height}",
            )
            component_item.setData(
                0,
                NODE_ROLE,
                ("support_library_component", manifest.id, definition.key),
            )
            components_group.addChild(component_item)
            for title, node_kind, icon_name, attribute_name in interface_groups:
                values = (
                    component_property_names(definition.key, definition)
                    if node_kind == "component_property"
                    else tuple(getattr(definition, attribute_name, ()))
                )
                values = tuple(
                    interface_key
                    for interface_key in values
                    if self._component_interface_label(
                        node_kind,
                        interface_key,
                        event_definitions,
                        definition,
                    ) != "未设置中文名称"
                )
                group = QTreeWidgetItem([f"{title} ({len(values)})"])
                group.setIcon(0, self.icons.icon(icon_name, muted=not values))
                group.setData(
                    0,
                    NODE_ROLE,
                    (
                        "support_library_component_group",
                        manifest.id,
                        definition.key,
                        node_kind,
                    ),
                )
                component_item.addChild(group)
                if not values:
                    empty_item = QTreeWidgetItem([f"未声明{title}"])
                    empty_item.setDisabled(True)
                    group.addChild(empty_item)
                    continue
                for interface_key in values:
                    child = QTreeWidgetItem([
                        self._component_interface_label(
                            node_kind,
                            interface_key,
                            event_definitions,
                            definition,
                        )
                    ])
                    child.setIcon(0, self.icons.icon(icon_name))
                    child.setData(
                        0,
                        NODE_ROLE,
                        (
                            "support_library_component_interface",
                            manifest.id,
                            node_kind,
                            definition.key,
                            interface_key,
                        ),
                    )
                    group.addChild(child)
        components_group.setExpanded(False)

    def set_support_libraries(
        self,
        manifests,
        component_definitions=(),
        component_event_definitions=None,
    ) -> None:
        """在支持库树中直接展示已发现的 .sulib 支持库列表。"""
        manifests = list(manifests)
        component_definitions = list(component_definitions)
        component_event_definitions = dict(component_event_definitions or {})
        self.tabs.setTabToolTip(
            self.support_library_tab_index,
            f"已发现 {len(manifests)} 个支持库，点击查看组件、函数、类型和常量",
        )
        for index in range(self.library_tree.topLevelItemCount() - 1, -1, -1):
            item = self.library_tree.topLevelItem(index)
            if item is None:
                continue
            data = item.data(0, NODE_ROLE)
            if isinstance(data, tuple) and data[0] == "support_library":
                self.library_tree.takeTopLevelItem(index)
        if not manifests:
            return
        for manifest in sorted(manifests, key=lambda item: item.id.casefold()):
            item = QTreeWidgetItem([manifest.name])
            item.setIcon(0, self.icons.icon("support_library"))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setToolTip(
                0,
                f"作者：{manifest.author or '未填写'}\n"
                f"说明：{manifest.documentation or '未填写'}",
            )
            item.setData(0, SUPPORT_LIBRARY_TOOLTIP_ROLE, item.toolTip(0))
            item.setData(0, NODE_ROLE, ("support_library", manifest.id))
            item.setData(0, DEFAULT_EXPANDED_ROLE, False)
            self.library_tree.addTopLevelItem(item)
            self._append_component_nodes(
                item,
                manifest,
                component_definitions,
                component_event_definitions,
            )
            symbols, parse_error = self._parse_library_symbols(manifest)
            if parse_error:
                error_item = QTreeWidgetItem([f"符号解析失败：{parse_error}"])
                error_item.setData(0, NODE_ROLE, ("support_library_error", manifest.id))
                item.addChild(error_item)
                item.setExpanded(False)
                continue
            # 节点数据中的 symbol_kind 用于详情页路由，icon_name 只负责视觉显示。
            # 支持库函数在树中沿用项目树的子程序图标，但详情页仍需保留
            # library_function 类型，避免把普通函数误路由到项目代码页。
            groups = (
                ("函数", "library_function", "subroutine", tuple(
                    value for value in getattr(symbols, "functions", ())
                    if str(value.display_name).strip()
                ), lambda value: value.display_name),
                ("数据类型", "type_definition", None, tuple(
                    value for value in getattr(symbols, "types", ())
                    if str(value.display_name).strip()
                ), lambda value: value.display_name),
                ("常量", "library_constant", "library_constant", tuple(
                    value for value in getattr(symbols, "constants", ())
                    if str(value.display_name).strip()
                ), lambda value: value.display_name),
            )

            def symbol_icon_name(symbol_kind: str, icon_name: str | None, value) -> str:
                """返回支持库符号在树中的图标名。"""
                if symbol_kind == "type_definition":
                    return "class" if str(getattr(value, "kind", "")).casefold() == "class" else "type_definition"
                return icon_name or symbol_kind

            def append_symbol(
                parent,
                symbol_kind: str,
                icon_name: str | None,
                value,
                label,
                *,
                module_id=manifest.id,
            ) -> None:
                """直接向分类节点追加符号，图标用于区分函数、类型和常量。"""
                category = getattr(value, "category", "")
                description = getattr(value, "description", "") or label(value)
                child = QTreeWidgetItem([label(value)])
                child.setIcon(0, self.icons.icon(symbol_icon_name(symbol_kind, icon_name, value)))
                child.setToolTip(
                    0,
                    f"分类：{category}\n{description}" if category else description,
                )
                child.setData(
                    0,
                    NODE_ROLE,
                    (
                        "support_library_symbol",
                        module_id,
                        symbol_kind,
                        getattr(value, "name", ""),
                    ),
                )
                parent.addChild(child)

            # 离线符号索引可能只在符号上保存分类；合并两处分类信息，避免公开符号遗漏。
            categories = tuple(dict.fromkeys(
                str(category).strip()
                for category in (
                    *getattr(symbols, "categories", ()),
                    *(
                        getattr(value, "category", "")
                        for _title, _symbol_kind, _icon_name, values, _label in groups
                        for value in values
                    ),
                )
                if str(category).strip()
            ))
            if categories:
                for category in categories:
                    category_values = [
                        (symbol_kind, icon_name, value, label)
                        for _title, symbol_kind, icon_name, values, label in groups
                        for value in values
                        if getattr(value, "category", "") == category
                    ]
                    if not category_values:
                        continue
                    category_item = QTreeWidgetItem([
                        f"{category} ({len(category_values)})"
                    ])
                    category_item.setIcon(0, self.icons.icon("references_root"))
                    category_item.setToolTip(0, f"来源分类：{category}")
                    category_item.setData(
                        0,
                        NODE_ROLE,
                        ("support_library_group", manifest.id, category),
                    )
                    item.addChild(category_item)
                    for symbol_kind, icon_name, value, label in category_values:
                        append_symbol(category_item, symbol_kind, icon_name, value, label)
                    category_item.setExpanded(False)

                # 没有分类信息的兼容符号仍直接显示，避免旧支持库接口丢失。
                for _title, symbol_kind, icon_name, values, label in groups:
                    for value in values:
                        if not getattr(value, "category", ""):
                            append_symbol(item, symbol_kind, icon_name, value, label)
            else:
                for _title, symbol_kind, icon_name, values, label in groups:
                    for value in values:
                        append_symbol(item, symbol_kind, icon_name, value, label)
            item.setExpanded(False)
            self._set_support_library_check_state(item, manifest.id)

    def set_support_library_project_state(
        self,
        has_open_project: bool,
        module_states: dict[str, bool] | set[str],
    ) -> None:
        """更新支持库树的当前项目勾选状态，不保存树形展开状态。"""
        self._support_library_has_project = has_open_project
        self._support_library_project_states = (
            {str(module_id): True for module_id in module_states}
            if isinstance(module_states, set)
            else {str(module_id): bool(enabled) for module_id, enabled in module_states.items()}
        )
        self._sync_support_library_items()

    def _sync_support_library_items(self) -> None:
        for index in range(self.library_tree.topLevelItemCount()):
            item = self.library_tree.topLevelItem(index)
            if item is None:
                continue
            data = item.data(0, NODE_ROLE)
            if isinstance(data, tuple) and data[0] == "support_library":
                self._set_support_library_check_state(item, str(data[1]))

    def _set_support_library_check_state(self, item: QTreeWidgetItem, module_id: str) -> None:
        """按当前项目引用同步支持库勾选状态；未打开项目时仅供浏览。"""
        states = getattr(self, "_support_library_project_states", {})
        enabled = bool(states.get(module_id, False))
        has_project = bool(getattr(self, "_support_library_has_project", False))
        with QSignalBlocker(self.library_tree):
            item.setCheckState(0, Qt.CheckState.Checked if enabled else Qt.CheckState.Unchecked)
            base_tooltip = item.data(0, SUPPORT_LIBRARY_TOOLTIP_ROLE) or item.toolTip(0)
            item.setToolTip(
                0,
                f"{base_tooltip}\n"
                + ("勾选以启用当前项目支持库" if has_project else "打开项目后可勾选启用支持库"),
            )

    def _support_library_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        """把支持库树勾选变化交给主窗口，写入当前项目的 ModuleReference.enabled。"""
        if column != 0:
            return
        data = item.data(0, NODE_ROLE)
        if not isinstance(data, tuple) or not data or data[0] != "support_library":
            return
        module_id = str(data[1])
        enabled = item.checkState(0) == Qt.CheckState.Checked
        if not self._support_library_has_project:
            self._set_support_library_check_state(item, module_id)
            return
        self.support_library_enabled_changed.emit(module_id, enabled)

    def _select_library(self, item: QTreeWidgetItem | None, _previous) -> None:
        if item is None:
            return
        data = item.data(0, NODE_ROLE)
        if isinstance(data, tuple) and data[0] == "support_library":
            self.support_library_selected.emit(str(data[1]), "library", "")
        elif isinstance(data, tuple) and data[0] == "support_library_group":
            # 分组节点保留分组名，组件分组仍可打开完整支持库详情。
            self.support_library_selected.emit(str(data[1]), "group", str(data[2]))
        elif isinstance(data, tuple) and data[0] == "support_library_symbol":
            self.support_library_selected.emit(str(data[1]), str(data[2]), str(data[3]))
        elif (
            isinstance(data, tuple)
            and data[0] in {
                "support_library_component",
                "support_library_component_group",
            }
        ):
            self.support_library_selected.emit(str(data[1]), "component", str(data[2]))
        elif isinstance(data, tuple) and data[0] == "support_library_component_interface":
            self.support_library_selected.emit(
                str(data[1]),
                str(data[2]),
                (str(data[3]), str(data[4])),
            )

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
        data = self._context_node_key(item)
        if not data:
            return
        with QSignalBlocker(self.tree):
            self.tree.setCurrentItem(item)
        self.context_node_selected.emit(*data)
        menu = self.build_context_menu(item)
        if menu.actions():
            menu.exec(self.tree.viewport().mapToGlobal(position))

    def _context_node_key(self, item: QTreeWidgetItem | None) -> tuple[str, str] | None:
        """空白区域对应当前项目，未打开项目时不提供项目操作。"""
        if item is not None:
            return item.data(0, NODE_ROLE)
        return ("program", self._program.id) if self._program is not None else None

    def build_context_menu(self, item: QTreeWidgetItem | None = None) -> QMenu:
        """按项目节点类型构建菜单；省略节点时提供空白区域的项目操作。"""
        menu = QMenu(self.tree)
        data = self._context_node_key(item)
        if not data:
            return menu
        kind, node_id = data

        def request(
            command: str,
            label: str,
            icon: str = "",
            *,
            enabled: bool = True,
        ):
            action = menu.addAction(self.icons.icon(icon or kind), label)
            action.setData(command)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _checked=False, command=command: self.node_action_requested.emit(command, kind, node_id))
            return action

        def separator() -> None:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()

        program = self._program
        target_kind = str(program.metadata.get("target_kind", "executable")) if program else "executable"
        is_dui = bool(program and program.metadata.get("ui_framework") == "dui")

        if kind == "program":
            request("new_code_file", "新建代码文件", "code_file")
            request("new_class", "新建类", "type")
            request("new_subroutine", "新建子程序", "subroutine")
            if is_dui:
                request("new_form", "新建窗口", "form")
            request("add_module_reference", "添加模块引用", "references_root")
            separator()
            request("save_project", "保存项目\tCtrl+S", "save")
            request("check_project", "检查项目\tCtrl+Alt+F7", "check")
            request("build_cpp", "编译\tCtrl+Shift+B", "check")
            request("rebuild_cpp", "重新构建", "restart")
            request("clean_cpp", "清理构建", "clean")
            if target_kind == "executable":
                separator()
                request("run_project", "启动调试\tF5", "run")
                request("start_without_debug", "开始执行（不调试）\tCtrl+F5", "run")
            separator()
            request("configure_environment", "项目环境…\tAlt+Enter", "settings")
            request("refresh_project", "刷新项目", "restart")

        if kind in {"sources_root", "source_folder", "assemblies_root"}:
            request("new_code_file", "新建代码文件", "code_file")
            request("new_class", "新建类", "type")
            if kind in {"sources_root", "source_folder"}:
                request("new_source_folder", "新建文件夹", "source_folder")
            if kind == "source_folder":
                separator()
                request("rename_source_folder", "重命名文件夹…", "source_folder")
                request(
                    "remove_source_folder",
                    "移除空文件夹",
                    "clear",
                    enabled=item is not None and item.childCount() == 0,
                )

        if kind == "classes_root":
            request("new_class", "新建类模块", "type")

        if kind in {
            "references_root", "reference_group", "modules_root", "module_group",
            "support_libraries_root", "support_library_group",
            "native_dependencies_root", "native_dependency_group",
        }:
            if kind in {"references_root", "reference_group"}:
                request("add_module_reference", "添加项目参考", "references_root")
            elif kind in {"modules_root", "module_group"}:
                request("import_sulang_module", "导入速语言模块（.sulib）…", "library")
                request("import_e_module", "从易模块解包并引用…", "library")
            elif kind in {"support_libraries_root", "support_library_group"}:
                request("import_support_library", "导入 C++ 支持库（.sulib）…", "library")
            else:
                request("add_module_reference", "添加C++依赖", "references_root")

        if kind == "windows_root" and is_dui:
            request("new_form", "新建窗口", "form")

        if kind == "global_variables_root":
            request("open_declaration_file", "打开全局变量表", "global_variable")
            request("add_global_variable", "新建全局变量", "global_variable")

        if kind == "types_root":
            request("open_declaration_file", "打开自定义数据类型表", "type_definition")
            request("add_type_definition", "新建数据类型", "type_definition")

        if kind == "resources_root":
            request("open_resource_editor", "打开资源编辑器", "resource")
            request("add_resource", "添加资源…", "resource")

        if kind == "code_file":
            code_file = program.find_code_file(node_id) if program is not None else None
            if code_file is not None and code_file.file_kind == "resources":
                request("open_resource_editor", "打开资源表格", "resource")
            elif code_file is not None and code_file.file_kind in {"globals", "types"}:
                request("open_code_file", "打开声明表格", "code_file")
            else:
                request("open_code_file", "打开代码文件", "code_file")
                request("open_source", "打开源码视图", "code_file")
                request("new_subroutine", "新建子程序", "subroutine")
                separator()
                request("rename_code_file", "重命名…", "code_file")
                request("move_code_file", "移动到文件夹…", "source_folder")
                request("remove_code_file", "从项目移除", "code_file")

        if kind == "form":
            request("open_form_designer", "打开窗体设计器", "form")
            separator()
            request("rename_node", "重命名窗口…", "form")
            request(
                "delete_node",
                "删除窗口…",
                "clear",
                enabled=bool(program and len(program.forms) > 1),
            )
        elif kind == "form_component":
            request("open_form_designer", "打开窗体设计器", "form")

        if kind == "resource":
            request("open_resource_editor", "在资源编辑器中打开", "resource")
            separator()
            request("rename_node", "重命名资源…", "resource")
            request("delete_node", "移除资源…", "clear")
        elif kind == "resource_editor":
            request("open_resource_editor", "打开资源编辑器", "resource")
            request("add_resource", "添加资源…", "resource")

        if kind in {"module_assembly", "module_subroutine"}:
            request("open_module_structure", "查看函数和参数", "subroutine")
        if kind == "module_constant":
            request("open_module_constant", "查看常量信息", "library_constant")

        if kind in {"assembly", "subroutine"}:
            request("open_code_page", "打开代码页", "subroutine" if kind == "subroutine" else "assembly")
            if kind == "assembly":
                assembly = next((item for item in (program.assemblies if program else ()) if item.id == node_id), None)
                module_label = "类模块" if assembly is not None and assembly.is_class else "程序集"
                request("new_subroutine", "新建方法" if module_label == "类模块" else "新建子程序", "subroutine")
                if assembly is not None:
                    request(
                        "add_assembly_variable",
                        "添加类成员" if assembly.is_class else "添加程序集变量",
                        "variable",
                    )
                separator()
                request("rename_node", f"重命名{module_label}…", "assembly")
                request("delete_node", f"删除{module_label}…", "clear")
            else:
                request("new_subroutine", "在此后新建子程序", "subroutine")
                request("add_parameter", "添加参数", "parameter")
                request("add_variable", "添加局部变量", "variable")
                separator()
                request("rename_node", "重命名子程序…", "subroutine")
                request("delete_subroutine", "删除子程序…", "subroutine")

        if kind == "subroutines":
            request("new_subroutine", "新建子程序", "subroutine")

        if kind in {"globals", "assembly_variables", "class_members", "parameters", "variables"}:
            if kind == "globals":
                request("add_global_variable", "添加全局变量", "global_variable")
            elif kind in {"assembly_variables", "class_members"}:
                request(
                    "add_assembly_variable",
                    "新建类成员" if kind == "class_members" else "新建程序集变量",
                    "variable",
                )
            else:
                request("add_parameter" if kind == "parameters" else "add_variable",
                        "添加参数" if kind == "parameters" else "添加局部变量",
                        "parameter" if kind == "parameters" else "variable")

        if kind in {"global_variable", "assembly_variable", "class_member",
                    "type_definition", "type_member", "parameter", "variable"}:
            request("open_symbol", "定位到声明", kind)
            if kind == "type_definition":
                request("add_type_member", "新建成员", "type_member")
            separator()
            request("rename_node", "重命名…", kind)
            request("delete_node", "删除…", "clear")

        if kind == "module_reference":
            reference = next((item for item in self._reference_items(node_id)), None)
            label = category_label(reference_category(reference.kind, reference.module_id)) if reference is not None else "项目依赖"
            request("configure_module_reference", f"配置{label}…", "references_root")
            if reference is not None and reference.module_id:
                request("edit_sulang_module", "编辑模块清单…", "settings")
                request("open_sulang_module_directory", "打开模块目录", "library")
            if reference is not None:
                toggle_label = "禁用" if reference.enabled else "启用"
                request("toggle_module_reference", f"{toggle_label}{label}", "references_root")
            request("remove_module_reference", f"移除{label}…", "references_root")

        if item is not None and item.childCount():
            separator()
            expand_action = QAction(self.icons.icon("locate"), "展开", menu)
            menu.addAction(expand_action)
            expand_action.setEnabled(not item.isExpanded())
            expand_action.triggered.connect(lambda: item.setExpanded(True))
            collapse_action = QAction(self.icons.icon("collapse"), "折叠", menu)
            menu.addAction(collapse_action)
            collapse_action.setEnabled(item.isExpanded())
            collapse_action.triggered.connect(lambda: item.setExpanded(False))

        if menu.actions():
            separator()
        properties_action = QAction("属性", menu)
        properties_action.setData("show_properties")
        menu.addAction(properties_action)
        properties_action.triggered.connect(
            lambda: self.node_action_requested.emit("show_properties", kind, node_id)
        )
        separator()
        copy_action = QAction("复制名称", menu)
        copy_action.setData("copy_name")
        menu.addAction(copy_action)
        name = item.text(0) if item is not None else program.name if program else ""
        copy_action.triggered.connect(lambda: QApplication.clipboard().setText(name))

        path = self._node_path(kind, node_id)
        if path:
            copy_path_action = QAction("复制相对路径", menu)
            copy_path_action.setData("copy_path")
            menu.addAction(copy_path_action)
            copy_path_action.triggered.connect(
                lambda _checked=False, value=path: QApplication.clipboard().setText(value)
            )
        return menu

    def _node_path(self, kind: str, node_id: str) -> str:
        """返回适合从右键菜单复制的项目相对路径。"""
        program = self._program
        if kind == "source_folder":
            return node_id
        if program is None:
            return ""
        if kind == "code_file":
            code_file = program.find_code_file(node_id)
            return code_file.relative_path if code_file is not None else ""
        if kind == "resource":
            resource = program.find_resource(node_id)
            return resource.path if resource is not None else ""
        if kind == "module_reference":
            reference = next(self._reference_items(node_id), None)
            return reference.path if reference is not None else ""
        return ""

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
            # 投影根只承载项目元数据；单项目界面直接展示各分类。
            root = build_modern_solution_tree(program, self._configuration)
            for category in root.children:
                self.tree.addTopLevelItem(self._item(category))
            # 易语言风格树不直接展示文件路径；代码文件键作为程序集节点的
            # 定位别名，让诊断跳转、代码页同步等按 code_file 定位的逻辑
            # 与用户看到的程序集节点保持一致。
            for code_file in program.code_files:
                if code_file.file_kind != "code":
                    continue
                target = next((
                    self._nodes[("assembly", assembly_id)]
                    for assembly_id in code_file.assembly_ids
                    if ("assembly", assembly_id) in self._nodes
                ), None)
                if target is not None:
                    self._nodes[("code_file", code_file.id)] = target
            self._restore_expanded({})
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
        if node.muted:
            item.setForeground(0, QColor(themes.current_semantic().muted))
        self._nodes[node.key] = item
        for child in node.children:
            item.addChild(self._item(child))
        return item

    def _expanded_state(self) -> dict[tuple[str, str], bool]:
        return {key: item.isExpanded() for key, item in self._nodes.items()}

    def _restore_expanded(self, state: dict[tuple[str, str], bool]) -> None:
        for key, item in self._nodes.items():
            item.setExpanded(state.get(key, bool(item.data(0, DEFAULT_EXPANDED_ROLE))))

    @contextmanager
    def defer_selection(self) -> Iterator[None]:
        """复合导航只应用最终节点，避免打开文件与定位函数分别滚动项目树。"""
        self._selection_defer_depth += 1
        try:
            yield
        finally:
            self._selection_defer_depth -= 1
            if self._selection_defer_depth == 0 and self._pending_selection is not None:
                kind, node_id, reveal = self._pending_selection
                self._pending_selection = None
                self.select_node(kind, node_id, reveal=reveal)

    def select_node(self, kind: str, node_id: str, *, reveal: bool = False) -> None:
        if self._selection_defer_depth:
            self._pending_selection = (kind, node_id, reveal)
            return
        item = self._nodes.get((kind, node_id))
        if item is None:
            return
        if reveal:
            self.search.clear()
            self.show_project()
        with QSignalBlocker(self.tree):
            visible = not item.isHidden()
            ancestor = item.parent()
            while ancestor is not None:
                if reveal:
                    ancestor.setExpanded(True)
                visible = visible and ancestor.isExpanded() and not ancestor.isHidden()
                ancestor = ancestor.parent()
            # Qt 的隐式滚动会展开折叠父节点；可见性与滚动由这里统一决定。
            auto_scroll = self.tree.hasAutoScroll()
            self.tree.setAutoScroll(False)
            try:
                self.tree.setCurrentItem(item)
            finally:
                self.tree.setAutoScroll(auto_scroll)
            if visible:
                self.tree.scrollToItem(item)

    def collapse_all(self) -> None:
        self.search.clear()
        with QSignalBlocker(self.tree):
            self.tree.collapseAll()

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
            child_matches = [
                apply_filter(child, matches)
                for index in range(item.childCount())
                if (child := item.child(index)) is not None
            ]
            visible = matches or any(child_matches)
            item.setHidden(not visible)
            if query and any(child_matches):
                item.setExpanded(True)
            return visible

        visible_roots = [
            apply_filter(item)
            for index in range(self.tree.topLevelItemCount())
            if (item := self.tree.topLevelItem(index)) is not None
        ]
        self.filter_hint.setVisible(bool(query) and not any(visible_roots))


class PropertyPanel(QWidget):
    form_property_changed = Signal(str, str, str, object)
    form_event_handler_requested = Signal(str, str)
    form_image_pick_requested = Signal()
    form_target_selected = Signal(str, str)
    call_argument_changed = Signal(object, int, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("PropertyPanel")
        self.setMinimumWidth(180)
        self.title = QLabel("未选择对象")
        self.title.setObjectName("PropertyTitle")
        self.title.setWordWrap(True)
        self._editor_settings = e_language_property_grid_colors(EditorSettings.defaults())
        self.table = QTableWidget()
        self.table.setObjectName("ClassicPropertyGrid")
        configure_table(self.table, ["属性", "值"])
        self.table.currentCellChanged.connect(self._refresh_table_items)
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 88)
        self.table.verticalHeader().setDefaultSectionSize(23)
        self.table.setAlternatingRowColors(False)
        self.form_editor = FormPropertyEditor()
        self.form_editor.target_selected.connect(self.form_target_selected.emit)
        self.form_editor.property_changed.connect(self.form_property_changed.emit)
        self.form_editor.event_handler_requested.connect(self.form_event_handler_requested.emit)
        self.form_editor.image_pick_requested.connect(self.form_image_pick_requested.emit)
        self.call_editor = CallPropertyEditor()
        self.call_editor.argument_changed.connect(self.call_argument_changed.emit)
        self.content = QStackedWidget()
        self.content.addWidget(self.table)
        self.content.addWidget(self.form_editor)
        self.content.addWidget(self.call_editor)
        self.notice = QLabel()
        self.notice.setObjectName("PendingNotice")
        self.notice.setWordWrap(True)
        self.hint = QLabel("只读预览 · 声明请在代码区表格中编辑；保存项目后写入文件。")
        self.hint.setObjectName("PanelHint")
        self.hint.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addWidget(self.content, 1)
        layout.addWidget(self.notice)
        layout.addWidget(self.hint)
        self.selection: tuple[str, str] | None = None
        self.apply_editor_settings(EditorSettings.defaults())

    def apply_editor_settings(self, settings: EditorSettings) -> None:
        """普通属性和窗体属性都使用易语言属性表专用配色。"""
        self._editor_settings = e_language_property_grid_colors(settings)
        style = self._editor_settings
        self.form_editor.apply_editor_settings(settings)
        self.table.setStyleSheet(
            f"QTableWidget#ClassicPropertyGrid {{ background: {style.table_background}; "
            f"color: {style.table_foreground}; border: 1px solid {style.table_grid}; "
            f"gridline-color: {style.table_grid}; selection-background-color: {style.table_selection_background}; "
            f"selection-color: {style.table_selection_foreground}; }}"
            "QTableWidget#ClassicPropertyGrid::item { padding: 2px 4px; border: 0; }"
        )
        self.title.setStyleSheet(f"color: {style.table_header_foreground};")
        self.hint.setStyleSheet(f"color: {style.table_foreground};")
        self._refresh_table_items()

    def _refresh_table_items(self, *_args: object) -> None:
        style = self._editor_settings
        current_row = self.table.currentRow()
        for row in range(self.table.rowCount()):
            for column in range(self.table.columnCount()):
                item = self.table.item(row, column)
                if item is None:
                    continue
                current_title = column == 0 and row == current_row
                background = style.table_header_background if column == 0 else style.table_background
                foreground = style.table_header_foreground if column == 0 else style.table_foreground
                if current_title:
                    background = style.table_selection_background
                    foreground = style.table_selection_foreground
                if not item.flags() & Qt.ItemFlag.ItemIsEnabled:
                    foreground = (
                        style.selection_disabled_foreground if current_title else style.disabled_foreground
                    )
                item.setBackground(QColor(background))
                item.setForeground(QColor(foreground))

    def display(self, title: str, rows: list[tuple[str, object]]) -> None:
        self.title.setText(title)
        self.title.setVisible(True)
        self.content.setCurrentWidget(self.table)
        self.hint.setVisible(False)
        self.table.setRowCount(len(rows))
        for row_index, (label, value) in enumerate(rows):
            for column_index, text in enumerate((label, str(value))):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setBackground(QColor(
                    self._editor_settings.table_header_background
                    if column_index == 0 else self._editor_settings.table_background
                ))
                item.setForeground(QColor(
                    self._editor_settings.table_header_foreground
                    if column_index == 0 else self._editor_settings.table_foreground
                ))
                self.table.setItem(row_index, column_index, item)
        self._refresh_table_items()

    def show_node(self, program: Program, kind: str, node_id: str) -> None:
        self.selection = (kind, node_id)
        self.set_pending(False)
        if kind == "fixed_file":
            category = node_id.rsplit(":", 1)[-1]
            labels: dict[str, tuple[str, str]] = {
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
                                  ("窗体", len(program.forms)),
                                  ("版本", program.schema_version)])
            return
        if kind in {"sources_root", "references_root", "windows_root", "resources_root", "resource_editor",
                    "global_variables_root", "types_root", "modules_root", "support_libraries_root",
                    "assemblies_root", "classes_root", "dll_commands_root", "constants_root",
                    "native_dependencies_root"}:
            def dependency_count(category: str) -> int:
                return sum(reference_category(item.kind, item.module_id) == category for item in program.module_references)

            module_mapping = program.metadata.get("module_assembly_ids")
            module_assemblies = {
                item
                for values in (module_mapping.values() if isinstance(module_mapping, dict) else ())
                if isinstance(values, list)
                for item in values
                if isinstance(item, str)
            }
            module_constant_mapping = program.metadata.get("module_constant_ids")
            module_constants = {
                item
                for values in (
                    module_constant_mapping.values()
                    if isinstance(module_constant_mapping, dict) else ()
                )
                if isinstance(values, (list, tuple, set))
                for item in values
                if isinstance(item, str)
            }
            project_assemblies = [
                assembly for assembly in program.assemblies
                if assembly.id not in module_assemblies
            ]

            root_details: dict[str, tuple[str, list[tuple[str, object]]]] = {
                "sources_root": ("代码", [("数量", sum(item.file_kind == "code" for item in program.code_files)), ("格式", "纯文本 .su"), ("编辑方式", "表格 / 源码")]),
                "assemblies_root": ("程序集", [("数量", sum(not item.is_class and item.id not in module_assemblies for item in program.assemblies)), ("编辑方式", "展开程序集查看子程序")]),
                "classes_root": ("类模块", [("数量", sum(item.is_class and item.id not in module_assemblies for item in program.assemblies)), ("编辑方式", "展开类模块查看方法")]),
                "dll_commands_root": ("DLL命令", [("数量", 0), ("说明", "当前版本暂未提供 DLL 命令声明编辑")]),
                "constants_root": ("常量表", [("数量", sum(item.id not in module_constants for item in program.constants)), ("作用域", "工程级常量"), ("引用", "#常量名")]),
                "references_root": ("参考", [("数量", dependency_count(REFERENCE_CATEGORY)), ("用途", "外部 CMake 项目参考")]),
                "windows_root": ("窗口", [("数量", len(program.forms)), ("编辑方式", "窗口设计器")]),
                "resources_root": ("资源表", [("数量", len(program.resources)), ("类型", "图标 / 位图 / 光标 / 原始文件")]),
                "resource_editor": ("资源编辑器", [("数量", len(program.resources)), ("用途", "管理项目资源文件和资源 ID")]),
                "global_variables_root": ("全局变量", [("数量", sum(len(assembly.global_variables) for assembly in project_assemblies)), ("作用域", "工程级声明文件")]),
                "types_root": ("自定义数据类型", [("数量", sum(len(assembly.type_definitions) for assembly in project_assemblies)), ("作用域", "工程级声明文件")]),
                "modules_root": ("模块引用表", [("数量", dependency_count(MODULE_CATEGORY)), ("用途", "速语言模块和语法候选")]),
                "support_libraries_root": ("支持库引用", [("数量", dependency_count(SUPPORT_LIBRARY_CATEGORY)), ("用途", "C++ 封装的静态/动态支持库")]),
                "native_dependencies_root": ("C++依赖", [("数量", dependency_count(NATIVE_DEPENDENCY_CATEGORY)), ("用途", "包含目录 / 源码目录 / 静态库 / 动态库 / CMake 包")]),
            }
            title, rows = root_details[kind]
            self.display(title, rows)
            return
        if kind == "source_folder":
            folder = source_path(node_id)
            files = [item for item in program.code_files if source_path(item.relative_path).is_relative_to(folder)]
            self.display("源码目录", [("相对路径", folder.as_posix()), ("代码文件", len(files)), ("说明", "按工程清单归类，不扫描磁盘")])
            return
        if kind in {"reference_group", "module_group", "support_library_group", "native_dependency_group"}:
            label = REFERENCE_CATEGORIES.get(node_id, (f"其他引用 · {node_id}", ""))[0]
            references = [item for item in program.module_references if item.kind == node_id]
            self.display(label, [("类型", node_id), ("数量", len(references)), ("已启用", sum(item.enabled for item in references))])
            return
        if kind in {"globals", "types", "subroutines"}:
            assembly = next((item for item in program.assemblies if item.id == node_id), None)
            if assembly is not None:
                label = {"globals": "全局变量", "types": "数据类型", "subroutines": "子程序"}[kind]
                count = {
                    "globals": len(assembly.global_variables),
                    "types": len(assembly.type_definitions),
                    "subroutines": len(assembly.subroutines),
                }[kind]
                self.display(label, [("程序集", visible_value(assembly.name)), ("数量", count)])
                return
        if kind in {"parameters", "variables"}:
            found = program.find_subroutine(node_id)
            if found is not None:
                _, routine = found
                label, nodes = ("参数", routine.parameters) if kind == "parameters" else ("局部变量", routine.variables)
                self.display(label, [("子程序", visible_value(routine.name)), ("数量", len(nodes))])
                return
        if kind == "code_file":
            code_file = program.find_code_file(node_id)
            if code_file is not None:
                assemblies = [visible_value(assembly.name) for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
                self.display("代码文件", [("名称", code_file.name), ("相对路径", code_file.relative_path),
                                           ("程序集", ", ".join(assemblies)), ("程序集数量", len(assemblies)),
                                           ("源码内嵌 C++", len(code_file.cpp_embeds)), ("源码权威", ".su 纯文本")])
                return
        if kind == "form":
            form = program.find_form(node_id)
            if form is not None:
                self.title.setText(self.form_editor.show_node(program, kind, node_id))
                self.title.setVisible(False)
                self.content.setCurrentWidget(self.form_editor)
                self.hint.setVisible(False)
                return
        if kind == "form_component":
            for form in program.forms:
                component = form.find_component(node_id)
                if component is not None:
                    self.title.setText(self.form_editor.show_node(program, kind, node_id))
                    self.title.setVisible(False)
                    self.content.setCurrentWidget(self.form_editor)
                    self.hint.setVisible(False)
                    return
        if kind == "resource":
            resource = program.find_resource(node_id)
            if resource is not None:
                self.display("资源", [("名称", visible_value(resource.name)), ("类型", resource.kind_name),
                                      ("资源 ID", resource.resource_id), ("文件", resource.path)])
                return
        if kind == "constant":
            constant = program.find_constant(node_id)
            if constant is not None:
                self.display("常量", [("名称", visible_value(constant.name)),
                                      ("值", constant.value),
                                      ("作用域", "公开" if constant.is_public else "私有"),
                                      ("引用", "#" + visible_value(constant.name)),
                                      ("备注", constant.remark)])
                return
        if kind == "module_reference":
            reference = next((item for item in program.module_references if item.id == node_id), None)
            if reference is not None:
                category = reference_category(reference.kind, reference.module_id)
                self.display(category_label(category), [("名称", reference.name), ("类型", reference.kind), ("路径", reference.path),
                                            ("启用", "是" if reference.enabled else "否"),
                                            ("头文件目录", len(reference.include_dirs)), ("库目录", len(reference.library_dirs)),
                                            ("链接库", ", ".join(reference.libraries)),
                                            ("运行时文件", ", ".join(reference.runtime_files)), ("备注", reference.remark)])
                return
        for assembly in program.assemblies:
            if node_id == assembly.id:
                label = "类模块" if assembly.is_class else "程序集"
                variable_label = "类成员" if assembly.is_class else "程序集变量"
                self.display(label, [("名称", visible_value(assembly.name)), ("子程序", len(assembly.subroutines)),
                                       (variable_label, len(assembly.assembly_variables)),
                                       ("全局变量", len(assembly.global_variables)),
                                       ("数据类型", len(assembly.type_definitions)), ("备注", assembly.remark)])
                return
            for variable in assembly.assembly_variables:
                if variable.id == node_id:
                    self._show_variable(
                        variable,
                        "类成员" if assembly.is_class else "程序集变量",
                        assembly.name,
                    )
                    return
            for variable in assembly.global_variables:
                if variable.id == node_id:
                    self._show_variable(variable, "全局变量", assembly.name)
                    return
            for definition in assembly.type_definitions:
                if definition.id == node_id:
                    self.display("数据类型", [("名称", visible_value(definition.name)), ("类别", definition.kind),
                                             ("成员", len(definition.members)), ("备注", definition.remark)])
                    return
                for member in definition.members:
                    if member.id == node_id:
                        self._show_variable(member, "类型成员", definition.name)
                        return
            for subroutine in assembly.subroutines:
                if subroutine.id == node_id:
                    self.display("子程序", [("名称", visible_value(subroutine.name)), ("返回类型", visible_value(subroutine.return_type.name)),
                                           ("公开", "是" if subroutine.is_public else "否"),
                                           ("参数", len(subroutine.parameters)), ("局部变量", len(subroutine.variables)),
                                           ("程序集", visible_value(assembly.name)), ("备注", subroutine.remark)])
                    return
                for parameter in subroutine.parameters:
                    if parameter.id == node_id:
                        self.display("参数", [("名称", visible_value(parameter.name)), ("类型", visible_value(parameter.type.name)),
                                            ("参考", "是" if parameter.is_by_ref else "否"),
                                            ("可空", "是" if parameter.is_nullable else "否"),
                                            ("数组", "是" if parameter.is_array else "否"),
                                            ("子程序", visible_value(subroutine.name)), ("备注", parameter.remark)])
                        return
                for variable in subroutine.variables:
                    if variable.id == node_id:
                        self._show_variable(variable, "局部变量", subroutine.name)
                        return
        self.selection = None
        self.display("未选择对象", [])

    def show_call(self, target: CallPropertyTarget) -> None:
        """把光标所在调用的参数输入和函数说明固定在右侧。"""
        self.selection = None
        self.title.setText(target.expression.name)
        self.title.setVisible(True)
        self.call_editor.show_call(target)
        self.content.setCurrentWidget(self.call_editor)
        self.hint.setVisible(False)
        self.set_pending(False)
    def _show_variable(self, variable, kind: str, owner: str) -> None:
        self.display(kind, [("名称", visible_value(variable.name)), ("类型", visible_value(variable.type.name)),
                            ("静态", "是" if variable.is_static else "否"),
                            ("数组", "是" if variable.is_array else "否"),
                            ("所属", visible_value(owner)), ("备注", variable.remark)])

    def set_pending(self, pending: bool) -> None:
        self.notice.setText("当前代码有未同步编辑；此处显示文档属性。" if pending else "")
        self.notice.setVisible(pending)

    def focus_form_name(self) -> None:
        form_editor = self.form_editor
        if self.content.currentWidget() is not form_editor:
            return
        focus_name = getattr(form_editor, "focus_name", None)
        if callable(focus_name):
            focus_name()


class SupportLibraryPage(QWidget):
    """在中央编辑区展示支持库的完整清单和解析结果。"""

    add_to_project_requested = Signal(str)
    edit_module_requested = Signal(str)
    open_module_requested = Signal(str)

    def __init__(self, registry=None, parent=None):
        super().__init__(parent)
        self.setObjectName("SupportLibraryPage")
        self.registry = registry
        self._current_module_id = ""
        self._current_manifest = None
        self._has_open_project = False
        self._project_module_states: dict[str, bool] = {}
        self.add_button = QToolButton()
        self.add_button.setText("添加到当前项目")
        self.add_button.setToolTip("将当前支持库及其依赖加入项目")
        self.add_button.clicked.connect(self._request_add_to_project)
        self.edit_button = QToolButton()
        self.edit_button.setText("编辑模块清单")
        self.edit_button.setToolTip("编辑当前模块的 .sulib 清单")
        self.edit_button.setEnabled(False)
        self.edit_button.clicked.connect(self._request_edit_module)
        self.open_button = QToolButton()
        self.open_button.setText("打开模块目录")
        self.open_button.setToolTip("在资源管理器中定位当前模块")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self._request_open_module)
        self.project_status = QLabel()
        self.project_status.setObjectName("MutedLabel")
        self.module_filter_bar = QWidget()
        filter_layout = QHBoxLayout(self.module_filter_bar)
        filter_layout.setContentsMargins(0, 0, 0, 4)
        filter_layout.setSpacing(6)
        self.module_filter_edit = QLineEdit()
        self.module_filter_edit.setObjectName("ModuleFunctionFilter")
        self.module_filter_edit.setPlaceholderText("搜索函数名、签名或说明")
        self.module_filter_edit.setClearButtonEnabled(True)
        self.module_filter_edit.setMinimumWidth(180)
        self.module_scope_combo = QComboBox()
        self.module_scope_combo.setObjectName("ModuleScopeFilter")
        self.module_scope_combo.addItem("公开函数", "public")
        self.module_scope_combo.addItem("全部函数", "all")
        self.module_scope_combo.addItem("仅内部函数", "internal")
        self.module_filter_count = QLabel()
        self.module_filter_count.setObjectName("MutedLabel")
        filter_layout.addWidget(self.module_filter_edit, 1)
        filter_layout.addWidget(self.module_scope_combo)
        filter_layout.addWidget(self.module_filter_count)
        self._module_overview_context: tuple | None = None
        self._module_overview_html = ""
        self._module_filter_timer = QTimer(self)
        self._module_filter_timer.setSingleShot(True)
        self._module_filter_timer.setInterval(120)
        self._module_filter_timer.timeout.connect(self._render_module_overview)
        self.module_filter_edit.textChanged.connect(self._schedule_module_filter_refresh)
        self.module_scope_combo.currentIndexChanged.connect(
            self._schedule_module_filter_refresh
        )
        self.module_filter_bar.hide()
        self.action_bar = QWidget()
        action_layout = QHBoxLayout(self.action_bar)
        action_layout.setContentsMargins(0, 0, 0, 4)
        action_layout.addWidget(self.add_button)
        action_layout.addWidget(self.edit_button)
        action_layout.addWidget(self.open_button)
        action_layout.addWidget(self.project_status)
        action_layout.addStretch(1)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(True)
        self.browser.setReadOnly(True)
        self.browser.setPlaceholderText("从左侧支持库列表选择一个支持库")
        self.browser.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.browser.setStyleSheet(
            "QTextBrowser { background: transparent; border: 0; }"
            "QTextBrowser::viewport { background: transparent; border: 0; }"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addWidget(self.action_bar)
        layout.addWidget(self.module_filter_bar)
        layout.addWidget(self.browser)
        self.show_empty()

    def set_project_state(
        self,
        has_open_project: bool,
        module_states: dict[str, bool] | set[str],
    ) -> None:
        """更新详情页按钮，区分未加入、已启用和已禁用状态。"""
        self._has_open_project = has_open_project
        self._project_module_states = (
            {module_id: True for module_id in module_states}
            if isinstance(module_states, set)
            else dict(module_states)
        )
        self._update_add_action()

    def _update_add_action(self) -> None:
        joined = self._current_module_id in self._project_module_states
        enabled = self._project_module_states.get(self._current_module_id, False)
        self.add_button.setEnabled(
            bool(self._current_module_id) and self._has_open_project and not joined
        )
        if joined:
            self.add_button.setText(
                "已加入当前项目" if enabled else "已加入（已禁用）"
            )
            self.project_status.setText(
                "已启用：公开函数、类型和常量会进入代码候选"
                if enabled
                else "当前已禁用：公开符号不会进入代码候选和构建"
            )
        else:
            self.add_button.setText("添加到当前项目")
            self.project_status.setText(
                "请先打开项目"
                if not self._has_open_project
                else "尚未加入：树中仅供查看，公开符号不会进入代码候选"
            )

    def _request_add_to_project(self) -> None:
        if self._current_module_id and self.add_button.isEnabled():
            self.add_to_project_requested.emit(self._current_module_id)

    def _request_edit_module(self) -> None:
        if self._current_module_id and self.edit_button.isEnabled():
            self.edit_module_requested.emit(self._current_module_id)

    def _request_open_module(self) -> None:
        if self._current_module_id and self.open_button.isEnabled():
            self.open_module_requested.emit(self._current_module_id)

    def shutdown(self) -> None:
        """与代码页保持兼容的关闭接口；详情页没有后台资源需要释放。"""
        self.browser.clear()

    @staticmethod
    def _parse_library_symbols(manifest):
        """解析详情页符号，并把可恢复异常交给页面显示。"""
        try:
            return manifest.parse_symbols(), None
        except (OSError, ValueError) as error:
            return None, error

    @staticmethod
    def _public_symbols(symbols, attribute: str) -> list:
        """返回带中文公开名称的支持库符号。"""
        return [
            item
            for item in getattr(symbols, attribute, ())
            if str(getattr(item, "display_name", "")).strip()
        ]

    @staticmethod
    def _category_source_headers(manifest, category: str) -> tuple[str, ...]:
        """返回分类对应头文件，并兼容按文件名自动分类的支持库。"""
        explicit_categories = {
            Path(path).as_posix(): header_category
            for path, header_category in manifest.header_categories
        }
        categorized = manifest.supports_capability("symbol_categories")
        return tuple(
            header
            for header in manifest.headers
            if explicit_categories.get(Path(header).as_posix()) == category
            or (
                categorized
                and Path(header).as_posix() not in explicit_categories
                and Path(header).stem == category
            )
        )

    def _clear_module_overview(self) -> None:
        self._module_filter_timer.stop()
        self._module_overview_context = None
        self._module_overview_html = ""
        self.module_filter_bar.hide()

    def _schedule_module_filter_refresh(self) -> None:
        if self._module_overview_context is None:
            return
        self._module_filter_timer.start()

    def show_empty(self) -> None:
        self._clear_module_overview()
        self._current_module_id = ""
        self._current_manifest = None
        self.action_bar.hide()
        self.edit_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self._update_add_action()
        self.browser.setHtml(f"<style>{self._theme_css()}</style><h2>支持库信息</h2><p class='muted'>从左侧“支持库”树选择项目，查看中文接口和说明。</p>")

    def show_syntax(self, syntax) -> None:
        self._clear_module_overview()
        self._current_module_id = ""
        self.action_bar.hide()
        self._update_add_action()
        if syntax is None:
            self.show_empty()
            return
        is_data_type = syntax.category == "数据类型"
        is_keyword = syntax.category == "系统关键词"
        params = "".join(
            f"<tr><td>{escape(name)}</td><td>{escape(type_name)}</td><td>{escape(description)}</td></tr>"
            for name, type_name, description in syntax.parameters
        )
        parameter_table = (f"<table class='symbols'><tr><th>参数名称</th><th>参数类型</th><th>说明</th></tr>{params}</table>"
                           if params else "<p class='muted'>无参数。</p>")
        paired = f"<p><b>对应命令：</b>{escape(syntax.paired)}</p>" if syntax.paired else ""
        name_label = "类型名称" if is_data_type else "使用格式" if is_keyword else "调用格式"
        english_label = "C++ 类型" if is_data_type else "C++ 转换" if is_keyword else "英文名称"
        status_label = "类型状态" if is_data_type else "关键词状态" if is_keyword else "命令状态"
        description_title = "类型说明" if is_data_type else "关键词说明" if is_keyword else "命令说明"
        parameters = "" if is_data_type or is_keyword else f"<h2>参数说明</h2>{parameter_table}"
        html = (f"<style>{self._theme_css()}</style><div class='hero'><div><h1>{escape(syntax.name)}</h1>"
                f"<div class='subtitle'>系统固定语法 · {escape(syntax.category)}</div></div>"
                f"<span class='badge'>{escape(syntax.english_name)}</span></div>"
                f"<table class='detail'><tr><th>{name_label}</th><td><code>{escape(syntax.signature)}</code></td></tr>"
                f"<tr><th>{english_label}</th><td><code>{escape(syntax.english_name)}</code></td></tr>"
                f"<tr><th>命令类别</th><td>{escape(syntax.category)}</td></tr>"
                f"<tr><th>操作系统需求</th><td>{escape('、'.join(syntax.systems))}</td></tr>"
                f"<tr><th>{status_label}</th><td>{'隐藏对应命令' if syntax.hidden else '可直接使用'}</td></tr></table>"
                f"<h2>{description_title}</h2><p>{escape(syntax.description)}</p>{paired}"
                f"{parameters}"
                f"<h2>C++ 理解方式</h2><pre class='codebox'><code>{escape(syntax.cpp)}</code></pre>")
        self.browser.setHtml(html)

    @staticmethod
    def _value(value) -> str:
        if isinstance(value, (list, tuple)):
            return "<br>".join(escape(str(item)) for item in value) or "<span class='muted'>无</span>"
        text = str(value) if value not in (None, "") else ""
        return escape(text) if text else "<span class='muted'>未填写</span>"

    def _theme_css(self) -> str:
        p = themes.current_palette()
        text = p.text
        border = p.border
        muted = p.text_muted
        table_text = p.text
        label_text = p.text_subtle
        description_text = p.text_muted
        accent = p.accent
        code_text = p.type_color
        link = self.browser.palette().color(self.browser.palette().ColorRole.Link)
        link = link.name() if link.isValid() else accent
        return (f"html, body {{ background:transparent; color:{text}; font-family:'Microsoft YaHei UI',sans-serif; margin:0; }} "
                f"h1 {{margin:0 0 5px;font-size:23px;font-weight:650;}} h2 {{margin:24px 0 10px;font-size:16px;}} "
                f".hero {{display:flex;justify-content:space-between;align-items:flex-start;padding:10px 2px;margin-bottom:16px;"
                f"background:transparent;border-bottom:1px solid {border};border-left:4px solid {accent};padding-left:12px;}} "
                f".badge {{background:transparent;color:{accent};border:1px solid {accent};padding:3px 10px;border-radius:12px;font-size:12px;}} "
                f".subtitle,.muted {{color:{muted};}} .detail,.symbols {{border-collapse:collapse;width:100%;overflow:hidden;}} "
                f"table,tbody,tr,th,td,p,li {{background:transparent;color:{table_text};}} "
                f".detail,.symbols {{border:1px solid {border};border-collapse:collapse;}} "
                f".detail th,.detail td,.symbols th,.symbols td {{border:1px solid {border};padding:8px 10px;text-align:left;vertical-align:top;color:{table_text};}} "
                f".detail th,.symbols th {{background:transparent;font-weight:600;color:{label_text};}} "
                f".symbols tr:hover td {{background:transparent;color:{table_text};}} .detail td,.symbols td {{font-weight:400;}} "
                f".detail td:last-child,.symbols td:last-child {{color:{description_text};}} .muted {{color:{muted};}} "
                f"code {{font-family:Consolas,'Courier New',monospace;color:{code_text};}} "
                f".codebox,pre {{background:transparent;border:1px solid {border};border-radius:6px;padding:14px;white-space:pre-wrap;}} "
                f"a {{color:{link};}} ul {{padding-left:24px;}}")

    def _table(self, rows: list[tuple[str, object]], code_labels: set[str] | None = None) -> str:
        code_labels = code_labels or set()
        body = "".join(
            f"<tr><th>{escape(label)}</th><td>"
            f"{('<code>' + self._value(value) + '</code>') if label in code_labels else self._value(value)}"
            f"</td></tr>" for label, value in rows
        )
        return f"<table class='detail'><tbody>{body}</tbody></table>"

    def show_group(self, manifest, category: str) -> None:
        """显示单个符号分类及其对应头文件和开发接口。"""
        self._clear_module_overview()
        if manifest is None:
            self.show_empty()
            return
        self._current_module_id = manifest.id
        self.action_bar.show()
        self._update_add_action()
        symbols, parse_error = self._parse_library_symbols(manifest)
        if parse_error:
            self.browser.setHtml(
                f"<style>{self._theme_css()}</style><h1>{escape(category)}</h1>"
                f"<p>符号解析失败：{escape(str(parse_error))}</p>"
            )
            return

        functions = [
            item for item in self._public_symbols(symbols, "functions")
            if item.category == category
        ]
        types = [
            item for item in self._public_symbols(symbols, "types")
            if item.category == category
        ]
        constants = [
            item for item in self._public_symbols(symbols, "constants")
            if item.category == category
        ]
        source_headers = self._category_source_headers(manifest, category)
        function_rows = "".join(
            f"<tr><td>{escape(item.display_name or item.name)}</td>"
            f"<td><code>{escape(item.name)}</code></td>"
            f"<td><code>{escape(item.signature)}</code></td>"
            f"<td>{self._value(item.description or item.remark)}</td></tr>"
            for item in functions
        )
        type_rows = "".join(
            f"<tr><td>{escape(item.display_name or item.name)}</td>"
            f"<td><code>{escape(item.name)}</code></td>"
            f"<td><code>{escape(item.kind)}</code></td>"
            f"<td>{self._value(item.description)}</td></tr>"
            for item in types
        )
        constant_rows = "".join(
            f"<tr><td>{escape(item.display_name or item.name)}</td>"
            f"<td><code>{escape(item.name)}</code></td>"
            f"<td><code>{escape(item.value)}</code></td>"
            f"<td>{self._value(item.description)}</td></tr>"
            for item in constants
        )
        sections = []
        if functions:
            sections.append(
                f"<h2>函数 ({len(functions)})</h2><table class='symbols'><tr>"
                f"<th>中文名称</th><th>英文名称</th><th>函数签名</th><th>说明</th></tr>"
                f"{function_rows}</table>"
            )
        if types:
            sections.append(
                f"<h2>数据类型 ({len(types)})</h2><table class='symbols'><tr>"
                f"<th>中文名称</th><th>英文名称</th><th>类型类别</th><th>说明</th></tr>"
                f"{type_rows}</table>"
            )
        if constants:
            sections.append(
                f"<h2>常量 ({len(constants)})</h2><table class='symbols'><tr>"
                f"<th>中文名称</th><th>英文名称</th><th>值</th><th>说明</th></tr>"
                f"{constant_rows}</table>"
            )
        if not sections:
            sections.append("<p class='muted'>该分类暂未解析到公开符号。</p>")
        summary = self._table([
            ("支持库", manifest.name),
            ("分类", category),
            ("来源头文件", source_headers),
            ("函数", len(functions)),
            ("数据类型", len(types)),
            ("常量", len(constants)),
        ], {"来源头文件"})
        html = (
            f"<style>{self._theme_css()}</style><div class='hero'><div><h1>{escape(category)}</h1>"
            f"<div class='subtitle'>{escape(manifest.name)} · 符号分类</div></div>"
            f"<span class='badge'>分类详情</span></div>"
            f"{summary}"
            f"{''.join(sections)}"
        )
        self.browser.setHtml(html)

    def show_module_overview(self, manifest, assemblies, constants) -> None:
        """模块引用概览只列声明接口，不展示源码和构建文件。"""
        if manifest is None:
            self.show_empty()
            return
        self._clear_module_overview()
        self._current_module_id = manifest.id
        self._current_manifest = manifest
        self.action_bar.show()
        root = Path(getattr(manifest, "root", "") or "")
        self.edit_button.setEnabled(manifest.kind == "module" and bool(manifest.id) and root.is_dir())
        self.open_button.setEnabled(root.is_dir())
        self._update_add_action()
        entries = []
        for assembly in assemblies:
            for routine in assembly.subroutines:
                name = visible_value(routine.name).strip()
                if not name:
                    continue
                signature = self._routine_signature(routine)
                haystack = " ".join((
                    visible_value(assembly.name),
                    name,
                    signature,
                    visible_value(routine.remark),
                )).casefold()
                entries.append((assembly, routine, signature, haystack))
        constants = [item for item in constants if visible_value(item.name).strip()]
        with QSignalBlocker(self.module_filter_edit), QSignalBlocker(
            self.module_scope_combo
        ):
            self.module_filter_edit.clear()
            self.module_scope_combo.setCurrentIndex(0)
        self._module_overview_context = (manifest, list(assemblies), entries, constants)
        self.module_filter_bar.show()
        self._render_module_overview()

    def _render_module_overview(self) -> None:
        """按关键词和公开范围重绘模块声明，过滤只在内存条目上进行。"""
        if self._module_overview_context is None:
            return
        manifest, assemblies, entries, constants = self._module_overview_context
        query = self.module_filter_edit.text().strip()
        keyword = query.casefold()
        scope = str(self.module_scope_combo.currentData() or "public")
        visible_entries = []
        for entry in entries:
            routine = entry[1]
            if scope == "public" and not routine.is_public:
                continue
            if scope == "internal" and routine.is_public:
                continue
            if keyword and keyword not in entry[3]:
                continue
            visible_entries.append(entry)
        public_count = sum(1 for item in entries if item[1].is_public)
        internal_count = len(entries) - public_count
        function_rows = "".join(
            f"<tr><td>{escape(visible_value(assembly.name))}</td>"
            f"<td>{escape('类模块' if assembly.is_class else '程序集')}</td>"
            f"<td>{escape(visible_value(routine.name))}</td>"
            f"<td>{'是' if routine.is_public else '否'}</td>"
            f"<td><code>{escape(signature)}</code></td>"
            f"<td>{len(routine.parameters)}</td></tr>"
            for assembly, routine, signature, _ in visible_entries
        )
        summary = self._table([
            ("模块名称", manifest.name),
            ("模块 ID", manifest.id),
            ("版本", manifest.version),
            ("类模块", sum(1 for item in assemblies if item.is_class)),
            ("程序集", sum(1 for item in assemblies if not item.is_class)),
            ("公开函数", public_count),
            ("内部函数", internal_count),
            ("当前显示", len(visible_entries)),
            ("常量", len(constants)),
        ], {"模块 ID", "版本"})
        headings = {
            "public": "公开函数",
            "all": "全部函数",
            "internal": "内部函数",
        }
        heading = headings.get(scope, "函数")
        if keyword:
            heading = f"{heading} · “{escape(query)}”"
        functions = (
            f"<h2>{heading} ({len(visible_entries)})</h2>"
            f"<table class='symbols'><tr><th>程序集</th><th>类型</th><th>函数名称</th>"
            f"<th>公开</th><th>函数签名</th><th>参数数量</th></tr>"
            f"{function_rows}</table>"
            if function_rows else f"<p class='muted'>{self._module_no_match_text(scope, query)}</p>"
        )
        if scope == "public" and internal_count:
            functions += (
                f"<p class='muted'>另有 {internal_count} 个内部函数，不属于模块对外接口；"
                f"可切换“全部函数”或“仅内部函数”查看。</p>"
            )
        elif scope == "internal" and internal_count:
            functions += (
                "<p class='muted'>内部函数不属于模块对外接口，模块外调用会受可见性限制。</p>"
            )
        constant_rows = "".join(
            f"<tr><td>{escape(visible_value(item.name))}</td>"
            f"<td><code>#{escape(visible_value(item.name))}</code></td>"
            f"<td>{self._value(item.value)}</td>"
            f"<td>{self._value(item.remark)}</td></tr>"
            for item in constants
        )
        constant_table = (
            f"<h2>常量 ({len(constants)})</h2><table class='symbols'><tr>"
            f"<th>常量名称</th><th>引用格式</th><th>值</th><th>说明</th></tr>"
            f"{constant_rows}</table>"
            if constant_rows and not keyword and scope == "public" else ""
        )
        self.module_filter_count.setText(f"显示 {len(visible_entries)} / {len(entries)}")
        html = (
            f"<style>{self._theme_css()}</style><div class='hero'><div>"
            f"<h1>{escape(manifest.name)}</h1><div class='subtitle'>速语言模块 · 声明接口</div></div>"
            f"<span class='badge'>模块引用</span></div>{summary}{functions}{constant_table}"
        )
        if html != self._module_overview_html:
            self._module_overview_html = html
            self.browser.setHtml(html)

    @staticmethod
    def _module_no_match_text(scope: str, query: str) -> str:
        if query:
            return f"没有匹配“{escape(query)}”的函数。"
        if scope == "internal":
            return "该模块没有内部函数。"
        return "该模块没有公开函数。"

    def show_module_assembly(self, module_name: str, assembly, routine=None, *, program=None) -> None:
        """展示模块程序集或函数的声明信息，不加载任何模块源码。"""
        self._clear_module_overview()
        self._current_module_id = ""
        self._current_manifest = None
        self.action_bar.hide()
        assembly_name = visible_value(assembly.name)
        category = "类模块" if assembly.is_class else "程序集"
        if routine is None:
            from model.class_symbols import class_methods

            methods = (
                class_methods(program, assembly)
                if assembly.is_class and program is not None
                else [(assembly, item) for item in assembly.subroutines]
            )
            public_count = sum(1 for _owner, item in methods if item.is_public)
            rows = [
                ("所属模块", module_name),
                ("名称", assembly_name),
                ("类型", category),
                ("公开函数", public_count),
                ("内部函数", len(methods) - public_count),
                ("说明", assembly.remark),
            ]
            if assembly.is_class and assembly.base_class:
                rows.insert(3, ("基类", visible_value(assembly.base_class)))
            source_header = "<th>来源</th>" if assembly.is_class else ""
            function_rows = "".join(
                f"<tr><td>{escape(visible_value(item.name))}</td>"
                f"<td>{'是' if item.is_public else '否'}</td>"
                f"<td><code>{escape(self._routine_signature(item))}</code></td>"
                f"<td>{len(item.parameters)}</td>"
                f"<td>{self._value(item.remark)}</td>"
                f"{f'<td>{escape(visible_value(owner.name))}</td>' if assembly.is_class else ''}</tr>"
                for owner, item in sorted(
                    methods,
                    key=lambda pair: (
                        not pair[1].is_public,
                        visible_value(pair[1].name).casefold(),
                    ),
                )
                if visible_value(item.name).strip()
            )
            body = (
                f"<h2>函数 ({len(methods)})</h2>"
                f"<table class='symbols'><tr><th>函数名称</th><th>公开</th><th>函数签名</th>"
                f"<th>参数数量</th><th>说明</th>{source_header}</tr>{function_rows}</table>"
                if function_rows else "<p class='muted'>该程序集没有函数。</p>"
            )
            if assembly.is_class and assembly.base_class:
                body = (
                    f"<p class='muted'>基类：{escape(visible_value(assembly.base_class))}；"
                    "基类字段和方法由继承解析进入代码候选。</p>"
                ) + body
            html = (
                f"<style>{self._theme_css()}</style><div class='hero'><div>"
                f"<h1>{escape(assembly_name)}</h1>"
                f"<div class='subtitle'>{escape(module_name)} · {category}</div></div>"
                f"<span class='badge'>{category}</span></div>"
                f"{self._table(rows)}{body}"
            )
            self.browser.setHtml(html)
            return
        parameters = [item for item in routine.parameters if visible_value(item.name).strip()]
        parameter_rows = "".join(
            f"<tr><td>{escape(visible_value(item.name))}</td>"
            f"<td><code>{escape(visible_value(item.type.name))}</code></td>"
            f"<td>{'是' if item.is_array else '否'}</td>"
            f"<td>{'是' if item.is_by_ref else '否'}</td>"
            f"<td>{self._value(item.remark)}</td></tr>"
            for item in parameters
        )
        rows = [
            ("所属模块", module_name),
            ("所属程序集", assembly_name),
            ("类型", category),
            ("函数名称", visible_value(routine.name)),
            ("公开", "是" if routine.is_public else "否"),
            ("函数签名", self._routine_signature(routine)),
            ("返回值", visible_value(routine.return_type.name)),
            ("参数数量", len(parameters)),
            ("说明", routine.remark),
        ]
        body = (
            f"<h2>参数 ({len(parameters)})</h2><table class='symbols'><tr>"
            f"<th>参数名称</th><th>参数类型</th><th>数组</th><th>引用</th><th>说明</th></tr>"
            f"{parameter_rows}</table>"
            if parameter_rows else "<h2>参数</h2><p class='muted'>该函数没有参数。</p>"
        )
        html = (
            f"<style>{self._theme_css()}</style><div class='hero'><div>"
            f"<h1>{escape(visible_value(routine.name))}</h1>"
            f"<div class='subtitle'>{escape(module_name)} · {escape(assembly_name)}</div></div>"
            f"<span class='badge'>函数</span></div>"
            f"{self._table(rows, {'函数签名'})}{body}"
        )
        self.browser.setHtml(html)

    @staticmethod
    def _routine_signature(routine) -> str:
        parameters = "、".join(
            f"{visible_value(item.name)}: {visible_value(item.type.name)}".rstrip(": ")
            for item in routine.parameters if visible_value(item.name).strip()
        )
        signature = f"{visible_value(routine.name)} ({parameters})"
        return_type = visible_value(routine.return_type.name).strip()
        return f"{signature} → {return_type}" if return_type else signature

    def show_constant_list(
        self,
        constants,
        *,
        title: str = "常量表",
        subtitle: str = "工程常量",
    ) -> None:
        """在中央页显示常量列表，不展开项目树常量节点。"""
        self._clear_module_overview()
        self._current_module_id = ""
        self._current_manifest = None
        self.action_bar.hide()
        self._update_add_action()
        constants = [
            item for item in constants if visible_value(item.name).strip()
        ]
        rows = "".join(
            f"<tr><td>{escape(visible_value(item.name))}</td>"
            f"<td><code>#{escape(visible_value(item.name))}</code></td>"
            f"<td>{self._value(item.value)}</td>"
            f"<td>{'是' if item.is_public else '否'}</td>"
            f"<td>{self._value(item.remark)}</td></tr>"
            for item in constants
        )
        public_count = sum(1 for item in constants if item.is_public)
        summary = self._table([
            ("范围", subtitle),
            ("常量数量", len(constants)),
            ("公开", public_count),
            ("私有", len(constants) - public_count),
        ])
        table = (
            f"<h2>常量 ({len(constants)})</h2><table class='symbols'><tr>"
            f"<th>常量名称</th><th>引用格式</th><th>值</th><th>公开</th><th>说明</th></tr>"
            f"{rows}</table>"
            if rows else "<p class='muted'>当前没有常量。</p>"
        )
        self.browser.setHtml(
            f"<style>{self._theme_css()}</style><div class='hero'><div>"
            f"<h1>{escape(title)}</h1><div class='subtitle'>{escape(subtitle)}</div></div>"
            f"<span class='badge'>常量表</span></div>{summary}{table}"
        )

    def show_module_constant(self, module_name: str, constant) -> None:
        """展示模块常量，不打开所属模块源码。"""
        self._clear_module_overview()
        self._current_module_id = ""
        self._current_manifest = None
        self.action_bar.hide()
        name = visible_value(constant.name)
        rows = [
            ("所属模块", module_name),
            ("常量名称", name),
            ("引用格式", f"#{name}"),
            ("常量值", constant.value),
            ("公开", "是" if constant.is_public else "否"),
            ("说明", constant.remark),
        ]
        self.browser.setHtml(
            f"<style>{self._theme_css()}</style><div class='hero'><div>"
            f"<h1>{escape(name)}</h1><div class='subtitle'>{escape(module_name)} · 模块常量</div></div>"
            f"<span class='badge'>常量</span></div>{self._table(rows, {'引用格式'})}"
        )

    def show_manifest(self, manifest) -> None:
        """显示支持库文件、构建信息和公开接口汇总。"""
        self._clear_module_overview()
        if manifest is None:
            self.show_empty()
            return
        self._current_module_id = manifest.id
        self._current_manifest = manifest
        self.action_bar.show()
        root = Path(getattr(manifest, "root", "") or "")
        self.edit_button.setEnabled(
            manifest.kind in {"module", "dynamic"} and bool(manifest.id) and root.is_dir()
        )
        self.open_button.setEnabled(root.is_dir())
        self._update_add_action()
        symbols, parse_error = self._parse_library_symbols(manifest)
        functions = [] if parse_error else self._public_symbols(symbols, "functions")
        types = [] if parse_error else self._public_symbols(symbols, "types")
        constants = [] if parse_error else self._public_symbols(symbols, "constants")
        function_rows = ""
        for item in functions:
            parameter_names = "、".join(
                f"{parameter.display_name or parameter.name}（{parameter.name}）"
                for parameter in item.parameters
            )
            function_rows += (
                f"<tr><td>{escape(item.display_name)}</td>"
                f"<td><code>{escape(item.name)}</code></td>"
                f"<td><code>{escape(item.signature)}</code></td>"
                f"<td>{self._value(parameter_names)}</td>"
                f"<td>{self._value(item.description or item.remark)}</td></tr>"
            )
        type_rows = ""
        for item in types:
            member_names = "、".join(
                f"{member.display_name or member.name}（{member.name}）"
                for member in item.members
            )
            type_rows += (
                f"<tr><td>{escape(item.display_name)}</td>"
                f"<td><code>{escape(item.name)}</code></td>"
                f"<td><code>{escape(item.kind)}</code></td>"
                f"<td>{self._value(member_names)}</td>"
                f"<td>{self._value(item.description)}</td></tr>"
            )
        constant_rows = "".join(
            f"<tr><td>{escape(item.display_name)}</td>"
            f"<td><code>{escape(item.name)}</code></td>"
            f"<td><code>{escape(item.value)}</code></td>"
            f"<td>{self._value(item.description)}</td></tr>"
            for item in constants
        )
        display_kind = "组件支持库" if manifest.is_component_library else "普通支持库"
        component_definitions = []
        if manifest.is_component_library and self.registry is not None:
            component_definitions = [
                definition
                for definition in self.registry.component_definitions.values()
                if definition.module_id == manifest.id
            ]
        component_rows = ""
        for definition in component_definitions:
            event_names = "、".join(
                getattr(
                    self.registry.component_event_definitions.get(key),
                    "display_name",
                    "",
                ) or "未设置中文名称"
                for key in definition.events
            ) or "无"
            property_names = "、".join(
                definition.property_display_name(key)
                for key in component_property_names(definition.key, definition)
            ) or "无"
            component_rows += (
                f"<tr><td>{escape(definition.display_name)}</td>"
                f"<td>{escape(event_names)}</td>"
                f"<td>{escape(property_names)}</td></tr>"
            )
        html = f"""
        <style>{self._theme_css()}</style>
        <div class='hero'><div><h1>{escape(manifest.name)}</h1><div class='subtitle'>支持库开发信息与公开接口</div></div><span class='badge'>{escape(display_kind)}</span></div>
        <h2>基本信息</h2>{self._table([
            ('名称', manifest.name), ('支持库 ID', manifest.id), ('版本', manifest.version),
            ('清单版本', manifest.manifest_version), ('API 版本', manifest.api_version),
            ('ABI', manifest.abi), ('类型', display_kind),
            ('作者', manifest.author), ('说明', manifest.documentation),
            ('函数数量', len(functions)), ('数据类型数量', len(types)), ('常量数量', len(constants)),
        ], {'支持库 ID', '版本', '清单版本', 'API 版本', 'ABI'})}
        <h2>文件与构建信息</h2>{self._table([
            ('头文件', manifest.headers), ('源码文件', manifest.sources),
            ('符号索引', manifest.symbol_index), ('运行时文件', manifest.runtime_files),
            ('全部文件', manifest.files), ('包含目录', manifest.include_dirs),
            ('库目录', manifest.library_dirs), ('链接库', manifest.libraries),
            ('编译定义', manifest.compile_definitions), ('工具链', manifest.toolchains),
            ('构建配置', manifest.configurations), ('依赖', manifest.dependencies),
        ], {'头文件', '源码文件', '符号索引', '运行时文件', '全部文件', '包含目录', '库目录', '链接库', '编译定义', '工具链', '构建配置', '依赖'})}
        {('<h2>组件 (' + str(len(component_definitions)) + ')</h2><table class="symbols"><tr><th>名称</th><th>事件</th><th>属性</th></tr>' + component_rows + '</table>') if component_definitions else ''}
        <h2>函数 ({len(functions)})</h2>
        {('<table class="symbols"><tr><th>中文名称</th><th>英文名称</th><th>函数签名</th><th>参数</th><th>说明</th></tr>' + function_rows + '</table>') if functions else '<p class="muted">没有函数。</p>'}
        <h2>数据类型 ({len(types)})</h2>
        {('<table class="symbols"><tr><th>中文名称</th><th>英文名称</th><th>类型类别</th><th>成员</th><th>说明</th></tr>' + type_rows + '</table>') if types else '<p class="muted">没有数据类型。</p>'}
        <h2>常量 ({len(constants)})</h2>
        {('<table class="symbols"><tr><th>中文名称</th><th>英文名称</th><th>值</th><th>说明</th></tr>' + constant_rows + '</table>') if constants else '<p class="muted">没有常量。</p>'}
        {('<p class="muted">支持库接口读取失败：' + escape(str(parse_error)) + '</p>') if parse_error else ''}
        """
        self.browser.setHtml(html)

    def _find_component_definition(self, module_id: str, component_key: str):
        """只在指定支持库中查找组件，避免重复 key 显示到错误来源。"""
        if self.registry is None:
            return None
        definition = self.registry.component_definitions.get(component_key)
        if definition is None or definition.module_id != module_id:
            return None
        return definition

    def _show_component_symbol(
        self,
        manifest,
        symbol_kind: str,
        symbol_name: object,
    ) -> None:
        """显示组件、属性、方法或事件的声明性接口信息。"""
        if symbol_kind == "component":
            component_key = str(symbol_name)
            interface_key = ""
        elif (
            isinstance(symbol_name, (tuple, list))
            and len(symbol_name) == 2
        ):
            component_key = str(symbol_name[0])
            interface_key = str(symbol_name[1])
        else:
            self.show_manifest(manifest)
            return
        definition = self._find_component_definition(manifest.id, component_key)
        if definition is None:
            self.browser.setHtml(
                f"<style>{self._theme_css()}</style><h1>组件接口</h1>"
                f"<p class='muted'>未找到组件 {escape(component_key)}，可能支持库已重新加载。</p>"
            )
            return

        base_rows: list[tuple[str, object]] = [
            ("所属支持库", manifest.name),
            ("支持库 ID", manifest.id),
            ("组件名称", definition.display_name),
            ("组件 key", definition.key),
        ]
        extra = ""
        if symbol_kind == "component":
            event_names = []
            event_definitions = (
                self.registry.component_event_definitions
                if self.registry is not None
                else {}
            )
            for event_key in definition.events:
                event = event_definitions.get(event_key)
                display_name = getattr(event, "display_name", "")
                event_names.append(display_name or "未设置中文名称")
            rows = base_rows + [
                ("说明", definition.description or "未填写"),
                ("DUI 类", getattr(definition.dui, "class_name", "") or "未声明"),
                ("DUI 头文件", getattr(definition.dui, "header", "") or "未声明"),
                ("创建方式", getattr(definition.dui, "create_mode", "") or "未声明"),
                ("实现方式", manifest.effective_component_mode),
                ("窗口样式", getattr(definition.dui, "style", "") or "未声明"),
                ("名称前缀", definition.name_prefix),
                ("默认文本", definition.default_text),
                ("默认尺寸", f"{definition.default_width} × {definition.default_height}"),
                ("属性", tuple(
                    definition.property_display_name(key)
                    for key in component_property_names(definition.key, definition)
                )),
                ("方法", tuple(
                    definition.method_display_name(key)
                    for key in definition.methods
                ) or ("未声明",)),
                ("事件", tuple(event_names) or ("未声明",)),
            ]
            title = f"组件 · {definition.display_name}"
        elif symbol_kind == "component_property":
            default_values = dict(definition.property_defaults)
            interface = definition.property_interface(interface_key)
            rows = base_rows + [
                ("接口类型", "属性"),
                ("中文名称", definition.property_display_name(interface_key)),
                ("英文 key", interface_key),
                ("中文类型", getattr(interface, "type_name", "") or "未声明"),
                ("说明", getattr(interface, "description", "") or "未填写"),
                ("默认值", default_values.get(interface_key, "未设置")),
            ]
            title = f"组件属性 · {definition.property_display_name(interface_key)}"
        elif symbol_kind == "component_method":
            interface = definition.method_interface(interface_key)
            parameters = tuple(getattr(interface, "parameters", ()))
            rows = base_rows + [
                ("接口类型", "方法"),
                ("中文名称", definition.method_display_name(interface_key)),
                ("英文 key", interface_key),
                ("说明", getattr(interface, "description", "") or "未填写"),
                ("返回值名称", getattr(interface, "return_display_name", "") or "未设置"),
                ("返回值类型", getattr(interface, "return_display_type", "") or "未设置"),
            ]
            parameter_rows = "".join(
                f"<tr><td>{escape(parameter.name)}</td>"
                f"<td><code>{escape(parameter.key or '未声明')}</code></td>"
                f"<td>{escape(parameter.type_name)}</td>"
                f"<td>{'是' if parameter.is_by_ref else '否'}</td>"
                f"<td>{'是' if parameter.is_array else '否'}</td>"
                f"<td>{self._value(parameter.remark)}</td></tr>"
                for parameter in parameters
            )
            extra = (
                "<h2>方法参数</h2><table class='symbols'><tr><th>中文名称</th>"
                "<th>英文 key</th><th>类型</th><th>引用</th><th>数组</th><th>说明</th></tr>"
                f"{parameter_rows}</table>"
                if parameters
                else "<h2>方法参数</h2><p class='muted'>该方法没有参数。</p>"
            )
            title = f"组件方法 · {definition.method_display_name(interface_key)}"
        else:
            event = (
                self.registry.component_event_definitions.get(interface_key)
                if self.registry is not None
                else None
            )
            parameters = tuple(getattr(event, "parameters", ()))
            rows = base_rows + [
                ("接口类型", "事件"),
                ("事件名称", getattr(event, "display_name", "") or "未设置中文名称"),
                ("英文 key", interface_key),
                ("说明", getattr(event, "description", "") or "未填写"),
                ("参数数量", len(parameters)),
            ]
            parameter_rows = "".join(
                f"<tr><td>{escape(parameter.name)}</td>"
                f"<td><code>{escape(parameter.key or '未声明')}</code></td>"
                f"<td>{escape(parameter.type_name)}</td>"
                f"<td>{'是' if parameter.is_by_ref else '否'}</td>"
                f"<td>{'是' if parameter.is_array else '否'}</td>"
                f"<td>{self._value(parameter.remark)}</td></tr>"
                for parameter in parameters
            )
            extra = (
                "<h2>事件参数</h2><table class='symbols'><tr><th>中文名称</th><th>英文 key</th><th>类型</th>"
                f"<th>引用</th><th>数组</th><th>说明</th></tr>{parameter_rows}</table>"
                if parameters
                else "<h2>事件参数</h2><p class='muted'>该事件没有参数。</p>"
            )
            title = f"组件事件 · {getattr(event, 'display_name', '') or '未设置中文名称'}"
        self.browser.setHtml(
            f"<style>{self._theme_css()}</style><h1>{escape(title)}</h1>"
            f"{self._table(rows, {'支持库 ID', '组件 key', 'DUI 类', 'DUI 头文件', '创建方式', '实现方式', '窗口样式', '英文 key'})}{extra}"
        )

    def show_symbol(self, manifest, symbol_kind: str, symbol_name: object) -> None:
        """显示支持库树中的普通符号或组件接口详细信息。"""
        self._clear_module_overview()
        if manifest is None:
            self.show_empty()
            return
        self._current_module_id = manifest.id
        self.action_bar.show()
        self._update_add_action()
        if symbol_kind in {
            "component",
            "component_property",
            "component_method",
            "component_event",
        }:
            self._show_component_symbol(manifest, symbol_kind, symbol_name)
            return
        if symbol_kind == "group":
            self.show_group(manifest, str(symbol_name))
            return
        symbol_name = str(symbol_name)
        symbols, parse_error = self._parse_library_symbols(manifest)
        if parse_error:
            self.browser.setHtml(f"<p>符号解析失败：{escape(str(parse_error))}</p>")
            return
        symbol = None
        title = "支持库符号"
        rows: list[tuple[str, object]] = [("所属支持库", manifest.name), ("支持库 ID", manifest.id)]
        if symbol_kind == "library_function":
            symbol = next((item for item in symbols.functions if item.name == symbol_name), None)
            title = f"函数 · {symbol.display_name or '未设置中文名称'}" if symbol is not None else "函数"
            if symbol is not None:
                rows += [("中文名称", symbol.display_name or "未设置中文名称"),
                         ("英文名称", symbol.name),
                         ("函数签名", symbol.signature),
                         ("分类", symbol.category or "未分类"),
                         ("返回值名称", symbol.return_display_name or "未设置"),
                         ("返回值中文类型", symbol.return_display_type or "未设置"),
                         ("C++ 返回类型", symbol.return_type or "未声明"),
                         ("参数数量", len(symbol.parameters)),
                         ("说明", symbol.description or symbol.remark)]
                params = "".join(
                    f"<tr><td>{escape(param.display_name or '未设置中文名称')}</td>"
                    f"<td><code>{escape(param.name)}</code></td>"
                    f"<td>{escape(param.display_type or '未设置')}</td>"
                    f"<td><code>{escape(param.type or '未声明')}</code></td>"
                    f"<td>{'是' if param.is_by_ref else '否'}</td><td>{'是' if param.is_array else '否'}</td>"
                    f"<td>{self._value(param.description)}</td></tr>" for param in symbol.parameters
                )
                extra = (f"<h2>参数列表</h2><table class='symbols'><tr><th>中文名称</th><th>英文名称</th>"
                         f"<th>中文类型</th><th>C++ 类型</th>"
                         f"<th>引用参数</th><th>数组参数</th><th>参数说明</th></tr>{params}</table>"
                         if params else "<h2>参数列表</h2><p class='muted'>无参数。</p>")
            else:
                extra = "<p class='muted'>未找到该函数，可能支持库清单已更新。</p>"
        elif symbol_kind == "type_definition":
            symbol = next((item for item in symbols.types if item.name == symbol_name), None)
            title = f"数据类型 · {symbol.display_name or '未设置中文名称'}" if symbol is not None else "数据类型"
            if symbol is not None:
                rows += [("中文名称", symbol.display_name or "未设置中文名称"),
                         ("英文名称", symbol.name),
                         ("类型类别", symbol.kind),
                         ("分类", symbol.category or "未分类"), ("成员数量", len(symbol.members)),
                         ("说明", symbol.description)]
                members = "".join(
                    f"<tr><td>{escape(member.display_name or '未设置中文名称')}</td>"
                    f"<td><code>{escape(member.name)}</code></td>"
                    f"<td>{escape(member.display_type or '未设置')}</td>"
                    f"<td><code>{escape(member.type or '未声明')}</code></td>"
                    f"<td>{'是' if member.is_by_ref else '否'}</td><td>{self._value(member.description)}</td></tr>"
                    for member in symbol.members
                )
                extra = (f"<h2>成员列表</h2><table class='symbols'><tr><th>中文名称</th><th>英文名称</th>"
                         f"<th>中文类型</th><th>C++ 类型</th>"
                         f"<th>引用成员</th><th>成员说明</th></tr>{members}</table>"
                         if members else "<h2>成员列表</h2><p class='muted'>未解析到成员信息。</p>")
            else:
                extra = "<p class='muted'>未找到该数据类型，可能支持库清单已更新。</p>"
        elif symbol_kind == "library_constant":
            symbol = next((item for item in symbols.constants if item.name == symbol_name), None)
            title = f"常量 · {symbol.display_name or '未设置中文名称'}" if symbol is not None else "常量"
            if symbol is not None:
                rows += [("中文名称", symbol.display_name or "未设置中文名称"),
                         ("英文名称", symbol.name),
                         ("分类", symbol.category or "未分类"),
                         ("常量类型", symbol.type or "未声明"),
                         ("常量值", symbol.value), ("说明", symbol.description)]
                extra = ""
            else:
                extra = "<p class='muted'>未找到该常量，可能支持库清单已更新。</p>"
        else:
            self.show_manifest(manifest)
            return
        code_labels = {
            "支持库 ID",
            "英文名称",
            "函数签名",
            "C++ 返回类型",
            "类型类别",
            "常量类型",
            "常量值",
        }
        self.browser.setHtml(
            f"<style>{self._theme_css()}</style>"
            f"<h1>{escape(title)}</h1>{self._table(rows, code_labels)}{extra}"
        )


class OutputPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("OutputPanel")
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tab_actions = QWidget()
        self.tab_actions.setObjectName("OutputTabActions")
        self.error_filters = QHBoxLayout(self.tab_actions)
        self.error_filters.setContentsMargins(4, 0, 4, 0)
        self.error_filters.setSpacing(2)
        self.error_filter_buttons: dict[str, QToolButton] = {}
        self.errors: DiagnosticListWidget
        filter_icons = {
            "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
            "warning": QStyle.StandardPixmap.SP_MessageBoxWarning,
            "message": QStyle.StandardPixmap.SP_MessageBoxInformation,
        }
        self.error_count = QLabel("错误 0 · 警告 0 · 消息 0")
        self.error_count.setObjectName("DiagnosticCount")
        self.error_count.setToolTip("当前错误列表中的诊断数量")
        self.error_filters.addWidget(self.error_count)
        for kind, label in (("error", "错误"), ("warning", "警告"), ("message", "消息")):
            button = QToolButton()
            button.setText(label)
            button.setIcon(QApplication.style().standardIcon(filter_icons[kind]))
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setObjectName(f"DiagnosticFilter_{kind}")
            button.setCheckable(True)
            button.setAutoRaise(True)
            button.setChecked(True)
            button.toggled.connect(lambda enabled, key=kind: self.errors.set_filter(key, enabled))
            self.error_filter_buttons[kind] = button
            self.error_filters.addWidget(button)
        for title in ("终端", "输出", "调用表", "变量表"):
            if title in {"调用表", "变量表"}:
                page = QTableWidget()
                configure_table(page, ["名称", "值", "备注"])
            else:
                page = DiagnosticTextEdit(timestamped=title == "输出")
                page.setObjectName("OutputLog")
                page.setReadOnly(True)
                page.setMaximumBlockCount(5000)
                page.setPlaceholderText("暂无记录")
            self.tabs.addTab(page, title)
        self.errors = DiagnosticListWidget()
        self.error_panel = QWidget()
        error_layout = QVBoxLayout(self.error_panel)
        error_layout.setContentsMargins(0, 0, 0, 0)
        error_layout.addWidget(self.errors)
        self.tabs.insertTab(0, self.error_panel, "错误列表")
        self.output = self._diagnostic_page(2)
        self.call_stack = self._table_page(3)
        self.variables = self._table_page(4)
        self.terminal = self._diagnostic_page(1)
        self.terminal.setObjectName("TerminalOutput")
        self.terminal.setPlaceholderText("终端暂无输出")
        self.breakpoints = BreakpointPanel()
        self.tabs.addTab(self.breakpoints, "断点")
        self.hints = self.tabs.widget(0)
        self.output.setPlainText("就绪。Ctrl+Shift+B 编译，Ctrl+Alt+F7 检查项目。\nF5 自动编译并启动调试；Ctrl+F5 运行已有程序。")
        for table in (self.call_stack, self.variables):
            table.setToolTip("调试适配器尚未接入，无运行时数据；不会用 AST 声明值模拟调试结果")
        self.clear_button = QToolButton()
        self.clear_button.setText("清空")
        self.clear_button.setObjectName("OutputClearButton")
        self.clear_button.setAutoRaise(True)
        self.clear_button.setToolTip("清空当前面板记录（不修改项目代码）")
        self.clear_button.clicked.connect(self.clear_current)
        self.error_filters.addWidget(self.clear_button)
        self.tabs.setCornerWidget(self.tab_actions, Qt.Corner.TopRightCorner)
        self.tabs.currentChanged.connect(self._update_clear_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.setMinimumHeight(110)
        self.errors.records_changed.connect(self._refresh_error_count)
        self._refresh_error_count()
        self._update_clear_button(self.tabs.currentIndex())

    def _diagnostic_page(self, index: int):
        page = self.tabs.widget(index)
        if not isinstance(page, (DiagnosticTextEdit, DiagnosticListWidget)):
            raise TypeError("输出页类型无效")
        return page

    def _refresh_error_count(self) -> None:
        counts = self.errors.counts()
        self.error_count.setText(f"错误 {counts['error']} · 警告 {counts['warning']} · 消息 {counts['message']}")

    def _table_page(self, index: int) -> QTableWidget:
        page = self.tabs.widget(index)
        if not isinstance(page, QTableWidget):
            raise TypeError("调试表格页类型无效")
        return page

    def show_tab(self, title: str) -> None:
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == title:
                self.tabs.setCurrentIndex(index)
                return

    def set_variable_rows(self, rows: list[tuple[str, str, str]]) -> None:
        self.variables.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.variables.setItem(row, column, QTableWidgetItem(value))

    def clear_execution_records(self) -> None:
        """清除一次编译或调试任务产生的全部运行记录。"""
        self.output.clear()
        self.terminal.clear()
        self.errors.clear()
        self.call_stack.setRowCount(0)
        self.variables.setRowCount(0)

    def clear_current(self) -> None:
        page = self.tabs.currentWidget()
        if page is self.breakpoints:
            return
        if page is self.error_panel:
            self.errors.clear()
            return
        if isinstance(page, (QPlainTextEdit, DiagnosticListWidget)):
            page.clear()
        elif isinstance(page, QTableWidget):
            page.setRowCount(0)

    def _update_clear_button(self, _index: int) -> None:
        current = self.tabs.currentWidget()
        is_errors = current is self.error_panel
        self.error_count.setVisible(is_errors)
        for button in self.error_filter_buttons.values():
            button.setVisible(is_errors)
        self.tab_actions.updateGeometry()
        is_breakpoints = current is self.breakpoints
        self.clear_button.setEnabled(not is_breakpoints)
        self.clear_button.setToolTip("请通过“调试 → 删除所有断点”清除断点" if is_breakpoints
                                    else "清空当前面板记录（不修改项目代码）")
