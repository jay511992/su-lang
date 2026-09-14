"""SuLang 编辑器语法符号注册表。

该模块只保存语法符号数据，不依赖 Qt。UI 高亮器和代码补全可以共享同一
注册表，支持库加载后无需在编辑器中继续维护硬编码名称。
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from modules.core_syntax import CORE_SYNTAX, CoreSyntax
from modules.loader import ModuleRegistry
from modules.pinyin import search_keys

_HIDDEN_CORE_COMMANDS = frozenset(item.name for item in CORE_SYNTAX if item.hidden)


@dataclass(frozen=True, slots=True)
class SyntaxEntry:
    name: str
    category: str
    aliases: tuple[str, ...] = ()
    description: str = ""
    source: str = "system"

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.name, *self.aliases)))


@dataclass(slots=True)
class SyntaxRegistry:
    entries: dict[str, list[SyntaxEntry]] = field(default_factory=dict)

    def register(self, entry: SyntaxEntry) -> None:
        if not entry.name.strip():
            return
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

    def all_names(self) -> tuple[str, ...]:
        return tuple(name for values in self.entries.values() for entry in values for name in entry.names)

    def category_names(self) -> dict[str, tuple[str, ...]]:
        return {category: self.names(category) for category in self.entries}

    def completion_entries(self) -> tuple[tuple[str, str, str, str, tuple[str, ...], bool, str], ...]:
        """返回补全项：插入名、名称、类别、说明、检索键、主名称标记、父级。"""
        result: list[tuple[str, str, str, str, tuple[str, ...], bool, str]] = []
        labels = {
            "system_command": "系统语法", "builtin_type": "内置类型",
            "library_function": "支持库函数", "library_type": "支持库类型",
            "library_constant": "支持库常量",
        }
        for category, entries in self.entries.items():
            category_label = labels.get(category, category)
            for entry in entries:
                # Paired tails remain registered for highlighting and parsing,
                # but users select the visible flow head; the editor inserts
                # the matching tail automatically.
                if category == "system_command" and entry.name in _HIDDEN_CORE_COMMANDS:
                    continue
                names = entry.names
                primary_name = entry.name
                parent = category_label
                if entry.source.startswith("library:"):
                    parent = f"{entry.source.split(':', 1)[1]} · {category_label}"
                elif entry.source.startswith("system:"):
                    parent = entry.source.split(":", 1)[1] or category_label
                for name in names:
                    result.append((name, primary_name, category_label, entry.description,
                                   search_keys(primary_name, *names), name == entry.name, parent))
        return tuple(result)

    def copy(self) -> SyntaxRegistry:
        result = SyntaxRegistry()
        result.register_many(entry for values in self.entries.values() for entry in values)
        return result


def core_syntax_entries(syntaxes: Iterable[CoreSyntax] = CORE_SYNTAX) -> tuple[SyntaxEntry, ...]:
    return tuple(
        SyntaxEntry(
            syntax.name,
            "system_command",
            tuple(item for item in (syntax.english_name,) if item),
            syntax.description,
            f"system:{syntax.category}",
        )
        for syntax in syntaxes
    )


def build_syntax_registry(module_registry: ModuleRegistry | None = None) -> SyntaxRegistry:
    """构建 IDE 当前语法注册表，包含核心语法和全部已发现支持库。"""
    registry = SyntaxRegistry()
    registry.register_many(core_syntax_entries())
    registry.register_many(
        SyntaxEntry(name, "builtin_type")
        for name in ("整数型", "小数型", "文本型", "逻辑型", "无返回值", "通用型", "字节型", "短整数型", "长整数型", "双精度小数型", "字节集")
    )
    if module_registry is None:
        return registry
    for manifest in module_registry.modules.values():
        try:
            symbols = manifest.parse_symbols()
        except (OSError, ValueError):
            continue
        source = f"library:{manifest.id}"
        for function in symbols.functions:
            registry.register(SyntaxEntry(
                function.display_name or function.name,
                "library_function",
                tuple(item for item in (function.name,) if item != (function.display_name or function.name)),
                function.description or function.remark,
                source,
            ))
        for type_definition in symbols.types:
            registry.register(SyntaxEntry(
                type_definition.display_name or type_definition.name,
                "library_type",
                tuple(item for item in (type_definition.name,) if item != (type_definition.display_name or type_definition.name)),
                type_definition.description,
                source,
            ))
        for constant in symbols.constants:
            registry.register(SyntaxEntry(
                constant.display_name or constant.name,
                "library_constant",
                tuple(item for item in (constant.name,) if item != (constant.display_name or constant.name)),
                constant.description,
                source,
            ))
    return registry
