"""函数调用参数数量与类型校验专项测试。"""

from compiler.build_manager import BuildManager
from model.ast import (
    Assembly,
    DataType,
    ModuleReference,
    Parameter,
    Program,
    Statement,
    Subroutine,
    Variable,
)
from model.build_configuration import BuildConfiguration
from model.validator import ModelValidator
from modules.call_validation import extract_calls, validate_function_calls
from state.document import ProjectDocument


def _program_with_call(
    target: Subroutine,
    text: str,
    *,
    variables: list[Variable] | None = None,
    caller_parameters: list[Parameter] | None = None,
) -> tuple[Program, Statement]:
    statement = Statement(text=text)
    caller = Subroutine(
        name="调用方",
        parameters=caller_parameters or [],
        variables=variables or [],
        statements=[statement],
    )
    program = Program(
        name="调用校验",
        assemblies=[Assembly(name="程序集1", subroutines=[target, caller])],
    )
    program.ensure_code_files()
    return program, statement


def _codes(program: Program) -> list[str]:
    return [item.code for item in validate_function_calls(program)]


def test_project_call_rejects_missing_and_extra_arguments():
    target = Subroutine(
        name="连接",
        parameters=[
            Parameter(name="地址", type=DataType("文本型")),
            Parameter(name="端口", type=DataType("整数型")),
        ],
    )

    missing, _ = _program_with_call(target, "连接（“localhost”）")
    extra, _ = _program_with_call(target, "连接（“localhost”，80，真）")

    assert _codes(missing) == ["call_argument_count"]
    assert _codes(extra) == ["call_argument_count"]


def test_project_call_checks_text_and_numeric_types():
    target = Subroutine(
        name="处理",
        parameters=[
            Parameter(name="名称", type=DataType("文本型")),
            Parameter(name="次数", type=DataType("整数型")),
        ],
    )
    accepted, _ = _program_with_call(
        target,
        "处理（文本变量，短整数变量）",
        variables=[
            Variable(name="文本变量", type=DataType("文本型")),
            Variable(name="短整数变量", type=DataType("短整数型")),
        ],
    )
    rejected, _ = _program_with_call(target, "处理（1，“三次”）")

    assert _codes(accepted) == []
    assert _codes(rejected) == ["call_argument_type", "call_argument_type"]


def test_input_parameter_is_recognized_inside_assignment_and_return_expression():
    """输入参数用于赋值或返回表达式中的调用时仍应参与类型判断。"""
    target = Subroutine(
        name="接收文本",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    caller = Subroutine(
        name="调用方",
        return_type=DataType("文本型"),
        parameters=[Parameter(name="输入参数", type=DataType("整数型"))],
        variables=[Variable(name="结果", type=DataType("文本型"))],
        statements=[
            Statement(text="结果 ＝ 接收文本（输入参数）"),
            Statement(text="返回（接收文本（输入参数））"),
        ],
    )
    program = Program(
        name="参数识别",
        assemblies=[Assembly(name="程序集1", subroutines=[target, caller])],
    )
    program.ensure_code_files()

    issues = validate_function_calls(program)

    assert [item.code for item in issues] == [
        "call_argument_type",
        "call_argument_type",
    ]
    assert all("实际 整数型" in item.message for item in issues)


def test_integer_literal_uses_smallest_safe_type():
    byte_target = Subroutine(
        name="接收字节",
        parameters=[Parameter(name="值", type=DataType("字节型"))],
    )
    accepted, _ = _program_with_call(byte_target, "接收字节（255）")
    rejected, _ = _program_with_call(byte_target, "接收字节（256）")

    assert _codes(accepted) == []
    assert _codes(rejected) == ["call_argument_type"]


def test_reference_parameter_requires_same_type_writable_variable():
    target = Subroutine(
        name="递增",
        parameters=[
            Parameter(name="数值", type=DataType("整数型"), is_by_ref=True),
        ],
    )
    literal, _ = _program_with_call(target, "递增（1）")
    narrow_variable, _ = _program_with_call(
        target,
        "递增（短整数变量）",
        variables=[Variable(name="短整数变量", type=DataType("短整数型"))],
    )
    exact_variable, _ = _program_with_call(
        target,
        "递增（整数变量）",
        variables=[Variable(name="整数变量", type=DataType("整数型"))],
    )

    assert _codes(literal) == ["call_argument_reference", "call_argument_type"]
    assert _codes(narrow_variable) == ["call_argument_type"]
    assert _codes(exact_variable) == []


def test_nullable_reference_still_requires_writable_variable():
    target = Subroutine(
        name="更新",
        parameters=[
            Parameter(
                name="文本",
                type=DataType("文本型"),
                is_by_ref=True,
                is_nullable=True,
            ),
        ],
    )
    program, _ = _program_with_call(target, "更新（空）")

    assert _codes(program) == ["call_argument_reference"]


def test_array_parameter_requires_array_variable():
    target = Subroutine(
        name="合并",
        parameters=[
            Parameter(name="项目", type=DataType("文本型"), is_array=True),
        ],
    )
    scalar, _ = _program_with_call(
        target,
        "合并（单项）",
        variables=[Variable(name="单项", type=DataType("文本型"))],
    )
    array, _ = _program_with_call(
        target,
        "合并（多项）",
        variables=[Variable(name="多项", type=DataType("文本型"), is_array=True)],
    )

    assert _codes(scalar) == ["call_argument_type"]
    assert _codes(array) == []


def test_qualified_global_from_other_assembly_can_be_checked():
    target = Subroutine(
        name="显示",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    caller = Subroutine(
        name="调用方",
        statements=[Statement(text="程序集1.显示（数据程序集.标题）")],
    )
    program = Program(
        name="跨程序集变量",
        assemblies=[
            Assembly(name="程序集1", subroutines=[target, caller]),
            Assembly(
                name="数据程序集",
                global_variables=[Variable(name="标题", type=DataType("文本型"))],
            ),
        ],
    )

    assert _codes(program) == []


def test_nullable_parameter_constraints_cover_null_and_nullable_variables():
    required = Subroutine(
        name="必填",
        parameters=[Parameter(name="文本", type=DataType("文本型"))],
    )
    optional = Subroutine(
        name="可空",
        parameters=[
            Parameter(name="文本", type=DataType("文本型"), is_nullable=True),
        ],
    )
    null_required, _ = _program_with_call(required, "必填（空）")
    null_optional, _ = _program_with_call(optional, "可空（空）")
    nullable_variable, _ = _program_with_call(
        required,
        "必填（可能为空）",
        caller_parameters=[
            Parameter(
                name="可能为空",
                type=DataType("文本型"),
                is_nullable=True,
            ),
        ],
    )

    assert _codes(null_required) == ["call_argument_null"]
    assert _codes(null_optional) == []
    assert _codes(nullable_variable) == ["call_argument_null"]


def test_nested_function_return_type_participates_in_outer_call():
    text_result = Subroutine(name="取文本", return_type=DataType("文本型"))
    int_result = Subroutine(name="取整数", return_type=DataType("整数型"))
    consumer = Subroutine(
        name="显示",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    caller = Subroutine(
        name="调用方",
        statements=[
            Statement(text="显示（取文本（））"),
            Statement(text="显示（取整数（））"),
        ],
    )
    program = Program(
        name="嵌套调用",
        assemblies=[
            Assembly(
                name="程序集1",
                subroutines=[text_result, int_result, consumer, caller],
            ),
        ],
    )

    assert _codes(program) == ["call_argument_type"]


def test_void_function_cannot_be_passed_as_argument():
    command = Subroutine(name="执行命令")
    consumer = Subroutine(
        name="接收整数",
        parameters=[Parameter(name="值", type=DataType("整数型"))],
    )
    caller = Subroutine(
        name="调用方",
        statements=[Statement(text="接收整数（执行命令（））")],
    )
    program = Program(
        name="无返回值调用",
        assemblies=[Assembly(name="程序集1", subroutines=[command, consumer, caller])],
    )

    assert _codes(program) == ["call_argument_type"]


def test_support_library_function_and_constant_types_are_read_from_header(tmp_path):
    include = tmp_path / "include"
    include.mkdir()
    (include / "sample.h").write_text(
        """
// @name 默认标题
#define SAMPLE_TITLE "提示"
// @name 默认字节
#define SAMPLE_BYTE 255

// @name 显示消息
// @return_type 逻辑型
// @param_name text 内容
// @param_type text 文本型
bool ShowMessage(const char* text);
""".strip(),
        encoding="utf-8",
    )
    routine = Subroutine(
        name="调用方",
        statements=[
            Statement(text="显示消息（#默认标题）"),
            Statement(text="接收字节（#默认字节）"),
            Statement(text="显示消息（1）"),
        ],
    )
    program = Program(
        name="支持库调用",
        assemblies=[Assembly(name="程序集1", subroutines=[routine])],
        module_references=[
            ModuleReference(
                name="示例库",
                module_id="sample",
                path=str(tmp_path),
                headers=["include/sample.h"],
            ),
        ],
    )
    byte_target = Subroutine(
        name="接收字节",
        parameters=[Parameter(name="值", type=DataType("字节型"))],
    )
    program.assemblies[0].subroutines.insert(0, byte_target)

    issues = validate_function_calls(program, tmp_path)

    assert [item.code for item in issues] == ["call_argument_type"]
    assert "显示消息" in issues[0].message


def test_support_library_const_reference_accepts_text_literal(tmp_path):
    """只读 C++ 引用参数可以接收文本字面量，不应误报可写变量。"""
    header = tmp_path / "debug.h"
    header.write_text(
        """
// @name 输出调试文本
// @param_name value 准备输出的调试文本信息
// @param_type value 文本型
void CoreDebugOutput(const std::string &value);
""".strip(),
        encoding="utf-8",
    )
    caller = Subroutine(
        name="调用方",
        statements=[Statement(text='输出调试文本 ("准备输出")')],
    )
    program = Program(
        name="只读引用调用",
        assemblies=[Assembly(name="程序集1", subroutines=[caller])],
        module_references=[
            ModuleReference(name="核心支持库", path=str(tmp_path), headers=["debug.h"]),
        ],
    )

    assert list(validate_function_calls(program, tmp_path)) == []


def test_support_library_default_nullable_and_overload_metadata(tmp_path):
    header = tmp_path / "sample.h"
    header.write_text(
        """
// @name 查找
// @param_name value 文本
// @param_type value 文本型
// @param_nullable value true
// @param_name start 起点
// @param_type start 整数型
int FindText(const char* value, int start = 0);

// @name 转换
// @param_type value 文本型
int ConvertText(const char* value);

// @name 转换
// @param_type value 整数型
int ConvertNumber(int value);
""".strip(),
        encoding="utf-8",
    )
    routine = Subroutine(
        name="调用方",
        statements=[
            Statement(text="查找（空）"),
            Statement(text="转换（“文本”）"),
            Statement(text="转换（1）"),
        ],
    )
    program = Program(
        name="支持库重载",
        assemblies=[Assembly(name="程序集1", subroutines=[routine])],
        module_references=[
            ModuleReference(name="示例库", path=str(tmp_path), headers=["sample.h"]),
        ],
    )

    assert list(validate_function_calls(program, tmp_path)) == []


def test_support_library_array_return_can_feed_array_parameter(tmp_path):
    header = tmp_path / "sample.h"
    header.write_text(
        """
// @name 拆分字节集
std::vector<sulang::core::ByteArray> SplitBytes();
""".strip(),
        encoding="utf-8",
    )
    consumer = Subroutine(
        name="接收字节集数组",
        parameters=[
            Parameter(name="项目", type=DataType("字节集"), is_array=True),
        ],
    )
    program, _ = _program_with_call(consumer, "接收字节集数组（拆分字节集（））")
    program.module_references.append(
        ModuleReference(name="示例库", path=str(tmp_path), headers=["sample.h"]),
    )

    assert _codes(program) == []


def test_project_function_shadows_same_named_support_library_function(tmp_path):
    header = tmp_path / "sample.h"
    header.write_text(
        "// @name 处理\n// @param_type value 文本型\nvoid ProcessText(const char* value);\n",
        encoding="utf-8",
    )
    project_target = Subroutine(
        name="处理",
        parameters=[Parameter(name="值", type=DataType("整数型"))],
    )
    program, _ = _program_with_call(project_target, "处理（“文本”）")
    program.module_references.append(
        ModuleReference(name="示例库", path=str(tmp_path), headers=["sample.h"]),
    )

    assert _codes(program) == ["call_argument_type"]


def test_flow_command_outer_call_is_not_treated_as_same_named_user_function():
    user_if = Subroutine(
        name="如果",
        parameters=[Parameter(name="文本", type=DataType("文本型"))],
    )
    condition = Subroutine(
        name="判断条件",
        parameters=[Parameter(name="数值", type=DataType("整数型"))],
        return_type=DataType("逻辑型"),
    )
    caller = Subroutine(
        name="调用方",
        statements=[
            Statement(text=".如果（判断条件（“错误”））"),
            Statement(text=".如果结束"),
        ],
    )
    program = Program(
        name="流程命令",
        assemblies=[Assembly(name="程序集1", subroutines=[user_if, condition, caller])],
    )

    assert _codes(program) == ["call_argument_type"]


def test_unknown_expression_strings_and_comments_do_not_create_false_positives():
    target = Subroutine(
        name="接收整数",
        parameters=[Parameter(name="值", type=DataType("整数型"))],
    )
    caller = Subroutine(
        name="调用方",
        statements=[
            Statement(text="接收整数（对象.复杂成员[索引]）"),
            Statement(text='文本 ＝ “接收整数（错误）”'),
            Statement(text="// 接收整数（“错误”）"),
            Statement(text="' 接收整数（“错误”）"),
            Statement(text="' 他说'接收整数（“错误”）"),
            Statement(text="接收整数（未知值） ' 接收整数（“错误”）"),
        ],
    )
    program = Program(
        name="保守推断",
        assemblies=[Assembly(name="程序集1", subroutines=[target, caller])],
    )

    assert list(validate_function_calls(program)) == []


def test_extract_calls_handles_nested_chinese_punctuation():
    calls = extract_calls("外层（内层（1，\"a,b\"），2）")

    assert [(item.name, item.arguments) for item in calls] == [
        ("外层", ("内层（1，\"a,b\"）", "2")),
        ("内层", ("1", '\"a,b\"')),
    ]


def test_model_validator_reports_statement_id_for_call_issue():
    target = Subroutine(
        name="显示",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    program, statement = _program_with_call(target, "显示（1）")

    issues = ModelValidator().validate(program)
    call_issue = next(item for item in issues if item.code == "call_argument_type")

    assert call_issue.node_id == statement.id


def test_edit_transaction_allows_incomplete_call_but_full_validation_reports_it():
    target = Subroutine(
        name="显示",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    caller = Subroutine(name="调用方")
    program = Program(
        name="编辑分层",
        assemblies=[Assembly(name="程序集1", subroutines=[target, caller])],
    )
    program.ensure_code_files()
    document = ProjectDocument(program)

    changed = document.commit_validated(
        "输入调用",
        lambda candidate: candidate.find_subroutine(caller.id)[1].statements.append(
            Statement(text="显示（1）"),
        ),
    )

    assert changed is True
    assert any(item.code == "call_argument_type" for item in document.validate())


def test_build_rejects_bad_call_before_generating_files(tmp_path):
    target = Subroutine(
        name="显示",
        parameters=[Parameter(name="内容", type=DataType("文本型"))],
    )
    program, _ = _program_with_call(target, "显示（1）")

    result = BuildManager().build(
        program,
        tmp_path,
        BuildConfiguration(auto_toolchain=False, compiler="missing-compiler"),
    )

    assert result.success is False
    assert "函数调用检查失败" in result.output
    assert "需要 文本型，实际 字节型" in result.output
    assert not (tmp_path / ".sulang").exists()
