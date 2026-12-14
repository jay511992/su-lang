"""易源码语法预检覆盖多余符号，诊断保留原文字符位置。"""

import pytest

from model.ast import DataType, Parameter, Statement, Subroutine
from model.validator import ModelValidator
from modules.call_validation import validate_function_calls
from modules.source_syntax import SourceSyntaxValidator
from state.document import ProjectDocument


@pytest.mark.parametrize("suffix", ["、、", "，", "。", "；；", "@", "\\"])
def test_call_suffix_punctuation_is_rejected_before_build(suffix):
    source = f'    输出调试文本 ("大撒大撒", 取主机名 ()) {suffix}'
    program = ProjectDocument.create_default().program
    statement = Statement(text=source)
    next(program.all_subroutines()).statements = [statement]

    issues = validate_function_calls(program)

    assert len(issues) == 1
    assert issues[0].column == source.index(suffix) + 1
    assert suffix in issues[0].message
    model_issue = next(issue for issue in ModelValidator().validate(program) if issue.code == issues[0].code)
    assert model_issue.node_id == statement.id
    assert model_issue.column == issues[0].column


@pytest.mark.parametrize("source, token, code", [
    ('输出调试文本 ("内容")、、', '、', 'syntax_trailing_text'),
    ('结果 = 取主机名 ()、、', '、', 'syntax_trailing_text'),
    ('返回 (取主机名 ())、、', '、', 'syntax_trailing_text'),
    ('.如果 (真)、、', '、', 'syntax_trailing_text'),
    ('打印输出 ("内容")。。', '。', 'syntax_trailing_text'),
    ('调试输出 (取值 ()、、)', '、', 'syntax_expected_separator'),
    ('调试输出 (1 2)', '2', 'syntax_expected_separator'),
    ('调试输出 (1 + )', '+', 'syntax_missing_operand'),
    ('结果 = 1 +', '+', 'syntax_missing_operand'),
    ('结果 =', '=', 'syntax_missing_operand'),
    ('调试输出 (1 + / 2)', '/', 'syntax_unexpected_token'),
    ('结果 = 取值 ().', '.', 'syntax_missing_member'),
    ('结果 = #', '#', 'syntax_missing_reference'),
    ('结果 = 真 ? 1', '?', 'syntax_missing_colon'),
    ('输出调试文本 ("内容"', '(', 'syntax_unclosed_bracket'),
    ('输出调试文本 ("内容"))', ')', 'syntax_unexpected_bracket'),
    ('调试输出 (数组[1))', ')', 'syntax_unexpected_bracket'),
    ('输出调试文本 ("内容)', '"', 'syntax_unclosed_string'),
    ('输出调试文本（“内容）', '“', 'syntax_unclosed_string'),
    ('结果 = 1 @ 2', '@', 'syntax_trailing_text'),
    ('取主机名 () 其他函数 ()', '其他', 'syntax_trailing_text'),
])
def test_syntax_errors_keep_original_character_columns(source, token, code):
    source = '    ' + source
    issue = SourceSyntaxValidator().analyze(source).issue
    assert issue is not None
    assert issue.code == code
    expected = source.rindex(')') if source.endswith('))') and '数组' not in source else source.index(token)
    assert issue.column == expected + 1


@pytest.mark.parametrize("source", [
    '', '   ', '// 任意符号：、、 ) “', "' 备注：、、 )",
    '输出调试文本 ("、、@\\\\(")',
    '输出调试文本 ("http://主机名/路径")',
    '输出调试文本 ("内容\\\"、、\\\"")',
    '输出调试文本（“中文、、”，取主机名()）',
    '输出调试文本（"混用括号")',
    '输出调试文本 ("内容") // 、、 )',
    "输出调试文本 (\"内容\") ' 尾备注：、、 (",
    '调试输出 ({1, 2, 3}, 数组[1], 对象.成员)',
    '结果 = 取数 () + 另一个 () * (3 - 1)',
    '结果 = 取数组 ()[1] + 取对象 ().成员',
    '对象.方法 ("内容")', '对象->方法 ()', '名称空间::函数 ()',
    '结果 = 条件 ? 取数 () : 另一个 ()',
    '结果 = 0xFF + 0b10 + .5 + 1.5e-2 + 3LL',
    '结果 += 取数 ()', '数组[1] = 2', '结果 = 2 × 3',
    '返回 (取数 () + 1)', '返回 1 + 2', '返回 ()',
    '.如果 (取数 () >= 1 && 真)', '.如果结束 ()', '.else if (true)',
    '变量循环首 (1, 10, 1, 次数)', '计次循环首 (10, )',
    '可选参数函数 (, 2, )', '取主机名 ();', '#图片1', '#2000',
    '打印输出 "内容"', '打印输出 (1) + 2', '返回 (1) + 2', '等待输入',
    '调试输出 (/* (、、 */ 1)', "调试输出 ('a')",
])
def test_valid_syntax_keeps_literals_comments_and_expressions(source):
    validator = SourceSyntaxValidator()
    result = validator.analyze(source)
    assert result.issue is None, result.issue
    assert result.complete
    assert len(result.text) == len(source)
    assert validator.finish() is None


def test_syntax_and_three_bad_parameters_share_one_call_diagnostic():
    """语法尾随文本与三个坏参数合并为一条诊断。

    调试输出函数已放宽为通用型可变参数，改用严格的“检查参数”子程序承载。
    """
    program = ProjectDocument.create_default().program
    source = '检查参数 ("甲", "乙", "丙")、、'
    next(program.all_subroutines()).statements = [Statement(text=source)]
    program.assemblies[0].subroutines.append(Subroutine(
        name='检查参数',
        parameters=[Parameter(name=f'参数{number}', type=DataType('整数型')) for number in range(3)],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].column == source.index('"甲"') + 1
    assert all(f'第 {number} 个参数' in issues[0].message for number in (1, 2, 3))
    assert '多余内容：、、' in issues[0].message


def test_nested_calls_and_separate_statements_keep_individual_diagnostics():
    """嵌套调用与独立语句各自产生诊断，列号与语句归属正确。"""
    program = ProjectDocument.create_default().program
    sources = ['调试输出 (检查参数 ("甲"), 检查参数 ("乙"))', '取主机名 ()、、']
    statements = [Statement(text=source) for source in sources]
    next(program.all_subroutines()).statements = statements
    program.assemblies[0].subroutines.append(Subroutine(
        name='检查参数', parameters=[Parameter(name='参数0', type=DataType('整数型'))],
    ))
    issues = validate_function_calls(program)
    assert len(issues) == 3
    assert issues[0].column == sources[0].index('"甲"') + 1
    assert issues[1].column == sources[0].index('"乙"') + 1
    assert issues[2].statement_id == statements[1].id


def test_broken_delimiters_suppress_cascading_argument_errors():
    program = ProjectDocument.create_default().program
    source = '输出调试文本 (1, 2, 3'
    next(program.all_subroutines()).statements = [Statement(text=source)]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert issues[0].code == 'syntax_unclosed_bracket'


@pytest.mark.parametrize('source', ['调试输出 (1 /* 未闭合备注', '输出调试文本 (1) /* 未闭合备注'])
def test_unclosed_comment_does_not_duplicate_call_diagnostics(source):
    """未闭合备注只报一条语法诊断，不重复产生参数错误。"""
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(text=source)]
    issues = validate_function_calls(program)
    assert len(issues) == 1
    assert '块备注缺少结束标记' in issues[0].message


def test_block_remarks_preserve_later_code_and_original_column():
    validator = SourceSyntaxValidator()
    assert validator.analyze('/* 备注开始', 'first').issue is None
    assert validator.analyze('任意无效字符：、、 (( “', 'middle').issue is None
    source = '“ 备注结束 */ 输出调试文本（“内容”）、、'
    result = validator.analyze(source, 'last')
    assert result.issue is not None
    assert result.issue.column == source.index('、') + 1
    assert result.text.startswith(' ' * source.index('输出'))
    assert validator.finish() is None


def test_unclosed_remark_is_reported_at_opening_statement_and_resets_per_routine():
    program = ProjectDocument.create_default().program
    first = Statement(text='  /* 未闭合备注')
    next(program.all_subroutines()).statements = [first, Statement(text='(、、')]
    second = Statement(text='取主机名 ()、、')
    program.assemblies[0].subroutines.append(Subroutine(name='其他函数', statements=[second]))
    issues = validate_function_calls(program)
    assert [(issue.code, issue.statement_id, issue.column) for issue in issues] == [
        ('syntax_unclosed_comment', first.id, 3),
        ('syntax_trailing_text', second.id, second.text.index('、') + 1),
    ]


def test_embedded_cpp_is_not_checked_as_sulang():
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(kind='cpp_embed', text='int values[] = {1, 2};')]
    assert validate_function_calls(program) == ()


@pytest.mark.parametrize('source', ['结果 = ' + '(' * 1500, '结果 = ' + '真 ? 1 : ' * 1500 + '2'])
def test_extreme_nesting_produces_diagnostic_instead_of_crashing(source):
    result = SourceSyntaxValidator().analyze(source)
    assert result.issue is not None
    assert result.issue.code == 'syntax_nesting_limit'


def test_long_flat_expression_does_not_consume_parser_recursion():
    source = '结果 = ' + ' + '.join(['1'] * 2000)
    assert SourceSyntaxValidator().analyze(source).issue is None


@pytest.mark.parametrize('source', [
    ".如果真 (参数_初始缓存大小 ≤ 0)",
    ".如果真 (参数_值 ≥ 1 且 参数_值 ≠ 2)",
    ".' 如果真 (匿名局部变量_3 ＝ 98)",
    ".' 判断循环尾 ()",
    "参数_值 [匿名局部变量_3].置指针 (匿名局部变量_1 [匿名局部变量_3])",
])
def test_imported_e_source_quirks_pass_preflight(source):
    """易模块里的数学关系符、点单引号备注及数组元素成员调用不应误报。"""
    assert SourceSyntaxValidator().analyze(source).issue is None


def test_branches_loops_and_hash_references_still_pass_project_preflight():
    program = ProjectDocument.create_default().program
    next(program.all_subroutines()).statements = [Statement(text=source) for source in (
        '.判断开始 (真)', '    .判断循环首 (真)', '        输出调试文本 ("内容")',
        '        .跳出循环 ()', '    .判断循环尾 ()', '.默认 ()',
        '    .计次循环首 (3, )', '        调试输出 (#常量)', '    .计次循环尾 ()',
        '.判断结束 ()',
    )]
    assert ModelValidator().validate(program) == []
