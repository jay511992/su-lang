from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QInputDialog,
    QMessageBox,
    QWidget,
)

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, Subroutine
from model.class_symbols import class_for_type
from model.declarations import named_declarations
from model.editor_settings import EditorSettings
from model.editor_symbols import collect_editor_symbols
from model.window_form import BUNDLED_COMPONENT_MODULE_ID, component_definitions
from modules.code_punctuation import empty_call_completion
from modules.pinyin import search_keys
from modules.symbols import LibraryConstant, LibraryFunction, LibraryType
from modules.syntax_registry import SyntaxRegistry
from state.document import ProjectDocument
from storage.source_identity import visible_value
from storage.source_serializer import SourceSerializer
from ui.class_completion import class_completion_entries
from ui.code_editor import CodeEditor
from ui.completion import PROJECT_CONSTANT_CATEGORY, PROJECT_RESOURCE_CATEGORY
from ui.structured_editor import StructuredCodeEditor
from ui.table_code_page import TableCodePage
from ui.table_view import StructureTableView

# 无父对象的线程必须活到执行结束，页面关闭只废弃结果，不销毁运行中的线程。
_SOURCE_PREVIEW_WORKERS: set[QThread] = set()


class _CppPreviewWorker(QThread):
    """在后台生成大型代码页的 C++ 预览，避免阻塞界面线程。"""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        program,
        code_file_id: str,
        project_root: Path,
        generated_root: Path,
        body_drafts: tuple[tuple[str, str], ...] = (),
    ) -> None:
        super().__init__()
        self.program = program
        self.code_file_id = str(code_file_id)
        self.project_root = project_root
        self.generated_root = generated_root
        self.body_drafts = body_drafts

    def run(self) -> None:
        """在线程中生成 C++ 文本，只通过信号向界面线程返回结果。"""
        try:
            if self.body_drafts:
                serializer = SourceSerializer()
                for subroutine_id, source in self.body_drafts:
                    found = self.program.find_subroutine(subroutine_id)
                    if found is not None:
                        normalized = serializer.normalize_table_flow_source(source)
                        found[1].statements = serializer.deserialize_statements(normalized)
            generator = CppGenerator()
            try:
                generated = generator.generate_code_file(
                    self.program,
                    self.code_file_id,
                    self.project_root,
                    self.generated_root,
                    include_source_mappings=False,
                )
            except TypeError as error:
                # 兼容外部扩展替换的旧版四参数生成器。
                if "include_source_mappings" not in str(error):
                    raise
                generated = generator.generate_code_file(
                    self.program,
                    self.code_file_id,
                    self.project_root,
                    self.generated_root,
                )
        except Exception as error:  # noqa: BLE001 - 线程边界统一转换为界面信号
            self.failed.emit(str(error))
        else:
            self.completed.emit(generated.content)


class _SourcePreviewWorker(QThread):
    """后台生成易源码文本；线程只处理不可变的程序字典。"""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, program_data: dict, code_file_id: str) -> None:
        super().__init__()
        self.program_data = program_data
        self.code_file_id = str(code_file_id)
        self.generation = 0
        self.program_identity = 0

    def run(self) -> None:
        try:
            from model.ast import Program

            program = Program.from_dict(self.program_data)
            source = SourceSerializer().serialize_code_file(program, self.code_file_id)
        except Exception as error:  # noqa: BLE001 - 线程边界统一转换为界面信号
            self.failed.emit(str(error))
        else:
            self.completed.emit(source)


class CodePage(TableCodePage):
    call_clicked = Signal(object)
    # 生成器会按语句解析流程、表达式和支持库映射。小文件保留同步路径，
    # 大文件放入后台线程，避免普通项目测试和小页面出现异步时序变化。
    _CPP_PREVIEW_ASYNC_STATEMENT_THRESHOLD = 120

    @staticmethod
    def _parameter_completion_text(parameter) -> str:
        """生成候选悬停信息中的参数行。"""
        name = str(getattr(parameter, "display_name", "") or "参数")
        type_name = str(getattr(parameter, "display_type", "") or getattr(parameter, "type", "") or getattr(parameter, "type_name", "") or "未指定类型")
        description = str(getattr(parameter, "description", "") or getattr(parameter, "remark", "") or "").strip()
        flags = []
        if getattr(parameter, "is_by_ref", False):
            flags.append("引用")
        if getattr(parameter, "is_array", False):
            flags.append("数组")
        suffix = f"（{'、'.join(flags)}）" if flags else ""
        line = f"  {name}: {type_name}{suffix}"
        if description:
            line += f"；{description}"
        return line

    @classmethod
    def _function_completion_description(cls, function, library_name: str = "支持库") -> str:
        """生成支持库函数候选的多行悬停说明。"""
        display_name = str(function.display_name or function.name)
        return_type = str(function.return_display_type or function.return_type or "无返回值")
        lines = [
            display_name,
            f"所属支持库：{library_name}",
            f"返回值：{function.return_display_name or '结果'} · {return_type}",
        ]
        if function.parameters:
            lines.append("参数：")
            lines.extend(cls._parameter_completion_text(item) for item in function.parameters)
        description = str(function.description or function.remark or "").strip()
        if description:
            lines.append(f"说明：{description}")
        return "\n".join(lines)

    @classmethod
    def _type_completion_description(cls, type_definition, library_name: str = "支持库") -> str:
        """生成支持库类型候选的多行悬停说明。"""
        display_name = str(type_definition.display_name or type_definition.name)
        lines = [
            display_name,
            f"所属支持库：{library_name}",
            f"类型类别：{type_definition.kind or '类型'}",
        ]
        if type_definition.members:
            lines.append("成员：")
            lines.extend(cls._parameter_completion_text(item) for item in type_definition.members)
        if type_definition.description:
            lines.append(f"说明：{type_definition.description}")
        return "\n".join(lines)

    @staticmethod
    def _constant_completion_description(constant, library_name: str = "支持库") -> str:
        """生成支持库常量候选的多行悬停说明。"""
        display_name = str(constant.display_name or constant.name)
        lines = [display_name, f"所属支持库：{library_name}"]
        if constant.type:
            lines.append(f"类型：{constant.type}")
        if constant.value:
            lines.append(f"值：{constant.value}")
        if constant.description:
            lines.append(f"说明：{constant.description}")
        return "\n".join(lines)

    def __init__(self, document: ProjectDocument, node_id: str,
                 syntax_registry: SyntaxRegistry | None = None,
                 editor_settings: EditorSettings | None = None, *,
                 parent=None, defer_source_load: bool = False):
        document.program.ensure_code_files()
        found = document.program.find_subroutine(node_id)
        code_file = document.program.find_code_file(node_id) or document.code_file_for_node(node_id)
        assembly: Assembly | None
        if found:
            assembly = found[0]
        elif code_file is not None:
            assembly = next((node for node in document.program.assemblies if node.id in code_file.assembly_ids), None)
        else:
            assembly = next((node for node in document.program.assemblies if node.id == node_id), None)
        if assembly is None:
            raise KeyError(f"找不到代码页：{node_id}")
        if code_file is None:
            code_file = document.program.code_file_for_assembly(assembly.id)
        if code_file is None or code_file.file_kind != "code":
            raise ValueError("函数布局只支持普通代码文件")
        super().__init__(
            document, code_file.id, parent,
            syntax_registry=syntax_registry, editor_settings=editor_settings,
            defer_source_load=defer_source_load,
        )
        self.assembly_id = assembly.id
        self.subroutine_id = found[1].id if found else (assembly.subroutines[0].id if assembly.subroutines else "")
        self._cpp_source_generation = 0
        self._cpp_preview_workers: set[_CppPreviewWorker] = set()
        self._cpp_preview_running_generation: int | None = None
        self._source_generation = 0
        self._source_cache_generation = -1 if self._source_deferred else 0
        self._source_cache = self.source_baseline
        self._source_cache_program = 0 if self._source_deferred else id(document.program)
        self._source_preview_stale = self._source_deferred
        self._source_preview_worker: _SourcePreviewWorker | None = None
        self._source_preview_closed = False
        self._source_preview_timer = QTimer(self)
        self._source_preview_timer.setSingleShot(True)
        self._source_preview_timer.setInterval(400)
        self._source_preview_timer.timeout.connect(self._schedule_source_preview)
        self._structure_change_timer = QTimer(self)
        self._structure_change_timer.setSingleShot(True)
        self._structure_change_timer.timeout.connect(self._emit_structure_changed)
        self._navigation_refresh_timer = QTimer(self)
        self._navigation_refresh_timer.setSingleShot(True)
        self._navigation_refresh_timer.timeout.connect(self.refresh_navigation)
        self._completion_source_key: tuple | None = None
        self._source_class_scope: str | None = None
        self._breakpoint_lines: set[int] = set()
        self._saved_assembly = assembly.to_dict()
        self._saved_source = self.source_baseline
        # 声明区保留表格；子程序正文使用普通代码编辑器。
        self.setObjectName("CodePage")
        self.structured = StructuredCodeEditor(
            document,
            assembly.id,
            self,
            self.syntax_registry,
            self.editor_settings,
            source_file_id=self.code_file_id,
            active_subroutine_id=self.subroutine_id,
            lazy_routines=True,
            sections=self.profile.sections,
        )
        self._install_content(self.structured)
        self.source_editor.textChanged.connect(self._source_draft_changed)
        self.source_editor.breakpoint_requested.connect(self._breakpoint_requested)
        self.source_editor.call_clicked.connect(self.call_clicked)
        self.structured.document_changed.connect(self._on_structure_changed)
        self.structured.draft_changed.connect(self._structured_draft_changed)
        self.structured.validation_failed.connect(self.show_error)
        self.structured.node_selected.connect(self.selection_changed)
        self.structured.cursor_changed.connect(self.cursor_changed)
        self.structured.active_changed.connect(self._active_changed)
        self.structured.history_requested.connect(self.history_requested)
        self.structured.breakpoint_requested.connect(self._body_breakpoint_requested)
        self.structured.call_clicked.connect(self.call_clicked)
        self.refresh_navigation()
        self._refresh_completion_words()

    def _syntax_registry_changed(self) -> None:
        self._completion_source_key = None
        self._refresh_completion_words()

    def _table_settings_targets(self) -> list[QWidget]:
        return [self.structured]

    def _refresh_completion_words(self) -> None:
        """从文档收集补全候选词，并同步项目符号的分类高亮。"""
        # 导航下拉框会在光标移动、表格选中等高频路径触发刷新。只有
        # 程序符号集合实际变化时才重建补全模型，避免反复解析头文件。
        symbol_key = tuple(
            (assembly.id, visible_value(assembly.name), assembly.is_class,
             tuple((item.id, visible_value(item.name), item.type.name, item.type.qualified_name, item.remark) for item in assembly.global_variables),
             tuple((item.id, visible_value(item.name), item.type.name, item.type.qualified_name, item.remark) for item in assembly.assembly_variables),
             tuple(
                 (
                     item.id,
                     visible_value(item.name),
                     tuple((member.id, visible_value(member.name)) for member in item.members),
                 )
                 for item in assembly.type_definitions
             ),
             tuple((routine.id, visible_value(routine.name), routine.return_type.name, routine.remark,
                    tuple((item.id, visible_value(item.name), item.type.name, item.type.qualified_name, item.remark, item.is_array, item.is_by_ref) for item in routine.parameters),
                    tuple((item.id, visible_value(item.name), item.type.name, item.type.qualified_name, item.is_array) for item in routine.variables))
                   for routine in assembly.subroutines))
            for assembly in self.document.program.assemblies
        ), tuple(
            (item.id, visible_value(item.name), str(item.resource_id))
            for item in self.document.program.resources
        )
        completion_key = (id(self.syntax_registry), symbol_key,
                          tuple((item.id, item.enabled, item.path, tuple(item.headers),
                                 tuple(item.module_capabilities))
                                for item in self.document.program.module_references))
        if completion_key == self._completion_source_key:
            return
        self._completion_source_key = completion_key
        code_file = (
            self.document.program.find_code_file(self.code_file_id)
            if self.code_file_id
            else None
        )
        assembly_ids = set(code_file.assembly_ids) if code_file is not None else {self.assembly_id}
        source_routine_ids = {
            routine.id
            for assembly in self.document.program.assemblies
            if assembly.id in assembly_ids
            for routine in assembly.subroutines
        }
        source_symbols = collect_editor_symbols(
            self.document.program,
            routine_ids=source_routine_ids,
        )
        # 支持库符号：从模块引用的头文件解析
        header_functions: dict[str, LibraryFunction] = {}
        header_types: dict[str, LibraryType] = {}
        header_constants: dict[str, LibraryConstant] = {}
        for reference in self.document.program.module_references:
            if not reference.enabled or not reference.headers:
                continue
            requires_public_name = bool(
                reference.module_component_mode
                or "development_sdk" in {
                    capability.casefold()
                    for capability in reference.module_capabilities
                }
            )
            from modules.header_parser import HeaderParser
            parser = HeaderParser()
            for header in reference.headers:
                from pathlib import Path
                header_path = Path(header)
                if not header_path.is_absolute() and reference.path:
                    header_path = Path(reference.path) / header_path
                if header_path.is_file():
                    try:
                        symbols = parser.parse_file(header_path)
                        for symbol in symbols.functions:
                            if requires_public_name and not symbol.display_name:
                                continue
                            for name in (symbol.name, symbol.display_name):
                                if name:
                                    header_functions.setdefault(name, symbol)
                        for type_symbol in symbols.types:
                            if requires_public_name and not type_symbol.display_name:
                                continue
                            for name in (type_symbol.name, type_symbol.display_name):
                                if name:
                                    header_types.setdefault(name, type_symbol)
                        for constant_symbol in symbols.constants:
                            if requires_public_name and not constant_symbol.display_name:
                                continue
                            for name in (constant_symbol.name, constant_symbol.display_name):
                                if name:
                                    header_constants.setdefault(name, constant_symbol)
                    except (OSError, ValueError):
                        pass
        external_symbols = {
            "library_functions": tuple(sorted(header_functions, key=str.casefold)),
            "library_types": tuple(sorted(header_types, key=str.casefold)),
            "constants": tuple(sorted(header_constants, key=str.casefold)),
        }
        self.source_editor.set_project_symbols(replace(source_symbols, **external_symbols))
        source_entries = list(self.syntax_registry.completion_entries())
        table_entries = list(
            self.syntax_registry.completion_entries(flow_source_prefix=False)
        )
        source_project_entries = self._symbol_completion_entries(
            source_symbols,
            program=self.document.program,
        )
        header_entries = self._header_completion_entries(
            header_functions,
            header_types,
            header_constants,
            registry=self.syntax_registry,
        )
        component_entries = self._component_completion_entries()
        # 项目函数和类型对所有正文相同，仅生成一次；每个函数只追加局部作用域。
        shared_project_entries = self._symbol_completion_entries(
            replace(source_symbols, parameters=(), local_variables=()),
            program=self.document.program,
        )
        routine_entries: dict[str, tuple] = {}

        def completion_for_routine(routine_id: str) -> tuple:
            # 大型代码文件只创建已显示函数的补全数据。共享项目候选
            # 保持同一份，参数与局部变量在函数首次打开时才补充。
            cached = routine_entries.get(routine_id)
            if cached is not None:
                return cached
            symbols = collect_editor_symbols(
                self.document.program,
                routine_ids=(routine_id,),
            )
            scope = self.document.program.find_subroutine(routine_id)
            entries = (
                *table_entries,
                *header_entries,
                *component_entries,
                *self._symbol_completion_entries(
                    symbols,
                    program=self.document.program,
                    routine_id=routine_id,
                    shared_entries=shared_project_entries,
                ),
                *(class_completion_entries(self.document.program, *scope) if scope is not None else ()),
            )
            result = replace(symbols, **external_symbols), entries
            routine_entries[routine_id] = result
            return result

        # 当前子程序正文按需创建；同步已显示块，未显示块在首次创建时
        # 通过提供器取得完整候选与着色符号。
        self.source_editor.set_completion_entries(
            [*source_entries, *header_entries, *component_entries, *source_project_entries]
        )
        self._source_base_entries = [*source_entries, *header_entries, *component_entries, *source_project_entries]
        self._source_class_scope = None
        if not getattr(self, "_class_cursor_connected", False):
            self.source_editor.cursorPositionChanged.connect(self._refresh_source_class_completion)
            self._class_cursor_connected = True
        self._refresh_source_class_completion()
        self.structured.set_completion_provider(completion_for_routine)

    def routine_for_editor(self, editor) -> tuple[Assembly, Subroutine] | None:
        """按正文控件或源码光标确定调用归属，避免不同函数的同名对象串用类型。"""
        for routine_id, block in self.structured.blocks.items():
            if block.body is editor:
                return self.document.program.find_subroutine(routine_id)
        if editor is self.source_editor:
            cursor = editor.textCursor()
            block = cursor.block()
            routine_name = ""
            while block.isValid():
                text = block.text().strip()
                if not routine_name and text.startswith(".子程序 "):
                    routine_name = text[len(".子程序 "):].split(",", 1)[0].split("//", 1)[0].strip()
                if text.startswith((".程序集 ", ".类模块 ")):
                    name = text.split(maxsplit=1)[1].split(",", 1)[0].split("//", 1)[0].strip()
                    assembly = next((item for item in self.document.program.assemblies if item.name == name), None)
                    if assembly is not None:
                        routine = next((item for item in assembly.subroutines if item.name == routine_name), None)
                        return (assembly, routine) if routine is not None else None
                    return None
                block = block.previous()
        return None

    def _refresh_source_class_completion(self) -> None:
        scope = self.routine_for_editor(self.source_editor)
        key = scope[1].id if scope is not None else ""
        if key == getattr(self, "_source_class_scope", None):
            return
        self._source_class_scope = key
        entries = class_completion_entries(self.document.program, *scope) if scope is not None else []
        self.source_editor.set_completion_entries([*self._source_base_entries, *entries])

    @classmethod
    def _header_completion_entries(
        cls,
        functions: dict[str, LibraryFunction],
        types: dict[str, LibraryType] | None = None,
        constants: dict[str, LibraryConstant] | None = None,
        *,
        registry: SyntaxRegistry | None = None,
    ) -> list[tuple]:
        """把项目引用头文件解析出的函数、类型和常量转换为候选。"""
        entries: list[tuple] = []
        registered = {
            "支持库函数": set(registry.names("library_function")) if registry else set(),
            "支持库类型": set(registry.names("library_type")) if registry else set(),
            "支持库常量": set(registry.names("library_constant")) if registry else set(),
        }
        seen: set[tuple[str, str, str]] = set()
        for function in functions.values():
            display_name = function.display_name or function.name
            key = "支持库函数", display_name, function.name
            if key in seen:
                continue
            seen.add(key)
            if registered["支持库函数"].intersection((display_name, function.name)):
                continue
            count = len(function.parameters)
            insert_text, cursor_offset = empty_call_completion(display_name, count)
            entries.append((
                display_name,
                display_name,
                "支持库函数",
                function.description or function.remark,
                search_keys(display_name, function.name),
                True,
                "支持库函数",
                insert_text,
                cursor_offset,
                cls._function_completion_description(function, "已引用支持库"),
            ))
        symbol_groups = (
            (types or {}, "支持库类型", "library_type"),
            (constants or {}, "支持库常量", "library_constant"),
        )
        for symbols, category, _registry_category in symbol_groups:
            for symbol in symbols.values():
                display_name = symbol.display_name or symbol.name
                key = category, display_name, symbol.name
                if key in seen:
                    continue
                seen.add(key)
                if registered[category].intersection((display_name, symbol.name)):
                    continue
                entries.append((
                    display_name,
                    display_name,
                    category,
                    symbol.description,
                    search_keys(display_name, symbol.name),
                    True,
                    category,
                    display_name,
                    0,
                    (
                        cls._type_completion_description(symbol, "已引用支持库")
                        if category == "支持库类型"
                        else cls._constant_completion_description(symbol, "已引用支持库")
                    ),
                ))
        return entries

    def _component_completion_entries(self) -> list[tuple]:
        """把当前窗体组件及其支持库接口加入成员候选。"""
        enabled_ids = {
            reference.module_id
            for reference in self.document.program.module_references
            if reference.enabled and reference.module_id
        }
        # 窗体已存在的组件必须始终可补全：导入工程和旧工程通常没有模块引用，
        # 只按引用开关过滤会把组件实例、属性和方法全部隐藏。内置 DUI 组件
        # 随 IDE 分发，不依赖项目引用。
        used_kinds = {
            component.kind
            for form in self.document.program.forms
            for component in form.components
        }
        definitions = {
            definition.key: definition
            for definition in component_definitions()
            if (
                not definition.module_id
                or definition.module_id == BUNDLED_COMPONENT_MODULE_ID
                or definition.module_id in enabled_ids
                or definition.key in used_kinds
            )
        }
        entries: list[tuple] = []
        for form in self.document.program.forms:
            for component in form.components:
                definition = definitions.get(component.kind)
                if definition is None:
                    continue
                entries.append((
                    component.name,
                    component.name,
                    "组件实例",
                    definition.description,
                    search_keys(component.name, definition.display_name),
                    True,
                    f"{form.name} · {definition.display_name}",
                    component.name,
                    0,
                    f"组件实例：{component.name}\n所属窗体：{form.name}\n组件类型：{definition.display_name}\n说明：{definition.description or '未填写'}",
                ))
                for interface in definition.method_interfaces:
                    count = len(interface.parameters)
                    display_name = interface.display_name or interface.key
                    insert_text, cursor_offset = empty_call_completion(display_name, count)
                    entries.append((
                        display_name,
                        display_name,
                        "组件方法",
                        interface.description,
                        search_keys(
                            display_name,
                            interface.key,
                            f"{component.name}.{display_name}",
                            f"{component.name}.{interface.key}",
                        ),
                        True,
                        f"{component.name} · 方法",
                        insert_text,
                        cursor_offset,
                        self._component_interface_completion_description(
                            component.name, definition, interface, "方法"
                        ),
                    ))
                for interface in definition.property_interfaces:
                    display_name = interface.display_name or interface.key
                    entries.append((
                        display_name,
                        display_name,
                        "组件属性",
                        interface.description,
                        search_keys(
                            display_name,
                            interface.key,
                            f"{component.name}.{display_name}",
                            f"{component.name}.{interface.key}",
                        ),
                        True,
                        f"{component.name} · 属性",
                        display_name,
                        0,
                        self._component_interface_completion_description(
                            component.name, definition, interface, "属性"
                        ),
                    ))
        return entries

    @classmethod
    def _component_interface_completion_description(
        cls,
        component_name: str,
        definition,
        interface,
        interface_kind: str,
    ) -> str:
        """生成组件方法或属性候选的悬停说明。"""
        display_name = str(interface.display_name or interface.key)
        lines = [
            f"{component_name}.{display_name}",
            f"组件类型：{definition.display_name}",
            f"接口类型：{interface_kind}",
        ]
        if interface_kind == "方法":
            return_type = str(interface.return_display_type or "无返回值")
            lines.append(f"返回值：{interface.return_display_name or '结果'} · {return_type}")
            if interface.parameters:
                lines.append("参数：")
                lines.extend(cls._parameter_completion_text(item) for item in interface.parameters)
        if interface.group_name:
            lines.append(f"分组：{interface.group_name}")
        if interface.description:
            lines.append(f"说明：{interface.description}")
        return "\n".join(lines)

    @staticmethod
    def _module_hidden_symbol_names(
        program,
    ) -> tuple[set[str], set[str], set[str]]:
        """返回模块来源中未公开的函数、常量和类型名称。"""
        if program is None:
            return set(), set(), set()
        module_assembly_ids: set[str] = set()
        for ids in (program.metadata.get("module_assembly_ids") or {}).values():
            if isinstance(ids, list):
                module_assembly_ids.update(ids)
        module_constant_ids: set[str] = set()
        for ids in (program.metadata.get("module_constant_ids") or {}).values():
            if isinstance(ids, list):
                module_constant_ids.update(ids)
        module_type_ids: set[str] = set()
        for ids in (program.metadata.get("module_type_ids") or {}).values():
            if isinstance(ids, list):
                module_type_ids.update(ids)
        functions = {
            routine.name.casefold()
            for assembly in program.assemblies
            if assembly.id in module_assembly_ids
            for routine in assembly.subroutines
            if not routine.is_public and routine.name.strip()
        }
        constants = {
            constant.name.casefold()
            for constant in program.constants
            if constant.id in module_constant_ids
            and not constant.is_public
            and constant.name.strip()
        }
        types = {
            definition.name.casefold()
            for assembly in program.assemblies
            for definition in assembly.type_definitions
            if definition.id in module_type_ids
            and not definition.is_public
            and definition.name.strip()
        }
        return functions, constants, types

    @classmethod
    def _symbol_completion_entries(
        cls,
        symbols,
        *,
        program=None,
        routine_id: str = "",
        shared_entries: list[tuple] | None = None,
    ) -> list[tuple]:
        """把已声明符号转换为带作用域分类的正文候选。"""
        categories: tuple[tuple[Sequence[str], str, str], ...] = (
            (symbols.assemblies, "程序集", "项目"),
            (symbols.user_functions, "函数", "项目函数"),
            (symbols.user_types, "类型", "项目类型"),
            (symbols.parameters, "参数", "当前函数"),
            (symbols.local_variables, "局部变量", "当前函数"),
            (symbols.global_variables, "全局变量", "当前程序集"),
            (symbols.member_variables, "成员变量", "项目类型"),
            (symbols.constants, PROJECT_CONSTANT_CATEGORY, "常量表"),
            (symbols.resources, PROJECT_RESOURCE_CATEGORY, "项目资源"),
        )
        local_only = shared_entries is not None
        if local_only:
            categories = tuple(item for item in categories if item[1] in {"参数", "局部变量"})
        entries: list[tuple] = list(shared_entries or ())
        seen: set[tuple[str, str]] = set()
        hidden_functions, hidden_constants, hidden_types = (
            cls._module_hidden_symbol_names(program)
            if program is not None and not local_only
            else (set(), set(), set())
        )
        details = cls._project_symbol_completion_details(program, routine_id, local_only=local_only)
        variable_info = cls._project_variable_completion_info(program, routine_id, local_only=local_only)
        functions_by_name: dict[str, Subroutine] = {}
        if program is not None and not local_only:
            for routine in program.all_subroutines():
                functions_by_name.setdefault(routine.name, routine)
        for names, category, parent in categories:
            for name in names:
                value = str(name).strip()
                key = value, category
                if not value or key in seen:
                    continue
                folded = value.casefold()
                if category == "函数" and folded in hidden_functions:
                    continue
                if category == "类型" and folded in hidden_types:
                    continue
                if category == PROJECT_CONSTANT_CATEGORY and folded in hidden_constants:
                    continue
                seen.add(key)
                insert_text = value
                cursor_offset = 0
                if category == "函数" and program is not None:
                    routine = functions_by_name.get(value)
                    if routine is not None:
                        count = len(named_declarations(routine.parameters))
                        insert_text, cursor_offset = empty_call_completion(value, count)
                elif category in {"局部变量", "全局变量", "成员变量"}:
                    type_name, is_class_type = variable_info.get((category, value), ("", False))
                    if is_class_type:
                        insert_text = value
                    elif type_name == "文本型":
                        insert_text = f'{value} = ""'
                        cursor_offset = -1
                    else:
                        insert_text = f"{value} = "
                entries.append(
                    (
                        value,
                        value,
                        category,
                        f"已声明的{category}",
                        search_keys(value),
                        True,
                        parent,
                        insert_text,
                        cursor_offset,
                        details.get((category, value), f"已声明的{category}：{value}"),
                    )
                )
        return entries

    @staticmethod
    def _project_variable_completion_info(
        program,
        routine_id: str,
        *, local_only: bool = False,
    ) -> dict[tuple[str, str], tuple[str, bool]]:
        """收集变量候选类型及类对象标记；同名冲突时使用保守模板。"""
        if program is None:
            return {}
        candidates: dict[tuple[str, str], list[tuple[str, str | None]]] = {}

        def register(category: str, variable) -> None:
            key = category, str(variable.name)
            type_name = str(variable.type.qualified_name or variable.type.name)
            target_class = class_for_type(program, variable.type)
            candidates.setdefault(key, []).append((
                type_name,
                target_class.id if target_class is not None else None,
            ))

        for assembly in (() if local_only else program.assemblies):
            for variable in assembly.global_variables:
                register("全局变量", variable)
            if not assembly.is_class:
                for variable in assembly.assembly_variables:
                    register("全局变量", variable)
            for definition in assembly.type_definitions:
                for member in definition.members:
                    register("成员变量", member)
        if routine_id:
            selected = program.find_subroutine(routine_id)
            routines = (selected[1],) if selected is not None else ()
            if selected is not None and selected[0].is_class:
                from model.class_symbols import class_fields

                for _owner, field in class_fields(program, selected[0]):
                    register("成员变量", field)
        else:
            routines = tuple(program.all_subroutines())
        for routine in routines:
            for variable in routine.variables:
                register("局部变量", variable)
        result: dict[tuple[str, str], tuple[str, bool]] = {}
        for key, declarations in candidates.items():
            type_names = {type_name for type_name, _class_id in declarations}
            class_ids = {class_id for _type_name, class_id in declarations}
            type_name = next(iter(type_names)) if len(type_names) == 1 else ""
            is_class_type = len(class_ids) == 1 and None not in class_ids
            result[key] = type_name, is_class_type
        return result

    @staticmethod
    def _project_symbol_completion_details(
        program, routine_id: str, *, local_only: bool = False,
    ) -> dict[tuple[str, str], str]:
        """生成项目函数和变量的类型、参数及备注说明。"""
        if program is None:
            return {}
        details: dict[tuple[str, str], str] = {}
        selected_routine = program.find_subroutine(routine_id) if routine_id else None
        if not local_only:
            for constant in program.constants:
                details[(PROJECT_CONSTANT_CATEGORY, constant.name)] = (
                    f"常量：{constant.name}\n值：{constant.value or '空'}"
                    f"\n作用域：{'公开' if constant.is_public else '私有'}"
                    f"\n说明：{constant.remark or '未填写'}"
                )
        for assembly in (() if local_only else program.assemblies):
            details[("程序集", assembly.name)] = (
                f"程序集：{assembly.name}\n说明：{assembly.remark or '未填写'}"
            )
            for routine in assembly.subroutines:
                parameters = "，".join(
                    f"{item.name}: {item.type.qualified_name or item.type.name}"
                    for item in named_declarations(routine.parameters)
                ) or "无"
                details[("函数", routine.name)] = (
                    f"函数：{routine.name}\n所属程序集：{assembly.name}"
                    f"\n输入参数：{parameters}"
                    f"\n返回值：{routine.return_type.qualified_name or routine.return_type.name}"
                    f"\n说明：{routine.remark or '未填写'}"
                )
            for variable in assembly.global_variables:
                type_name = variable.type.qualified_name or variable.type.name
                details[("全局变量", variable.name)] = (
                    f"全局变量：{variable.name}\n类型：{type_name}"
                    f"{'数组' if variable.is_array else ''}"
                    f"\n所属程序集：{assembly.name}\n说明：{variable.remark or '未填写'}"
                )
            if not assembly.is_class:
                for variable in assembly.assembly_variables:
                    type_name = variable.type.qualified_name or variable.type.name
                    details[("全局变量", variable.name)] = (
                        f"程序集变量：{variable.name}\n类型：{type_name}"
                        f"{'数组' if variable.is_array else ''}"
                        f"\n所属程序集：{assembly.name}\n说明：{variable.remark or '未填写'}"
                    )
            for definition in assembly.type_definitions:
                details[("类型", definition.name)] = (
                    f"数据类型：{definition.name}\n类型类别：{definition.kind}"
                    f"\n所属程序集：{assembly.name}\n说明：{definition.remark or '未填写'}"
                )
                for member in definition.members:
                    details[("成员变量", member.name)] = (
                        f"成员变量：{member.name}\n类型：{member.type.qualified_name or member.type.name}"
                        f"{'数组' if member.is_array else ''}"
                        f"\n所属类型：{definition.name}\n说明：{member.remark or '未填写'}"
                    )
        if selected_routine is not None:
            assembly, routine = selected_routine
            if assembly.is_class:
                from model.class_symbols import class_fields

                for owner, field in class_fields(program, assembly):
                    type_name = field.type.qualified_name or field.type.name
                    details[("成员变量", field.name)] = (
                        f"类成员：{field.name}\n类型：{type_name}"
                        f"{'数组' if field.is_array else ''}"
                        f"\n所属类：{owner.name}\n说明：{field.remark or '未填写'}"
                    )
            for parameter in routine.parameters:
                type_name = parameter.type.qualified_name or parameter.type.name
                modifiers = []
                if parameter.is_by_ref:
                    modifiers.append("参考")
                if parameter.is_nullable:
                    modifiers.append("可空")
                if parameter.is_array:
                    modifiers.append("数组")
                suffix = f"（{'、'.join(modifiers)}）" if modifiers else ""
                details[("参数", parameter.name)] = (
                    f"输入参数：{parameter.name}\n类型：{type_name}{suffix}"
                    f"\n所属函数：{routine.name}\n说明：{parameter.remark or '未填写'}"
                )
            for variable in routine.variables:
                type_name = variable.type.qualified_name or variable.type.name
                details[("局部变量", variable.name)] = (
                    f"局部变量：{variable.name}\n类型：{type_name}"
                    f"{'数组' if variable.is_array else ''}"
                    f"\n所属函数：{routine.name}\n说明：{variable.remark or '未填写'}"
                )
        return details

    def _breakpoint_requested(self, line: int) -> None:
        if line > 0:
            self.breakpoint_requested.emit(self.code_file_id, line)

    def set_breakpoint_lines(self, lines: set[int] | list[int]) -> None:
        self._breakpoint_lines = {int(line) for line in lines if int(line) > 0}
        self.source_editor.set_breakpoint_lines(self._breakpoint_lines)
        if not self._breakpoint_lines:
            # 没有断点时无需计算每条语句的源码行范围；这一步会重新
            # 序列化整个代码文件，切换 C++ 预览时属于无效热路径工作。
            self.structured.set_statement_breakpoints({})
            return
        ranges = self.document.get_statement_line_ranges(self.code_file_id)
        offsets = {
            statement_id: {line - start for line in self._breakpoint_lines if start <= line <= end}
            for statement_id, (start, end) in ranges.items()
        }
        self.structured.set_statement_breakpoints(offsets)

    def _refresh_source_breakpoint_markers(self) -> None:
        self.source_editor.set_breakpoint_lines([])

    def _body_breakpoint_requested(self, subroutine_id: str, local_line: int) -> None:
        if local_line < 1:
            return
        try:
            # The editor's pending body must be committed before statement IDs
            # and canonical file line ranges can be used for a breakpoint.
            self.sync()
            routine = self.document.get_subroutine(subroutine_id)
            ranges = self.document.get_statement_line_ranges(self.code_file_id)
            first_line = 1
            for statement in routine.statements:
                count = max(1, len(self.document.serializer.statement_source(statement).split("\n")))
                if first_line <= local_line < first_line + count:
                    source_range = ranges.get(statement.id)
                    if source_range is not None:
                        line = min(source_range[0] + local_line - first_line, source_range[1])
                        self.breakpoint_requested.emit(self.code_file_id, line)
                    return
                first_line += count
        except (KeyError, ValueError) as error:
            self.show_error(str(error))

    def request_current_breakpoint(self) -> None:
        """按当前视图的光标位置请求断点，并统一换算为易源码文件行号。"""
        if self.mode == "cpp_source":
            return
        editor = self.current_editor()
        if editor is None:
            return
        block_number = editor.textCursor().blockNumber()
        if self.mode == "table":
            local_line = (
                editor.source_line_number(block_number)
                - editor.source_line_number(0)
                + 1
            )
            self._body_breakpoint_requested(self.subroutine_id, local_line)
            return
        self.breakpoint_requested.emit(
            self.code_file_id,
            editor.source_line_number(block_number),
        )

    @property
    def editor(self) -> CodeEditor:
        return self.source_editor

    def _source_draft_changed(self) -> None:
        if not self._loading_source:
            self._refresh_source_breakpoint_markers()
            self.draft_changed.emit()
            self.cursor_changed.emit()

    def _structured_draft_changed(self) -> None:
        """正文或声明出现草稿时立即废弃已有的 C++ 预览缓存。"""
        self._invalidate_cpp_source()
        self.draft_changed.emit()

    @property
    def has_source_drafts(self) -> bool:
        # 易源码由结构化正文实时生成，只作为映射和编译结果查看。
        return False

    @property
    def has_pending(self) -> bool:
        return self.structured.pending

    @property
    def is_modified(self) -> bool:
        # 只读比较不需要复制整棵 AST；有草稿时也无需扫描已提交的正文。
        if self.has_pending:
            return True
        assembly = next(
            (item for item in self.document.program.assemblies if item.id == self.assembly_id),
            None,
        )
        return assembly is None or assembly.to_dict() != self._saved_assembly

    def mark_saved(self) -> None:
        self._saved_assembly = self.structured.commands.snapshot().to_dict()
        self._saved_source = self.read_source()
        self.source_baseline = self._saved_source
        self.source_editor.document().setModified(False)

    def _on_structure_changed(self) -> None:
        self.clear_error()
        # 表格编辑期间不在界面线程序列化整份源码；用不可变字典交给后台缓存。
        self._source_generation += 1
        self._source_preview_stale = True
        # 连续结构修改合并为一次后台预计算。Python 序列化仍争用 GIL，
        # 不应在新建控件的同步事件链中立刻启动，与布局和候选生成抢占 CPU。
        self._source_preview_timer.start()
        self._invalidate_cpp_source()
        # 失焦提交只更新文档和缓存标记；候选词、项目树等页面级联动
        # 放到下一轮事件循环，避免点击其他控件时同步阻塞界面。
        self._schedule_navigation_refresh()
        if not self._structure_change_timer.isActive():
            self._structure_change_timer.start(0)

    def _schedule_navigation_refresh(self) -> None:
        """合并连续声明修改后的候选和导航刷新。"""
        if not self._navigation_refresh_timer.isActive():
            self._navigation_refresh_timer.start(0)

    def _emit_structure_changed(self) -> None:
        """在失焦事件返回后广播文档结构变化。"""
        self.document_changed.emit()

    def refresh_navigation(self) -> None:
        self.source_button.setEnabled(bool(self.code_file_id))
        self._refresh_completion_words()

    def _active_changed(self, node_id: str) -> None:
        changed = self.subroutine_id != node_id
        self.subroutine_id = node_id
        self.refresh_navigation()
        if changed:
            self.selection_changed.emit("subroutine" if node_id else "assembly", node_id or self.assembly_id)

    def select_subroutine(
        self,
        node_id: str,
        focus: bool = True,
        select_table_item: bool = True,
    ) -> None:
        found = self.document.program.find_subroutine(node_id)
        if found is None or found[0].id != self.assembly_id:
            raise KeyError("子程序不属于当前代码页")
        # 函数节点只负责定位。代码文件中的其他函数继续显示，避免用户
        # 在树形导航后误以为源码被过滤或丢失。
        self.structured.show_all_subroutines()
        self.subroutine_id = node_id
        self.structured.active_id = node_id
        self.structured.activate(node_id)
        self.source_stack.setCurrentWidget(self.cpp_source_editor if self.mode == "cpp_source" else self.source_editor)
        if focus:
            if self.mode in {"e_source", "cpp_source"}:
                # 源码视图没有表格行可定位，必须把光标移到子程序声明行，
                # 否则从属性栏或项目树跳转后视图仍停在文件开头。
                self._focus_source_subroutine(node_id)
            elif select_table_item:
                self.structured.focus_subroutine(
                    node_id,
                    cursor_at_name_start=True,
                )
            else:
                self.structured.reveal_subroutine(node_id)
        self.refresh_navigation()
        self.selection_changed.emit("subroutine", node_id)
        self.cursor_changed.emit()

    def _show_all_table_content(self) -> None:
        self.structured.show_all_subroutines()

    def _focus_source_subroutine(self, node_id: str) -> None:
        """源码视图把光标和滚动位置移到子程序声明行。"""
        editor = self.cpp_source_editor if self.mode == "cpp_source" else self.source_editor
        found = self.document.program.find_subroutine(node_id)
        name = found[1].name if found is not None else ""
        editor.setFocus(Qt.FocusReason.OtherFocusReason)
        if not name:
            return
        document = editor.document()
        line = self._source_declaration_line(document, name, self.mode)
        if line < 0:
            return
        block = document.findBlockByNumber(line)
        if not block.isValid():
            return
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        editor.setTextCursor(cursor)
        editor.centerCursor()

    @staticmethod
    def _source_declaration_line(document, name: str, mode: str) -> int:
        """返回子程序声明在源码中的物理行序号（从 0 开始），找不到时返回 -1。"""
        first_match = -1
        preferred = -1
        for index, text in enumerate(document.toPlainText().splitlines()):
            position = text.find(name)
            if position < 0:
                continue
            # 名字后面必须是分隔符或行尾，避免「函数1」误命中「函数10」。
            remainder = text[position + len(name):].lstrip()
            if remainder and remainder[0] not in ",(){};":
                continue
            stripped = text.strip()
            if first_match < 0:
                first_match = index
            if mode == "cpp_source":
                # C++ 预览里先出现前置声明，再出现函数定义；优先定位带函数体的定义行。
                if "(" in stripped and "{" in stripped:
                    preferred = index
            elif stripped.startswith(".子程序"):
                preferred = index
        if preferred >= 0:
            return preferred
        return first_match

    def _prepare_mode(self, mode: str) -> None:
        # 大型正文草稿交给后台预览解析，避免切换时同步整个结构编辑器。
        if mode == "cpp_source":
            self._submit_cpp_preview_table_drafts()
        elif mode == "e_source":
            if self.structured.pending:
                self.structured.submit()
        else:
            self.sync()

    def _after_mode_changed(self) -> None:
        if self.mode == "table":
            # 切换视图只恢复当前函数正文，不经过声明表的选行导航入口。
            block = self.structured.reveal_subroutine(self.subroutine_id)
            if block is not None:
                target = self.structured if block.collapsed else block.body
                target.setFocus(Qt.FocusReason.OtherFocusReason)
            self.structured.clear_table_selection()
        if self.mode != "cpp_source":
            self.set_breakpoint_lines(self._breakpoint_lines)
        self.refresh_navigation()

    def build_context_menu(self, position, source=None):
        return self.structured.build_context_menu_for_widget(source or self.structured, position)

    def clear_table_selection(self) -> None:
        self.structured.clear_table_selection()

    def read_source(self) -> str:
        if self._source_cache_generation == self._source_generation and self._source_cache_program == id(self.document.program):
            return self._source_cache
        if (
            getattr(self, "_source_preview_stale", False)
            or getattr(self, "_source_cache_program", None) != id(self.document.program)
        ):
            # 后台结果尚未到达时，显式读取必须保证内容最新；通常点击源码页
            # 会直接命中已完成的内存缓存，只有极短竞态窗口才走这条同步兜底。
            self._load_source(self._serialize_for_mode("e_source"))
        return self.source_editor.toPlainText()

    def _serialize_for_mode(self, mode: str) -> str:
        if mode == "e_source":
            if (
                self._source_cache_generation == self._source_generation
                and self._source_cache_program == id(self.document.program)
            ):
                return self._source_cache
            # Agent、撤销/重做等外部事务会整体替换 Program；页面自身代数
            # 不会随之递增，因此还必须核对文档对象身份，避免显示旧源码缓存。
            return self.document.read_code_file_source(self.code_file_id)
        return super()._serialize_for_mode(mode)

    def _load_source(self, source: str) -> None:
        super()._load_source(source)
        self._source_cache = source
        self._source_cache_generation = getattr(self, "_source_generation", 0)
        self._source_cache_program = id(self.document.program)
        self._source_preview_stale = False

    def _schedule_source_preview(self) -> None:
        """提交当前版本的程序字典，旧版本完成后直接丢弃。"""
        if self._source_preview_closed:
            return
        worker = self._source_preview_worker
        if worker is not None:
            return
        if self._source_cache_generation == self._source_generation and self._source_cache_program == id(self.document.program):
            return
        worker = _SourcePreviewWorker(self.document.program.to_dict(), self.code_file_id)
        worker.generation = self._source_generation
        worker.program_identity = id(self.document.program)
        generation = self._source_generation
        self._source_preview_worker = worker
        _SOURCE_PREVIEW_WORKERS.add(worker)
        worker.finished.connect(lambda worker=worker: _SOURCE_PREVIEW_WORKERS.discard(worker))
        worker.completed.connect(
            lambda source, worker=worker, generation=generation:
            self._source_preview_completed(generation, source, worker)
        )
        worker.failed.connect(
            lambda message, worker=worker, generation=generation:
            self._source_preview_failed(generation, message, worker)
        )
        worker.finished.connect(lambda worker=worker: self._source_preview_finished(worker))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _source_preview_completed(self, generation: int, source: str, worker: _SourcePreviewWorker) -> None:
        if (
            self._source_preview_closed or worker is not self._source_preview_worker
            or generation != self._source_generation
            or worker.program_identity != id(self.document.program)
        ):
            return
        self._source_cache = source
        self._source_cache_generation = generation
        self._source_cache_program = worker.program_identity
        self._source_preview_stale = False
        if self.mode == "e_source":
            self._load_source(source)

    def _source_preview_failed(self, generation: int, message: str, worker: _SourcePreviewWorker) -> None:
        if not self._source_preview_closed and worker is self._source_preview_worker and generation == self._source_generation:
            self._source_preview_stale = True
            self.show_error(f"易源码缓存生成失败：{message}")

    def _source_preview_finished(self, worker: _SourcePreviewWorker) -> None:
        if self._source_preview_worker is worker:
            self._source_preview_worker = None
            # 同一版本失败不循环重试；有更新版本时再调度一次。
            if not self._source_preview_closed and worker.generation != self._source_generation:
                self._source_preview_timer.start()

    def _submit_cpp_preview_table_drafts(self) -> None:
        """提交活动声明单元格，同时保留正文给后台预览解析。"""
        before_program = self.document.program
        # 表格单元格体积很小，可以立即提交；屏蔽结构页的常规刷新信号，
        # 避免顺带序列化易源码、刷新候选和重建整页布局。
        with QSignalBlocker(self.structured):
            self.structured.submit_table_drafts()
        if self.document.program is not before_program:
            self._invalidate_cpp_source()
            self.document_changed.emit()

    def _refresh_cpp_source(self) -> None:
        body_drafts = self._cpp_body_drafts()
        if self._should_generate_cpp_preview_async(body_drafts):
            self._refresh_cpp_source_async(body_drafts)
            return
        text = self._generate_cpp_source()
        self._set_preview_text(self.cpp_source_editor, text)
        self._cpp_source_ready = True

    def _cpp_statement_count(self) -> int:
        """返回当前项目语句数，用于选择同步或后台预览路径。"""
        return sum(
            len(subroutine.statements)
            for assembly in self.document.program.assemblies
            for subroutine in assembly.subroutines
        )

    def _cpp_body_drafts(self) -> tuple[tuple[str, str], ...]:
        """收集已创建正文编辑器中的草稿，供后台生成时覆盖临时快照。"""
        drafts = []
        for subroutine_id, block in self.structured.blocks.items():
            source = block.body.pending_source()
            if source is not None:
                drafts.append((subroutine_id, source))
        return tuple(drafts)

    def _should_generate_cpp_preview_async(
        self,
        body_drafts: tuple[tuple[str, str], ...] = (),
    ) -> bool:
        """判断 C++ 预览是否足够大，需要移出界面线程。"""
        return bool(body_drafts) or (
            self._cpp_statement_count() > self._CPP_PREVIEW_ASYNC_STATEMENT_THRESHOLD
        )

    def _refresh_cpp_source_async(
        self,
        body_drafts: tuple[tuple[str, str], ...] = (),
    ) -> None:
        """启动后台预览，并立即让用户看到 C++ 页面。"""
        generation = self._cpp_source_generation
        if self._cpp_preview_running_generation == generation:
            return
        self._set_preview_text(self.cpp_source_editor, "正在生成 C++ 源码，请稍候…")
        self._cpp_source_ready = False
        self._cpp_preview_running_generation = generation
        program = self.document.snapshot()
        root = self.document.path.parent.resolve() if self.document.path else Path.cwd().resolve()
        configuration = self.document.get_build_configuration()
        output_root, _build_root = configuration.resolve_directories(root)
        worker = _CppPreviewWorker(
            program,
            self.code_file_id,
            root,
            output_root,
            body_drafts,
        )
        self._cpp_preview_workers.add(worker)
        worker.completed.connect(
            lambda text, worker=worker, generation=generation:
            self._cpp_preview_completed(generation, text, worker)
        )
        worker.failed.connect(
            lambda message, worker=worker, generation=generation:
            self._cpp_preview_failed(generation, message, worker)
        )
        worker.finished.connect(
            lambda worker=worker: self._cpp_preview_workers.discard(worker)
        )
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _cpp_preview_completed(
        self,
        generation: int,
        text: str,
        worker: _CppPreviewWorker,
    ) -> None:
        """仅将当前项目版本的后台结果写入编辑器。"""
        if generation != self._cpp_source_generation or worker not in self._cpp_preview_workers:
            return
        self._cpp_preview_running_generation = None
        self._set_preview_text(self.cpp_source_editor, text)
        self._cpp_source_ready = True

    def _cpp_preview_failed(
        self,
        generation: int,
        message: str,
        worker: _CppPreviewWorker,
    ) -> None:
        """显示当前版本的后台生成错误，忽略已过期任务。"""
        if generation != self._cpp_source_generation or worker not in self._cpp_preview_workers:
            return
        self._cpp_preview_running_generation = None
        self._cpp_source_ready = False
        self.show_error(f"C++ 源码生成失败：{message}")

    def _invalidate_cpp_source(self) -> None:
        """标记 C++ 预览过期，切换到预览页时再生成。"""
        self._cpp_source_generation += 1
        self._cpp_preview_running_generation = None
        self._cpp_source_ready = False

    def write_source(self, source: str, *, validate: bool = True) -> None:
        self.structured.submit()
        self.document.write_code_file_source(self.code_file_id, source, validate=validate)
        self._load_source(self._serialize_for_mode("e_source"))
        self.refresh_from_document()
        self.document_changed.emit()

    def format_code(self) -> bool:
        """格式化当前模式正文；表格模式只处理当前子程序。"""
        if self.mode == "table":
            editor = self.current_editor()
            return bool(editor and editor.format_code())
        return False

    def sync(self, *, validate: bool = True) -> None:
        before = self.document.snapshot().to_dict()
        # 参数为公共保存接口兼容项；表格提交自身已执行字段和正文校验。
        _ = validate
        # 表格声明和正文是唯一编辑来源；两种源码页都只显示结构序列化结果。
        self.structured.submit()
        canonical = self._serialize_for_mode("e_source")
        self._load_source(canonical)
        self._invalidate_cpp_source()
        if self.document.snapshot().to_dict() != before:
            self.document_changed.emit()
        self.refresh_from_document()
        self.clear_error()

    def _refresh_table_content(self) -> None:
        self.structured.refresh()
        assembly = next((node for node in self.document.program.assemblies if node.id == self.assembly_id), None)
        if assembly is None:
            code_file = self.document.get_code_file(self.code_file_id)
            assembly = next((node for node in self.document.program.assemblies if node.id in code_file.assembly_ids), None)
            if assembly is not None:
                self.assembly_id = assembly.id
        if self.subroutine_id and self.document.program.find_subroutine(self.subroutine_id) is None:
            self.subroutine_id = assembly.subroutines[0].id if assembly and assembly.subroutines else ""
        self.structured.active_id = self.subroutine_id
        if self.mode in {"e_source", "cpp_source"}:
            self.source_stack.setCurrentWidget(
                self.cpp_source_editor if self.mode == "cpp_source" else self.source_editor
            )
        self.refresh_navigation()
        self.set_breakpoint_lines(self._breakpoint_lines)

    def add_subroutine(self) -> None:
        try:
            # 新建入口已经由结构化编辑器提交活动表格和正文草稿；
            # 这里不要先同步一次，再通过 set_mode("table") 重复同步。
            node_id = self.structured.add_subroutine()
            self.subroutine_id = node_id
            if self.mode != "table":
                self.set_mode("table")
            else:
                self.stack.setCurrentWidget(self.table_content)
                self._update_mode_buttons()
            # 切换回表格时同步过程会结束先前的编辑器，因此在页面可见后
            # 重新进入名称编辑，并把光标稳定放到默认名称末尾。
            self.structured.focus_subroutine(node_id, cursor_at_name_end=True)
            self.selection_changed.emit("subroutine", node_id)
            self.cursor_changed.emit()
        except (ValueError, KeyError) as error:
            self.show_error(str(error))

    def insertion_position(self, section: str, subroutine_id: str) -> int | None:
        """返回指定函数表格当前光标的下一行位置。"""
        block = self.structured.blocks.get(subroutine_id)
        table = block.tables.get(section) if block is not None else None
        if (
            table is None
            or self.structured.last_table is not table
            or not table.currentIndex().isValid()
        ):
            return None
        return table.currentIndex().row() + 1

    def add_row(self, section: str, position: int | None = None) -> None:
        try:
            if self.set_mode("table"):
                self.structured.add_row(section, position)
        except (ValueError, KeyError) as error:
            self.show_error(str(error))

    def delete_subroutine(self) -> None:
        if not self.subroutine_id:
            return
        name = self.document.get_subroutine(self.subroutine_id).name
        answer = QMessageBox.question(self, "删除子程序", f"删除子程序“{name}”及其参数、变量和代码？可通过撤销恢复。",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            try:
                self.sync()
                self.structured.delete_subroutine(self.subroutine_id)
            except (ValueError, KeyError) as error:
                self.show_error(str(error))

    def active_table(self, fallback: bool = False) -> StructureTableView | None:
        focused = QApplication.focusWidget()
        while focused is not None and focused is not self:
            if isinstance(focused, StructureTableView):
                return focused
            focused = focused.parentWidget()
        return self.structured.last_table if fallback and self.mode == "table" else None

    def delete_selected_row(self) -> None:
        if self.mode == "table" and self.structured.has_composite_selection():
            self.structured.delete_composite_selection()
            return
        table = self.active_table(True)
        if table and table.model().section != "assembly":
            table.delete_selected()

    def move_selected_row(self, direction: int) -> None:
        table = self.active_table(True)
        if table and table.model().section not in {"assembly", "declaration"}:
            table.move_selected(direction)

    def _current_table_editor(self) -> CodeEditor | None:
        block = self.structured.blocks.get(self.subroutine_id)
        return block.body if block else None

    def _table_clipboard_action(self, action: str) -> None:
        if self.structured.has_composite_selection():
            getattr(self.structured, f"{action}_composite_selection")()
            return
        table = self.active_table(True)
        target = table or self.current_editor()
        if target:
            getattr(target, action)()

    def rename_at_cursor(self) -> None:
        """重命名光标处的标识符，替换源码中所有出现。"""
        editor = self.current_editor()
        if editor is None or editor.isReadOnly():
            return
        old = editor.word_at_cursor()
        if not old:
            return
        new, accepted = QInputDialog.getText(self, "重命名标识符", f"将“{old}”重命名为：", text=old)
        if not accepted or not new or new == old:
            return
        count = editor.rename_word(old, new)
        if count:
            self.show_error(f"已替换 {count} 处“{old}”为“{new}”")

    def cursor_text(self) -> str:
        table = self.active_table()
        if table and table.currentIndex().isValid():
            index = table.currentIndex()
            return f"{table.accessibleName()} · 行 {index.row() + 1}，列 {index.column() + 1}"
        editor = self.current_editor()
        if editor:
            cursor = editor.textCursor()
            return f"行 {editor.display_line_number(cursor.blockNumber())}，列 {cursor.positionInBlock() + 1}"
        return "未选中子程序"

    def _shutdown_table_content(self) -> None:
        self._source_preview_closed = True
        self._source_preview_timer.stop()
        self._structure_change_timer.stop()
        self._navigation_refresh_timer.stop()
        self._source_generation += 1
        source_worker = self._source_preview_worker
        if source_worker is not None:
            source_worker.requestInterruption()
            self._source_preview_worker = None
        self._cpp_source_generation += 1
        self._cpp_preview_running_generation = None
        for worker in tuple(self._cpp_preview_workers):
            worker.requestInterruption()
        self.structured.stop_timers()
        tables = list(self.structured.tables.values()) + [table for block in self.structured.blocks.values() for table in block.tables.values()]
        for table in tables:
            table.cell_delegate.cancel()
