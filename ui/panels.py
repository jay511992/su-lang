from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QStyle,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from model.ast import Program


NODE_ROLE = Qt.ItemDataRole.UserRole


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

    def __init__(self):
        super().__init__()
        self.setObjectName("WorkspacePanel")
        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.tabs.setDocumentMode(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(16)
        self.tree.setAccessibleName("程序结构树")
        self.tree.currentItemChanged.connect(self._select_node)
        self.tree.itemActivated.connect(lambda item, column: self._select_node(item, None))
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选程序结构…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter_tree)
        folder_page = QWidget()
        folder_layout = QVBoxLayout(folder_page)
        folder_layout.setContentsMargins(6, 6, 6, 0)
        folder_layout.setSpacing(6)
        folder_layout.addWidget(self.search)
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
        self.setMinimumWidth(170)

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

    def refresh(self, program: Program) -> None:
        expanded = {
            tuple(item.data(0, NODE_ROLE)): item.isExpanded()
            for item in walk_tree(self.tree) if item.data(0, NODE_ROLE)
        }
        selected = self.tree.currentItem()
        selected_data = selected.data(0, NODE_ROLE) if selected else None
        with QSignalBlocker(self.tree):
            self.tree.clear()
            root = self._item(program.name, "program", program.id)
            self.tree.addTopLevelItem(root)
            program.ensure_code_files()
            source_root = self._item("代码文件", "sources_root", program.id, root)
            for code_file in program.code_files:
                file_item = self._item(f"{code_file.name}  [{code_file.relative_path}]", "code_file", code_file.id, source_root)
                for assembly_id in code_file.assembly_ids:
                    assembly = next((node for node in program.assemblies if node.id == assembly_id), None)
                    if assembly is None:
                        continue
                    assembly_item = self._item(assembly.name, "assembly", assembly.id, file_item)
                    globals_item = self._item("全局变量", "globals", assembly.id, assembly_item)
                    for variable in assembly.global_variables:
                        self._item(variable.name, "global_variable", variable.id, globals_item)
                    types_item = self._item("数据类型", "types", assembly.id, assembly_item)
                    for definition in assembly.type_definitions:
                        type_item = self._item(definition.name, "type_definition", definition.id, types_item)
                        for member in definition.members:
                            self._item(member.name, "type_member", member.id, type_item)
                    routines_item = self._item("子程序", "subroutines", assembly.id, assembly_item)
                    for subroutine in assembly.subroutines:
                        routine_item = self._item(subroutine.name, "subroutine", subroutine.id, routines_item)
                        for parameter in subroutine.parameters:
                            self._item(parameter.name, "parameter", parameter.id, routine_item)
                        for variable in subroutine.variables:
                            self._item(variable.name, "variable", variable.id, routine_item)
                for embed in code_file.cpp_embeds:
                    self._item(f"{embed.name}  [C++]", "cpp_embed", embed.id, file_item)

            references_root = self._item("模块引用", "references_root", program.id, root)
            for reference in program.module_references:
                suffix = "已启用" if reference.enabled else "已禁用"
                self._item(f"{reference.name}  [{suffix}]", "module_reference", reference.id, references_root)
            native_root = self._item("C++ 嵌入", "cpp_root", program.id, root)
            for code_file in program.code_files:
                if not code_file.cpp_embeds:
                    continue
                file_item = self._item(code_file.name, "cpp_file", code_file.id, native_root)
                for embed in code_file.cpp_embeds:
                    self._item(embed.name, "cpp_embed", embed.id, file_item)
            generated_root = self._item("生成文件", "generated_root", program.id, root)
            self._item("C++ 工程（generated/cpp）", "generated_cpp", program.id, generated_root)
            build_root = self._item("构建配置", "build_root", program.id, root)
            self._item("Debug | x64 | CMake", "build_config", program.id, build_root)
            for item in walk_tree(self.tree):
                data = item.data(0, NODE_ROLE)
                item.setExpanded(expanded.get(tuple(data), data[0] != "subroutine"))
                if data == selected_data:
                    self.tree.setCurrentItem(item)
        self.filter_tree(self.search.text())

    def _item(self, name: str, kind: str, node_id: str, parent=None) -> QTreeWidgetItem:
        item = QTreeWidgetItem([name])
        item.setData(0, NODE_ROLE, (kind, node_id))
        item.setToolTip(0, name)
        icon = QStyle.StandardPixmap.SP_DirIcon if kind in {
            "program", "code_file", "assembly", "globals", "types", "subroutines",
            "sources_root", "references_root", "cpp_root", "cpp_file", "generated_root", "build_root"
        } else QStyle.StandardPixmap.SP_FileIcon
        item.setIcon(0, self.style().standardIcon(icon))
        if parent is not None:
            parent.addChild(item)
        return item

    def select_node(self, kind: str, node_id: str) -> None:
        with QSignalBlocker(self.tree):
            for item in walk_tree(self.tree):
                if item.data(0, NODE_ROLE) == (kind, node_id):
                    self.tree.setCurrentItem(item)
                    self.tree.scrollToItem(item)
                    return

    def filter_tree(self, text: str) -> None:
        query = text.strip().casefold()

        def apply_filter(item: QTreeWidgetItem, parent_matches: bool = False) -> bool:
            matches = parent_matches or not query or query in item.text(0).casefold()
            child_matches = [apply_filter(item.child(index), matches) for index in range(item.childCount())]
            visible = matches or any(child_matches)
            item.setHidden(not visible)
            if query and any(child_matches):
                item.setExpanded(True)
            return visible

        for index in range(self.tree.topLevelItemCount()):
            apply_filter(self.tree.topLevelItem(index))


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
        if kind == "program":
            self.display("项目", [("名称", program.name), ("代码文件", len(program.code_files)),
                                  ("程序集", len(program.assemblies)), ("子程序", len(list(program.all_subroutines()))),
                                  ("版本", program.schema_version)])
            return
        if kind in {"sources_root", "references_root", "cpp_root", "generated_root", "build_root"}:
            labels = {
                "sources_root": ("代码文件", [("数量", len(program.code_files)), ("格式", "纯文本 .e"), ("编辑方式", "表格 / 源码")]),
                "references_root": ("模块引用", [("数量", len(program.module_references)), ("用途", "C++ include / link / project")]),
                "cpp_root": ("C++ 嵌入", [("数量", sum(len(item.cpp_embeds) for item in program.code_files)), ("保存位置", ".e 文件源码区块")]),
                "generated_root": ("生成文件", [("目录", "generated/cpp"), ("生成器", "EIDE C++ Generator")]),
                "build_root": ("构建配置", [("配置", "Debug"), ("平台", "x64"), ("后端", "CMake")]),
            }
            title, rows = labels[kind]
            self.display(title, rows)
            return
        if kind == "code_file":
            code_file = program.find_code_file(node_id)
            if code_file is not None:
                assemblies = [assembly.name for assembly in program.assemblies if assembly.id in code_file.assembly_ids]
                self.display("代码文件", [("名称", code_file.name), ("相对路径", code_file.relative_path),
                                           ("程序集", ", ".join(assemblies)), ("程序集数量", len(assemblies)),
                                           ("C++ 嵌入", len(code_file.cpp_embeds)), ("源码权威", ".e 纯文本")])
                return
        if kind == "module_reference":
            reference = next((item for item in program.module_references if item.id == node_id), None)
            if reference is not None:
                self.display("模块引用", [("名称", reference.name), ("类型", reference.kind), ("路径", reference.path),
                                           ("启用", "是" if reference.enabled else "否"),
                                           ("头文件目录", len(reference.include_dirs)), ("库目录", len(reference.library_dirs)),
                                           ("链接库", ", ".join(reference.libraries)), ("备注", reference.remark)])
                return
        if kind == "cpp_embed":
            for code_file in program.code_files:
                embed = next((item for item in code_file.cpp_embeds if item.id == node_id), None)
                if embed is not None:
                    self.display("C++ 嵌入", [("名称", embed.name), ("代码文件", code_file.name),
                                               ("模式", "内嵌源码" if embed.mode == "inline" else "外部文件"),
                                               ("路径", embed.path or "（内嵌）"), ("语言", embed.language),
                                               ("编译参与", "是" if embed.enabled else "否"),
                                               ("代码行数", len(embed.content.splitlines()))])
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
                page = QPlainTextEdit()
                page.setReadOnly(True)
                page.setMaximumBlockCount(5000)
                page.setPlaceholderText("暂无记录")
            self.tabs.addTab(page, title)
        self.errors = self.tabs.widget(0)
        self.output = self.tabs.widget(1)
        self.build_log = self.tabs.widget(2)
        self.conversion_report = self.tabs.widget(3)
        self.hints = self.tabs.widget(0)
        self.hints.setPlainText("就绪。双击解决方案中的代码文件或子程序可打开编辑页。\nF5 检查项目，Ctrl+F5 生成 C++ 工程。")
        self.clear_button = QToolButton()
        self.clear_button.setText("清空")
        self.clear_button.setToolTip("清空当前面板记录（不修改项目代码）")
        self.clear_button.clicked.connect(self.clear_current)
        self.tabs.setCornerWidget(self.clear_button, Qt.Corner.TopRightCorner)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)
        self.setMinimumHeight(110)

    def clear_current(self) -> None:
        page = self.tabs.currentWidget()
        if isinstance(page, QPlainTextEdit):
            page.clear()
        elif isinstance(page, QTableWidget):
            page.setRowCount(0)
