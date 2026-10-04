"""系统关键词的界面入口、语法检查、格式化、类型推断和 C++ 转换回归。"""

from compiler.cpp_generator import CppGenerator
from model.ast import Statement
from model.project_templates import create_project
from modules.call_validation import ValueType, _FunctionResolver, _infer_expression_type
from modules.code_punctuation import normalize_code_spacing
from modules.source_syntax import SourceSyntaxValidator
from modules.syntax_registry import build_syntax_registry
from modules.system_keywords import translate_system_keywords
from ui.panels import ProjectPanel


def test_expression_keywords_translate_to_cpp_without_touching_protected_text():
    source = '真值 = 真 且 数值 大于 1 或 数值 小于或等于 10 // 假 不等于'
    assert translate_system_keywords(source) == (
        '真值 = true && 数值 > 1 || 数值 <= 10 // 假 不等于'
    )
    assert translate_system_keywords('文本 = "真 或 假 大于"') == '文本 = "真 或 假 大于"'
    assert translate_system_keywords("大于计数 = 1 ' 假 或 真") == "大于计数 = 1 ' 假 或 真"


def test_generator_translates_infix_keywords_and_keeps_function_style_commands():
    generator = CppGenerator()
    assert generator._expression("真") == "true"
    assert generator._expression("假") == "false"
    assert generator._expression("数值 大于 1 且 数值 小于或等于 10") == (
        "数值 > 1 && 数值 <= 10"
    )
    assert generator._expression("左值 等于 右值 或 左值 不等于 0") == (
        "左值 == 右值 || 左值 != 0"
    )
    assert generator._expression("等于 (左值, 右值)") == "(左值 == 右值)"


def test_project_flow_condition_generates_translated_cpp():
    program = create_project("console", name="系统关键词生成")
    routine = program.assemblies[0].subroutines[0]
    routine.statements = [
        Statement(text=".如果 (真 且 2 大于 1)"),
        Statement(text='    打印输出 ("真 或 假")'),
        Statement(text=".如果结束 ()"),
    ]

    source = next(
        item.content
        for item in CppGenerator().generate(program).files
        if item.relative_path.endswith(".cpp")
    )

    assert "if (true && 2 > 1)" in source
    assert 'std::cout << "真 或 假"' in source


def test_source_syntax_accepts_keywords_and_reports_missing_right_operand():
    valid = (
        "结果 = a 大于 b 且 c 不等于 假",
        ".如果 (非 假 或 a 小于或等于 b)",
        "结果 = 等于 (a, b)",
    )
    assert all(SourceSyntaxValidator().analyze(source).issue is None for source in valid)
    issue = SourceSyntaxValidator().analyze("结果 = a 大于").issue
    assert issue is not None
    assert issue.code == "syntax_missing_operand"


def test_keyword_spacing_and_type_inference_share_the_same_definitions():
    assert normalize_code_spacing("结果=a大于计数") == "结果 = a大于计数"
    assert normalize_code_spacing("结果=a 大于 b 且 非 假") == "结果 = a 大于 b 且 非 假"
    resolver = _FunctionResolver()
    symbols = {
        "a": ValueType("整数型", is_lvalue=True),
        "b": ValueType("整数型", is_lvalue=True),
    }
    inferred = _infer_expression_type("a 大于 b 且 真", resolver, symbols, {})
    assert inferred == ValueType("逻辑型")


def test_system_syntax_panel_and_completion_expose_keyword_category(qtbot):
    panel = ProjectPanel()
    qtbot.addWidget(panel)
    tree = panel.syntax_tree
    category = next(
        tree.topLevelItem(index)
        for index in range(tree.topLevelItemCount())
        if tree.topLevelItem(index).text(0) == "系统关键词"
    )
    names = {category.child(index).text(0) for index in range(category.childCount())}
    assert {"真", "假", "大于", "小于", "等于", "不等于", "或", "且"} <= names

    entries = build_syntax_registry().completion_entries()
    keyword_entries = {item[1] for item in entries if item[6] == "系统关键词"}
    assert names == keyword_entries
