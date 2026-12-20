"""易工程导出源码的兼容解析回归。"""

from __future__ import annotations

from pathlib import Path

from model.ast import Assembly, DataType, Parameter, Program, Subroutine
from model.data_types import resolve_type
from services.e_module_import import merge_e_module
from services.e_project_import import EProjectConversion
from storage.source_serializer import SourceSerializer


def test_declaration_accepts_space_flags_and_trailing_remarks() -> None:
    source = """.版本 2

.程序集 测试程序集

.子程序 取结果, 整数型, 公开, 返回结果

.参数 参数_错误代码, 整数型, 参考 可空, “JSON_”开头常量
.局部变量 缓存, 文本型, , "0"

返回 (0)
"""
    program = SourceSerializer().deserialize(source)
    routine = program.assemblies[0].subroutines[0]

    assert routine.parameters[0].is_by_ref is True
    assert routine.parameters[0].is_nullable is True
    assert routine.parameters[0].remark == "“JSON_”开头常量"
    assert routine.variables[0].remark == '"0"'


def test_dot_comment_and_legacy_judge_command_are_accepted() -> None:
    source = """.版本 2

.程序集 测试程序集

.子程序 判断, , 公开

.' 判断循环首 (计数 ≠ 0)
'
.' 判断循环尾 ()
.判断开始断 (计数 ＝ 1)
.判断 (计数 ＝ 2)
.判断结束
返回 ()
"""
    program = SourceSerializer().deserialize(source)
    texts = [item.text for item in program.assemblies[0].subroutines[0].statements]

    assert any("判断循环首" in item for item in texts)
    assert any("判断开始断" in item for item in texts)
    edited = SourceSerializer().deserialize_statements("\n".join(texts))
    assert [item.text for item in edited] == texts


def test_generic_type_is_resolvable() -> None:
    program = Program(name="测试")

    resolved = resolve_type(program, "通用型", DataType("通用型"), False)

    assert resolved.name == "通用型"


def test_class_modules_can_reuse_initializer_names(tmp_path: Path) -> None:
    module = Program(name="类模块")
    module.assemblies.extend([
        Assembly(
            name="类一",
            is_class=True,
            subroutines=[Subroutine(name="_初始化")],
        ),
        Assembly(
            name="类二",
            is_class=True,
            subroutines=[Subroutine(name="_初始化")],
        ),
    ])
    module.assemblies[0].subroutines[0].parameters.append(
        Parameter(name="参数_值", type=DataType("通用型"))
    )

    result = merge_e_module(
        Program(name="主项目"),
        EProjectConversion(program=module),
        "类模块",
        tmp_path,
    )

    names = [assembly.name for assembly in result.program.assemblies]
    assert names == ["类一", "类二"]
    assert [
        routine.name
        for assembly in result.program.assemblies
        for routine in assembly.subroutines
    ] == ["_初始化", "_初始化"]
