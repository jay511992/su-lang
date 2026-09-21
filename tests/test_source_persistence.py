"""通过真实项目文件保存和重载验证正文排版不会丢失。"""

import json

import pytest

from model.ast import Assembly, CodeFile, CppEmbed, DataType, Program, Statement, Subroutine, Variable
from model.window_form import WindowComponent, WindowForm
from state.document import ProjectDocument
from state.structure_editor import SubroutineEditor
from storage.project_store import ProjectStore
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


@pytest.mark.parametrize("legacy_source_format", ["cpp", "sulang"])
def test_source_roundtrip_ignores_legacy_format_marker(legacy_source_format):
    """历史格式标记不能再把易源码输出切换成旧版伪 C++。"""
    serializer = SourceSerializer()
    body = "\n\n// 注释\n打印输出（1）\n\n"
    assemblies = [Assembly(name=name, subroutines=[Subroutine(name="测试",
                  statements=serializer.deserialize_statements(body))]) for name in ("第一程序集", "第二程序集")]
    program = Program(name="示例", assemblies=assemblies, metadata={"source_format": legacy_source_format})
    source = serializer.serialize(program)

    assert source.startswith(".版本 2\n")
    assert SourceSerializer.CPP_HEADER not in source

    for _ in range(3):
        parsed = serializer.deserialize(source)
        assert parsed.name == "示例"
        assert serializer.serialize(parsed) == source


def test_legacy_cpp_project_is_saved_back_as_e_source(tmp_path):
    """旧版伪 C++ 项目载入后应迁移，并以“.版本 2”重新保存。"""
    serializer = SourceSerializer()
    program = Program(
        name="旧格式项目",
        assemblies=[Assembly(
            name="程序集1",
            subroutines=[Subroutine(name="测试", statements=serializer.deserialize_statements("输出（“内容”）"))],
        )],
        metadata={"source_format": "cpp"},
    )
    document = ProjectDocument(program)
    code_file = document.program.code_files[0]
    # 模拟历史项目清单和历史单文件内容；保存清单前重新放回旧标记。
    document.program.metadata["source_format"] = "cpp"
    project_path = tmp_path / "旧格式项目.suproj"
    document.store.save_manifest(document.program, project_path)
    source_path = tmp_path / code_file.relative_path
    source_path.write_text(
        serializer.serialize_cpp_code_file(document.program, code_file.id),
        encoding="utf-8",
    )

    restored = ProjectDocument.load(project_path)

    assert "source_format" not in restored.program.metadata
    assert restored.read_code_file_source(code_file.id).startswith(".版本 2\n")
    restored.save()
    saved_source = source_path.read_text(encoding="utf-8")
    manifest = json.loads(project_path.read_text(encoding="utf-8"))
    assert saved_source.startswith(".版本 2\n")
    assert SourceSerializer.CPP_HEADER not in saved_source
    assert manifest["source_format"] == "sulang-source-v2"
    assert "source_format" not in manifest["project"]["metadata"]


def test_version_five_manifest_migrates_to_source_index(tmp_path):
    """旧版完整源码清单可读取，并在保存后迁移为无正文索引清单。"""
    serializer = SourceSerializer()
    statement = Statement(text='打印输出（"旧项目"）')
    routine = Subroutine(name="旧子程序", statements=[statement])
    assembly = Assembly(name="旧程序集", subroutines=[routine])
    code_file = CodeFile(name="旧代码", relative_path="旧代码.su", assembly_ids=[assembly.id])
    program = Program(
        name="旧版清单",
        assemblies=[assembly],
        code_files=[code_file],
        metadata={"source_format": "cpp"},
    )
    project_path = tmp_path / "旧版清单.suproj"
    legacy_payload = {
        "format": "sulang-project",
        "version": 5,
        "source_format": "cpp-source",
        "project": {
            "id": program.id,
            "name": program.name,
            "description": "",
            "metadata": dict(program.metadata),
            "module_references": [],
        },
        "assemblies": [assembly.to_dict()],
        "code_files": [code_file.to_dict()],
        "forms": [],
    }
    project_path.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "旧代码.su").write_text(
        serializer.serialize_cpp_code_file(program, code_file.id),
        encoding="utf-8",
    )

    restored = ProjectDocument.load(project_path)
    assert restored.program.assemblies[0].id == assembly.id
    assert restored.program.assemblies[0].subroutines[0].id == routine.id
    assert restored.program.assemblies[0].subroutines[0].statements[0].id == statement.id
    assert restored.read_code_file_source(code_file.id).startswith(".版本 2\n")

    restored.save()
    migrated = json.loads(project_path.read_text(encoding="utf-8"))
    assert migrated["version"] == ProjectStore.MANIFEST_VERSION
    assert "source_index" in migrated
    assert "assemblies" not in migrated
    assert "旧项目" not in project_path.read_text(encoding="utf-8")


def test_external_source_edits_take_precedence_over_saved_manifest(tmp_path):
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    SubroutineEditor(document, routine.id).replace_body("打印输出（1）")
    path = document.save(tmp_path / "外部编辑.suproj")
    code_file_id = document.program.code_files[0].id
    source_path = document.source_path_for_code_file(code_file_id)
    source = source_path.read_text(encoding="utf-8")
    source_path.write_text(
        source.replace("打印输出 (1)", "打印输出 (2)"),
        encoding="utf-8",
    )

    reopened = ProjectDocument.load(path)
    assert SubroutineEditor(reopened, routine.id).read_body() == "打印输出 (2)"


def test_manifest_keeps_only_source_index_and_sidecar_is_authoritative(tmp_path):
    """项目清单不应复制源码正文，重开时必须从单独 .su 文件恢复。"""
    document = ProjectDocument.create_default()
    routine = next(document.program.all_subroutines())
    SubroutineEditor(document, routine.id).replace_body('打印输出（"单文件来源"）')

    project_path = document.save(tmp_path / "单文件来源.suproj")
    manifest = json.loads(project_path.read_text(encoding="utf-8"))
    source_path = document.source_path_for_code_file(document.program.code_files[0].id)
    source_text = source_path.read_text(encoding="utf-8")
    manifest_text = project_path.read_text(encoding="utf-8")

    assert "source_index" in manifest
    assert "assemblies" not in manifest
    assert "单文件来源" not in manifest_text
    assert "打印输出" not in manifest_text
    assert source_text.startswith(".版本 2\n")

    reopened = ProjectDocument.load(project_path)
    assert SubroutineEditor(reopened, routine.id).read_body() == '打印输出 ("单文件来源")'


def test_normal_save_removes_old_aggregate_but_keeps_same_named_code_file(tmp_path):
    """普通保存清理旧汇总文件，但不能误删同名的真实代码文件。"""
    document = ProjectDocument.create_default()
    project_path = document.save(tmp_path / "清理汇总.suproj", write_source_sidecar=True)
    aggregate = project_path.with_suffix(".su")
    assert aggregate.is_file()

    document.save(project_path)
    assert not aggregate.exists()

    same_named = ProjectDocument.create_default()
    code_file = same_named.program.code_files[0]
    code_file.relative_path = "同名代码.su"
    same_named.program.name = "同名代码"
    same_named.save(tmp_path / "同名代码.suproj")
    assert (tmp_path / "同名代码.su").is_file()


def test_source_index_restores_breakpoint_event_and_cpp_embed_ids(tmp_path):
    """从单文件源码重建后，引用源码节点的项目数据仍应保持可用。"""
    statement = Statement(text="打印输出（1）")
    startup = Subroutine(name="_启动子程序", statements=[statement])
    handler = Subroutine(name="事件_按钮1_被单击")
    assembly = Assembly(name="主程序集", subroutines=[startup, handler])
    embed = CppEmbed(name="本机代码", content="int native_value = 1;", enabled=False, compile_only=True)
    code_file = CodeFile(
        name="程序启动",
        relative_path="程序启动.su",
        assembly_ids=[assembly.id],
        cpp_embeds=[embed],
    )
    component = WindowComponent(kind="button", name="按钮1", events={"click": handler.id})
    form = WindowForm(components=[component])
    program = Program(
        name="引用恢复",
        assemblies=[assembly],
        code_files=[code_file],
        forms=[form],
        metadata={
            "debug_breakpoints": [{
                "file_id": code_file.id,
                "line": 5,
                "statement_id": statement.id,
                "enabled": True,
            }],
        },
    )
    project_path = ProjectDocument(program).save(tmp_path / "引用恢复.suproj", validate=False)

    reopened = ProjectDocument.load(project_path)
    restored_file = reopened.get_code_file(code_file.id)

    assert reopened.program.find_subroutine(handler.id) is not None
    assert reopened.program.forms[0].components[0].events["click"] == handler.id
    assert reopened.get_debug_breakpoints()[0]["statement_id"] == statement.id
    assert restored_file.cpp_embeds[0].id == embed.id
    assert restored_file.cpp_embeds[0].content == "int native_value = 1;"
    assert restored_file.cpp_embeds[0].enabled is False
    assert restored_file.cpp_embeds[0].compile_only is True


def test_e_language_if_end_is_parsed_into_table_flow_nodes():
    """标准“如果结束”尾部解析后可用于表格流程绘制并统一英文符号。"""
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
    serializer = SourceSerializer()
    program = serializer.deserialize_code_file(source)
    routine = program.assemblies[0].subroutines[0]
    restored_source = serializer.serialize_code_file(program, program.code_files[0].id)
    assert '.如果 (变量1 = "")' in restored_source
    assert '输出 ("变量1等于空")' in restored_source
    assert restored_source.endswith(".如果结束\n")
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
