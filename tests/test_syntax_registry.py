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


def test_core_syntax_exposes_data_types_and_empty_core_functions_category():
    registry = build_syntax_registry()
    entries = registry.completion_entries()

    assert {item.category for item in CORE_SYNTAX} >= {"流程控制", "数据类型"}
    assert "核心函数" not in {item.category for item in CORE_SYNTAX}
    assert "整数型" in registry.names("builtin_type")
    integer = next(item for item in entries if item[0] == "整数型")
    assert integer[2] == "数据类型"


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


def test_project_registry_excludes_support_libraries_not_enabled_by_project():
    modules = ModuleLoader().discover([Path("lib")])

    registry = build_syntax_registry(modules, ())
    enabled_registry = build_syntax_registry(modules, ("testlib",))

    assert "SuTestAdd" not in registry.names("library_function")
    assert "SuTestAdd" in enabled_registry.names("library_function")


def test_default_editor_registry_contains_system_commands():
    # CodeEditor 之外的轻量编辑器也应默认加载系统语法注册表。

    assert "判断循环首" in build_syntax_registry().names("system_command")


def test_completion_entries_include_display_and_insert_name():
    entries = build_syntax_registry().completion_entries()
    item = next(item for item in entries if item[0] == "ife")

    # 英文别名仅用于检索；流程候选展示并插入源码使用的点命令。
    assert item[1] == ".如果"
    assert item[6] == "流程控制"
    assert item[7] == ".如果"


def test_all_flow_completion_entries_use_dotted_canonical_names():
    entries = build_syntax_registry().completion_entries()
    expected = {
        "如果": ".如果",
        "判断": ".判断",
        "判断循环首": ".判断循环首",
        "循环判断首": ".循环判断首",
        "计次循环首": ".计次循环首",
        "变量循环首": ".变量循环首",
        "到循环尾": ".到循环尾",
        "跳出循环": ".跳出循环",
        "返回": ".返回",
        "结束": ".结束",
    }
    for name, dotted in expected.items():
        item = next(item for item in entries if item[0] == name)
        assert item[1] == dotted
        assert item[7] == dotted


def test_table_completion_entries_hide_flow_source_prefix():
    entries = build_syntax_registry().completion_entries(
        flow_source_prefix=False
    )
    chinese = next(item for item in entries if item[0] == "如果")
    english = next(item for item in entries if item[0] == "while")

    assert chinese[1] == "如果"
    assert chinese[7] == "如果"
    assert english[1] == "判断循环首"
    assert english[7] == "判断循环首"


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


def test_removed_system_syntax_categories_are_not_registered():
    removed_categories = {"位运算", "算术运算", "逻辑比较", "常用函数"}
    removed_names = {"位与", "相乘", "等于", "信息框"}
    registry_names = set(build_syntax_registry().names("system_command"))

    assert not removed_categories.intersection(item.category for item in CORE_SYNTAX)
    assert removed_names.isdisjoint(registry_names)
