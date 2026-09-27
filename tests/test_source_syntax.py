"""易源码语法预检覆盖多余符号，诊断保留原文字符位置。"""

import pytest

from model.ast import Statement
from model.validator import ModelValidator
from modules.call_validation import validate_function_calls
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
