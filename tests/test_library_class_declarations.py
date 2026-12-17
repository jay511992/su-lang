"""支持库类模块：声明类类型变量后直接用 对象.方法 调用。"""

from __future__ import annotations

from pathlib import Path

import pytest

from compiler.cpp_generator import CppGenerator
from model.ast import DataType, Statement, Variable
from model.data_types import library_class_names, resolve_type, type_choices
from model.project_templates import create_project
from modules.call_validation import validate_function_calls
from modules.library_classes import load_library_classes
from modules.loader import ModuleRegistry
from modules.manifest import ModuleManifest
from modules.syntax_registry import build_syntax_registry

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "lib" / "ext_support_1"
CLASS_NAMES = (
    "ADSL拨号类", "类_APIHOOK", "类_CPU信息", "类_环境存取", "类_FTP", "类_钩子",
    "类_日志输出", "类_内存", "类_POST数据类", "类_脚本组件", "类_系统服务",
    "类_系统信息", "类_任务栏", "类_线程池", "类_时钟", "类_托盘", "类_系统音量",
    "类_json",
)


def _program() -> object:
    program = create_project("console", name="类声明测试")
    program.module_references = [ModuleManifest.load(LIBRARY / "ext_support_1.sulib").to_reference()]
    return program


def test_manifest_exposes_class_modules_with_methods():
    symbols = ModuleManifest.load(LIBRARY / "ext_support_1.sulib").parse_symbols()
    assert not symbols.diagnostics
    assert {item.name for item in symbols.classes} == set(CLASS_NAMES)
    assert sum(len(item.methods) for item in symbols.classes) == 295
    timer = next(item for item in symbols.classes if item.name == "类_时钟")
    assert timer.handle == "ExtSupport1TimerHandle"
    assert {item.display_name for item in timer.methods} == {"创建", "取周期", "销毁", "置周期"}
    assert all(not any(p.name == "self" for p in item.parameters) for item in timer.methods)


def test_library_classes_load_with_lifecycle_symbols():
    classes = load_library_classes(_program())
    assert len(classes) == 18
    # 295 个声明方法 + 18 个「释放」生命周期方法。
    assert sum(len(item.methods) for item in classes) == 313
    timer = next(item for item in classes if item.name == "类_时钟")
    assert timer.create_symbol == "ExtSupport1TimerCreate"
    assert timer.release_symbol == "ExtSupport1TimerRelease"
    assert timer.method("置周期").symbol == "ExtSupport1TimerM04"
    assert timer.method("释放").symbol == "ExtSupport1TimerRelease"


def test_class_names_are_selectable_and_resolve_to_custom_types():
    program = _program()
    names = library_class_names(program)
    assert set(names) == set(CLASS_NAMES)
    assert set(CLASS_NAMES) <= set(type_choices(program))
    resolved = resolve_type(program, "类_时钟", DataType(""), False)
    assert resolved.is_custom and resolved.qualified_name == "类_时钟"

    registry = ModuleRegistry()
    registry.modules["ext-support-1"] = ModuleManifest.load(LIBRARY / "ext_support_1.sulib")
    assert set(CLASS_NAMES) <= set(build_syntax_registry(registry).primary_names("library_type"))


def _class_program() -> object:
    program = _program()
    routine = next(program.all_subroutines())
    routine.variables = [
        Variable(name="时钟", type=DataType("类_时钟", "类_时钟", True)),
        Variable(name="周期", type=DataType("整数型")),
        Variable(name="环境", type=DataType("类_环境存取", "类_环境存取", True)),
        Variable(name="文本", type=DataType("文本型")),
    ]
    routine.statements = [
        Statement(text="时钟.置周期 (100)"),
        Statement(text="周期 = 时钟.取周期 ()"),
        Statement(text="文本 = 环境.取运行目录 ()"),
        Statement(text="时钟.释放 ()"),
    ]
    return program


def test_object_method_calls_pass_validation():
    program = _class_program()
    assert validate_function_calls(program, ROOT) == ()


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("时钟.置周期 (\"x\")", "call_argument_type"),
        ("时钟.置周期 ()", "call_argument_count"),
        ("时钟.不存在的方法 ()", "class_method_call"),
    ],
)
def test_object_method_call_errors_are_reported(text: str, code: str):
    program = _class_program()
    next(program.all_subroutines()).statements = [Statement(text=text)]
    issues = validate_function_calls(program, ROOT)
    assert code in {issue.code for issue in issues}


def test_generated_code_creates_instance_and_injects_handle():
    program = _class_program()
    project = CppGenerator().generate(program, ROOT)
    assert not project.diagnostics
    content = "\n".join(item.content for item in project.files)
    assert "ExtSupport1TimerHandle 时钟 = ExtSupport1TimerCreate();" in content
    assert "ExtSupport1EnvHandle 环境 = ExtSupport1EnvCreate();" in content
    assert "ExtSupport1TimerM04 (时钟, 100)" in content
    assert "ExtSupport1TimerM02 (时钟)" in content
    assert "ExtSupport1EnvM06 (环境)" in content
    assert "ExtSupport1TimerRelease (时钟)" in content
    assert '#include "ext_support_1_class_timer.h"' in content
    assert '#include "ext_support_1_class_env.h"' in content


def test_nested_object_method_calls_are_rewritten():
    program = _class_program()
    next(program.all_subroutines()).statements = [
        Statement(text="时钟.置周期 (时钟.取周期 ())"),
    ]
    assert validate_function_calls(program, ROOT) == ()
    content = CppGenerator().generate(program, ROOT).files[0].content
    assert "ExtSupport1TimerM04 (时钟, ExtSupport1TimerM02 (时钟))" in content


def test_legacy_dotted_commands_remain_available():
    program = _program()
    routine = next(program.all_subroutines())
    routine.variables = [Variable(name="对象", type=DataType("长整数型"))]
    routine.statements = [
        Statement(text="对象 = 类_时钟.创建实例 ()"),
        Statement(text="类_时钟.置周期 (对象, 100)"),
        Statement(text="类_时钟.释放 (对象)"),
    ]
    assert validate_function_calls(program, ROOT) == ()
    content = CppGenerator().generate(program, ROOT).files[0].content
    assert "ExtSupport1TimerCreate ()" in content
    assert "ExtSupport1TimerM04 (对象, 100)" in content
