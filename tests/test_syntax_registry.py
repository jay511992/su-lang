from pathlib import Path

from modules.core_syntax import CORE_SYNTAX
from modules.loader import ModuleLoader
from modules.pinyin import pinyin_initials, search_keys, to_pinyin
from modules.syntax_registry import SyntaxRegistry, build_syntax_registry, core_syntax_entries


def test_core_syntax_is_registered_with_english_aliases():
    registry = build_syntax_registry()

    assert "如果" in registry.names("system_command")
    assert "如果结束" in registry.names("system_command")
    assert "ife" in registry.names("system_command")
    assert "整数型" in registry.names("builtin_type")


def test_registry_deduplicates_names_and_keeps_categories():
    registry = SyntaxRegistry()
    registry.register_many(core_syntax_entries(CORE_SYNTAX[:1]))
    registry.register_many(core_syntax_entries(CORE_SYNTAX[:1]))

    assert len(registry.entries["system_command"]) == 1
    assert registry.names("system_command") == ("如果", "ife")


def test_bundled_support_library_symbols_are_registered():
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules)

    assert "SuTestAdd" in registry.names("library_function")
    assert "SuTestPoint" in registry.names("library_type")
    assert "SU_TEST_ENABLED" in registry.names("library_constant")


def test_default_editor_registry_contains_system_commands():
    # CodeEditor 之外的轻量编辑器也应默认加载系统语法注册表。

    assert "判断循环首" in build_syntax_registry().names("system_command")


def test_completion_entries_include_display_and_insert_name():
    entries = build_syntax_registry().completion_entries()
    item = next(item for item in entries if item[0] == "ife")

    # 英文别名仅用于检索，候选列表统一展示中文主名称和命令类别。
    assert item[1] == "如果"
    assert item[6] == "流程控制"


def test_chinese_completion_has_pinyin_search_keys():
    assert to_pinyin("判断循环首") == "panduanxunhuanshou"
    assert pinyin_initials("判断循环首") == "pdxhs"
    assert "pdxhs" in search_keys("判断循环首")


def test_initial_pinyin_is_the_highest_priority_key():
    entries = build_syntax_registry().completion_entries()
    chinese = next(item for item in entries if item[0] == "判断循环首")
    english = next(item for item in entries if item[0] == "while")

    assert "pdxhs" in chinese[4]
    assert "while" in english[4]


def test_documented_syntax_keeps_signature_parameters_and_platforms():
    item = next(item for item in CORE_SYNTAX if item.name == "相乘")
    assert "被乘数" in item.signature and "乘数" in item.signature
    assert item.parameters[0][0] == "被乘数"
    assert "double" in item.parameters[0][1]
    assert item.systems == ("Windows", "Linux", "Unix")


def test_missing_documented_aliases_are_stable_and_searchable():
    item = next(item for item in CORE_SYNTAX if item.name == "等于")
    assert item.english_name == "eq"
    assert "eq" in build_syntax_registry().names("system_command")
