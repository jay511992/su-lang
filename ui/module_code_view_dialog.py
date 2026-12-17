"""按需显示模块结构和只读源码。"""

from collections.abc import Callable, Sequence
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QSplitter,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from model import project_metadata
from model.ast import Assembly, Constant, ModuleReference, Program, TypeDefinition
from model.data_types import type_label
from model.editor_settings import EditorSettings
from model.editor_symbols import collect_editor_symbols
from modules.manifest import ModuleManifest
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from storage.source_identity import visible_value
from ui.code_table_view import ReferenceTableTabs, dll_directory_rows
from ui.structured_editor import StructuredCodeEditor
from ui.table_code_editor import TableCodeEditor
from ui.table_models import TABLE_COLUMNS
from ui.tree_widgets import ConnectableTreeWidget

DeclarationTable = tuple[str, tuple[str, ...], list[tuple[object, ...]]]


class ModuleCodeViewDialog(QDialog):
    def __init__(self, program: Program, references: Sequence[ModuleReference],
                 manifest_for: Callable[[ModuleReference], ModuleManifest | None],
                 syntax_registry: SyntaxRegistry, editor_settings: EditorSettings, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("模块查看")
        self.resize(1000, 680)
        self._program = program
        self._manifest_for = manifest_for
        self._editor_settings = replace(
            editor_settings, show_line_numbers=False, show_breakpoint_gutter=False, show_fold_markers=False,
        )
        self._syntax_registry = syntax_registry
        self._modules: dict[str, QTreeWidgetItem] = {}
        self._module_statistics: dict[str, dict[str, int]] = {}
        self._previews: list[tuple[str, Callable[[], str] | None]] = []
        self._structured_items: dict[int, tuple[Assembly, str]] = {}
        self._structured: StructuredCodeEditor | None = None
        self._declarations: dict[int, Callable[[], tuple[DeclarationTable, ...]]] = {}

        self.tree = ConnectableTreeWidget()
        self.tree.setAccessibleName("模块结构")
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMinimumWidth(220)
        self.tree.setExpandsOnDoubleClick(False)
        self._views = QStackedWidget()
        self._header = QLabel()
        self._header.setTextFormat(Qt.TextFormat.PlainText)
        self._header.setWordWrap(True)
        self._message = QLabel("选择左侧子项查看代码表格")
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message.setWordWrap(True)
        self._views.addWidget(self._message)
        self.tables = ReferenceTableTabs()
        self.tables.setAccessibleName("模块代码表格")
        self._views.addWidget(self.tables)
        self.tree.currentItemChanged.connect(self._show_item)
        self.tree.itemExpanded.connect(self._expand_module)
        self.tree.itemExpanded.connect(self._expand_assembly)
        self.tree.itemActivated.connect(self._activate_item)
        for reference in references:
            item = QTreeWidgetItem([visible_value(reference.name).strip()])
            self.tree.set_node_icon(item, "modules_root", muted=not reference.enabled)
            item.setData(0, Qt.ItemDataRole.UserRole, reference)
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            self.tree.addTopLevelItem(item)
            self._modules[reference.id] = item
        if not references:
            self._message.setText("当前项目没有模块")

        splitter = QSplitter()
        splitter.addWidget(self.tree)
        details = QWidget()
        detail_layout = QVBoxLayout(details)
        detail_layout.addWidget(self._header)
        detail_layout.addWidget(self._views, 1)
        splitter.addWidget(details)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 740])
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)

    def open_reference(self, reference_id: str) -> None:
        module = self._modules.get(reference_id)
        if module is not None:
            module.setExpanded(True)
            self.tree.setCurrentItem(module)

    def _activate_item(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.parent() is None or item.childCount() or (
            item.childIndicatorPolicy() == QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
        ):
            item.setExpanded(not item.isExpanded())

    def _owned_ids(self, key: str, module_id: str) -> set[str]:
        mapping = self._program.metadata.get(key)
        values = mapping.get(module_id) if isinstance(mapping, dict) else None
        return {value for value in values if isinstance(value, str)} if isinstance(values, list) else set()

    def _expand_module(self, item: QTreeWidgetItem) -> None:
        reference = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(reference, ModuleReference) or item.childCount():
            return
        item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicatorWhenChildless)
        assembly_ids = self._owned_ids(project_metadata.KEY_MODULE_ASSEMBLY_IDS, reference.module_id)
        constant_ids = self._owned_ids(project_metadata.KEY_MODULE_CONSTANT_IDS, reference.module_id)
        type_ids = self._owned_ids(project_metadata.KEY_MODULE_TYPE_IDS, reference.module_id)
        statistics = dict.fromkeys(("程序集", "类", "函数", "常量", "数据类型", "DLL命令"), 0)
        self._module_statistics[reference.id] = statistics
        for assembly in self._program.assemblies:
            if assembly.id not in assembly_ids:
                continue
            statistics["类" if assembly.is_class else "程序集"] += 1
            statistics["函数"] += len(assembly.subroutines)
            assembly_item = self._add_preview(item, visible_value(assembly.name), icon="class" if assembly.is_class else "assembly")
            preview = assembly_item.data(0, Qt.ItemDataRole.UserRole)
            self._structured_items[preview] = (assembly, "")
            if assembly.subroutines:
                assembly_item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        constants = [entry for entry in self._program.constants if entry.id in constant_ids]
        statistics["常量"] = len(constants)
        if constants:
            constant_item = self._add_preview(item, "常量", icon="constant")
            self._declarations[constant_item.data(0, Qt.ItemDataRole.UserRole)] = partial(self._constant_tables, constants)
        types = [
            entry for assembly in self._program.assemblies
            for entry in assembly.type_definitions if entry.id in type_ids
        ] if type_ids else []
        statistics["数据类型"] = len(types)
        if types:
            type_group = QTreeWidgetItem(item, ["数据类型"])
            self.tree.set_node_icon(type_group, "types_root")
            for definition in types:
                type_item = self._add_preview(type_group, visible_value(definition.name),
                                              icon="class" if definition.kind == "class" else "type_definition")
                self._declarations[type_item.data(0, Qt.ItemDataRole.UserRole)] = partial(
                    self._type_tables, definition,
                )
        dll_names = self._owned_ids(project_metadata.KEY_MODULE_DLL_NAMES, reference.module_id)
        statistics["DLL命令"] = len(dll_names)
        if dll_names:
            dll_item = self._add_preview(item, "DLL命令", icon="dll_commands_root")
            self._declarations[dll_item.data(0, Qt.ItemDataRole.UserRole)] = partial(self._dll_tables, dll_names)
        if item.childCount() == 0:
            manifest = self._manifest_for(reference)
            if manifest is not None:
                files = dict.fromkeys((*manifest.headers, *manifest.sources))
                statistics["文件"] = len(files)
                for file in files:
                    language = "sulang" if Path(file).suffix.casefold() == ".su" else "cpp"
                    self._add_preview(item, file, partial(self._read_manifest_file, manifest, file), language)
                if manifest.library_dirs or manifest.libraries or manifest.runtime_files:
                    dll_item = self._add_preview(item, "DLL目录", icon="library")
                    self._declarations[dll_item.data(0, Qt.ItemDataRole.UserRole)] = partial(
                        self._dll_directory, manifest,
                    )
        if item.childCount() == 0:
            self._add_preview(item, "无可查看的源码", lambda: "", icon="syntax_hidden")

    def _expand_assembly(self, item: QTreeWidgetItem) -> None:
        preview = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(preview, int) or item.childCount():
            return
        structured = self._structured_items.get(preview)
        if structured is None or structured[1]:
            return
        assembly = structured[0]
        for routine in assembly.subroutines:
            child = self._add_preview(item, visible_value(routine.name), icon="subroutine")
            self._structured_items[child.data(0, Qt.ItemDataRole.UserRole)] = (assembly, routine.id)

    @staticmethod
    def _declaration_table(title: str, section: str, rows: Sequence[object]) -> DeclarationTable:
        columns = TABLE_COLUMNS[section]

        def value(row: object, field: str, kind: str) -> str:
            raw = getattr(row, field)
            if kind == "type":
                return type_label(raw)
            if kind == "bool":
                return "是" if raw else ""
            return visible_value(raw)

        data: list[tuple[object, ...]] = [tuple(value(row, col.field, col.kind) for col in columns) for row in rows]
        return title, tuple(col.title for col in columns), data

    def _constant_tables(self, constants: Sequence[Constant]) -> tuple[DeclarationTable, ...]:
        return (self._declaration_table("常量", "constants", constants),)

    def _type_tables(self, definition: TypeDefinition) -> tuple[DeclarationTable, ...]:
        return (
            self._declaration_table("数据类型", "type_definitions", [definition]),
            self._declaration_table("成员", "members", definition.members),
        )

    @staticmethod
    def _dll_directory(manifest: ModuleManifest) -> tuple[DeclarationTable, ...]:
        rows: list[tuple[object, ...]] = list(dll_directory_rows(manifest))
        return (("DLL目录", ("类别", "名称或路径"), rows),)

    def _dll_tables(self, names: set[str]) -> tuple[DeclarationTable, ...]:
        keys = {name.casefold() for name in names}
        commands = self._program.metadata.get(project_metadata.KEY_DLL_COMMANDS, [])
        rows: list[tuple[object, ...]] = [
            tuple(command.get(key, "") for key in ("name", "return_type", "library", "function"))
            for command in commands if isinstance(command, dict) and str(command.get("name", "")).casefold() in keys
        ] if isinstance(commands, list) else []
        return (("DLL命令", ("命令名", "返回值类型", "DLL", "入口"), rows),)

    @staticmethod
    def _read_manifest_file(manifest: ModuleManifest, file: str) -> str:
        return manifest.resolve(file).read_text(encoding="utf-8-sig")

    def _add_preview(self, parent: QTreeWidgetItem, label: str, read: Callable[[], str] | None = None,
                     language: str = "sulang", *, icon: str = "code_file") -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [label])
        self.tree.set_node_icon(item, icon)
        item.setData(0, Qt.ItemDataRole.UserRole, len(self._previews))
        self._previews.append((language, read))
        return item

    def _show_item(self, item: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None) -> None:
        if item is None:
            return
        if self._structured is not None:
            self._structured.stop_timers()
            self._views.removeWidget(self._structured)
            self._structured.deleteLater()
            self._structured = None
        self.tables.clear_tables()
        path = [item.text(0)]
        parent = item.parent()
        while parent is not None:
            path.append(parent.text(0))
            parent = parent.parent()
        self._header.setText(" / ".join(reversed(path)))
        self._message.setText("选择左侧子项查看代码表格")
        self._views.setCurrentWidget(self._message)
        preview = item.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(preview, int):
            if isinstance(preview, ModuleReference):
                info = "    ".join(value for value in (preview.module_version, preview.path, preview.remark) if value)
                if info:
                    self._header.setText(f"{self._header.text()}\n{info}")
                self._show_statistics(self._module_statistics.get(preview.id, {}))
            elif item.childCount():
                self._show_statistics({"子项": item.childCount()})
            return
        structured = self._structured_items.get(preview)
        if structured is not None:
            if structured[1]:
                self._show_structured(*structured)
            else:
                assembly = structured[0]
                self._header.setText(f"{self._header.text()}\n{visible_value(assembly.remark)}".rstrip())
                self._show_statistics({
                    "方法" if assembly.is_class else "函数": len(assembly.subroutines),
                    "成员变量" if assembly.is_class else "程序集变量": len(assembly.assembly_variables),
                })
            return
        declarations = self._declarations.get(preview)
        if declarations is not None:
            for title, columns, rows in declarations():
                self.tables.add_table(title, columns, rows, self._editor_settings, syntax_registry=self._syntax_registry)
            self._views.setCurrentWidget(self.tables)
            return
        language, read = self._previews[preview]
        if read is None:
            return
        try:
            text = read()
        except (OSError, ValueError) as error:
            self._message.setText(f"无法读取源码：{error}")
            self._views.setCurrentWidget(self._message)
            return
        if not text:
            self._message.setText("无可查看的源码")
            self._views.setCurrentWidget(self._message)
            return
        registry = self._syntax_registry if language == "sulang" else None
        editor = TableCodeEditor(registry, embedded=False, language=language)
        editor.setReadOnly(True)
        settings = self._editor_settings
        editor.apply_editor_settings(settings)
        editor.set_selection_colors(settings.table_selection_background, settings.table_selection_foreground)
        editor.setPlainText(text)
        self.tables.addTab(editor, "代码")
        self._views.setCurrentWidget(self.tables)

    def _show_statistics(self, statistics: dict[str, int]) -> None:
        if statistics:
            summary = "    ".join(f"{label} {count} 项" for label, count in statistics.items())
            self._header.setText(f"{self._header.text()}\n统计：{summary}")

    def _show_structured(self, assembly: Assembly, routine_id: str) -> None:
        """用代码编辑器的表格布局呈现模块程序集，预览使用独立文档。"""
        routine = next(item for item in assembly.subroutines if item.id == routine_id)
        if routine.remark:
            self._header.setText(f"{self._header.text()}\n{routine.remark}")
        selected_assembly = deepcopy(replace(assembly, subroutines=[routine]))
        document = ProjectDocument(Program(name=self._program.name, assemblies=[selected_assembly]))
        preview = StructuredCodeEditor(
            document, assembly.id, self, self._syntax_registry,
            self._editor_settings,
            active_subroutine_id=routine_id, lazy_routines=True, read_only=True,
        )
        preview.set_completion_provider(
            lambda node_id: (collect_editor_symbols(self._program, routine_ids=[node_id]), ())
        )
        self._structured = preview
        self._views.addWidget(preview)
        self._views.setCurrentWidget(preview)
