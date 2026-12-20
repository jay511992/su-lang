"""扩展支持库1 的 17 个类模块接线契约：清单、符号、映射与调用校验。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model.ast import DataType, Statement, Variable
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from modules.manifest import ModuleManifest

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "lib" / "ext_support_1"
INCLUDE = LIBRARY / "include"

CLASS_HEADERS = tuple(
    path for path in sorted(INCLUDE.glob("ext_support_1_class_*.h"))
    if path.name != "ext_support_1_class_internal.h"
)


def _manifest() -> ModuleManifest:
    return ModuleManifest.load(LIBRARY / "ext_support_1.sulib")


def _program() -> object:
    program = create_project("console", name="类模块契约测试")
    program.module_references = [_manifest().to_reference()]
    return program


def _header_contract() -> dict[str, tuple[str, ...]]:
    """从头文件读取类名与其 @name 命令，作为不依赖 .tmp 的独立契约来源。"""
    result: dict[str, tuple[str, ...]] = {}
    for path in CLASS_HEADERS:
        text = path.read_text(encoding="utf-8")
        class_match = re.search(r"^// @class\s+(.+)$", text, re.MULTILINE)
        assert class_match is not None, path
        names = tuple(re.findall(r"^// @name\s+(.+)$", text, re.MULTILINE))
        result[class_match.group(1).strip()] = names
    return result


def test_manifest_wires_class_module_headers():
    manifest = _manifest()
    assert manifest.version == "1.0.0"
    assert "include/ext_support_1_class_internal.h" in manifest.files
    for path in CLASS_HEADERS:
        assert f"include/{path.name}" in manifest.files
        assert f"include/{path.name}" in manifest.headers
    assert len(manifest.headers) == 26
    categories = dict(manifest.header_categories)
    assert len(categories) == 26
    class_categories = {key: value for key, value in categories.items() if value.startswith("类模块·")}
    assert len(class_categories) == 18
    for name in ("wininet", "winmm", "rasapi32", "pdh"):
        assert name in manifest.libraries


def test_symbol_set_exposes_class_module_categories():
    symbols = _manifest().parse_symbols()
    assert not symbols.diagnostics
    assert len(symbols.functions) == 614
    assert len(symbols.categories) == 26
    contract = _header_contract()
    assert sum(len(names) for names in contract.values()) == 307
    by_category: dict[str, set[str]] = {}
    for function in symbols.functions:
        by_category.setdefault(function.category, set()).add(function.display_name)
    for class_name, names in contract.items():
        category = f"类模块·{class_name}"
        assert by_category[category] == set(names)
        assert all(name.startswith(f"{class_name}.") for name in names)
    assert len({item.name for item in symbols.functions}) == 614


def test_class_module_display_names_map_to_exported_cpp_symbols():
    program = _program()
    generator = CppGenerator()
    mapping = generator._build_library_symbol_map(program, ROOT)
    assert not generator._library_diagnostics
    assert mapping["类_时钟.创建实例"] == "ExtSupport1TimerCreate"
    assert mapping["类_时钟.创建"] == "ExtSupport1TimerM01"
    assert mapping["类_环境存取.取运行目录"] == "ExtSupport1EnvM06"
    assert mapping["类_FTP.创建"] == "ExtSupport1FtpCreate"
    assert mapping["ADSL拨号类.创建"] == "ExtSupport1AdslCreate"
    symbols = {item.display_name: item.name for item in _manifest().parse_symbols().functions}
    for display_name, symbol in symbols.items():
        if display_name.startswith(tuple(f"{name}." for name in _header_contract())):
            assert mapping[display_name] == symbol


def test_generated_code_references_class_module_symbols():
    program = _program()
    routine = next(program.all_subroutines())
    routine.variables = [
        Variable(name="时钟", type=DataType("长整数型")),
        Variable(name="环境", type=DataType("长整数型")),
        Variable(name="文本", type=DataType("文本型")),
    ]
    routine.statements = [
        Statement(text="时钟 = 类_时钟.创建实例 ()"),
        Statement(text="类_时钟.置周期 (时钟, 100)"),
        Statement(text="环境 = 类_环境存取.创建 ()"),
        Statement(text="文本 = 类_环境存取.取运行目录 (环境)"),
        Statement(text="类_环境存取.释放 (环境)"),
        Statement(text="类_时钟.释放 (时钟)"),
    ]
    assert validate_function_calls(program) == ()
    project = CppGenerator().generate(program, ROOT)
    assert not project.diagnostics
    content = "\n".join(item.content for item in project.files)
    for symbol in ("ExtSupport1TimerCreate", "ExtSupport1TimerM04", "ExtSupport1EnvCreate",
                   "ExtSupport1EnvM06", "ExtSupport1EnvRelease", "ExtSupport1TimerRelease"):
        assert symbol in content
    assert '#include "ext_support_1_class_timer.h"' in content
    assert '#include "ext_support_1_class_env.h"' in content


def test_class_module_call_argument_count_is_validated():
    program = _program()
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text="类_环境存取.取运行目录 ()")]
    issues = validate_function_calls(program)
    assert [issue.code for issue in issues] == ["call_argument_count"]


def test_class_variable_declares_and_auto_releases():
    """声明即创建 + 函数退出自动释放：类变量配 RAII 句柄守卫。"""
    program = _program()
    routine = next(program.all_subroutines())
    routine.variables = [
        Variable(name="时钟", type=DataType("类_时钟")),
        Variable(name="静态时钟", type=DataType("类_时钟"), is_static=True),
        Variable(name="时钟数组", type=DataType("类_时钟"), is_array=True),
    ]
    routine.statements = [Statement(text="时钟.置周期 (100)")]
    assert validate_function_calls(program) == ()
    project = CppGenerator().generate(program, ROOT)
    assert not project.diagnostics
    content = "\n".join(item.content for item in project.files)
    # 声明即创建
    assert "ExtSupport1TimerHandle 时钟 = ExtSupport1TimerCreate();" in content
    assert "时钟.置周期" not in content
    assert "ExtSupport1TimerM04 (时钟, 100);" in content
    # 函数退出自动释放：普通与静态变量有守卫，数组变量没有创建语义也无守卫
    assert "const SuLangLibraryHandleGuard 时钟_guard{ &时钟, &ExtSupport1TimerRelease };" in content
    assert "static const SuLangLibraryHandleGuard 静态时钟_guard" \
        "{ &静态时钟, &ExtSupport1TimerRelease };" in content
    assert "时钟数组_guard" not in content
    assert content.count("struct SuLangLibraryHandleGuard") == 1
    assert '#include "ext_support_1_class_timer.h"' in content


def test_global_class_variable_auto_releases_at_exit():
    """全局类变量同样声明即创建，进程退出时由命名空间作用域守卫释放。"""
    program = _program()
    assembly = program.assemblies[0]
    assembly.global_variables.append(Variable(name="全局时钟", type=DataType("类_时钟")))
    project = CppGenerator().generate(program, ROOT)
    assert not project.diagnostics
    content = "\n".join(item.content for item in project.files)
    assert "ExtSupport1TimerHandle 全局时钟 = ExtSupport1TimerCreate();" in content
    assert "const SuLangLibraryHandleGuard 全局时钟_guard{ &全局时钟, &ExtSupport1TimerRelease };" in content


def test_types_header_defines_handle_guard():
    """守卫类型是支持库公共类型头的一部分，对全部类模块可用。"""
    text = (INCLUDE / "ext_support_1_types.h").read_text(encoding="utf-8")
    assert "struct ExtSupport1HandleGuard" in text
    assert "release(*handle)" in text


@pytest.mark.parametrize("header", CLASS_HEADERS, ids=lambda path: path.stem)
def test_class_header_contract_is_parseable(header: Path):
    from modules.header_parser import HeaderParser

    result = HeaderParser().parse_file(header)
    assert not result.diagnostics
    assert result.functions
    class_match = re.search(r"^// @class\s+(.+)$", header.read_text(encoding="utf-8"), re.MULTILINE)
    assert class_match is not None
    prefix = f"{class_match.group(1).strip()}."
    for function in result.functions:
        assert function.display_name.startswith(prefix)
