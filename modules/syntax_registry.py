"""SuLang 编辑器语法符号注册表。

该模块只保存语法符号数据，不依赖 Qt。UI 高亮器和代码补全可以共享同一
注册表，支持库加载后无需在编辑器中继续维护硬编码名称。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from modules.code_punctuation import empty_call_completion
from modules.core_syntax import CORE_SYNTAX, CoreSyntax, flow_command_source_name
from modules.flow_commands import flow_command_spec
from modules.loader import ModuleRegistry
from modules.pinyin import search_keys
from modules.symbols import LibraryConstant, LibraryFunction, LibraryParameter, LibraryType

if TYPE_CHECKING:
    from model.component_events import EventParameterDefinition

_HIDDEN_CORE_COMMANDS = frozenset(item.name for item in CORE_SYNTAX if item.hidden)


def parameter_completion_detail(parameter: LibraryParameter | EventParameterDefinition) -> str:
    """把支持库参数转换成候选提示中的一行中文说明。"""
    if isinstance(parameter, LibraryParameter):
        name, type_name = parameter.label, parameter.display_type or parameter.type
        description, default_value = parameter.description, parameter.default_value
    else:
        name, type_name = parameter.name or parameter.key, parameter.type_name
        description, default_value = parameter.remark, ""
    flags = []
    if parameter.is_by_ref:
        flags.append("引用")
    if parameter.is_array:
        flags.append("数组")
    suffix = f"（{'、'.join(flags)}）" if flags else ""
    line = f"  {name}: {type_name or '未指定类型'}{suffix}"
    if default_value:
        line += f"，默认值：{default_value}"
    if description:
        line += f"；{description}"
    return line


def library_function_detail(function: LibraryFunction, library_name: str) -> str:
    """生成支持库函数的完整悬停信息。"""
    display_name = str(function.display_name or function.name)
    return_type = str(function.return_display_type or function.return_type or "无返回值")
    lines = [
        display_name,
        f"所属支持库：{library_name}",
        f"返回值：{function.return_display_name or '结果'} · {return_type}",
    ]
    if function.parameters:
        lines.append("参数：")
        lines.extend(parameter_completion_detail(item) for item in function.parameters)
    description = str(function.description or function.remark or "").strip()
    if description:
        lines.append(f"说明：{description}")
    return "\n".join(lines)


def library_type_detail(type_definition: LibraryType, library_name: str) -> str:
    """生成支持库数据类型的完整悬停信息。"""
    display_name = str(type_definition.display_name or type_definition.name)
    lines = [
        display_name,
        f"所属支持库：{library_name}",
        f"类型类别：{type_definition.kind or '类型'}",
    ]
    if type_definition.members:
        lines.append("成员：")
        lines.extend(parameter_completion_detail(item) for item in type_definition.members)
    if type_definition.description:
        lines.append(f"说明：{type_definition.description}")
    return "\n".join(lines)


def library_constant_detail(constant: LibraryConstant, library_name: str) -> str:
    """生成支持库常量的完整悬停信息。"""
    display_name = str(constant.display_name or constant.name)
    lines = [
        display_name,
        f"所属支持库：{library_name}",
    ]
    if constant.type:
        lines.append(f"类型：{constant.type}")
    if constant.value:
        lines.append(f"值：{constant.value}")
    if constant.description:
        lines.append(f"说明：{constant.description}")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class SyntaxEntry:
    name: str
    category: str
    aliases: tuple[str, ...] = ()
    description: str = ""
    source: str = "system"
    completion_text: str = ""
    completion_cursor_offset: int = 0

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.name, *self.aliases)))


@dataclass(slots=True)
class SyntaxRegistry:
    entries: dict[str, list[SyntaxEntry]] = field(default_factory=dict)
    _completion_cache: dict[bool, tuple[tuple, ...]] = field(default_factory=dict, init=False, repr=False)

    def register(self, entry: SyntaxEntry) -> None:
        if not entry.name.strip():
            return
        self._completion_cache.clear()
        bucket = self.entries.setdefault(entry.category, [])
        existing = next((item for item in bucket if item.name == entry.name), None)
        if existing is None:
            bucket.append(entry)
            return
        aliases = tuple(dict.fromkeys((*existing.aliases, *entry.aliases)))
        if aliases != existing.aliases:
            bucket[bucket.index(existing)] = SyntaxEntry(
                existing.name, existing.category, aliases,
                existing.description or entry.description, existing.source,
                existing.completion_text or entry.completion_text,
                existing.completion_cursor_offset or entry.completion_cursor_offset,
            )

    def register_many(self, entries: Iterable[SyntaxEntry]) -> None:
        for entry in entries:
            self.register(entry)

    def names(
        self,
        category: str,
        *,
        source_prefix: str = "",
        exclude_source_prefix: str = "",
    ) -> tuple[str, ...]:
        """按类别和来源筛选语法名称，供高亮器拆分流程命令与系统函数。"""
        entries = self.entries.get(category, ())
        return tuple(
            name
            for entry in entries
            if (not source_prefix or entry.source.startswith(source_prefix))
            and (not exclude_source_prefix or not entry.source.startswith(exclude_source_prefix))
            for name in entry.names
        )

    def primary_names(self, category: str) -> tuple[str, ...]:
        """返回面向用户显示的主名称，不混入头文件英文别名。"""
        return tuple(entry.name for entry in self.entries.get(category, ()))

    def all_names(self) -> tuple[str, ...]:
        return tuple(name for values in self.entries.values() for entry in values for name in entry.names)

    def category_names(self) -> dict[str, tuple[str, ...]]:
        return {category: self.names(category) for category in self.entries}

    def completion_entries(
        self,
        *,
        flow_source_prefix: bool = True,
    ) -> tuple[tuple[str, str, str, str, tuple[str, ...], bool, str, str, int], ...]:
        """返回补全项，并按编辑模式决定流程命令是否显示前导点。"""
        cached = self._completion_cache.get(flow_source_prefix)
        if cached is not None:
            return cached
        result: list[tuple[str, str, str, str, tuple[str, ...], bool, str, str, int]] = []
        labels = {
            "system_command": "系统语法", "builtin_type": "内置类型",
            "system_keyword": "系统关键词",
            "library_function": "支持库函数", "library_type": "支持库类型",
            "library_constant": "支持库常量",
        }
        for category, entries in self.entries.items():
            category_label = labels.get(category, category)
            for entry in entries:
                # 内部头、分支和尾节点仍用于高亮及解析，不开放独立候选。
                # 用户选择公开命令后，由编辑器根据上下文补全配套结构。
                flow_spec = flow_command_spec(entry.name)
                if category == "system_command" and (
                    entry.name in _HIDDEN_CORE_COMMANDS
                    or bool(flow_spec and flow_spec.closes_block)
                ):
                    continue
                names = entry.names
                primary_name = entry.name
                if category == "builtin_type" and entry.source == "system:数据类型":
                    category_label = "数据类型"
                parent = category_label
                is_flow_command = entry.source.startswith("system:流程控制")
                display_name = (
                    flow_command_source_name(primary_name)
                    if is_flow_command and flow_source_prefix
                    else primary_name
                )
                insert_text = entry.completion_text or display_name
                cursor_offset = entry.completion_cursor_offset
                if entry.source.startswith("library:"):
                    parent = f"{entry.source.split(':', 1)[1]} · {category_label}"
                elif entry.source.startswith("system:"):
                    parent = entry.source.split(":", 1)[1] or category_label
                for name in names:
                    result.append((name, display_name, category_label, entry.description,
                                   search_keys(primary_name, *names), name == entry.name,
                                   parent, insert_text, cursor_offset))
        completed = tuple(result)
        self._completion_cache[flow_source_prefix] = completed
        return completed

    def copy(self) -> SyntaxRegistry:
        result = SyntaxRegistry()
        result.register_many(entry for values in self.entries.values() for entry in values)
        return result


def core_syntax_entries(syntaxes: Iterable[CoreSyntax] = CORE_SYNTAX) -> tuple[SyntaxEntry, ...]:
    """生成系统语法项，并将数据类型注册到专用高亮类别。"""
    result: list[SyntaxEntry] = []
    for syntax in syntaxes:
        spec = flow_command_spec(syntax.name) if syntax.category == "流程控制" else None
        name = spec.canonical_name if spec else syntax.name
        aliases = () if syntax.category == "系统关键词" else tuple(dict.fromkeys(
            item
            for item in ((*spec.aliases,) if spec else (syntax.english_name,))
            if item and item != name
        ))
        completion_text, cursor_offset = (
            empty_call_completion(name, len(syntax.parameters))
            if syntax.category == "核心函数" else ("", 0)
        )
        result.append(SyntaxEntry(
            name,
            (
                "builtin_type" if syntax.category == "数据类型"
                else "system_keyword" if syntax.category == "系统关键词"
                else "system_command"
            ),
            aliases,
            syntax.description,
            f"system:{syntax.category}",
            completion_text,
            cursor_offset,
        ))
    return tuple(result)


def build_syntax_registry(
    module_registry: ModuleRegistry | None = None,
    module_ids: Iterable[str] | None = None,
) -> SyntaxRegistry:
    """构建语法注册表；可将支持库符号限制在指定模块范围内。"""
    registry = SyntaxRegistry()
    registry.register_many(core_syntax_entries())
    if module_registry is None:
        return registry
    enabled_ids = None if module_ids is None else set(module_ids)
    for module_id, manifest in module_registry.modules.items():
        if enabled_ids is not None and module_id not in enabled_ids:
            continue
        try:
            symbols = manifest.parse_symbols()
        except (OSError, ValueError):
            continue
        source = f"library:{manifest.id}"
        requires_public_name = (
            manifest.is_component_library
            or manifest.supports_capability("development_sdk")
        )
        functions_by_name: dict[str, list] = {}
        for function in symbols.functions:
            if requires_public_name and not function.display_name:
                continue
            functions_by_name.setdefault(function.display_name or function.name, []).append(function)
        for display_name, overloads in functions_by_name.items():
            function = min(overloads, key=lambda item: (len(item.parameters), item.name))
            parameter_count = sum(1 for item in function.parameters if not item.default_value)
            completion_text, cursor_offset = empty_call_completion(
                display_name,
                parameter_count,
            )
            detail = library_function_detail(function, manifest.name or manifest.id)
            registry.register(SyntaxEntry(
                display_name,
                "library_function",
                tuple(dict.fromkeys(item.name for item in overloads if item.name != display_name)),
                detail,
                source,
                completion_text,
                cursor_offset,
            ))
        for type_definition in symbols.types:
            if requires_public_name and not type_definition.display_name:
                continue
            registry.register(SyntaxEntry(
                type_definition.display_name or type_definition.name,
                "library_type",
                tuple(item for item in (type_definition.name,) if item != (type_definition.display_name or type_definition.name)),
                library_type_detail(type_definition, manifest.name or manifest.id),
                source,
                "",
                0,
            ))
        for library_class in symbols.classes:
            # 类模块以中文类名进入「数据类型」候选，声明后即可用 对象.方法 调用。
            registry.register(SyntaxEntry(
                library_class.name,
                "library_type",
                tuple(item for item in (library_class.handle,) if item and item != library_class.name),
                f"支持库类模块，{len(library_class.methods)} 个成员方法（{manifest.name or manifest.id}）",
                source,
                "",
                0,
            ))
        for constant in symbols.constants:
            if requires_public_name and not constant.display_name:
                continue
            registry.register(SyntaxEntry(
                constant.display_name or constant.name,
                "library_constant",
                tuple(item for item in (constant.name,) if item != (constant.display_name or constant.name)),
                library_constant_detail(constant, manifest.name or manifest.id),
                source,
                "",
                0,
            ))
    return registry
