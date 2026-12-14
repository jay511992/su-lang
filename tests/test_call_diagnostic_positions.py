"""函数调用诊断保留语句字符列，覆盖嵌套、返回、赋值及空参数。"""

import pytest

from model.ast import Assembly, DataType, Parameter, Statement, Subroutine, Variable
from model.validator import ModelValidator
from modules.call_validation import extract_calls, validate_function_calls
from state.document import ProjectDocument


@pytest.mark.parametrize("source, token", [
    ('输出调试文本 ("内容") 22', "22"),
    ('输出调试文本 ()', ")"),
])
def test_call_validation_reports_exact_source_column(source, token):
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    statement = Statement(text=source)
    routine.statements = [statement]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].column == source.index(token) + 1
    model_issue = next(issue for issue in ModelValidator().validate(program) if issue.code == issues[0].code)
    assert model_issue.column == issues[0].column


@pytest.mark.parametrize("source", [
    '输出调试文本 ("内容", 123)',
    '结果 = 输出调试文本 (123)',
    '返回 (   输出调试文本 (123) )',
    '调试输出 ("外层", 输出调试文本 (123))',
    '如果 (输出调试文本 (123))',
    '输出调试文本 (“内容”，123)',
])
def test_debug_output_text_accepts_general_values(source):
    """输出调试文本已放宽为通用型，基本类型实参不应误报类型错误。"""
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(text=source)]
    assert validate_function_calls(program) == ()


def test_debug_output_text_still_rejects_arrays():
    """通用型仍不接受数组；放宽参数类型不等于放宽容器。"""
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.variables = [Variable(name="数组变量", type=DataType("整数型"), is_array=True)]
    routine.statements = [Statement(text="输出调试文本 (数组变量)")]
    issues = validate_function_calls(program)
    assert any(issue.code == "call_argument_type" for issue in issues)


def test_excluded_module_assembly_calls_do_not_reach_project_diagnostics():
    """模块引用内部调用诊断不进入当前项目预检。"""
    program = ProjectDocument.create_default().program
    assembly = program.assemblies[0]
    next(program.all_subroutines()).statements = [Statement(text="输出调试文本 ( , )")]
    assert validate_function_calls(program)
    assert validate_function_calls(program, excluded_assembly_ids={assembly.id}) == ()
    assert not [
        issue for issue in ModelValidator().validate(
            program,
            excluded_call_assembly_ids={assembly.id},
        )
        if issue.code.startswith("call_")
    ]


def test_empty_arguments_share_one_diagnostic_at_first_error():
    source = "输出调试文本 ( , )"
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(text=source)]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].column == source.index(",") + 1
    assert "第 1 个参数" in issues[0].message
    assert "第 2 个参数" in issues[0].message


def test_argument_spans_ignore_nested_and_quoted_commas():
    source = '调试输出 ("😀,甲", 内层 (1, 2), {3, 4}, )'
    outer, inner = extract_calls(source)
    assert outer.arguments == ('"😀,甲"', '内层 (1, 2)', '{3, 4}', '')
    assert outer.argument_starts == (source.index('"'), source.index('内层'), source.index('{'), len(source) - 1)
    assert inner.argument_starts == (source.index("1"), source.index("2"))


@pytest.mark.parametrize("source, token, code", [
    ('检查参数 ()', ')', 'call_argument_count'),
    ('检查参数 (1, 2)', '2', 'call_argument_count'),
    ('检查参数 (空)', '空', 'call_argument_null'),
    ('检查参数 (1)', '1', 'call_argument_reference'),
    ('检查参数 ("内容")', '"', 'call_argument_type'),
])
def test_project_call_argument_diagnostics_keep_their_columns(source, token, code):
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text=source)]
    program.assemblies[0].subroutines.append(Subroutine(
        name="检查参数", parameters=[Parameter(
            name="输入", type=DataType("整数型"), is_by_ref=code == "call_argument_reference",
        )],
    ))
    issue = next(issue for issue in validate_function_calls(program) if issue.code == code)
    assert issue.column == source.index(token) + 1


@pytest.mark.parametrize("arguments", [
    ", , ",
    '"错误", 空, 真',
    '"甲", "乙", "丙"',
])
def test_three_bad_parameters_produce_one_complete_diagnostic(arguments):
    """三个坏实参合并为一条诊断，消息覆盖全部参数序号。

    载体改为严格的“检查参数”子程序：调试输出函数已放宽为通用型可变参数，
    不再承担参数校验职责。
    """
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text=f"检查参数 ({arguments})")]
    program.assemblies[0].subroutines.append(Subroutine(
        name="检查参数", parameters=[Parameter(name=f"参数{number}", type=DataType("整数型")) for number in range(3)],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 1
    for number in range(1, 4):
        assert f"第 {number} 个参数" in issues[0].message


def test_nullable_parameters_can_be_omitted_from_calls():
    """标记为可空的参数可以省略，不能按必填参数报数量错误。"""
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [
        Statement(text='取文本 ("a")'),
        Statement(text='解析 ("{}")'),
        Statement(text='解析 ("{}", , , )'),
    ]
    program.assemblies[0].subroutines.extend([
        Subroutine(
            name="取文本",
            parameters=[
                Parameter(name="路径", type=DataType("文本型"), is_nullable=True),
                Parameter(name="转义", type=DataType("逻辑型"), is_nullable=True),
                Parameter(name="Unicode", type=DataType("逻辑型"), is_nullable=True),
            ],
        ),
        Subroutine(
            name="解析",
            parameters=[
                Parameter(name="json文本", type=DataType("文本型")),
                Parameter(name="解析选项", type=DataType("整数型"), is_nullable=True),
                Parameter(name="错误代码", type=DataType("整数型"), is_nullable=True, is_by_ref=True),
                Parameter(name="错误位置", type=DataType("整数型"), is_nullable=True, is_by_ref=True),
            ],
        ),
    ])

    assert not [
        issue for issue in validate_function_calls(program)
        if issue.code == "call_argument_count"
    ]


def test_missing_required_parameter_still_reports_argument_count():
    """省略可空参数不能放过真正缺失的必填参数。"""
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text="解析 ()")]
    program.assemblies[0].subroutines.append(Subroutine(
        name="解析",
        parameters=[
            Parameter(name="json文本", type=DataType("文本型")),
            Parameter(name="解析选项", type=DataType("整数型"), is_nullable=True),
        ],
    ))

    issues = validate_function_calls(program)
    assert [issue.code for issue in issues] == ["call_argument_count"]
    assert "1 至 2 个" in issues[0].message


def test_separate_and_nested_calls_keep_separate_diagnostics():
    """嵌套调用与独立调用各自产生诊断，列号与语句归属正确。

    调试输出函数已放宽为通用型可变参数，改用严格的“检查参数”子程序承载。
    """
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [
        Statement(text='检查参数 ("a", 检查参数 ("b", "c"))'),
        Statement(text='检查参数 ("d", "e")'),
    ]
    program.assemblies[0].subroutines.append(Subroutine(
        name="检查参数",
        parameters=[Parameter(name=f"参数{number}", type=DataType("整数型")) for number in range(2)],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 3
    assert [issue.column for issue in issues[:2]] == [routine.statements[0].text.index(token) + 1 for token in ('"a"', '"b"')]
    assert issues[2].statement_id == routine.statements[1].id


def test_trailing_text_and_bad_arguments_share_one_call_diagnostic():
    """坏参数与尾随文本合并到同一条调用诊断。"""
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text='检查参数 ("a", "b") 22')]
    program.assemblies[0].subroutines.append(Subroutine(
        name="检查参数",
        parameters=[Parameter(name=f"参数{number}", type=DataType("整数型")) for number in range(2)],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert "第 1 个参数" in issues[0].message
    assert "第 2 个参数" in issues[0].message
    assert "多余内容：22" in issues[0].message


@pytest.mark.parametrize("source", ["12321345来了", "    12321345来了"])
def test_unknown_plain_statement_is_reported_before_generation(source):
    """普通文本不能被生成器降级成注释后静默通过。"""
    program = ProjectDocument.create_default().program
    statement = Statement(text=source)
    next(program.all_subroutines()).statements = [statement]

    issues = validate_function_calls(program)

    assert len(issues) == 1
    assert issues[0].code == "syntax_unknown_statement"
    assert issues[0].column == len(source) - len(source.lstrip()) + 1
    assert "12321345来了" in issues[0].message
    model_issues = ModelValidator().validate(program)
    assert [(issue.code, issue.column) for issue in model_issues] == [
        ("syntax_unknown_statement", issues[0].column),
    ]

def test_class_internal_factory_and_inherited_qualified_calls_resolve():
    """类内可直接调本类/基类方法；模块工厂方法不应要求显式对象。"""
    program = ProjectDocument.create_default().program
    base = Assembly(name="BaseValue", is_class=True, subroutines=[
        Subroutine(name="取指针", return_type=DataType("整数型")),
    ])
    derived = Assembly(name="DerivedValue", is_class=True, base_class="BaseValue", subroutines=[
        Subroutine(name="_创建自值类型", return_type=DataType("整数型")),
        Subroutine(name="创建", statements=[
            Statement(text="_创建自值类型 ()"),
            Statement(text="BaseValue.取指针 ()"),
        ]),
    ])
    program.assemblies.extend((base, derived))
    assert validate_function_calls(program) == ()
