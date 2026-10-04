"""类声明、对象成员解析与 C++ 输出回归。"""

import subprocess
from pathlib import Path

from compiler.cpp_generator import CppGenerator
from model.ast import Assembly, CodeFile, DataType, Parameter, Program, Statement, Subroutine, Variable
from model.data_types import type_choices
from model.editor_symbols import collect_editor_symbols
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

.子程序 _startup, 无返回值, 公开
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
        subroutines=[Subroutine(name="_startup", statements=[Statement(text="对象.执行（1）")])],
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


def test_class_method_rejects_bare_and_static_calls():
    """类方法只能通过已声明的对象调用。"""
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
    assert len(issues) == 2
    assert all(item.message.endswith("类方法必须通过对象调用") for item in issues)


def test_class_cpp_generation_compiles_when_toolchain_is_available(tmp_path: Path):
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
    ], subroutines=[Subroutine(name="_startup", statements=[Statement(text="对象.执行（1）")])])
    program = Program(assemblies=[main, class_assembly])
    program.code_files = [CodeFile(name="主", relative_path="主.su", assembly_ids=[main.id]),
                          CodeFile(name="类A", relative_path="类A.su", assembly_ids=[class_assembly.id])]
    generated = CppGenerator().generate(program)
    assert any("类A::类A()" in item.content for item in generated.files)
    compiler = Path("tools/mingw64/bin/g++.exe").resolve()
    if not compiler.is_file():
        return
    sources = []
    for item in generated.files:
        if item.relative_path.endswith((".cpp", ".hpp")):
            target = tmp_path / item.relative_path
            target.write_text(item.content, encoding="utf-8")
            if target.suffix == ".cpp":
                sources.append(str(target))
    result = subprocess.run([str(compiler), "-std=c++17", "-I", str(tmp_path), *sources,
                             "-o", str(tmp_path / "class.exe")], capture_output=True, text=True,
                            check=False)
    assert result.returncode == 0, result.stderr
