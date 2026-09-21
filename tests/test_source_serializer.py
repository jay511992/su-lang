"""storage.source_serializer 的源码解析与往返契约测试。"""

import pytest

from model.ast import (
    Assembly,
    CppEmbed,
    DataType,
    Parameter,
    Program,
    Statement,
    Subroutine,
    TypeDefinition,
    Variable,
)
from model.resources import ProjectResource
from storage.source_serializer import SourceSerializer


def test_split_declaration_files_serialize_only_their_own_sections():
    serializer = SourceSerializer()
    assembly = Assembly(
        name="主程序集",
        global_variables=[Variable(name="应用名称", type=DataType("文本型"))],
        type_definitions=[TypeDefinition(
            name="用户信息",
            members=[Variable(name="编号", type=DataType("整数型"))],
        )],
        subroutines=[Subroutine(name="启动")],
    )
    program = Program(
        assemblies=[assembly],
        metadata={"split_declaration_files": True},
        resources=[ProjectResource(
            name="程序图标",
            kind="icon",
            resource_id="IDI_APP",
            path="resources/app.ico",
            remark="主图标",
        )],
    )
    program.ensure_code_files()

    sources = {
        item.file_kind: serializer.serialize_code_file(program, item.id)
        for item in program.code_files
    }

    assert ".子程序 启动" in sources["code"]
    assert ".全局变量" not in sources["code"]
    assert ".数据类型" not in sources["code"]
    assert ".全局变量 应用名称, 文本型" in sources["globals"]
    assert ".子程序" not in sources["globals"]
    assert ".程序集" not in sources["globals"]
    assert ".数据类型 用户信息" in sources["types"]
    assert ".数据类型 用户信息, struct" not in sources["types"]
    assert ".程序集" not in sources["types"]
    assert ".成员 编号, 整数型" in sources["types"]
    assert sources["resources"].endswith(
        ".图标 程序图标, IDI_APP, resources/app.ico  // 主图标\n"
    )


def test_resource_source_roundtrip_preserves_all_declaration_fields():
    serializer = SourceSerializer()
    source = ".版本 2\n.资源 程序图标, icon, IDI_APP, resources/app.ico  // 主图标\n"

    restored = serializer.deserialize_code_file(source, "资源")

    assert restored.resources[0].to_dict() | {"id": ""} == {
        "id": "",
        "name": "程序图标",
        "kind": "icon",
        "path": "resources/app.ico",
        "resource_id": "IDI_APP",
        "remark": "主图标",
    }


@pytest.mark.parametrize(
    ("source", "expected"),
    (
        (".版本 2\n\n.数据类型 数据类型1\n", ("types", "数据类型1", "struct")),
        (".版本 2\n\n.全局变量 全局变量1\n", ("globals", "全局变量1", "")),
        (".版本 2\n\n.图片 图片1\n", ("resources", "图片1", "bitmap")),
    ),
)
def test_minimal_project_declaration_source_format(source, expected):
    """工程级声明应按用户格式直接解析，不要求程序集或扩展字段。"""
    restored = SourceSerializer().deserialize_code_file(source)
    kind, name, detail = expected

    if kind == "types":
        item = restored.assemblies[0].type_definitions[0]
        assert (item.name, item.kind) == (name, detail)
    elif kind == "globals":
        item = restored.assemblies[0].global_variables[0]
        assert (item.name, item.type.name) == (name, detail)
    else:
        item = restored.resources[0]
        assert (item.name, item.kind, item.resource_id, item.path) == (name, detail, "", "")


def test_minimal_project_declarations_serialize_to_exact_user_format():
    assembly = Assembly(
        global_variables=[Variable(name="全局变量1")],
        type_definitions=[TypeDefinition(name="数据类型1")],
    )
    program = Program(
        assemblies=[assembly],
        metadata={"split_declaration_files": True},
        resources=[ProjectResource(name="图片1", kind="bitmap")],
    )
    program.ensure_code_files()
    serializer = SourceSerializer()
    sources = {
        item.file_kind: serializer.serialize_code_file(program, item.id)
        for item in program.code_files
    }

    assert sources["globals"] == ".版本 2\n\n.全局变量 全局变量1\n"
    assert sources["types"] == ".版本 2\n\n.数据类型 数据类型1\n"
    assert sources["resources"] == ".版本 2\n\n.图片 图片1\n"


def test_empty_declaration_types_roundtrip_without_inserting_defaults():
    """空类型应保留为空，C++ 转换阶段再应用默认类型。"""
    routine = Subroutine(
        name="处理",
        return_type=DataType(""),
        parameters=[Parameter(name="输入", type=DataType(""))],
        variables=[Variable(name="结果", type=DataType(""))],
    )
    program = Program(assemblies=[Assembly(
        name="主程序集",
        type_definitions=[TypeDefinition(
            name="记录",
            members=[Variable(name="编号", type=DataType(""))],
        )],
        subroutines=[routine],
    )])
    serializer = SourceSerializer()

    source = serializer.serialize(program)
    restored = serializer.deserialize(source)
    restored_routine = restored.assemblies[0].subroutines[0]

    assert ".子程序 处理" in source
    assert ".参数 输入" in source
    assert ".局部变量 结果" in source
    assert ".成员 编号" in source
    assert restored_routine.return_type.name == ""
    assert restored_routine.parameters[0].type.name == ""
    assert restored_routine.variables[0].type.name == ""
    assert restored.assemblies[0].type_definitions[0].members[0].type.name == ""


def test_chinese_resource_directives_roundtrip_extended_fields():
    serializer = SourceSerializer()
    source = (
        ".版本 2\n\n"
        ".图片 背景, 2000, resources/background.bmp\n"
        ".图标 图标1, IDI_APP, resources/app.ico\n"
        ".光标 光标1, IDC_MAIN, resources/main.cur\n"
        ".文件 配置, 2100, resources/config.bin\n"
    )

    restored = serializer.deserialize_code_file(source)
    assert [(item.name, item.kind) for item in restored.resources] == [
        ("背景", "bitmap"), ("图标1", "icon"), ("光标1", "cursor"), ("配置", "rcdata"),
    ]
    output = serializer.serialize_resource_file(restored)
    assert ".图片 背景, 2000, resources/background.bmp" in output
    assert ".图标 图标1, IDI_APP, resources/app.ico" in output
    assert ".光标 光标1, IDC_MAIN, resources/main.cur" in output
    assert ".文件 配置, 2100, resources/config.bin" in output


def test_table_flow_normalization_uses_e_source_contract():
    serializer = SourceSerializer()
    source = """如果（）
否则（）
如果结束（）
判断（）
判断循环首（）
判断循环尾（）
循环判断首（）
循环判断尾（）
计次循环首（）
计次循环尾（）
变量循环首（）
变量循环尾（）
到循环尾（）
跳出循环（）
返回（）
结束（）
信息框（）"""

    assert serializer.normalize_table_flow_source(source).splitlines() == [
        ".如果 ()", ".否则", ".如果结束", ".判断 ()",
        ".判断循环首 ()", ".判断循环尾 ()", ".循环判断首 ()",
        ".循环判断尾 ()", ".计次循环首 ()", ".计次循环尾 ()",
        ".变量循环首 ()", ".变量循环尾 ()", "到循环尾 ()",
        "跳出循环 ()", "返回 ()", "结束 ()", "信息框 ()",
    ]


def test_statement_source_normalizes_flow_aliases_and_dot_prefix():
    serializer = SourceSerializer()

    assert serializer.statement_source(Statement(text="    while（条件）")) == (
        "    .判断循环首 (条件)"
    )
    assert serializer.statement_source(Statement(text="如果尾（）")) == ".如果结束"
    assert serializer.statement_source(Statement(text="信息框（）")) == "信息框 ()"

def test_serialize_deserialize_roundtrip_sulang():
    serializer = SourceSerializer()
    program = Program(name="示例", assemblies=[Assembly(name="程序集1", subroutines=[Subroutine(name="子程序1")])])
    program.ensure_code_files()

    source = serializer.serialize(program)
    restored = serializer.deserialize(source)

    assert restored.name == program.name
    assert restored.assemblies[0].name == "程序集1"


def test_constant_hash_reference_is_preserved_by_source_roundtrip():
    """井号属于常量引用正文，序列化和解析都必须原样保留。"""
    serializer = SourceSerializer()
    routine = Subroutine(
        name="常量测试",
        statements=[
            Statement(text="打印输出（#换行符）"),
            Statement(text="#换行符"),
        ],
    )
    program = Program(assemblies=[Assembly(name="程序集1", subroutines=[routine])])
    program.ensure_code_files()

    source = serializer.serialize_code_file(program, program.code_files[0].id)
    restored = serializer.deserialize_code_file(source, program.code_files[0].relative_path)

    assert "打印输出 (#换行符)" in source
    assert "#换行符" in source
    assert [item.text.strip() for item in restored.assemblies[0].subroutines[0].statements] == [
        "打印输出 (#换行符)",
        "#换行符",
    ]


def test_statement_source_normalizes_nested_code_punctuation():
    serializer = SourceSerializer()
    statement = Statement(text='输出（外层（1，2），“中文，内容”） // 注释（，）')

    assert serializer.statement_source(statement) == (
        '输出 (外层 (1, 2), "中文，内容") // 注释（，）'
    )


def test_statement_source_normalizes_assignment_operators_and_nested_calls():
    serializer = SourceSerializer()
    statement = Statement(text="结果 ＝ 外层（内层（1，2），3）＋4；")

    assert serializer.statement_source(statement) == "结果 = 外层 (内层 (1, 2), 3) + 4;"


def test_flow_statement_keeps_chinese_punctuation_in_trailing_comment():
    serializer = SourceSerializer()
    statement = Statement(text=".如果（相等（1，2）） // 注释（，）")

    assert serializer.statement_source(statement) == ".如果 (相等 (1, 2)) // 注释（，）"


def test_deserialize_rejects_declaration_out_of_order():
    serializer = SourceSerializer()
    with pytest.raises(ValueError):
        serializer.deserialize(".子程序 子程序1\n.局部变量 计数, 整数型\n.参数 参数1, 整数型\n")


def test_deserialize_cpp_parses_namespace_and_function():
    serializer = SourceSerializer()
    source = (
        "// SuLang source v1\n"
        "// project: 示例\n\n"
        "namespace 程序集1 {\n"
        "    int 子程序1() {\n"
        "        return 0;\n"
        "    }\n"
        "}\n"
    )

    program = serializer.deserialize_cpp(source)

    assert program.assemblies[0].name == "程序集1"
    assert program.assemblies[0].subroutines[0].name == "子程序1"


def test_deserialize_subroutine_rejects_multiple_routines():
    serializer = SourceSerializer()
    with pytest.raises(ValueError):
        serializer.deserialize_subroutine(".子程序 子程序1\n.子程序 子程序2\n")


def test_deserialize_rejects_unterminated_cpp_embed():
    serializer = SourceSerializer()
    with pytest.raises(ValueError):
        serializer.deserialize(".子程序 子程序1\n#嵌入C开始 NativeCode\nint x;\n")


def test_sulang_roundtrip_preserves_declarations_flags_remarks_and_embeds():
    """组合往返应保留所有可写声明字段与两种 C++ 嵌入。"""
    serializer = SourceSerializer()
    routine = Subroutine(
        name="计算",
        return_type=DataType("整数型"),
        is_public=True,
        remark="公开接口",
        parameters=[Parameter(
            name="输入",
            type=DataType("文本型"),
            is_by_ref=True,
            is_nullable=True,
            is_array=True,
            remark="参数备注",
        )],
        variables=[Variable(
            name="缓存",
            type=DataType("字节型"),
            is_static=True,
            is_array=True,
            remark="局部备注",
        )],
        statements=[Statement(kind="return", text="返回（1）")],
    )
    assembly = Assembly(
        name="核心",
        remark="程序集备注",
        global_variables=[Variable(name="状态", type=DataType("逻辑型"), remark="全局备注")],
        type_definitions=[TypeDefinition(
            name="记录",
            kind="class",
            remark="类型备注",
            members=[Variable(name="编号", type=DataType("长整数型"), remark="成员备注")],
        )],
        subroutines=[routine],
    )
    program = Program(name="组合项目", description="说明", assemblies=[assembly])
    program.ensure_code_files()
    program.code_files[0].cpp_embeds = [
        CppEmbed(name="内联", content="int native_value = 1;"),
        CppEmbed(name="外部", mode="file", path="native/helper.cpp"),
    ]

    restored = serializer.deserialize(serializer.serialize(program))

    restored_assembly = restored.assemblies[0]
    restored_routine = restored_assembly.subroutines[0]
    assert restored.description == "说明"
    assert restored_assembly.remark == "程序集备注"
    assert restored_assembly.global_variables[0].remark == "全局备注"
    assert restored_assembly.type_definitions[0].kind == "class"
    assert restored_assembly.type_definitions[0].members[0].remark == "成员备注"
    assert restored_routine.is_public is True
    assert restored_routine.parameters[0].is_by_ref is True
    assert restored_routine.parameters[0].is_nullable is True
    assert restored_routine.parameters[0].is_array is True
    assert restored_routine.variables[0].is_static is True
    assert restored_routine.variables[0].is_array is True
    assert [(item.mode, item.name, item.path, item.content) for item in restored.code_files[0].cpp_embeds] == [
        ("inline", "内联", "", "int native_value = 1;"),
        ("file", "外部", "native/helper.cpp", ""),
    ]


def test_structural_text_keeps_url_double_slashes():
    serializer = SourceSerializer()
    source = (
        ".版本 2\n"
        ".项目 网络项目\n"
        ".说明 https://example.invalid/docs\n"
        ".程序集 核心  // 备注\n"
    )

    restored = serializer.deserialize(source)

    assert restored.description == "https://example.invalid/docs"
    assert restored.assemblies[0].remark == "备注"


def test_cpp_roundtrip_preserves_arrays_public_remark_and_template_parameters():
    serializer = SourceSerializer()
    routine = Subroutine(
        name="处理",
        return_type=DataType("整数型"),
        is_public=True,
        remark="接口备注",
        parameters=[
            Parameter(name="回调", type=DataType("std::function<void(int, int)>")),
            Parameter(name="数据", type=DataType("整数型"), is_by_ref=True, is_array=True),
        ],
        variables=[Variable(name="缓冲", type=DataType("字节型"), is_static=True, is_array=True)],
        statements=[Statement(text='打印输出（"}"）'), Statement(kind="return", text="返回（0）")],
    )
    assembly = Assembly(
        name="核心",
        global_variables=[Variable(name="全局表", type=DataType("整数型"), is_array=True)],
        type_definitions=[TypeDefinition(
            name="记录",
            members=[Variable(name="字节表", type=DataType("字节型"), is_array=True)],
        )],
        subroutines=[routine],
    )
    program = Program(name="Cxx项目", assemblies=[assembly], metadata={"source_format": "cpp"})
    program.ensure_code_files()

    source = serializer.serialize_cpp(program)
    restored = serializer.deserialize_cpp(source)

    restored_assembly = restored.assemblies[0]
    restored_routine = restored_assembly.subroutines[0]
    assert "int 全局表[];" in source
    assert "std::uint8_t 字节表[];" in source
    assert "static std::uint8_t 缓冲[];" in source
    assert restored_routine.is_public is True
    assert restored_routine.remark == "接口备注"
    assert [item.name for item in restored_routine.parameters] == ["回调", "数据"]
    assert restored_routine.parameters[0].type.name == "std::function<void(int, int)>"
    assert restored_routine.parameters[1].is_by_ref is True
    assert restored_routine.parameters[1].is_array is True
    assert restored_assembly.global_variables[0].is_array is True
    assert restored_assembly.type_definitions[0].members[0].is_array is True
    assert restored_routine.variables[0].is_static is True
    assert restored_routine.variables[0].is_array is True


def test_cpp_parser_ignores_braces_inside_strings_and_inline_comments():
    serializer = SourceSerializer()
    source = (
        "// SuLang source v1\n"
        "// project: 括号\n\n"
        "namespace 核心 {\n"
        "    void 测试() {\n"
        '        打印输出（"}"）;  // 注释中的 { 不应改变层级\n'
        "    }\n"
        "}\n"
    )

    restored = serializer.deserialize_cpp(source)

    assert restored.assemblies[0].subroutines[0].statements[0].text.endswith("不应改变层级")


@pytest.mark.parametrize(
    "source, message",
    [
        (".程序集 核心\n.成员 编号, 整数型\n", "位置错误"),
        ("// SuLang source v1\nnamespace 核心 {\n    void 测试(void 参数) {\n", "不能使用 void"),
    ],
)
def test_deserialize_rejects_invalid_combined_declarations(source, message):
    with pytest.raises(ValueError, match=message):
        SourceSerializer().deserialize(source)


def test_table_rows_round_trip_preserves_declaration_flags_and_members():
    """表格剪贴板源码应完整保留声明标志、备注和数据类型成员。"""
    serializer = SourceSerializer()
    parameters = [Parameter(
        name="内容",
        type=DataType("文本型"),
        is_by_ref=True,
        is_nullable=True,
        is_array=True,
        remark="输入参数",
    )]
    definitions = [TypeDefinition(
        name="用户信息",
        kind="class",
        remark="用户记录",
        members=[Variable(
            name="编号",
            type=DataType("整数型"),
            is_static=True,
            is_array=True,
            remark="索引",
        )],
    )]

    parameter_source = serializer.serialize_table_rows("parameters", parameters)
    type_source = serializer.serialize_table_rows("type_definitions", definitions)
    restored_parameters = serializer.deserialize_table_rows("parameters", parameter_source)
    restored_types = serializer.deserialize_table_rows("type_definitions", type_source)

    assert parameter_source == ".参数 内容, 文本型, 参考, 可空, 数组  // 输入参数"
    assert restored_parameters[0].to_dict() | {"id": ""} == parameters[0].to_dict() | {"id": ""}
    assert type_source == (
        ".数据类型 用户信息, class  // 用户记录\n"
        ".成员 编号, 整数型, 静态, 数组  // 索引"
    )
    assert restored_types[0].kind == "class"
    assert restored_types[0].members[0].is_static is True
    assert restored_types[0].members[0].is_array is True


def test_table_rows_reject_directives_for_another_section():
    """易源码粘贴不能把局部变量声明误送入参数表。"""
    with pytest.raises(ValueError, match="参数表不能粘贴 .局部变量"):
        SourceSerializer().deserialize_table_rows(
            "parameters",
            ".参数 参数1, 整数型\n.局部变量 变量1, 文本型",
        )
