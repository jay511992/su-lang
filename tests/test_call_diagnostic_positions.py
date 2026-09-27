"""函数调用诊断保留语句字符列，覆盖嵌套、返回、赋值及空参数。"""

import pytest

from model.ast import DataType, Parameter, Statement, Subroutine
from model.validator import ModelValidator
from modules.call_validation import extract_calls, validate_function_calls
from state.document import ProjectDocument


@pytest.mark.parametrize("source, token", [
    ('输出调试文本 ("内容") 22', "22"),
    ('    输出调试文本 ("😀,内容", 123)', "123"),
    ('结果 = 输出调试文本 (123)', "123"),
    ('返回 (   输出调试文本 (123) )', "123"),
    ('调试输出 ("外层", 输出调试文本 (123))', "123"),
    ('如果 (输出调试文本 (123))', "123"),
    ('输出调试文本（“内容”，123）', "123"),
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


@pytest.mark.parametrize("name, arguments", [
    ("检查参数", ", , "),
    ("检查参数", '"错误", 空, 真'),
    ("输出调试文本", "1, 2, 3"),
])
def test_three_bad_parameters_produce_one_complete_diagnostic(name, arguments):
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [Statement(text=f"{name} ({arguments})")]
    program.assemblies[0].subroutines.append(Subroutine(
        name="检查参数", parameters=[Parameter(name=f"参数{number}", type=DataType("整数型")) for number in range(3)],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 1
    for number in range(1, 4):
        assert f"第 {number} 个参数" in issues[0].message


def test_separate_and_nested_calls_keep_separate_diagnostics():
    program = ProjectDocument.create_default().program
    routine = next(program.all_subroutines())
    routine.statements = [
        Statement(text="输出调试文本 (1, 输出调试文本 (2, 3))"),
        Statement(text="输出调试文本 (4, 5)"),
    ]
    issues = validate_function_calls(program)
    assert len(issues) == 3
    assert [issue.column for issue in issues[:2]] == [routine.statements[0].text.index(token) + 1 for token in ("1", "2")]
    assert issues[2].statement_id == routine.statements[1].id


def test_trailing_text_and_bad_arguments_share_one_call_diagnostic():
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(text="输出调试文本 (1, 2) 22")]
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
