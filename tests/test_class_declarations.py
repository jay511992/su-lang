"""类声明、对象成员解析与 C++ 输出回归。"""

import subprocess
from pathlib import Path

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, CodeFile, DataType, Parameter, Program, Statement, Subroutine, Variable
from model.data_types import type_choices
from model.editor_symbols import collect_editor_symbols
from model.validator import ModelValidator
from modules.call_validation import validate_function_calls
from storage.source_serializer import SourceSerializer
from ui.class_completion import class_completion_entries
from ui.code_editor import CodeEditor
from ui.code_page import CodePage

CLASS_SOURCE = """.版本 2

.类模块 类1
.类成员 成员1, 整数型

.子程序 _初始化, , , 当基于本类的对象被创建后，此方法会被自动调用

.子程序 _销毁, , , 当基于本类的对象被销毁前，此方法会被自动调用

.子程序 方法1

.子程序 方法2, 文本型
.参数 参数1, 文本型
.参数 参数2, 文本型
"""

ASSEMBLY_SOURCE = """.版本 2

.程序集 MainAssembly
.程序集变量 对象, 类1

.子程序 _启动子程序, 整数型, 公开
.局部变量 code, 整数型, 静态
"""

LEGACY_CLASS_SOURCE = CLASS_SOURCE.replace(
    ".类模块 类1\n.类成员 成员1, 整数型",
    ".程序集 类1, 类\n.程序集变量 成员1, 整数型",
)


def test_e_code_class_source_round_trip_and_type_choice():
    """显式类模块格式往返后保留类身份、成员和类类型选择。"""
    serializer = SourceSerializer()
    program = serializer.deserialize(CLASS_SOURCE)
    assembly = program.assemblies[0]
    assert assembly.is_class
    assert [item.name for item in assembly.assembly_variables] == ["成员1"]
    assert assembly.subroutines[0].remark.startswith("当基于本类")
    assert "类1" in type_choices(program)
    source = serializer.serialize_code_file(program, program.code_files[0].id)
    assert ".类模块 类1" in source
    assert ".类成员 成员1, 整数型" in source
    restored = serializer.deserialize(source)
    assert restored.assemblies[0].is_class


def test_assembly_variables_use_distinct_directive():
    """普通程序集使用 .程序集变量，不会被识别成类模块。"""
    program = SourceSerializer().deserialize(ASSEMBLY_SOURCE + "\n" + CLASS_SOURCE)
    assembly = program.assemblies[0]
    assert not assembly.is_class
    assert [item.name for item in assembly.assembly_variables] == ["对象"]
    assert assembly.assembly_variables[0].type.name == "类1"


def test_legacy_class_format_is_imported_and_migrated_on_save():
    """旧类标志只用于兼容导入，保存时统一迁移为显式类模块格式。"""
    serializer = SourceSerializer()
    program = serializer.deserialize(LEGACY_CLASS_SOURCE)
    source = serializer.serialize_code_file(program, program.code_files[0].id)
    assert ".程序集 类1, 类" not in source
    assert ".程序集变量 成员1, 整数型" not in source
    assert ".类模块 类1" in source
    assert ".类成员 成员1, 整数型" in source


def test_object_method_validation_is_scoped_to_declared_class():
    """同名类方法按对象类型解析，类方法不会污染普通全局函数。"""
    class_assembly = Assembly(
        name="类A", is_class=True,
        subroutines=[Subroutine(name="_初始化"), Subroutine(name="_销毁"),
                     Subroutine(name="执行", parameters=[Parameter(name="值", type=DataType("整数型"))])],
    )
    main = Assembly(
        name="主",
        assembly_variables=[Variable(name="对象", type=DataType("类A", "类A", True))],
        subroutines=[Subroutine(name="_启动子程序", return_type=DataType("整数型"), statements=[Statement(text="对象.执行（1）")])],
    )
    program = Program(assemblies=[main, class_assembly])
    program.code_files = [CodeFile(name="主", relative_path="主.su", assembly_ids=[main.id]),
                          CodeFile(name="类A", relative_path="类A.su", assembly_ids=[class_assembly.id])]
    assert validate_function_calls(program) == ()


def test_class_completion_requires_declared_object_instance():
    """类名和裸方法不进入正文候选，声明对象后才展开对象成员。"""
    class_assembly = Assembly(
        name="类A", is_class=True,
        assembly_variables=[Variable(name="成员", type=DataType("整数型"))],
        subroutines=[Subroutine(name="执行")],
    )
    routine = Subroutine(name="入口")
    main = Assembly(name="主", subroutines=[routine])
    program = Program(assemblies=[main, class_assembly])
    symbols = collect_editor_symbols(program, routine_ids=(routine.id,))
    assert "类A" not in symbols.user_types
    assert class_completion_entries(program, main, routine) == []
    routine.variables.append(Variable(name="对象", type=DataType("类A", "类A", True)))
    entries = class_completion_entries(program, main, routine)
    assert {entry[0] for entry in entries} == {"执行", "成员"}
    assert {entry[2] for entry in entries} == {"类方法", "类成员"}
    assert all(any(key.startswith("对象.") for key in entry[4]) for entry in entries)


def test_module_class_completion_hides_private_methods():
    """模块类成员候选只包含公开方法，本地类仍保留全部方法。"""
    module_class = Assembly(
        name="模块类",
        is_class=True,
        subroutines=[
            Subroutine(name="公开方法", is_public=True),
            Subroutine(name="内部方法"),
        ],
    )
    local_class = Assembly(
        name="本地类",
        is_class=True,
        subroutines=[Subroutine(name="本地私有方法")],
    )
    routine = Subroutine(name="入口", variables=[
        Variable(name="模块对象", type=DataType("模块类", "模块类", True)),
        Variable(name="本地对象", type=DataType("本地类", "本地类", True)),
    ])
    main = Assembly(name="主", subroutines=[routine])
    program = Program(assemblies=[main, module_class, local_class])
    program.metadata["module_assembly_ids"] = {"module-test": [module_class.id]}

    entries = class_completion_entries(program, main, routine)
    names = {entry[0] for entry in entries}
    assert "公开方法" in names
    assert "内部方法" not in names
    assert "本地私有方法" in names


def test_inherited_fields_are_bare_candidates_inside_class_method():
    """类方法内直接引用基类字段时，字段名进入正文候选。"""
    base = Assembly(
        name="基类", is_class=True,
        assembly_variables=[Variable(name="基字段", type=DataType("文本型"))],
    )
    method = Subroutine(name="派生方法")
    derived = Assembly(name="派生类", is_class=True, base_class="基类", subroutines=[method])
    program = Program(assemblies=[base, derived])
    symbols = collect_editor_symbols(program, routine_ids=(method.id,))
    entries = CodePage._symbol_completion_entries(
        symbols, program=program, routine_id=method.id,
    )
    entry = next(item for item in entries if item[0] == "基字段")
    assert entry[2] == "成员变量"
    assert entry[7:9] == ('基字段 = ""', -1)
    assert "所属类：基类" in entry[9]


def test_module_class_completion_filters_inherited_private_methods():
    """模块派生类继承的私有方法同样不能进入业务代码候选。"""
    base = Assembly(
        name="模块基类", is_class=True,
        subroutines=[Subroutine(name="继承公开"), Subroutine(name="继承内部")],
    )
    derived = Assembly(name="模块派生类", is_class=True, base_class="模块基类")
    routine = Subroutine(name="入口", variables=[
        Variable(name="对象", type=DataType("模块派生类", "模块派生类", True)),
    ])
    main = Assembly(name="主", subroutines=[routine])
    program = Program(assemblies=[main, base, derived])
    base.subroutines[0].is_public = True
    program.metadata["module_assembly_ids"] = {"module-test": [base.id, derived.id]}

    names = {entry[0] for entry in class_completion_entries(program, main, routine)}
    assert "继承公开" in names
    assert "继承内部" not in names


def test_class_variable_completion_does_not_append_assignment(qtbot):
    """类对象候选只插入变量名，普通变量继续使用原有赋值模板。"""
    class_assembly = Assembly(name="类A", is_class=True)
    routine = Subroutine(name="入口", variables=[
        Variable(name="局部对象", type=DataType("类A", "类A", True)),
        Variable(name="普通整数", type=DataType("整数型")),
        Variable(name="局部文本", type=DataType("文本型")),
    ])
    main = Assembly(
        name="主",
        global_variables=[Variable(name="全局对象", type=DataType("类A", "类A", True))],
        assembly_variables=[Variable(name="程序集对象", type=DataType("类A", "类A", True))],
        subroutines=[routine],
    )
    program = Program(assemblies=[main, class_assembly])
    symbols = collect_editor_symbols(program, routine_ids=(routine.id,))
    entries = CodePage._symbol_completion_entries(
        symbols,
        program=program,
        routine_id=routine.id,
    )
    by_key = {(item[2], item[0]): item for item in entries}

    assert by_key[("局部变量", "局部对象")][7:9] == ("局部对象", 0)
    assert by_key[("全局变量", "全局对象")][7:9] == ("全局对象", 0)
    assert by_key[("全局变量", "程序集对象")][7:9] == ("程序集对象", 0)
    assert by_key[("局部变量", "普通整数")][7:9] == ("普通整数 = ", 0)
    assert by_key[("局部变量", "局部文本")][7:9] == ('局部文本 = ""', -1)

    editor = CodeEditor()
    qtbot.addWidget(editor)
    editor.setPlainText("局部对")
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    editor.setTextCursor(cursor)
    entry = by_key[("局部变量", "局部对象")]
    editor._insert_completion(entry[7], entry[8], entry[2])
    assert editor.toPlainText() == "局部对象"


def test_conflicting_class_variable_completion_uses_safe_assignment_template():
    """同类候选名同时对应普通类型时，不把它误判为类对象。"""
    class_assembly = Assembly(name="类A", is_class=True)
    first = Assembly(
        name="主一",
        assembly_variables=[Variable(name="同名", type=DataType("类A", "类A", True))],
    )
    second = Assembly(
        name="主二",
        assembly_variables=[Variable(name="同名", type=DataType("整数型"))],
    )
    program = Program(assemblies=[first, second, class_assembly])
    entries = CodePage._symbol_completion_entries(collect_editor_symbols(program), program=program)
    entry = next(item for item in entries if item[0] == "同名" and item[2] == "全局变量")
    assert entry[7:9] == ("同名 = ", 0)


def test_class_method_rejects_static_call_but_allows_implicit_self():
    """类方法不能静态调用，但类内部可直接调用本类方法（隐式 this）。"""
    class_assembly = Assembly(
        name="类A", is_class=True,
        subroutines=[Subroutine(name="执行", statements=[Statement(text="执行（）")])],
    )
    main = Assembly(
        name="主",
        subroutines=[Subroutine(name="入口", statements=[Statement(text="类A.执行（）")])],
    )
    program = Program(assemblies=[main, class_assembly])
    issues = validate_function_calls(program)
    # 类内的“执行（）”是隐式 self 调用，合法；仅“类A.执行（）”静态调用报错。
    assert len(issues) == 1
    assert issues[0].message.endswith("类方法必须通过对象调用")
    assert "类A.执行" in issues[0].message


def test_class_base_declaration_round_trip_preserves_inheritance():
    """易工程基类标志进入结构字段，保存时写回显式基类而不是备注。"""
    serializer = SourceSerializer()
    program = serializer.deserialize(
        ".版本 2\n\n"
        ".程序集 基类, <对象>, 公开\n\n"
        ".程序集 派生类, 基类, 公开, 文档\n"
    )
    base, derived = program.assemblies
    assert base.is_class and base.base_class == ""
    assert derived.is_class and derived.base_class == "基类"
    assert "基类：" not in derived.remark
    code_file = next(item for item in program.code_files if derived.id in item.assembly_ids)
    source = serializer.serialize_code_file(program, code_file.id)
    assert ".类模块 派生类, 基类" in source
    restored = serializer.deserialize(source)
    assert restored.assemblies[0].base_class == "基类"


def test_inherited_members_enter_completion_and_call_validation():
    """派生类对象能看到基类字段和方法，并能通过调用校验。"""
    base = Assembly(
        name="基类", is_class=True,
        assembly_variables=[Variable(name="基字段", type=DataType("整数型"))],
        subroutines=[Subroutine(name="基方法", is_public=True)],
    )
    derived = Assembly(
        name="派生类", is_class=True, base_class="基类",
        subroutines=[Subroutine(name="派生方法", is_public=True)],
    )
    routine = Subroutine(
        name="入口",
        variables=[Variable(name="对象", type=DataType("派生类", "派生类", True))],
        statements=[Statement(text="对象.基方法（）")],
    )
    main = Assembly(name="主", subroutines=[routine])
    program = Program(assemblies=[main, base, derived])

    entries = class_completion_entries(program, main, routine)
    by_name = {entry[0]: entry for entry in entries}
    assert set(by_name) == {"派生方法", "基方法", "基字段"}
    assert "继承自：基类" in by_name["基方法"][9]
    assert "继承自：基类" in by_name["基字段"][9]
    assert validate_function_calls(program) == ()


def test_class_base_unknown_and_cycle_are_reported():
    """未知基类和循环继承进入模型校验，而不是静默丢失成员。"""
    missing = Assembly(name="缺基类", is_class=True, base_class="不存在")
    first = Assembly(name="甲", is_class=True, base_class="乙")
    second = Assembly(name="乙", is_class=True, base_class="甲")
    issues = ModelValidator().validate(Program(assemblies=[missing, first, second]))
    codes = {item.code for item in issues}
    assert "class_base_missing" in codes
    assert "class_inheritance_cycle" in codes


def test_derived_class_cpp_uses_public_inheritance():
    """C++ 类声明保留基类继承，供继承成员调用直接生效。"""
    base = Assembly(
        name="基类", is_class=True,
        assembly_variables=[Variable(name="基字段", type=DataType("整数型"))],
    )
    derived = Assembly(name="派生类", is_class=True, base_class="基类")
    main = Assembly(name="主", assembly_variables=[
        Variable(name="对象", type=DataType("派生类", "派生类", True)),
    ])
    program = Program(assemblies=[main, derived, base])
    program.code_files = [
        CodeFile(name="主", relative_path="主.su", assembly_ids=[main.id]),
        CodeFile(name="派生类", relative_path="派生类.su", assembly_ids=[derived.id]),
        CodeFile(name="基类", relative_path="基类.su", assembly_ids=[base.id]),
    ]
    generated = CppGenerator().generate(program)
    content = "\n".join(item.content for item in generated.files)
    assert "class 派生类 : public 基类" in content


def test_class_cpp_generation_compiles_when_toolchain_is_available(tmp_path: Path, msvc_tools):
    """类构造、析构和对象成员调用生成可编译的 C++。"""
    class_assembly = Assembly(name="类A", is_class=True, assembly_variables=[
        Variable(name="成员", type=DataType("整数型")),
    ], subroutines=[
        Subroutine(name="_初始化"), Subroutine(name="_销毁"),
        Subroutine(name="执行", return_type=DataType("整数型"),
                   parameters=[Parameter(name="值", type=DataType("整数型"))],
                   statements=[Statement(text="返回（值）")]),
    ])
    main = Assembly(name="主", assembly_variables=[
        Variable(name="对象", type=DataType("类A", "类A", True)),
    ], subroutines=[Subroutine(name="_启动子程序", return_type=DataType("整数型"), statements=[Statement(text="对象.执行（1）")])])
    program = Program(assemblies=[main, class_assembly])
    program.code_files = [CodeFile(name="主", relative_path="主.su", assembly_ids=[main.id]),
                          CodeFile(name="类A", relative_path="类A.su", assembly_ids=[class_assembly.id])]
    generated = CppGenerator().generate(program)
    assert any("类A::类A()" in item.content for item in generated.files)
    config, environment = msvc_tools
    sources = []
    for item in generated.files:
        if item.relative_path.endswith((".cpp", ".hpp")):
            target = tmp_path / item.relative_path
            target.write_text(item.content, encoding="utf-8")
            if target.suffix == ".cpp":
                sources.append(str(target))
    result = subprocess.run(
        [config.compiler, "/nologo", "/utf-8", "/EHsc", "/std:c++20", "/MT", *sources, "/Fe:class.exe"],
        cwd=tmp_path, env=environment, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=45, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
