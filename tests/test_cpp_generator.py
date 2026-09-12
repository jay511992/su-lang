from compiler.cpp_generator import CppGenerator
from model.ast import Statement
from model.flow_ast import FlowIf, build_flow_ast


def test_system_operator_calls_translate_to_cpp():
    generator = CppGenerator()
    assert generator._expression("相加（1，相乘（2，3））") == "(1 + (2 * 3))"
    assert generator._expression("等于（相除（10，2），5）") == "((10 / 2) == 5)"
    assert generator._expression("位与（值，255）") == "(值 & 255)"
    assert generator._expression("取反（等于（值，0））") == "(!(值 == 0))"


def test_unknown_calls_are_preserved():
    generator = CppGenerator()
    assert generator._expression("自定义函数（参数）") == "自定义函数(参数)"


def test_extended_numeric_operators_translate_to_cpp():
    generator = CppGenerator()
    assert "std::floor" in generator._expression("整除（7，2）")
    assert "std::fmod" in generator._expression("求余数（7，2）")
    assert "std::round" in generator._expression("四舍五入（1.25，1）")
    assert "std::isfinite" in generator._expression("是否运算正确（值）")
    assert "std::rand" in generator._expression("取随机数（1，3）")
    assert "0xFFFF" in generator._expression("合并整数（低，高）")
    assert "0xFF" in generator._expression("合并短整数（低，高）")


def test_else_if_renders_as_one_cpp_conditional_chain():
    flow = build_flow_ast([
        Statement(text="如果（第一）"),
        Statement(text="否则如果（第二）"),
        Statement(text="否则（）"),
        Statement(text="结束如果（）"),
    ])
    assert isinstance(flow.nodes[0], FlowIf)

    rendered = CppGenerator()._render_if_chain(flow.nodes[0], 1)

    assert any("} else if (第二) {" in line for line in rendered)
    assert any("} else {" in line for line in rendered)
