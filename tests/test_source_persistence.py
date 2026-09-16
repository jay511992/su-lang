"""通过真实项目文件保存和重载验证正文排版不会丢失。"""

import pytest

from model.ast import Assembly, DataType, Program, Subroutine, Variable
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from storage.source_serializer import SourceSerializer
from ui.flow_guides import build_flow_guides

BODIES = [
    "",
    "\n\n\n",
    "\n\n打印输出（1）\n\n打印输出（2）\n\n",
    "\n如果（真）\n\n    打印输出（1）\n\n如果结束（）\n\n",
    "\t\n    \n打印输出（1）  \n \t\n",
    "\n// 前置注释 {\n打印输出（1）\n\n// 后置注释 }\n\n",
    "\n// 只有注释\n\n",
]


@pytest.mark.parametrize("suffix", [".suproj", ".eproj"])
@pytest.mark.parametrize("body", BODIES)
def test_project_reopen_preserves_every_body_line(tmp_path, suffix, body):
    routines = [Subroutine(name=name, variables=[Variable(name="计数", type=DataType("整数型"))])
                for name in ("首个子程序", "末尾子程序")]
    document = ProjectDocument(Program(name="空行测试", assemblies=[Assembly(subroutines=routines)]))
    for routine in routines:
        SubroutineEditor(document, routine.id).replace_body(body)
    routine_ids = [routine.id for routine in routines]
    before_ids = {routine.id: [statement.id for statement in routine.statements]
                  for routine in document.program.all_subroutines()}
    path = tmp_path / f"空行测试{suffix}"
    before_ranges = None
    expected_body = SourceSerializer().normalize_table_flow_source(body)

    # 重复保存和重载既能发现空行丢失，也能发现结构分隔空行不断累积。
    for _ in range(3):
        document.save(path)
        code_file_id = document.program.code_files[0].id
        ranges = document.get_statement_line_ranges(code_file_id)
        if before_ranges is None:
            before_ranges = ranges
        assert ranges == before_ranges
        document = ProjectDocument.load(path)
        assert document.get_statement_line_ranges(code_file_id) == before_ranges
        for routine_id in routine_ids:
            editor = SubroutineEditor(document, routine_id)
            # 旧项目允许读取无点流程命令；重新生成易源码后统一保存为
            # 标准点命令，其余正文与空行必须保持原样。
            assert editor.read_body() == expected_body
            assert [statement.id for statement in editor.snapshot().statements] == before_ids[routine_id]
            assert [variable.name for variable in editor.snapshot().variables] == ["计数"]


@pytest.mark.parametrize("source_format", ["cpp", "sulang"])
def test_source_roundtrip_preserves_body_without_manifest(source_format):
    serializer = SourceSerializer()
    body = "\n\n// 注释\n打印输出（1）\n\n"
    assemblies = [Assembly(name=name, subroutines=[Subroutine(name="测试",
                  statements=serializer.deserialize_statements(body))]) for name in ("第一程序集", "第二程序集")]
    program = Program(name="示例", assemblies=assemblies, metadata={"source_format": source_format})
    source = serializer.serialize(program)

    for _ in range(3):
        parsed = serializer.deserialize(source)
        assert parsed.name == "示例"
        assert serializer.serialize(parsed) == source


def test_external_source_edits_take_precedence_over_saved_manifest(tmp_path):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    SubroutineEditor(document, routine.id).replace_body("打印输出（1）")
    path = document.save(tmp_path / "外部编辑.suproj")
    code_file_id = document.program.code_files[0].id
    source_path = document.source_path_for_code_file(code_file_id)
    source = source_path.read_text(encoding="utf-8")
    source_path.write_text(
        source.replace("打印输出（1）", "打印输出（2）"),
        encoding="utf-8",
    )

    reopened = ProjectDocument.load(path)
    assert SubroutineEditor(reopened, routine.id).read_body() == "打印输出（2）"


def test_e_language_if_end_is_parsed_into_table_flow_nodes():
    """标准“如果结束”尾部解析后可直接用于表格流程绘制。"""
    source = """.版本 2

.程序集 程序集1

.子程序 函数1, 文本型
.参数 参数1, 文本型
.参数 参数2, 文本型
.局部变量 变量1, 文本型
.局部变量 变量2, 文本型

.如果 (变量1 ＝ “”)
   输出 (“变量1等于空”)
   输出 (“你说的对，变量1等于空”)

.否则
   输出 (“变量1不等于空”)
   输出 (“你说的对，变量1不等于空”)
.如果结束
"""
    program = SourceSerializer().deserialize_code_file(source)
    routine = program.assemblies[0].subroutines[0]
    assert [parameter.name for parameter in routine.parameters] == ["参数1", "参数2"]
    assert [variable.name for variable in routine.variables] == ["变量1", "变量2"]
    assert routine.statements[-1].kind == "if_end"

    layout = build_flow_guides([statement.text for statement in routine.statements])
    assert [row.role for row in layout.rows if row.command in {"如果", "否则", "如果结束"}] == [
        "start", "branch", "tail",
    ]


def test_reversed_if_end_name_is_not_classified_as_if_tail():
    serializer = SourceSerializer()
    wrong_name = "\u7ed3\u675f\u5982\u679c"

    assert serializer._statement_kind(f"{wrong_name}（）") == "raw"
