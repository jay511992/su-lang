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


def test_registry_reuses_completion_entries_until_symbols_change():
    """相同注册表重复取候选时复用元组，新增符号后正确失效。"""
    registry = SyntaxRegistry()
    registry.register_many(core_syntax_entries(CORE_SYNTAX[:1]))

    first = registry.completion_entries()
    assert registry.completion_entries() is first

    registry.register_many(core_syntax_entries(CORE_SYNTAX[1:2]))

    assert registry.completion_entries() is not first


def test_bundled_support_library_symbols_are_registered():
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules)

    assert "SuTestAdd" in registry.names("library_function")
    assert "SuTestPoint" in registry.names("library_type")
    assert "SU_TEST_ENABLED" in registry.names("library_constant")
    assert "测试点" in registry.primary_names("library_type")
    assert "SuTestPoint" not in registry.primary_names("library_type")


def test_support_library_function_completion_contains_empty_argument_slots():
    """支持库函数候选应按参数数量生成空参数槽，并把光标放入首个参数。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("testlib",))

    entries = registry.completion_entries(flow_source_prefix=False)
    chinese = next(item for item in entries if item[0] == "两数相加")
    english = next(item for item in entries if item[0] == "SuTestAdd")
    no_parameters = next(item for item in entries if item[0] == "获取测试库版本")

    assert chinese[7] == "两数相加 (, )"
    assert chinese[8] == -3
    assert english[1] == "两数相加"
    assert english[7:] == chinese[7:]
    assert no_parameters[7:] == ("获取测试库版本 ()", 0)


def test_support_library_completion_description_contains_interface_details():
    """函数、类型和常量候选应携带可直接显示的完整接口信息。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("testlib",))
    entries = registry.completion_entries(flow_source_prefix=False)

    function = next(item for item in entries if item[0] == "两数相加")
    type_definition = next(item for item in entries if item[0] == "SuTestPoint")
    constant = next(item for item in entries if item[0] == "SU_TEST_ENABLED")

    assert "SuTestAdd" not in function[3]
    assert "两数相加" in function[3]
    assert "所属支持库" in function[3]
    assert "参数：" in function[3]
    assert "返回值：" in function[3]
    assert "类型类别：struct" in type_definition[3]
    assert "成员：" in type_definition[3]
    assert "值：" in constant[3]


def test_project_registry_excludes_support_libraries_not_enabled_by_project():
    modules = ModuleLoader().discover([Path("lib")])

    registry = build_syntax_registry(modules, ())
    enabled_registry = build_syntax_registry(modules, ("testlib",))

    assert "SuTestAdd" not in registry.names("library_function")
    assert "SuTestAdd" in enabled_registry.names("library_function")


def test_development_sdk_internal_cpp_symbols_are_not_registered():
    """开发 SDK 仅服务支持库编译，不应污染用户代码候选。"""
    modules = ModuleLoader().discover([Path("lib")])
    registry = build_syntax_registry(modules, ("sulang-mfc-sdk",))

    assert registry.names("library_function") == ()
    assert registry.names("library_type") == ()
    assert registry.names("library_constant") == ()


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


def test_unmapped_chinese_completion_uses_general_initial_fallback(monkeypatch):
    """未安装拼音扩展时，支持库任意常用中文名仍能生成纯字母首拼。"""
    monkeypatch.setattr("modules.pinyin.lazy_pinyin", None)
    monkeypatch.setattr("modules.pinyin.Style", None)

    assert pinyin_initials("标准输出") == "bzsc"
    assert pinyin_initials("创建目录") == "cjml"
    assert "bzsc" in search_keys("标准输出")


def test_constant_phrase_uses_expected_initials_without_optional_pinyin(monkeypatch):
    """常量多音词在无拼音扩展时仍使用业务约定的首拼。"""
    monkeypatch.setattr("modules.pinyin.lazy_pinyin", None)
    monkeypatch.setattr("modules.pinyin.Style", None)

    assert pinyin_initials("换行符") == "hhf"
    assert "hhf" in search_keys("换行符", "CoreConstant004")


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
