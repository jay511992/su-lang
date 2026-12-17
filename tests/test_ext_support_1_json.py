"""扩展支持库1 的 JSON 分类契约：声明覆盖、IDE 校验与代码生成。"""

from __future__ import annotations

from pathlib import Path

from compiler.cpp_generator import CppGenerator
from model.ast import DataType, Statement, Variable
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from modules.manifest import ModuleManifest

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "lib" / "ext_support_1"

# 支持库/扩展支持库1/类_json.txt 声明的 22 个成员方法；该文件不随仓库分发，
# 因此把名称内联为契约，避免测试依赖本机资料目录。
DECLARED_METHODS = (
    "成员数", "加成员", "解析", "清除", "取成员", "取成员文本", "取回对象",
    "取类型", "取属性", "取属性对象", "取属性数值", "取数据文本",
    "取所有属性名", "取所有属性值", "取通用属性", "删成员", "删属性",
    "属性是否存在", "置成员", "置属性", "置属性对象", "置属性数值",
)


def _manifest() -> ModuleManifest:
    return ModuleManifest.load(LIBRARY / "ext_support_1.sulib")


def _program() -> object:
    program = create_project("console", name="JSON契约测试")
    program.module_references = [_manifest().to_reference()]
    return program


def test_manifest_exposes_json_category_without_diagnostics():
    symbols = _manifest().parse_symbols()
    assert not symbols.diagnostics
    # 8 个程序集函数分类 + 18 个类模块分类，共 614 个命令。
    assert len(symbols.functions) == 614
    assert len(symbols.categories) == 26
    assert "类模块·类_json" in symbols.categories
    json_names = {item.display_name for item in symbols.functions
                  if item.category == "类模块·类_json"}
    # 22 个声明方法 + 创建/释放两个句柄生命周期命令。
    assert len(json_names) == 24
    assert {f"类_json.{method}" for method in DECLARED_METHODS} <= json_names


def test_json_return_and_parameter_contract():
    symbols = _manifest().parse_symbols()
    functions = {item.display_name: item for item in symbols.functions}
    assert functions["类_json.解析"].return_display_type == "逻辑型"
    assert functions["类_json.取数据文本"].return_display_type == "文本型"
    assert functions["类_json.取属性数值"].return_display_type == "双精度小数型"
    assert functions["类_json.取成员"].return_display_type == "长整数型"

    parse = functions["类_json.解析"]
    labels = [item.display_name for item in parse.parameters]
    assert labels == ["对象", "JSON文本", "为对象", "错误原因"]
    assert not parse.parameters[0].is_nullable
    assert parse.parameters[2].is_nullable
    assert parse.parameters[3].is_by_ref and parse.parameters[3].is_nullable

    names = functions["类_json.取所有属性名"]
    assert any(item.display_type == "文本型数组" and item.is_by_ref
               for item in names.parameters)


def test_json_display_names_map_to_exported_cpp_symbols():
    program = _program()
    generator = CppGenerator()
    mapping = generator._build_library_symbol_map(program, ROOT)
    assert not generator._library_diagnostics
    assert mapping["类_json.创建"] == "ExtSupport1JsonCreate"
    assert mapping["类_json.解析"] == "ExtSupport1JsonParse"
    assert mapping["类_json.置属性数值"] == "ExtSupport1JsonSetAttributeNumber"
    assert len([name for name in mapping if name.startswith("类_json.")]) >= 24


def test_class_json_calls_pass_project_validation():
    program = _program()
    routine = next(program.all_subroutines())
    routine.variables = [
        Variable(name="对象", type=DataType("长整数型")),
        Variable(name="错误原因", type=DataType("文本型")),
        Variable(name="属性名数组", type=DataType("文本型"), is_array=True),
    ]
    routine.statements = [
        Statement(text="对象 = 类_json.创建 ()"),
        Statement(text='类_json.解析 (对象, "{\\"a\\":1}", 真, 错误原因)'),
        Statement(text='信息框 (类_json.取数据文本 (对象))'),
        Statement(text="类_json.取所有属性名 (对象, 属性名数组)"),
        Statement(text="类_json.释放 (对象)"),
    ]
    assert validate_function_calls(program) == ()
